use crate::{engine, output, strings::CStrRef};
use core::mem::MaybeUninit;
use engine::connectivity::Connection;
use engine::http::{self, Response, Schedule};
use engine::playback::{Display, MAX_TEST, Playback, Report};
use engine::poll;
use engine::reply::{self, Payloads, Read, ReplyOps, Storage, Write};
use engine::stand::{self, Core};
use engine::updates::Trial;
use image::Image;

#[repr(C)]
struct Status<'a> {
    firmware: Option<CStrRef<'a>>,
    build: Option<CStrRef<'a>>,
    boot_id: Option<CStrRef<'a>>,
    counter: u32,
    rssi: i8,
    bssid: [u8; 6],
    channel: u8,
    free_heap: u32,
    ipv4_address: [u8; 16],
    ipv6_address: [u8; 40],
}

impl<'a> Status<'a> {
    fn borrow(&self) -> poll::Status<'a> {
        poll::Status {
            firmware: self.firmware.map(CStrRef::get),
            build: self.build.map(CStrRef::get),
            boot_id: self.boot_id.map(CStrRef::get),
            counter: self.counter,
            rssi: self.rssi,
            bssid: self.bssid,
            channel: self.channel,
            free_heap: self.free_heap,
            ipv4_address: self.ipv4_address,
            ipv6_address: self.ipv6_address,
        }
    }
}

#[repr(C)]
struct Update<'a> {
    firmware_sha256: Option<CStrRef<'a>>,
    download_state: Option<CStrRef<'a>>,
    download_error: Option<CStrRef<'a>>,
    download_id: u32,
    download_offset: u32,
    fallback: bool,
}

impl<'a> Update<'a> {
    fn borrow(&self) -> poll::Update<'a> {
        poll::Update {
            firmware_sha256: self.firmware_sha256.map(CStrRef::get),
            download_state: self.download_state.map(CStrRef::get),
            download_error: self.download_error.map(CStrRef::get),
            download_id: self.download_id,
            download_offset: self.download_offset,
            fallback: self.fallback,
        }
    }
}

mod image {
    use core::marker::PhantomData;

    #[repr(C)]
    pub(super) struct Image<'a, const MAX: usize> {
        data: *const u8,
        size: usize,
        borrow: PhantomData<&'a [u8]>,
    }

    impl<'a, const MAX: usize> Image<'a, MAX> {
        /// # Safety
        /// For a non-null pointer and a size in 1..=MAX, C must keep all
        /// `size` bytes readable and unchanged for `'a`.
        pub(super) unsafe fn from_raw(data: *const u8, size: usize) -> Self {
            Self {
                data,
                size,
                borrow: PhantomData,
            }
        }

        pub(super) fn bytes(&self) -> Option<&'a [u8]> {
            if self.data.is_null() {
                return None;
            }
            Some(unsafe { crate::input(self.data, self.size, MAX) }.unwrap_or_default())
        }
    }
}

#[repr(C)]
struct Reply<'a> {
    fields: reply::ReplyFields,
    image: Image<'a, { engine::pp_max_image() }>,
    boot: Option<CStrRef<'a>>,
    test_boot: Option<CStrRef<'a>>,
    test: Image<'a, MAX_TEST>,
    new_connection: bool,
}

impl Reply<'_> {
    fn borrow(&self) -> reply::Reply<'_> {
        reply::Reply {
            fields: &self.fields,
            image: self.image.bytes(),
            boot: self.boot.map(CStrRef::get),
            test_boot: self.test_boot.map(CStrRef::get),
            test: self.test.bytes(),
            new_connection: self.new_connection,
        }
    }
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_poll_body(
    mac: &[u8; 6],
    display: &Display,
    connection: &Connection,
    report: &Report,
    test_seen: u32,
    local: i64,
    status: &Status<'_>,
    out: *mut MaybeUninit<u8>,
    cap: usize,
) -> usize {
    poll::pp_poll_body(
        poll::Snapshot {
            mac,
            display,
            connection,
            report,
            test_seen,
            local,
        },
        &status.borrow(),
        unsafe { output(out, cap) },
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_poll_update(
    out: *mut MaybeUninit<u8>,
    cap: usize,
    len: usize,
    update: &Update<'_>,
    trial: Option<&Trial>,
    trial_state: Option<CStrRef<'_>>,
) -> usize {
    poll::stand_poll_update(
        unsafe { output(out, cap) },
        len,
        &update.borrow(),
        trial,
        trial_state.map(CStrRef::get),
    )
}

export! { reply;
    fn pp_restore(
        player: &mut Playback,
        storage: &mut Storage,
        read: Read,
        local: i64,
    );
    fn stand_save_reply(
        storage: &mut Storage,
        write: Write,
        save_number: extern "C" fn(u16) -> bool,
        commit: extern "C" fn() -> bool,
    ) -> bool;
}

#[unsafe(no_mangle)]
extern "C" fn stand_decode_reply(
    root: *const core::ffi::c_void,
    ops: &ReplyOps,
    storage: &mut Storage,
    answer: &mut Reply,
    payloads: &mut Payloads,
) -> bool {
    reply::stand_decode_reply(root, ops, storage, &mut answer.fields, payloads)
}

#[unsafe(no_mangle)]
extern "C" fn stand_prepare_reply(
    storage: &mut Storage,
    reply: &Reply<'_>,
    save_level: extern "C" fn(u8) -> bool,
) -> bool {
    reply::stand_prepare_reply(storage, &reply.fields, save_level)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_offer_test(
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
    reply::TestOffer {
        target: target.map(CStrRef::get),
        id,
        image: unsafe { Image::<MAX_TEST>::from_raw(image, size) }.bytes(),
        ttl,
        t1,
    }
    .apply(player, seen, boot.map(CStrRef::get), local)
}

#[unsafe(no_mangle)]
extern "C" fn pp_apply_reply(
    player: &mut Playback,
    display: &mut Display,
    connection: &mut Connection,
    seen: &mut u32,
    storage: &mut Storage,
    reply: &Reply<'_>,
    local: i64,
) {
    reply::pp_apply_reply(
        player,
        display,
        connection,
        seen,
        storage,
        &reply.borrow(),
        local,
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_device_test(
    s: &mut Core,
    boot: Option<CStrRef<'_>>,
    target: Option<CStrRef<'_>>,
    id: u32,
    image: *const u8,
    size: usize,
    ttl: i64,
    t1: i64,
    local: i64,
) {
    stand::stand_device_test(
        s,
        boot.map(CStrRef::get),
        reply::TestOffer {
            target: target.map(CStrRef::get),
            id,
            image: unsafe { Image::<MAX_TEST>::from_raw(image, size) }.bytes(),
            ttl,
            t1,
        },
        local,
    )
}

#[unsafe(no_mangle)]
extern "C" fn stand_apply_reply(
    s: &mut Core,
    storage: &mut Storage,
    message: &Reply<'_>,
    local: i64,
) {
    stand::stand_apply_reply(s, storage, &message.borrow(), local)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_poll_body(
    s: &Core,
    local: i64,
    status: &Status<'_>,
    out: *mut MaybeUninit<u8>,
    cap: usize,
) -> usize {
    stand::stand_poll_body(s, local, &status.borrow(), unsafe { output(out, cap) })
}

export! { http;
    fn stand_http_ok(response: &Response, status: i32) -> bool;
    fn stand_range_retry_ms(
        response: &Response,
        status: i32,
        expected: usize,
    ) -> u32;
    fn stand_poll_due(
        schedule: &mut Schedule,
        connection: &Connection,
        local: i64,
        jitter: u32,
    ) -> bool;
    fn stand_range_length(
        offset: u32,
        size: u32,
        capacity: u32,
        counter: &mut u32,
    ) -> u32;
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_http_receive(
    response: &mut Response,
    local: i64,
    data: *const u8,
    len: i32,
) {
    if let Some(range) = response.receive(local, !data.is_null(), len) {
        unsafe {
            core::ptr::copy_nonoverlapping(data, response.bytes.add(range.start), range.len());
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn buffer(bytes: &mut [u8]) -> Response {
        Response {
            bytes: bytes.as_mut_ptr(),
            capacity: bytes.len(),
            len: 0,
            first: 0,
            overflow: false,
        }
    }

    #[test]
    fn first_header_times_the_reply_and_fragments_fill_the_buffer() {
        let mut bytes = [0; 4];
        let mut response = buffer(&mut bytes);
        unsafe {
            stand_http_receive(&mut response, 10, core::ptr::null(), 0);
            stand_http_receive(&mut response, 20, b"ab".as_ptr(), 2);
        }
        assert!(stand_http_ok(&response, 200));
        assert_eq!(stand_range_retry_ms(&response, 200, 4), 2000);
        unsafe { stand_http_receive(&mut response, 30, b"\0d".as_ptr(), 2) };
        assert_eq!(response.first, 10);
        assert_eq!(&bytes, b"ab\0d");
        assert_eq!(stand_range_retry_ms(&response, 200, 4), 0);
        assert_eq!(stand_range_retry_ms(&response, 403, 4), 2000);
    }

    #[test]
    fn invalid_fragments_reject_the_whole_response() {
        for len in [-1, 3, i32::MAX] {
            let mut bytes = [0; 2];
            let mut response = buffer(&mut bytes);
            unsafe {
                stand_http_receive(&mut response, 1, b"abc".as_ptr(), len);
                stand_http_receive(&mut response, 2, b"ok".as_ptr(), 2);
            }
            assert!(!stand_http_ok(&response, 200));
            assert_eq!(bytes, [0; 2]);
        }
    }
}
