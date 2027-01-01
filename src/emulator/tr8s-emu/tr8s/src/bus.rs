//! The address space both cores share: RAM, the decoded-instruction cache, and memory-mapped I/O.
use crate::decode::{Insn, Op, decode, is_wide};
use crate::io::Io;

/// RAM regions: name, base, size. Bases and sizes are multiples of 64 KiB.
pub const RAM: [(&str, u32, u32); 4] = [
    ("fast RAM", 0x0100_0000, 0x0020_0000),
    ("SRAM", 0x2000_0000, 0x0010_0000),
    ("SDRAM", 0x6000_0000, 0x0200_0000),
    ("core link", 0xe004_0000, 0x0001_0000),
];

const NONE: u32 = u32::MAX;

/// Extra, initially unmapped page for local experiments in the emulator.
/// No physical RAM is assumed at this address.
#[cfg(feature = "probe")]
pub const LAB_PAGE: std::ops::Range<u32> = 0x5fff_0000..0x6000_0000;

/// All that an address can reach. RAM is here; every other address goes to `io`.
pub struct Bus {
    #[cfg(feature = "probe")]
    pub(crate) probe: Option<crate::probe::Journal>,
    #[cfg(feature = "probe")]
    pub(crate) replay: Option<crate::probe::Image>,
    #[cfg(feature = "probe")]
    pub watch: Option<Box<crate::probe::Watch>>,
    #[cfg(feature = "probe")]
    pub guide: Option<crate::probe::Guide>,
    /// Backing store for every RAM region, back to back.
    mem: Vec<u8>,
    /// Offset into `mem` for each 64 KiB of address space, or NONE.
    map: Vec<u32>,
    /// One slot per halfword of `mem`.
    cache: Vec<Insn>,
    /// Which 256-byte blocks of `mem` have cached instructions.
    has_code: Vec<bool>,
    /// Translated code, if it is to be used.
    #[cfg(translates)]
    pub jit: Option<Box<crate::arm::Jit>>,
    /// The address each core has claimed with LDREX.
    pub exclusive: [Option<u32>; 2],
    /// A core ran SEV, which interrupts the other.
    pub sev: bool,
    pub io: Box<Io>,
    /// Stands in for `io` while a device is using the bus.
    spare: Option<Box<Io>>,
    /// Core and address of the instruction now executing, for I/O logs.
    pub who: (usize, u32),
}

fn zeroed_cache(n: usize) -> Vec<Insn> {
    let layout = std::alloc::Layout::array::<Insn>(n).unwrap();
    // SAFETY: all-zero bytes are a valid Insn (Op::Empty is 0), and the layout matches Vec's.
    unsafe {
        let p = std::alloc::alloc_zeroed(layout) as *mut Insn;
        assert!(!p.is_null(), "out of memory");
        Vec::from_raw_parts(p, n, n)
    }
}

impl Default for Bus {
    fn default() -> Self {
        Self::new()
    }
}

impl Bus {
    pub fn new() -> Self {
        let mut map = vec![NONE; 1 << 16];
        let mut at = 0u32;
        for (_, base, size) in RAM {
            for p in 0..size >> 16 {
                map[((base >> 16) + p) as usize] = at + (p << 16);
            }
            at += size;
        }
        let total = at as usize;
        #[cfg(feature = "probe")]
        let total = total + 65536;
        Bus {
            #[cfg(feature = "probe")]
            probe: None,
            #[cfg(feature = "probe")]
            replay: None,
            #[cfg(feature = "probe")]
            watch: None,
            #[cfg(feature = "probe")]
            guide: None,
            mem: vec![0; total + 8],
            map,
            cache: zeroed_cache(total / 2 + 4),
            has_code: vec![false; total / 256 + 1],
            #[cfg(translates)]
            jit: None,
            exclusive: [None; 2],
            sev: false,
            io: Box::new(Io::new()),
            spare: Some(Box::new(Io::new())),
            who: (0, 0),
        }
    }

    /// Mount just the reserved page. The default board has no such mapping.
    #[cfg(feature = "probe")]
    pub fn mount_lab_page(&mut self) -> Result<(), &'static str> {
        let slot = &mut self.map[(LAB_PAGE.start >> 16) as usize];
        if *slot != NONE || self.probe.is_some() {
            return Err("lab page is in use");
        }
        *slot = (self.mem.len() - 8 - 65536) as u32;
        Ok(())
    }

    #[inline(always)]
    fn at(&self, a: u32) -> Option<usize> {
        let base = self.map[(a >> 16) as usize];
        if base == NONE { None } else { Some((base + (a & 0xffff)) as usize) }
    }

    pub(crate) fn in_ram(&self, a: u32) -> bool {
        self.at(a).is_some()
    }

    #[inline(always)]
    pub fn fetch(&mut self, pc: u32) -> Insn {
        if let Some(o) = self.at(pc) {
            if self.cache[o >> 1].len == 0 {
                self.fill(pc, o);
            }
            // Copied field by field, and never lent to a function that isn't inlined, so that it stays in registers.
            let Insn { op, len, rd, rn, rm, ra, s, st, sa, imm } = self.cache[o >> 1];
            let insn = Insn { op, len, rd, rn, rm, ra, s, st, sa, imm };
            #[cfg(feature = "probe")]
            if let Some(watch) = &mut self.watch {
                watch.observe(self.who, pc, insn.len as u32, crate::probe::Access::Fetch);
            }
            insn
        } else {
            #[cfg(feature = "probe")]
            if let Some(image) = &mut self.replay
                && self.probe.as_ref().map_or(image.running, |p| p.candidate)
                && let Some(insn) = image.fetch(pc)
            {
                return insn;
            }
            Insn { op: Op::Undefined, len: 2, ..Insn::default() }
        }
    }

    #[cold]
    #[inline(never)]
    fn fill(&mut self, pc: u32, o: usize) {
        let hw1 = u16::from_le_bytes([self.mem[o], self.mem[o + 1]]);
        let hw2 = if is_wide(hw1) { u16::from_le_bytes([self.mem[o + 2], self.mem[o + 3]]) } else { 0 };
        let mut i = decode(pc, hw1, hw2);
        // Probes are to see every access.
        if cfg!(not(feature = "probe")) && i.op == Op::LdrI && i.len == 2 {
            i.ra = crate::skip::kind(&self.mem, o);
            if i.ra != 0 {
                i.op = Op::LdrWait;
            }
        }
        self.cache[o >> 1] = i;
        self.has_code[o >> 8] = true;
        self.has_code[(o + 2) >> 8] = true;
    }

    /// Turns translation of the processors' code on or off.
    #[cfg(translates)]
    pub fn translate(&mut self, on: bool) {
        self.jit = if on { crate::arm::Jit::new(self.mem.len()).map(Box::new) } else { None };
    }

    /// Runs translated code from the core's address for at most `budget` instructions. `resumes` says that it stopped
    /// there for its turn's end. Returns how many ran; with none, the interpreter is to do the next.
    #[cfg(translates)]
    #[inline(always)]
    pub(crate) fn run_translated(&mut self, cpu: &mut crate::cpu::Cpu, resumes: bool, budget: u64) -> u64 {
        let Some(at) = self.at(cpu.pc) else { return 0 };
        if cpu.it != 0 || cpu.fpscr >> 22 & 3 != 0 {
            return 0;
        }
        let Some(mut jit) = self.jit.take() else { return 0 };
        let mut to = jit.find(at, resumes);
        if to.is_none() {
            let (mut insns, mut o) = (vec![], at);
            // Not past the 64 KB, as the next may lie elsewhere.
            while insns.len() < 48 && o >> 16 == at >> 16 {
                let i = self.fetch(cpu.pc.wrapping_add((o - at) as u32));
                o += i.len as usize;
                insns.push(i);
            }
            jit.compile(&crate::arm::Source { pc: cpu.pc, at, insns }, &|pc| self.at(pc));
            to = jit.find(at, false);
        }
        let ran = match to {
            // SAFETY: the pointers are this bus's own, and `to` comes from `find`.
            Some(Ok(to)) => budget - unsafe { jit.run(to, cpu, self.mem.as_mut_ptr(), self.map.as_ptr(), self.has_code.as_ptr(), budget) },
            _ => 0,
        };
        self.jit = Some(jit);
        cpu.cycles += ran;
        ran
    }

    #[inline(always)]
    fn wrote(&mut self, o: usize, n: usize) {
        if self.has_code[o >> 8] || self.has_code[(o + n - 1) >> 8] {
            self.invalidate(o, n);
        }
    }

    #[cold]
    #[inline(never)]
    fn invalidate(&mut self, o: usize, n: usize) {
        for s in (o >> 1).saturating_sub(1)..(o + n).div_ceil(2) {
            self.cache[s] = Insn::default();
        }
        #[cfg(translates)]
        if let Some(jit) = &mut self.jit {
            jit.changed(o, n);
        }
    }

    #[inline(always)]
    pub fn read32(&mut self, a: u32) -> u32 {
        #[cfg(feature = "probe")]
        if let Some(watch) = &mut self.watch {
            watch.observe(self.who, a, 4, crate::probe::Access::Read);
        }
        match self.at(a) {
            Some(o) => {
                #[cfg(feature = "probe")]
                if self.probe.as_mut().is_some_and(|p| !p.fits(a, 4)) {
                    return 0;
                }
                u32::from_le_bytes(self.mem[o..o + 4].try_into().unwrap())
            }
            None => self.slow_read(a, 4),
        }
    }
    #[inline(always)]
    pub fn read16(&mut self, a: u32) -> u16 {
        #[cfg(feature = "probe")]
        if let Some(watch) = &mut self.watch {
            watch.observe(self.who, a, 2, crate::probe::Access::Read);
        }
        match self.at(a) {
            Some(o) => {
                #[cfg(feature = "probe")]
                if self.probe.as_mut().is_some_and(|p| !p.fits(a, 2)) {
                    return 0;
                }
                u16::from_le_bytes(self.mem[o..o + 2].try_into().unwrap())
            }
            None => self.slow_read(a, 2) as u16,
        }
    }
    #[inline(always)]
    pub fn read8(&mut self, a: u32) -> u8 {
        #[cfg(feature = "probe")]
        if let Some(watch) = &mut self.watch {
            watch.observe(self.who, a, 1, crate::probe::Access::Read);
        }
        match self.at(a) {
            Some(o) => self.mem[o],
            None => self.slow_read(a, 1) as u8,
        }
    }
    #[inline(always)]
    pub fn write32(&mut self, a: u32, v: u32) {
        #[cfg(feature = "probe")]
        if let Some(watch) = &mut self.watch {
            watch.observe(self.who, a, 4, crate::probe::Access::Write);
        }
        match self.at(a) {
            Some(o) => {
                #[cfg(feature = "probe")]
                if self.probe.as_mut().is_some_and(|p| !p.save(a, &self.mem[o..o + 4])) {
                    return;
                }
                self.mem[o..o + 4].copy_from_slice(&v.to_le_bytes());
                self.wrote(o, 4);
            }
            None => self.slow_write(a, 4, v),
        }
    }
    #[inline(always)]
    pub fn write16(&mut self, a: u32, v: u16) {
        #[cfg(feature = "probe")]
        if let Some(watch) = &mut self.watch {
            watch.observe(self.who, a, 2, crate::probe::Access::Write);
        }
        match self.at(a) {
            Some(o) => {
                #[cfg(feature = "probe")]
                if self.probe.as_mut().is_some_and(|p| !p.save(a, &self.mem[o..o + 2])) {
                    return;
                }
                self.mem[o..o + 2].copy_from_slice(&v.to_le_bytes());
                self.wrote(o, 2);
            }
            None => self.slow_write(a, 2, v as u32),
        }
    }
    #[inline(always)]
    pub fn write8(&mut self, a: u32, v: u8) {
        #[cfg(feature = "probe")]
        if let Some(watch) = &mut self.watch {
            watch.observe(self.who, a, 1, crate::probe::Access::Write);
        }
        match self.at(a) {
            Some(o) => {
                #[cfg(feature = "probe")]
                if self.probe.as_mut().is_some_and(|p| !p.save(a, &self.mem[o..o + 1])) {
                    return;
                }
                self.mem[o] = v;
                self.wrote(o, 1);
            }
            None => self.slow_write(a, 1, v as u32),
        }
    }

    /// The word and bit a bit-band alias address refers to.
    fn bit_band(a: u32) -> Option<(u32, u32)> {
        let region = a & 0xfe00_0000;
        (region == 0x2200_0000 || region == 0x4200_0000).then(|| {
            let off = a & 0x01ff_ffff;
            ((region - 0x0200_0000) + (off >> 5 & !3), off >> 2 & 31)
        })
    }

    #[cold]
    #[inline(never)]
    fn slow_read(&mut self, a: u32, size: u32) -> u32 {
        if let Some((word, bit)) = Self::bit_band(a) {
            return self.read32(word) >> bit & 1;
        }
        #[cfg(feature = "probe")]
        if let Some(probe) = &mut self.probe {
            if probe.candidate
                && let Some(value) = self.replay.as_ref().and_then(|image| image.read(a, size as usize))
            {
                return value;
            }
            return probe.read(&self.io, a, size);
        }
        #[cfg(feature = "probe")]
        if let Some(image) = &mut self.replay && image.mapped(a) {
            if let Some(result) = image.read(a, size as usize) {
                return result;
            }
            image.invalid.get_or_insert(a);
            return 0;
        }
        let mut io = self.lend_io();
        let v = io.read(self, a, size);
        self.spare = Some(std::mem::replace(&mut self.io, io));
        v
    }

    #[cold]
    #[inline(never)]
    fn slow_write(&mut self, a: u32, size: u32, v: u32) {
        if let Some((word, bit)) = Self::bit_band(a) {
            let old = self.read32(word);
            return self.write32(word, old & !(1 << bit) | (v & 1) << bit);
        }
        #[cfg(feature = "probe")]
        if let Some(probe) = &mut self.probe {
            return probe.write(&self.io, a, size, v);
        }
        #[cfg(feature = "probe")]
        if let Some(image) = &mut self.replay && image.mapped(a) {
            image.invalid.get_or_insert(a);
            return;
        }
        let mut io = self.lend_io();
        io.write(self, a, size, v);
        self.spare = Some(std::mem::replace(&mut self.io, io));
    }

    fn lend_io(&mut self) -> Box<Io> {
        std::mem::replace(&mut self.io, self.spare.take().expect("a device can't be used by another device"))
    }

    /// Lets every device that is due catch up with `io.now`.
    pub fn poll_io(&mut self) {
        let mut io = self.lend_io();
        io.poll(self);
        self.spare = Some(std::mem::replace(&mut self.io, io));
    }

    /// Copies `bytes` to `a` as a program would, one at a time.
    pub fn load(&mut self, a: u32, bytes: &[u8]) {
        for (i, &b) in bytes.iter().enumerate() {
            self.write8(a + i as u32, b);
        }
    }

    pub fn is_ram(&self, a: u32) -> bool {
        self.at(a).is_some()
    }

    /// Bytes of RAM starting at `a`, without side effects.
    pub fn slice(&self, a: u32, n: usize) -> &[u8] {
        self.at(a).map_or(&[], |o| &self.mem[o..(o + n).min(self.mem.len())])
    }

    /// A word of RAM without side effects, or 0 outside it.
    pub fn peek32(&self, a: u32) -> u32 {
        self.slice(a, 4).try_into().map_or(0, u32::from_le_bytes)
    }
}
