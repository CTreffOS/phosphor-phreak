use crate::connectivity::POLL_US;

const FRAME_US: i64 = 25_000;
const MAX_RTT_US: i64 = 200_000;
const WINDOW: usize = 8;
const FIT_SAMPLES: usize = (600_000_000 / POLL_US) as usize + 8;
const MAX_DRIFT_PPB: i64 = 100_000;
const SLEW_PPB: i64 = 16_000_000;
const BILLION: i64 = 1_000_000_000;
pub(super) const FADE_OUT_US: i64 = 150_000;

#[derive(Clone, Copy, Default)]
struct Sample {
    mid: i64,
    offset: i64,
    rtt: i64,
}

struct Samples<const N: usize> {
    entries: [Sample; N],
    next: usize,
    count: usize,
}

impl<const N: usize> Default for Samples<N> {
    fn default() -> Self {
        Self {
            entries: [Sample::default(); N],
            next: 0,
            count: 0,
        }
    }
}

impl<const N: usize> Samples<N> {
    fn push(&mut self, sample: Sample) {
        self.entries[self.next] = sample;
        self.next = (self.next + 1) % N;
        self.count = (self.count + 1).min(N);
    }

    fn filled(&self) -> &[Sample] {
        &self.entries[..self.count]
    }
}

fn drift_bound(samples: &[Sample], newest: Sample, upper_end: bool) -> i64 {
    let (mut lo, mut hi) = (-MAX_DRIFT_PPB, MAX_DRIFT_PPB);
    while lo < hi {
        let slope = lo + (hi - lo) / 2;
        let (mut upper, mut lower) = (i64::MAX, i64::MIN);
        let (mut upper_age, mut lower_age) = (0, 0);
        for sample in samples {
            let delta = sample.offset - newest.offset;
            if !(-1_000_000..=1_000_000).contains(&delta) {
                continue;
            }
            let age = newest.mid - sample.mid;
            let offset = delta * BILLION + age * slope;
            let radius = sample.rtt * (BILLION / 2);
            if offset + radius < upper {
                upper = offset + radius;
                upper_age = age;
            }
            if offset - radius > lower {
                lower = offset - radius;
                lower_age = age;
            }
        }
        if upper_age > lower_age || (upper_end && upper_age == lower_age) {
            lo = slope + 1;
        } else {
            hi = slope;
        }
    }
    lo
}

fn scaled(us: i64, ppb: i64) -> i64 {
    us * ppb / BILLION
}

#[derive(Clone, Copy, Default)]
struct Segment {
    local: i64,
    manager: i64,
    drift_ppb: i64,
    slew_ppb: i64,
    slew_us: i64,
}

impl Segment {
    fn at(self, local: i64) -> i64 {
        let elapsed = local - self.local;
        self.manager
            + elapsed
            + scaled(elapsed, self.drift_ppb)
            + scaled(elapsed.clamp(0, self.slew_us), self.slew_ppb)
    }

    fn next_frame(self, local: i64) -> i64 {
        let manager = self.at(local);
        let grid = manager - manager % FRAME_US + FRAME_US;
        let mut at = local + (grid - manager);
        for _ in 0..2 {
            at += grid - self.at(at);
        }
        while self.at(at) < grid {
            at += 1;
        }
        while at > local + 1 && self.at(at - 1) >= grid {
            at -= 1;
        }
        at
    }
}

pub(super) struct Clock {
    window: Samples<WINDOW>,
    usable: [bool; WINDOW],
    rtt_limit: i64,
    fit: Samples<FIT_SAMPLES>,
    fitted: bool,
    drift_ppb: i64,
    best: Sample,
    before: Segment,
    after: Segment,
    change_at: i64,
    stepped_at: i64,
    seek_fade: bool,
    pub synced: bool,
}

impl Clock {
    pub fn new() -> Self {
        Self {
            window: Samples::default(),
            usable: [false; WINDOW],
            rtt_limit: MAX_RTT_US,
            fit: Samples::default(),
            fitted: false,
            drift_ppb: 0,
            best: Sample::default(),
            before: Segment::default(),
            after: Segment::default(),
            change_at: 0,
            stepped_at: 0,
            seek_fade: false,
            synced: false,
        }
    }

    pub fn start_offline(&mut self, local: i64, manager: i64) {
        self.after = Segment {
            local,
            manager,
            drift_ppb: 0,
            slew_ppb: 0,
            slew_us: 0,
        };
        self.before = self.after;
        self.change_at = 0;
    }

    pub fn at(&self, local: i64) -> i64 {
        if local < self.change_at {
            self.before.at(local)
        } else {
            self.after.at(local)
        }
    }

    pub fn corrected_time(&self, local: i64) -> i64 {
        self.after.at(local)
    }

    pub fn next_frame(&self, mut local: i64) -> i64 {
        if local < self.change_at {
            let at = self.before.next_frame(local);
            if at < self.change_at {
                return at;
            }
            if self.after.manager % FRAME_US == 0 {
                return self.change_at;
            }
            local = self.change_at;
        }
        self.after.next_frame(local)
    }

    pub fn rtt(&self) -> i64 {
        self.best.rtt
    }

    pub fn timer_ppb(&self) -> i32 {
        -self.drift_ppb as i32
    }

    pub fn seek_elapsed(&self, local: i64) -> Option<i64> {
        self.seek_fade.then(|| local - self.stepped_at)
    }

    pub fn sample(&mut self, t1: i64, t2: i64, t3: i64, t4: i64) -> bool {
        let rtt = (t4 - t1) - (t3 - t2);
        if !(0..=MAX_RTT_US).contains(&rtt) {
            return false;
        }
        let sample = Sample {
            mid: t1 + (t4 - t1) / 2,
            offset: ((t2 - t1) + (t3 - t4)) / 2,
            rtt,
        };
        let accepted = rtt <= self.rtt_limit;
        self.usable[self.window.next] = accepted;
        self.window.push(sample);
        let window = self.window.filled();
        self.rtt_limit = 2 * window.iter().map(|s| s.rtt).min().unwrap();
        if !accepted {
            return false;
        }
        let uncertainty_ppb = if self.fitted { 2_000 } else { MAX_DRIFT_PPB };
        let mut tightest = i64::MAX;
        for (i, candidate) in window.iter().enumerate() {
            let age = sample.mid - candidate.mid;
            if self.usable[i] && age <= WINDOW as i64 * POLL_US {
                let bound = candidate.rtt / 2 + scaled(age, uncertainty_ppb);
                if bound < tightest {
                    tightest = bound;
                    self.best = *candidate;
                }
            }
        }
        self.fit.push(sample);
        let fit = self.fit.filled();
        if fit.iter().any(|s| sample.mid - s.mid >= 180_000_000) {
            let lower = drift_bound(fit, sample, false);
            let upper = drift_bound(fit, sample, true);
            self.drift_ppb = (lower + upper) / 2;
            self.fitted = true;
        }
        true
    }

    fn estimate(&self, local: i64) -> Segment {
        Segment {
            local,
            manager: local + self.best.offset + scaled(local - self.best.mid, self.drift_ppb),
            drift_ppb: self.drift_ppb,
            slew_ppb: 0,
            slew_us: 0,
        }
    }

    pub fn correct(&mut self, now: i64, visible: bool) -> bool {
        self.synced = true;
        if now < self.change_at {
            self.after = self.estimate(self.change_at);
            return false;
        }
        self.before = self.after;
        let manager = self.before.at(now);
        let error = self.estimate(now).manager - manager;
        if visible && error.unsigned_abs() < 125_000 {
            self.after = Segment {
                local: now,
                manager,
                drift_ppb: self.drift_ppb,
                slew_ppb: error.signum() * SLEW_PPB,
                slew_us: error.abs() * BILLION / SLEW_PPB,
            };
            self.change_at = now;
            return false;
        }
        self.change_at = if visible { now + FADE_OUT_US } else { now };
        self.stepped_at = self.change_at;
        self.seek_fade = visible;
        self.after = self.estimate(self.change_at);
        if !visible {
            self.before = self.after;
        }
        true
    }
}
