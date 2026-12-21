use core::ffi::{CStr, c_char, c_void};

const SECTOR: u32 = 4096;
const SLOT: u32 = 0x1e0000;
const DOWNLOAD_TIMEOUT_US: i64 = 300_000_000;
const TRIAL_TIMEOUT_US: i64 = 120_000_000;
const AUTHORIZATION_US: i64 = 5_000_000;

#[repr(C)]
struct Download {
    seen: u32,
    size: u32,
    offset: u32,
    progress_at: i64,
    active: bool,
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_download_offer(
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
extern "C" fn pp_download_expire(download: &mut Download, local: i64) -> bool {
    if !download.active || local.saturating_sub(download.progress_at) < DOWNLOAD_TIMEOUT_US {
        return false;
    }
    download.active = false;
    true
}

#[unsafe(no_mangle)]
extern "C" fn pp_download_chunk(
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
extern "C" fn pp_download_cancel(download: &mut Download, id: u32) {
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
struct Record {
    version: u32,
    phase: u32,
    trial: Trial,
    previous_hash: [u8; 65],
}

const _: () = {
    assert!(size_of::<Trial>() == 128);
    assert!(core::mem::offset_of!(Trial, revision) == 8);
    assert!(size_of::<Record>() == 208);
    assert!(core::mem::offset_of!(Record, previous_hash) == 136);
};

type Save = extern "C" fn(*mut c_void, &Record) -> bool;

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
            && self.sha256[..64]
                .iter()
                .all(|b| matches!(b, b'0'..=b'9' | b'a'..=b'f'))
            && text(&self.previous_boot)
                .is_some_and(|boot| !boot.is_empty() && Some(boot) == text(&other.previous_boot))
    }
}

#[unsafe(no_mangle)]
extern "C" fn pp_trial_switchable(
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
extern "C" fn pp_trial_confirmable(mac: &[u8; 6], trial: &Trial, ack: &Trial, local: i64) -> bool {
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
extern "C" fn stand_trial_record_valid(record: &Record, mac: &[u8; 6]) -> bool {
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
extern "C" fn pp_trial_begin_confirmation(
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
