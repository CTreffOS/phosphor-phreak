use crate::connectivity::{Connection, pp_poll_answer};
use crate::image::Image;
use crate::playback::{Display, MAX_TEST, Playback, device_test, pp_time_sample};
use crate::strings::CStrRef;
use crate::{pp_max_image, validated_cues};
use core::ffi::{CStr, c_char};

const MAX_TIME: i64 = (1 << 53) - 1;
const MAX_TEST_TTL: i64 = 15_000_000;

#[repr(C)]
pub(super) struct Reply<'a> {
    t1: i64,
    t4: i64,
    t2: f64,
    t3: f64,
    number: f64,
    identify: f64,
    level: f64,
    start: f64,
    test_id: f64,
    test_ttl: f64,
    image: crate::ShowImage<'a>,
    boot: Option<CStrRef<'a>>,
    test_boot: Option<CStrRef<'a>>,
    test: Image<'a, MAX_TEST>,
    new_connection: bool,
}

fn integer(value: f64, max: i64) -> bool {
    (0.0..=max as f64).contains(&value) && value as i64 as f64 == value
}

#[repr(C)]
struct JsonField {
    object: *const core::ffi::c_void,
    text: *const c_char,
    number: f64,
    present: bool,
    null_value: bool,
    numeric: bool,
}

#[repr(C)]
struct ReplyOps {
    field: extern "C" fn(*const core::ffi::c_void, *const c_char) -> JsonField,
    decode: extern "C" fn(*const c_char, *mut u8, usize, &mut usize) -> bool,
    matches: extern "C" fn(*const u8, usize, *const c_char) -> bool,
    save_level: extern "C" fn(u8) -> bool,
}

#[repr(C)]
struct Payloads {
    release: [u8; pp_max_image()],
    test: [u8; crate::playback::MAX_TEST],
    release_size: usize,
    test_size: usize,
    test_boot: *const c_char,
}

impl ReplyOps {
    fn payload(&self, image: JsonField, out: &mut [u8]) -> Option<usize> {
        let mut size = 0;
        (!image.text.is_null()
            && (self.decode)(image.text, out.as_mut_ptr(), out.len(), &mut size)
            && (1..=out.len()).contains(&size))
        .then_some(size)
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_decode_reply(
    root: *const core::ffi::c_void,
    ops: &ReplyOps,
    storage: &mut Storage,
    answer: &mut Reply,
    payloads: &mut Payloads,
) -> bool {
    let field = |key: &CStr| (ops.field)(root, key.as_ptr());
    answer.t2 = field(c"t2").number;
    answer.t3 = field(c"t3").number;
    let number = field(c"stand_number");
    answer.number = if number.null_value {
        0.0
    } else {
        number.number
    };
    answer.identify = field(c"identify").number;
    answer.level = field(c"level").number;
    if !stand_prepare_reply(storage, answer, ops.save_level) {
        return false;
    }
    payloads.release_size = 0;
    payloads.test_size = 0;
    payloads.test_boot = core::ptr::null();
    answer.test_id = 0.0;
    let release = field(c"release").object;
    if !release.is_null() {
        let at = (ops.field)(release, c"start_time".as_ptr());
        let hash = (ops.field)(release, c"sha256".as_ptr()).text;
        if at.numeric
            && !hash.is_null()
            && let Some(n) = ops.payload(
                (ops.field)(release, c"pp01".as_ptr()),
                &mut payloads.release,
            )
            && (ops.matches)(payloads.release.as_ptr(), n, hash)
        {
            answer.start = at.number;
            payloads.release_size = n;
        }
    }
    let test = field(c"device_test").object;
    if !test.is_null() {
        let boot = (ops.field)(test, c"boot_id".as_ptr()).text;
        if boot.is_null() {
            return true;
        }
        let image = (ops.field)(test, c"pp01".as_ptr());
        if image.present {
            let Some(n) = ops.payload(image, &mut payloads.test) else {
                return true;
            };
            payloads.test_size = n;
            answer.test_ttl = (ops.field)(test, c"ttl".as_ptr()).number;
        }
        payloads.test_boot = boot;
        answer.test_id = (ops.field)(test, c"id".as_ptr()).number;
    }
    true
}

#[repr(C)]
struct Record {
    bytes: [u8; 8 + pp_max_image()],
    len: usize,
}

pub(super) type Read = extern "C" fn(*const c_char, *mut u8, usize) -> usize;
type Write = extern "C" fn(*const c_char, *const u8, usize) -> bool;

impl Record {
    fn start(&self) -> i64 {
        i64::from_le_bytes(*self.bytes.first_chunk().unwrap())
    }

    fn load(&mut self, read: Read, key: &CStr) -> bool {
        self.len = read(key.as_ptr(), self.bytes.as_mut_ptr(), self.bytes.len());
        if self.len > 8
            && self.len <= self.bytes.len()
            && (0..=MAX_TIME).contains(&self.start())
            && validated_cues(&self.bytes[8..self.len]).is_some()
        {
            return true;
        }
        self.len = 0;
        false
    }

    fn save(&self, write: Write, key: &CStr) -> bool {
        self.len == 0 || write(key.as_ptr(), self.bytes.as_ptr(), self.len)
    }
}

#[repr(C)]
pub(super) struct Storage {
    newest: Record,
    previous: Record,
    pending_number: u16,
    pending_release: bool,
    pub level: u8,
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_restore(
    player: &mut Playback,
    storage: &mut Storage,
    read: Read,
    local: i64,
) {
    let newest = &mut storage.newest;
    if !newest.load(read, c"newest") {
        let image = &mut newest.bytes[8..];
        let n = read(c"released".as_ptr(), image.as_mut_ptr(), image.len());
        if image.get(..n).and_then(validated_cues).is_none() {
            return;
        }
        newest.bytes[..8].fill(0);
        newest.len = 8 + n;
    }
    let previous = &mut storage.previous;
    if previous.load(read, c"previous") {
        player.release(&previous.bytes[8..previous.len], previous.start(), local);
    }
    player.release(&newest.bytes[8..newest.len], newest.start(), local);
}

#[unsafe(no_mangle)]
extern "C" fn stand_prepare_reply(
    storage: &mut Storage,
    reply: &Reply<'_>,
    save_level: extern "C" fn(u8) -> bool,
) -> bool {
    if !integer(reply.t2, MAX_TIME)
        || !integer(reply.t3, MAX_TIME)
        || !integer(reply.number, u16::MAX.into())
        || !integer(reply.identify, u32::MAX.into())
    {
        return false;
    }
    if integer(reply.level, 100) {
        let level = reply.level as u8;
        if level != storage.level && save_level(level) {
            storage.level = level;
        }
    }
    true
}

#[unsafe(no_mangle)]
pub(super) unsafe extern "C" fn pp_offer_test(
    player: &mut Playback,
    seen: &mut u32,
    boot: Option<CStrRef<'_>>,
    target: Option<CStrRef<'_>>,
    id: u32,
    image: *const u8,
    size: usize,
    ttl: i64,
    t1: i64,
    local: i64,
) {
    let image = unsafe { Image::from_raw(image, size) };
    TestOffer {
        target,
        id,
        image: &image,
        ttl,
        t1,
    }
    .apply(player, seen, boot, local);
}

struct TestOffer<'a> {
    target: Option<CStrRef<'a>>,
    id: u32,
    image: &'a Image<'a, MAX_TEST>,
    ttl: i64,
    t1: i64,
}

impl TestOffer<'_> {
    fn apply(self, player: &mut Playback, seen: &mut u32, boot: Option<CStrRef<'_>>, local: i64) {
        if self.id < *seen || !crate::boot::same_boot(boot, self.target) {
            return;
        }
        let bytes = if self.image.is_null() {
            None
        } else {
            if self.id == *seen
                || !(1..=MAX_TEST_TTL).contains(&self.ttl)
                || !(0..self.ttl).contains(&local.saturating_sub(self.t1))
            {
                return;
            }
            let Some(bytes) = self.image.bytes() else {
                return;
            };
            Some(bytes)
        };
        if device_test(player, bytes, local) {
            *seen = self.id;
        }
    }
}

impl Storage {
    fn accept_release(&mut self, player: &mut Playback, image: &[u8], start: i64, local: i64) {
        let newest = &mut self.newest;
        if newest.len == 8 + image.len()
            && newest.start() == start
            && &newest.bytes[8..newest.len] == image
        {
            return;
        }
        if !player.release(image, start, local) {
            return;
        }
        self.previous.len = newest.len;
        self.previous.bytes[..newest.len].copy_from_slice(&newest.bytes[..newest.len]);
        newest.len = 8 + image.len();
        newest.bytes[..8].copy_from_slice(&start.to_le_bytes());
        newest.bytes[8..newest.len].copy_from_slice(image);
        self.pending_release = true;
    }
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn pp_apply_reply(
    player: &mut Playback,
    display: &mut Display,
    connection: &mut Connection,
    seen: &mut u32,
    storage: &mut Storage,
    reply: &Reply<'_>,
    local: i64,
) {
    display.level = storage.level;
    if !reply.new_connection {
        pp_time_sample(player, reply.t1, reply.t2 as i64, reply.t3 as i64, reply.t4);
    }
    if pp_poll_answer(
        connection,
        display,
        reply.number as u16,
        reply.identify as u32,
        reply.t4,
    ) {
        storage.pending_number = display.number;
    }
    if integer(reply.start, MAX_TIME)
        && let Some(image) = reply.image.bytes()
    {
        storage.accept_release(player, image, reply.start as i64, local);
    }
    if reply.test_id >= 1.0
        && integer(reply.test_id, u32::MAX.into())
        && (reply.test.is_null() || integer(reply.test_ttl, MAX_TEST_TTL))
    {
        TestOffer {
            target: reply.test_boot,
            id: reply.test_id as u32,
            image: &reply.test,
            ttl: reply.test_ttl as i64,
            t1: reply.t1,
        }
        .apply(player, seen, reply.boot, local);
    }
}

#[unsafe(no_mangle)]
extern "C" fn stand_save_reply(
    storage: &mut Storage,
    write: Write,
    save_number: extern "C" fn(u16) -> bool,
    commit: extern "C" fn() -> bool,
) -> bool {
    if !storage.pending_release && storage.pending_number == 0 {
        return true;
    }
    if storage.pending_release
        && (!storage.previous.save(write, c"previous") || !storage.newest.save(write, c"newest"))
    {
        return false;
    }
    if storage.pending_number != 0 && !save_number(storage.pending_number) {
        return false;
    }
    if !commit() {
        return false;
    }
    storage.pending_number = 0;
    storage.pending_release = false;
    true
}
