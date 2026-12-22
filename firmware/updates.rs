use crate::strings::CStrRef;
use core::ffi::{CStr, c_char, c_void};

const SECTOR: u32 = 4096;
const SLOT: u32 = 0x1e0000;
const DOWNLOAD_TIMEOUT_US: i64 = 300_000_000;
const TRIAL_TIMEOUT_US: i64 = 120_000_000;
const AUTHORIZATION_US: i64 = 5_000_000;

type Verify = extern "C" fn(*const u8, usize) -> bool;
type Hash = extern "C" fn(*const u8, usize, &mut [u8; 32]) -> bool;

enum Verification {
    Signed,
    SignedWithRecovery,
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_verify_firmware(
    image: *const u8,
    size: usize,
    verify: Option<Verify>,
) -> bool {
    unsafe { verify_image(image, size, verify, Verification::Signed) }
}

unsafe fn verify_image(
    image: *const u8,
    size: usize,
    verify: Option<Verify>,
    policy: Verification,
) -> bool {
    let Some(verify) = verify else { return false };
    if image.is_null()
        || !(2 * SECTOR as usize..=SLOT as usize).contains(&size)
        || !size.is_multiple_of(SECTOR as usize)
    {
        return false;
    }
    let bytes = unsafe { core::slice::from_raw_parts(image, size) };
    let signature = &bytes[size - SECTOR as usize..];
    bytes[0] == 0xe9
        && bytes[12..14] == [5, 0]
        && bytes[23] == 1
        && bytes[32..36] == [0x32, 0x54, 0xcd, 0xab]
        && bytes[80..].starts_with(b"phosphor_phreak\0")
        && signature.starts_with(b"\xe7\x02\0\0")
        && signature[1200..1216].iter().all(|&b| b == 0)
        && signature[1216..].iter().all(|&b| b == 0xff)
        && verify(image, size)
        && match policy {
            Verification::Signed => true,
            Verification::SignedWithRecovery => supports_recovery(bytes),
        }
}

fn supports_recovery(image: &[u8]) -> bool {
    const MARKER: &[u8] = b"PP-RECOVERY-PROTOCOL-4";
    if !(1..=16).contains(&image[1]) {
        return false;
    }
    let mut segments = &image[24..image.len() - SECTOR as usize];
    let mut found = false;
    for index in 0..image[1] {
        let Some((header, data)) = segments.split_first_chunk::<8>() else {
            return false;
        };
        let len = u32::from_le_bytes(*header.last_chunk().unwrap()) as usize;
        if !len.is_multiple_of(4) || (index == 0 && len < 256) {
            return false;
        }
        let Some((segment, rest)) = data.split_at_checked(len) else {
            return false;
        };
        found = found || segment.windows(MARKER.len()).any(|window| window == MARKER);
        segments = rest;
    }
    found
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_verify_download(
    image: *const u8,
    size: usize,
    expected: Option<CStrRef<'_>>,
    sha256: Option<Hash>,
    verify: Option<Verify>,
) -> bool {
    let Some(hash) = sha256 else { return false };
    let Some(expected) = expected.map(CStrRef::bytes) else {
        return false;
    };
    let mut digest = [0; 32];
    expected.len() == 64
        && unsafe { verify_image(image, size, verify, Verification::SignedWithRecovery) }
        && hash(image, size, &mut digest)
        && matches_hex(&digest, expected)
}

fn matches_hex(bytes: &[u8], encoded: &[u8]) -> bool {
    let hex = b"0123456789abcdef";
    encoded.len() == 2 * bytes.len()
        && bytes
            .iter()
            .zip(encoded.as_chunks::<2>().0)
            .all(|(&b, pair)| *pair == [hex[(b >> 4) as usize], hex[(b & 15) as usize]])
}

#[repr(C)]
#[derive(Default)]
pub(super) struct Download {
    seen: u32,
    size: u32,
    offset: u32,
    progress_at: i64,
    active: bool,
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_download_offer(
    download: &mut Download,
    boot: Option<CStrRef<'_>>,
    offered_boot: Option<CStrRef<'_>>,
    id: u32,
    size: u32,
    local: i64,
) -> bool {
    if !crate::boot::same_boot(boot, offered_boot)
        || id <= download.seen
        || !(2 * SECTOR..=SLOT).contains(&size)
        || !size.is_multiple_of(SECTOR)
    {
        return false;
    }
    *download = Download {
        seen: id,
        size,
        offset: 0,
        progress_at: local,
        active: true,
    };
    true
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_download_expire(download: &mut Download, local: i64) -> bool {
    if !download.active || local.saturating_sub(download.progress_at) < DOWNLOAD_TIMEOUT_US {
        return false;
    }
    download.active = false;
    true
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_download_chunk(
    download: &mut Download,
    id: u32,
    offset: u32,
    size: u32,
    local: i64,
) -> bool {
    if pp_download_expire(download, local)
        || !download.active
        || id != download.seen
        || local < download.progress_at
        || size == 0
        || offset != download.offset
        || size > download.size.saturating_sub(offset)
    {
        return false;
    }
    download.offset += size;
    download.progress_at = local;
    true
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_download_cancel(download: &mut Download, id: u32) {
    if id >= download.seen {
        download.seen = id;
        download.active = false;
    }
}

#[repr(C)]
struct Transfer {
    held: u32,
    offset: u32,
    length: u32,
    counter: u32,
    retry_ms: u32,
}

#[repr(C)]
struct SlotOps {
    open: extern "C" fn() -> bool,
    abort: extern "C" fn(),
    write: extern "C" fn(*const u8, u32) -> bool,
    now: extern "C" fn() -> i64,
}

#[repr(C)]
struct DownloadStatus {
    error: *const c_char,
    verified: bool,
}

impl DownloadStatus {
    fn fail(&mut self, download: &mut Download, error: &'static CStr) {
        download.active = false;
        self.error = error.as_ptr();
        self.verified = false;
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_next_range(
    d: &mut Download,
    task: &mut Transfer,
    status: &mut DownloadStatus,
    checked: u32,
    visible: bool,
    capacity: u32,
    ops: &SlotOps,
) -> bool {
    if d.active && checked != d.seen {
        return false;
    }
    if d.active && !visible {
        status.fail(d, c"Show is no longer visible");
    } else if pp_download_expire(d, (ops.now)()) {
        status.fail(d, c"Download timed out");
    }
    if task.held != 0 && (!d.active || task.held != d.seen) {
        (ops.abort)();
        task.held = 0;
    }
    if !d.active {
        return false;
    }
    if task.held == 0 {
        if !(ops.open)() {
            status.fail(d, c"Cannot open inactive slot");
            return false;
        }
        task.held = d.seen;
        task.counter = 0;
    }
    task.offset = d.offset;
    task.length = crate::http::stand_range_length(d.offset, d.size, capacity, &mut task.counter);
    task.length != 0
}

#[unsafe(no_mangle)]
extern "C" fn stand_write_range(
    d: &mut Download,
    task: &mut Transfer,
    status: &mut DownloadStatus,
    visible: bool,
    response: &crate::http::Response,
    code: i32,
    ops: &SlotOps,
) -> bool {
    task.retry_ms = 0;
    if !d.active || d.seen != task.held || d.offset != task.offset {
        return false;
    }
    if !visible {
        status.fail(d, c"Show is no longer visible");
        return false;
    }
    task.retry_ms = crate::http::stand_range_retry_ms(response, code, task.length as usize);
    if task.retry_ms != 0 {
        return false;
    }
    if pp_download_expire(d, (ops.now)()) {
        status.fail(d, c"Download timed out");
        return false;
    }
    if !(ops.write)(response.bytes, task.length)
        || !pp_download_chunk(d, task.held, task.offset, task.length, (ops.now)())
    {
        status.fail(d, c"Flash write failed or download timed out");
        return false;
    }
    d.offset == d.size
}

#[unsafe(no_mangle)]
extern "C" fn stand_finish_range(
    d: &mut Download,
    task: &mut Transfer,
    status: &mut DownloadStatus,
    valid: bool,
) {
    let id = core::mem::take(&mut task.held);
    if d.active && d.seen == id && d.offset == d.size {
        d.active = false;
        status.verified = valid;
        status.error = if valid {
            core::ptr::null()
        } else {
            c"Image verification failed".as_ptr()
        };
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_expired(local: i64) -> bool {
    local >= TRIAL_TIMEOUT_US
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_authorization_valid(ttl: i64, request_start: i64, local: i64) -> bool {
    (1..=AUTHORIZATION_US).contains(&ttl)
        && request_start >= 0
        && local >= request_start
        && local - request_start < ttl
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_restart_authorized(
    switched: bool,
    target_selected: bool,
    ttl: i64,
    request_start: i64,
    local: i64,
) -> bool {
    switched && target_selected && stand_trial_authorization_valid(ttl, request_start, local)
}

const PREPARED: u32 = 1;
const PROOF: u32 = 2;
const CONFIRMING: u32 = 3;
const CONFIRMED: u32 = 4;
const ROLLBACK: u32 = 5;
const MARKING: u32 = 6;
const RESTORING: u32 = 7;

#[repr(C)]
#[derive(Clone, Copy)]
pub(super) struct Trial {
    pub id: u32,
    pub revision: u64,
    pub mac: [u8; 6],
    pub previous_boot: [u8; 17],
    pub boot: [u8; 17],
    pub sha256: [u8; 65],
}

#[repr(C)]
#[derive(Clone, Copy)]
pub(super) struct Record {
    version: u32,
    phase: u32,
    pub trial: Trial,
    previous_hash: [u8; 65],
}

const _: () = {
    assert!(size_of::<Trial>() == 128);
    assert!(core::mem::offset_of!(Trial, revision) == 8);
    assert!(size_of::<Record>() == 208);
    assert!(core::mem::offset_of!(Record, previous_hash) == 136);
};

pub(super) type Save = extern "C" fn(*mut c_void, &Record) -> bool;

#[repr(C)]
struct Message<'a> {
    id: f64,
    revision: f64,
    size: f64,
    ttl: f64,
    sha256: Option<CStrRef<'a>>,
    boot: Option<CStrRef<'a>>,
    previous_boot: Option<CStrRef<'a>>,
    url: Option<CStrRef<'a>>,
    mac: Option<CStrRef<'a>>,
    state: Option<CStrRef<'a>>,
    withdrawal: bool,
}

fn positive(value: f64, max: u64) -> Option<u64> {
    (value >= 1.0 && value <= max as f64 && value as u64 as f64 == value).then_some(value as u64)
}

#[unsafe(no_mangle)]
extern "C" fn stand_offer_revision(revision: f64) -> u64 {
    positive(revision, (1 << 53) - 1).unwrap_or(0)
}

fn digest(bytes: &[u8]) -> bool {
    bytes.len() == 64 && bytes.iter().all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
}

impl Message<'_> {
    fn trial(&self, mac: [u8; 6], switch: bool) -> Option<Trial> {
        let id = positive(self.id, u32::MAX.into())? as u32;
        let revision = stand_offer_revision(self.revision);
        let hash = self.sha256?.bytes();
        let (previous, boot) = if switch {
            (self.boot?.bytes(), &[][..])
        } else {
            (self.previous_boot?.bytes(), self.boot?.bytes())
        };
        if revision == 0
            || !digest(hash)
            || !(1..=16).contains(&previous.len())
            || (!switch && !(1..=16).contains(&boot.len()))
        {
            return None;
        }
        let mut trial = Trial {
            id,
            revision,
            mac,
            previous_boot: [0; 17],
            boot: [0; 17],
            sha256: [0; 65],
        };
        trial.previous_boot[..previous.len()].copy_from_slice(previous);
        trial.boot[..boot.len()].copy_from_slice(boot);
        trial.sha256[..64].copy_from_slice(hash);
        Some(trial)
    }
}

#[repr(i32)]
#[derive(Debug, PartialEq)]
enum Offer {
    Ignored,
    Accepted,
    Refused,
}

#[unsafe(no_mangle)]
extern "C" fn stand_firmware_offer(
    download: &mut Download,
    message: &Message<'_>,
    boot: Option<CStrRef<'_>>,
    local: i64,
    available: bool,
    visible: bool,
) -> Offer {
    let Some(id) = positive(message.id, u32::MAX.into()) else {
        return Offer::Ignored;
    };
    let id = id as u32;
    if message.boot.is_none() || id < download.seen {
        return Offer::Ignored;
    }
    if message.withdrawal {
        pp_download_cancel(download, id);
        return Offer::Ignored;
    }
    if id == download.seen {
        return Offer::Ignored;
    }
    if available
        && visible
        && message.sha256.is_some_and(|hash| digest(hash.bytes()))
        && message.url.map(CStrRef::bytes) == Some(b"/stand/v1/firmware/range")
        && stand_offer_revision(message.revision) != 0
        && let Some(size) = positive(message.size, SLOT.into())
        && pp_download_offer(download, boot, message.boot, id, size as u32, local)
    {
        return Offer::Accepted;
    }
    pp_download_cancel(download, id);
    Offer::Refused
}

#[unsafe(no_mangle)]
extern "C" fn stand_outcome_ack(
    record: &Record,
    message: &Message<'_>,
    boot: Option<CStrRef<'_>>,
) -> bool {
    let confirmed = match message.state.map(CStrRef::bytes) {
        Some(b"confirmed") => true,
        Some(b"rollback") => false,
        _ => return false,
    };
    let Some(ack) = message.trial(record.trial.mac, false) else {
        return false;
    };
    stand_trial_outcome_matches(
        Some(&record.trial),
        Some(&ack),
        record.phase,
        confirmed,
        boot,
    )
}

#[unsafe(no_mangle)]
extern "C" fn stand_switch_offer(
    message: &Message<'_>,
    mac: &[u8; 6],
    start: i64,
    local: i64,
    out: &mut core::mem::MaybeUninit<Trial>,
) -> i64 {
    let ttl = positive(message.ttl, AUTHORIZATION_US as u64).unwrap_or(0) as i64;
    if stand_trial_authorization_valid(ttl, start, local)
        && let Some(offer) = message.trial(*mac, true)
    {
        out.write(offer);
        return ttl;
    }
    0
}

#[repr(C)]
struct TrialOps {
    now: extern "C" fn() -> i64,
    visible: extern "C" fn(i64, u64) -> bool,
    fallback: extern "C" fn() -> bool,
    select: extern "C" fn(*const c_void) -> bool,
    mark: extern "C" fn() -> bool,
    save: Save,
}

#[repr(i32)]
#[derive(Debug, PartialEq)]
enum Switch {
    Skip,
    Restore,
    Restart,
}

#[unsafe(no_mangle)]
extern "C" fn stand_switch_trial(
    record: &mut Record,
    offer: &Trial,
    held: &Trial,
    running_hash: Option<CStrRef<'_>>,
    verified_slot: *const c_void,
    ttl: i64,
    start: i64,
    ops: &TrialOps,
) -> Switch {
    let eligible = || {
        let fallback = (ops.fallback)();
        let local = (ops.now)();
        stand_trial_authorization_valid(ttl, start, local)
            && pp_trial_switchable(
                &held.mac,
                offer,
                held,
                !verified_slot.is_null(),
                fallback,
                local,
            )
            && (ops.visible)(local, offer.revision)
    };
    let preparation = stand_trial_prepare(
        Some(record),
        Some(offer),
        running_hash,
        eligible(),
        Some(ops.save),
        core::ptr::null_mut(),
    );
    match preparation {
        Preparation::NotPrepared => Switch::Skip,
        Preparation::Saved
            if eligible()
                && (ops.select)(verified_slot)
                && stand_trial_authorization_valid(ttl, start, (ops.now)()) =>
        {
            Switch::Restart
        }
        _ => Switch::Restore,
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_confirm_trial(
    record: &mut Record,
    message: &Message<'_>,
    mac: &[u8; 6],
    pending: bool,
    rollback: bool,
    ops: &TrialOps,
) -> Mark {
    let Some(ack) = message.trial(*mac, false) else {
        return Mark::Failed;
    };
    if !message
        .mac
        .is_some_and(|value| matches_hex(mac, value.bytes()))
    {
        return Mark::Failed;
    }
    let confirmable = |trial: &Trial| {
        let local = (ops.now)();
        pp_trial_confirmable(mac, trial, &ack, local) && (ops.visible)(local, trial.revision)
    };
    let context = core::ptr::null_mut();
    if !confirmable(&record.trial)
        || !pp_trial_begin_confirmation(record, pending, rollback, Some(ops.save), context)
    {
        return Mark::Failed;
    }
    let marked = confirmable(&record.trial) && (ops.mark)();
    stand_trial_finish_confirmation(Some(record), marked, (ops.now)(), Some(ops.save), context)
}

fn text(field: &[u8]) -> Option<&[u8]> {
    CStr::from_bytes_until_nul(field).ok().map(CStr::to_bytes)
}

impl Trial {
    fn matches(&self, other: &Self) -> bool {
        self.id == other.id
            && self.revision == other.revision
            && self.mac == other.mac
            && self.sha256 == other.sha256
            && self.sha256[64] == 0
            && digest(&self.sha256[..64])
            && text(&self.previous_boot)
                .is_some_and(|boot| !boot.is_empty() && Some(boot) == text(&other.previous_boot))
    }
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_trial_switchable(
    mac: &[u8; 6],
    offer: &Trial,
    held: &Trial,
    verified: bool,
    fallback: bool,
    local: i64,
) -> bool {
    verified
        && fallback
        && local >= 0
        && offer.id != 0
        && offer.revision != 0
        && mac == &offer.mac
        && offer.matches(held)
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_trial_confirmable(
    mac: &[u8; 6],
    trial: &Trial,
    ack: &Trial,
    local: i64,
) -> bool {
    (0..TRIAL_TIMEOUT_US).contains(&local)
        && trial.id != 0
        && trial.revision != 0
        && mac == &trial.mac
        && trial.matches(ack)
        && text(&trial.boot).is_some_and(|boot| {
            !boot.is_empty()
                && Some(boot) != text(&trial.previous_boot)
                && Some(boot) == text(&ack.boot)
        })
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn stand_trial_record_valid(record: &Record, mac: &[u8; 6]) -> bool {
    let trial = &record.trial;
    record.version == 1
        && (PREPARED..=RESTORING).contains(&record.phase)
        && trial.id != 0
        && trial.revision != 0
        && &trial.mac == mac
        && trial.previous_boot[0] != 0
        && trial.previous_boot.contains(&0)
        && trial.boot.contains(&0)
        && trial.sha256[64] == 0
        && record.previous_hash[64] == 0
}

impl Record {
    fn transition(
        &mut self,
        phase: u32,
        boot: Option<&[u8]>,
        save: Save,
        context: *mut c_void,
    ) -> bool {
        let mut candidate = *self;
        candidate.phase = phase;
        if let Some(boot) = boot {
            candidate.trial.boot[..boot.len()].copy_from_slice(boot);
            candidate.trial.boot[boot.len()] = 0;
        }
        if !save(context, &candidate) {
            return false;
        }
        *self = candidate;
        true
    }

    fn awaiting_confirmation(&self) -> bool {
        matches!(self.phase, PROOF | CONFIRMING | MARKING)
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_recover(
    phase: u32,
    verified: bool,
    previous: bool,
    target: bool,
    pending: bool,
    valid: bool,
    rollback_possible: bool,
    new_boot: bool,
) -> u32 {
    if !verified {
        return phase;
    }
    match phase {
        PREPARED | PROOF | CONFIRMING | MARKING if previous && !pending && valid && new_boot => {
            ROLLBACK
        }
        PREPARED if target && pending && rollback_possible && new_boot => PROOF,
        CONFIRMING if target && !pending && valid => CONFIRMED,
        _ => phase,
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_reconcile(
    record: Option<&mut Record>,
    verified: bool,
    running_hash: Option<CStrRef<'_>>,
    pending: bool,
    valid: bool,
    rollback_possible: bool,
    boot: Option<CStrRef<'_>>,
    save: Option<Save>,
    context: *mut c_void,
) -> bool {
    let (Some(record), Some(save)) = (record, save) else {
        return false;
    };
    let (Some(hash), Some(boot)) = (running_hash.map(CStrRef::bytes), boot.map(CStrRef::bytes))
    else {
        return false;
    };
    if !(1..=16).contains(&boot.len()) {
        return false;
    }
    let previous = text(&record.previous_hash) == Some(hash);
    let target = text(&record.trial.sha256) == Some(hash);
    let Some(previous_boot) = text(&record.trial.previous_boot) else {
        return false;
    };
    let phase = if record.phase == MARKING && verified && target && !pending && valid {
        if text(&record.trial.boot) == Some(boot) {
            CONFIRMED
        } else {
            ROLLBACK
        }
    } else {
        stand_trial_recover(
            record.phase,
            verified,
            previous,
            target,
            pending,
            valid,
            rollback_possible,
            previous_boot != boot,
        )
    };
    phase == record.phase
        || record.transition(phase, (phase == PROOF).then_some(boot), save, context)
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_rollback_needed(
    record: Option<&Record>,
    verified: bool,
    running_hash: Option<CStrRef<'_>>,
    rollback_possible: bool,
    fallback_verified: bool,
) -> bool {
    let Some(record) = record else { return false };
    record.phase == ROLLBACK
        && verified
        && rollback_possible
        && fallback_verified
        && running_hash.is_some_and(|hash| text(&record.trial.sha256) == Some(hash.bytes()))
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_rollback_reportable(
    record: Option<&Record>,
    verified: bool,
    running_hash: Option<CStrRef<'_>>,
    pending: bool,
    valid: bool,
    boot: Option<CStrRef<'_>>,
) -> bool {
    let Some(record) = record else { return false };
    if record.phase != ROLLBACK || !verified || pending || !valid {
        return false;
    }
    let Some(boot) = boot.map(CStrRef::bytes) else {
        return false;
    };
    !boot.is_empty()
        && text(&record.trial.previous_boot).is_some_and(|previous| previous != boot)
        && running_hash.is_some_and(|hash| text(&record.previous_hash) == Some(hash.bytes()))
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_timeout(
    record: Option<&mut Record>,
    pending: bool,
    local: i64,
    save: Option<Save>,
    context: *mut c_void,
) -> bool {
    if !pending || !stand_trial_expired(local) {
        return false;
    }
    if let (Some(record), Some(save)) = (record, save)
        && record.awaiting_confirmation()
    {
        record.transition(ROLLBACK, None, save, context);
    }
    true
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_trial_begin_confirmation(
    record: &mut Record,
    pending: bool,
    rollback_possible: bool,
    save: Option<Save>,
    context: *mut c_void,
) -> bool {
    let Some(save) = save else { return false };
    pending
        && rollback_possible
        && record.awaiting_confirmation()
        && (record.phase == MARKING || record.transition(MARKING, None, save, context))
}

#[repr(i32)]
enum Mark {
    Failed,
    Confirmed,
    Rollback,
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_finish_confirmation(
    record: Option<&mut Record>,
    marked: bool,
    local: i64,
    save: Option<Save>,
    context: *mut c_void,
) -> Mark {
    let (Some(record), Some(save)) = (record, save) else {
        return Mark::Failed;
    };
    if record.phase != MARKING || !marked {
        return Mark::Failed;
    }
    if stand_trial_expired(local) {
        record.transition(ROLLBACK, None, save, context);
        Mark::Rollback
    } else {
        record.transition(CONFIRMED, None, save, context);
        Mark::Confirmed
    }
}

#[repr(i32)]
enum Preparation {
    NotPrepared,
    Unsaved,
    Saved,
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_prepare(
    record: Option<&mut Record>,
    offer: Option<&Trial>,
    previous_hash: Option<CStrRef<'_>>,
    eligible: bool,
    save: Option<Save>,
    context: *mut c_void,
) -> Preparation {
    let (Some(record), Some(offer), Some(save)) = (record, offer, save) else {
        return Preparation::NotPrepared;
    };
    if record.phase != 0 || !eligible {
        return Preparation::NotPrepared;
    }
    let Some(hash) = previous_hash else {
        return Preparation::NotPrepared;
    };
    let hash = hash.get().to_bytes_with_nul();
    let Ok(hash) = hash.try_into() else {
        return Preparation::NotPrepared;
    };
    *record = Record {
        version: 1,
        phase: PREPARED,
        trial: *offer,
        previous_hash: hash,
    };
    if save(context, record) {
        Preparation::Saved
    } else {
        Preparation::Unsaved
    }
}

#[repr(i32)]
enum Restore {
    Wait,
    Select,
    Mark,
    Clear,
    RescuePrevious,
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_restore_step(
    record: Option<&mut Record>,
    boot: Option<CStrRef<'_>>,
    running_previous_verified: bool,
    running_target_verified: bool,
    previous_slot_verified: bool,
    selected_running: bool,
    marked_this_boot: bool,
    save: Option<Save>,
    context: *mut c_void,
    selected_valid: bool,
) -> Restore {
    let (Some(record), Some(save)) = (record, save) else {
        return Restore::Wait;
    };
    let Some(boot) = boot.map(CStrRef::bytes) else {
        return Restore::Wait;
    };
    if boot.is_empty() {
        return Restore::Wait;
    }
    if record.phase == RESTORING && running_target_verified && previous_slot_verified {
        return Restore::RescuePrevious;
    }
    if !running_previous_verified {
        return Restore::Wait;
    }
    if record.phase == PREPARED {
        record.transition(RESTORING, None, save, context);
    }
    if record.phase != RESTORING {
        return Restore::Wait;
    }
    if !selected_running {
        return Restore::Select;
    }
    if !marked_this_boot || !selected_valid {
        return Restore::Mark;
    }
    if text(&record.trial.previous_boot) == Some(boot) {
        return Restore::Clear;
    }
    record.transition(ROLLBACK, None, save, context);
    Restore::Wait
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_outcome_matches(
    trial: Option<&Trial>,
    ack: Option<&Trial>,
    phase: u32,
    confirmed: bool,
    boot: Option<CStrRef<'_>>,
) -> bool {
    let (Some(trial), Some(ack)) = (trial, ack) else {
        return false;
    };
    let expected = if confirmed { CONFIRMED } else { ROLLBACK };
    if phase != expected {
        return false;
    }
    let Some(boot) = boot.map(CStrRef::bytes) else {
        return false;
    };
    !boot.is_empty()
        && ack.id == trial.id
        && ack.revision == trial.revision
        && ack.mac == trial.mac
        && text(&trial.sha256).is_some_and(|hash| text(&ack.sha256) == Some(hash))
        && text(&trial.previous_boot)
            .is_some_and(|previous| text(&ack.previous_boot) == Some(previous))
        && text(&ack.boot) == Some(boot)
}
