use crate::connectivity::Connection;
use crate::playback::{Display, Report};
use core::ffi::{CStr, c_char};
use core::fmt::{self, Write};
use core::mem::MaybeUninit;

#[repr(C)]
struct Status {
    firmware: *const c_char,
    build: *const c_char,
    boot_id: *const c_char,
    counter: u32,
    rssi: i8,
    bssid: [u8; 6],
    channel: u8,
    free_heap: u32,
    ipv4_address: [u8; 16],
    ipv6_address: [u8; 40],
}

#[repr(C)]
struct Update {
    firmware_sha256: *const c_char,
    download_state: *const c_char,
    download_error: *const c_char,
    download_id: u32,
    download_offset: u32,
    fallback: bool,
}

#[repr(C)]
struct Trial {
    id: u32,
    revision: u64,
    mac: [u8; 6],
    previous_boot: [u8; 17],
    boot: [u8; 17],
    sha256: [u8; 65],
}

struct Json<'a> {
    out: &'a mut [MaybeUninit<u8>],
    len: usize,
}

impl Write for Json<'_> {
    fn write_str(&mut self, value: &str) -> fmt::Result {
        self.bytes(value.as_bytes())
    }
}

impl Json<'_> {
    fn bytes(&mut self, value: &[u8]) -> fmt::Result {
        let dest = self.out[self.len..]
            .get_mut(..value.len())
            .ok_or(fmt::Error)?;
        dest.write_copy_of_slice(value);
        self.len += value.len();
        Ok(())
    }

    fn string(&mut self, value: &[u8]) -> fmt::Result {
        self.bytes(b"\"")?;
        for &byte in value {
            match byte {
                b'"' | b'\\' => self.bytes(&[b'\\', byte])?,
                0..=31 => write!(self, "\\u{byte:04x}")?,
                _ => self.bytes(&[byte])?,
            }
        }
        self.bytes(b"\"")
    }

    fn fixed_string(&mut self, value: &[u8]) -> fmt::Result {
        let text = CStr::from_bytes_until_nul(value).map_err(|_| fmt::Error)?;
        self.string(text.to_bytes())
    }

    unsafe fn c_string(&mut self, value: *const c_char) -> fmt::Result {
        if value.is_null() {
            return self.write_str("null");
        }
        self.string(unsafe { CStr::from_ptr(value) }.to_bytes())
    }

    fn number_or_null(&mut self, value: u64) -> fmt::Result {
        if value == 0 {
            self.write_str("null")
        } else {
            write!(self, "{value}")
        }
    }

    fn mac(&mut self, mac: &[u8; 6], separator: &str) -> fmt::Result {
        for (i, byte) in mac.iter().enumerate() {
            if i != 0 {
                self.write_str(separator)?;
            }
            write!(self, "{byte:02x}")?;
        }
        Ok(())
    }

    fn finish(&mut self) -> Result<usize, fmt::Error> {
        self.bytes(b"}\0")?;
        Ok(self.len - 1)
    }
}

unsafe fn write_body(
    out: *mut MaybeUninit<u8>,
    cap: usize,
    start: usize,
    fields: impl FnOnce(&mut Json<'_>) -> fmt::Result,
) -> usize {
    if out.is_null() || start >= cap || cap > isize::MAX as usize {
        return 0;
    }
    let mut json = Json {
        out: unsafe { core::slice::from_raw_parts_mut(out, cap) },
        len: start,
    };
    fields(&mut json).and_then(|_| json.finish()).unwrap_or(0)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_poll_body(
    mac: &[u8; 6],
    display: &Display,
    connection: &Connection,
    report: &Report,
    test_seen: u32,
    local: i64,
    status: &Status,
    out: *mut MaybeUninit<u8>,
    cap: usize,
) -> usize {
    let fields = |j: &mut Json<'_>| {
        j.write_str("{\"mac\":\"")?;
        j.mac(mac, "")?;
        j.write_str("\",\"stand_number\":")?;
        j.number_or_null(display.number.into())?;
        write!(j, ",\"level\":{},\"firmware\":", display.level)?;
        unsafe { j.c_string(status.firmware) }?;
        j.write_str(",\"build\":")?;
        unsafe { j.c_string(status.build) }?;
        j.write_str(",\"boot_id\":")?;
        unsafe { j.c_string(status.boot_id) }?;
        let mode = if display.hotspot {
            "setup"
        } else if report.identifying {
            "identify"
        } else if report.test_remaining != 0 {
            "test"
        } else if report.playing != 0 {
            "show"
        } else {
            "offline"
        };
        write!(
            j,
            ",\"test_seen\":{test_seen},\"test_remaining\":{}",
            report.test_remaining
        )?;
        write!(
            j,
            ",\"identify_seen\":{},\"display\":\"{mode}\"",
            connection.identify_seen
        )?;
        write!(
            j,
            ",\"counter\":{},\"uptime\":{},\"stored_revision\":",
            status.counter,
            local / 1_000_000
        )?;
        j.number_or_null(report.stored)?;
        j.write_str(",\"playing\":")?;
        j.number_or_null(report.playing)?;
        if status.channel == 0 {
            j.write_str(",\"rssi\":null,\"bssid\":null,\"channel\":null")?;
        } else {
            write!(j, ",\"rssi\":{},\"bssid\":\"", status.rssi)?;
            j.mac(&status.bssid, ":")?;
            write!(j, "\",\"channel\":{}", status.channel)?;
        }
        write!(j, ",\"free_heap\":{},\"clock\":", status.free_heap)?;
        if report.synced {
            let magnitude = report.ppb.unsigned_abs();
            let sign = if report.ppb < 0 { "-" } else { "" };
            write!(
                j,
                "{{\"offset\":{},\"ppm\":{sign}{}.{:03},\"rtt\":{}}}",
                report.offset,
                magnitude / 1000,
                magnitude % 1000,
                report.rtt
            )?;
        } else {
            j.write_str("null")?;
        }
        write!(j, ",\"t1\":{local},\"network\":")?;
        j.write_str(match connection.network {
            0 => "null",
            1 => "\"40C3\"",
            2 => "\"test\"",
            _ => return Err(fmt::Error),
        })?;
        write!(
            j,
            ",\"ipv4\":{},\"ipv6_global\":{},\"dns_source\":",
            connection.ipv4, connection.ipv6_global
        )?;
        j.write_str(match connection.dns {
            0 => "null",
            1 => "\"dhcp\"",
            2 => "\"ra\"",
            3 => "\"dhcpv6\"",
            _ => return Err(fmt::Error),
        })?;
        if connection.ipv4 && status.ipv4_address[0] != 0 {
            j.write_str(",\"ipv4_address\":")?;
            j.fixed_string(&status.ipv4_address)?;
        }
        if connection.ipv6_global && status.ipv6_address[0] != 0 {
            j.write_str(",\"ipv6_address\":")?;
            j.fixed_string(&status.ipv6_address)?;
        }
        Ok(())
    };
    unsafe { write_body(out, cap, 0, fields) }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_poll_update(
    out: *mut MaybeUninit<u8>,
    cap: usize,
    len: usize,
    update: &Update,
    trial: Option<&Trial>,
    trial_state: *const c_char,
) -> usize {
    if len == 0 || len >= cap {
        return 0;
    }
    let fields = |j: &mut Json<'_>| {
        j.write_str(",\"updater\":4,\"restore_rescue\":1,\"firmware_sha256\":")?;
        unsafe { j.c_string(update.firmware_sha256) }?;
        write!(
            j,
            ",\"fallback\":{},\"download_id\":{},\"download_offset\":{}",
            update.fallback, update.download_id, update.download_offset
        )?;
        j.write_str(",\"download_state\":")?;
        unsafe { j.c_string(update.download_state) }?;
        j.write_str(",\"download_error\":")?;
        unsafe { j.c_string(update.download_error) }?;
        if let Some(trial) = trial {
            write!(j, ",\"trial_id\":{},\"trial_previous_boot\":", trial.id)?;
            j.fixed_string(&trial.previous_boot)?;
            j.write_str(",\"trial_boot\":")?;
            j.fixed_string(&trial.boot)?;
            j.write_str(",\"trial_sha256\":")?;
            j.fixed_string(&trial.sha256)?;
            write!(j, ",\"trial_revision\":{},\"trial_state\":", trial.revision)?;
            unsafe { j.c_string(trial_state) }?;
        }
        Ok(())
    };
    unsafe { write_body(out, cap, len - 1, fields) }
}
