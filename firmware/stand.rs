use crate::connectivity::{self, Connection, Wifi};
use crate::playback::{self, Display, Frame, Playback};
use crate::poll::{self, Status};
use crate::reply::{self, Read, Reply, Storage};
use crate::updates::{self, Download, Record, Trial};
use core::ffi::{CStr, c_char, c_void};
use core::mem::{MaybeUninit, offset_of};

const RESERVED: usize = 8960 - size_of::<Playback>();

#[repr(C)]
pub struct Core {
    playback: Playback,
    reserved: [u8; RESERVED],
    display: Display,
    connection: Connection,
    mac: [u8; 6],
    test_seen: u32,
}

#[repr(C)]
pub struct Stand {
    core: Core,
    pub download: Download,
}

const _: () = {
    assert!(offset_of!(Core, display) == 8960);
    assert!(offset_of!(Core, connection) == 8984);
    assert!(offset_of!(Stand, download) == 9016);
    assert!(size_of::<Stand>() == 9048);
};

pub fn stand_size() -> usize {
    size_of::<Stand>()
}

pub fn stand_wifi_size() -> usize {
    size_of::<Wifi>()
}

pub fn stand_storage_size() -> usize {
    size_of::<Storage>()
}

pub fn stand_init(out: &mut MaybeUninit<Stand>, mac: &[u8; 6]) {
    out.write(Stand {
        core: Core {
            playback: Playback::new(*mac),
            reserved: [0; RESERVED],
            display: Display {
                level: 25,
                number_from: i64::MIN / 2,
                identify_from: i64::MIN / 2,
                ..Display::default()
            },
            connection: Connection::default(),
            mac: *mac,
            test_seen: 0,
        },
        download: Download::default(),
    });
}

pub fn stand_release(s: &mut Core, image: &[u8], start: i64, local: i64) -> bool {
    playback::pp_release(&mut s.playback, image, start, local)
}

pub fn stand_stop(s: &mut Core) {
    playback::pp_stop(&mut s.playback);
}

pub fn stand_device_test(
    s: &mut Core,
    boot: Option<&CStr>,
    offer: reply::TestOffer<'_>,
    local: i64,
) {
    offer.apply(&mut s.playback, &mut s.test_seen, boot, local);
}

pub fn stand_restore(s: &mut Core, storage: &mut Storage, read: Read, local: i64) {
    storage.level = s.display.level;
    reply::pp_restore(&mut s.playback, storage, read, local);
}

pub fn stand_apply_reply(s: &mut Core, storage: &mut Storage, message: &Reply<'_>, local: i64) {
    reply::pp_apply_reply(
        &mut s.playback,
        &mut s.display,
        &mut s.connection,
        &mut s.test_seen,
        storage,
        message,
        local,
    );
}

pub fn stand_time_sample(s: &mut Core, t1: i64, t2: i64, t3: i64, t4: i64, new_connection: bool) {
    if !new_connection {
        playback::pp_time_sample(&mut s.playback, t1, t2, t3, t4);
    }
}

pub fn stand_manager_time(s: &Core, local: i64) -> i64 {
    playback::pp_manager_time(&s.playback, local)
}

pub fn stand_next_frame(s: &Core, local: i64) -> i64 {
    playback::pp_next_frame(&s.playback, local)
}

pub fn stand_boot_identity(s: &mut Core, provisioned: u16, has_key: bool, stored: u16, local: i64) {
    connectivity::pp_boot_identity(
        &mut s.connection,
        &mut s.display,
        provisioned,
        has_key,
        stored,
        local,
    );
}

pub fn stand_network(s: &mut Core, network: u32) {
    connectivity::pp_network(&mut s.connection, network);
}

pub fn stand_addresses(s: &mut Core, ipv4: bool, ipv6_global: bool, dns: u32) {
    s.connection.ipv4 = ipv4;
    s.connection.ipv6_global = ipv6_global;
    s.connection.dns = dns;
}

pub fn stand_poll_failed(s: &mut Core, refused: bool) {
    connectivity::pp_poll_failed(&mut s.connection, refused);
}

pub fn stand_poll_answer(s: &mut Core, number: u16, identify: u32, local: i64) -> bool {
    connectivity::pp_poll_answer(&mut s.connection, &mut s.display, number, identify, local)
}

pub fn stand_identify(s: &mut Core, local: i64) {
    s.display.identify_from = local;
}

pub fn stand_hotspot(s: &mut Core) {
    stand_stop(s);
    s.display.hotspot = true;
}

#[repr(C)]
pub struct Startup {
    context: *mut c_void,
    identity: extern "C" fn(*mut c_void, &mut u16) -> bool,
    read: crate::boot::ReadBlob,
    import: extern "C" fn(*mut c_void, &mut [u8; 7]) -> bool,
    number: extern "C" fn() -> u16,
    now: extern "C" fn() -> i64,
}

pub fn stand_startup(s: &mut Core, level: u8, ops: &Startup, error: &mut *const c_char) -> bool {
    stand_set_level(s, level);
    let mut provisioned = 0;
    let has_key = (ops.identity)(ops.context, &mut provisioned);
    *error = core::ptr::null();
    if has_key {
        let mut tag = [0; 7];
        match (ops.read)(c"wifi_usb".as_ptr(), tag.as_mut_ptr(), tag.len()) {
            -1 | 7 => {
                if !(ops.import)(ops.context, &mut tag) {
                    *error = c"USB network import incomplete".as_ptr();
                }
            }
            _ => *error = c"reading USB import marker failed".as_ptr(),
        }
    }
    stand_boot_identity(s, provisioned, has_key, (ops.number)(), (ops.now)());
    has_key
}

pub fn stand_set_level(s: &mut Core, percent: u8) {
    if percent <= 100 {
        s.display.level = percent;
    }
}

pub fn stand_frame(s: &Core, local: i64, out: &mut MaybeUninit<Frame>) {
    playback::pp_frame(&s.playback, &s.display, local, &s.connection, out);
}

#[repr(C)]
pub struct FrameOutput {
    prepare: extern "C" fn() -> i64,
    now: extern "C" fn() -> i64,
    wait_notification: extern "C" fn(u32) -> bool,
    arm: extern "C" fn(u64) -> bool,
    stop: extern "C" fn(),
    transmit: extern "C" fn() -> bool,
    done: extern "C" fn() -> bool,
}

pub fn stand_output_frame(output: &FrameOutput, pending: &mut bool) {
    if *pending && !(output.done)() {
        return;
    }
    let at = (output.prepare)();
    (output.wait_notification)(0);
    let wait = at.saturating_sub((output.now)());
    if wait > 0 && (output.arm)(wait as u64) && !(output.wait_notification)(100) {
        (output.stop)();
    }
    *pending = (output.transmit)();
}

#[repr(C)]
pub struct PollFields {
    playing: u64,
    stored: u64,
    offset: i64,
    rtt: i64,
    ppb: i32,
    number: u16,
    network: u32,
    ipv4: bool,
    ipv6_global: bool,
    dns: u32,
}

pub fn stand_poll_fields(s: &Core, local: i64, out: &mut MaybeUninit<PollFields>) {
    let report = s.playback.report(&s.display, local);
    out.write(PollFields {
        playing: report.playing,
        stored: report.stored,
        offset: report.offset,
        rtt: report.rtt,
        ppb: report.ppb,
        number: s.display.number,
        network: s.connection.network,
        ipv4: s.connection.ipv4,
        ipv6_global: s.connection.ipv6_global,
        dns: s.connection.dns,
    });
}

pub fn stand_can_download(s: &Core, local: i64, revision: u64) -> bool {
    playback::pp_can_download(&s.playback, &s.display, local, revision)
}

pub fn stand_trial_switchable(
    s: Option<&Core>,
    offer: Option<&Trial>,
    held: Option<&Trial>,
    verified: bool,
    fallback: bool,
    local: i64,
) -> bool {
    let (Some(s), Some(offer), Some(held)) = (s, offer, held) else {
        return false;
    };
    updates::pp_trial_switchable(&s.mac, offer, held, verified, fallback, local)
        && stand_can_download(s, local, offer.revision)
}

pub fn stand_trial_confirmable(
    s: Option<&Core>,
    trial: Option<&Trial>,
    ack: Option<&Trial>,
    local: i64,
) -> bool {
    let (Some(s), Some(trial), Some(ack)) = (s, trial, ack) else {
        return false;
    };
    updates::pp_trial_confirmable(&s.mac, trial, ack, local)
        && stand_can_download(s, local, trial.revision)
}

pub fn stand_trial_begin_confirmation(
    record: Option<&mut Record>,
    s: Option<&Core>,
    ack: Option<&Trial>,
    pending: bool,
    rollback: bool,
    local: i64,
    store: updates::TrialStore,
) -> bool {
    let Some(record) = record else { return false };
    stand_trial_confirmable(s, Some(&record.trial), ack, local)
        && updates::pp_trial_begin_confirmation(
            record,
            pending,
            rollback,
            store.save,
            store.context,
        )
}

pub fn stand_poll_body(
    s: &Core,
    local: i64,
    status: &Status<'_>,
    out: &mut [MaybeUninit<u8>],
) -> usize {
    poll::pp_poll_body(
        poll::Snapshot {
            mac: &s.mac,
            display: &s.display,
            connection: &s.connection,
            report: &s.playback.report(&s.display, local),
            test_seen: s.test_seen,
            local,
        },
        status,
        out,
    )
}

pub fn stand_poll_wait(s: &Core, random: u32) -> i64 {
    connectivity::pp_poll_wait(&s.connection, random)
}
