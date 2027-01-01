//! Live sound. The audio device sets the clock, and what the Mac can't do in time is left out rather
//! than played late.
use rune::media::{AudioOutput, AudioOutputSpec, SampleFormat};
use std::sync::{Arc, Mutex};
use follow::Beside;
use std::sync::atomic::{AtomicBool, AtomicU32, AtomicU64, Ordering::*};
use std::time::Duration;
use crate::usb_device::UsbDevice;
use tr8s_emu::dsp::SAMPLE_HZ;
use tr8s_emu::dsp::usb::TO_COMPUTER;
use tr8s_emu::stretch::Stretch;
use tr8s_emu::tail::fade;

mod follow;

/// The DSPs' own levels are low, and how much the device's analog side adds isn't known. This brings
/// a quiet pattern to about half of full scale. Louder ones are turned down to `CEILING`, and it
/// comes back up over some seconds.
const GAIN: f32 = 32.0;
const CEILING: f32 = 0.6;
const RETURN: f32 = 1.0 - 1.0 / (4.0 * SAMPLE_HZ as f32);
const MS: u64 = SAMPLE_HZ / 1000;
/// Sound kept ready for the audio device: as little as works, within these limits.
const USB_MIN: u64 = 6 * MS;
// Rune can fill a whole Core Audio buffer in back-to-back reads. At 44.1 kHz,
// 512 frames plus resampling lookahead take about 12.3 ms at our rate. Leave
// more than 30% in the ring so pace() still runs every sample after that burst.
const SPEAKER_MIN: u64 = 18 * MS;
const MOST: u64 = 30 * MS;
/// The share of the time to spend, which leaves room for hiccups.
const LOAD: f64 = 0.75;
const RESERVE: f64 = 0.3;
const LOWEST: f64 = 0.02;
const LOST: u64 = 1000 * MS;
const STARTING: u64 = 5000 * MS;
const ROOM: u64 = 16384;

/// Samples on their way from the engine's thread to the audio device's, or back, without locks.
pub struct Ring {
    channels: usize,
    samples: Vec<AtomicU32>,
    /// Counts of samples ever put in and taken out. Time doesn't wait: what the device had to do
    /// without counts as taken, and is thrown away when it comes.
    made: AtomicU64,
    played: AtomicU64,
    /// Times the device found nothing.
    missed: AtomicU64,
    /// Nothing is coming, on purpose.
    resting: AtomicBool,
}

impl Ring {
    pub fn new(channels: usize) -> Ring {
        Ring { channels, samples: (0..ROOM as usize * channels).map(|_| Default::default()).collect(), made: 0.into(), played: 0.into(), missed: 0.into(), resting: false.into() }
    }

    fn at(&self, sample: u64) -> &[AtomicU32] {
        &self.samples[(sample % ROOM) as usize * self.channels..][..self.channels]
    }

    /// Samples ready, or by how many we are late if negative.
    fn ready(&self) -> i64 {
        self.made.load(Acquire) as i64 - self.played.load(Acquire) as i64
    }

    pub fn put<const N: usize>(&self, sound: &[[f32; N]]) {
        let made = self.made.load(Relaxed);
        let room = (ROOM as i64 - self.ready().max(0)) as usize;
        let sound = &sound[..sound.len().min(room)];
        for (i, s) in sound.iter().enumerate() {
            for (to, v) in self.at(made + i as u64).iter().zip(s) {
                to.store(v.to_bits(), Relaxed);
            }
        }
        self.made.store(made + sound.len() as u64, Release);
    }

    /// All that is ready, for sound that comes from a device and not from the engine.
    pub fn take<const N: usize>(&self) -> Vec<[f32; N]> {
        let (played, made) = (self.played.load(Relaxed), self.made.load(Acquire));
        let sound = (played..made).map(|i| std::array::from_fn(|c| f32::from_bits(self.at(i)[c].load(Relaxed)))).collect();
        self.played.store(made, Release);
        sound
    }
}

/// The device's side: takes what is ready, and fades instead of clicking when that runs out.
struct Playing {
    ring: Arc<Ring>,
    last: [f32; TO_COMPUTER],
    /// Whether to leave the level as the DSPs have it. A music program can turn it up without loss.
    exact: bool,
    /// The loudest lately, as the DSPs' numbers go.
    peak: f32,
    level: f32,
    started: bool,
}

impl Playing {
    fn new(ring: Arc<Ring>, exact: bool) -> Playing {
        Playing { ring, last: [0.0; TO_COMPUTER], exact, peak: 0.0, level: 0.0, started: false }
    }

    fn render(&mut self, out: &mut [f32]) {
        let played = self.ring.played.load(Relaxed);
        let ready = self.ring.made.load(Acquire).saturating_sub(played);
        let channels = self.ring.channels;
        let frames = (out.len() / channels) as u64;
        for (i, frame) in out.chunks_exact_mut(channels).enumerate() {
            let i = i as u64;
            // A millisecond's ramp in and a softer one out.
            if i < ready {
                let v = &mut self.last[..channels];
                for (v, from) in v.iter_mut().zip(self.ring.at(played + i)) {
                    *v = f32::from_bits(from.load(Relaxed));
                }
                if !self.exact {
                    let loud = v.iter().fold(0.0f32, |m, v| m.max(v.abs()));
                    // Within a millisecond, not at once, which would bend the first wave.
                    self.peak = if loud > self.peak { self.peak + (loud - self.peak) / 32.0 } else { self.peak * RETURN };
                    let gain = GAIN.min(CEILING / self.peak.max(1e-6));
                    v.iter_mut().for_each(|v| *v = limit(*v * gain));
                }
                self.level = (self.level + 1.0 / MS as f32).min(1.0);
            } else {
                self.level *= 0.985;
            }
            for (to, v) in frame.iter_mut().zip(self.last) {
                *to = v * self.level;
            }
        }
        self.started |= ready > 0;
        let late = ready < frames && self.started && !self.ring.resting.load(Relaxed);
        if late {
            self.ring.missed.fetch_add(1, Relaxed);
        }
        self.ring.played.store(played + if late { frames } else { ready.min(frames) }, Release);
    }
}

/// Straight up to 0.7, then bending so that nothing passes 1.
fn limit(v: f32) -> f32 {
    let over = v.abs() - 0.7;
    if over <= 0.0 { v } else { (0.7 + 0.3 * (over / 0.3).tanh()).copysign(v) }
}

/// Where sound goes, and whose clock sets the pace.
#[derive(Clone, Copy, Debug, Default, PartialEq)]
pub enum To {
    #[default]
    Speakers,
    /// The 14 channels of USB audio, to the device that other programs record from.
    Usb,
    /// An output that opens and never takes any sound.
    #[cfg(test)]
    Stuck,
}

/// Whichever is open. It plays until dropped.
#[allow(dead_code)]
enum Output {
    Speakers(AudioOutput),
    Usb(UsbDevice),
    #[cfg(test)]
    Pretend(crate::usb_device::Pretend),
    #[cfg(test)]
    Stuck,
}

enum Filler {
    Mix(Stretch<2>),
    /// For the channels, and for MIX OUT. Only the jacks have what a computer plays to the TR-8S.
    Usb(Box<Stretch<TO_COMPUTER>>, Vec<[f32; TO_COMPUTER]>, Stretch<2>),
}

/// Opens the loudspeakers, and a ring that they play from.
fn speakers() -> Result<(Arc<Ring>, AudioOutput), String> {
    // Tests run everything but the loudspeaker, or with TR8S_DEVICE=1 the loudspeaker, muted.
    #[cfg(test)]
    return if std::env::var_os("TR8S_DEVICE").is_some() { speakers_with(|spec| AudioOutput::open(spec.muted(true))) } else { speakers_with(AudioOutput::open_silent) };
    #[cfg(not(test))]
    speakers_with(AudioOutput::open)
}

fn speakers_with<E: ToString>(open: impl FnOnce(AudioOutputSpec) -> Result<AudioOutput, E>) -> Result<(Arc<Ring>, AudioOutput), String> {
    let ring = Arc::new(Ring::new(2));
    // Rune wants a `Fn`. Only the audio thread ever takes this lock, so it never waits.
    let playing = Mutex::new(Playing::new(ring.clone(), false));
    let spec = AudioOutputSpec::new(SampleFormat::F32, SAMPLE_HZ as u32, 2)
        .app_name("TR-8S")
        .target_latency(Duration::from_millis(5))
        .on_render(move |out, _| {
            playing.lock().unwrap().render(out);
            out.len() / 2
        });
    let output = open(spec).map_err(|e| e.to_string())?;
    output.play();
    Ok((ring, output))
}

pub struct Live {
    ring: Arc<Ring>,
    _output: Output,
    /// The loudspeakers, if they play while sound goes to USB.
    beside: Option<Beside>,
    filler: Filler,
    sound: Vec<[f32; 2]>,
    /// Samples to keep ready.
    target: u64,
    missed: u64,
    settled: bool,
    /// Time spent for each unit of time made, lately.
    load: f64,
    /// Share of the DSPs' samples to run.
    pace: f64,
}

impl Live {
    pub fn open(to: To) -> Result<Live, String> {
        match to {
            To::Speakers => Self::speakers(),
            To::Usb => Self::usb(),
            #[cfg(test)]
            To::Stuck => Ok(Self::new(Arc::new(Ring::new(2)), Output::Stuck, Filler::Mix(Stretch::default()))),
        }
    }

    fn usb() -> Result<Live, String> {
        #[cfg(test)]
        if std::env::var_os("TR8S_DEVICE").is_none() {
            return Self::usb_with(|render| Ok(Output::Pretend(crate::usb_device::Pretend::open(render))));
        }
        Self::usb_with(|render| UsbDevice::open(render).map(Output::Usb))
    }

    fn usb_with(open: impl FnOnce(Box<dyn FnMut(&mut [f32]) + Send>) -> Result<Output, String>) -> Result<Live, String> {
        let ring = Arc::new(Ring::new(TO_COMPUTER));
        let mut playing = Playing::new(ring.clone(), true);
        let output = open(Box::new(move |out| playing.render(out)))?;
        Ok(Self::new(ring, output, Filler::Usb(Default::default(), vec![], Stretch::default())))
    }

    fn speakers() -> Result<Live, String> {
        speakers().map(Self::on)
    }

    #[cfg(test)]
    pub fn with<E: ToString>(open: impl FnOnce(AudioOutputSpec) -> Result<AudioOutput, E>) -> Result<Live, String> {
        speakers_with(open).map(Self::on)
    }

    fn on((ring, output): (Arc<Ring>, AudioOutput)) -> Live {
        Self::new(ring, Output::Speakers(output), Filler::Mix(Stretch::default()))
    }

    /// While sound goes to USB, plays the mix on this Mac too, or stops that. USB carries on as it was.
    pub fn also(&mut self, on: bool) {
        self.beside = (on && matches!(self.filler, Filler::Usb(..))).then(Beside::new);
    }

    pub fn beside(&self) -> Option<&Beside> {
        self.beside.as_ref()
    }

    fn new(ring: Arc<Ring>, output: Output, filler: Filler) -> Live {
        let target = if matches!(filler, Filler::Mix(_)) { SPEAKER_MIN } else { 16 * MS };
        Live { ring, _output: output, beside: None, filler, sound: vec![], target, missed: 0, settled: false, load: LOAD, pace: 0.25 }
    }

    pub fn rest(&self, on: bool) {
        self.ring.resting.store(on, Relaxed);
        if let Some(beside) = &self.beside {
            beside.rest(on);
        }
    }

    /// Whether the device needs more sound soon.
    pub fn wants(&self) -> bool {
        self.ring.ready() < self.target as i64
    }

    /// Whether we are so late that hurrying after the clock makes no sense.
    pub fn lost(&self) -> bool {
        self.ring.ready() < -(LOST as i64)
    }

    /// Carries on from now.
    pub fn skip(&self) {
        self.ring.made.store(self.ring.played.load(Acquire), Release);
    }

    /// Stands in for a device that takes nothing: drops the newest sound, so that as much is ready as there would
    /// be if the device played and we were `late` milliseconds behind.
    pub fn hold(&self, late: u64) {
        let ready = self.ring.ready().clamp(0, self.target.saturating_sub(late * MS) as i64) as u64;
        self.ring.made.store(self.ring.played.load(Acquire) + ready, Release);
    }

    /// The share of the DSPs' samples to run for the next piece: fewer the closer the end is.
    pub fn pace(&self) -> f64 {
        let ready = self.ring.ready().max(0) as f64 / self.target as f64;
        if self.pace == 1.0 && ready > RESERVE { 1.0 } else { (self.pace * (ready * 1.5).min(1.0)).max(LOWEST) }
    }

    /// Takes what the DSPs made of the last `due` samples, which took `spent`, and what of it the computer
    /// on USB received. Returns the mix, filled out and with these gains at its start and end.
    pub fn take(&mut self, made: &[[f32; 2]], usb: &[[f32; TO_COMPUTER]], due: usize, spent: Duration, gains: [f32; 2]) -> &[[f32; 2]] {
        self.sound.clear();
        match &mut self.filler {
            Filler::Mix(stretch) => {
                stretch.fill(made, due, &mut self.sound);
                fade(&mut self.sound, gains);
                self.ring.put(&self.sound);
            }
            Filler::Usb(stretch, sound, mix) => {
                sound.clear();
                if usb.len() == made.len() {
                    stretch.fill(usb, due, sound);
                } else {
                    // The firmware has only just opened the stream, or closed it.
                    stretch.fill(&vec![[0.0; TO_COMPUTER]; made.len()], due, sound);
                }
                fade(sound, gains);
                self.ring.put(sound);
                mix.fill(made, due, &mut self.sound);
                fade(&mut self.sound, gains);
                if let Some(beside) = &mut self.beside {
                    beside.put(&self.sound);
                }
            }
        }
        self.steer(due as u64, spent);
        &self.sound
    }

    fn steer(&mut self, due: u64, spent: Duration) {
        if due == 0 {
            return;
        }
        let ms = due as f64 / MS as f64;
        let load = (spent.as_secs_f64() * 1000.0 / ms).min(4.0);
        self.load += (load - self.load) * (ms / 20.0).min(1.0);
        // A busy step need not cost samples. At full quality let the queue
        // absorb it, and only back off if we actually run short.
        let ready = self.ring.ready();
        let wanted = if ready >= self.target as i64 || (self.pace == 1.0 && ready as f64 > RESERVE * self.target as f64) {
            2.0
        } else {
            self.pace * LOAD / self.load.max(0.01)
        };
        // Quick to give way, slow to come back, so that the quality doesn't flutter.
        let per_ms = if wanted < self.pace { 0.05 } else { 0.005 };
        self.pace = (self.pace + (wanted.min(2.0) - self.pace) * (per_ms * ms).min(1.0)).clamp(LOWEST, 1.0);
        let missed = self.ring.missed.load(Relaxed);
        if missed > self.missed {
            // More kept ready helps with hiccups, but not while the firmware starts, which takes all
            // there is for some seconds.
            let more = if self.ring.made.load(Relaxed) > STARTING { 2 * MS } else { 0 };
            self.settled |= more > 0;
            self.target = (self.target + more).min(MOST);
        } else {
            // Try for less again: a millisecond every ten seconds, or every 30 once that has failed.
            let shrink = self.ring.made.load(Relaxed) % (if self.settled { 30 } else { 10 } * SAMPLE_HZ) < due;
            let least = if matches!(self.filler, Filler::Mix(_)) { SPEAKER_MIN } else { USB_MIN };
            self.target = (self.target - shrink as u64 * MS).max(least);
        }
        self.missed = missed;
    }

    /// Share of the full quality, 0 to 1.
    pub fn quality(&self) -> f32 {
        self.pace as f32
    }

    pub fn missed(&self) -> u64 {
        self.missed
    }

    /// Milliseconds of sound kept ready.
    pub fn ahead(&self) -> f32 {
        self.target as f32 / MS as f32
    }

    /// Whether the device still takes sound. It may vanish, with its headphones.
    pub fn played(&self) -> u64 {
        self.ring.played.load(Relaxed)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn running_out_fades_and_is_counted() {
        let ring = Arc::new(Ring::new(2));
        let mut playing = Playing::new(ring.clone(), false);
        let mut out = vec![1.0; 960];
        playing.render(&mut out);
        assert!(out.iter().all(|&v| v == 0.0) && ring.missed.load(Relaxed) == 0, "silent before the start");
        ring.put(&[[0.01; 2]; 700]);
        let mut all = vec![];
        for _ in 0..4 {
            playing.render(&mut out);
            all.extend(out.iter().step_by(2).copied());
        }
        assert_eq!(all[500], 0.32);
        assert!(all.windows(2).all(|w| (w[1] - w[0]).abs() < 0.01), "clicks");
        assert!(all[1900] < 0.001);
        assert_eq!(ring.ready(), 700 - 4 * 480);
        assert_eq!(ring.missed.load(Relaxed), 3);
    }

    #[test]
    fn speaker_bursts_keep_full_quality_even_after_minutes_of_play() {
        let mut live = Live::with(AudioOutput::open_silent).unwrap();
        // Use a separate ring so the silent device cannot race the simulated reads.
        live.ring = Arc::new(Ring::new(2));
        let mut playing = Playing::new(live.ring.clone(), false);
        live.pace = 1.0;
        for seconds in (10..=360).step_by(10) {
            // Jump to each opportunity to shorten the queue.
            let made = seconds * SAMPLE_HZ;
            live.ring.made.store(made, Relaxed);
            live.ring.played.store(made - live.target, Relaxed);
            for chunk in [0.0; 1180 * 2].chunks_mut(480) {
                playing.render(chunk);
            }
            live.steer(MS, Duration::from_micros(900));
            assert_eq!(live.missed(), 0);
            assert_eq!(live.pace(), 1.0, "at {seconds} s");
        }
        // A further read without replenishment really does put playback at risk.
        playing.render(&mut [0.0; 480]);
        assert!(live.pace() < 1.0);
    }

    /// Runs `seconds` of steps that cost `fixed + pace * rest` milliseconds for each millisecond.
    fn settle(fixed: f64, rest: f64) -> f64 {
        let mut live = Live::with(AudioOutput::open_silent).unwrap();
        for _ in 0..20_000 {
            live.steer(MS, Duration::from_secs_f64((fixed + live.pace * rest) / 1000.0));
        }
        live.pace
    }

    #[test]
    fn quality_follows_what_the_mac_can_do() {
        assert_eq!(settle(0.05, 0.5), 1.0);
        let slow = settle(0.05, 2.0);
        assert!((0.3..0.4).contains(&slow), "{slow}");
        assert_eq!(settle(1.5, 2.0), LOWEST);
    }

    #[test]
    fn a_loud_pattern_is_turned_down() {
        let ring = Arc::new(Ring::new(2));
        let mut playing = Playing::new(ring.clone(), false);
        ring.put(&[[0.17; 2]; 9600]);
        let mut out = vec![0.0; 2 * 9600];
        playing.render(&mut out);
        assert!((out[19_000] - CEILING).abs() < 0.01, "{}", out[19_000]);
        assert!(out.iter().all(|v| v.abs() <= 1.0));
    }

    #[test]
    fn usb_channels_keep_their_place_and_level() {
        let ring = Arc::new(Ring::new(TO_COMPUTER));
        let mut playing = Playing::new(ring.clone(), true);
        let sound: Vec<[f32; TO_COMPUTER]> = (0..960).map(|n| std::array::from_fn(|c| (c + 1) as f32 + n as f32 / 1000.0)).collect();
        ring.put(&sound);
        let mut out = vec![0.0; 960 * TO_COMPUTER];
        playing.render(&mut out);
        // After the ramp in, bit for bit, however far over full scale.
        assert_eq!(out[200 * TO_COMPUTER..], *sound[200..].as_flattened());
        assert_eq!(ring.ready(), 0);
    }

    #[test]
    fn playing_here_too_leaves_usb_as_it_was() {
        let sent = |also| {
            let mut live = Live::usb_with(|_| speakers_with(AudioOutput::open_silent).map(|(_, o)| Output::Speakers(o))).unwrap();
            live.also(also);
            let start = std::time::Instant::now();
            // Until the loudspeakers have opened, on their own thread.
            while also && !live.beside().unwrap().playing() {
                assert!(start.elapsed() < Duration::from_secs(10));
                live.take(&[], &[], 0, Duration::ZERO, [1.0; 2]);
                std::thread::sleep(Duration::from_millis(1));
            }
            for ms in 0..100 {
                let usb: Vec<[f32; TO_COMPUTER]> = (0..70).map(|n| std::array::from_fn(|c| ((ms * 70 + n) as f32 * 0.02 * (c + 1) as f32).sin())).collect();
                let mix: Vec<_> = usb.iter().map(|s| [s[0], s[1]]).collect();
                live.take(&mix, &usb, 96, Duration::from_micros(700), [1.0; 2]);
            }
            assert_eq!(live.beside().is_some_and(Beside::playing), also);
            live.ring.samples.iter().map(|v| v.load(Relaxed)).collect::<Vec<_>>()
        };
        let alone = sent(false);
        assert!(alone.iter().any(|&v| v != 0) && alone == sent(true));
    }

    #[test]
    fn sound_from_a_device_is_taken_once_and_the_ring_never_overflows() {
        let ring = Ring::new(8);
        let piece = |from: u64, n: u64| (from..from + n).map(|i| std::array::from_fn(|c| (i * 8 + c as u64) as f32)).collect::<Vec<[f32; 8]>>();
        assert!(ring.take::<8>().is_empty());
        // Round the end of the ring a few times.
        for from in (0..50_000).step_by(500) {
            ring.put(&piece(from, 500));
            assert_eq!(ring.take::<8>(), piece(from, 500));
        }
        // With nobody taking it, the oldest stays.
        ring.put(&piece(0, 10_000));
        ring.put(&piece(10_000, 10_000));
        assert_eq!(ring.take::<8>(), piece(0, ROOM));
        assert!(ring.take::<8>().is_empty());
    }

    #[test]
    fn nothing_passes_full_scale() {
        assert_eq!(limit(0.5), 0.5);
        assert!((-1.0..-0.9).contains(&limit(-3.0)));
    }
}
