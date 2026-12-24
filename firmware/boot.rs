use crate::provisioning::{Profile, stand_wifi_valid, usb_profile};
use crate::updates::{Record, stand_trial_record_valid};
use core::ffi::{CStr, c_char, c_void};

pub(super) fn same_boot(boot: Option<&CStr>, target: Option<&CStr>) -> bool {
    matches!((boot, target), (Some(a), Some(b)) if a.to_bytes() == b.to_bytes())
}

pub fn stand_boot_wifi(
    network: &mut Profile,
    read: extern "C" fn(*const c_char, &mut Profile) -> bool,
    consume: extern "C" fn() -> bool,
    testing: &mut bool,
) -> bool {
    let mut profile = Profile {
        ssid: [0; 33],
        password: [0; 64],
        channel: 0,
    };
    *testing = false;
    for (name, trial) in [(c"wifi_trial", true), (c"wifi_ok", false)] {
        if read(name.as_ptr(), &mut profile) && stand_wifi_valid(&profile.ssid, &profile.password) {
            if trial && !consume() {
                return false;
            }
            *network = profile;
            *testing = trial;
            break;
        }
    }
    true
}

pub fn stand_import_wifi(
    network: &mut Profile,
    record: &[u8],
    tag: &mut [u8; 7],
    partition: *const c_void,
    save: extern "C" fn(&Profile) -> bool,
    erase: extern "C" fn(*const c_void) -> bool,
    remember: extern "C" fn(&[u8; 7]) -> bool,
) -> bool {
    let Some(usb) = usb_profile(record, tag) else {
        return true;
    };
    if !save(&usb) {
        return false;
    }
    *network = usb;
    erase(partition) || remember(tag)
}

pub fn stand_setup_allowed(has_key: bool, pending: bool) -> bool {
    has_key && !pending
}

pub fn keep_record(record: &Record, mac: &[u8; 6], missing: bool, complete: bool) -> bool {
    !missing && complete && stand_trial_record_valid(record, mac)
}

#[repr(C)]
pub struct Fallback {
    seed: [u8; 65],
    missing: bool,
    complete: bool,
    verified: bool,
    trial: bool,
    pending: bool,
    valid: bool,
    unregistered: bool,
    selected: bool,
}

pub type Action = extern "C" fn() -> bool;

pub type ReadBlob = extern "C" fn(*const c_char, *mut u8, usize) -> i32;

#[repr(C)]
pub struct UsbBoot {
    valid: bool,
    unregistered: bool,
    selected: bool,
    ota0: bool,
    read: ReadBlob,
    selectors_initial: Action,
    keys_absent: Action,
    bootstrap: extern "C" fn(*const u8, bool, bool, bool, bool) -> bool,
}

pub fn stand_boot_usb(marker: &[u8; 84], boot: &UsbBoot) -> bool {
    if marker[0] == 0 || marker.iter().all(|&b| b == 0xff) {
        return true;
    }
    if marker[0] == 0xff {
        return false;
    }
    let mut receipt = [0; 80];
    let matches = match (boot.read)(c"usb_done".as_ptr(), receipt.as_mut_ptr(), receipt.len()) {
        -1 => false,
        n if n >= 0 => n as usize == receipt.len() && marker[4..] == receipt,
        _ => return false,
    };
    let initial = (boot.valid || boot.unregistered) && boot.selected && (boot.selectors_initial)();
    (boot.bootstrap)(
        marker.as_ptr(),
        initial,
        boot.ota0,
        matches,
        matches && (boot.keys_absent)(),
    )
}

pub fn stand_boot_fallback(
    slot: &mut Fallback,
    running_hash: &[u8; 65],
    save: Action,
    select: Action,
    mark: Action,
    clear: Action,
) -> bool {
    let eligible = slot.verified && !slot.trial;
    if !slot.missing {
        if !eligible || !slot.complete || slot.seed != *running_hash {
            return false;
        }
        if slot.pending {
            if !mark() {
                return false;
            }
            slot.pending = false;
            return clear();
        }
        if slot.valid {
            return clear();
        }
        if !slot.unregistered {
            return false;
        }
    }
    if eligible && slot.unregistered && slot.selected {
        return save() && select() && mark() && clear();
    }
    true
}
