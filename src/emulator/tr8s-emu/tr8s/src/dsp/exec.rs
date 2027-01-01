//! What each DSP operation does. Ported from roland-plugout-reveng's `dspcore.h` (MIT, see
//! LICENSE-roland-plugout-reveng), where the arithmetic was measured on real chips.
//!
//! One shortcut: multiply-accumulates are summed in doubles, not exactly, which can differ in the
//! last bit about once in a thousand.

use super::decode::{Insn, Op, Sum, Term, decode};
use super::delay::{Delay, Tap};
use super::jit::{self, Jit};
use super::live::{self, Word};
use super::usb;

const RING: usize = 0x800;
const TURNS: f64 = 16384.0;
pub const DSPS: usize = 6;
/// The largest number a register holds, 29 bits of 2^-20.
const LARGEST: f64 = 512.0 - 1.0 / 1_048_576.0;

/// Bits of a double that survive the DSP's 29-bit mantissa, by exponent.
pub static KEEP: [u64; 2048] = keep();

const fn keep() -> [u64; 2048] {
    let mut t = [u64::MAX; 2048];
    let mut i = 0;
    while i < 2048 {
        let e = i as i32 - 1023;
        if e < 9 {
            let s = if e + 7 < 0 { 0 } else if (e + 7) >> 2 > 3 { 3 } else { (e + 7) >> 2 };
            let drop = 20 + 4 * s - e;
            t[i] = if drop <= 0 { u64::MAX } else if drop > 52 { 1 << 63 } else { u64::MAX << drop };
        }
        i += 1;
    }
    t
}

#[inline(always)]
pub fn quant(v: f64) -> f64 {
    let b = v.to_bits();
    f64::from_bits(b & KEEP[(b >> 52) as usize & 0x7ff])
}

const EXP_ROM: [u32; 26] = [
    0x18, 0x41, 0xb2, 0x1e3, 0x522, 0xdf3, 0x25ec, 0x6715, 0x11835, 0x2f9af, 0x81679, 0x15fc21, 0x3bc2d7,
    0xa27290, 0x1b993fe, 0x4b0556e, 0xcbed866, 0x222a5554, 0x25e2d58d, 0x30000000, 0x42b7e151, 0x4763992e,
    0x5415e5bf, 0x63699205, 0x69469c4c, 0x7936dc56,
];

const ROOT_ROM: [u16; 48] = [
    504, 490, 476, 464, 452, 442, 432, 422, 414, 406, 398, 391, 384, 377, 371, 365, 359, 354, 349, 344, 339, 334,
    330, 326, 322, 318, 314, 311, 307, 304, 300, 297, 294, 291, 288, 285, 283, 280, 277, 275, 272, 270, 268, 266,
    263, 261, 259, 257,
];

pub fn base_of(v: f64) -> i64 {
    (v * TURNS) as i64
}

/// `exp_rom` of -20 to 7, for translated code.
#[cfg_attr(not(all(target_arch = "aarch64", target_os = "macos")), allow(dead_code))]
pub fn exp_table() -> *const f64 {
    static TABLE: std::sync::OnceLock<[f64; 28]> = std::sync::OnceLock::new();
    TABLE.get_or_init(|| std::array::from_fn(|i| exp_rom(i as f64 - 20.0))).as_ptr()
}

fn exp_rom(n: f64) -> f64 {
    match n as i64 + 19 {
        i if i < 0 => 0.0,
        i if i >= 26 => 536_870_911.0 / 1_048_576.0,
        i => super::decode::raw(EXP_ROM[i as usize]),
    }
}

fn reciprocal_seed(m: f64) -> f64 {
    let k = (((m - 0.5) * 128.0) as i32).min(63);
    (4096.0 / (0.5 + (2 * k + 1) as f64 / 256.0) + 0.5).floor() / 4096.0
}

fn frexp(v: f64) -> (f64, i32) {
    if v == 0.0 || !v.is_finite() {
        return (v, 0);
    }
    let e = (v.to_bits() >> 52 & 0x7ff) as i32 - 1022;
    (v * 2f64.powi(-e), e)
}

pub fn modulo(v: f64, m: f64) -> f64 {
    let r = v.rem_euclid(m);
    if r == m { 0.0 } else { r }
}

fn copysign(v: f64, s: f64) -> f64 {
    v.copysign(s)
}

/// What a DSP passes to the others during one sample.
#[derive(Default)]
pub struct Outbox {
    /// Bus words: the DSP they are for, where, and the value.
    bus: Vec<(u8, u16, f64)>,
    /// Words of the window a pair of DSPs share.
    pair: Vec<(u16, f64)>,
}

/// One DSP's view of what lies between them. Everything another DSP sends arrives a sample later,
/// so each can run a whole sample without waiting for the others.
pub struct Shared {
    /// Bank 3. The last pair has its first `COMMON` words in common; see `trade`.
    pub io: Vec<f64>,
    pub bus: Vec<f64>,
    pub pair: Vec<f64>,
    /// Bank 7's USB audio words. Only the last DSP uses them.
    pub usb: usb::Port,
    /// For the sample being run and, while the others still read it, the one before.
    pub out: Outbox,
}

/// Where a bus word goes: a store at 0x8600 and up to both DSPs of the next pair, one below 0x8400
/// back to the pair before.
pub fn bus_targets(from: usize, at: usize) -> [Option<(usize, usize)>; 2] {
    let (at, next) = (at & 0x7ff, 2 * (from / 2 + 1));
    if at >= 0x600 && next < DSPS {
        let i = (from & 1) * 0x200 + (at & 0x1ff);
        [Some((next, i)), Some((next + 1, i))]
    } else if at < 0x400 && from >= 2 {
        [Some(((from / 2 - 1) * 2 + (at >> 9), 0x600 + (at & 0x1ff))), None]
    } else {
        [None; 2]
    }
}

/// Words of bank 3 that DSP4 and DSP5 share, the outputs among them.
///
/// Confirmed by The Construct OS, whose sound goes this way: DSP4 passes 0x40 to 0x42 to DSP5, gets 0x44 to 0x47 back, and
/// writes the outputs, which DSP5 does in v3.00. Guess: that the words between are shared as well, and that no other DSP
/// shares them. v3.00 was only seen to write the outputs.
pub const COMMON: usize = 0xc0;

/// What the last pair has in common in bank 3 after a sample. Each has its own copy while it runs, so that it
/// doesn't matter which goes first: what one stores, the other sees a sample later. `before` is how they stood then.
///
/// The delay is a guess, made to fit how everything else passes between DSPs here; on the chip a word may arrive within
/// the sample. So is DSP5's coming first when both change a word, which neither v3.00 nor The Construct OS was seen to do.
pub fn trade(pair: &mut [Shared], before: &mut [f64; COMMON]) {
    let [a, b] = pair else { unreachable!() };
    let (a, b) = (&mut a.io[..COMMON], &mut b.io[..COMMON]);
    for ((a, b), before) in a.iter_mut().zip(b).zip(before) {
        let now = if *b != *before { *b } else { *a };
        (*a, *b, *before) = (now, now, now);
    }
}

impl Shared {
    pub fn new() -> Self {
        Shared { io: vec![0.0; 0x2000], bus: vec![0.0; RING], pair: vec![0.0; 0x400], usb: Default::default(), out: Outbox::default() }
    }

    fn send(&mut self, from: usize, at: usize, v: f64) {
        for (to, i) in bus_targets(from, at).into_iter().flatten() {
            self.out.bus.push((to as u8, i as u16, v));
        }
    }

    /// Takes in what DSP `from` sent during the last sample; `n` is the DSP this belongs to.
    pub fn receive(&mut self, n: usize, from: usize, sent: &Outbox) {
        for &(to, i, v) in &sent.bus {
            if to as usize == n {
                self.bus[i as usize] = v;
            }
        }
        if from / 2 == n / 2 {
            for &(i, v) in &sent.pair {
                self.pair[i as usize] = v;
            }
        }
    }
}

impl Outbox {
    pub fn clear(&mut self) {
        self.bus.clear();
        self.pair.clear();
    }
}

pub struct Core {
    pub n: usize,
    pub regs: [f64; 8],
    pub flags: u32,
    pub pending: (u32, u32),
    /// Address registers 4 to 7, in units of 1/16384.
    pub h: [f64; 8],
    /// The same as whole words.
    pub bases: [u32; 8],
    /// In live mode, where the next bus word for the pair after this one and the pair before is
    /// noted; see `live.rs`.
    pub sent: [*mut Word; 2],
    /// In live mode, the window this one's pair shares; null otherwise.
    pub window: *mut f64,
    /// Kept for translated code: how many instructions it may still run, its calls, the ways to
    /// other blocks and out, and what it sets aside while calling back.
    pub budget: i32,
    pub depth: u32,
    pub stack: [u32; 8],
    pub table: *const usize,
    pub leave: usize,
    pub spare_flags: [u32; 2],
    pub spare: [f64; 8],
    /// The page of bank 2 this sample uses, and bank 3.
    pub page: *mut f64,
    pub io: *mut f64,
    /// All registers after a unit that translated code left to `outcome`.
    pub out: [f64; 8],
    pub jit: Option<Jit>,
    pub bank0: Vec<f64>,
    pub bank1: Vec<f64>,
    bank2: [Vec<f64>; 2],
    pub delay: Delay,
    pub bank5: Vec<f64>,
    /// Bank 6: the envelope block's current values.
    pub params: Vec<f64>,
    /// This sample's own writes to the pair window, visible before the partner sees them.
    own_pair: Vec<(u64, f64)>,
    /// Scratch of the running instruction: each unit's result, for the flags, and what it writes.
    results: [Result; 16],
    writes: Writes,
    pub t: u64,
    /// When the section with its signals at each multiple of 256 should run next.
    pub due: [u64; 8],
    code: Vec<Option<Box<Insn>>>,
    pub executed: u64,
    /// How many of them translated code left to the interpreter.
    pub interpreted: u64,
    /// Which operations with no known meaning have run, by word and address.
    pub unknown: std::collections::BTreeMap<(u16, u16), u64>,
    pub fault: Option<String>,
    /// Samples to list every instruction of, with the registers after it.
    pub trace: std::ops::Range<u64>,
    /// Only these addresses, or everything when empty.
    pub trace_at: Vec<usize>,
    /// Where a sum first left the number range, by address: sample and count.
    pub overflows: std::collections::BTreeMap<u16, (u64, u64)>,
}

/// Register writes of one instruction, made together at its end: every unit reads the old values.
struct Writes {
    at: [(u8, f64); 16],
    n: usize,
}

impl Writes {
    #[inline(always)]
    fn set(&mut self, reg: usize, v: f64) {
        self.at[self.n & 15] = (reg as u8 & 7, v);
        self.n += 1;
    }
}

#[derive(Default, Clone, Copy)]
struct Result {
    v: f64,
    zero: bool,
}

// The table belongs to the core's own translator, the links to the cluster the core is part of.
unsafe impl Send for Core {}

impl Core {
    pub fn new(n: usize) -> Self {
        Core {
            n,
            regs: [0.0; 8],
            flags: 1,
            pending: (0, 0),
            h: [0.0; 8],
            bases: [0; 8],
            sent: [std::ptr::null_mut(); 2],
            window: std::ptr::null_mut(),
            budget: 0,
            depth: 0,
            stack: [0; 8],
            table: std::ptr::null(),
            leave: 0,
            spare_flags: [0; 2],
            spare: [0.0; 8],
            page: std::ptr::null_mut(),
            io: std::ptr::null_mut(),
            out: [0.0; 8],
            jit: Jit::new(),
            due: [0; 8],
            bank0: vec![0.0; RING],
            bank1: vec![0.0; RING],
            bank2: [vec![0.0; 0x2000], vec![0.0; 0x2000]],
            delay: Delay::default(),
            bank5: vec![0.0; 0x400],
            params: vec![0.0; 0x2000],
            results: [Result::default(); 16],
            writes: Writes { at: [(0, 0.0); 16], n: 0 },
            own_pair: vec![(u64::MAX, 0.0); 0x400],
            t: 0,
            code: vec![None; 0x8000],
            executed: 0,
            interpreted: 0,
            unknown: Default::default(),
            fault: None,
            trace: 0..0,
            trace_at: vec![],
            overflows: Default::default(),
        }
    }

    /// Forgets decoded instructions that could include the halfword at `at`.
    pub fn changed(&mut self, at: usize) {
        for i in at.saturating_sub(31)..=at.min(self.code.len() - 1) {
            self.code[i] = None;
        }
        if let Some(jit) = &mut self.jit {
            jit.changed(at);
        }
    }

    fn ring(&self, a: usize) -> usize {
        a.wrapping_sub(self.t as usize) & (RING - 1)
    }

    pub fn load(&self, s: &Shared, bank: usize, at: usize) -> f64 {
        match bank {
            0 => self.bank0[self.ring(at)],
            1 => self.bank1[self.ring(at)],
            2 => self.bank2[self.t as usize & 1][at],
            3 => s.io[at],
            4 => s.bus[at & 0x7ff],
            5 if at & 0x7ff < 0x400 => self.bank5[at & 0x3ff],
            // The window outlives live mode: it belongs to the same cluster.
            5 if !self.window.is_null() => unsafe { *self.window.add(at & 0x3ff) },
            5 => match self.own_pair[at & 0x3ff] {
                (t, v) if t == self.t => v,
                _ => s.pair[at & 0x3ff],
            },
            6 => self.params[at],
            7 if at == usb::PORT => s.usb.load(),
            // 0x0043 looks like a count of the time used this sample.
            _ => 0.0,
        }
    }

    pub fn store(&mut self, s: &mut Shared, bank: usize, at: usize, v: f64) {
        match bank {
            0 => {
                let i = self.ring(at);
                self.bank0[i] = v;
            }
            1 => {
                let i = self.ring(at);
                self.bank1[i] = v;
            }
            2 => self.bank2[self.t as usize & 1][at] = v,
            3 => s.io[at] = v,
            4 if !self.window.is_null() => {
                if let Some((back, word)) = live::address(self.n, at) {
                    unsafe {
                        *self.sent[back] = Word { at: word, value: v };
                        self.sent[back] = self.sent[back].add(1);
                    }
                }
            }
            4 => s.send(self.n, at, v),
            5 if at & 0x7ff < 0x400 => self.bank5[at & 0x3ff] = v,
            5 if !self.window.is_null() => unsafe { *self.window.add(at & 0x3ff) = v },
            5 => {
                self.own_pair[at & 0x3ff] = (self.t, v);
                s.out.pair.push(((at & 0x3ff) as u16, v));
            }
            6 => self.params[at] = v,
            7 if at == usb::PORT => s.usb.store(v),
            _ => {}
        }
    }

    #[inline(always)]
    fn move_word(&mut self, s: &mut Shared, reg: u8, bank: usize, at: usize) {
        if reg < 8 {
            let v = self.load(s, bank, at & 0x1fff);
            self.writes.set(reg as usize, v);
        } else {
            self.store(s, bank, at & 0x1fff, self.regs[reg as usize - 8]);
        }
    }

    fn base(&self, h: usize) -> usize {
        self.bases[h] as usize
    }

    pub fn set_address(&mut self, h: usize, v: f64) {
        self.h[h] = v;
        self.bases[h] = base_of(v) as u32;
    }

    /// Runs everything for one sample: the main program, the sections it calls, the closing.
    /// `tasks` sets the flags sections are called under.
    pub fn sample(&mut self, s: &mut Shared, words: &dyn Fn(usize) -> u16, tasks: u32) {
        if self.fault.is_some() {
            return;
        }
        let mut pc = 0usize;
        let mut stack = [0usize; 8];
        let mut depth = 0;
        self.flags = self.flags & 0x00ff_ffff | (tasks & 0xff) << 24 | 1;
        if self.jit.is_some() && !self.trace.contains(&self.t) {
            return self.sample_translated(s, words);
        }
        let mut code = std::mem::take(&mut self.code);
        for _ in 0..4000 {
            let slot = &mut code[pc & 0x7fff];
            let insn = match slot {
                Some(i) => &**i,
                None => {
                    slot.insert(fetch(words, pc))
                }
            };
            let mut next = pc + insn.len as usize;
            if insn.bad {
                self.fault = Some(format!("DSP{} doesn't know the instruction {:04x} at {:04x}", self.n, words(pc), pc * 2));
                self.code = code;
                return;
            }
            let mut finished = false;
            match self.run(s, insn, pc) {
                Flow::Next => {}
                Flow::Go(to) => next = to,
                Flow::Call(to) => {
                    if depth < stack.len() {
                        stack[depth] = next;
                        depth += 1;
                        next = to;
                    }
                }
                Flow::Return if depth > 0 => {
                    depth -= 1;
                    next = stack[depth];
                }
                Flow::Return | Flow::Halt => finished = true,
            }
            if self.trace.contains(&self.t) && (self.trace_at.is_empty() || self.trace_at.contains(&(pc * 2))) {
                let regs = self.regs.map(|r| format!("{r:.6}")).join(" ");
                eprintln!("dsp{} {} {:04x} {:08x} {regs}", self.n, self.t, pc * 2, self.flags);
            }
            self.executed += 1;
            if finished {
                self.end();
                self.code = code;
                return;
            }
            pc = next;
        }
        self.code = code;
        self.fault = Some(format!("DSP{} didn't finish its sample (at {:04x})", self.n, pc * 2));
    }

    fn end(&mut self) {
        self.delay.sample(self.t, &mut self.bank2[self.t as usize & 1]);
        self.t += 1;
    }

    fn sample_translated(&mut self, s: &mut Shared, words: &dyn Fn(usize) -> u16) {
        let mut jit = self.jit.take().unwrap();
        let mut pc = 0;
        (self.budget, self.depth) = (4000, 0);
        (self.page, self.io) = (self.bank2[self.t as usize & 1].as_mut_ptr(), s.io.as_mut_ptr());
        loop {
            if jit.blocks[pc].is_none() && !jit.compile(self.n, pc, |at| fetch(words, at)) {
                self.fault = Some(format!("DSP{} doesn't know the instruction {:04x} at {:04x}", self.n, words(pc), pc * 2));
                break;
            }
            let exit = unsafe { jit.run(pc, self, s) };
            if self.budget < 0 {
                self.fault = Some(format!("DSP{} didn't finish its sample (at {:04x})", self.n, pc * 2));
                break;
            }
            if matches!(exit >> 16, jit::RETURN | jit::HALT) {
                self.end();
                break;
            }
            pc = exit as usize & 0x7fff;
        }
        self.executed += (4000 - self.budget) as u64;
        self.jit = Some(jit);
    }

    /// One instruction for translated code, with how it ends in that code's terms.
    pub fn step(&mut self, s: &mut Shared, insn: &Insn, pc: usize) -> u32 {
        self.interpreted += 1;
        match self.run(s, insn, pc) {
            Flow::Next => (pc + insn.len as usize) as u32 & 0xffff,
            Flow::Go(to) => to as u32,
            Flow::Call(to) => jit::CALL << 16 | to as u32,
            Flow::Return => jit::RETURN << 16,
            Flow::Halt => jit::HALT << 16,
        }
    }

    #[inline]
    fn run(&mut self, s: &mut Shared, insn: &Insn, pc: usize) -> Flow {
        let mut skip = 0u32;
        for c in &insn.conds {
            let holds = (self.flags >> c.flag & 1 == 1) != c.not;
            skip |= c.skip[!holds as usize];
        }
        self.writes.n = 0;
        let mut done = 0u32;
        let mut set = (0u32, 0u32);
        let mut flow = Flow::Next;
        for (i, &(ref op, unit)) in insn.ops.iter().enumerate() {
            if skip >> i & 1 == 1 {
                continue;
            }
            match *op {
                Op::Sum(ref sum) => {
                    let v = self.sum(sum);
                    self.finish(sum.d, unit, pc, v);
                    done |= 1 << unit;
                }
                Op::Product { d, p, ref q, ref t } => {
                    let v = self.regs[p as usize & 7] * self.term(q) + self.term(t);
                    self.finish(d, unit, pc, v);
                    done |= 1 << unit;
                }
                Op::Products { d, p, r, ref q, ref s } => {
                    let v = self.regs[p as usize & 7] * self.term(q) + self.regs[r as usize & 7] * self.term(s);
                    self.finish(d, unit, pc, v);
                    done |= 1 << unit;
                }
                Op::Idle => done |= 1 << unit,
                Op::Newton { w } => {
                    self.special(unit, w, |c| newton(w, &c.regs, &mut c.writes));
                    done |= 1 << unit;
                }
                Op::B { w, y } => {
                    self.special(unit, w, |c| c.unit_b(w, y));
                    done |= 1 << unit;
                }
                Op::Jump { to, call, flag, not } => {
                    if (self.flags >> flag & 1 == 1) != not {
                        flow = if call { Flow::Call(to as usize) } else { Flow::Go(to as usize) };
                    }
                }
                Op::Return => flow = Flow::Return,
                Op::Halt => flow = Flow::Halt,
                Op::Address { h, reg, value } => {
                    self.set_address(h as usize, if reg < 8 { modulo(self.regs[reg as usize], 512.0) } else { value });
                }
                Op::Mem { reg, at } => self.move_word(s, reg, at as usize >> 13, at as usize & 0x1fff),
                Op::Section { reg, at } => {
                    let (bank, at) = (at as usize >> 13, at as usize & 0x1fff);
                    // Signals sit above register 5, parameters above register 4.
                    let at = if bank < 2 { self.base(5) + (at & 0x3ff) } else { self.base(4) + at };
                    self.move_word(s, reg, bank, at);
                }
                Op::Mailbox { reg, h, at } => {
                    let at = self.base(h as usize) + at as usize;
                    self.move_word(s, reg, 1, at);
                }
                Op::Ring { reg, at } => {
                    let at = self.base(6) + at as usize;
                    self.move_word(s, reg, 0, at);
                }
                Op::Table { reg, h, at } => {
                    let at = if h == 0 { 0 } else { self.base(h as usize) } + at as usize;
                    self.move_word(s, reg, 5, at & 0x7ff);
                }
                Op::Flags { group, unit } => {
                    if group != 0 && done >> unit & 1 == 1 {
                        let r = self.results[unit as usize & 15];
                        let n = r.v < 0.0;
                        let bits = !r.zero as u32
                            | (!n as u32) << 1
                            | ((r.v.abs() < 512.0) as u32) << 2
                            | ((n || r.zero) as u32) << 3;
                        let sh = 4 * group as u32;
                        set = (set.0 | 0xf << sh, set.1 & !(0xf << sh) | bits << sh);
                    }
                }
                Op::Tap { reg, large, to } => {
                    self.tap(large, to as usize, self.regs[reg as usize & 7]);
                }
                Op::Unknown { w } => *self.unknown.entry((w, pc as u16)).or_default() += 1,
            }
        }
        // Flags reach the condition words one instruction late.
        self.flags = self.flags & !self.pending.0 | self.pending.1;
        self.pending = set;
        for &(reg, v) in &self.writes.at[..self.writes.n.min(16)] {
            self.regs[reg as usize & 7] = v;
        }
        flow
    }

    #[inline(always)]
    fn term(&self, t: &Term) -> f64 {
        t.imm + t.sign * self.regs[t.reg as usize & 7]
    }

    fn sum(&self, k: &Sum) -> f64 {
        let h = if k.h != 0 { self.h[k.h as usize & 7] } else { 0.0 };
        self.term(&k.p) * self.term(&k.q) + self.term(&k.r) * self.term(&k.s) + self.term(&k.t) + self.term(&k.u) + h
    }

    /// Rounds a sum and sets it aside for its register and the flags.
    #[inline(always)]
    fn finish(&mut self, d: u8, unit: u8, pc: usize, v: f64) {
        if v.abs() >= 512.0 {
            return self.overflow(d, unit, pc, v);
        }
        let v = quant(v);
        self.writes.set(d as usize, v);
        self.results[unit as usize & 15] = Result { v, zero: v == 0.0 };
    }

    /// A sum of unit A or the multiplier that is too large stops at the largest number. The flags see the whole sum.
    /// libre-tr8s says so of the TR-8S, without its measurements; roland-plugout-reveng measured the remainder of 512
    /// on a SYSTEM-8 and a SYSTEM-1. See docs/hardware.md.
    #[cold]
    #[inline(never)]
    fn overflow(&mut self, d: u8, unit: u8, pc: usize, whole: f64) {
        self.overflows.entry(pc as u16).or_insert((self.t, 0)).1 += 1;
        self.writes.set(d as usize, whole.clamp(-LARGEST, LARGEST));
        self.results[unit as usize & 15] = Result { v: whole, zero: false };
    }

    /// Runs a unit that may write several registers and leaves its flags' value.
    #[inline(always)]
    fn special(&mut self, unit: u8, w: u16, f: impl FnOnce(&mut Self) -> Option<Result>) {
        let first = self.writes.n;
        let forced = f(self);
        let d = w as usize >> 12 & 7;
        let mut v = self.regs[d];
        for (reg, x) in &mut self.writes.at[first.min(16)..self.writes.n.min(16)] {
            *x = quant(*x);
            if *reg as usize == d {
                v = *x;
            }
        }
        self.results[unit as usize & 15] = forced.unwrap_or(Result { v, zero: v == 0.0 });
    }

    /// Clears the signals of a section that didn't run last sample. Programs count on that when they are
    /// loaded: one mutes itself with a counter that only goes up from 0. What does it on
    /// the chip is a guess; the first instruction of every section, which has no other effect we
    /// know of, is where we do it.
    fn begin(&mut self) {
        let h = self.base(5);
        let due = &mut self.due[h >> 8 & 7];
        let fresh = *due != self.t;
        *due = self.t + 1;
        if fresh {
            self.silence();
        }
    }

    /// Clears the signals of the running section.
    pub fn silence(&mut self) {
        let h = self.base(5);
        for at in h..h + 0x100 {
            let i = self.ring(at);
            self.bank0[i] = 0.0;
        }
    }

    pub fn tap(&mut self, large: bool, to: usize, address: f64) {
        self.delay.taps.push(Tap { large, to: self.base(5) + to, address });
    }

    /// What unit B makes of `regs`, for translated code, in `out`.
    pub fn outcome(&mut self, w: u16, y: f64) {
        self.writes.n = 0;
        self.special(15, w, |c| c.unit_b(w, y));
        self.out = self.regs;
        for &(reg, v) in &self.writes.at[..self.writes.n.min(16)] {
            self.out[reg as usize & 7] = v;
        }
    }

    fn unit_b(&mut self, w: u16, imm: f64) -> Option<Result> {
        if w == 0xff71 {
            self.begin();
            return None;
        }
        let regs = &self.regs;
        let out = &mut self.writes;
        let (d, b, x) = (w as usize >> 12, w >> 8 & 15, w as usize >> 6 & 7);
        let (mode, y) = (w >> 4 & 3, w as usize & 15);
        let r = d & 7;
        if d >= 8 && b == 0xf {
            match w >> 6 & 3 {
                0 => special(w, regs, out),
                1 => match mode {
                    0 => out.set(r, regs[y & 7]),
                    2 if y >= 12 => out.set(r, modulo(regs[r] + self.h[y - 8], 512.0)),
                    1 if y == 12 => out.set(r, (self.t % (512 * 16384)) as f64 / TURNS),
                    1 => out.set(r, 0.0),
                    _ => {}
                },
                _ => {}
            }
            return None;
        }
        let y_value = if mode != 0 { imm } else if y & 8 != 0 { -regs[y & 7] } else { regs[y & 7] };
        let xv = regs[x];
        if d >= 8 && b == 0xe {
            let (dv, yr, neg) = (regs[r], regs[y & 7], y & 8 != 0);
            match w >> 6 & 3 {
                0 => return Some(Result { v: dv + y_value, zero: dv + y_value == 0.0 }),
                1 => out.set(r, y_value),
                2 if yr != 0.0 => {
                    // The compressor needs its threshold, in r1, as the numerator.
                    // roland-plugout-reveng has the divisor itself here, which would always give 1.
                    let n = regs[2 * mode as usize + neg as usize];
                    let (m, e) = frexp(yr.abs());
                    out.set(r, if e > -9 {
                        (n * copysign(2f64.powi(32 - e), yr)).floor() * 2f64.powi(-32)
                    } else {
                        0.0
                    });
                    out.set((d + 1) & 7, reciprocal_seed(m));
                    out.set(y & 7, m);
                }
                2 => {}
                _ => {
                    let wrap = |v: f64| modulo(v + 1.0, 2.0) - 1.0;
                    out.set(r, match (mode, neg) {
                        (0, true) => dv - yr,
                        (0, false) => dv + yr,
                        (1, true) => yr.clamp(-1.0, 1.0),
                        (1, false) => yr.abs(),
                        (2, true) => 1.0 - 2.0 * wrap(-yr - 1.5).abs(),
                        (2, false) => wrap(yr),
                        (_, true) => -yr,
                        (_, false) => noise(yr),
                    });
                }
            }
            return None;
        }
        if d < 8 && b & 0xe <= 0xa {
            let fixed = |v: f64| (v * 8_388_608.0).round_ties_even() as i64;
            let (xi, yi) = (fixed(xv), fixed(y_value));
            let v = match b & 0xe {
                0 => xi & yi,
                2 => !xi & yi,
                4 => xi | yi,
                6 => !xi | yi,
                8 => xi ^ yi,
                _ => !(xi ^ yi),
            };
            out.set(r, modulo(v as f64 / 8_388_608.0, 512.0));
            return None;
        }
        if d >= 8 && b & 0xe == 0xc {
            if mode == 0 && y >= 8 {
                // x times two to the power of a register: the end of the clap's exponential, whose
                // steps before it work out (n, 2^f / 3) for n + f. The bit crusher multiplies by 2^-28, which
                // drops all but a few bits, and then by 2^15 and 2^13.
                out.set(r, modulo(xv * 2f64.powf(regs[y & 7].floor().clamp(-64.0, 31.0)) + 512.0, 1024.0) - 512.0);
            } else if mode == 0 {
                let (m, e) = if xv == 0.0 { (0.0, -31) } else { frexp(xv) };
                out.set(r, m);
                out.set(y & 7, e as f64);
            } else {
                let sh = match mode {
                    1 => y as i32,
                    2 => -(y as i32),
                    _ => -16 - y as i32,
                };
                out.set(r, modulo((xv * 2f64.powi(sh + 32)).floor() * 2f64.powi(-32) + 512.0, 1024.0) - 512.0);
            }
            return None;
        }
        let v = match (d >= 8, b & 0xe) {
            (false, 0xc) => xv.abs() + y_value,
            (false, _) => y_value - xv.abs(),
            (true, 0) => xv.min(y_value),
            (true, 4) => xv.max(y_value),
            (true, 2) => (-xv).min(y_value),
            (true, 6) => (-xv).max(y_value),
            (true, 8) => xv.abs(),
            (true, 0xa) => y_value.abs(),
            _ => y_value,
        };
        out.set(r, v);
        (d >= 8 && b & 0xe <= 6).then(|| Result { v, zero: (if b & 2 != 0 { -xv } else { xv }) == y_value })
    }
}

fn fetch(words: &dyn Fn(usize) -> u16, pc: usize) -> Box<Insn> {
    let head = words(pc) as usize & 31;
    let body: Vec<u16> = (0..head.max(1)).map(|i| words(pc + i)).collect();
    let mut i = decode(&body);
    for (op, _) in &mut i.ops {
        if let Op::Jump { to, flag: flag @ 0xff, .. } = op {
            *to = to.wrapping_add((pc + head) as u16);
            *flag = 0;
        }
    }
    Box::new(i)
}

enum Flow {
    Next,
    Go(usize),
    Call(usize),
    Return,
    Halt,
}

/// The function splits: reciprocal, root, logarithm, exponential, floor and so on.
/// One step of a noise generator: a register of 29 bits that moves right and takes in the CRC-32
/// polynomial when a one falls out. It is held as -1 to 1, the top bit being the sign.
///
/// The polynomial was found by the spectrum and the level of a TR-8S's hats and claps, which only the
/// top bits decide; the low ones, and the length, are likely. The snare of pattern 7-01, which acts on
/// values above 0.85, shows the sign. roland-plugout-reveng measured
/// `(y mod 2) / 2`, but only with multiples of 1/8, from which a one never falls out. Leaving zero is a
/// guess: nothing in the firmware sets a first value.
fn noise(y: f64) -> f64 {
    let bits = (modulo(y, 2.0) * 268_435_456.0) as u32;
    let next = bits >> 1 ^ (bits & 1) * (0xedb8_8320 >> 3);
    let next = next.max(1) as f64 / 268_435_456.0;
    if next < 1.0 { next } else { next - 2.0 }
}

fn special(w: u16, regs: &[f64; 8], out: &mut Writes) {
    let (d, mode, y) = (w as usize >> 12 & 7, w >> 4 & 3, w as usize & 7);
    let v = regs[y];
    match (mode, w & 8 != 0) {
        (0, true) if v + 1.0 != 0.0 => {
            let (m, e) = frexp((v + 1.0) / 2.0);
            out.set(d, (v - 1.0) / 2.0 * 2f64.powi(-e));
            out.set(y, m);
            out.set((d + 1) & 7, reciprocal_seed(m));
        }
        (0, false) if v != 0.0 => {
            let (m, e) = frexp(v.abs());
            out.set(d, if e > -9 { copysign(2f64.powi(-e), v) } else { 0.0 });
            out.set((d + 1) & 7, reciprocal_seed(m));
            out.set(y, m);
        }
        (0, _) => {}
        (1, false) if v != 0.0 => {
            let (mut m, mut k) = (v.abs(), 0);
            while m >= 4.0 {
                m /= 4.0;
                k -= 1;
            }
            while m < 1.0 {
                m *= 4.0;
                k += 1;
            }
            out.set(y, m);
            out.set((d + 1) & 7, ROOT_ROM[(((m - 1.0) * 16.0) as usize).min(47)] as f64 / 512.0);
            out.set((d + 3) & 7, copysign(2f64.powi(-k), v));
        }
        (2, false) if v > 0.0 => {
            let e = (v / 0.75).log2().floor();
            out.set(d, e);
            out.set(y, v / 2f64.powi(e as i32));
        }
        (2, false) if v < 0.0 => {
            let e = ((v + 512.0) / 0.75).log2().floor();
            out.set(d, e);
            out.set(y, (v * 2f64.powi(32 - e as i32)).floor() * 2f64.powi(-32));
        }
        // Nothing to normalise: the exponent of the last bit. The exact value is a guess, but it has to be low.
        // The attack effect takes the logarithm of silence and limits it to -6.9.
        (2, false) => out.set(d, -32.0),
        (_, false) if mode == 1 => {}
        (1, true) => {
            out.set(d, exp_rom(v.floor()));
            out.set(y, v - v.floor());
        }
        (2, true) => out.set(d, if v == 0.0 { 0.0 } else { copysign(1.0, v) }),
        (_, true) => out.set(d, v.floor()),
        (_, false) => out.set(d, v.ceil()),
    }
}

fn newton(w: u16, regs: &[f64; 8], out: &mut Writes) -> Option<Result> {
    let (d, y) = (w as usize >> 12 & 7, w as usize & 7);
    if w >> 4 & 3 != 0 {
        out.set(d, quant(0.25 * regs[y] * regs[y]));
    } else {
        let e = regs[(d + 1) & 7];
        out.set(d, quant(regs[d] * e));
        out.set((d + 1) & 7, quant(2.0 - e * regs[y]));
        out.set(y, quant(e * regs[y]));
    }
    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn noise_is_even_and_halves_only_whole_steps() {
        // What roland-plugout-reveng measured.
        assert_eq!(noise(1.25), 0.625);
        assert_eq!(noise(-0.5), 0.75);
        let mut y = 0.0;
        let n = 100_000;
        let (mut sum, mut squares, mut next) = (0.0, 0.0, 0.0);
        for _ in 0..n {
            let last = y;
            y = noise(y);
            assert!((-1.0..1.0).contains(&y));
            sum += y;
            squares += y * y;
            next += y * last;
        }
        let n = n as f64;
        assert!((sum / n).abs() < 0.01 && (squares / n - 1.0 / 3.0).abs() < 0.01);
        // White: a sample says next to nothing about the one after.
        assert!((next / squares).abs() < 0.05, "{}", next / squares);
    }

    /// The registers after one instruction of unit B.
    fn after(w: u16, regs: [f64; 8]) -> [f64; 8] {
        let mut core = Core::new(0);
        core.regs = regs;
        core.unit_b(w, 0.0);
        let mut regs = regs;
        for &(reg, v) in &core.writes.at[..core.writes.n] {
            regs[reg as usize] = v;
        }
        regs
    }

    #[test]
    fn instrument_effects_get_what_they_need() {
        // The compressor divides its threshold, r1, by the level, r2 = 0.5 * 2^2.
        let r = after(0x8e8a, [9.0, 0.25, 2.0, 0.0, 0.0, 0.0, 0.0, 0.0]);
        assert_eq!((r[0], r[2]), (0.0625, 0.5));
        // The attack effect takes the logarithm of silence.
        assert!(after(0x9f26, [0.0; 8])[1] < -10.0);
        // The bit crusher shifts r2 by r6 = 15.
        assert_eq!(after(0xac8e, [0.0, 0.0, 2f64.powi(-28), 0.0, 0.0, 0.0, 15.0, 0.0])[2], 2f64.powi(-13));
    }

    /// Registers and flags after one sample of a program, translated or not.
    fn ran(program: &[u16], regs: [f64; 8], translate: bool, live: bool) -> ([f64; 8], u32) {
        let mut core = Core::new(0);
        match &mut core.jit {
            Some(jit) if translate => jit.set_live(live),
            jit => *jit = None,
        }
        core.regs = regs;
        core.sample(&mut Shared::new(), &|at| program.get(at).copied().unwrap_or(0), 0);
        assert_eq!(core.fault, None);
        (core.regs, core.flags >> 4 & 15)
    }

    #[test]
    fn sums_too_large_stop_at_the_largest_number() {
        assert_eq!(quant(511.999_999_9), LARGEST);
        assert_eq!(super::super::decode::raw(0x7fff_ffff), LARGEST);
        // Each sets flags, which take effect after the next instruction, r7 = r7.
        let next = [0x48 << 5 | 2, 0x7c47, 0];
        let sum = [&[0xc0 << 5 | 3, 0x2c01, 0x99b1][..], &next].concat(); // r2 = r0 + r1
        let mac = [&[0xa0 << 5 | 4, 0x2401, 0x99b1, 0x0004][..], &next].concat(); // r2 = r0 * r1 + r4
        // Not zero, not negative, in range, zero or negative: from bit 0 up.
        let (over, under, inside) = (0b0011, 0b1001, 0b0111);
        for (program, a, b, c, want, flags) in [
            (&sum, 300.0, 300.0, 0.0, LARGEST, over),
            (&sum, -300.0, -300.0, 0.0, -LARGEST, under),
            (&sum, 256.0, 256.0, 0.0, LARGEST, over),
            (&sum, 400.0, 100.0, 0.0, 500.0, inside),
            (&mac, 30.0, 30.0, 0.0, LARGEST, over),
            (&mac, -30.0, 30.0, 0.0, -LARGEST, under),
            // Only the whole sum counts, not the product on the way.
            (&mac, 30.0, 30.0, -500.0, 400.0, inside),
        ] {
            let regs = [a, b, 0.0, 0.0, c, 0.0, 0.0, 0.0];
            for (translate, live) in [(false, false), (true, false), (true, true)] {
                let (after, set) = ran(program, regs, translate, live);
                assert_eq!((after[2], set), (want, flags), "{a} {b} {c}, translated {translate}, live {live}");
            }
        }
    }
}
