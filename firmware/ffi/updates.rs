use crate::{engine, input, strings::CStrRef};
use core::ffi::c_void;
use engine::stand::Stand;
use engine::updates::{
    self, Download, DownloadStatus, Hash, Mark, Offer, Preparation, Record, Restore, Save, SlotOps,
    Switch, Transfer, Trial, TrialOps, Verify,
};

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

impl<'a> Message<'a> {
    fn borrow(&self) -> updates::Message<'a> {
        updates::Message {
            id: self.id,
            revision: self.revision,
            size: self.size,
            ttl: self.ttl,
            sha256: self.sha256.map(CStrRef::get),
            boot: self.boot.map(CStrRef::get),
            previous_boot: self.previous_boot.map(CStrRef::get),
            url: self.url.map(CStrRef::get),
            mac: self.mac.map(CStrRef::get),
            state: self.state.map(CStrRef::get),
            withdrawal: self.withdrawal,
        }
    }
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
    updates::pp_download_offer(
        stand.get(),
        boot.map(CStrRef::get),
        target.map(CStrRef::get),
        id,
        size,
        local,
    )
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

export! { updates;
    fn pp_download_expire(download: &mut Download, local: i64) -> bool;
    fn pp_download_chunk(
        download: &mut Download,
        id: u32,
        offset: u32,
        size: u32,
        local: i64,
    ) -> bool;
    fn pp_download_cancel(download: &mut Download, id: u32);
    fn stand_next_range(
        d: &mut Download,
        task: &mut Transfer,
        status: &mut DownloadStatus,
        checked: u32,
        visible: bool,
        capacity: u32,
        ops: &SlotOps,
    ) -> bool;
    fn stand_write_range(
        d: &mut Download,
        task: &mut Transfer,
        status: &mut DownloadStatus,
        visible: bool,
        response: &engine::http::Response,
        code: i32,
        ops: &SlotOps,
    ) -> bool;
    fn stand_finish_range(
        d: &mut Download,
        task: &mut Transfer,
        status: &mut DownloadStatus,
        valid: bool,
    );
    fn stand_trial_expired(local: i64) -> bool;
    fn stand_trial_authorization_valid(ttl: i64, request_start: i64, local: i64) -> bool;
    fn stand_trial_restart_authorized(
        switched: bool,
        target_selected: bool,
        ttl: i64,
        request_start: i64,
        local: i64,
    ) -> bool;
    fn stand_offer_revision(revision: f64) -> u64;
    fn pp_trial_switchable(
        mac: &[u8; 6],
        offer: &Trial,
        held: &Trial,
        verified: bool,
        fallback: bool,
        local: i64,
    ) -> bool;
    fn pp_trial_confirmable(
        mac: &[u8; 6],
        trial: &Trial,
        ack: &Trial,
        local: i64,
    ) -> bool;
    fn stand_trial_record_valid(record: &Record, mac: &[u8; 6]) -> bool;
    fn stand_trial_timeout(
        record: Option<&mut Record>,
        pending: bool,
        local: i64,
        save: Option<Save>,
        context: *mut c_void,
    ) -> bool;
    fn pp_trial_begin_confirmation(
        record: &mut Record,
        pending: bool,
        rollback_possible: bool,
        save: Option<Save>,
        context: *mut c_void,
    ) -> bool;
    fn stand_trial_finish_confirmation(
        record: Option<&mut Record>,
        marked: bool,
        local: i64,
        save: Option<Save>,
        context: *mut c_void,
    ) -> Mark;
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
    updates::stand_trial_recover(
        phase,
        &updates::RunningSlot {
            verified,
            pending,
            valid,
            rollback_possible,
        },
        previous,
        target,
        new_boot,
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_verify_firmware(
    image: *const u8,
    size: usize,
    verify: Option<Verify>,
) -> bool {
    updates::stand_verify_firmware(
        unsafe { input(image, size, updates::SLOT as usize) }.unwrap_or_default(),
        verify,
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_verify_download(
    image: *const u8,
    size: usize,
    expected: Option<CStrRef<'_>>,
    sha256: Option<Hash>,
    verify: Option<Verify>,
) -> bool {
    updates::stand_verify_download(
        unsafe { input(image, size, updates::SLOT as usize) }.unwrap_or_default(),
        expected.map(CStrRef::get),
        sha256,
        verify,
    )
}

#[unsafe(no_mangle)]
extern "C" fn pp_download_offer(
    download: &mut Download,
    boot: Option<CStrRef<'_>>,
    offered_boot: Option<CStrRef<'_>>,
    id: u32,
    size: u32,
    local: i64,
) -> bool {
    updates::pp_download_offer(
        download,
        boot.map(CStrRef::get),
        offered_boot.map(CStrRef::get),
        id,
        size,
        local,
    )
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
    updates::stand_firmware_offer(
        download,
        &message.borrow(),
        boot.map(CStrRef::get),
        local,
        available,
        visible,
    )
}

#[unsafe(no_mangle)]
extern "C" fn stand_outcome_ack(
    record: &Record,
    message: &Message<'_>,
    boot: Option<CStrRef<'_>>,
) -> bool {
    updates::stand_outcome_ack(record, &message.borrow(), boot.map(CStrRef::get))
}

#[unsafe(no_mangle)]
extern "C" fn stand_switch_offer(
    message: &Message<'_>,
    mac: &[u8; 6],
    start: i64,
    local: i64,
    out: &mut core::mem::MaybeUninit<Trial>,
) -> i64 {
    updates::stand_switch_offer(&message.borrow(), mac, start, local, out)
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
    updates::stand_switch_trial(
        record,
        offer,
        held,
        running_hash.map(CStrRef::get),
        verified_slot,
        updates::Authorization { ttl, start },
        ops,
    )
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
    updates::stand_confirm_trial(record, &message.borrow(), mac, pending, rollback, ops)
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
    updates::stand_trial_reconcile(
        record,
        &updates::RunningSlot {
            verified,
            pending,
            valid,
            rollback_possible,
        },
        running_hash.map(CStrRef::get),
        boot.map(CStrRef::get),
        updates::TrialStore { save, context },
    )
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_rollback_needed(
    record: Option<&Record>,
    verified: bool,
    running_hash: Option<CStrRef<'_>>,
    rollback_possible: bool,
    fallback_verified: bool,
) -> bool {
    updates::stand_trial_rollback_needed(
        record,
        verified,
        running_hash.map(CStrRef::get),
        rollback_possible,
        fallback_verified,
    )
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
    updates::stand_trial_rollback_reportable(
        record,
        verified,
        running_hash.map(CStrRef::get),
        pending,
        valid,
        boot.map(CStrRef::get),
    )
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
    updates::stand_trial_prepare(
        record,
        offer,
        previous_hash.map(CStrRef::get),
        eligible,
        save,
        context,
    )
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
    updates::stand_trial_restore_step(
        record,
        boot.map(CStrRef::get),
        updates::RestoreState {
            running_previous_verified,
            running_target_verified,
            previous_slot_verified,
            selected_running,
            marked_this_boot,
            selected_valid,
        },
        updates::TrialStore { save, context },
    )
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_outcome_matches(
    trial: Option<&Trial>,
    ack: Option<&Trial>,
    phase: u32,
    confirmed: bool,
    boot: Option<CStrRef<'_>>,
) -> bool {
    updates::stand_trial_outcome_matches(trial, ack, phase, confirmed, boot.map(CStrRef::get))
}
