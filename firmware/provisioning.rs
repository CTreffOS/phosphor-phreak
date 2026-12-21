use core::mem::MaybeUninit;

const IDENTITY_SIZE: usize = 42;
const WIFI_OFFSET: usize = 64;
const WIFI_SIZE: usize = 112;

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
    if record.is_null() || n < WIFI_OFFSET + WIFI_SIZE {
        return false;
    }
    let wifi = unsafe { core::slice::from_raw_parts(record.add(WIFI_OFFSET), WIFI_SIZE) };
    if !wifi.starts_with(b"PPW1") || !valid_crc(wifi) {
        return false;
    }
    let (name, rest) = wifi[4..].split_first_chunk::<33>().unwrap();
    let (secret, rest) = rest.split_first_chunk::<64>().unwrap();
    let incoming = rest.first_chunk::<7>().unwrap();
    if name[0] == 0
        || name[32] != 0
        || secret[..8].contains(&0)
        || secret[63] != 0
        || tag == incoming
    {
        return false;
    }
    *tag = *incoming;
    ssid.write(*name);
    password.write(*secret);
    true
}
