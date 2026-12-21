use crate::clock::{Clock, FADE_OUT_US};
use crate::{
    CUE, HEADER, MAX_CUES, PLACE, color, find_place, loop_ms, pp_max_image, pp_offline,
    split_image, validated_cues,
};
use core::mem::MaybeUninit;

const FADE_IN_US: i64 = 300_000;
const BOOT_WAIT_US: i64 = 30_000_000;
const TEST_US: i64 = 120_000_000;
const NUMBER_US: i64 = 5_500_000;
const BLINK_US: i64 = 1_500_000;
const IDENTIFY_US: i64 = 2 * (BLINK_US + NUMBER_US);
const MAX_TEST: usize = HEADER + PLACE + CUE * MAX_CUES as usize;
const PIXELS: usize = 12;
pub(super) type Frame = [[u8; 4]; PIXELS];

struct Show<const N: usize> {
    image: [u8; N],
    size: usize,
    length_ms: u32,
    xy: [u8; 2],
    assigned: bool,
}

impl<const N: usize> Show<N> {
    fn load(&mut self, image: &[u8], mac: &[u8; 6], length_ms: u32) {
        let (places, _) = split_image(image).unwrap();
        let xy = find_place(places, mac);
        self.assigned = xy.is_some();
        self.xy = xy.copied().unwrap_or_default();
        self.image[..image.len()].copy_from_slice(image);
        self.size = image.len();
        self.length_ms = length_ms;
    }

    fn sample(&self, elapsed_us: i64) -> [u8; 4] {
        let (_, cues) = split_image(&self.image[..self.size]).unwrap();
        let ms = elapsed_us.rem_euclid(i64::from(self.length_ms) * 1000) / 1000;
        color(cues, self.xy[0], self.xy[1], ms as u32)
    }
}

struct Release {
    show: Show<{ pp_max_image() }>,
    start: i64,
    takeover: i64,
    started: bool,
}

impl Release {
    fn held(&self) -> bool {
        self.show.size != 0
    }

    fn revision(&self) -> u64 {
        if self.held() {
            u64::from_le_bytes(self.show.image[4..12].try_into().unwrap())
        } else {
            0
        }
    }
}

pub(super) struct Playback {
    clock: Clock,
    mac: [u8; 6],
    releases: [Release; 2],
    current: usize,
    test: Show<MAX_TEST>,
    test_from: i64,
    test_revision: u64,
}

const _: () = {
    assert!(size_of::<Playback>() <= 8960);
    assert!(align_of::<Playback>() <= align_of::<u64>());
};

impl Playback {
    fn playing(&self) -> &Release {
        &self.releases[self.current]
    }

    fn next(&self) -> &Release {
        &self.releases[1 - self.current]
    }

    fn newest(&self) -> &Release {
        if self.next().held() {
            self.next()
        } else {
            self.playing()
        }
    }

    fn shown(&self, manager: i64) -> Option<&Release> {
        [self.next(), self.playing()]
            .into_iter()
            .find(|r| r.held() && manager >= r.takeover)
    }

    fn visible(&self, manager: i64) -> Option<&Release> {
        self.shown(manager).filter(|r| r.show.assigned)
    }

    fn settle(&mut self, manager: i64) {
        if self.next().held() && manager >= self.next().takeover {
            self.releases[self.current].show.size = 0;
            self.current = 1 - self.current;
        }
        let playing = &mut self.releases[self.current];
        if playing.held() && manager >= playing.takeover {
            playing.started = true;
        }
    }

    fn takeover(&self, start: i64, local: i64) -> i64 {
        let manager = self.clock.corrected_time(local);
        if start >= manager {
            return start;
        }
        if self.visible(self.clock.at(local)).is_none() {
            return manager;
        }
        let next = self.next();
        if next.held() && next.takeover > manager {
            next.takeover.min(manager + FADE_OUT_US)
        } else {
            manager + FADE_OUT_US
        }
    }

    pub fn release(&mut self, image: &[u8], start: i64, local: i64) -> bool {
        let Some(cues) = validated_cues(image) else {
            return false;
        };
        let newest = self.newest();
        if newest.start == start && &newest.show.image[..newest.show.size] == image {
            return true;
        }
        self.settle(self.clock.at(local));
        let (slot, takeover) = if !self.clock.synced && !self.newest().held() {
            self.clock.start_offline(local.max(BOOT_WAIT_US), start);
            (self.current, start)
        } else {
            (1 - self.current, self.takeover(start, local))
        };
        let release = &mut self.releases[slot];
        release.show.load(image, &self.mac, loop_ms(cues));
        release.start = start;
        release.takeover = takeover;
        release.started = false;
        true
    }

    fn sync(&mut self, local: i64) {
        let manager = self.clock.at(local);
        self.settle(manager);
        let visible = self.visible(manager).is_some();
        let first = !self.clock.synced;
        let stepped = self.clock.correct(local, visible);
        let playing = &mut self.releases[self.current];
        if stepped && playing.started {
            playing.takeover = i64::MIN / 2;
        }
        if first && !visible && playing.held() {
            playing.takeover = playing.takeover.max(self.clock.corrected_time(local));
        }
    }

    fn test_remaining(&self, local: i64) -> i64 {
        let elapsed = local - self.test_from;
        if self.test.size != 0
            && (0..TEST_US).contains(&elapsed)
            && self
                .shown(self.clock.at(local))
                .map_or(0, Release::revision)
                == self.test_revision
        {
            TEST_US - elapsed
        } else {
            0
        }
    }

    fn level(&self, release: &Release, local: i64, manager: i64, percent: u8) -> u8 {
        let mut gain = i64::from(percent);
        let since = manager - release.takeover;
        if (0..FADE_IN_US).contains(&since) {
            gain = gain * since / FADE_IN_US;
        }
        if self.next().held() && self.next().takeover > manager {
            let remaining = self.next().takeover - manager;
            if remaining < FADE_OUT_US {
                gain = gain * remaining / FADE_OUT_US;
            }
        }
        if let Some(elapsed) = self.clock.seek_elapsed(local) {
            if (-FADE_OUT_US..0).contains(&elapsed) {
                gain = gain * -elapsed / FADE_OUT_US;
            } else if (0..FADE_IN_US).contains(&elapsed) {
                gain = gain * elapsed / FADE_IN_US;
            }
        }
        gain as u8
    }
}

#[repr(C)]
pub(super) struct Display {
    pub identify_from: i64,
    pub number_from: i64,
    pub number: u16,
    pub level: u8,
    pub hotspot: bool,
}

impl Display {
    fn identifying(&self, local: i64) -> bool {
        (0..IDENTIFY_US).contains(&(local - self.identify_from))
    }

    fn number(&self, elapsed: i64, frame: &mut Frame) {
        for (i, pixel) in frame[..6].iter_mut().enumerate() {
            let bits = self.number >> i;
            if bits == 0 || elapsed < i as i64 * 120_000 {
                break;
            }
            *pixel = if bits & 1 == 1 {
                grbw([0x75, 0xb5, 0x4b, 0], 90)
            } else {
                [0, 0, 0, 20]
            };
        }
    }
}

fn grbw([r, g, b, w]: [u8; 4], level: u8) -> [u8; 4] {
    [g, r, b, w].map(|value| (u16::from(value) * u16::from(level) / 100) as u8)
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn pp_playback_init(
    storage: *mut Playback,
    size: usize,
    mac: &[u8; 6],
) -> bool {
    if storage.is_null() || size < size_of::<Playback>() || !storage.is_aligned() {
        return false;
    }
    unsafe { storage.write_bytes(0, 1) };
    unsafe { &mut *storage }.initialize(mac);
    true
}

impl Playback {
    pub fn initialize(&mut self, mac: &[u8; 6]) {
        self.clock.init();
        self.mac = *mac;
    }

    pub fn report(&self, display: &Display, local: i64) -> Report {
        let manager = self.clock.at(local);
        Report {
            playing: self.visible(manager).map_or(0, Release::revision),
            stored: self.newest().revision(),
            offset: manager - local,
            rtt: self.clock.rtt(),
            test_remaining: self.test_remaining(local),
            ppb: self.clock.timer_ppb(),
            synced: self.clock.synced,
            identifying: display.identifying(local),
        }
    }
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn pp_release(
    player: &mut Playback,
    image: *const u8,
    size: usize,
    start: i64,
    local: i64,
) -> bool {
    if image.is_null() || size > pp_max_image() {
        return false;
    }
    player.release(
        unsafe { core::slice::from_raw_parts(image, size) },
        start,
        local,
    )
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_stop(player: &mut Playback) {
    for r in &mut player.releases {
        r.show.size = 0;
    }
}

pub(super) unsafe fn device_test(
    player: &mut Playback,
    image: *const u8,
    size: usize,
    local: i64,
) -> bool {
    if image.is_null() {
        player.test.size = 0;
        return true;
    }
    if size > MAX_TEST {
        return false;
    }
    let image = unsafe { core::slice::from_raw_parts(image, size) };
    let Some(cues) = validated_cues(image) else {
        return false;
    };
    let (places, _) = split_image(image).unwrap();
    if places.len() != 1 || find_place(places, &player.mac).is_none() {
        return false;
    }
    player.test.load(image, &player.mac, loop_ms(cues));
    player.test_from = local;
    player.test_revision = player
        .shown(player.clock.at(local))
        .map_or(0, Release::revision);
    true
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_time_sample(player: &mut Playback, t1: i64, t2: i64, t3: i64, t4: i64) {
    if player.clock.sample(t1, t2, t3, t4) {
        player.sync(t4);
    }
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_manager_time(player: &Playback, local: i64) -> i64 {
    player.clock.at(local)
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_next_frame(player: &Playback, local: i64) -> i64 {
    player.clock.next_frame(local)
}

#[repr(C)]
pub(super) struct Report {
    pub playing: u64,
    pub stored: u64,
    pub offset: i64,
    pub rtt: i64,
    pub test_remaining: i64,
    pub ppb: i32,
    pub synced: bool,
    pub identifying: bool,
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_can_download(
    player: &Playback,
    display: &Display,
    local: i64,
    revision: u64,
) -> bool {
    revision != 0
        && !display.hotspot
        && !display.identifying(local)
        && player.test_remaining(local) == 0
        && player
            .visible(player.clock.at(local))
            .is_some_and(|release| release.revision() == revision)
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_report(
    player: &Playback,
    display: &Display,
    local: i64,
    out: &mut MaybeUninit<Report>,
) {
    out.write(player.report(display, local));
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_frame(
    player: &Playback,
    display: &Display,
    local: i64,
    connection: &crate::connectivity::Connection,
    out: &mut MaybeUninit<Frame>,
) {
    let frame = out.write([[0; 4]; PIXELS]);
    if display.hotspot {
        display.number(NUMBER_US, frame);
    } else if display.identifying(local) {
        let since = (local - display.identify_from) % (BLINK_US + NUMBER_US);
        if since >= BLINK_US {
            display.number(since - BLINK_US, frame);
        } else if since / 200_000 % 2 == 0 {
            frame.fill([55; 4]);
        }
    } else if player.test_remaining(local) > 0 {
        frame.fill(grbw(
            player.test.sample(local - player.test_from),
            display.level,
        ));
    } else if (0..NUMBER_US).contains(&(local - display.number_from)) {
        display.number(local - display.number_from, frame);
    } else {
        let manager = player.clock.at(local);
        if let Some(release) = player.visible(manager) {
            let level = player.level(release, local, manager, display.level);
            frame.fill(grbw(release.show.sample(manager - release.start), level));
        } else {
            let mut rgbw = [0; 4];
            pp_offline(local / 1000, &mut rgbw);
            frame.fill(grbw(rgbw, 100));
            if let Some(rgbw) = connection.status_color()
                && local % 3_000_000 < 1_000_000
            {
                frame[PIXELS - 1] = grbw(rgbw, 35);
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn init_rejects_short_or_misaligned_storage_before_writing() {
        let mut storage = [u64::MAX; size_of::<Playback>().div_ceil(8) + 1];
        let ptr = storage.as_mut_ptr().cast::<Playback>();
        let size = size_of::<Playback>();
        let mac = [1; 6];
        unsafe {
            assert!(!pp_playback_init(ptr, size - 1, &mac));
            assert!(!pp_playback_init(ptr.byte_add(1), size, &mac));
        }
        assert!(storage.iter().all(|word| *word == u64::MAX));
    }

    #[test]
    fn reinitializing_a_stand_discards_the_previous_clock() {
        let mut storage = MaybeUninit::<Playback>::uninit();
        let ptr = storage.as_mut_ptr();
        let size = size_of::<Playback>();
        unsafe {
            assert!(pp_playback_init(ptr, size, &[1; 6]));
            pp_time_sample(&mut *ptr, 0, 100_010, 100_010, 20);
            assert_eq!(pp_manager_time(&*ptr, 20), 100_020);
            assert!(pp_playback_init(ptr, size, &[2; 6]));
            let player = storage.assume_init_ref();
            assert_eq!(player.mac, [2; 6]);
            assert!(!player.clock.synced);
            assert_eq!(pp_next_frame(player, 20), 25_000);
        }
    }
}
