use crate::{engine, input, strings::CStrRef};
use core::ffi::{c_char, c_void};
use core::mem::MaybeUninit;
use engine::boot::{self, Action, Fallback, UsbBoot};
use engine::provisioning::{self, Form, Profile};
use engine::updates::Record;
use engine::usb_trial::{self, Action as UsbAction, Bootstrap, Erase, SaveReceipt};

unsafe fn prefix<'a>(record: *const u8, len: usize, required: usize) -> &'a [u8] {
    if len < required {
        return &[];
    }
    unsafe { input(record, required, required) }.unwrap_or_default()
}

#[unsafe(no_mangle)]
extern "C" fn stand_boot_record(
    record: &mut Record,
    mac: &[u8; 6],
    missing: bool,
    complete: bool,
) -> bool {
    if boot::keep_record(record, mac, missing, complete) {
        return true;
    }
    unsafe { core::ptr::write_bytes(record, 0, 1) };
    missing
}

export! { boot;
    fn stand_boot_wifi(
        network: &mut Profile,
        read: extern "C" fn(*const c_char, &mut Profile) -> bool,
        consume: extern "C" fn() -> bool,
        testing: &mut bool,
    ) -> bool;
    fn stand_setup_allowed(has_key: bool, pending: bool) -> bool;
    fn stand_boot_usb(marker: &[u8; 84], boot: &UsbBoot) -> bool;
    fn stand_boot_fallback(
        slot: &mut Fallback,
        running_hash: &[u8; 65],
        save: Action,
        select: Action,
        mark: Action,
        clear: Action,
    ) -> bool;
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_import_wifi(
    network: &mut Profile,
    record: *const u8,
    len: usize,
    tag: &mut [u8; 7],
    partition: *const c_void,
    save: extern "C" fn(&Profile) -> bool,
    erase: extern "C" fn(*const c_void) -> bool,
    remember: extern "C" fn(&[u8; 7]) -> bool,
) -> bool {
    boot::stand_import_wifi(
        network,
        unsafe { prefix(record, len, provisioning::WIFI_RECORD_SIZE) },
        tag,
        partition,
        save,
        erase,
        remember,
    )
}

export! { provisioning;
    fn stand_wifi_valid(ssid: &[u8; 33], password: &[u8; 64]) -> bool;
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_wifi_form(
    body: *const u8,
    len: usize,
    nonce: &[u8; 33],
    ssid: &mut MaybeUninit<[u8; 33]>,
    password: &mut MaybeUninit<[u8; 64]>,
) -> Form {
    let Some(body) = (unsafe { input(body, len, provisioning::FORM_LIMIT - 1) }) else {
        return Form::Invalid;
    };
    provisioning::stand_wifi_form(body, nonce, ssid, password)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_identity(
    record: *const u8,
    n: usize,
    number: &mut MaybeUninit<u16>,
    key: &mut MaybeUninit<[u8; 32]>,
) -> bool {
    provisioning::stand_identity(
        unsafe { prefix(record, n, provisioning::IDENTITY_SIZE) },
        number,
        key,
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_wifi(
    record: *const u8,
    n: usize,
    tag: &mut [u8; 7],
    ssid: &mut MaybeUninit<[u8; 33]>,
    password: &mut MaybeUninit<[u8; 64]>,
) -> bool {
    provisioning::stand_usb_wifi(
        unsafe { prefix(record, n, provisioning::WIFI_RECORD_SIZE) },
        tag,
        ssid,
        password,
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_erased(bytes: *const u8, size: usize) -> bool {
    usb_trial::stand_usb_erased(unsafe { input(bytes, size, usize::MAX) }.unwrap_or_default())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_initial_selector(bytes: *const u8, size: usize) -> bool {
    usb_trial::stand_usb_initial_selector(
        unsafe { input(bytes, size, usize::MAX) }.unwrap_or_default(),
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_receipt_matches(
    marker: *const u8,
    marker_size: usize,
    receipt: *const u8,
    receipt_size: usize,
) -> bool {
    usb_trial::stand_usb_receipt_matches(
        unsafe { input(marker, marker_size, usb_trial::MARKER_SIZE) }.unwrap_or_default(),
        unsafe { input(receipt, receipt_size, usb_trial::RECEIPT_SIZE) }.unwrap_or_default(),
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_trial_bootstrap_v4(
    marker: *const u8,
    size: usize,
    verified: bool,
    running_hash: Option<CStrRef<'_>>,
    selectors_initial: bool,
    running_ota0: bool,
    receipt_match: bool,
    trial_state_clean: bool,
    erase: Option<Erase>,
    save_receipt: Option<SaveReceipt>,
    commit: Option<UsbAction>,
    consume: Option<UsbAction>,
    context: *mut c_void,
) -> Bootstrap {
    usb_trial::stand_usb_trial_bootstrap_v4(
        unsafe { input(marker, size, usb_trial::MARKER_SIZE) }.unwrap_or_default(),
        running_hash.filter(|_| verified).map(CStrRef::get),
        selectors_initial,
        running_ota0,
        receipt_match,
        trial_state_clean,
        usb_trial::UsbOps {
            erase,
            save_receipt,
            commit,
            consume,
            context,
        },
    )
}
