//! Instruction execution.
use crate::bus::Bus;
use crate::cpu::*;
use crate::decode::*;

#[inline(always)]
fn add_carry(a: u32, b: u32, c: bool) -> (u32, bool, bool) {
    let wide = a as u64 + b as u64 + c as u64;
    let r = wide as u32;
    (r, wide >> 32 != 0, (a ^ r) & (b ^ r) & 0x8000_0000 != 0)
}

#[inline(always)]
fn shift(v: u32, st: u8, n: u32, c: bool) -> (u32, bool) {
    if n == 0 {
        return (v, c);
    }
    match st {
        LSL => match n {
            1..=31 => (v << n, v >> (32 - n) & 1 == 1),
            32 => (0, v & 1 == 1),
            _ => (0, false),
        },
        LSR => match n {
            1..=31 => (v >> n, v >> (n - 1) & 1 == 1),
            32 => (0, v >> 31 == 1),
            _ => (0, false),
        },
        ASR => {
            let n = n.min(32);
            let wide = v as i32 as i64;
            ((wide >> n) as u32, wide >> (n - 1) & 1 == 1)
        }
        ROR => {
            let r = v.rotate_right(n & 31);
            (r, r >> 31 == 1)
        }
        _ => ((c as u32) << 31 | v >> 1, v & 1 == 1),
    }
}

fn sat_signed(v: i64, bits: u32) -> (u32, bool) {
    let max = (1i64 << (bits - 1)) - 1;
    let r = v.clamp(-max - 1, max);
    (r as u32, r != v)
}

fn sat_unsigned(v: i64, bits: u32) -> (u32, bool) {
    let r = v.clamp(0, (1i64 << bits) - 1);
    (r as u32, r != v)
}

fn half(v: u32, top: bool) -> i64 {
    if top { (v as i32 >> 16) as i64 } else { v as i16 as i64 }
}

/// The address after an instruction. The empty `asm` keeps this a branch, which the Mac predicts. As a sum it would have
/// to wait for the instruction to be loaded, every time, before it could start on the next.
#[inline(always)]
fn after(pc: u32, len: u8) -> u32 {
    if len == 2 {
        // SAFETY: does nothing.
        unsafe { std::arch::asm!("", options(nomem, nostack, preserves_flags)) };
        pc.wrapping_add(2)
    } else {
        pc.wrapping_add(len as u32)
    }
}

impl Cpu {
    #[inline(always)]
    pub fn read32(&mut self, bus: &mut Bus, a: u32) -> u32 {
        if Self::is_private(a) { self.private_read(a) } else { bus.read32(a) }
    }
    #[inline(always)]
    fn read16(&mut self, bus: &mut Bus, a: u32) -> u32 {
        if Self::is_private(a) { self.private_read_sized(a, 2) >> (8 * (a & 2)) & 0xffff } else { bus.read16(a) as u32 }
    }
    #[inline(always)]
    fn read8(&mut self, bus: &mut Bus, a: u32) -> u32 {
        if Self::is_private(a) { self.private_read_sized(a, 1) >> (8 * (a & 3)) & 0xff } else { bus.read8(a) as u32 }
    }
    #[inline(always)]
    fn write32(&mut self, bus: &mut Bus, a: u32, v: u32) {
        if Self::is_private(a) { self.private_write(a, 4, v) } else { bus.write32(a, v) }
    }
    #[inline(always)]
    fn write16(&mut self, bus: &mut Bus, a: u32, v: u32) {
        if Self::is_private(a) { self.private_write(a, 2, v & 0xffff) } else { bus.write16(a, v as u16) }
    }
    #[inline(always)]
    fn write8(&mut self, bus: &mut Bus, a: u32, v: u32) {
        if Self::is_private(a) { self.private_write(a, 1, v & 0xff) } else { bus.write8(a, v as u8) }
    }

    pub fn cond(&self, c: u8) -> bool {
        let r = match c >> 1 {
            0 => self.z,
            1 => self.c,
            2 => self.n,
            3 => self.v,
            4 => self.c && !self.z,
            5 => self.n == self.v,
            6 => self.n == self.v && !self.z,
            _ => return true,
        };
        r ^ (c & 1 == 1)
    }

    #[inline(always)]
    fn sets(&self, i: &Insn) -> bool {
        i.s == S_YES || i.s == S_OUTSIDE_IT && !self.in_it
    }

    #[inline(always)]
    fn nz(&mut self, r: u32) {
        self.n = r >> 31 == 1;
        self.z = r == 0;
    }

    #[inline(always)]
    fn logic(&mut self, i: &Insn, r: u32, c: bool) {
        self.r[i.rd as usize & 31] = r;
        if self.sets(i) {
            self.nz(r);
            self.c = c;
        }
    }

    #[inline(always)]
    fn arith(&mut self, i: &Insn, a: u32, b: u32, c: bool) {
        let (r, co, v) = add_carry(a, b, c);
        self.r[i.rd as usize & 31] = r;
        if self.sets(i) {
            self.nz(r);
            self.c = co;
            self.v = v;
        }
    }

    #[inline(always)]
    fn op2(&self, i: &Insn) -> (u32, bool) {
        shift(self.r[i.rm as usize & 31], i.st, i.sa as u32, self.c)
    }

    /// Immediate operand and its carry.
    #[inline(always)]
    fn imm(&self, i: &Insn) -> (u32, bool) {
        (i.imm, if i.sa == 1 { i.imm >> 31 == 1 } else { self.c })
    }

    /// Address for an immediate-offset access, applying write-back.
    #[inline(always)]
    fn address(&mut self, i: &Insn) -> u32 {
        let base = self.r[i.rn as usize & 31];
        let moved = base.wrapping_add(i.imm);
        if i.s & WBACK != 0 {
            self.r[i.rn as usize & 31] = moved;
        }
        if i.s & PRE != 0 { moved } else { base }
    }

    #[inline(always)]
    fn address_reg(&self, i: &Insn) -> u32 {
        self.r[i.rn as usize & 31].wrapping_add(self.r[i.rm as usize & 31] << i.sa)
    }

    #[inline(always)]
    fn loaded(&mut self, bus: &mut Bus, i: &Insn, v: u32) {
        if i.rd == 15 { self.interwork(bus, v) } else { self.r[i.rd as usize & 31] = v }
    }

    #[inline(always)]
    fn jump(&mut self, target: u32) {
        self.next = target & !1;
        self.trail[self.trail_at & 63] = self.pc;
        self.trail_at += 1;
    }

    #[inline(always)]
    fn interwork(&mut self, bus: &mut Bus, target: u32) {
        if target >= 0xf000_0000 && self.ipsr != 0 {
            self.exception_return(bus, target);
        } else {
            self.jump(target);
            if target & 1 == 0 {
                self.halt(Stop::BadPc { pc: target, lr: self.pc });
            }
        }
    }

    #[inline(always)]
    pub fn step(&mut self, bus: &mut Bus) {
        let i = bus.fetch(self.pc);
        self.next = after(self.pc, i.len);
        self.r[15] = self.pc.wrapping_add(4);
        self.cycles += 1;
        if self.it != 0 {
            let run = self.cond(self.it >> 4);
            self.it = if self.it & 7 == 0 { 0 } else { self.it & 0xe0 | self.it << 1 & 0x1f };
            if run {
                self.in_it = true;
                self.exec(bus, &i);
                self.in_it = false;
            }
        } else {
            self.exec(bus, &i);
        }
        self.pc = self.next;
    }

    #[inline(always)]
    pub(crate) fn exec(&mut self, bus: &mut Bus, i: &Insn) {
        use Op::*;
        let (rd, rn, rm, ra) = (i.rd as usize & 31, i.rn as usize & 31, i.rm as usize & 31, i.ra as usize & 31);
        macro_rules! r {
            ($n:expr) => {
                self.r[$n]
            };
        }
        match i.op {
            AndI => { let (b, c) = self.imm(i); self.logic(i, r!(rn) & b, c) }
            BicI => { let (b, c) = self.imm(i); self.logic(i, r!(rn) & !b, c) }
            OrrI => { let (b, c) = self.imm(i); self.logic(i, r!(rn) | b, c) }
            OrnI => { let (b, c) = self.imm(i); self.logic(i, r!(rn) | !b, c) }
            EorI => { let (b, c) = self.imm(i); self.logic(i, r!(rn) ^ b, c) }
            MovI => { let (b, c) = self.imm(i); self.logic(i, b, c) }
            MvnI => { let (b, c) = self.imm(i); self.logic(i, !b, c) }
            AddI => self.arith(i, r!(rn), i.imm, false),
            AdcI => self.arith(i, r!(rn), i.imm, self.c),
            SbcI => self.arith(i, r!(rn), !i.imm, self.c),
            SubI => self.arith(i, r!(rn), !i.imm, true),
            RsbI => self.arith(i, !r!(rn), i.imm, true),
            AndR => { let (b, c) = self.op2(i); self.logic(i, r!(rn) & b, c) }
            BicR => { let (b, c) = self.op2(i); self.logic(i, r!(rn) & !b, c) }
            OrrR => { let (b, c) = self.op2(i); self.logic(i, r!(rn) | b, c) }
            OrnR => { let (b, c) = self.op2(i); self.logic(i, r!(rn) | !b, c) }
            EorR => { let (b, c) = self.op2(i); self.logic(i, r!(rn) ^ b, c) }
            MovR => { let (b, c) = self.op2(i); self.logic(i, b, c) }
            MvnR => { let (b, c) = self.op2(i); self.logic(i, !b, c) }
            AddR => { let b = self.op2(i).0; self.arith(i, r!(rn), b, false) }
            AdcR => { let b = self.op2(i).0; self.arith(i, r!(rn), b, self.c) }
            SbcR => { let b = self.op2(i).0; self.arith(i, r!(rn), !b, self.c) }
            SubR => { let b = self.op2(i).0; self.arith(i, r!(rn), !b, true) }
            RsbR => { let b = self.op2(i).0; self.arith(i, !r!(rn), b, true) }
            Pkh => {
                let b = self.op2(i).0;
                // ASR selects PKHTB.
                r!(rd) = if i.st == ASR { r!(rn) & 0xffff_0000 | b & 0xffff } else { b & 0xffff_0000 | r!(rn) & 0xffff };
            }
            ShiftReg => {
                let (v, c) = shift(r!(rn), i.st, r!(rm) & 0xff, self.c);
                self.logic(i, v, c)
            }
            MovImm32 => r!(rd) = i.imm,
            Movt => r!(rd) = r!(rd) & 0xffff | i.imm << 16,
            MovPc => self.jump(r!(rm)),
            AddPc => self.jump(r!(15).wrapping_add(r!(rm))),

            LdrWait => {
                self.skip(bus, *i);
                let a = self.address(i);
                let v = self.read32(bus, a);
                self.loaded(bus, i, v)
            }
            LdrI => { let a = self.address(i); let v = self.read32(bus, a); self.loaded(bus, i, v) }
            LdrhI => { let a = self.address(i); r!(rd) = self.read16(bus, a) }
            LdrbI => { let a = self.address(i); r!(rd) = self.read8(bus, a) }
            LdrshI => { let a = self.address(i); r!(rd) = self.read16(bus, a) as i16 as u32 }
            LdrsbI => { let a = self.address(i); r!(rd) = self.read8(bus, a) as i8 as u32 }
            StrI => { let v = r!(rd); let a = self.address(i); self.write32(bus, a, v) }
            StrhI => { let v = r!(rd); let a = self.address(i); self.write16(bus, a, v) }
            StrbI => { let v = r!(rd); let a = self.address(i); self.write8(bus, a, v) }
            LdrR => { let a = self.address_reg(i); let v = self.read32(bus, a); self.loaded(bus, i, v) }
            LdrhR => { let a = self.address_reg(i); r!(rd) = self.read16(bus, a) }
            LdrbR => { let a = self.address_reg(i); r!(rd) = self.read8(bus, a) }
            LdrshR => { let a = self.address_reg(i); r!(rd) = self.read16(bus, a) as i16 as u32 }
            LdrsbR => { let a = self.address_reg(i); r!(rd) = self.read8(bus, a) as i8 as u32 }
            StrR => { let a = self.address_reg(i); self.write32(bus, a, r!(rd)) }
            StrhR => { let a = self.address_reg(i); self.write16(bus, a, r!(rd)) }
            StrbR => { let a = self.address_reg(i); self.write8(bus, a, r!(rd)) }
            LdrLit => { let v = self.read32(bus, i.imm); self.loaded(bus, i, v) }
            LdrhLit => r!(rd) = self.read16(bus, i.imm),
            LdrbLit => r!(rd) = self.read8(bus, i.imm),
            LdrshLit => r!(rd) = self.read16(bus, i.imm) as i16 as u32,
            LdrsbLit => r!(rd) = self.read8(bus, i.imm) as i8 as u32,
            Ldrd => {
                let a = if rn == 15 { (r!(15) & !3).wrapping_add(i.imm) } else { self.address(i) };
                let (x, y) = (self.read32(bus, a), self.read32(bus, a.wrapping_add(4)));
                r!(rd) = x;
                r!(ra) = y;
            }
            Strd => {
                let (x, y) = (r!(rd), r!(ra));
                let a = self.address(i);
                self.write32(bus, a, x);
                self.write32(bus, a.wrapping_add(4), y);
            }
            LdmIa | LdmDb => {
                let list = i.imm;
                let size = 4 * list.count_ones();
                let base = r!(rn);
                let mut a = if i.op == LdmDb { base.wrapping_sub(size) } else { base };
                if i.s & WBACK != 0 {
                    r!(rn) = if i.op == LdmDb { a } else { base.wrapping_add(size) };
                }
                let mut bits = list & 0x7fff;
                while bits != 0 {
                    let n = bits.trailing_zeros() as usize;
                    bits &= bits - 1;
                    r!(n) = self.read32(bus, a);
                    a = a.wrapping_add(4);
                }
                if list >> 15 & 1 == 1 {
                    let v = self.read32(bus, a);
                    self.interwork(bus, v);
                }
            }
            StmIa | StmDb => {
                let list = i.imm;
                let size = 4 * list.count_ones();
                let base = r!(rn);
                let mut a = if i.op == StmDb { base.wrapping_sub(size) } else { base };
                let end = if i.op == StmDb { a } else { base.wrapping_add(size) };
                let mut bits = list & 0x7fff;
                while bits != 0 {
                    let n = bits.trailing_zeros() as usize;
                    bits &= bits - 1;
                    self.write32(bus, a, r!(n));
                    a = a.wrapping_add(4);
                }
                if i.s & WBACK != 0 {
                    r!(rn) = end;
                }
            }
            Ldrex | Ldrexb | Ldrexh => {
                let a = r!(rn).wrapping_add(i.imm);
                r!(rd) = match i.op {
                    Ldrex => self.read32(bus, a),
                    Ldrexh => self.read16(bus, a),
                    _ => self.read8(bus, a),
                };
                self.excl = Some(a);
                bus.exclusive[self.id] = Some(a);
            }
            Strex | Strexb | Strexh => {
                let a = r!(rn).wrapping_add(i.imm);
                let ok = self.excl == Some(a) && bus.exclusive[self.id] == Some(a);
                self.excl = None;
                if ok {
                    let v = r!(ra);
                    match i.op {
                        Strex => self.write32(bus, a, v),
                        Strexh => self.write16(bus, a, v),
                        _ => self.write8(bus, a, v),
                    }
                    if bus.exclusive[1 - self.id] == Some(a) {
                        bus.exclusive[1 - self.id] = None;
                    }
                }
                r!(rd) = !ok as u32;
            }
            Clrex => self.excl = None,

            B => self.jump(i.imm),
            Bcond => if self.cond(i.ra) { self.jump(i.imm) },
            Bl => { r!(14) = self.next | 1; self.jump(i.imm) }
            Bx => { let t = r!(rm); self.interwork(bus, t) }
            Blx => { let t = r!(rm); r!(14) = self.next | 1; self.interwork(bus, t) }
            Cbz => if r!(rn) == 0 { self.jump(i.imm) },
            Cbnz => if r!(rn) != 0 { self.jump(i.imm) },
            Tbb => {
                let v = self.read8(bus, r!(rn).wrapping_add(r!(rm)));
                self.jump(r!(15).wrapping_add(2 * v));
            }
            Tbh => {
                let v = self.read16(bus, r!(rn).wrapping_add(2 * r!(rm)));
                self.jump(r!(15).wrapping_add(2 * v));
            }
            It => self.it = i.imm as u8,
            Nop => {}
            Wfi => { self.sleeping = true; self.waiting_event = false; self.check = true }
            Wfe => {
                if std::mem::take(&mut self.event) {
                } else {
                    self.sleeping = true;
                    self.waiting_event = true;
                    self.check = true;
                }
            }
            Sev => { self.event = true; bus.sev = true }
            Cps => {
                let on = i.imm & 0x10 != 0;
                if i.imm & 2 != 0 { self.primask = on }
                if i.imm & 1 != 0 { self.faultmask = on }
                self.check = true;
            }
            Mrs => r!(rd) = self.read_special(i.imm),
            Msr => { let v = r!(rn); self.write_special(i.imm, i.sa, v) }
            Svc => self.set_pending(EXC_SVC),
            Bkpt => self.halt(Stop::Breakpoint { pc: self.pc, imm: i.imm }),
            Undefined | Empty => {
                let (hw1, hw2) = (bus.read16(self.pc), bus.read16(self.pc + 2));
                self.halt(Stop::Undefined { pc: self.pc, hw1, hw2 });
            }

            Sbfx => {
                let w = i.imm;
                r!(rd) = (r!(rn) << (32 - w - i.sa as u32)) as i32 as u32;
                r!(rd) = (r!(rd) as i32 >> (32 - w)) as u32;
            }
            Ubfx => r!(rd) = r!(rn) >> i.sa & ((1u64 << i.imm) - 1) as u32,
            Bfi => r!(rd) = r!(rd) & !i.imm | r!(rn) << i.sa & i.imm,
            Bfc => r!(rd) &= !i.imm,
            Ssat => {
                let v = shift(r!(rn), i.st, i.sa as u32, false).0 as i32;
                let (v, q) = sat_signed(v as i64, i.imm + 1);
                r!(rd) = v;
                self.q |= q;
            }
            Usat => {
                let v = shift(r!(rn), i.st, i.sa as u32, false).0 as i32;
                let (v, q) = sat_unsigned(v as i64, i.imm);
                r!(rd) = v;
                self.q |= q;
            }
            Ssat16 | Usat16 => {
                let f = |v| if i.op == Ssat16 { sat_signed(v, i.imm + 1) } else { sat_unsigned(v, i.imm) };
                let (l, q1) = f(half(r!(rn), false));
                let (h, q2) = f(half(r!(rn), true));
                r!(rd) = l & 0xffff | h << 16;
                self.q |= q1 | q2;
            }
            Sxth | Uxth | Sxtb | Uxtb | Sxtb16 | Uxtb16 => {
                let v = r!(rm).rotate_right(i.sa as u32);
                let base = if rn == 15 { 0 } else { r!(rn) };
                r!(rd) = match i.op {
                    Sxth => base.wrapping_add(v as i16 as u32),
                    Uxth => base.wrapping_add(v & 0xffff),
                    Sxtb => base.wrapping_add(v as i8 as u32),
                    Uxtb => base.wrapping_add(v & 0xff),
                    _ => {
                        let ext = |b: u32| if i.op == Sxtb16 { b as i8 as u32 } else { b & 0xff };
                        let l = base.wrapping_add(ext(v)) & 0xffff;
                        let h = (base >> 16).wrapping_add(ext(v >> 16)) << 16;
                        l | h
                    }
                };
            }
            Clz => r!(rd) = r!(rm).leading_zeros(),
            Rbit => r!(rd) = r!(rm).reverse_bits(),
            Rev => r!(rd) = r!(rm).swap_bytes(),
            Rev16 => r!(rd) = r!(rm).swap_bytes().rotate_right(16),
            Revsh => r!(rd) = (r!(rm) as u16).swap_bytes() as i16 as u32,
            Sel => {
                let mask = (0..4).fold(0, |m, b| if self.ge >> b & 1 == 1 { m | 0xff << (8 * b) } else { m });
                r!(rd) = r!(rn) & mask | r!(rm) & !mask;
            }
            Qadd | Qdadd | Qsub | Qdsub => {
                let (m, mut n) = (r!(rm) as i32 as i64, r!(rn) as i32 as i64);
                if matches!(i.op, Qdadd | Qdsub) {
                    let (d, q) = sat_signed(2 * n, 32);
                    n = d as i32 as i64;
                    self.q |= q;
                }
                let (v, q) = sat_signed(if matches!(i.op, Qadd | Qdadd) { m + n } else { m - n }, 32);
                r!(rd) = v;
                self.q |= q;
            }
            Parallel => r!(rd) = self.parallel(i.ra, i.st, r!(rn), r!(rm)),

            Mul => {
                let v = r!(rn).wrapping_mul(r!(rm));
                r!(rd) = v;
                if self.sets(i) {
                    self.nz(v);
                }
            }
            Mla => r!(rd) = r!(ra).wrapping_add(r!(rn).wrapping_mul(r!(rm))),
            Mls => r!(rd) = r!(ra).wrapping_sub(r!(rn).wrapping_mul(r!(rm))),
            SmlaXy => {
                let p = half(r!(rn), i.st & 2 != 0) * half(r!(rm), i.st & 1 != 0);
                self.accumulate(rd, ra, p);
            }
            SmlawY => {
                let p = r!(rn) as i32 as i64 * half(r!(rm), i.st & 1 != 0) >> 16;
                self.accumulate(rd, ra, p);
            }
            Smlad | Smlsd => {
                let m = if i.st & 1 != 0 { r!(rm).rotate_right(16) } else { r!(rm) };
                let (p1, p2) = (half(r!(rn), false) * half(m, false), half(r!(rn), true) * half(m, true));
                self.accumulate(rd, ra, if i.op == Smlad { p1 + p2 } else { p1 - p2 });
            }
            Smmla | Smmls => {
                let p = r!(rn) as i32 as i64 * r!(rm) as i32 as i64;
                let a = if ra == 15 { 0 } else { (r!(ra) as i32 as i64) << 32 };
                let v = if i.op == Smmla { a.wrapping_add(p) } else { a.wrapping_sub(p) };
                let v = if i.st & 1 != 0 { v.wrapping_add(0x8000_0000) } else { v };
                r!(rd) = (v >> 32) as u32;
            }
            Usada8 => {
                let a = if ra == 15 { 0 } else { r!(ra) };
                let sum: u32 = r!(rn).to_le_bytes().iter().zip(r!(rm).to_le_bytes()).map(|(&x, y)| x.abs_diff(y) as u32).sum();
                r!(rd) = a.wrapping_add(sum);
            }
            Smull => self.long(rd, ra, (r!(rn) as i32 as i64 * r!(rm) as i32 as i64) as u64),
            Umull => self.long(rd, ra, r!(rn) as u64 * r!(rm) as u64),
            Smlal => {
                let p = (r!(rn) as i32 as i64 * r!(rm) as i32 as i64) as u64;
                self.long(rd, ra, self.pair(rd, ra).wrapping_add(p));
            }
            Umlal => {
                let p = r!(rn) as u64 * r!(rm) as u64;
                self.long(rd, ra, self.pair(rd, ra).wrapping_add(p));
            }
            Umaal => self.long(rd, ra, r!(rn) as u64 * r!(rm) as u64 + r!(rd) as u64 + r!(ra) as u64),
            SmlalXy => {
                let p = half(r!(rn), i.st & 2 != 0) * half(r!(rm), i.st & 1 != 0);
                self.long(rd, ra, self.pair(rd, ra).wrapping_add(p as u64));
            }
            Smlald | Smlsld => {
                let m = if i.st & 1 != 0 { r!(rm).rotate_right(16) } else { r!(rm) };
                let (p1, p2) = (half(r!(rn), false) * half(m, false), half(r!(rn), true) * half(m, true));
                let p = if i.op == Smlald { p1 + p2 } else { p1 - p2 };
                self.long(rd, ra, self.pair(rd, ra).wrapping_add(p as u64));
            }
            Sdiv => r!(rd) = if r!(rm) == 0 { 0 } else { (r!(rn) as i32).wrapping_div(r!(rm) as i32) as u32 },
            Udiv => r!(rd) = r!(rn).checked_div(r!(rm)).unwrap_or(0),

            _ => self.exec_fp(bus, i, rd, rn, rm, ra),
        }
    }

    fn pair(&self, hi: usize, lo: usize) -> u64 {
        (self.r[hi] as u64) << 32 | self.r[lo] as u64
    }

    fn long(&mut self, hi: usize, lo: usize, v: u64) {
        self.r[lo] = v as u32;
        self.r[hi] = (v >> 32) as u32;
    }

    fn accumulate(&mut self, rd: usize, ra: usize, p: i64) {
        let a = if ra == 15 { 0 } else { self.r[ra] as i32 as i64 };
        // The product of a dual multiply wraps before it is accumulated only in the Q flag's eyes.
        let v = a + p;
        self.r[rd] = v as u32;
        self.q |= v != v as i32 as i64;
    }

    fn parallel(&mut self, op: u8, kind: u8, a: u32, b: u32) -> u32 {
        let signed = kind < 4;
        let variant = kind & 3; // 0: plain, 1: saturating, 2: halving
        let get16 = |v: u32, t: bool| if signed { half(v, t) } else { (v >> if t { 16 } else { 0 } & 0xffff) as i64 };
        let mut ge = 0u8;
        let mut fix = |v: i64, bits: u32, add: bool, lanes: u8| -> u32 {
            let ok = if signed || !add { v >= 0 } else { v >> bits != 0 };
            if ok {
                ge |= lanes;
            }
            match variant {
                1 if signed => sat_signed(v, bits).0,
                1 => sat_unsigned(v, bits).0,
                2 => (v >> 1) as u32,
                _ => v as u32,
            }
        };
        let r = match op {
            0 | 4 => (0..4).fold(0, |r, l| {
                let g = |v: u32| {
                    let x = v >> (8 * l) & 0xff;
                    if signed { x as i8 as i64 } else { x as i64 }
                };
                let add = op == 0;
                let v = if add { g(a) + g(b) } else { g(a) - g(b) };
                r | (fix(v, 8, add, 1 << l) & 0xff) << (8 * l)
            }),
            _ => {
                let (lo, hi) = match op {
                    1 => ((get16(a, false) + get16(b, false), true), (get16(a, true) + get16(b, true), true)),
                    2 => ((get16(a, false) - get16(b, true), false), (get16(a, true) + get16(b, false), true)),
                    6 => ((get16(a, false) + get16(b, true), true), (get16(a, true) - get16(b, false), false)),
                    _ => ((get16(a, false) - get16(b, false), false), (get16(a, true) - get16(b, true), false)),
                };
                let l = fix(lo.0, 16, lo.1, 3) & 0xffff;
                l | fix(hi.0, 16, hi.1, 12) << 16
            }
        };
        if variant == 0 {
            self.ge = ge;
        }
        r
    }

    // ---- Floating point -----------------------------------------------------------------------

    #[inline(always)]
    fn f(&self, n: usize) -> f32 {
        let b = self.s[n];
        // Flush-to-zero mode treats denormal inputs as zero.
        if self.fpscr >> 24 & 1 == 1 && b & 0x7f80_0000 == 0 { f32::from_bits(b & 0x8000_0000) } else { f32::from_bits(b) }
    }

    #[inline(always)]
    fn set_f(&mut self, n: usize, v: f32) {
        let mut b = v.to_bits();
        if v.is_nan() && self.fpscr >> 25 & 1 == 1 {
            b = 0x7fc0_0000;
        } else if self.fpscr >> 24 & 1 == 1 && b & 0x7f80_0000 == 0 {
            b &= 0x8000_0000;
        }
        self.s[n] = b;
    }

    fn fp_compare(&mut self, a: f32, b: f32) {
        let flags = match a.partial_cmp(&b) {
            None => 0b0011,
            Some(std::cmp::Ordering::Equal) => 0b0110,
            Some(std::cmp::Ordering::Less) => 0b1000,
            Some(std::cmp::Ordering::Greater) => 0b0010,
        };
        self.fpscr = self.fpscr & 0x0fff_ffff | flags << 28;
    }

    fn round(&self, v: f64) -> f64 {
        match self.fpscr >> 22 & 3 {
            0 => v.round_ties_even(),
            1 => v.ceil(),
            2 => v.floor(),
            _ => v.trunc(),
        }
    }

    #[inline(always)]
    fn exec_fp(&mut self, bus: &mut Bus, i: &Insn, rd: usize, rn: usize, rm: usize, ra: usize) {
        use Op::*;
        self.control |= 4;
        match i.op {
            Vldr => {
                let base = if rn == 15 { self.r[15] & !3 } else { self.r[rn] };
                let a = base.wrapping_add(i.imm);
                for k in 0..i.sa as usize {
                    self.s[rd + k] = self.read32(bus, a + 4 * k as u32);
                }
            }
            Vstr => {
                let a = self.r[rn].wrapping_add(i.imm);
                for k in 0..i.sa as usize {
                    self.write32(bus, a + 4 * k as u32, self.s[rd + k]);
                }
            }
            Vldm | Vstm => {
                let size = 4 * i.sa as u32;
                let base = self.r[rn];
                let start = if i.imm == 1 { base.wrapping_sub(size) } else { base };
                for k in 0..i.sa as usize {
                    let a = start.wrapping_add(4 * k as u32);
                    if i.op == Vldm {
                        self.s[rd + k & 31] = self.read32(bus, a);
                    } else {
                        self.write32(bus, a, self.s[rd + k & 31]);
                    }
                }
                if i.s & WBACK != 0 {
                    self.r[rn] = if i.imm == 1 { start } else { base.wrapping_add(size) };
                }
            }
            VmovToS => self.s[rm] = self.r[rd],
            VmovFromS => self.r[rd] = self.s[rm],
            VmovToSS => { self.s[rm] = self.r[rd]; self.s[rm + 1 & 31] = self.r[ra] }
            VmovFromSS => { self.r[rd] = self.s[rm]; self.r[ra] = self.s[rm + 1 & 31] }
            Vmrs => {
                if rd == 15 {
                    let f = self.fpscr;
                    self.n = f >> 31 & 1 == 1;
                    self.z = f >> 30 & 1 == 1;
                    self.c = f >> 29 & 1 == 1;
                    self.v = f >> 28 & 1 == 1;
                } else {
                    self.r[rd] = self.fpscr;
                }
            }
            Vmsr => self.fpscr = self.r[rd] & 0xf7c0_009f,
            Vmla => { let p = self.f(rn) * self.f(rm); self.set_f(rd, self.f(rd) + p) }
            Vmls => { let p = self.f(rn) * self.f(rm); self.set_f(rd, self.f(rd) + -p) }
            Vnmla => { let p = self.f(rn) * self.f(rm); self.set_f(rd, -self.f(rd) + -p) }
            Vnmls => { let p = self.f(rn) * self.f(rm); self.set_f(rd, -self.f(rd) + p) }
            Vmul => self.set_f(rd, self.f(rn) * self.f(rm)),
            Vnmul => self.set_f(rd, -(self.f(rn) * self.f(rm))),
            Vadd => self.set_f(rd, self.f(rn) + self.f(rm)),
            Vsub => self.set_f(rd, self.f(rn) - self.f(rm)),
            Vdiv => self.set_f(rd, self.f(rn) / self.f(rm)),
            Vfma => self.set_f(rd, self.f(rn).mul_add(self.f(rm), self.f(rd))),
            Vfms => self.set_f(rd, (-self.f(rn)).mul_add(self.f(rm), self.f(rd))),
            Vfnma => self.set_f(rd, (-self.f(rn)).mul_add(self.f(rm), -self.f(rd))),
            Vfnms => self.set_f(rd, self.f(rn).mul_add(self.f(rm), -self.f(rd))),
            VmovImm => self.s[rd] = i.imm,
            Vmov => self.s[rd] = self.s[rm],
            Vabs => self.s[rd] = self.s[rm] & 0x7fff_ffff,
            Vneg => self.s[rd] = self.s[rm] ^ 0x8000_0000,
            Vsqrt => self.set_f(rd, self.f(rm).sqrt()),
            Vcmp => self.fp_compare(self.f(rd), self.f(rm)),
            VcmpZero => self.fp_compare(self.f(rd), 0.0),
            VcvtFromInt => {
                let v = self.s[rm];
                self.set_f(rd, if i.sa == 1 { v as i32 as f32 } else { v as f32 });
            }
            VcvtToInt => {
                let v = self.f(rm) as f64;
                let v = if i.sa == 1 { v.trunc() } else { self.round(v) };
                self.s[rd] = if i.ra == 1 { v as i32 as u32 } else { v as u32 };
            }
            VcvtFixed => {
                let scale = (1u64 << i.imm) as f64;
                if i.st == 1 {
                    let v = (self.f(rd) as f64 * scale).trunc();
                    self.s[rd] = match (i.ra, i.sa) {
                        (0, 32) => v as i32 as u32,
                        (0, _) => v as i16 as i32 as u32,
                        (_, 32) => v as u32,
                        _ => v as u16 as u32,
                    };
                } else {
                    let b = self.s[rd];
                    let v = match (i.ra, i.sa) {
                        (0, 32) => b as i32 as f64,
                        (0, _) => b as i16 as f64,
                        (_, 32) => b as f64,
                        _ => b as u16 as f64,
                    };
                    self.set_f(rd, (v / scale) as f32);
                }
            }
            VcvtHalf => {
                let top = 16 * i.sa as u32;
                if i.ra == 0 {
                    self.s[rd] = half_to_single((self.s[rm] >> top) as u16);
                } else {
                    let h = single_to_half(self.f(rm)) as u32;
                    self.s[rd] = self.s[rd] & !(0xffff << top) | h << top;
                }
            }
            _ => {
                let (hw1, hw2) = (bus.read16(self.pc), bus.read16(self.pc + 2));
                self.halt(Stop::Undefined { pc: self.pc, hw1, hw2 });
            }
        }
    }
}

fn half_to_single(h: u16) -> u32 {
    let sign = (h as u32 >> 15) << 31;
    let (exp, frac) = (h >> 10 & 31, h as u32 & 0x3ff);
    sign | match exp {
        0 => (frac as f32 / (1 << 24) as f32).to_bits(),
        31 if frac != 0 => 0x7fc0_0000 | frac << 13,
        31 => 0x7f80_0000,
        _ => (exp as u32 + 112) << 23 | frac << 13,
    }
}

fn single_to_half(v: f32) -> u16 {
    let b = v.to_bits();
    let sign = (b >> 16 & 0x8000) as u16;
    if v.is_nan() {
        return sign | 0x7e00 | (b >> 13 & 0x1ff) as u16;
    }
    let a = v.abs();
    if a >= 65520.0 {
        return sign | 0x7c00;
    }
    if a < 1.0 / 16384.0 {
        return sign | (a as f64 * (1 << 24) as f64).round_ties_even() as u16;
    }
    let e = (b >> 23 & 0xff) as i32 - 127;
    let scaled = (a as f64 * 2f64.powi(10 - e)).round_ties_even() as u32;
    sign | (((e + 14) as u32) * 1024 + scaled) as u16
}
