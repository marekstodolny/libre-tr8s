//! A disposable projection of the DSP's control plane for one isolated call.
//! No audio, interrupt delivery or time advancement. In particular, a waiter
//! for a future sample must still be rejected by the call probe.
use super::{
    BASE, DSPM_PROGRAM, Dsp, EVENT_ENV, EVENTS, PROGRAM, PROGRAM_PAGED, Running, decode_data,
    delay, duration, encode_data, env_entry, program_port_base, to_raw, word,
};
use std::collections::BTreeMap;

#[derive(Default)]
pub(crate) struct Shadow {
    data: BTreeMap<u32, f64>,
    words: BTreeMap<u32, u32>,
    envelopes: BTreeMap<u32, Envelope>,
    events: Option<[u32; EVENTS]>,
}

struct Envelope {
    value: f64,
    words: [u32; 4],
    running: Option<Running>,
}

fn done(control: u32) -> u32 {
    control & !(7 << 25) | 6 << 25
}

impl Envelope {
    /// Model the poll preceding the first access. An unfinished ramp does
    /// not update the parameter until the ARM actually reads offset zero.
    fn snapshot(dsp: &Dsp, base: u32, n: usize, sample: u64) -> Self {
        let slot = (base as usize & 0x7fff) / 16;
        let at = word(base);
        let mut e = Self {
            words: std::array::from_fn(|i| dsp.mem.get(at + i)),
            value: dsp.audio.cores[n].params[slot],
            // The DSPs' side knows where a ramp started from.
            running: dsp.audio.side.parts[n / 2].running.iter().copied().find(|r| r.at == at),
        };
        if let Some(r) = e.running
            && sample >= r.start + r.samples
        {
            e.finish(r.timer);
        }
        e
    }

    fn finish(&mut self, timer: bool) {
        if !timer {
            self.words[0] = self.words[3];
            self.value = f32::from_bits(self.words[0]) as f64;
        }
        self.words[2] = done(self.words[2]);
        self.running = None;
    }

    fn get(&mut self, offset: u32, sample: u64) -> u32 {
        if offset != 0 {
            return self.words[(offset / 4) as usize];
        }
        if let Some(r) = self.running
            && !r.timer
        {
            let part = (sample - r.start) as f32 / r.samples as f32;
            let to = f32::from_bits(self.words[3]);
            self.value = (r.from + (to - r.from) * part.min(1.0)) as f64;
        }
        (self.value as f32).to_bits()
    }

    /// The device starts a new ramp on a target write. It first discards
    /// the previous ramp. A raw write to control alone does not start one.
    fn set(&mut self, a: u32, n: usize, sample: u64, v: u32) -> bool {
        self.words[((a & 15) / 4) as usize] = v;
        if a & 15 == 0 {
            self.value = decode_data(v, 0);
        }
        if a & 15 != 12 {
            return false;
        }
        let control = self.words[2];
        let interrupt = control >> 24 & 1 != 0;
        let (samples, timer) = duration(control, f32::from_bits(v));
        if samples == 0 {
            self.finish(timer);
            return interrupt;
        }
        self.running = Some(Running {
            at: word(a & !15),
            dsp: n,
            from: self.value as f32,
            start: sample,
            samples,
            timer,
            interrupt,
        });
        false
    }
}

/// The float, signed fixed point and native views address the same cell.
fn data(dsp: &Dsp, a: u32) -> Option<(u32, u32, f64)> {
    if (0x4111_4000..0x4112_c000).contains(&a) {
        let core = &dsp.audio.cores[((a - 0x4111_4000) >> 14) as usize];
        let view = a >> 12 & 3;
        return (view < 3).then(|| (a & !0x3000, view, core.bank5[(a as usize & 0xfff) / 4]));
    }
    let off = a.checked_sub(BASE + 0x30_0000)?;
    let core = dsp.audio.cores.get((off >> 20) as usize)?;
    let offset = off & 0xf_ffff;
    (offset < 0x6000).then(|| {
        (
            a & !0x6000,
            offset >> 13,
            core.bank0[(a as usize & 0x1fff) / 4],
        )
    })
}

/// CPU reads in these ranges only look at Dsp::mem. The real writer also
/// updates audio-only player and delay state, which cannot feed a subsequent
/// read in a silent probe. Each command still goes in the ordered I/O trace.
fn ordinary(a: u32) -> bool {
    matches!(a,
        0x4110_0004 |
        0x4110_0010..0x4110_0020 | 0x4110_1800 |
        0x4110_003c | 0x4110_2320 | 0x4110_2324 | 0x4110_2344 |
        0x4118_4000..0x4118_5600 | // 176 input descriptors at 32 bytes
        0x411c_0000..0x411c_02c0 | // 176 control words
        0x411c_c000..0x411c_d600 | // 176 routing records
        0x4128_0000..0x412c_0000   // 8192 task records
    ) || delay::entry(a).is_some()
}

fn program_word(a: u32) -> bool {
    (DSPM_PROGRAM..DSPM_PROGRAM + 0x1_0000).contains(&a)
        || (PROGRAM..super::END).contains(&a) && (a - PROGRAM) & 0xf_ffff < 0x1_0000
}

// Control words.
fn port(a: u32) -> bool {
    matches!(a >> 12, 0x41102 | 0x41104..=0x41109)
        && matches!(
            a & 0xfff,
            0x318 | 0x400 | 0x404 | 0x600 | 0x604 | 0x700 | 0x704
        )
}

impl Shadow {
    fn stored(&self, dsp: &Dsp, a: u32) -> u32 {
        self.words
            .get(&a)
            .copied()
            .unwrap_or_else(|| dsp.mem.get(word(a)))
    }

    /// Mirror the byte-addressed constant port into the same disposable
    /// words as direct program writes and the loader's readback window.
    fn put_port(&mut self, dsp: &Dsp, a: u32, v: u32) -> bool {
        let offset = a & 0xfff;
        if let Some(base) = program_port_base(a) {
            let command = self.stored(dsp, a - 4);
            let count = command >> 28;
            if count > 4 {
                return false;
            }
            let bits = if offset == 0x404 {
                to_raw(f32::from_bits(v) as f64)
            } else {
                v
            };
            for i in 0..count {
                let byte = (command + i) & 0xffff;
                let addr = base + (byte & !3);
                let shift = 24 - 8 * (byte & 3);
                let value = bits >> (24 - 8 * i) & 0xff;
                let old = self.stored(dsp, addr);
                self.words
                    .insert(addr, old & !(0xff << shift) | value << shift);
            }
        }
        self.words.insert(a, v);
        true
    }

    /// An acknowledgement in this invocation wins over an already-due
    /// interrupt. Project completions once, before the first status access
    /// or target write, even if the affected envelope hasn't been read yet.
    fn events(&mut self, dsp: &Dsp, sample: u64) -> &mut [u32; EVENTS] {
        self.events.get_or_insert_with(|| {
            let mut events = dsp.events;
            for r in &dsp.running {
                if r.interrupt && sample >= r.start + r.samples {
                    events[EVENT_ENV + r.dsp] = 1;
                }
            }
            events
        })
    }

    pub(crate) fn read(&mut self, dsp: &Dsp, now: u64, a: u32) -> Option<u32> {
        if dsp.audio.on || a & 3 != 0 {
            return None;
        }
        if let Some((key, view, value)) = data(dsp, a) {
            return Some(encode_data(*self.data.get(&key).unwrap_or(&value), view));
        }
        if ordinary(a) || port(a) || program_word(a) || matches!(a, BASE | 0x4110_0008) {
            return Some(self.stored(dsp, a));
        }
        if (PROGRAM - 0x2_0000..super::END).contains(&a)
            && PROGRAM_PAGED.contains(&(0x30_0000 | (a - BASE) & 0xf_ffff))
        {
            return Some(self.stored(dsp, a + 0x2_0000));
        }
        // The cores can be observed on opposite sides of a sample edge.
        // Plain words do not age. Never try to rewind a ramp or an IRQ.
        let sample = now.checked_div(dsp.cycles_per_sample)?;
        if sample < dsp.sample {
            return None;
        }
        if let Some((n, offset)) = env_entry(a) {
            let e = self
                .envelopes
                .entry(a & !15)
                .or_insert_with(|| Envelope::snapshot(dsp, a & !15, n, sample));
            return Some(e.get(offset, sample));
        }
        if (0x4110_0300..0x4110_0378).contains(&a) {
            return Some(self.events(dsp, sample)[((a - 0x4110_0300) / 4) as usize]);
        }
        None
    }

    pub(crate) fn write(&mut self, dsp: &Dsp, now: u64, a: u32, v: u32) -> bool {
        if dsp.audio.on || a & 3 != 0 {
            return false;
        }
        if let Some((key, view, _)) = data(dsp, a) {
            self.data.insert(key, decode_data(v, view));
            return true;
        }
        if port(a) {
            return self.put_port(dsp, a, v);
        }
        if ordinary(a) || program_word(a) {
            self.words.insert(a, v);
            return true;
        }
        let Some(sample) = now.checked_div(dsp.cycles_per_sample) else {
            return false;
        };
        if sample < dsp.sample {
            return false;
        }
        if let Some((n, _)) = env_entry(a) {
            let e = self
                .envelopes
                .entry(a & !15)
                .or_insert_with(|| Envelope::snapshot(dsp, a & !15, n, sample));
            if e.set(a, n, sample, v) {
                self.events(dsp, sample)[EVENT_ENV + n] = 1;
            }
        } else if (0x4110_0300..0x4110_0378).contains(&a) {
            self.events(dsp, sample)[((a - 0x4110_0300) / 4) as usize] = v;
        } else {
            return false;
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::super::CONTROL;
    use super::*;

    const HZ: u64 = 180_000_000;

    #[test]
    fn all_aliases_share_quantized_storage_at_the_edges_of_both_banks() {
        let mut shadow = Shadow::default();
        let live = Dsp::new(HZ);
        let mut reference = Dsp::new(HZ);
        for core in 0..6 {
            for (base, width) in [
                (0x4111_4000 + (core << 14), 4096),
                (0x4140_0000 + (core << 20), 8192),
            ] {
                for offset in [0, 4, width - 4] {
                    for writer in 0..3 {
                        let a = base + writer * width + offset;
                        for value in [0, 1, 0x8000_0000, 0xff7f_ffff, 0x3e97_5309, 0x7fc0_0001] {
                            assert!(shadow.write(&live, 0, a, value));
                            reference.write(a, value);
                            for reader in 0..3 {
                                let other = base + reader * width + offset;
                                assert_eq!(
                                    shadow.read(&live, 0, other),
                                    Some(reference.read(other)),
                                    "{a:08x} to {other:08x}"
                                );
                            }
                        }
                    }
                }
            }
        }
        assert_eq!(live.writes, 0);
    }

    #[test]
    fn projects_expiry_only_once_then_honors_acknowledgement_and_new_commands() {
        for n in [0, 5] {
            for elapsed in [0, 1, 192, 383, 384, 385] {
                let a = 0x414a_0030 + (n << 20);
                let event = 0x4110_0320 + 4 * n;
                let mut shadow = Shadow::default();
                let mut dsp = Dsp::new(HZ);
                dsp.write(a + 8, 0x0900_0000); // 4 ms with IRQ
                dsp.write(a + 12, 1f32.to_bits());
                let now = elapsed * dsp.cycles_per_sample;
                let mut reference = Dsp::new(HZ);
                reference.write(a + 8, 0x0900_0000);
                reference.write(a + 12, 1f32.to_bits());
                reference.poll(now, &[]);
                for at in [event, a + 8, a, a + 12] {
                    assert_eq!(shadow.read(&dsp, now, at), Some(reference.read(at)));
                }
                for (at, bits) in [
                    (event, 0),
                    (a + 8, 0x2500_0000),
                    (a + 12, 0x3380_0000),
                    (a + 12, 0),
                    (event, 0),
                    (a + 8, 0x0d00_0000),
                    (a + 12, 0x3eaa_aaab),
                    (a + 8, 0x0900_0000),
                    (a + 12, 0x3f00_0000),
                    (a, 0x3f80_0000),
                ] {
                    assert!(shadow.write(&dsp, now, at, bits));
                    reference.write(at, bits);
                    for read in [a, a + 4, a + 8, a + 12, event] {
                        assert_eq!(
                            shadow.read(&dsp, now, read),
                            Some(reference.read(read)),
                            "elapsed={elapsed} addr={at:08x} value={bits:08x} read={read:08x}"
                        );
                    }
                }
                assert_eq!((dsp.writes, dsp.sample, dsp.running.len()), (2, 0, 1));
                assert_eq!(dsp.read(event), 0);
            }
        }
    }

    #[test]
    fn replacing_a_partial_ramp_depends_on_whether_it_was_read() {
        let a = 0x415a_19f0;
        for earlier_read in [true, false] {
            let mut shadow = Shadow::default();
            let mut dsp = Dsp::new(HZ);
            dsp.write(a + 8, 0x0800_0000);
            dsp.write(a + 12, 1f32.to_bits());
            let now = dsp.cycles_per_sample * 192;
            if earlier_read {
                assert_eq!(shadow.read(&dsp, now, a), Some(0.5f32.to_bits()));
            }
            assert!(shadow.write(&dsp, now, a + 12, 2f32.to_bits()));
            let projected = shadow.read(&dsp, now, a);
            dsp.poll(now, &[]);
            if earlier_read {
                dsp.read(a);
            }
            dsp.write(a + 12, 2f32.to_bits());
            assert_eq!(projected, Some(dsp.read(a)));
        }
    }

    #[test]
    fn ordinary_words_and_data_are_independent_of_the_current_sample_edge() {
        let mut shadow = Shadow::default();
        let mut dsp = Dsp::new(HZ);
        dsp.poll(HZ / 1000, &[]);
        for a in [
            0x4110_0010,
            0x4110_001c,
            0x4110_1800,
            0x4111_4400,
            0x411c_c000,
        ] {
            let value = 0.5f32.to_bits();
            assert!(shadow.write(&dsp, 0, a, value));
            assert_eq!(shadow.read(&dsp, 0, a), Some(value));
            assert_eq!(dsp.read(a), 0);
        }
        for a in [0x4110_0300, 0x414a_0000, 0x414a_000c] {
            assert!(!shadow.write(&dsp, 0, a, 1));
            assert_eq!(shadow.read(&dsp, 0, a), None);
        }
    }

    #[test]
    fn dspm_last_halfword_reaches_its_own_program() {
        // A program may end in half a word, which reads back in the high half.
        let mut live = Dsp::new(HZ);
        let mut frozen = Dsp::new(HZ);
        let mut probe = Shadow::default();
        let tail = 0x4126_0020;
        for dsp in [&mut live, &mut frozen] {
            dsp.write(tail, 0x1234_5678);
            dsp.write(PROGRAM + 32, 0x9876_5432);
        }
        for (a, v) in [(0x4110_2700, 0x2006_0020), (0x4110_2704, 0xabcd_0000)] {
            live.write(a, v);
            assert!(probe.write(&frozen, 0, a, v));
        }
        assert_eq!(live.read(tail), 0xabcd_5678);
        assert_eq!(probe.read(&frozen, 0, tail), Some(0xabcd_5678));
        assert_eq!(frozen.read(tail), 0x1234_5678);
        assert_eq!(live.read(PROGRAM + 32), 0x9876_5432);
        assert_eq!(probe.read(&frozen, 0, PROGRAM + 32), Some(0x9876_5432));
        assert_eq!(probe.read(&frozen, 0, 0x4127_0000), None);
    }

    #[test]
    fn control_port_and_direct_store_share_the_loader_readback() {
        for core in [0, 5] {
            let mut dsp = Dsp::new(HZ);
            let frozen = Dsp::new(HZ);
            let mut probe = Shadow::default();
            let port = CONTROL + (core << 12);
            let base = PROGRAM + (core << 20);
            let operations = [
                (base, 0xaabb_ccdd),
                (base + 4, 0x0102_0304),
                (port + 0x700, 0x4000_0001),
                (port + 0x704, 0x1020_3040),
                (port + 0x400, 0x3000_ffff),
                (port + 0x404, 0.5f32.to_bits()),
            ];
            for (a, v) in operations {
                assert!(probe.write(&frozen, 0, a, v));
                dsp.write(a, v);
                for slot in [base, base + 4, base + 0xfffc] {
                    for view in [slot, slot - 0x2_0000] {
                        assert_eq!(probe.read(&frozen, 0, view), Some(dsp.read(view)));
                    }
                    assert_eq!(frozen.mem.get(word(slot)), 0);
                }
            }
            assert!(probe.write(&frozen, 0, port + 0x700, 0x5000_0000));
            assert!(!probe.write(&frozen, 0, port + 0x704, 0));
        }
    }

    #[test]
    fn plain_record_words_are_private_while_command_ports_stay_blocked() {
        let mut shadow = Shadow::default();
        let mut dsp = Dsp::new(HZ);
        for a in [
            0x4118_4000,
            0x4118_55fc,
            0x411c_0000,
            0x411c_02bc,
            0x411c_c00c,
            0x411c_d5fc,
            0x4128_0000,
            0x412b_fffc,
            0x4144_4008,
            0x4154_0010,
        ] {
            dsp.write(a, 0);
            assert!(shadow.write(&dsp, 0, a, 5));
            assert_eq!(shadow.read(&dsp, 0, a), Some(5));
            assert_eq!(dsp.read(a), 0);
        }
        for a in [
            BASE + 12,
            BASE + 0x44,
            0x4111_7000,
            0x4118_5600,
            0x411c_02c0,
            0x411c_d600,
            0x412c_0000,
            0x4149_0000,
        ] {
            assert!(!shadow.write(&dsp, 0, a, 1));
            assert_eq!(shadow.read(&dsp, 0, a), None);
        }
        dsp.audio.on = true;
        assert!(!shadow.write(&dsp, 0, 0x4111_4000, 1));
        assert_eq!(shadow.read(&dsp, 0, 0x4110_0334), None);
    }
}
