use crate::connectivity::{self, Connection, Wifi};
use crate::playback::{self, Display, Frame, Playback};
use crate::poll::{self, Status};
use crate::reply::{self, Read, Reply, Storage};
use crate::strings::CStrRef;
use crate::updates::{self, Download, Record, Save, Trial};
use core::ffi::{c_char, c_void};
use core::mem::{MaybeUninit, offset_of};

const RESERVED: usize = 8960 - size_of::<Playback>();

#[repr(C)]
struct Core {
    playback: Playback,
    reserved: [u8; RESERVED],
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

mod download {
    use super::{Download, Stand};
    use core::marker::PhantomData;
    use core::ptr::NonNull;

    // The download mutex grants exclusive access only to Stand.download.
    // The render task can still borrow Stand.core under its own mutex.
    #[repr(transparent)]
    pub(super) struct Locked<'a>(NonNull<Stand>, PhantomData<&'a mut Download>);

    impl Locked<'_> {
        pub(super) fn get(&mut self) -> &mut Download {
            unsafe { &mut (*self.0.as_ptr()).download }
        }
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_download_offer(
    mut stand: download::Locked<'_>,
    boot: Option<CStrRef<'_>>,
    target: Option<CStrRef<'_>>,
    id: u32,
    size: u32,
    local: i64,
) -> bool {
    updates::pp_download_offer(stand.get(), boot, target, id, size, local)
}

#[unsafe(no_mangle)]
extern "C" fn stand_download_expire(mut stand: download::Locked<'_>, local: i64) -> bool {
    updates::pp_download_expire(stand.get(), local)
}

#[unsafe(no_mangle)]
extern "C" fn stand_download_chunk(
    mut stand: download::Locked<'_>,
    id: u32,
    offset: u32,
    size: u32,
    local: i64,
) -> bool {
    updates::pp_download_chunk(stand.get(), id, offset, size, local)
}

#[unsafe(no_mangle)]
extern "C" fn stand_download_cancel(mut stand: download::Locked<'_>, id: u32) {
    updates::pp_download_cancel(stand.get(), id)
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
    boot: Option<CStrRef<'_>>,
    target: Option<CStrRef<'_>>,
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
extern "C" fn stand_apply_reply(
    s: &mut Core,
    storage: &mut Storage,
    message: &Reply<'_>,
    local: i64,
) {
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

#[repr(C)]
struct Startup {
    context: *mut c_void,
    identity: extern "C" fn(*mut c_void, &mut u16) -> bool,
    read: crate::boot::ReadBlob,
    import: extern "C" fn(*mut c_void, &mut [u8; 7]) -> bool,
    number: extern "C" fn() -> u16,
    now: extern "C" fn() -> i64,
}

#[unsafe(no_mangle)]
extern "C" fn stand_startup(
    s: &mut Core,
    level: u8,
    ops: &Startup,
    error: &mut *const c_char,
) -> bool {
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
struct FrameOutput {
    prepare: extern "C" fn() -> i64,
    now: extern "C" fn() -> i64,
    wait_notification: extern "C" fn(u32) -> bool,
    arm: extern "C" fn(u64) -> bool,
    stop: extern "C" fn(),
    transmit: extern "C" fn() -> bool,
    done: extern "C" fn() -> bool,
}

#[unsafe(no_mangle)]
extern "C" fn stand_output_frame(output: &FrameOutput, pending: &mut bool) {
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
    status: &Status<'_>,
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
