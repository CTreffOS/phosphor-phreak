use crate::connectivity::{Connection, pp_poll_wait};

#[repr(C)]
pub(super) struct Response {
    pub(super) bytes: *mut u8,
    capacity: usize,
    len: usize,
    first: i64,
    overflow: bool,
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_http_receive(
    response: &mut Response,
    local: i64,
    data: *const u8,
    len: i32,
) {
    if response.first == 0 {
        response.first = local;
    }
    if response.overflow || len == 0 {
        return;
    }
    if len < 0
        || data.is_null()
        || response.bytes.is_null()
        || len as usize > response.capacity.saturating_sub(response.len)
    {
        response.overflow = true;
        return;
    }
    unsafe {
        core::ptr::copy_nonoverlapping(data, response.bytes.add(response.len), len as usize);
    }
    response.len += len as usize;
}

#[unsafe(no_mangle)]
extern "C" fn stand_http_ok(response: &Response, status: i32) -> bool {
    status == 200 && !response.overflow && response.first != 0 && response.len != 0
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn stand_range_retry_ms(
    response: &Response,
    status: i32,
    expected: usize,
) -> u32 {
    if stand_http_ok(response, status) && response.len == expected {
        0
    } else {
        2000
    }
}

#[repr(C)]
#[derive(Default)]
struct Schedule {
    last: i64,
    network: u32,
    counter: u32,
    reset_client: bool,
}

#[unsafe(no_mangle)]
extern "C" fn stand_poll_due(
    schedule: &mut Schedule,
    connection: &Connection,
    local: i64,
    jitter: u32,
) -> bool {
    schedule.due(connection.network, local, pp_poll_wait(connection, jitter))
}

impl Schedule {
    fn due(&mut self, network: u32, local: i64, wait: i64) -> bool {
        self.reset_client = self.network != network;
        self.network = network;
        if network == 0 || local.saturating_sub(self.last) < wait {
            return false;
        }
        self.last = local;
        self.counter = self.counter.wrapping_add(1);
        true
    }
}

#[unsafe(no_mangle)]
pub(super) extern "C" fn stand_range_length(
    offset: u32,
    size: u32,
    capacity: u32,
    counter: &mut u32,
) -> u32 {
    let length = size.saturating_sub(offset).min(capacity);
    if length != 0 {
        *counter = counter.wrapping_add(1);
    }
    length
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

    #[test]
    fn network_changes_reset_the_client_without_resetting_the_poll_deadline() {
        let mut schedule = Schedule::default();
        assert!(!schedule.due(0, 0, 0));
        assert!(schedule.due(1, 10, 0));
        assert!(schedule.reset_client);
        assert!(!schedule.due(1, 14, 5));
        assert!(!schedule.reset_client);
        assert!(schedule.due(1, 15, 5));
        assert!(!schedule.due(0, 16, 0));
        assert!(schedule.reset_client);
        assert!(!schedule.due(2, 74, 60));
        assert!(schedule.reset_client);
        assert!(schedule.due(2, 75, 60));
        assert_eq!(schedule.counter, 3);
    }

    #[test]
    fn range_retries_get_new_counters_and_stop_at_the_end() {
        let mut counter = 0;
        assert_eq!(stand_range_length(0, 5000, 4096, &mut counter), 4096);
        assert_eq!(stand_range_length(0, 5000, 4096, &mut counter), 4096);
        assert_eq!(stand_range_length(4096, 5000, 4096, &mut counter), 904);
        assert_eq!(stand_range_length(5000, 5000, 4096, &mut counter), 0);
        assert_eq!(counter, 3);
    }
}
