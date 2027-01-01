//! Translates the main processors' code to ARM64, for firmware that keeps them busy.
//!
//! The interpreter in `exec.rs` stays the reference. Only plain computing, RAM and jumps are translated. Anything
//! else, and any access that isn't to RAM or that writes where code was read, leaves with everything as it was before
//! that instruction, and the interpreter does it.
//!
//! A block is a run of instructions with one way in. It has two copies. The first runs if the whole block fits in what
//! is left of the core's turn. The other counts each instruction, so that a turn ends after exactly as many as it
//! would in the interpreter, and can be entered at any of them for the next turn.
//!
//! Registers: w0 to w14 hold r0 to r14, x19 the core, x20 RAM, x21 the map to it, x22 the cycles left, x23 which RAM
//! holds code, x24 the table of blocks, w27 the flags as in NZCV, w28 FPSCR. x15 to x17, x29 and x30 are for passing use.
//! s0 to s31 stay in memory.

use crate::cpu::Cpu;
use crate::decode::{Insn, Op, *};
use std::ffi::c_void;
use std::mem::offset_of;

const ARENA: usize = 64 << 20;
const LONGEST: usize = 48;

unsafe extern "C" {
    fn mmap(at: *mut c_void, len: usize, prot: i32, flags: i32, fd: i32, offset: i64) -> *mut c_void;
    fn munmap(at: *mut c_void, len: usize) -> i32;
    fn pthread_jit_write_protect_np(on: i32);
    fn sys_icache_invalidate(at: *mut c_void, len: usize);
}

pub struct Jit {
    arena: *mut u8,
    used: usize,
    fixed: usize,
    /// Ends a run; w16 is the address to go on from. In `table` for an instruction that isn't translated.
    leave: usize,
    /// The first copy of the block that starts at each halfword of RAM, or 0.
    table: Vec<usize>,
    /// The way into a second copy at each halfword, or 0.
    middle: Vec<usize>,
    /// Blocks by the 256 bytes in which they start: their first and last halfword.
    spans: Vec<Vec<(u32, u32)>>,
    pub blocks: u64,
    pub dropped: u64,
}

// The arena belongs to one machine, which one thread runs at a time.
unsafe impl Send for Jit {}

impl Drop for Jit {
    fn drop(&mut self) {
        // SAFETY: nothing runs or points there any more.
        unsafe { munmap(self.arena as *mut c_void, ARENA) };
    }
}

/// What a block is made from: its place in RAM and its instructions.
pub struct Source {
    pub pc: u32,
    pub at: usize,
    pub insns: Vec<Insn>,
}

impl Jit {
    pub fn new(ram: usize) -> Option<Jit> {
        // SAFETY: a new private mapping: read, write and execute, anonymous, MAP_JIT.
        let arena = unsafe { mmap(std::ptr::null_mut(), ARENA, 7, 0x1802, -1, 0) };
        if arena as isize == -1 {
            return None;
        }
        let mut jit = Jit {
            arena: arena as *mut u8, used: 0, fixed: 0, leave: 0, table: vec![0; ram / 2 + 8], middle: vec![0; ram / 2 + 8],
            spans: vec![vec![]; ram / 256 + 1], blocks: 0, dropped: 0,
        };
        jit.place(&enter());
        jit.leave = jit.place(&leave());
        jit.fixed = jit.used;
        Some(jit)
    }

    fn place(&mut self, words: &[u32]) -> usize {
        let bytes = words.len() * 4;
        // SAFETY: the callers keep `used` within the arena, and no code runs while this writes.
        let at = unsafe {
            let at = self.arena.add(self.used);
            pthread_jit_write_protect_np(0);
            std::ptr::copy_nonoverlapping(words.as_ptr() as *const u8, at, bytes);
            pthread_jit_write_protect_np(1);
            sys_icache_invalidate(at as *mut c_void, bytes);
            at as usize
        };
        self.used += bytes.next_multiple_of(16);
        at
    }

    fn forget(&mut self) {
        for page in 0..self.spans.len() {
            for (from, to) in std::mem::take(&mut self.spans[page]) {
                self.table[from as usize..=to as usize].fill(0);
                self.middle[from as usize..=to as usize].fill(0);
            }
        }
        self.used = self.fixed;
    }

    /// RAM from `at` on changed, `n` bytes of it.
    pub fn changed(&mut self, at: usize, n: usize) {
        let (a, b) = ((at >> 1) as u32, ((at + n - 1) >> 1) as u32);
        // The longest block is 192 bytes.
        for page in (at >> 8).saturating_sub(1)..=(at + n - 1) >> 8 {
            let mut i = 0;
            while i < self.spans[page].len() {
                let (from, to) = self.spans[page][i];
                if from <= b && a <= to {
                    self.spans[page].swap_remove(i);
                    self.table[from as usize] = 0;
                    self.middle[from as usize..=to as usize].fill(0);
                    self.dropped += 1;
                } else {
                    i += 1;
                }
            }
        }
    }

    /// Where to go for the instruction at this offset in RAM: nothing yet, `Err` if it is for the interpreter.
    #[inline(always)]
    pub fn find(&self, at: usize, resumes: bool) -> Option<Result<usize, ()>> {
        let mut to = self.table[at >> 1];
        if to == 0 && resumes {
            to = self.middle[at >> 1];
        }
        if to == 0 { None } else if to == self.leave { Some(Err(())) } else { Some(Ok(to)) }
    }

    pub fn compile(&mut self, source: &Source, offset: &dyn Fn(u32) -> Option<usize>) {
        let first = source.at >> 1;
        let Some(made) = translate(source, offset, self.leave) else {
            self.table[first] = self.leave;
            self.spans[source.at >> 8].push((first as u32, first as u32));
            return;
        };
        if self.used + made.code.len() * 4 + 64 > ARENA {
            self.forget();
        }
        self.blocks += 1;
        let at = self.place(&made.code);
        self.table[first] = at;
        for (half, word) in made.entries {
            self.middle[first + half] = at + 4 * word;
        }
        self.spans[source.at >> 8].push((first as u32, (first + made.halves - 1) as u32));
    }

    /// Runs from `to` for at most `budget` instructions. Returns how many of those are left.
    ///
    /// # Safety
    /// `to` must come from `find`, and the pointers from the bus this was made for.
    #[inline(always)]
    pub unsafe fn run(&self, to: usize, cpu: &mut Cpu, mem: *mut u8, map: *const u32, code: *const bool, budget: u64) -> u64 {
        // SAFETY: `enter` is the first code in the arena and has this signature.
        unsafe {
            let f: extern "C" fn(*mut Cpu, *mut u8, *const u32, u64, *const bool, *const usize, usize) -> u64 = std::mem::transmute(self.arena);
            f(cpu, mem, map, budget, code, self.table.as_ptr(), to)
        }
    }
}

const CPU: u32 = 19;
const MEM: u32 = 20;
const MAP: u32 = 21;
const LEFT: u32 = 22;
const CODE: u32 = 23;
const TABLE: u32 = 24;
const FLAGS: u32 = 27;
const FPSCR: u32 = 28;
const ZR: u32 = 31;

const N: u8 = 8;
const Z: u8 = 4;
const C: u8 = 2;
const ALL: u8 = 15;

/// What the Mac's own flags hold.
#[derive(Clone, Copy, PartialEq)]
enum Host {
    Nothing,
    /// The guest's N and Z.
    Sign,
    /// All of the guest's.
    Guest,
    /// The last floating-point comparison.
    Compared,
}

struct Exit {
    from: usize,
    k: usize,
    it: u8,
}

/// A jump out of the middle: where the branch is, after how many instructions, and to where.
struct Side {
    from: usize,
    k: usize,
    to: u32,
}

struct Asm<'a> {
    code: Vec<u32>,
    offset: &'a dyn Fn(u32) -> Option<usize>,
    leave: usize,
    host: Host,
    /// Instructions in the block.
    count: usize,
    /// Whether this copy counts every instruction.
    counted: bool,
    k: usize,
    pc: u32,
    it: u8,
    exits: Vec<Exit>,
    sides: Vec<Side>,
    /// CONTROL.FPCA is set already.
    fp: bool,
    /// The address of each instruction.
    places: Vec<u32>,
}

struct Made {
    code: Vec<u32>,
    entries: Vec<(usize, usize)>,
    halves: usize,
}

fn known(i: &Insn) -> bool {
    use Op::*;
    let plain = |r: u8| r < 15;
    let to = |r: u8| r != 15;
    match i.op {
        AndI | BicI | OrrI | OrnI | EorI | MovI | MvnI | AddI | SubI | RsbI => to(i.rd),
        AndR | BicR | OrrR | OrnR | EorR | MovR | MvnR | AddR | SubR | RsbR => to(i.rd) && i.st != RRX,
        ShiftReg => plain(i.rd) && plain(i.rn) && plain(i.rm) && i.st != RRX,
        Pkh => plain(i.rd) && plain(i.rn) && plain(i.rm) && i.st != RRX,
        MovImm32 | Movt => plain(i.rd),
        Ubfx | Sbfx => plain(i.rd) && plain(i.rn) && i.sa as u32 + i.imm <= 32,
        Bfi | Bfc => plain(i.rd) && (plain(i.rn) || i.op == Bfc) && i.imm != 0,
        MovPc => plain(i.rm),
        AddPc => plain(i.rm),
        LdrI | LdrhI | LdrbI | LdrshI | LdrsbI | StrI | StrhI | StrbI => plain(i.rd) && plain(i.rn),
        LdrR | LdrhR | LdrbR | LdrshR | LdrsbR | StrR | StrhR | StrbR => plain(i.rd) && plain(i.rn) && plain(i.rm),
        LdrLit | LdrhLit | LdrbLit | LdrshLit | LdrsbLit => plain(i.rd),
        Ldrd | Strd => plain(i.rd) && plain(i.ra) && plain(i.rn),
        LdmIa | LdmDb => plain(i.rn) && i.imm & 0xffff != 0,
        StmIa | StmDb => plain(i.rn) && i.imm & 0x7fff != 0 && i.imm >> 15 == 0,
        B | Bcond | Bl | It | Nop => true,
        Bx | Blx => plain(i.rm),
        Cbz | Cbnz => plain(i.rn),
        Tbb | Tbh => plain(i.rm),
        Ssat => plain(i.rd) && plain(i.rn) && i.st != RRX && i.imm < 31,
        Sxth | Uxth | Sxtb | Uxtb => plain(i.rd) && plain(i.rm),
        Clz | Rbit | Rev | Rev16 => plain(i.rd) && plain(i.rm),
        Mul | Mla | Mls | Sdiv | Udiv => plain(i.rd) && plain(i.rn) && plain(i.rm) && (plain(i.ra) || matches!(i.op, Mul | Sdiv | Udiv)),
        Smull | Umull => plain(i.rd) && plain(i.ra) && plain(i.rn) && plain(i.rm),
        Vldr => i.sa == 1 || i.sa == 2,
        Vstr => plain(i.rn) && (i.sa == 1 || i.sa == 2),
        Vldm | Vstm => plain(i.rn) && i.sa > 0 && i.rd + i.sa <= 32,
        VmovToS | VmovFromS => plain(i.rd),
        VmovToSS | VmovFromSS => plain(i.rd) && plain(i.ra),
        Vmrs => true,
        Vmla | Vmls | Vmul | Vnmul | Vadd | Vsub | Vdiv | Vfma | Vfms | Vfnma | Vfnms => true,
        VmovImm | Vmov | Vabs | Vneg | Vsqrt | Vcmp | VcmpZero | VcvtFromInt | VcvtToInt => true,
        _ => false,
    }
}

fn is_fp(op: Op) -> bool {
    op as u8 >= Op::Vldr as u8
}

/// Whether nothing follows it in a block.
fn ends(i: &Insn) -> bool {
    use Op::*;
    matches!(i.op, B | Bl | Bx | Blx | Tbb | Tbh | MovPc | AddPc) || matches!(i.op, LdmIa | LdmDb) && i.imm >> 15 & 1 == 1
}

/// Whether a block may be left at this instruction, before or after it.
fn may_leave(i: &Insn) -> bool {
    use Op::*;
    ends(i) || matches!(i.op, Bcond | Cbz | Cbnz | Tbb | Tbh | Vldr | Vstr | Vldm | Vstm) || (LdrI as u8..=StmDb as u8).contains(&(i.op as u8))
}

fn it_after(it: u8) -> u8 {
    if it & 7 == 0 { 0 } else { it & 0xe0 | it << 1 & 0x1f }
}

/// Which flags an instruction sets.
fn sets(i: &Insn, in_it: bool) -> u8 {
    use Op::*;
    let on = i.s == S_YES || i.s == S_OUTSIDE_IT && !in_it;
    match i.op {
        Vmrs if i.rd == 15 => ALL,
        _ if !on => 0,
        AddI | SubI | RsbI | AddR | SubR | RsbR => ALL,
        AndI | BicI | OrrI | OrnI | EorI | MovI | MvnI => N | Z | if i.sa == 1 { C } else { 0 },
        AndR | BicR | OrrR | OrnR | EorR | MovR | MvnR => N | Z | if i.sa != 0 { C } else { 0 },
        ShiftReg => N | Z | C,
        Mul => N | Z,
        _ => 0,
    }
}

fn translate(source: &Source, offset: &dyn Fn(u32) -> Option<usize>, leave: usize) -> Option<Made> {
    let mut insns = vec![];
    let mut it = 0u8;
    for i in source.insns.iter().take(LONGEST) {
        // A jump or another IT may only be the last in an IT block; the interpreter knows what else happens.
        let odd = it != 0 && (i.op == Op::It || it_after(it) != 0 && (ends(i) || matches!(i.op, Op::Bcond | Op::Cbz | Op::Cbnz)));
        if !known(i) || odd {
            break;
        }
        it = if i.op == Op::It { i.imm as u8 } else if it != 0 { it_after(it) } else { 0 };
        insns.push(*i);
        if ends(i) {
            break;
        }
    }
    if insns.is_empty() {
        return None;
    }
    // Which IT state each is in, and which flags matter after it.
    let mut its = vec![];
    let mut it = 0u8;
    for i in &insns {
        its.push(it);
        it = if i.op == Op::It { i.imm as u8 } else if it != 0 { it_after(it) } else { 0 };
    }
    let last_it = it;
    let mut live = vec![0u8; insns.len()];
    let mut now = ALL;
    for k in (0..insns.len()).rev() {
        live[k] = now;
        let (i, conditional) = (&insns[k], its[k] != 0);
        if !conditional {
            // A shift by a register may be by 0, which leaves C.
            now &= !sets(i, false) | if i.op == Op::ShiftReg { C } else { 0 };
        }
        if conditional || may_leave(i) || i.op == Op::Bcond {
            now = ALL;
        }
    }
    let n = insns.len();
    let places = insns.iter().scan(source.pc, |pc, i| { let at = *pc; *pc = pc.wrapping_add(i.len as u32); Some(at) }).collect();
    let mut a = Asm {
        code: vec![], offset, leave, host: Host::Nothing, count: n, counted: false, k: 0, pc: source.pc, it: 0, exits: vec![], sides: vec![], fp: false, places,
    };
    // The first copy.
    a.put(0xf100_0000 | (n as u32) << 10 | LEFT << 5 | LEFT); // subs x22, x22, #n
    let short = a.on(3); // b.lo
    a.body(&insns, &its, &live, last_it, &mut vec![]);
    a.finish();
    let here = a.here();
    a.aim(short, here);
    a.add_left(n as u32);
    // The second.
    (a.counted, a.fp, a.host, a.pc) = (true, false, Host::Nothing, source.pc);
    let mut entries = vec![];
    a.body(&insns, &its, &vec![ALL; n], last_it, &mut entries);
    a.finish();
    let halves = insns.iter().map(|i| i.len as usize / 2).sum();
    Some(Made { code: a.code, entries, halves })
}

impl Asm<'_> {
    fn put(&mut self, w: u32) {
        self.code.push(w);
    }

    fn here(&self) -> usize {
        self.code.len()
    }

    fn aim(&mut self, from: usize, to: usize) {
        let by = (to as i64 - from as i64) as u32;
        let w = &mut self.code[from];
        *w |= match *w >> 24 & 0x7f {
            0x36 | 0x37 => (by & 0x3fff) << 5,
            0x54 | 0x34 | 0x35 => (by & 0x7ffff) << 5,
            _ => by & 0x3ff_ffff,
        };
    }

    fn on(&mut self, condition: u32) -> usize {
        self.put(0x5400_0000 | condition);
        self.here() - 1
    }

    fn bit(&mut self, r: u32, bit: u32, set: bool) -> usize {
        self.put(0x3600_0000 | (set as u32) << 24 | bit << 19 | r);
        self.here() - 1
    }

    fn zero(&mut self, r: u32, zero: bool) -> usize {
        self.put(if zero { 0x3400_0000 } else { 0x3500_0000 } | r);
        self.here() - 1
    }

    fn land(&mut self, from: usize) {
        let here = self.here();
        self.aim(from, here);
    }

    fn add_left(&mut self, n: u32) {
        if n > 0 {
            self.put(0x9100_0000 | n << 10 | LEFT << 5 | LEFT);
        }
    }

    fn mov(&mut self, d: u32, v: u32) {
        if v >> 16 == 0xffff {
            return self.put(0x1280_0000 | (!v & 0xffff) << 5 | d); // movn
        }
        if v & 0xffff == 0 && v != 0 {
            return self.put(0x52a0_0000 | (v >> 16) << 5 | d);
        }
        self.put(0x5280_0000 | (v & 0xffff) << 5 | d);
        if v >> 16 != 0 {
            self.put(0x72a0_0000 | (v >> 16) << 5 | d);
        }
    }

    /// `op d, n, m` for instructions with three registers.
    fn three(&mut self, op: u32, d: u32, n: u32, m: u32) {
        self.put(op | m << 16 | n << 5 | d);
    }

    fn copy(&mut self, d: u32, m: u32) {
        if d != m && d != ZR {
            self.three(0x2a00_0000, d, ZR, m);
        }
    }

    fn lsl(&mut self, d: u32, n: u32, s: u32) {
        self.put(0x5300_0000 | (32 - s & 31) << 16 | (31 - s) << 10 | n << 5 | d);
    }

    fn lsr(&mut self, d: u32, n: u32, s: u32) {
        self.put(0x5300_7c00 | s << 16 | n << 5 | d);
    }

    fn bfi(&mut self, d: u32, n: u32, at: u32, width: u32) {
        self.put(0x3300_0000 | (32 - at & 31) << 16 | (width - 1) << 10 | n << 5 | d);
    }

    fn field(&mut self, load: bool, t: u32, at: usize) {
        self.put(if load { 0xb940_0000 } else { 0xb900_0000 } | (at as u32 / 4) << 10 | CPU << 5 | t);
    }

    fn byte(&mut self, load: bool, t: u32, at: usize) {
        self.put(if load { 0x3940_0000 } else { 0x3900_0000 } | (at as u32) << 10 | CPU << 5 | t);
    }

    fn s_at(n: u32) -> usize {
        offset_of!(Cpu, s) + 4 * (n as usize & 31)
    }

    /// Loads s`n` to the Mac's s`t`.
    fn s_in(&mut self, t: u32, n: u32) {
        self.put(0xbd40_0000 | (Self::s_at(n) as u32 / 4) << 10 | CPU << 5 | t);
    }

    fn s_out(&mut self, t: u32, n: u32) {
        self.put(0xbd00_0000 | (Self::s_at(n) as u32 / 4) << 10 | CPU << 5 | t);
    }

    /// The register that holds r`r`; for r15 its value goes in `spare`.
    fn src(&mut self, r: u8, spare: u32) -> u32 {
        if r == 15 {
            self.mov(spare, self.pc.wrapping_add(4));
            return spare;
        }
        r as u32
    }

    fn dst(r: u8) -> u32 {
        if r == SINK { ZR } else { r as u32 }
    }

    /// Leaves before the running instruction when the branch at `from` is taken.
    fn exit(&mut self, from: usize) {
        self.exits.push(Exit { from, k: self.k, it: self.it });
    }

    /// Branches when `condition` holds for the guest's flags.
    fn when(&mut self, condition: u32) -> usize {
        let ready = match self.host {
            Host::Guest => true,
            Host::Sign => matches!(condition, 0 | 1 | 4 | 5),
            _ => false,
        };
        if !ready || self.counted {
            self.put(0xd51b_4200 | FLAGS);
            self.host = Host::Guest;
        }
        self.on(condition)
    }

    /// Takes the guest's flags from the Mac's.
    fn keep_flags(&mut self, live: u8) {
        self.host = Host::Guest;
        if live != 0 {
            self.put(0xd53b_4200 | FLAGS);
        }
    }

    /// N and Z from a result.
    fn sign(&mut self, r: u32, live: u8) {
        if live & (N | Z) != 0 {
            self.three(0x6a00_0000, ZR, r, r);
            self.put(0xd53b_4200 | 16);
            self.lsr(16, 16, 30);
            self.bfi(FLAGS, 16, 30, 2);
            self.host = Host::Sign;
        } else {
            self.host = Host::Nothing;
        }
    }

    /// C from the lowest bit of a register.
    fn carry(&mut self, r: u32) {
        self.bfi(FLAGS, r, 29, 1);
        self.host = Host::Nothing;
    }

    /// Shifts by a fixed number: gives the register with the result, `spare` unless nothing is to be done. Sets C if it is live.
    fn shifted(&mut self, m: u32, st: u8, n: u32, spare: u32, live: u8) -> u32 {
        if n == 0 {
            return m;
        }
        if live & C != 0 {
            match st {
                LSL => self.lsr(17, m, 32 - n),
                LSR | ASR => self.lsr(17, m, n - 1),
                _ => self.lsr(17, m, (n - 1) & 31),
            }
            self.carry(17);
        }
        match (st, n) {
            (LSL, _) => self.lsl(spare, m, n),
            (LSR, 32) => self.mov(spare, 0),
            (LSR, _) => self.lsr(spare, m, n),
            (ASR, _) => self.put(0x1300_7c00 | n.min(31) << 16 | m << 5 | spare),
            _ => self.put(0x1380_0000 | m << 16 | n << 10 | m << 5 | spare),
        }
        spare
    }

    /// Turns the address in w15 into an offset in RAM in x16, for `size` bytes. Leaves if it isn't RAM.
    fn reach(&mut self, size: u32, writes: bool) {
        self.lsr(16, 15, 16);
        self.put(0xb860_5800 | 16 << 16 | MAP << 5 | 16); // ldr w16, [map, w16, uxtw #2]
        let none = self.bit(16, 31, true);
        self.exit(none);
        self.put(0x8b20_2000 | 15 << 16 | 16 << 5 | 16); // add x16, x16, w15, uxth
        if size > 4 {
            // All in one 64 KB, as the next may lie elsewhere.
            self.put(0x1100_0000 | (size - 1) << 10 | 15 << 5 | 17);
            self.three(0x4a00_0000, 17, 17, 15);
            self.lsr(17, 17, 16);
            let split = self.zero(17, false);
            self.exit(split);
        }
        if writes {
            self.lsr(17, 16, 8);
            self.put(0x3860_6800 | 17 << 16 | CODE << 5 | 17);
            if size > 1 {
                self.put(0x1100_0000 | (size - 1) << 10 | 16 << 5 | 29);
                self.lsr(29, 29, 8);
                self.put(0x3860_6800 | 29 << 16 | CODE << 5 | 29);
                self.three(0x2a00_0000, 17, 17, 29);
            }
            let code = self.zero(17, false);
            self.exit(code);
        }
    }

    /// The address of an immediate-offset access in w15.
    fn address(&mut self, i: &Insn) {
        if i.s & PRE != 0 { self.sum(15, i.rn as u32, i.imm) } else { self.copy(15, i.rn as u32) }
    }

    fn write_back(&mut self, i: &Insn) {
        if i.s & WBACK != 0 {
            self.sum(i.rn as u32, i.rn as u32, i.imm);
        }
    }

    /// `d = n + v`.
    fn sum(&mut self, d: u32, n: u32, v: u32) {
        if v < 0x1000 {
            if v == 0 { self.copy(d, n) } else { self.put(0x1100_0000 | v << 10 | n << 5 | d) }
        } else if v.wrapping_neg() < 0x1000 {
            self.put(0x5100_0000 | v.wrapping_neg() << 10 | n << 5 | d);
        } else {
            self.mov(17, v);
            self.three(0x0b00_0000, d, n, 17);
        }
    }

    /// Goes to the block for `pc`.
    fn go(&mut self, pc: u32) {
        self.mov(16, pc);
        match (self.offset)(pc) {
            Some(at) => {
                self.mov(17, (at as u32 >> 1) * 8);
                self.three(0xf860_6800, 17, TABLE, 17);
                self.jump();
            }
            None => self.out(),
        }
    }

    /// Goes to the block at x17, or out if there is none. w16 has its address.
    fn jump(&mut self) {
        self.put(0xb400_0051); // cbz x17, #8
        self.put(0xd61f_0220); // br x17
        self.out();
    }

    fn out(&mut self) {
        let at = self.leave as u64;
        self.put(0xd280_0011 | (at as u32 & 0xffff) << 5);
        self.put(0xf2a0_0011 | (at >> 16) as u32 % 0x10000 << 5);
        self.put(0xf2c0_0011 | (at >> 32) as u32 % 0x10000 << 5);
        self.put(0xd61f_0220);
    }

    /// Checks the address in w30, with its lowest bit off, and puts its place in the table in x29.
    fn reach_code(&mut self) {
        self.lsr(17, 30, 16);
        self.put(0xb860_5800 | 17 << 16 | MAP << 5 | 17);
        let none = self.bit(17, 31, true);
        self.exit(none);
        self.put(0x8b20_2000 | 30 << 16 | 17 << 5 | 17);
        self.put(0xd341_fc00 | 17 << 5 | 29); // lsr x29, x17, #1
    }

    fn go_there(&mut self) {
        self.copy(16, 30);
        self.put(0xf860_7800 | 29 << 16 | TABLE << 5 | 17); // ldr x17, [table, x29, lsl #3]
        self.jump();
    }

    /// Takes an address with its lowest bit set from `r`, to w30.
    fn interwork(&mut self, r: u32) {
        let arm = self.bit(r, 0, false);
        self.exit(arm);
        self.lsr(30, r, 1);
        self.lsl(30, 30, 1);
        self.reach_code();
    }

    fn body(&mut self, insns: &[Insn], its: &[u8], live: &[u8], last_it: u8, entries: &mut Vec<(usize, usize)>) {
        let mut half = 0;
        let mut gone = false;
        for (k, i) in insns.iter().enumerate() {
            (self.k, self.it) = (k, its[k]);
            if self.counted {
                if self.it == 0 {
                    entries.push((half, self.here()));
                }
                // cbz x22, out; sub x22, x22, #1
                self.put(0xb400_0000 | LEFT);
                let done = self.here() - 1;
                self.exits.push(Exit { from: done, k: usize::MAX - k, it: self.it });
                self.put(0xd100_0400 | LEFT << 5 | LEFT);
                (self.host, self.fp) = (Host::Nothing, false);
            }
            let skip = (self.it != 0 && self.it >> 4 < 14).then(|| self.when((self.it >> 4 ^ 1) as u32));
            let before = self.host;
            let fp = self.fp;
            if is_fp(i.op) && !matches!(i.op, Op::Vldr | Op::Vstr | Op::Vldm | Op::Vstm) {
                self.uses_fp();
            }
            gone = self.one(i, live[k], self.it != 0);
            if let Some(skip) = skip {
                self.land(skip);
                self.fp = fp;
                if self.host != before {
                    self.host = Host::Nothing;
                }
                gone = false;
            }
            self.pc = self.pc.wrapping_add(i.len as u32);
            half += i.len as usize / 2;
        }
        if !gone {
            if last_it != 0 {
                self.mov(16, last_it as u32);
                self.byte(false, 16, offset_of!(Cpu, it));
                self.mov(16, self.pc);
                self.out();
            } else {
                self.go(self.pc);
            }
        }
    }

    /// Places the ways out.
    fn finish(&mut self) {
        for s in std::mem::take(&mut self.sides) {
            self.land(s.from);
            if !self.counted {
                self.add_left((self.count - s.k - 1) as u32);
            }
            self.go(s.to);
        }
        let mut exits = std::mem::take(&mut self.exits);
        exits.sort_by_key(|e| (e.k, e.it));
        let mut n = 0;
        while n < exits.len() {
            let (k, it) = (exits[n].k, exits[n].it);
            while n < exits.len() && (exits[n].k, exits[n].it) == (k, it) {
                self.land(exits[n].from);
                n += 1;
            }
            let (index, spent) = if k > usize::MAX / 2 { (usize::MAX - k, false) } else { (k, true) };
            if spent {
                self.add_left(if self.counted { 1 } else { (self.count - index) as u32 });
            }
            if it != 0 {
                self.mov(16, it as u32);
                self.byte(false, 16, offset_of!(Cpu, it));
            }
            self.mov(16, self.places[index]);
            self.out();
        }
    }

    /// Notes that the floating-point registers are in use, for interrupts to save them. Keeps w16.
    fn uses_fp(&mut self) {
        if !self.fp {
            self.field(true, 17, offset_of!(Cpu, control));
            self.put(0x321e_0000 | 17 << 5 | 17); // orr w17, w17, #4
            self.field(false, 17, offset_of!(Cpu, control));
            self.fp = true;
        }
    }

    /// Two operands to a sum, difference or logic.
    fn alu(&mut self, i: &Insn, live: u8, in_it: bool, fixed: bool) {
        use Op::*;
        let d = Self::dst(i.rd);
        let set = sets(i, in_it) & live;
        let arith = matches!(i.op, AddI | SubI | RsbI | AddR | SubR | RsbR);
        if arith {
            let n = self.src(i.rn, 15);
            let (add, sub) = if set != 0 { (0x2b00_0000, 0x6b00_0000) } else { (0x0b00_0000, 0x4b00_0000) };
            if set == 0 && d == ZR {
                return;
            }
            if fixed && i.imm < 0x1000 && i.op != RsbI {
                let op = if i.op == AddI { 0x1100_0000 } else { 0x5100_0000 } | (set != 0) as u32 * 0x2000_0000;
                self.put(op | i.imm << 10 | n << 5 | d);
            } else {
                let m = if fixed {
                    self.mov(16, i.imm);
                    16
                } else {
                    let m = self.src(i.rm, 30);
                    self.shifted(m, i.st, i.sa as u32, 16, 0)
                };
                match i.op {
                    AddI | AddR => self.three(add, d, n, m),
                    SubI | SubR => self.three(sub, d, n, m),
                    _ => self.three(sub, d, m, n),
                }
            }
            if set != 0 {
                self.keep_flags(set);
            }
            return;
        }
        // The carry is taken from the operand before the result can take its place.
        let m = if fixed {
            if set & C != 0 {
                self.mov(17, i.imm >> 31);
                self.carry(17);
            }
            if matches!(i.op, MovI | MvnI) {
                self.mov(16, if i.op == MovI { i.imm } else { !i.imm });
                self.copy(d, 16);
                if set & (N | Z) != 0 {
                    self.sign(16, set);
                }
                return;
            }
            self.mov(16, i.imm);
            16
        } else {
            let m = self.src(i.rm, 30);
            self.shifted(m, i.st, i.sa as u32, 16, set)
        };
        let to = if d == ZR { 30 } else { d };
        match i.op {
            MovR => self.copy(to, m),
            MvnR => self.three(0x2a20_0000, to, ZR, m),
            _ => {
                let n = self.src(i.rn, 15);
                let op = match i.op {
                    AndI | AndR => 0x0a00_0000,
                    BicI | BicR => 0x0a20_0000,
                    OrrI | OrrR => 0x2a00_0000,
                    OrnI | OrnR => 0x2a20_0000,
                    _ => 0x4a00_0000,
                };
                self.three(op, to, n, m);
            }
        }
        if set & (N | Z) != 0 {
            self.sign(to, set);
        }
    }

    /// One instruction. Whether it never goes on to the next.
    fn one(&mut self, i: &Insn, live: u8, in_it: bool) -> bool {
        use Op::*;
        let (rd, rn, rm, ra) = (i.rd as u32, i.rn as u32, i.rm as u32, i.ra as u32);
        let next = self.pc.wrapping_add(i.len as u32);
        match i.op {
            AndI | BicI | OrrI | OrnI | EorI | MovI | MvnI | AddI | SubI | RsbI => self.alu(i, live, in_it, true),
            AndR | BicR | OrrR | OrnR | EorR | MovR | MvnR | AddR | SubR | RsbR => self.alu(i, live, in_it, false),
            ShiftReg => {
                let set = sets(i, in_it) & live;
                self.put(0x1200_1c00 | rm << 5 | 17); // and w17, wm, #0xff
                self.put(0x7100_fc00 | 17 << 5 | ZR); // cmp w17, #63
                self.mov(16, 63);
                self.put(0x1a80_0000 | 16 << 16 | 9 << 12 | 17 << 5 | 29); // csel w29, w17, w16, ls
                self.host = Host::Nothing;
                match i.st {
                    LSL => {
                        self.copy(16, rn);
                        self.three(0x9ac0_2000, 16, 16, 29);
                        self.put(0xd360_fc00 | 16 << 5 | 15); // lsr x15, x16, #32
                    }
                    LSR | ASR => {
                        // One place to the left, so that the carry stays in bit 0.
                        self.put(if i.st == LSR { 0xd37f_7c00 } else { 0x937f_7c00 } | rn << 5 | 16);
                        self.three(if i.st == LSR { 0x9ac0_2400 } else { 0x9ac0_2800 }, 16, 16, 29);
                        self.copy(15, 16);
                        self.put(0xd341_fc00 | 16 << 5 | 16);
                    }
                    _ => {
                        self.three(0x1ac0_2c00, 16, rn, 17);
                        self.lsr(15, 16, 31);
                    }
                }
                if set & C != 0 {
                    let none = self.zero(17, true);
                    self.carry(15);
                    self.land(none);
                }
                self.copy(rd, 16);
                if set & (N | Z) != 0 {
                    self.sign(rd, set);
                }
            }
            Pkh => {
                let b = self.shifted(rm, i.st, i.sa as u32, 16, 0);
                self.copy(16, b);
                if i.st == ASR {
                    self.copy(17, rn);
                    self.bfi(17, 16, 0, 16);
                    self.copy(rd, 17);
                } else {
                    self.bfi(16, rn, 0, 16);
                    self.copy(rd, 16);
                }
            }
            MovImm32 => self.mov(rd, i.imm),
            Movt => self.put(0x72a0_0000 | (i.imm & 0xffff) << 5 | rd),
            Ubfx => self.put(0x5300_0000 | (i.sa as u32) << 16 | (i.sa as u32 + i.imm - 1) << 10 | rn << 5 | rd),
            Sbfx => self.put(0x1300_0000 | (i.sa as u32) << 16 | (i.sa as u32 + i.imm - 1) << 10 | rn << 5 | rd),
            Bfi => self.bfi(rd, rn, i.sa as u32, i.imm.count_ones()),
            Bfc => self.bfi(rd, ZR, i.imm.trailing_zeros(), i.imm.count_ones()),
            Sxth | Uxth | Sxtb | Uxtb => {
                let v = self.shifted(rm, ROR, i.sa as u32, 16, 0);
                let op = match i.op { Sxth => 0x1300_3c00, Uxth => 0x5300_3c00, Sxtb => 0x1300_1c00, _ => 0x5300_1c00 };
                if rn == 15 {
                    self.put(op | v << 5 | rd);
                } else {
                    self.put(op | v << 5 | 16);
                    self.three(0x0b00_0000, rd, rn, 16);
                }
            }
            Clz => self.put(0x5ac0_1000 | rm << 5 | rd),
            Rbit => self.put(0x5ac0_0000 | rm << 5 | rd),
            Rev => self.put(0x5ac0_0800 | rm << 5 | rd),
            Rev16 => self.put(0x5ac0_0400 | rm << 5 | rd),
            Ssat => {
                let v = self.shifted(rn, i.st, i.sa as u32, 16, 0);
                self.copy(16, v);
                self.put(0x1300_0000 | i.imm << 10 | 16 << 5 | 17); // sbfx w17, w16, #0, #bits
                self.three(0x4a00_0000, 15, 16, 17);
                let fits = self.zero(15, true);
                self.mov(15, 1);
                self.byte(false, 15, offset_of!(Cpu, q));
                self.put(0x131f_7c00 | 16 << 5 | 16); // asr w16, w16, #31
                self.mov(17, (1 << i.imm) - 1);
                self.three(0x4a00_0000, 17, 16, 17);
                self.land(fits);
                self.copy(rd, 17);
            }
            Mul => {
                self.put(0x1b00_7c00 | rm << 16 | rn << 5 | rd);
                let set = sets(i, in_it) & live;
                if set != 0 {
                    self.sign(rd, set);
                }
            }
            Mla => self.put(0x1b00_0000 | rm << 16 | ra << 10 | rn << 5 | rd),
            Mls => self.put(0x1b00_8000 | rm << 16 | ra << 10 | rn << 5 | rd),
            Sdiv => self.three(0x1ac0_0c00, rd, rn, rm),
            Udiv => self.three(0x1ac0_0800, rd, rn, rm),
            Smull | Umull => {
                self.put(if i.op == Smull { 0x9b20_7c00 } else { 0x9ba0_7c00 } | rm << 16 | rn << 5 | 16);
                self.copy(ra, 16);
                self.put(0xd360_fc00 | 16 << 5 | rd);
            }
            Nop | It => {}

            LdrI | LdrhI | LdrbI | LdrshI | LdrsbI => {
                self.address(i);
                self.reach(match i.op { LdrI => 4, LdrhI | LdrshI => 2, _ => 1 }, false);
                self.write_back(i);
                self.three(load(i.op), rd, MEM, 16);
            }
            StrI | StrhI | StrbI => {
                self.address(i);
                self.reach(match i.op { StrI => 4, StrhI => 2, _ => 1 }, true);
                self.three(load(i.op), rd, MEM, 16);
                self.write_back(i);
            }
            LdrR | LdrhR | LdrbR | LdrshR | LdrsbR | StrR | StrhR | StrbR => {
                self.put(0x0b00_0000 | rm << 16 | (i.sa as u32) << 10 | rn << 5 | 15); // add w15, wn, wm, lsl #sa
                let size = match i.op { LdrR | StrR => 4, LdrhR | LdrshR | StrhR => 2, _ => 1 };
                self.reach(size, matches!(i.op, StrR | StrhR | StrbR));
                self.three(load(i.op), rd, MEM, 16);
            }
            LdrLit | LdrhLit | LdrbLit | LdrshLit | LdrsbLit => {
                self.mov(15, i.imm);
                self.reach(4, false);
                self.three(load(i.op), rd, MEM, 16);
            }
            Ldrd => {
                self.address(i);
                self.reach(8, false);
                self.write_back(i);
                self.three(0x8b00_0000, 16, MEM, 16);
                self.put(0x2940_0000 | ra << 10 | 16 << 5 | 17); // ldp w17, wa, [x16]
                self.copy(rd, 17);
                if ra == rd {
                    // The second one stays.
                    self.put(0xb940_0400 | 16 << 5 | rd);
                }
            }
            Strd => {
                self.address(i);
                self.reach(8, true);
                self.three(0x8b00_0000, 16, MEM, 16);
                self.put(0x2900_0000 | ra << 10 | 16 << 5 | rd); // stp
                self.write_back(i);
            }
            LdmIa | LdmDb => {
                let list = i.imm;
                let size = 4 * list.count_ones();
                if i.op == LdmDb { self.sum(15, rn, size.wrapping_neg()) } else { self.copy(15, rn) }
                self.reach(size.max(5), false);
                self.three(0x8b00_0000, 16, MEM, 16);
                let pops = list >> 15 & 1 == 1;
                if pops {
                    self.put(0xb940_0000 | (size / 4 - 1) << 10 | 16 << 5 | 30);
                    self.interwork(30);
                }
                if i.s & WBACK != 0 {
                    self.sum(rn, rn, if i.op == LdmDb { size.wrapping_neg() } else { size });
                }
                let mut at = 0;
                for r in (0..15).filter(|r| list >> r & 1 == 1) {
                    self.put(0xb940_0000 | at << 10 | 16 << 5 | r);
                    at += 1;
                }
                if pops {
                    self.go_there();
                    return true;
                }
            }
            StmIa | StmDb => {
                let list = i.imm;
                let size = 4 * list.count_ones();
                if i.op == StmDb { self.sum(15, rn, size.wrapping_neg()) } else { self.copy(15, rn) }
                self.reach(size.max(5), true);
                self.three(0x8b00_0000, 16, MEM, 16);
                for (at, r) in (0..15).filter(|r| list >> r & 1 == 1).enumerate() {
                    self.put(0xb900_0000 | (at as u32) << 10 | 16 << 5 | r);
                }
                if i.s & WBACK != 0 {
                    self.sum(rn, rn, if i.op == StmDb { size.wrapping_neg() } else { size });
                }
            }

            B => {
                self.go(i.imm & !1);
                return true;
            }
            Bcond => {
                let from = self.when(ra);
                self.sides.push(Side { from, k: self.k, to: i.imm & !1 });
            }
            Cbz | Cbnz => {
                let from = self.zero(rn, i.op == Cbz);
                self.sides.push(Side { from, k: self.k, to: i.imm & !1 });
            }
            Bl => {
                self.mov(14, next | 1);
                self.go(i.imm & !1);
                return true;
            }
            Bx | Blx => {
                self.interwork(rm);
                if i.op == Blx {
                    self.mov(14, next | 1);
                }
                self.go_there();
                return true;
            }
            MovPc | AddPc => {
                if i.op == AddPc { self.sum(30, rm, self.pc.wrapping_add(4)) } else { self.copy(30, rm) }
                self.lsr(30, 30, 1);
                self.lsl(30, 30, 1);
                self.reach_code();
                self.go_there();
                return true;
            }
            Tbb | Tbh => {
                let n = self.src(i.rn, 15);
                self.put(0x0b00_0000 | rm << 16 | ((i.op == Tbh) as u32) << 10 | n << 5 | 15);
                self.reach(if i.op == Tbh { 2 } else { 1 }, false);
                self.three(if i.op == Tbh { 0x7860_6800 } else { 0x3860_6800 }, 30, MEM, 16);
                self.lsl(30, 30, 1);
                self.sum(30, 30, self.pc.wrapping_add(4));
                self.reach_code();
                self.go_there();
                return true;
            }

            Vldr | Vstr => {
                if rn == 15 { self.mov(15, (self.pc.wrapping_add(4) & !3).wrapping_add(i.imm)) } else { self.sum(15, rn, i.imm) }
                let n = i.sa as u32;
                self.reach(4 * n, i.op == Vstr);
                self.uses_fp();
                self.three(0x8b00_0000, 16, MEM, 16);
                for k in 0..n {
                    if i.op == Vldr {
                        self.put(0xbd40_0000 | k << 10 | 16 << 5 | 16);
                        self.s_out(16, rd + k);
                    } else {
                        self.s_in(16, rd + k);
                        self.put(0xbd00_0000 | k << 10 | 16 << 5 | 16);
                    }
                }
            }
            Vldm | Vstm => {
                let size = 4 * i.sa as u32;
                if i.imm == 1 { self.sum(15, rn, size.wrapping_neg()) } else { self.copy(15, rn) }
                self.reach(size.max(5), i.op == Vstm);
                self.uses_fp();
                self.three(0x8b00_0000, 16, MEM, 16);
                for k in 0..i.sa as u32 {
                    if i.op == Vldm {
                        self.put(0xbd40_0000 | k << 10 | 16 << 5 | 16);
                        self.s_out(16, rd + k);
                    } else {
                        self.s_in(16, rd + k);
                        self.put(0xbd00_0000 | k << 10 | 16 << 5 | 16);
                    }
                }
                if i.s & WBACK != 0 {
                    self.sum(rn, rn, if i.imm == 1 { size.wrapping_neg() } else { size });
                }
            }
            VmovToS => self.field(false, rd, Self::s_at(rm)),
            VmovFromS => self.field(true, rd, Self::s_at(rm)),
            VmovToSS => {
                self.field(false, rd, Self::s_at(rm));
                self.field(false, ra, Self::s_at(rm + 1));
            }
            VmovFromSS => {
                self.field(true, rd, Self::s_at(rm));
                self.field(true, ra, Self::s_at(rm + 1));
            }
            Vmrs => {
                if rd == 15 {
                    self.lsr(FLAGS, FPSCR, 28);
                    self.lsl(FLAGS, FLAGS, 28);
                    self.host = if self.host == Host::Compared { Host::Guest } else { Host::Nothing };
                } else {
                    self.copy(rd, FPSCR);
                }
            }
            Vmla | Vmls => {
                self.s_in(16, rn);
                self.s_in(17, rm);
                self.s_in(19, rd);
                self.three(if i.op == Vmla { 0x1e20_0800 } else { 0x1e20_8800 }, 16, 16, 17);
                self.three(0x1e20_2800, 16, 19, 16);
                self.s_out(16, rd);
            }
            Vmul | Vnmul | Vadd | Vsub | Vdiv => {
                self.s_in(16, rn);
                self.s_in(17, rm);
                let op = match i.op { Vmul => 0x1e20_0800, Vnmul => 0x1e20_8800, Vadd => 0x1e20_2800, Vsub => 0x1e20_3800, _ => 0x1e20_1800 };
                self.three(op, 16, 16, 17);
                self.s_out(16, rd);
            }
            Vfma | Vfms | Vfnma | Vfnms => {
                self.s_in(16, rn);
                self.s_in(17, rm);
                self.s_in(19, rd);
                let op = match i.op { Vfma => 0x1f00_0000, Vfms => 0x1f00_8000, Vfnma => 0x1f20_0000, _ => 0x1f20_8000 };
                self.put(op | 17 << 16 | 19 << 10 | 16 << 5 | 16);
                self.s_out(16, rd);
            }
            VmovImm => {
                self.mov(16, i.imm);
                self.field(false, 16, Self::s_at(rd));
            }
            Vmov => {
                self.s_in(16, rm);
                self.s_out(16, rd);
            }
            Vabs | Vneg | Vsqrt => {
                self.s_in(16, rm);
                self.put(match i.op { Vabs => 0x1e20_c000, Vneg => 0x1e21_4000, _ => 0x1e21_c000 } | 16 << 5 | 16);
                self.s_out(16, rd);
            }
            Vcmp | VcmpZero => {
                self.s_in(16, rd);
                if i.op == Vcmp {
                    self.s_in(17, rm);
                    self.put(0x1e20_2000 | 17 << 16 | 16 << 5);
                } else {
                    self.put(0x1e20_2008 | 16 << 5);
                }
                self.put(0xd53b_4200 | 16);
                self.lsr(16, 16, 28);
                self.bfi(FPSCR, 16, 28, 4);
                self.host = Host::Compared;
            }
            VcvtFromInt => {
                self.field(true, 16, Self::s_at(rm));
                self.put(if i.sa == 1 { 0x1e22_0000 } else { 0x1e23_0000 } | 16 << 5 | 16);
                self.s_out(16, rd);
            }
            VcvtToInt => {
                self.s_in(16, rm);
                self.put(if i.sa == 1 { 0x1e38_0000 } else { 0x1e20_0000 } | ((i.ra != 1) as u32) << 16 | 16 << 5 | 16);
                self.field(false, 16, Self::s_at(rd));
            }
            _ => unreachable!("{:?} isn't in `known`", i.op),
        }
        false
    }
}

/// The access itself, with the offset in a register.
fn load(op: Op) -> u32 {
    use Op::*;
    match op {
        LdrI | LdrR | LdrLit => 0xb860_6800,
        LdrhI | LdrhR | LdrhLit => 0x7860_6800,
        LdrbI | LdrbR | LdrbLit => 0x3860_6800,
        LdrshI | LdrshR | LdrshLit => 0x78e0_6800,
        LdrsbI | LdrsbR | LdrsbLit => 0x38e0_6800,
        StrI | StrR => 0xb820_6800,
        StrhI | StrhR => 0x7820_6800,
        _ => 0x3820_6800,
    }
}

const PARTS: [(usize, u32); 4] = [(offset_of!(Cpu, n), 31), (offset_of!(Cpu, z), 30), (offset_of!(Cpu, c), 29), (offset_of!(Cpu, v), 28)];

/// x0 the core, x1 RAM, x2 the map, x3 the cycles, x4 where code is, x5 the table, x6 where to go.
fn enter() -> Vec<u32> {
    let mut c = vec![];
    c.push(0xa9ba_53f3); // stp x19, x20, [sp, #-96]!
    for (n, r) in [21u32, 23, 25, 27, 29].into_iter().enumerate() {
        c.push(0xa900_03e0 | (2 * n as u32 + 2) << 15 | (r + 1) << 10 | r); // stp xr, xr+1, [sp, #..]
    }
    for (d, s) in [(CPU, 0u32), (MEM, 1), (MAP, 2), (LEFT, 3), (CODE, 4), (TABLE, 5), (17, 6)] {
        c.push(0xaa00_03e0 | s << 16 | d);
    }
    let field = |t: u32, at: usize| 0xb940_0000 | (at as u32 / 4) << 10 | CPU << 5 | t;
    c.push(field(FPSCR, offset_of!(Cpu, fpscr)));
    c.push(0x5280_0000 | FLAGS);
    for (at, bit) in PARTS {
        c.push(0x3940_0000 | (at as u32) << 10 | CPU << 5 | 16);
        c.push(0x3300_0000 | (32 - bit) << 16 | 16 << 5 | FLAGS);
    }
    // The Mac flushes tiny numbers and makes NaNs as the guest does. The bits are the same.
    c.push(0xd53b_4410); // mrs x16, fpcr
    c.push(0xaa10_03f9); // mov x25, x16
    c.push(0x5318_6400 | FPSCR << 5 | 16); // ubfx w16, w28, #24, #2
    c.push(0x5308_1c00 | 16 << 5 | 16); // lsl w16, w16, #24
    c.push(0xd51b_4410);
    for r in 0..15 {
        c.push(field(r, offset_of!(Cpu, r) + 4 * r as usize));
    }
    c.push(0xd61f_0220);
    c
}

fn leave() -> Vec<u32> {
    let mut c = vec![];
    let field = |t: u32, at: usize| 0xb900_0000 | (at as u32 / 4) << 10 | CPU << 5 | t;
    for r in 0..15 {
        c.push(field(r, offset_of!(Cpu, r) + 4 * r as usize));
    }
    c.push(field(16, offset_of!(Cpu, pc)));
    c.push(field(FPSCR, offset_of!(Cpu, fpscr)));
    for (at, bit) in PARTS {
        c.push(0x5300_0000 | bit << 16 | bit << 10 | FLAGS << 5 | 16);
        c.push(0x3900_0000 | (at as u32) << 10 | CPU << 5 | 16);
    }
    c.push(0xd51b_4419); // msr fpcr, x25
    c.push(0xaa00_03e0 | LEFT << 16); // mov x0, x22
    for (n, r) in [21u32, 23, 25, 27, 29].into_iter().enumerate() {
        c.push(0xa940_03e0 | (2 * n as u32 + 2) << 15 | (r + 1) << 10 | r);
    }
    c.push(0xa8c6_53f3); // ldp x19, x20, [sp], #96
    c.push(0xd65f_03c0);
    c
}

#[cfg(test)]
mod tests {
    use crate::bus::Bus;
    use crate::cpu::Cpu;
    use crate::decode::{decode, is_wide};

    const CODE: u32 = 0x2000_0000;
    const DATA: u32 = 0x2004_0000;

    struct Dice(u64);
    impl Dice {
        fn roll(&mut self) -> u32 {
            self.0 = self.0.wrapping_mul(0x5851_f42d_4c95_7f2d).wrapping_add(0x1405_7b7e_f767_814f);
            (self.0 >> 32) as u32
        }
    }

    fn state(c: &Cpu) -> (Vec<u32>, [bool; 5], [u32; 4], Vec<u32>) {
        (c.r[..15].to_vec(), [c.n, c.z, c.c, c.v, c.q], [c.pc, c.fpscr, c.control, c.it as u32], c.s.to_vec())
    }

    /// Runs random instructions, a few at a time, both ways.
    #[test]
    fn translated_code_does_what_the_interpreter_does() {
        let mut dice = Dice(1);
        let (mut plain, mut quick) = (Bus::new(), Bus::new());
        quick.translate(true);
        let mut seen = std::collections::BTreeMap::<String, u32>::new();
        for round in 0..1_000_000u32 {
            // Fresh code each time: it also tests that old translations go.
            let mut words = vec![];
            let mut ops = vec![];
            while ops.len() < 5 {
                let a = dice.roll();
                let (hw1, hw2) = (a as u16, (a >> 16) as u16);
                // More than its share of the rest: floating point and wide forms.
                let rare = [0xf36f, 0xf340, 0xfab0, 0xfa90, 0xfb00, 0xfb80, 0xfb90, 0xfba0, 0xfbb0, 0xf81f, 0xf83f, 0xf91f, 0xf93f, 0xf060, 0x4700, 0x4780, 0x4480, 0xe910, 0xe8d0, 0xed90, 0xed80, 0xec90, 0xec40, 0xec50, 0xf890, 0xf990];
                let hw1 = match dice.roll() % 5 { 4 => rare[dice.roll() as usize % rare.len()] | if hw1 & 1 == 0 { hw1 & 0xf } else { hw1 & 0x7f & 0x78 }, 0 => 0xee00 | hw1 & 0xff, 1 => 0xe800 | hw1 & 0x7ff | 0x200, _ => hw1 };
                let hw2 = if hw1 >> 8 == 0xee { hw2 & 0xf0ff | 0xa00 } else if hw1 >> 4 == 0xe8d { hw2 & 0x1f | 0xf000 } else if hw1 >> 9 == 0x76 { hw2 & 0xf03f | 0xa00 } else if hw1 >> 4 == 0xfa9 { hw2 & 0x0f3f | 0xf080 } else if hw1 >> 4 == 0xfab { hw2 & 0x0f0f | 0xf080 } else if hw1 >> 8 == 0xfb && dice.roll() % 2 == 0 { hw2 & 0xff0f } else { hw2 };
                let i = decode(CODE + 2 * words.len() as u32, hw1, hw2);
                if !super::known(&i) {
                    continue;
                }
                // The common ones make way for the rest.
                if seen.get(&format!("{:?}", i.op)).is_some_and(|n| *n > round / 12) && dice.roll() % 64 != 0 {
                    continue;
                }
                words.push(hw1);
                if is_wide(hw1) {
                    words.push(hw2);
                }
                ops.push(i);
            }
            let mut start = Cpu::new(0);
            for r in 0..15 {
                start.r[r] = match dice.roll() % 4 {
                    0 => dice.roll(),
                    1 => dice.roll() % 70,
                    2 => DATA + dice.roll() % 0x8000 | 1,
                    _ => DATA + (dice.roll() % 0x8000 & !3),
                };
            }
            for s in &mut start.s {
                *s = match dice.roll() % 12 {
                    0 => dice.roll() & 0x807f_ffff, // too small for FZ
                    1 => 0,
                    _ => ((dice.roll() as i32 % 100_000) as f32 / 64.0).to_bits(),
                };
            }
            let f = dice.roll();
            [start.n, start.z, start.c, start.v] = [0, 1, 2, 3].map(|b| f >> b & 1 == 1);
            // As both firmwares set it: tiny numbers count as zero.
            start.fpscr = 1 << 24 | f & 0xf000_0000;
            start.pc = CODE;
            for bus in [&mut plain, &mut quick] {
                for (n, w) in words.iter().enumerate() {
                    bus.write16(CODE + 2 * n as u32, *w);
                }
                bus.write32(CODE + 2 * words.len() as u32, 0xde00_de00); // UDF ends the block
            }
            let budget = 1 + dice.roll() as u64 % 5;
            let mut b = start.clone();
            let ran = quick.run_translated(&mut b, false, budget);
            let mut a = start.clone();
            for _ in 0..ran {
                a.step(&mut plain);
            }
            assert!(a.stop.is_none(), "{ops:x?}");
            let same = {
                let ((r, f, m, s), (r2, f2, m2, s2)) = (state(&a), state(&b));
                // The sign of a number that isn't one may differ.
                let nan = |x: u32| f32::from_bits(x).is_nan();
                (f, m) == (f2, m2) && r.iter().chain(&s).zip(r2.iter().chain(&s2)).all(|(x, y)| x == y || nan(*x) && nan(*y))
            };
            assert!(same, "round {round}: {ran} of {budget}, {words:04x?} {ops:x?}\nbefore {:x?}\ninterpreted {:x?}\ntranslated  {:x?}", state(&start), state(&a), state(&b));
            for i in &ops[..(ran as usize).min(ops.len())] {
                *seen.entry(format!("{:?}", i.op)).or_default() += 1;
            }
            if round % 512 == 0 {
                assert!(plain.slice(DATA, 0x1_0000) == quick.slice(DATA, 0x1_0000), "RAM differs by round {round}");
            }
            for bus in [&mut plain, &mut quick] {
                bus.write32(CODE + 0x100, 0);
            }
        }
        assert!(seen.len() > 95 && seen.values().all(|n| *n > 20), "{} {seen:?}", seen.len());
    }
}
