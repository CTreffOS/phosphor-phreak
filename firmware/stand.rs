use crate::connectivity::{self, Connection, Wifi};
use crate::playback::{self, Display, Frame, Playback};
use crate::poll::{self, Status};
use crate::reply::{self, Read, Reply, Storage};
use crate::updates::{self, Download, Record, Save, Trial};
use core::ffi::{c_char, c_void};
use core::mem::{MaybeUninit, offset_of};

#[repr(C)]
struct Core {
    playback: Playback,
    reserved: [u8; 8960 - size_of::<Playback>()],
    display: Display,
    connection: Connection,
    mac: [u8; 6],
    test_seen: u32,
}

#[repr(C)]
struct Stand {
    core: Core,
    download: Download,
}

const _: () = {
    assert!(offset_of!(Core, display) == 8960);
    assert!(offset_of!(Core, connection) == 8984);
    assert!(offset_of!(Stand, download) == 9016);
    assert!(size_of::<Stand>() == 9048);
};

#[unsafe(no_mangle)]
extern "C" fn stand_size() -> usize {
    size_of::<Stand>()
}

#[unsafe(no_mangle)]
extern "C" fn stand_wifi_size() -> usize {
    size_of::<Wifi>()
}

#[unsafe(no_mangle)]
extern "C" fn stand_storage_size() -> usize {
    size_of::<Storage>()
}

#[unsafe(no_mangle)]
extern "C" fn stand_init(out: &mut MaybeUninit<Stand>, mac: &[u8; 6]) {
    let ptr = out.as_mut_ptr();
    unsafe { ptr.write_bytes(0, 1) };
    let core = unsafe { &mut (*ptr).core };
    core.mac = *mac;
    core.display.level = 25;
    core.display.number_from = i64::MIN / 2;
    core.display.identify_from = i64::MIN / 2;
    core.playback.initialize(mac);
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_download_offer(
    stand: *mut Stand,
    boot: *const c_char,
    target: *const c_char,
    id: u32,
    size: u32,
    local: i64,
) -> bool {
    unsafe { updates::pp_download_offer(&mut (*stand).download, boot, target, id, size, local) }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_download_expire(stand: *mut Stand, local: i64) -> bool {
    updates::pp_download_expire(unsafe { &mut (*stand).download }, local)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_download_chunk(
    stand: *mut Stand,
    id: u32,
    offset: u32,
    size: u32,
    local: i64,
) -> bool {
    updates::pp_download_chunk(unsafe { &mut (*stand).download }, id, offset, size, local)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_download_cancel(stand: *mut Stand, id: u32) {
    updates::pp_download_cancel(unsafe { &mut (*stand).download }, id)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_release(
    s: &mut Core,
    image: *const u8,
    size: usize,
    start: i64,
    local: i64,
) -> bool {
    unsafe { playback::pp_release(&mut s.playback, image, size, start, local) }
}

#[unsafe(no_mangle)]
extern "C" fn stand_stop(s: &mut Core) {
    playback::pp_stop(&mut s.playback);
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_device_test(
    s: &mut Core,
    boot: *const c_char,
    target: *const c_char,
    id: u32,
    image: *const u8,
    size: usize,
    ttl: i64,
    t1: i64,
    local: i64,
) {
    unsafe {
        reply::pp_offer_test(
            &mut s.playback,
            &mut s.test_seen,
            boot,
            target,
            id,
            image,
            size,
            ttl,
            t1,
            local,
        )
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_restore(s: &mut Core, storage: &mut Storage, read: Read, local: i64) {
    storage.level = s.display.level;
    reply::pp_restore(&mut s.playback, storage, read, local);
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_apply_reply(
    s: &mut Core,
    storage: &mut Storage,
    message: &Reply,
    local: i64,
) {
    unsafe {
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
}

#[unsafe(no_mangle)]
extern "C" fn stand_time_sample(
    s: &mut Core,
    t1: i64,
    t2: i64,
    t3: i64,
    t4: i64,
    new_connection: bool,
) {
    if !new_connection {
        playback::pp_time_sample(&mut s.playback, t1, t2, t3, t4);
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_manager_time(s: &Core, local: i64) -> i64 {
    playback::pp_manager_time(&s.playback, local)
}

#[unsafe(no_mangle)]
extern "C" fn stand_next_frame(s: &Core, local: i64) -> i64 {
    playback::pp_next_frame(&s.playback, local)
}

#[unsafe(no_mangle)]
extern "C" fn stand_boot_identity(
    s: &mut Core,
    provisioned: u16,
    has_key: bool,
    stored: u16,
    local: i64,
) {
    connectivity::pp_boot_identity(
        &mut s.connection,
        &mut s.display,
        provisioned,
        has_key,
        stored,
        local,
    );
}

#[unsafe(no_mangle)]
extern "C" fn stand_network(s: &mut Core, network: u32) {
    connectivity::pp_network(&mut s.connection, network);
}

#[unsafe(no_mangle)]
extern "C" fn stand_addresses(s: &mut Core, ipv4: bool, ipv6_global: bool, dns: u32) {
    s.connection.ipv4 = ipv4;
    s.connection.ipv6_global = ipv6_global;
    s.connection.dns = dns;
}

#[unsafe(no_mangle)]
extern "C" fn stand_poll_failed(s: &mut Core, refused: bool) {
    connectivity::pp_poll_failed(&mut s.connection, refused);
}

#[unsafe(no_mangle)]
extern "C" fn stand_poll_answer(s: &mut Core, number: u16, identify: u32, local: i64) -> bool {
    connectivity::pp_poll_answer(&mut s.connection, &mut s.display, number, identify, local)
}

#[unsafe(no_mangle)]
extern "C" fn stand_identify(s: &mut Core, local: i64) {
    s.display.identify_from = local;
}

#[unsafe(no_mangle)]
extern "C" fn stand_hotspot(s: &mut Core) {
    stand_stop(s);
    s.display.hotspot = true;
}

#[unsafe(no_mangle)]
extern "C" fn stand_set_level(s: &mut Core, percent: u8) {
    if percent <= 100 {
        s.display.level = percent;
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_frame(s: &Core, local: i64, out: &mut MaybeUninit<Frame>) {
    playback::pp_frame(&s.playback, &s.display, local, &s.connection, out);
}

#[repr(C)]
struct PollFields {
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

#[unsafe(no_mangle)]
extern "C" fn stand_poll_fields(s: &Core, local: i64, out: &mut MaybeUninit<PollFields>) {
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

#[unsafe(no_mangle)]
extern "C" fn stand_can_download(s: &Core, local: i64, revision: u64) -> bool {
    playback::pp_can_download(&s.playback, &s.display, local, revision)
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_switchable(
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

#[unsafe(no_mangle)]
extern "C" fn stand_trial_confirmable(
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

#[unsafe(no_mangle)]
extern "C" fn stand_trial_begin_confirmation(
    record: Option<&mut Record>,
    s: Option<&Core>,
    ack: Option<&Trial>,
    pending: bool,
    rollback: bool,
    local: i64,
    save: Option<Save>,
    context: *mut c_void,
) -> bool {
    let Some(record) = record else { return false };
    stand_trial_confirmable(s, Some(&record.trial), ack, local)
        && updates::pp_trial_begin_confirmation(record, pending, rollback, save, context)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_poll_body(
    s: &Core,
    local: i64,
    status: &Status,
    out: *mut MaybeUninit<u8>,
    cap: usize,
) -> usize {
    unsafe {
        poll::pp_poll_body(
            &s.mac,
            &s.display,
            &s.connection,
            &s.playback.report(&s.display, local),
            s.test_seen,
            local,
            status,
            out,
            cap,
        )
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_poll_wait(s: &Core, random: u32) -> i64 {
    connectivity::pp_poll_wait(&s.connection, random)
}
