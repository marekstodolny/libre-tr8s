//! Cortex-M4F core: registers, exceptions, NVIC and SysTick.
//!
//! Instruction execution is in `exec.rs`. Timing is approximate: one cycle per instruction.
use crate::bus::Bus;

pub const EXC_NMI: usize = 2;
pub const EXC_HARD: usize = 3;
pub const EXC_USAGE: usize = 6;
pub const EXC_SVC: usize = 11;
pub const EXC_PENDSV: usize = 14;
pub const EXC_SYSTICK: usize = 15;
const EXCEPTIONS: usize = 256;

/// Why a core can't go on.
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Stop {
    /// An instruction we don't know.
    Undefined { pc: u32, hw1: u16, hw2: u16 },
    /// Often the firmware's own failed check.
    Breakpoint { pc: u32, imm: u32 },
    /// An exception was taken with no usable vector.
    BadVector { exception: usize, pc: u32 },
    /// It jumped to where there is no memory.
    BadPc { pc: u32, lr: u32 },
}

/// 256 bits, for exception state.
#[derive(Clone, Default)]
pub struct Bits(pub [u64; 4]);

impl Bits {
    pub fn get(&self, i: usize) -> bool {
        self.0[i >> 6] >> (i & 63) & 1 == 1
    }
    pub fn set(&mut self, i: usize, on: bool) {
        let m = 1u64 << (i & 63);
        if on { self.0[i >> 6] |= m } else { self.0[i >> 6] &= !m }
    }
    /// The 32 bits for external interrupts `32 * n ..`, which start at exception 16.
    fn irq_word(&self, n: usize) -> u32 {
        (0..32).filter(|b| n * 32 + b + 16 < EXCEPTIONS && self.get(n * 32 + b + 16)).fold(0, |a, b| a | 1 << b)
    }
}

/// Alternative priority widths for controlled scheduling experiments.
/// The width implemented in the target silicon is still an open question.
#[cfg(feature = "probe")]
#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
pub enum PriorityBits {
    #[default]
    Four,
    Five,
}

#[cfg_attr(any(test, feature = "probe"), derive(Clone))]
pub struct Cpu {
    #[cfg(feature = "probe")]
    pub(crate) private_log: Option<Vec<crate::probe::SystemAccess>>,
    /// Configure before the first instruction, on both cores.
    #[cfg(feature = "probe")]
    pub priority_bits: PriorityBits,
    pub id: usize,
    /// r0-r15, then a sink for discarded results. r15 holds pc + 4 during execution. The rest is unused: with 32, five
    /// bits always fit.
    pub r: [u32; 32],
    pub pc: u32,
    pub next: u32,
    pub other_sp: u32,
    pub n: bool,
    pub z: bool,
    pub c: bool,
    pub v: bool,
    pub q: bool,
    pub ge: u8,
    pub it: u8,
    pub in_it: bool,
    pub s: [u32; 32],
    pub fpscr: u32,
    pub control: u32,
    pub primask: bool,
    pub faultmask: bool,
    pub basepri: u8,
    pub ipsr: usize,

    pub vtor: u32,
    pub aircr: u32,
    pub scr: u32,
    pub ccr: u32,
    pub shcsr: u32,
    pub cpacr: u32,
    pub fpccr: u32,
    pub fpcar: u32,
    pub fpdscr: u32,
    pub cfsr: u32,
    prio: [u8; EXCEPTIONS],
    enabled: Bits,
    pending: Bits,
    /// Interrupt lines currently held high by devices.
    level: Bits,
    active: Vec<usize>,
    /// Something changed that may let an exception be taken, or the core sleeps or has stopped.
    pub check: bool,

    pub syst_ctrl: u32,
    pub syst_load: u32,
    /// Cycle at which SysTick next wraps.
    pub syst_due: u64,

    pub cycles: u64,
    /// Until when nothing but this core runs, for `skip.rs`. 0 when every instruction is to run.
    pub(crate) skip_to: u64,
    /// How many turns `skip.rs` has left out: of waits that give up, bytes copied from the boot flash, and waits
    /// for a flag.
    pub skipped: [u64; 3],
    pub sleeping: bool,
    pub waiting_event: bool,
    pub event: bool,
    pub excl: Option<u32>,
    pub stop: Option<Stop>,
    pub held_in_reset: bool,
    /// Exceptions taken, by number.
    pub taken: Box<[u64; EXCEPTIONS]>,
    /// Recent branch targets, for diagnosing a stop.
    pub trail: [u32; 64],
    pub trail_at: usize,
}

impl Cpu {
    pub fn new(id: usize) -> Self {
        Cpu {
            #[cfg(feature = "probe")]
            private_log: None,
            #[cfg(feature = "probe")]
            priority_bits: PriorityBits::default(),
            id,
            r: [0; 32],
            pc: 0,
            next: 0,
            other_sp: 0,
            n: false,
            z: false,
            c: false,
            v: false,
            q: false,
            ge: 0,
            it: 0,
            in_it: false,
            s: [0; 32],
            fpscr: 0,
            control: 0,
            primask: false,
            faultmask: false,
            basepri: 0,
            ipsr: 0,
            vtor: 0,
            aircr: 0,
            scr: 0,
            ccr: 0x200,
            shcsr: 0,
            cpacr: 0,
            fpccr: 0xc000_0000,
            fpcar: 0,
            fpdscr: 0,
            cfsr: 0,
            prio: [0; EXCEPTIONS],
            enabled: Bits::default(),
            pending: Bits::default(),
            level: Bits::default(),
            active: vec![],
            check: false,
            syst_ctrl: 0,
            syst_load: 0,
            syst_due: u64::MAX,
            cycles: 0,
            skip_to: 0,
            skipped: [0; 3],
            sleeping: false,
            waiting_event: false,
            event: false,
            excl: None,
            stop: None,
            held_in_reset: false,
            taken: Box::new([0; EXCEPTIONS]),
            trail: [0; 64],
            trail_at: 0,
        }
    }

    pub fn start(&mut self, sp: u32, entry: u32) {
        self.r[13] = sp & !3;
        self.r[14] = 0xffff_ffff;
        self.pc = entry & !1;
        self.held_in_reset = false;
    }

    pub fn idle(&self) -> bool {
        self.held_in_reset || self.stop.is_some() || (self.sleeping && !self.check)
    }

    // ---- Status registers ---------------------------------------------------------------------

    pub fn apsr(&self) -> u32 {
        (self.n as u32) << 31
            | (self.z as u32) << 30
            | (self.c as u32) << 29
            | (self.v as u32) << 28
            | (self.q as u32) << 27
            | (self.ge as u32) << 16
    }

    pub fn set_apsr(&mut self, x: u32) {
        self.n = x >> 31 & 1 == 1;
        self.z = x >> 30 & 1 == 1;
        self.c = x >> 29 & 1 == 1;
        self.v = x >> 28 & 1 == 1;
        self.q = x >> 27 & 1 == 1;
        self.ge = (x >> 16 & 15) as u8;
    }

    fn xpsr(&self) -> u32 {
        let it = self.it as u32;
        self.apsr() | 1 << 24 | (it & 3) << 25 | (it >> 2) << 10 | self.ipsr as u32
    }

    fn on_psp(&self) -> bool {
        self.ipsr == 0 && self.control & 2 != 0
    }

    pub fn msp(&self) -> u32 {
        if self.on_psp() { self.other_sp } else { self.r[13] }
    }

    pub fn psp(&self) -> u32 {
        if self.on_psp() { self.r[13] } else { self.other_sp }
    }

    pub fn read_special(&self, n: u32) -> u32 {
        match n {
            0..=3 => self.apsr() | if n & 1 == 1 { self.ipsr as u32 } else { 0 },
            5..=7 => if n & 1 == 1 { self.ipsr as u32 } else { 0 },
            8 => self.msp(),
            9 => self.psp(),
            16 => self.primask as u32,
            17 | 18 => self.basepri as u32,
            19 => self.faultmask as u32,
            20 => self.control,
            _ => 0,
        }
    }

    /// Implemented high bits of each exception priority and BASEPRI.
    pub fn priority_mask(&self) -> u8 {
        #[cfg(feature = "probe")]
        if self.priority_bits == PriorityBits::Five {
            return 0xf8;
        }
        0xf0
    }

    /// Latched priorities, without issuing a private bus read from a probe.
    #[cfg(feature = "probe")]
    #[inline]
    pub fn scheduler_priorities(&self) -> [u8; 2] {
        [self.prio[EXC_PENDSV], self.prio[EXC_SYSTICK]]
    }

    pub fn write_special(&mut self, n: u32, mask: u8, x: u32) {
        match n {
            0..=3 => {
                let ge = self.ge;
                if mask & 2 != 0 {
                    self.set_apsr(x);
                    self.ge = ge;
                }
                if mask & 1 != 0 {
                    self.ge = (x >> 16 & 15) as u8;
                }
            }
            8 => if self.on_psp() { self.other_sp = x & !3 } else { self.r[13] = x & !3 },
            9 => if self.on_psp() { self.r[13] = x & !3 } else { self.other_sp = x & !3 },
            16 => self.primask = x & 1 == 1,
            17 => self.basepri = x as u8 & self.priority_mask(),
            18 => {
                let x = x as u8 & self.priority_mask();
                if x != 0 && (self.basepri == 0 || x < self.basepri) {
                    self.basepri = x;
                }
            }
            19 => self.faultmask = x & 1 == 1,
            20 => {
                let was = self.on_psp();
                self.control = x & 7;
                if self.on_psp() != was {
                    std::mem::swap(&mut self.r[13], &mut self.other_sp);
                }
            }
            _ => {}
        }
        self.check = true;
    }

    // ---- Exceptions ---------------------------------------------------------------------------

    fn group_mask(&self) -> u8 {
        let g = self.aircr >> 8 & 7;
        (0xffu32 << (g + 1)) as u8
    }

    fn priority(&self, n: usize) -> i32 {
        match n {
            1 => -3,
            EXC_NMI => -2,
            EXC_HARD => -1,
            _ => self.prio[n] as i32,
        }
    }

    fn execution_priority(&self) -> i32 {
        let mask = self.group_mask() as i32;
        let group = |p: i32| if p < 0 { p } else { p & mask };
        let mut p = self.active.iter().map(|&n| group(self.priority(n))).min().unwrap_or(256);
        if self.basepri != 0 {
            p = p.min(group(self.basepri as i32));
        }
        if self.primask {
            p = p.min(0);
        }
        if self.faultmask {
            p = p.min(-1);
        }
        p
    }

    /// The pending, enabled exception with the best priority.
    fn best_pending(&self) -> Option<usize> {
        let mut best: Option<(i32, usize)> = None;
        for w in 0..4 {
            let mut bits = (self.pending.0[w] | self.level.0[w]) & (self.enabled.0[w] | if w == 0 { 0xffff } else { 0 });
            while bits != 0 {
                let n = w * 64 + bits.trailing_zeros() as usize;
                bits &= bits - 1;
                if self.level.get(n) && !self.pending.get(n) && self.active.contains(&n) {
                    continue;
                }
                let p = self.priority(n);
                if best.is_none_or(|b| p < b.0) {
                    best = Some((p, n));
                }
            }
        }
        best.map(|b| b.1)
    }

    pub fn set_pending(&mut self, exception: usize) {
        self.pending.set(exception, true);
        self.check = true;
    }

    pub fn is_pending(&self, exception: usize) -> bool {
        self.pending.get(exception)
    }

    pub fn irq_enabled(&self, irq: usize) -> bool {
        self.enabled.get(irq + 16)
    }

    pub fn set_irq_level(&mut self, irq: usize, on: bool) {
        if self.level.get(irq + 16) != on {
            self.level.set(irq + 16, on);
            self.check |= on;
        }
    }

    /// Ends this core's run. `check` has the main loop look.
    #[cold]
    pub(crate) fn halt(&mut self, why: Stop) {
        self.stop = Some(why);
        self.check = true;
    }

    /// Take the best pending exception if it outranks what is running.
    #[cold]
    pub fn service(&mut self, bus: &mut Bus) {
        self.check = false;
        let Some(n) = self.best_pending() else { return };
        let mask = self.group_mask() as i32;
        let p = self.priority(n);
        let group = if p < 0 { p } else { p & mask };
        // WFI wakes even when PRIMASK keeps the handler from running.
        let primask = std::mem::take(&mut self.primask);
        let wakes = group < self.execution_priority();
        self.primask = primask;
        if wakes {
            self.sleeping = false;
        }
        if group < self.execution_priority() {
            self.enter(bus, n);
            self.check = true;
        }
    }

    fn enter(&mut self, bus: &mut Bus, n: usize) {
        let fp = self.control & 4 != 0;
        let size = if fp { 0x68 } else { 0x20 };
        let old = self.r[13];
        let align = self.ccr >> 9 & 1 == 1 && old & 4 != 0;
        let mut sp = old.wrapping_sub(size);
        if align {
            sp &= !7;
        }
        let psr = self.xpsr() | (align as u32) << 9;
        let frame = [self.r[0], self.r[1], self.r[2], self.r[3], self.r[12], self.r[14], self.pc, psr];
        for (i, v) in frame.iter().enumerate() {
            bus.write32(sp + 4 * i as u32, *v);
        }
        if fp {
            for i in 0..16 {
                bus.write32(sp + 0x20 + 4 * i, self.s[i as usize]);
            }
            bus.write32(sp + 0x60, self.fpscr);
            self.fpscr = self.fpdscr;
        }
        let handler_mode = self.ipsr != 0;
        let psp = self.on_psp();
        self.r[13] = sp;
        if psp {
            std::mem::swap(&mut self.r[13], &mut self.other_sp);
        }
        self.r[14] = match (handler_mode, psp) {
            (true, _) => 0xffff_fff1,
            (_, false) => 0xffff_fff9,
            _ => 0xffff_fffd,
        } & if fp { !0x10 } else { !0 };
        self.ipsr = n;
        self.control &= !4;
        // SPSEL reads as zero in handler mode; the return value restores it.
        self.control &= !2;
        self.it = 0;
        self.pending.set(n, false);
        self.active.push(n);
        self.taken[n] += 1;
        self.excl = None;
        let vector = self.read32(bus, self.vtor + 4 * n as u32);
        if vector & 1 == 0 {
            self.halt(Stop::BadVector { exception: n, pc: self.pc });
            return;
        }
        self.pc = vector & !1;
        self.next = self.pc;
    }

    /// Branch to an EXC_RETURN value.
    pub fn exception_return(&mut self, bus: &mut Bus, ret: u32) {
        #[cfg(feature = "probe")]
        if let Some(journal) = &mut bus.probe {
            journal.unstack = Some((ret, self.r[13], self.psp()));
        }
        let n = self.ipsr;
        if let Some(at) = self.active.iter().rposition(|&a| a == n) {
            self.active.remove(at);
        }
        if n != EXC_NMI {
            self.faultmask = false;
        }
        let to_psp = ret & 0xf == 0xd;
        let to_thread = ret & 0xf != 1;
        if to_psp {
            std::mem::swap(&mut self.r[13], &mut self.other_sp);
        }
        self.control = self.control & !6 | if to_psp { 2 } else { 0 };
        let sp = self.r[13];
        let w = |bus: &mut Bus, i: u32| bus.read32(sp.wrapping_add(4 * i));
        for (i, r) in [0usize, 1, 2, 3, 12, 14].into_iter().enumerate() {
            self.r[r] = w(bus, i as u32);
        }
        let pc = w(bus, 6);
        let psr = w(bus, 7);
        let mut size = 0x20;
        if ret & 0x10 == 0 {
            for i in 0..16 {
                self.s[i as usize] = w(bus, 8 + i);
            }
            self.fpscr = w(bus, 24);
            self.control |= 4;
            size = 0x68;
        }
        self.r[13] = sp.wrapping_add(size) | (psr >> 9 & 1) << 2;
        self.set_apsr(psr);
        self.it = (psr >> 25 & 3 | (psr >> 10 & 0x3f) << 2) as u8;
        self.ipsr = if to_thread { 0 } else { (psr & 0x1ff) as usize };
        self.next = pc & !1;
        self.excl = None;
        self.check = true;
        if to_thread && self.scr & 2 != 0 {
            self.sleeping = true;
        }
    }

    // ---- System control space -----------------------------------------------------------------

    #[inline(always)]
    pub fn is_private(addr: u32) -> bool {
        // SCS, DWT and ITM. The core link at 0xE0043000 is outside this.
        addr >> 16 == 0xe000
    }

    #[cold]
    pub fn private_read(&mut self, addr: u32) -> u32 {
        self.private_read_sized(addr, 4)
    }

    #[cold]
    pub(crate) fn private_read_sized(&mut self, addr: u32, _size: u32) -> u32 {
        let word = addr & !3;
        let n = (word as usize & 0x7f) / 4;
        let result = match word {
            0xe000_1004 => self.cycles as u32,
            0xe000_1000 => 0x4000_0001,
            0xe000_e004 => 7,
            0xe000_e010 => {
                let v = self.syst_ctrl;
                self.syst_ctrl &= !(1 << 16);
                v
            }
            0xe000_e014 => self.syst_load,
            0xe000_e018 if self.syst_ctrl & 1 == 1 => {
                self.syst_due.saturating_sub(self.cycles).min(self.syst_load as u64) as u32
            }
            0xe000_e01c => 0,
            0xe000_e100..=0xe000_e17f | 0xe000_e180..=0xe000_e1ff => self.enabled.irq_word(n & 7),
            0xe000_e200..=0xe000_e27f | 0xe000_e280..=0xe000_e2ff => {
                self.pending.irq_word(n & 7) | self.level.irq_word(n & 7)
            }
            0xe000_e300..=0xe000_e37f => {
                self.active.iter().filter(|&&a| a >= 16 && (a - 16) / 32 == n).fold(0, |w, a| w | 1 << ((a - 16) % 32))
            }
            0xe000_e400..=0xe000_e4ef => self.prio_word(word - 0xe000_e400 + 16),
            0xe000_ed00 => 0x410f_c241,
            0xe000_ed04 => {
                let pend = self.best_pending().unwrap_or(0) as u32;
                self.ipsr as u32
                    | pend << 12
                    | (self.active.len() <= 1) as u32 * (1 << 11)
                    | (pend >= 16) as u32 * (1 << 22)
                    | (self.pending.get(EXC_SYSTICK) as u32) << 26
                    | (self.pending.get(EXC_PENDSV) as u32) << 28
            }
            0xe000_ed08 => self.vtor,
            0xe000_ed0c => 0xfa05_0000 | self.aircr & 0x700,
            0xe000_ed10 => self.scr,
            0xe000_ed14 => self.ccr,
            0xe000_ed18..=0xe000_ed23 => self.prio_word(word - 0xe000_ed18 + 4),
            0xe000_ed24 => self.shcsr,
            0xe000_ed28 => self.cfsr,
            0xe000_ed88 => self.cpacr,
            0xe000_ef34 => self.fpccr,
            0xe000_ef38 => self.fpcar,
            0xe000_ef3c => self.fpdscr,
            0xe000_ef40 => 0x1011_0021,
            0xe000_ef44 => 0x1100_0011,
            // ITM stimulus ports are always ready.
            0xe000_0000..=0xe000_00ff => 1,
            _ => 0,
        };
        #[cfg(feature = "probe")]
        if let Some(log) = &mut self.private_log {
            log.push(crate::probe::SystemAccess::Read(addr, _size, result));
        }
        result
    }

    fn prio_word(&self, first: u32) -> u32 {
        (0..4).fold(0, |w, b| w | (self.prio[(first + b) as usize] as u32) << (8 * b))
    }

    #[cold]
    pub fn private_write(&mut self, addr: u32, size: u32, v: u32) {
        #[cfg(feature = "probe")]
        if let Some(log) = &mut self.private_log {
            log.push(crate::probe::SystemAccess::Write(addr, size, v));
        }
        let word = addr & !3;
        // Priorities are byte-addressable.
        let first = match word {
            0xe000_e400..=0xe000_e4ef => Some(addr - 0xe000_e400 + 16),
            0xe000_ed18..=0xe000_ed23 => Some(addr - 0xe000_ed18 + 4),
            _ => None,
        };
        if let Some(first) = first {
            let mask = self.priority_mask();
            for b in 0..size {
                if let Some(priority) = self.prio.get_mut((first + b) as usize) {
                    *priority = (v >> (8 * b)) as u8 & mask;
                }
            }
            self.check = true;
            return;
        }
        let v = v << (8 * (addr & 3));
        let n = (word as usize & 0x7f) / 4;
        let set = |bits: &mut Bits, on: bool| {
            for b in (0..32).filter(|b| v >> b & 1 == 1) {
                if n * 32 + b + 16 < EXCEPTIONS {
                    bits.set(n * 32 + b + 16, on);
                }
            }
        };
        match word {
            0xe000_e010 => {
                let was = self.syst_ctrl & 1;
                self.syst_ctrl = v & 7;
                if v & 1 == 1 && was == 0 {
                    self.syst_due = self.cycles + self.syst_load as u64 + 1;
                } else if v & 1 == 0 {
                    self.syst_due = u64::MAX;
                }
            }
            0xe000_e014 => self.syst_load = v & 0xff_ffff,
            0xe000_e018 => {
                self.syst_ctrl &= !(1 << 16);
                if self.syst_ctrl & 1 == 1 {
                    self.syst_due = self.cycles + self.syst_load as u64 + 1;
                }
            }
            0xe000_e100..=0xe000_e17f => set(&mut self.enabled, true),
            0xe000_e180..=0xe000_e1ff => set(&mut self.enabled, false),
            0xe000_e200..=0xe000_e27f => set(&mut self.pending, true),
            0xe000_e280..=0xe000_e2ff => set(&mut self.pending, false),
            0xe000_ed04 => {
                for (bit, exc, on) in
                    [(31, EXC_NMI, true), (28, EXC_PENDSV, true), (27, EXC_PENDSV, false), (26, EXC_SYSTICK, true), (25, EXC_SYSTICK, false)]
                {
                    if v >> bit & 1 == 1 {
                        self.pending.set(exc, on);
                    }
                }
            }
            0xe000_ed08 => self.vtor = v & !0x7f,
            0xe000_ed0c if v >> 16 == 0x5fa => {
                self.aircr = v & 0x700;
                if v & 4 != 0 {
                    // SYSRESETREQ: the machine decides what a reset means.
                    self.halt(Stop::Breakpoint { pc: self.pc, imm: 0xffff_0004 });
                }
            }
            0xe000_ed10 => self.scr = v,
            0xe000_ed14 => self.ccr = v,
            0xe000_ed24 => self.shcsr = v,
            0xe000_ed28 => self.cfsr &= !v,
            0xe000_ed88 => self.cpacr = v,
            0xe000_ef00 => self.pending.set((v & 0x1ff) as usize + 16, true),
            0xe000_ef34 => self.fpccr = v,
            0xe000_ef38 => self.fpcar = v,
            0xe000_ef3c => self.fpdscr = v,
            _ => {}
        }
        self.check = true;
    }

    /// Deliver a SysTick wrap if one is due.
    pub fn tick(&mut self) {
        if self.cycles >= self.syst_due {
            self.syst_due += self.syst_load as u64 + 1;
            if self.syst_due <= self.cycles {
                self.syst_due = self.cycles + self.syst_load as u64 + 1;
            }
            self.syst_ctrl |= 1 << 16;
            if self.syst_ctrl & 2 != 0 {
                self.set_pending(EXC_SYSTICK);
            }
        }
    }
}
