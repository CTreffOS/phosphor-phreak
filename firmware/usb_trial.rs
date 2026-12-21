use core::ffi::{CStr, c_char, c_void};

const MARKER_SIZE: usize = 84;
const RECEIPT_SIZE: usize = MARKER_SIZE - 4;

fn erased(bytes: &[u8]) -> bool {
    bytes.iter().all(|&b| b == 0xff)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_erased(bytes: *const u8, size: usize) -> bool {
    !bytes.is_null()
        && (1..=isize::MAX as usize).contains(&size)
        && erased(unsafe { core::slice::from_raw_parts(bytes, size) })
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_initial_selector(bytes: *const u8, size: usize) -> bool {
    if bytes.is_null() || !(32..=isize::MAX as usize).contains(&size) {
        return false;
    }
    let bytes = unsafe { core::slice::from_raw_parts(bytes, size) };
    let (entry, rest) = bytes.split_at(32);
    let first_ota0 = entry[..4] == 1_u32.to_le_bytes()
        && erased(&entry[4..24])
        && entry[24..28] == 2_u32.to_le_bytes()
        && entry[28..] == [0x9a, 0x98, 0x43, 0x47];
    (erased(entry) || first_ota0) && erased(rest)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_receipt_matches(
    marker: *const u8,
    marker_size: usize,
    receipt: *const u8,
    receipt_size: usize,
) -> bool {
    if marker.is_null()
        || receipt.is_null()
        || marker_size != MARKER_SIZE
        || receipt_size != RECEIPT_SIZE
    {
        return false;
    }
    unsafe {
        core::slice::from_raw_parts(marker.add(4), RECEIPT_SIZE)
            == core::slice::from_raw_parts(receipt, RECEIPT_SIZE)
    }
}

#[repr(i32)]
enum Bootstrap {
    None,
    Blocked,
    Done,
}

type Erase = extern "C" fn(*mut c_void, *const c_char) -> bool;
type SaveReceipt = extern "C" fn(*mut c_void, *const u8, usize) -> bool;
type Action = extern "C" fn(*mut c_void) -> bool;

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_usb_trial_bootstrap_v4(
    marker: *const u8,
    size: usize,
    verified: bool,
    running_hash: *const c_char,
    selectors_initial: bool,
    running_ota0: bool,
    receipt_match: bool,
    trial_state_clean: bool,
    erase: Option<Erase>,
    save_receipt: Option<SaveReceipt>,
    commit: Option<Action>,
    consume: Option<Action>,
    context: *mut c_void,
) -> Bootstrap {
    if marker.is_null() || size != MARKER_SIZE {
        return Bootstrap::Blocked;
    }
    let marker = unsafe { core::slice::from_raw_parts(marker, size) };
    if marker[0] == 0 || erased(marker) {
        return Bootstrap::None;
    }
    let legacy = &marker[1..4] == b"PR3" && erased(&marker[68..]);
    if !matches!(marker[0], b'P' | 0x40 | 0x10)
        || (!legacy && &marker[1..4] != b"PR4")
        || !verified
        || running_hash.is_null()
        || !selectors_initial
        || !running_ota0
        || unsafe { CStr::from_ptr(running_hash) }.to_bytes() != &marker[4..68]
    {
        return Bootstrap::Blocked;
    }
    let (Some(erase), Some(save_receipt), Some(commit), Some(consume)) =
        (erase, save_receipt, commit, consume)
    else {
        return Bootstrap::Blocked;
    };
    let legacy_committed = legacy && marker[0] != b'P';
    let ready = if legacy_committed {
        true
    } else if receipt_match {
        trial_state_clean
    } else {
        marker[0] == b'P'
            && erase(context, c"fw_trial".as_ptr())
            && erase(context, c"ota_seed".as_ptr())
            && save_receipt(context, marker[4..].as_ptr(), RECEIPT_SIZE)
            && commit(context)
    };
    if ready && consume(context) {
        Bootstrap::Done
    } else {
        Bootstrap::Blocked
    }
}
