use crate::provisioning::{stand_usb_wifi, stand_wifi_valid};
use crate::updates::{Record, stand_trial_record_valid};
use core::ffi::{c_char, c_void};
use core::mem::MaybeUninit;

#[repr(C)]
struct Profile {
    ssid: [u8; 33],
    password: [u8; 64],
    channel: u8,
}

const _: () = assert!(size_of::<Profile>() == 98);

#[unsafe(no_mangle)]
extern "C" fn stand_boot_wifi(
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
    let (mut ssid, mut password) = (MaybeUninit::uninit(), MaybeUninit::uninit());
    if !unsafe { stand_usb_wifi(record, len, tag, &mut ssid, &mut password) } {
        return true;
    }
    let usb = Profile {
        ssid: unsafe { ssid.assume_init() },
        password: unsafe { password.assume_init() },
        channel: 0,
    };
    if !save(&usb) {
        return false;
    }
    *network = usb;
    erase(partition) || remember(tag)
}

#[unsafe(no_mangle)]
extern "C" fn stand_setup_allowed(has_key: bool, pending: bool) -> bool {
    has_key && !pending
}

#[unsafe(no_mangle)]
extern "C" fn stand_boot_record(
    record: &mut Record,
    mac: &[u8; 6],
    missing: bool,
    complete: bool,
) -> bool {
    if !missing && complete && stand_trial_record_valid(record, mac) {
        return true;
    }
    unsafe { core::ptr::write_bytes(record, 0, 1) };
    missing
}

#[repr(C)]
struct Fallback {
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

type Action = extern "C" fn() -> bool;

#[unsafe(no_mangle)]
extern "C" fn stand_boot_fallback(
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
