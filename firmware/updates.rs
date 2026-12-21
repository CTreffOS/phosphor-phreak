use core::ffi::{CStr, c_char, c_void};

const SECTOR: u32 = 4096;
const SLOT: u32 = 0x1e0000;
const DOWNLOAD_TIMEOUT_US: i64 = 300_000_000;
const TRIAL_TIMEOUT_US: i64 = 120_000_000;
const AUTHORIZATION_US: i64 = 5_000_000;

type Verify = extern "C" fn(*const u8, usize) -> bool;
type Hash = extern "C" fn(*const u8, usize, &mut [u8; 32]) -> bool;

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_verify_firmware(
    image: *const u8,
    size: usize,
    verify: Option<Verify>,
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
    expected: *const c_char,
    sha256: Option<Hash>,
    verify: Option<Verify>,
) -> bool {
    let Some(hash) = sha256 else { return false };
    if expected.is_null() {
        return false;
    }
    let expected = unsafe { CStr::from_ptr(expected) }.to_bytes();
    let mut digest = [0; 32];
    expected.len() == 64
        && unsafe { stand_verify_firmware(image, size, verify) }
        && supports_recovery(unsafe { core::slice::from_raw_parts(image, size) })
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
pub(super) struct Download {
    seen: u32,
    size: u32,
    offset: u32,
    progress_at: i64,
    active: bool,
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn pp_download_offer(
    download: &mut Download,
    boot: *const c_char,
    offered_boot: *const c_char,
    id: u32,
    size: u32,
    local: i64,
) -> bool {
    if boot.is_null()
        || offered_boot.is_null()
        || unsafe { CStr::from_ptr(boot) != CStr::from_ptr(offered_boot) }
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
struct Message {
    id: f64,
    revision: f64,
    size: f64,
    ttl: f64,
    sha256: *const c_char,
    boot: *const c_char,
    previous_boot: *const c_char,
    url: *const c_char,
    mac: *const c_char,
    state: *const c_char,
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

impl Message {
    fn bytes(&self, field: *const c_char) -> &[u8] {
        if field.is_null() {
            &[]
        } else {
            unsafe { CStr::from_ptr(field) }.to_bytes()
        }
    }

    fn trial(&self, mac: [u8; 6], switch: bool) -> Option<Trial> {
        let id = positive(self.id, u32::MAX.into())? as u32;
        let revision = stand_offer_revision(self.revision);
        let hash = self.bytes(self.sha256);
        let previous = self.bytes(if switch {
            self.boot
        } else {
            self.previous_boot
        });
        let boot = if switch {
            &[][..]
        } else {
            self.bytes(self.boot)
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
unsafe extern "C" fn stand_firmware_offer(
    download: &mut Download,
    message: &Message,
    boot: *const c_char,
    local: i64,
    available: bool,
    visible: bool,
) -> Offer {
    let Some(id) = positive(message.id, u32::MAX.into()) else {
        return Offer::Ignored;
    };
    let id = id as u32;
    if message.boot.is_null() || id < download.seen {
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
        && digest(message.bytes(message.sha256))
        && message.bytes(message.url) == b"/stand/v1/firmware/range"
        && stand_offer_revision(message.revision) != 0
        && let Some(size) = positive(message.size, SLOT.into())
        && unsafe { pp_download_offer(download, boot, message.boot, id, size as u32, local) }
    {
        return Offer::Accepted;
    }
    pp_download_cancel(download, id);
    Offer::Refused
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_outcome_ack(
    record: &Record,
    message: &Message,
    boot: *const c_char,
) -> bool {
    let confirmed = match message.bytes(message.state) {
        b"confirmed" => true,
        b"rollback" => false,
        _ => return false,
    };
    let Some(ack) = message.trial(record.trial.mac, false) else {
        return false;
    };
    unsafe {
        stand_trial_outcome_matches(
            Some(&record.trial),
            Some(&ack),
            record.phase,
            confirmed,
            boot,
        )
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_switch_offer(
    message: &Message,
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
unsafe extern "C" fn stand_switch_trial(
    record: &mut Record,
    offer: &Trial,
    held: &Trial,
    running_hash: *const c_char,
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
    let preparation = unsafe {
        stand_trial_prepare(
            Some(record),
            Some(offer),
            running_hash,
            eligible(),
            Some(ops.save),
            core::ptr::null_mut(),
        )
    };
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
    message: &Message,
    mac: &[u8; 6],
    pending: bool,
    rollback: bool,
    ops: &TrialOps,
) -> Mark {
    let Some(ack) = message.trial(*mac, false) else {
        return Mark::Failed;
    };
    if !matches_hex(mac, message.bytes(message.mac)) {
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
unsafe extern "C" fn stand_trial_reconcile(
    record: Option<&mut Record>,
    verified: bool,
    running_hash: *const c_char,
    pending: bool,
    valid: bool,
    rollback_possible: bool,
    boot: *const c_char,
    save: Option<Save>,
    context: *mut c_void,
) -> bool {
    let (Some(record), Some(save)) = (record, save) else {
        return false;
    };
    if running_hash.is_null() || boot.is_null() {
        return false;
    }
    let boot = unsafe { CStr::from_ptr(boot) }.to_bytes();
    if !(1..=16).contains(&boot.len()) {
        return false;
    }
    let hash = unsafe { CStr::from_ptr(running_hash) }.to_bytes();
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
unsafe extern "C" fn stand_trial_rollback_needed(
    record: Option<&Record>,
    verified: bool,
    running_hash: *const c_char,
    rollback_possible: bool,
    fallback_verified: bool,
) -> bool {
    let Some(record) = record else { return false };
    record.phase == ROLLBACK
        && verified
        && rollback_possible
        && fallback_verified
        && !running_hash.is_null()
        && text(&record.trial.sha256) == Some(unsafe { CStr::from_ptr(running_hash) }.to_bytes())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_trial_rollback_reportable(
    record: Option<&Record>,
    verified: bool,
    running_hash: *const c_char,
    pending: bool,
    valid: bool,
    boot: *const c_char,
) -> bool {
    let Some(record) = record else { return false };
    if record.phase != ROLLBACK
        || !verified
        || pending
        || !valid
        || running_hash.is_null()
        || boot.is_null()
    {
        return false;
    }
    let boot = unsafe { CStr::from_ptr(boot) }.to_bytes();
    !boot.is_empty()
        && text(&record.trial.previous_boot).is_some_and(|previous| previous != boot)
        && text(&record.previous_hash) == Some(unsafe { CStr::from_ptr(running_hash) }.to_bytes())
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
unsafe extern "C" fn stand_trial_prepare(
    record: Option<&mut Record>,
    offer: Option<&Trial>,
    previous_hash: *const c_char,
    eligible: bool,
    save: Option<Save>,
    context: *mut c_void,
) -> Preparation {
    let (Some(record), Some(offer), Some(save)) = (record, offer, save) else {
        return Preparation::NotPrepared;
    };
    if record.phase != 0 || !eligible || previous_hash.is_null() {
        return Preparation::NotPrepared;
    }
    let hash = unsafe { CStr::from_ptr(previous_hash) }.to_bytes_with_nul();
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
unsafe extern "C" fn stand_trial_restore_step(
    record: Option<&mut Record>,
    boot: *const c_char,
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
    if boot.is_null() {
        return Restore::Wait;
    }
    let boot = unsafe { CStr::from_ptr(boot) }.to_bytes();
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
unsafe extern "C" fn stand_trial_outcome_matches(
    trial: Option<&Trial>,
    ack: Option<&Trial>,
    phase: u32,
    confirmed: bool,
    boot: *const c_char,
) -> bool {
    let (Some(trial), Some(ack)) = (trial, ack) else {
        return false;
    };
    let expected = if confirmed { CONFIRMED } else { ROLLBACK };
    if phase != expected || boot.is_null() {
        return false;
    }
    let boot = unsafe { CStr::from_ptr(boot) }.to_bytes();
    !boot.is_empty()
        && ack.id == trial.id
        && ack.revision == trial.revision
        && ack.mac == trial.mac
        && text(&trial.sha256).is_some_and(|hash| text(&ack.sha256) == Some(hash))
        && text(&trial.previous_boot)
            .is_some_and(|previous| text(&ack.previous_boot) == Some(previous))
        && text(&ack.boot) == Some(boot)
}
