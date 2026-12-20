#![cfg_attr(target_os = "none", no_std)]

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

#[no_mangle]
pub extern "C" fn pp_max_image() -> usize {
    HEADER + u8::MAX as usize * PLACE + MAX_CUES as usize * CUE
}

fn places(b: &[u8]) -> Option<&[u8]> {
    b.get(HEADER..HEADER + *b.get(12)? as usize * PLACE)
}

fn cues(b: &[u8]) -> Option<&[u8]> {
    if b.get(..4)? != b"PP01" || b.len() < HEADER || b[12] == 0 || !(1..=MAX_CUES).contains(&b[13])
    {
        return None;
    }
    let assignments = places(b)?;
    let c = &b[HEADER + assignments.len()..];
    if c.len() != b[13] as usize * CUE {
        return None;
    }
    for (i, p) in assignments.chunks_exact(PLACE).enumerate() {
        if assignments[..i * PLACE]
            .chunks_exact(PLACE)
            .any(|v| v[..6] == p[..6])
        {
            return None;
        }
    }
    if c.chunks_exact(CUE)
        .any(|q| q[0] > 2 || duration(q) == 0 || q[3] > 3 || q[4] == 0)
    {
        return None;
    }
    Some(c)
}

fn duration(q: &[u8]) -> u32 {
    u16::from_le_bytes([q[1], q[2]]) as u32 * 100
}

#[repr(C)]
pub struct Assignment {
    mac: [u8; 6],
    x: u8,
    y: u8,
}

#[repr(C)]
pub struct Cue {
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
#[no_mangle]
pub unsafe extern "C" fn pp_encode(
    revision: u64,
    assignments: *const Assignment,
    count: usize,
    timeline: *const Cue,
    steps: usize,
    out: *mut u8,
    capacity: usize,
) -> usize {
    if !(1..=255).contains(&count) || !(1..=MAX_CUES as usize).contains(&steps) {
        return 0;
    }
    let size = HEADER + count * PLACE + steps * CUE;
    if size > capacity {
        return 0;
    }
    let image = core::slice::from_raw_parts_mut(out, size);
    image[..4].copy_from_slice(b"PP01");
    image[4..12].copy_from_slice(&revision.to_le_bytes());
    image[12] = count as u8;
    image[13] = steps as u8;
    let (spots, bytes) = image[HEADER..].split_at_mut(count * PLACE);
    for (dst, a) in spots
        .chunks_exact_mut(PLACE)
        .zip(core::slice::from_raw_parts(assignments, count))
    {
        dst[..6].copy_from_slice(&a.mac);
        dst[6..].copy_from_slice(&[a.x, a.y]);
    }
    for (dst, cue) in bytes
        .chunks_exact_mut(CUE)
        .zip(core::slice::from_raw_parts(timeline, steps))
    {
        dst.copy_from_slice(&cue.encode());
    }
    if cues(image).is_some() {
        size
    } else {
        0
    }
}

#[no_mangle]
pub unsafe extern "C" fn pp_length(p: *const u8, n: usize) -> u32 {
    cues(core::slice::from_raw_parts(p, n)).map_or(0, |c| c.chunks_exact(CUE).map(duration).sum())
}

#[no_mangle]
pub unsafe extern "C" fn pp_assignment(p: *const u8, n: usize, index: usize) -> *const u8 {
    places(core::slice::from_raw_parts(p, n))
        .and_then(|a| a.chunks_exact(PLACE).nth(index))
        .map_or(core::ptr::null(), |v| v.as_ptr())
}

#[no_mangle]
pub unsafe extern "C" fn pp_revision(p: *const u8, n: usize) -> u64 {
    let b = core::slice::from_raw_parts(p, n);
    b.get(4..12)
        .map_or(0, |v| u64::from_le_bytes(v.try_into().unwrap()))
}

#[no_mangle]
pub unsafe extern "C" fn pp_place(
    p: *const u8,
    n: usize,
    mac: *const u8,
    single: bool,
) -> *const u8 {
    let mac = core::slice::from_raw_parts(mac, 6);
    places(core::slice::from_raw_parts(p, n))
        .filter(|a| !single || a.len() == PLACE)
        .and_then(|a| a.chunks_exact(PLACE).find(|v| &v[..6] == mac))
        .map_or(core::ptr::null(), |v| v[6..].as_ptr())
}

#[no_mangle]
pub unsafe extern "C" fn pp_color(p: *const u8, n: usize, x: u8, y: u8, t: u32, out: *mut u8) {
    let b = core::slice::from_raw_parts(p, n);
    let c = &b[HEADER + b[12] as usize * PLACE..];
    out.cast::<[u8; 4]>().write(color(c, x, y, t));
}

fn color(c: &[u8], x: u8, y: u8, t: u32) -> [u8; 4] {
    let mut o = [0; 4];
    let mut t = t % c.chunks_exact(CUE).map(duration).sum::<u32>();
    for q in c.chunks_exact(CUE) {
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
    let level = if step % 2 == 0 { 8 } else { 46 };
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

const fn offline_cues() -> [u8; 2 * HUES * CUE] {
    let mut cues = [0; 2 * HUES * CUE];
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
        cues.as_chunks_mut::<CUE>().0[i] = cue.encode();
        i += 1;
    }
    cues
}

static OFFLINE: [u8; 2 * HUES * CUE] = offline_cues();

#[no_mangle]
pub unsafe extern "C" fn pp_offline(local_ms: i64, out: *mut u8) {
    let t = (local_ms % OFFLINE_MS) as u32;
    out.cast::<[u8; 4]>().write(color(&OFFLINE, 0, 0, t));
}

#[test]
fn offline_fades_join_and_loop_without_using_white() {
    let mut previous = &OFFLINE[OFFLINE.len() - 4..];
    for cue in OFFLINE.chunks_exact(CUE) {
        assert_eq!(&cue[5..9], previous);
        assert_eq!(cue[12], 0);
        previous = &cue[9..];
    }
    assert_eq!(color(&OFFLINE, 0, 0, 0), [8, 0, 0, 0]);
    assert_eq!(color(&OFFLINE, 0, 0, 4000), [46, 0, 0, 0]);
    assert_eq!(color(&OFFLINE, 0, 0, 96000), [8, 0, 0, 0]);
}
