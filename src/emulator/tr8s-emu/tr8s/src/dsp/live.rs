//! Running the DSPs for live sound: each pair does several samples before the next pair starts, or
//! all three pairs run at once on threads of their own (`crew.rs`).
//!
//! The six programs together are larger than a processor's instruction cache, so taking turns every
//! sample is slow. Bus words are noted by sample instead of stored. What a pair sends forward still
//! arrives exactly one sample later. What goes back arrives `BACK` samples later, 0.18 ms, so that the
//! pair before can run ahead. Which thread does what changes nothing in the sound.

use super::exec::{COMMON, Core, DSPS, Shared, bus_targets, trade};
use super::ext_in::{self, ExtIn};
use super::player::Player;
use super::side::{Event, Part, Words};
use super::{Batch, heard, plug, usb};
use crate::io::triggers::Assign;
use std::cell::UnsafeCell;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering::*};

pub const PAIRS: usize = DSPS / 2;
const BACK: u64 = 17;
/// Samples remembered, a power of two above twice `BACK`.
const KEPT: usize = 64;
/// More bus words than a sample's budget of instructions can send, and than the programs send in the
/// `BACK` samples that one pair may be ahead of another.
const MOST: usize = 0x4000;
/// Samples a pair does before it tells the others.
const TELL: u64 = 4;

/// A bus word on its way: where to in the receiving DSP, with bit 15 for the pair's second one if it
/// goes to only one of them.
#[derive(Clone, Copy, Default)]
#[repr(C)]
pub struct Word {
    pub at: u64,
    pub value: f64,
}

/// Whether a store goes back, and its `Word::at`.
pub fn address(from: usize, at: usize) -> Option<(usize, u64)> {
    match bus_targets(from, at) {
        [Some((_, i)), Some(_)] => Some((0, i as u64)),
        [Some((to, i)), None] => Some((1, i as u64 | (to as u64 & 1) << 15)),
        _ => None,
    }
}

struct Notes {
    words: Vec<UnsafeCell<Word>>,
    /// First and last of each remembered sample.
    spans: [UnsafeCell<(usize, usize)>; KEPT],
}

/// Everything sent lately, by sender and direction.
pub struct Links(Vec<[Notes; 2]>);

// Only the sender writes its notes, and others read those of samples it is done with; see `Round`.
unsafe impl Sync for Links {}

impl Links {
    pub fn new() -> Links {
        let notes = || Notes {
            words: (0..2 * MOST).map(|_| Default::default()).collect(),
            spans: std::array::from_fn(|_| Default::default()),
        };
        Links((0..DSPS).map(|_| [notes(), notes()]).collect())
    }

    /// Gives a core room for what it sends during sample `at`, and its bus what has arrived.
    ///
    /// # Safety
    /// Nobody else may run this core, and the samples it takes from must be done.
    unsafe fn before(&self, at: u64, core: &mut Core, shared: &mut Shared) {
        let n = core.n;
        let mut take = |from: usize, back: usize, when: u64| {
            let notes = &self.0[from][back];
            let (first, last) = unsafe { *notes.spans[when as usize % KEPT].get() };
            for w in &notes.words[first..last] {
                let w = unsafe { *w.get() };
                if back == 0 || w.at >> 15 == n as u64 & 1 {
                    shared.bus[w.at as usize & 0x7ff] = w.value;
                }
            }
        };
        if n >= 2 {
            take((n & !1) - 2, 0, at.wrapping_sub(1));
            take((n & !1) - 1, 0, at.wrapping_sub(1));
        }
        if n < DSPS - 2 {
            take((n & !1) + 2, 1, at.wrapping_sub(BACK));
            take((n & !1) + 3, 1, at.wrapping_sub(BACK));
        }
        for (back, notes) in self.0[n].iter().enumerate() {
            let last = unsafe { *notes.spans[at.wrapping_sub(1) as usize % KEPT].get() }.1;
            let first = if last >= MOST { 0 } else { last };
            unsafe { *notes.spans[at as usize % KEPT].get() = (first, first) };
            // The whole of `words`, so that the core may go on from there.
            core.sent[back] = unsafe { (notes.words.as_ptr() as *mut Word).add(first) };
        }
    }

    /// # Safety
    /// As for `before`.
    unsafe fn after(&self, at: u64, core: &Core) {
        for (back, notes) in self.0[core.n].iter().enumerate() {
            let sent = (core.sent[back] as usize - notes.words.as_ptr() as usize) / size_of::<Word>();
            unsafe { (*notes.spans[at as usize % KEPT].get()).1 = sent };
        }
    }
}

/// On a cache line of its own, as every thread keeps looking at it.
#[repr(align(128))]
#[derive(Default)]
struct Progress {
    /// Samples of the round this pair has done.
    done: AtomicU64,
    /// Whether a thread is running it.
    taken: AtomicBool,
}

/// Samples to run, with what the ARM cores wrote meanwhile, and all that takes.
///
/// Whoever has set a pair's `taken` may use its two cores and what else `sample` says belongs to it.
pub struct Round<'a> {
    mem: &'a Words,
    events: &'a [Event],
    parts: *mut Part,
    pub store: &'a [u8],
    pub links: &'a Links,
    pub cores: *mut Core,
    pub shared: *mut Shared,
    common: *mut [f64; COMMON],
    pub player: *mut Player,
    pub ext_in: *mut ExtIn,
    pub usb: *mut usb::Stream,
    pub triggers: *mut Assign,
    pub out: *mut Vec<[f32; 8]>,
    pub cycles_per_sample: u64,
    /// Samples run before.
    pub ran: u64,
    /// The samples of machine time to run.
    times: &'a [u64],
    pub count: u64,
    pairs: [Progress; PAIRS],
    /// A thread gave up, so the others would wait for ever.
    broken: AtomicBool,
}

unsafe impl Sync for Round<'_> {}

impl<'a> Round<'a> {
    /// # Safety
    /// The pointers must stay valid, `cores` and `shared` for all six DSPs, and unused by others until
    /// `work` has returned everywhere.
    pub unsafe fn new(
        times: &'a [u64], store: &'a [u8], audio: &'a mut super::Audio, cycles_per_sample: u64,
    ) -> Round<'a> {
        Round {
            store, cycles_per_sample, times,
            count: times.len() as u64,
            mem: &audio.side.mem,
            events: &audio.side.events,
            parts: audio.side.parts.as_mut_ptr(),
            links: &audio.links,
            cores: audio.cores.as_mut_ptr(),
            shared: audio.shared.as_mut_ptr(),
            common: &mut audio.common,
            player: &mut audio.player,
            ext_in: &mut audio.ext_in,
            usb: &mut audio.usb,
            triggers: &mut audio.triggers,
            out: &mut audio.out,
            ran: audio.ran,
            pairs: Default::default(),
            broken: false.into(),
        }
    }

    /// The pair that has to get on before `pair` can do sample `i`.
    fn waits_for(&self, pair: usize, i: u64) -> Option<usize> {
        let done = |pair: usize| self.pairs[pair].done.load(Acquire);
        if pair > 0 && done(pair - 1) < i {
            return Some(pair - 1);
        }
        (pair + 1 < PAIRS && done(pair + 1) + BACK <= i).then_some(pair + 1)
    }

    /// Runs whatever can be run until the round is over, `first` before other pairs.
    pub fn work(&self, first: usize) {
        /// Lets the others know if this thread panics.
        struct Watch<'a>(&'a AtomicBool);
        impl Drop for Watch<'_> {
            fn drop(&mut self) {
                if std::thread::panicking() {
                    self.0.store(true, Release);
                }
            }
        }
        let _watch = Watch(&self.broken);
        loop {
            let mut over = true;
            for pair in (0..PAIRS).map(|k| (first + k) % PAIRS) {
                let p = &self.pairs[pair];
                let done = p.done.load(Acquire);
                over &= done == self.count;
                if done < self.count && self.waits_for(pair, done).is_none() && !p.taken.swap(true, Acquire) {
                    self.advance(pair);
                    p.taken.store(false, Release);
                    break;
                }
            }
            if over {
                return;
            }
            assert!(!self.broken.load(Acquire), "another thread of the DSPs failed");
            std::hint::spin_loop();
        }
    }

    /// Takes a pair as far as it gets, waiting only for pairs that others are running.
    fn advance(&self, pair: usize) {
        // Another thread may have translated this pair's code.
        #[cfg(target_arch = "aarch64")]
        unsafe { std::arch::asm!("isb") };
        let p = &self.pairs[pair];
        let mut i = p.done.load(Acquire);
        while i < self.count {
            if let Some(other) = self.waits_for(pair, i) {
                p.done.store(i, Release);
                if !self.pairs[other].taken.load(Acquire) || self.broken.load(Acquire) {
                    return;
                }
                std::hint::spin_loop();
                continue;
            }
            // `taken` is ours, and `waits_for` says the others are done with what this reads.
            unsafe { self.sample(pair, i) };
            i += 1;
            if i % TELL == 0 {
                p.done.store(i, Release);
            }
        }
        p.done.store(i, Release);
    }

    unsafe fn sample(&self, pair: usize, i: u64) {
        let now = self.times[i as usize];
        let (cores, shared) = unsafe {
            (std::slice::from_raw_parts_mut(self.cores.add(2 * pair), 2), std::slice::from_raw_parts_mut(self.shared.add(2 * pair), 2))
        };
        let part = unsafe { &mut *self.parts.add(pair) };
        let player = (pair == 0).then(|| unsafe { &mut *self.player });
        part.reach(now, pair, self.mem, self.events, cores, player, self.store.len());
        let batch = Batch { mem: self.mem, running: &part.running };
        if pair == PAIRS - 1 {
            unsafe { (*self.usb).before(now, &mut shared[1].usb) };
        }
        if pair == 0 {
            unsafe { (*self.player).sample(self.mem, self.store, cores, shared) };
        }
        if pair == ext_in::DSP / 2 {
            plug(&mut shared[ext_in::DSP % 2], unsafe { (*self.ext_in).next(now) });
        }
        // The second first, so that what the first tells it arrives a sample later.
        for n in [1, 0] {
            let (core, shared) = (&mut cores[n], &mut shared[n]);
            unsafe { self.links.before(self.ran + i, core, shared) };
            batch.sample(now, 2 * pair + n, core, shared);
            unsafe { self.links.after(self.ran + i, core) };
        }
        if pair == PAIRS - 1 {
            unsafe { trade(shared, &mut *self.common) };
            let out = heard(&shared[1]);
            unsafe {
                (*self.usb).after(&shared[1].usb);
                (*self.triggers).sample(now, &out[2..], self.cycles_per_sample);
                (*self.out).push(out);
            }
        }
    }
}
