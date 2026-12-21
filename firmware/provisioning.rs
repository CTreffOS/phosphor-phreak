use core::mem::MaybeUninit;

const IDENTITY_SIZE: usize = 42;
const WIFI_OFFSET: usize = 64;
const WIFI_SIZE: usize = 112;
const FORM_LIMIT: usize = 512;

#[repr(C)]
pub(super) struct Profile {
    pub ssid: [u8; 33],
    pub password: [u8; 64],
    pub channel: u8,
}

const _: () = assert!(size_of::<Profile>() == 98);

#[repr(u32)]
enum Form {
    Accepted,
    Forbidden,
    Invalid,
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn stand_wifi_valid(ssid: &[u8; 33], password: &[u8; 64]) -> bool {
    ssid[0] != 0 && ssid.contains(&0) && !password[..8].contains(&0) && password.contains(&0)
}

fn field<const N: usize>(body: &[u8], name: &[u8]) -> Option<[u8; N]> {
    let mut matches = body.split(|&b| b == b'&').filter_map(|pair| {
        let mut parts = pair.splitn(2, |&b| b == b'=');
        if parts.next()?.eq_ignore_ascii_case(name) {
            Some(parts.next().unwrap_or_default())
        } else {
            None
        }
    });
    let mut input = matches.next()?.iter().copied();
    if matches.next().is_some() {
        return None;
    }
    let mut value = [0; N];
    let mut output = value[..N - 1].iter_mut();
    while let Some(byte) = input.next() {
        let decoded = match byte {
            b'+' => b' ',
            b'%' => {
                let high = char::from(input.next()?).to_digit(16)?;
                let low = char::from(input.next()?).to_digit(16)?;
                (high * 16 + low) as u8
            }
            other => other,
        };
        if decoded.is_ascii_control() {
            return None;
        }
        *output.next()? = decoded;
    }
    Some(value)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_wifi_form(
    body: *const u8,
    len: usize,
    nonce: &[u8; 33],
    ssid: &mut MaybeUninit<[u8; 33]>,
    password: &mut MaybeUninit<[u8; 64]>,
) -> Form {
    if body.is_null() || len >= FORM_LIMIT {
        return Form::Invalid;
    }
    let body = unsafe { core::slice::from_raw_parts(body, len) };
    if nonce[..32].contains(&0) || field(body, b"token").as_ref() != Some(nonce) {
        return Form::Forbidden;
    }
    let (Some(name), Some(secret)) = (field(body, b"ssid"), field(body, b"password")) else {
        return Form::Invalid;
    };
    if !stand_wifi_valid(&name, &secret) {
        return Form::Invalid;
    }
    ssid.write(name);
    password.write(secret);
    Form::Accepted
}

fn valid_crc(record: &[u8]) -> bool {
    let Some((data, checksum)) = record.split_last_chunk::<4>() else {
        return false;
    };
    let mut crc = u32::MAX;
    for &byte in data {
        crc ^= u32::from(byte);
        for _ in 0..8 {
            crc = (crc >> 1) ^ (0xedb88320 & (crc & 1).wrapping_neg());
        }
    }
    !crc == u32::from_le_bytes(*checksum)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_identity(
    record: *const u8,
    n: usize,
    number: &mut MaybeUninit<u16>,
    key: &mut MaybeUninit<[u8; 32]>,
) -> bool {
    if record.is_null() || n < IDENTITY_SIZE {
        return false;
    }
    let identity = unsafe { core::slice::from_raw_parts(record, IDENTITY_SIZE) };
    if !identity.starts_with(b"PPID\x01") || !valid_crc(identity) {
        return false;
    }
    number.write(u16::from(identity[5]));
    key.write(*identity[6..].first_chunk().unwrap());
    true
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_wifi(
    record: *const u8,
    n: usize,
    tag: &mut [u8; 7],
    ssid: &mut MaybeUninit<[u8; 33]>,
    password: &mut MaybeUninit<[u8; 64]>,
) -> bool {
    let Some(profile) = (unsafe { usb_profile(record, n, tag) }) else {
        return false;
    };
    ssid.write(profile.ssid);
    password.write(profile.password);
    true
}

pub(super) unsafe fn usb_profile(
    record: *const u8,
    n: usize,
    tag: &mut [u8; 7],
) -> Option<Profile> {
    if record.is_null() || n < WIFI_OFFSET + WIFI_SIZE {
        return None;
    }
    let wifi = unsafe { core::slice::from_raw_parts(record.add(WIFI_OFFSET), WIFI_SIZE) };
    decode_wifi(wifi, tag)
}

fn decode_wifi(wifi: &[u8], tag: &mut [u8; 7]) -> Option<Profile> {
    if !wifi.starts_with(b"PPW1") || !valid_crc(wifi) {
        return None;
    }
    let (name, rest) = wifi[4..].split_first_chunk::<33>()?;
    let (secret, rest) = rest.split_first_chunk::<64>()?;
    let incoming = rest.first_chunk::<7>()?;
    if name[0] == 0
        || name[32] != 0
        || secret[..8].contains(&0)
        || secret[63] != 0
        || tag == incoming
    {
        return None;
    }
    *tag = *incoming;
    Some(Profile {
        ssid: *name,
        password: *secret,
        channel: 0,
    })
}
