#![cfg_attr(target_os = "none", no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

use core::mem::MaybeUninit;

#[cfg(not(target_arch = "wasm32"))]
mod boot;
#[cfg(not(target_arch = "wasm32"))]
mod clock;
#[cfg(not(target_arch = "wasm32"))]
mod connectivity;
#[cfg(not(target_arch = "wasm32"))]
mod http;
#[cfg(not(target_arch = "wasm32"))]
mod playback;
#[cfg(not(target_arch = "wasm32"))]
mod poll;
#[cfg(not(target_arch = "wasm32"))]
mod provisioning;
#[cfg(not(target_arch = "wasm32"))]
mod reply;
#[cfg(not(target_arch = "wasm32"))]
mod stand;
#[cfg(not(target_arch = "wasm32"))]
mod updates;
#[cfg(not(target_arch = "wasm32"))]
mod usb_trial;

#[cfg(not(target_arch = "wasm32"))]
mod strings {
    use core::ffi::{CStr, c_char};
    use core::marker::PhantomData;
    use core::ptr::NonNull;

    // C lends a NUL-terminated string for the duration of the call.
    // Option<CStrRef> uses the null pointer for an absent field.
    #[repr(transparent)]
    #[derive(Clone, Copy)]
    pub struct CStrRef<'a>(NonNull<c_char>, PhantomData<&'a CStr>);

    impl<'a> CStrRef<'a> {
        pub fn get(self) -> &'a CStr {
            unsafe { CStr::from_ptr(self.0.as_ptr()) }
        }

        pub fn bytes(self) -> &'a [u8] {
            self.get().to_bytes()
        }
    }
}

mod image {
    use core::marker::PhantomData;

    #[repr(C)]
    pub struct Image<'a, const MAX: usize> {
        data: *const u8,
        size: usize,
        borrow: PhantomData<&'a [u8]>,
    }

    impl<'a, const MAX: usize> Image<'a, MAX> {
        /// # Safety
        /// For a non-null pointer and a size in 1..=MAX, C must keep all
        /// `size` bytes readable and unchanged for `'a`.
        pub unsafe fn from_raw(data: *const u8, size: usize) -> Self {
            Self {
                data,
                size,
                borrow: PhantomData,
            }
        }

        pub fn is_null(&self) -> bool {
            self.data.is_null()
        }

        pub fn bytes(&self) -> Option<&[u8]> {
            const { assert!(MAX <= isize::MAX as usize) };
            if self.is_null() || !(1..=MAX).contains(&self.size) {
                return None;
            }
            Some(unsafe { core::slice::from_raw_parts(self.data, self.size) })
        }
    }
}

type ShowImage<'a> = image::Image<'a, { pp_max_image() }>;

#[cfg(target_os = "none")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {
        core::hint::spin_loop()
    }
}

const HEADER: usize = 14;
const PLACE: usize = 8;
const CUE: usize = 13;
const MAX_CUES: u8 = 32;
#[cfg(not(target_os = "none"))]
const MAX_DURATION_DS: u16 = 36_000;

#[unsafe(no_mangle)]
const extern "C" fn pp_max_image() -> usize {
    HEADER + u8::MAX as usize * PLACE + MAX_CUES as usize * CUE
}

type EncodedPlace = [u8; PLACE];
type EncodedCue = [u8; CUE];

fn split_image(image: &[u8]) -> Option<(&[EncodedPlace], &[EncodedCue])> {
    let place_count = *image.get(12)? as usize;
    let (places, cues) = image.get(HEADER..)?.split_at_checked(place_count * PLACE)?;
    let (cues, remainder) = cues.as_chunks::<CUE>();
    remainder
        .is_empty()
        .then_some((places.as_chunks::<PLACE>().0, cues))
}

fn checked_parts(b: &[u8]) -> Option<(&[EncodedPlace], &[EncodedCue])> {
    if b.get(..4)? != b"PP01" || b.len() < HEADER || b[12] == 0 || !(1..=MAX_CUES).contains(&b[13])
    {
        return None;
    }
    let (assignments, cues) = split_image(b)?;
    if cues.len() != b[13] as usize {
        return None;
    }
    if cues
        .iter()
        .any(|q| q[0] > 2 || duration(q) == 0 || q[3] > 3 || q[4] == 0)
    {
        return None;
    }
    Some((assignments, cues))
}

impl ShowImage<'_> {
    fn parts(&self) -> Option<(&[EncodedPlace], &[EncodedCue])> {
        checked_parts(self.bytes()?)
    }
}

fn validated_cues(b: &[u8]) -> Option<&[EncodedCue]> {
    let (assignments, cues) = checked_parts(b)?;
    for (i, p) in assignments.iter().enumerate() {
        if assignments[..i].iter().any(|v| v[..6] == p[..6]) {
            return None;
        }
    }
    Some(cues)
}

fn duration(q: &EncodedCue) -> u32 {
    u16::from_le_bytes([q[1], q[2]]) as u32 * 100
}

fn loop_ms(cues: &[EncodedCue]) -> u32 {
    cues.iter().map(duration).sum()
}

#[cfg(not(target_os = "none"))]
#[unsafe(no_mangle)]
extern "C" fn pp_duration_ds(seconds: f64) -> u16 {
    let ds = (seconds * 10.0).round_ties_even() as u16;
    if ds <= MAX_DURATION_DS { ds } else { 0 }
}

#[cfg(not(any(target_os = "none", target_arch = "wasm32")))]
#[repr(C)]
struct Assignment {
    mac: [u8; 6],
    x: u8,
    y: u8,
}

#[repr(C)]
struct Cue {
    duration_ds: u16,
    effect: u8,
    direction: u8,
    width: u8,
    base: [u8; 4],
    accent: [u8; 4],
}

impl Cue {
    const fn encode(&self) -> [u8; CUE] {
        let [lo, hi] = self.duration_ds.to_le_bytes();
        let [r, g, b, w] = self.base;
        let [r2, g2, b2, w2] = self.accent;
        [
            self.effect,
            lo,
            hi,
            self.direction,
            self.width,
            r,
            g,
            b,
            w,
            r2,
            g2,
            b2,
            w2,
        ]
    }
}

#[cfg(not(any(target_os = "none", target_arch = "wasm32")))]
#[unsafe(no_mangle)]
unsafe extern "C" fn pp_encode(
    revision: u64,
    assignments: *const Assignment,
    assignment_count: usize,
    timeline: *const Cue,
    cue_count: usize,
    out: *mut u8,
    capacity: usize,
) -> usize {
    if assignments.is_null()
        || timeline.is_null()
        || out.is_null()
        || !timeline.is_aligned()
        || !(1..=255).contains(&assignment_count)
        || !(1..=MAX_CUES as usize).contains(&cue_count)
    {
        return 0;
    }
    let size = HEADER + assignment_count * PLACE + cue_count * CUE;
    if size > capacity {
        return 0;
    }
    let assignments = unsafe { core::slice::from_raw_parts(assignments, assignment_count) };
    let timeline = unsafe { core::slice::from_raw_parts(timeline, cue_count) };
    if timeline
        .iter()
        .any(|cue| !(1..=MAX_DURATION_DS).contains(&cue.duration_ds))
    {
        return 0;
    }
    let output = unsafe { core::slice::from_raw_parts_mut(out.cast::<MaybeUninit<u8>>(), size) };
    let image = output.write_copy_of_slice(&[0; pp_max_image()][..size]);
    image[..4].copy_from_slice(b"PP01");
    image[4..12].copy_from_slice(&revision.to_le_bytes());
    image[12] = assignment_count as u8;
    image[13] = cue_count as u8;
    let (assignment_bytes, cue_bytes) = image[HEADER..].split_at_mut(assignment_count * PLACE);
    for (dst, a) in assignment_bytes
        .as_chunks_mut::<PLACE>()
        .0
        .iter_mut()
        .zip(assignments)
    {
        dst[..6].copy_from_slice(&a.mac);
        dst[6..].copy_from_slice(&[a.x, a.y]);
    }
    for (dst, cue) in cue_bytes.as_chunks_mut::<CUE>().0.iter_mut().zip(timeline) {
        *dst = cue.encode();
    }
    if validated_cues(image).is_some() {
        size
    } else {
        0
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_length(p: *const u8, n: usize) -> u32 {
    let image = unsafe { ShowImage::from_raw(p, n) };
    image.bytes().and_then(validated_cues).map_or(0, loop_ms)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_cue_ms(p: *const u8, n: usize, index: usize) -> u32 {
    let image = unsafe { ShowImage::from_raw(p, n) };
    image
        .parts()
        .and_then(|(_, cues)| cues.get(index))
        .map_or(0, duration)
}

fn find_place<'a>(assignments: &'a [EncodedPlace], mac: &[u8; 6]) -> Option<&'a [u8; 2]> {
    assignments
        .iter()
        .find(|v| &v[..6] == mac)
        .map(|v| v.last_chunk().unwrap())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_place(p: *const u8, n: usize, mac: &[u8; 6]) -> *const u8 {
    let image = unsafe { ShowImage::from_raw(p, n) };
    image
        .parts()
        .and_then(|(places, _)| find_place(places, mac))
        .map_or(core::ptr::null(), |xy| xy.as_ptr())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_color(
    p: *const u8,
    n: usize,
    x: u8,
    y: u8,
    t: u32,
    out: &mut MaybeUninit<[u8; 4]>,
) {
    let image = unsafe { ShowImage::from_raw(p, n) };
    out.write(
        image
            .parts()
            .map_or([0; 4], |(_, cues)| color(cues, x, y, t)),
    );
}

fn color(cues: &[EncodedCue], x: u8, y: u8, t: u32) -> [u8; 4] {
    let mut o = [0; 4];
    let Some(mut t) = t.checked_rem(loop_ms(cues)) else {
        return o;
    };
    for q in cues {
        let d = duration(q);
        if t >= d {
            t -= d;
            continue;
        }
        let pos = match q[3] {
            0 => x,
            1 => 255 - x,
            2 => y,
            _ => 255 - y,
        } as i32;
        let w = q[4] as i32;
        let phase = (t as u64 * 65535 / d as u64) as u32;
        let mix = match q[0] {
            1 => phase as i32 / 257,
            2 => {
                let center = phase as i32 * (255 + 2 * w) / 65535 - w;
                (255 - (pos - center).abs() * 255 / w).clamp(0, 255)
            }
            _ => 0,
        };
        for k in 0..4 {
            o[k] = ((q[5 + k] as i32 * (255 - mix) + q[9 + k] as i32 * mix) / 255) as u8
        }
        break;
    }
    o
}

const HUES: usize = 12;
const BREATH_DS: u8 = 40;
const OFFLINE_MS: i64 = 2 * HUES as i64 * BREATH_DS as i64 * 100;

const fn breath(step: usize) -> [u8; 4] {
    let level = if step.is_multiple_of(2) { 8 } else { 46 };
    let mut rgbw = [0; 4];
    let mut channel = 0;
    while channel < 3 {
        let d = (step / 2 + HUES - channel * 4) % HUES;
        rgbw[channel] = match d {
            0..=2 | 10..=11 => level,
            3 | 9 => level / 2,
            _ => 0,
        };
        channel += 1;
    }
    rgbw
}

const fn offline_cues() -> [EncodedCue; 2 * HUES] {
    let mut cues = [[0; CUE]; 2 * HUES];
    let mut i = 0;
    while i < 2 * HUES {
        let cue = Cue {
            duration_ds: BREATH_DS as u16,
            effect: 1,
            direction: 0,
            width: 1,
            base: breath(i),
            accent: breath(i + 1),
        };
        cues[i] = cue.encode();
        i += 1;
    }
    cues
}

static OFFLINE: [EncodedCue; 2 * HUES] = offline_cues();

fn offline(local_ms: i64) -> [u8; 4] {
    let t = (local_ms % OFFLINE_MS) as u32;
    color(&OFFLINE, 0, 0, t)
}

#[unsafe(no_mangle)]
extern "C" fn pp_offline(local_ms: i64, out: &mut MaybeUninit<[u8; 4]>) {
    out.write(offline(local_ms));
}

#[test]
fn cue_duration_rounds_ties_to_even() {
    assert_eq!(pp_duration_ds(1.25), 12);
    assert_eq!(pp_duration_ds(1.35), 14);
    assert_eq!(pp_duration_ds(3600.0), 36000);
    assert_eq!(pp_duration_ds(3600.1), 0);
    assert_eq!(pp_duration_ds(f64::NAN), 0);
}

#[test]
fn encoding_limits_new_cues_without_rejecting_old_shows() {
    let place = Assignment {
        mac: [1; 6],
        x: 7,
        y: 8,
    };
    let mut cue = Cue {
        duration_ds: 36_001,
        effect: 0,
        direction: 0,
        width: 1,
        base: [0; 4],
        accent: [0; 4],
    };
    let mut image = [0; HEADER + PLACE + CUE];
    let mut encode =
        |cue: &Cue| unsafe { pp_encode(1, &place, 1, cue, 1, image.as_mut_ptr(), image.len()) };
    assert_eq!(encode(&cue), 0);
    cue.duration_ds = MAX_DURATION_DS;
    assert_eq!(encode(&cue), image.len());
    image[HEADER + PLACE + 1..HEADER + PLACE + 3].copy_from_slice(&36_001u16.to_le_bytes());
    assert_eq!(loop_ms(validated_cues(&image).unwrap()), 3_600_100);
}

#[test]
fn offline_fades_join_and_loop_without_using_white() {
    let mut previous = &OFFLINE.last().unwrap()[9..];
    for cue in &OFFLINE {
        assert_eq!(&cue[5..9], previous);
        assert_eq!(cue[12], 0);
        previous = &cue[9..];
    }
    assert_eq!(color(&OFFLINE, 0, 0, 0), [8, 0, 0, 0]);
    assert_eq!(color(&OFFLINE, 0, 0, 4000), [46, 0, 0, 0]);
    assert_eq!(color(&OFFLINE, 0, 0, 96000), [8, 0, 0, 0]);
}
