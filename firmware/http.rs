use crate::connectivity::{Connection, pp_poll_wait};

#[repr(C)]
pub struct Response {
    pub bytes: *mut u8,
    pub capacity: usize,
    pub len: usize,
    pub first: i64,
    pub overflow: bool,
}

impl Response {
    pub fn receive(
        &mut self,
        local: i64,
        has_data: bool,
        len: i32,
    ) -> Option<core::ops::Range<usize>> {
        if self.first == 0 {
            self.first = local;
        }
        if self.overflow || len == 0 {
            return None;
        }
        if len < 0
            || !has_data
            || self.bytes.is_null()
            || len as usize > self.capacity.saturating_sub(self.len)
        {
            self.overflow = true;
            return None;
        }
        let start = self.len;
        self.len += len as usize;
        Some(start..self.len)
    }
}

pub fn stand_http_ok(response: &Response, status: i32) -> bool {
    status == 200 && !response.overflow && response.first != 0 && response.len != 0
}

pub fn stand_range_retry_ms(response: &Response, status: i32, expected: usize) -> u32 {
    if stand_http_ok(response, status) && response.len == expected {
        0
    } else {
        2000
    }
}

#[repr(C)]
#[derive(Default)]
pub struct Schedule {
    last: i64,
    network: u32,
    counter: u32,
    reset_client: bool,
}

pub fn stand_poll_due(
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

pub fn stand_range_length(offset: u32, size: u32, capacity: u32, counter: &mut u32) -> u32 {
    let length = size.saturating_sub(offset).min(capacity);
    if length != 0 {
        *counter = counter.wrapping_add(1);
    }
    length
}

#[cfg(test)]
mod tests {
    use super::*;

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
