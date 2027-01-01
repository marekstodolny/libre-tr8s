//! Leaves out turns of the loops in which the firmware waits, when nothing can come of them.
//!
//! The firmware often doesn't sleep while it waits but reads a flag over and over, which costs the device
//! nothing and us as much as real work. A core runs up to a time slice's end without interrupts and
//! without the other core, so until then every turn is like the last. [`Bus`] marks the first
//! instruction of such loops when it decodes it, and the core then does all turns but one at once. The
//! last one that fits runs as usual, so registers, flags, memory and time are as if all had.

use crate::bus::Bus;
use crate::cpu::Cpu;
use crate::decode::Insn;
use crate::io::{flash, serial};

/// A stretch of the firmware with a loop in it, known by its checksum. Another version may do it another way: then
/// it runs in full.
struct Known {
    /// Where the loop's turn starts in it, in bytes.
    turn: usize,
    size: usize,
    sum: u64,
}

/// Copies the boot flash to RAM by the byte, sending one for each that it gets. For half a second at the start,
/// and after storing something.
const FLASH: Known = Known { turn: 0, size: 52, sum: 0xa794_046d_f0ee_3215 };

#[derive(Clone, Copy, PartialEq)]
#[repr(u8)]
enum Kind {
    /// A wait for a flag that counts its turns and gives up after many. It is most of what core 0 does while the
    /// screen saver runs and while a kit loads.
    Patient = 1,
    Flash,
    Flag,
}

impl Known {
    fn is_at(&self, mem: &[u8], at: usize) -> bool {
        at.checked_sub(self.turn).and_then(|from| mem.get(from..from + self.size)).is_some_and(|code| sum(code) == self.sum)
    }
}

/// 64-bit FNV-1a.
fn sum(bytes: &[u8]) -> u64 {
    bytes.iter().fold(0xcbf2_9ce4_8422_2325, |h, &b| (h ^ b as u64).wrapping_mul(0x100_0000_01b3))
}

/// Which kind of loop has its turn start at `at`, a 16-bit load of a word: for [`Insn::ra`], or 0.
pub fn kind(mem: &[u8], at: usize) -> u8 {
    let half = |a: usize| mem.get(a..a + 2).map_or(0, |b| u16::from_le_bytes([b[0], b[1]]));
    if is_flag(half(at), half(at + 2), half(at + 4)) {
        Kind::Flag as u8
    } else if at >= 18 && is_patient(&std::array::from_fn(|i| half(at - 18 + 2 * i))) {
        Kind::Patient as u8
    } else if FLASH.is_at(mem, at) {
        Kind::Flash as u8
    } else {
        0
    }
}

/// A load of a word into `x`, a test of `x`, and a conditional branch back to the load.
fn is_flag(load: u16, test: u16, branch: u16) -> bool {
    let (x, y) = (load & 7, load >> 3 & 7);
    let tests = match test >> 11 {
        // CMP with a number.
        0b00101 => test >> 8 & 7 == x,
        // A shift for one bit of it, into any register but the address.
        0b00000 | 0b00001 => test >> 3 & 7 == x && test & 7 != y,
        // TST and CMP with a register.
        0b01000 => matches!(test >> 6, 0x108 | 0x10a),
        _ => false,
    };
    load >> 11 == 0b01101 && x != y && tests && branch >> 12 == 0xd && branch >> 8 & 15 < 14 && branch & 0xff == 0xfc
}

/// The 12 halfwords of a loop that starts with the tenth: a load of a word into `x`, `x == 0` to leave, then back to the
/// first, which count a turn on the stack in `n` and go on to the load unless that passes `most`.
fn is_patient(code: &[u16; 12]) -> bool {
    let [take, add, put, compare, on, _, _, _, _, load, test, back] = *code;
    let (n, most) = (take >> 8 & 7, compare >> 3 & 7);
    let (x, y) = (load & 7, load >> 3 & 7);
    let counts = take >> 11 == 0b10011 && put == take & !0x800 && (add == 0x3001 | n << 8 || add == 0x1c40 | n << 3 | n);
    // BLT or BLE.
    let limited = compare == 0x4280 | most << 3 | n && matches!(on, 0xdb03 | 0xdd03);
    let waits = load >> 11 == 0b01101 && test == 0x2800 | x << 8 && back == 0xd1f3;
    counts && limited && waits && ![x, n].iter().any(|r| [y, most].contains(r))
}

impl Cpu {
    /// At the first instruction of a turn, before it does anything. `cycles` counts it already.
    #[cold]
    #[inline(never)]
    pub(crate) fn skip(&mut self, bus: &mut Bus, i: Insn) {
        // Cycles that a turn takes.
        let turn = match i.ra {
            k if k == Kind::Patient as u8 => 8,
            k if k == Kind::Flash as u8 => 17,
            _ => 3,
        };
        let left = (self.skip_to + 1).saturating_sub(self.cycles) / turn;
        if left < 2 || self.check {
            return;
        }
        let turns = left - 1;
        let flag = self.r[i.rn as usize].wrapping_add(i.imm);
        let skip = match i.ra {
            k if k == Kind::Patient as u8 => self.count(bus, flag, turns),
            k if k == Kind::Flash as u8 => self.copy(bus, turns),
            // A device's register may change by being read, or with time. Serial status does neither: channels
            // only move on between slices, or when written to.
            _ => (bus.in_ram(flag) || serial::channel_at(flag).is_some_and(|c| c.1 == 4)) && self.goes_on(bus, flag, &i),
        };
        if skip {
            self.cycles += turns * turn;
            self.skipped[i.ra as usize - 1] += turns;
        }
    }

    /// Whether the loop on a flag turns again: does its test. A turn that follows does the same once more.
    fn goes_on(&mut self, bus: &mut Bus, flag: u32, i: &Insn) -> bool {
        self.r[i.rd as usize] = bus.read32(flag);
        let test = bus.fetch(self.pc + 2);
        self.exec(bus, &test);
        self.cond((bus.read16(self.pc + 4) >> 8 & 15) as u8)
    }

    fn count(&mut self, bus: &mut Bus, flag: u32, turns: u64) -> bool {
        let counter = self.r[13].wrapping_add(4 * (bus.read16(self.pc - 18) as u32 & 0xff));
        let most = self.r[bus.read16(self.pc - 12) as usize >> 3 & 7] as i32;
        if flag == counter || !bus.in_ram(flag) || !bus.in_ram(counter) || bus.read32(flag) == 0 {
            return false;
        }
        let count = bus.read32(counter) as i32;
        let to = count.checked_add(turns as i32).filter(|to| *to < most);
        to.inspect(|&to| bus.write32(counter, to as u32)).is_some()
    }

    fn copy(&mut self, bus: &mut Bus, turns: u64) -> bool {
        let (to, room, n) = (self.r[7], self.r[9], turns as u32);
        if self.r[4] != flash::BASE || room <= n || bus.io.qspi.exchanging() <= n || !bus.in_ram(to) || !bus.in_ram(to.wrapping_add(n)) {
            return false;
        }
        for a in to..to + n {
            // One byte goes out for each that comes in.
            bus.io.qspi.write(0x50, 1, self.r[0] & 0xff);
            let v = bus.io.qspi.read(0x90, 1);
            bus.write8(a, v as u8);
        }
        self.r[7] += n;
        self.r[9] -= n;
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_known_loop_is_found_only_where_its_turn_starts() {
        let mem: Vec<u8> = (0..64).collect();
        let known = Known { turn: 6, size: 20, sum: sum(&mem[10..30]) };
        assert_eq!((0..100).filter(|&at| known.is_at(&mem, at)).collect::<Vec<_>>(), [16]);
        // The published value for one letter.
        assert_eq!(sum(b"a"), 0xaf63_dc4c_8601_ec8c);
    }

    #[test]
    fn only_loops_that_change_nothing_count() {
        for (how, [a, b, c]) in [
            ("ldr r3,[r2,#4]; tst r3,r1; beq", [0x6853, 0x420b, 0xd0fc]),
            ("ldr r3,[r2,#4]; lsls r1,r3,#5; bpl", [0x6853, 0x0159, 0xd5fc]),
            ("ldr r0,[r5,#12]; cmp r0,#7; bne", [0x68e8, 0x2807, 0xd1fc]),
            ("ldr r0,[r5,#12]; cmp r0,r4; bcs", [0x68e8, 0x42a0, 0xd2fc]),
        ] {
            assert!(is_flag(a, b, c), "{how}");
        }
        for (why, [a, b, c]) in [
            ("counts", [0x6853, 0x3001, 0xd0fc]),
            ("tests something else", [0x6853, 0x2800, 0xd0fc]),
            ("goes elsewhere", [0x6853, 0x420b, 0xd0fb]),
            ("changes the address", [0x6853, 0x005a, 0xd0fc]),
            ("loads over the address", [0x6852, 0x420a, 0xd0fc]),
            ("is a system call", [0x6853, 0x420b, 0xdffc]),
            ("stores", [0x6053, 0x420b, 0xd0fc]),
        ] {
            assert!(!is_flag(a, b, c), "{why}");
        }
    }

    #[test]
    fn a_wait_that_gives_up_is_known_by_its_shape() {
        // ldr r1,[sp,#8]; adds r1,#1; str r1,[sp,#8]; cmp r1,r4; ble; four others; ldr r2,[r5,#4]; cmp r2,#0; bne
        let code = [0x9902, 0x3101, 0x9102, 0x42a1, 0xdd03, 0, 0, 0, 0, 0x686a, 0x2a00, 0xd1f3];
        assert!(is_patient(&code));
        for (why, at, half) in [
            ("counts another word", 2, 0x9103),
            ("counts by two", 1, 0x3102),
            ("has no limit", 4, 0xe003),
            ("goes on when the flag is clear", 11, 0xd0f3),
            ("loads over the address", 9, 0x686d),
            ("loads over the limit", 9, 0x686c),
        ] {
            let mut code = code;
            code[at] = half;
            assert!(!is_patient(&code), "{why}");
        }
    }
}
