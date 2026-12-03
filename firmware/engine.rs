#![cfg_attr(target_os = "none", no_std)]

#[cfg(target_os = "none")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {
        core::hint::spin_loop()
    }
}

// Wire layout: magic, LE revision, place count, cue count; 8 bytes per
// assignment (MAC, x, y), then 13 per cue. All times in the engine are ms.
fn cues(b: &[u8]) -> Option<&[u8]> {
    if b.get(..4)? != b"PP01"
        || b.len() < 14
        || !(1..=35).contains(&b[12])
        || !(1..=32).contains(&b[13])
    {
        return None;
    }
    let end = 14 + b[12] as usize * 8;
    let c = b.get(end..)?;
    if c.len() != b[13] as usize * 13 {
        return None;
    }
    for (i, p) in b[14..end].chunks_exact(8).enumerate() {
        if b[14..14 + i * 8].chunks_exact(8).any(|v| v[..6] == p[..6]) {
            return None;
        }
    }
    if c.chunks_exact(13)
        .any(|q| q[0] > 2 || duration(q) == 0 || q[3] > 3 || q[4] == 0)
    {
        return None;
    }
    Some(c)
}

fn duration(q: &[u8]) -> u32 {
    u16::from_le_bytes([q[1], q[2]]) as u32 * 100
}

#[no_mangle]
pub unsafe extern "C" fn pp_length(p: *const u8, n: usize) -> u32 {
    cues(core::slice::from_raw_parts(p, n)).map_or(0, |c| c.chunks_exact(13).map(duration).sum())
}

#[no_mangle]
pub unsafe extern "C" fn pp_color(p: *const u8, n: usize, x: u8, y: u8, t: u32, out: *mut u8) {
    let b = core::slice::from_raw_parts(p, n);
    let o = core::slice::from_raw_parts_mut(out, 4);
    o.fill(0);
    // Callers validate once before playback.
    let c = &b[14 + b[12] as usize * 8..];
    let mut t = t % c.chunks_exact(13).map(duration).sum::<u32>();
    for q in c.chunks_exact(13) {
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
}
