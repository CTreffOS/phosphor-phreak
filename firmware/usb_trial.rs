use core::ffi::{CStr, c_char, c_void};

pub const MARKER_SIZE: usize = 84;
pub const RECEIPT_SIZE: usize = MARKER_SIZE - 4;

fn erased(bytes: &[u8]) -> bool {
    bytes.iter().all(|&b| b == 0xff)
}

pub fn stand_usb_erased(bytes: &[u8]) -> bool {
    !bytes.is_empty() && erased(bytes)
}

pub fn stand_usb_initial_selector(bytes: &[u8]) -> bool {
    if bytes.len() < 32 {
        return false;
    }
    let (entry, rest) = bytes.split_at(32);
    let first_ota0 = entry[..4] == 1_u32.to_le_bytes()
        && erased(&entry[4..24])
        && entry[24..28] == 2_u32.to_le_bytes()
        && entry[28..] == [0x9a, 0x98, 0x43, 0x47];
    (erased(entry) || first_ota0) && erased(rest)
}

pub fn stand_usb_receipt_matches(marker: &[u8], receipt: &[u8]) -> bool {
    marker.len() == MARKER_SIZE && marker[4..] == *receipt
}

#[repr(i32)]
pub enum Bootstrap {
    None,
    Blocked,
    Done,
}

pub type Erase = extern "C" fn(*mut c_void, *const c_char) -> bool;
pub type SaveReceipt = extern "C" fn(*mut c_void, *const u8, usize) -> bool;
pub type Action = extern "C" fn(*mut c_void) -> bool;

pub struct UsbOps {
    pub erase: Option<Erase>,
    pub save_receipt: Option<SaveReceipt>,
    pub commit: Option<Action>,
    pub consume: Option<Action>,
    pub context: *mut c_void,
}
pub fn stand_usb_trial_bootstrap_v4(
    marker: &[u8],
    verified_hash: Option<&CStr>,
    selectors_initial: bool,
    running_ota0: bool,
    receipt_match: bool,
    trial_state_clean: bool,
    ops: UsbOps,
) -> Bootstrap {
    let UsbOps {
        erase,
        save_receipt,
        commit,
        consume,
        context,
    } = ops;
    if marker.len() != MARKER_SIZE {
        return Bootstrap::Blocked;
    }
    if marker[0] == 0 || erased(marker) {
        return Bootstrap::None;
    }
    let legacy = &marker[1..4] == b"PR3" && erased(&marker[68..]);
    if !matches!(marker[0], b'P' | 0x40 | 0x10)
        || (!legacy && &marker[1..4] != b"PR4")
        || !selectors_initial
        || !running_ota0
        || verified_hash.map(CStr::to_bytes) != Some(&marker[4..68])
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
