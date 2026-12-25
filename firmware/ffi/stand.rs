use crate::{engine, input};
use core::ffi::{c_char, c_void};
use core::mem::MaybeUninit;
use engine::connectivity::{self, Button, Connection, Wifi, WifiAction, WifiEvents};
use engine::playback::{self, Display, Frame, Playback, Report};
use engine::reply::{Read, Storage};
use engine::stand::{self, Core, FrameOutput, PollFields, Stand, Startup};
use engine::updates::{self, Record, Save, Trial};

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_playback_init(storage: *mut Playback, size: usize, mac: &[u8; 6]) -> bool {
    if storage.is_null() || size < size_of::<Playback>() || !storage.is_aligned() {
        return false;
    }
    unsafe { storage.write(Playback::new(*mac)) };
    true
}

#[cfg(test)]
mod playback_tests {
    use super::*;
    use engine::playback::{pp_manager_time, pp_next_frame, pp_time_sample};

    #[test]
    fn init_rejects_short_or_misaligned_storage_before_writing() {
        let mut storage = [u64::MAX; size_of::<Playback>().div_ceil(8) + 1];
        let ptr = storage.as_mut_ptr().cast::<Playback>();
        let size = size_of::<Playback>();
        let mac = [1; 6];
        unsafe {
            assert!(!pp_playback_init(ptr, size - 1, &mac));
            assert!(!pp_playback_init(ptr.byte_add(1), size, &mac));
        }
        assert!(storage.iter().all(|word| *word == u64::MAX));
    }

    #[test]
    fn reinitializing_a_stand_discards_the_previous_clock() {
        let mut player = Playback::new([1; 6]);
        let size = size_of::<Playback>();
        pp_time_sample(&mut player, 0, 100_010, 100_010, 20);
        assert_eq!(pp_manager_time(&player, 20), 100_020);
        assert!(unsafe { pp_playback_init(&mut player, size, &[2; 6]) });
        assert_eq!(pp_manager_time(&player, 20), 20);
        assert_eq!(pp_next_frame(&player, 20), 25_000);
    }
}

export! { playback;
    fn pp_stop(player: &mut Playback);
    fn pp_time_sample(player: &mut Playback, t1: i64, t2: i64, t3: i64, t4: i64);
    fn pp_manager_time(player: &Playback, local: i64) -> i64;
    fn pp_next_frame(player: &Playback, local: i64) -> i64;
    fn pp_can_download(
        player: &Playback,
        display: &Display,
        local: i64,
        revision: u64,
    ) -> bool;
    fn pp_report(
        player: &Playback,
        display: &Display,
        local: i64,
        out: &mut MaybeUninit<Report>,
    );
    fn pp_frame(
        player: &Playback,
        display: &Display,
        local: i64,
        connection: &engine::connectivity::Connection,
        out: &mut MaybeUninit<Frame>,
    );
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_release(
    player: &mut Playback,
    image: *const u8,
    size: usize,
    start: i64,
    local: i64,
) -> bool {
    playback::pp_release(
        player,
        unsafe { input(image, size, engine::pp_max_image()) }.unwrap_or_default(),
        start,
        local,
    )
}

export! { connectivity;
    fn pp_boot_identity(
        connection: &mut Connection,
        display: &mut Display,
        provisioned: u16,
        has_key: bool,
        stored: u16,
        local: i64,
    );
    fn pp_network(connection: &mut Connection, network: u32);
    fn pp_poll_failed(connection: &mut Connection, refused: bool);
    fn pp_poll_answer(
        connection: &mut Connection,
        display: &mut Display,
        number: u16,
        identify: u32,
        local: i64,
    ) -> bool;
    fn pp_poll_wait(connection: &Connection, random: u32) -> i64;
    fn stand_wifi_init(out: &mut MaybeUninit<Wifi>, has_test: bool, local: i64);
    fn stand_wifi_scan_due(wifi: &Wifi, local: i64) -> bool;
    fn stand_wifi_scanned(wifi: &mut Wifi, sees_venue: bool, local: i64) -> u32;
    fn stand_wifi_address(wifi: &mut Wifi, addressed: bool, local: i64);
    fn stand_wifi_check(wifi: &mut Wifi, local: i64) -> u32;
    fn stand_wifi_dropped(wifi: &mut Wifi, local: i64);
    fn stand_wifi_connect_due(
        wifi: &mut Wifi,
        associated: bool,
        scanning: bool,
        local: i64,
    ) -> bool;
    fn stand_wifi_step(
        wifi: &mut Wifi,
        events: WifiEvents,
        scan_venue: Option<extern "C" fn() -> bool>,
        local: i64,
    ) -> WifiAction;
    fn stand_button(button: &mut Button, pressed: bool, local: i64) -> bool;
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_hotspot_channel(heard: *const u8, n: usize) -> u8 {
    connectivity::stand_hotspot_channel(unsafe { input(heard, n, usize::MAX) }.unwrap_or_default())
}

export! { stand;
    fn stand_size() -> usize;
    fn stand_wifi_size() -> usize;
    fn stand_storage_size() -> usize;
    fn stand_init(out: &mut MaybeUninit<Stand>, mac: &[u8; 6]);
    fn stand_stop(s: &mut Core);
    fn stand_restore(s: &mut Core, storage: &mut Storage, read: Read, local: i64);
    fn stand_time_sample(
        s: &mut Core,
        t1: i64,
        t2: i64,
        t3: i64,
        t4: i64,
        new_connection: bool,
    );
    fn stand_manager_time(s: &Core, local: i64) -> i64;
    fn stand_next_frame(s: &Core, local: i64) -> i64;
    fn stand_boot_identity(
        s: &mut Core,
        provisioned: u16,
        has_key: bool,
        stored: u16,
        local: i64,
    );
    fn stand_network(s: &mut Core, network: u32);
    fn stand_addresses(s: &mut Core, ipv4: bool, ipv6_global: bool, dns: u32);
    fn stand_poll_failed(s: &mut Core, refused: bool);
    fn stand_poll_answer(s: &mut Core, number: u16, identify: u32, local: i64) -> bool;
    fn stand_identify(s: &mut Core, local: i64);
    fn stand_hotspot(s: &mut Core);
    fn stand_startup(
        s: &mut Core,
        level: u8,
        ops: &Startup,
        error: &mut *const c_char,
    ) -> bool;
    fn stand_set_level(s: &mut Core, percent: u8);
    fn stand_frame(s: &Core, local: i64, out: &mut MaybeUninit<Frame>);
    fn stand_output_frame(output: &FrameOutput, pending: &mut bool);
    fn stand_poll_fields(s: &Core, local: i64, out: &mut MaybeUninit<PollFields>);
    fn stand_can_download(s: &Core, local: i64, revision: u64) -> bool;
    fn stand_trial_switchable(
        s: Option<&Core>,
        offer: Option<&Trial>,
        held: Option<&Trial>,
        verified: bool,
        fallback: bool,
        local: i64,
    ) -> bool;
    fn stand_trial_confirmable(
        s: Option<&Core>,
        trial: Option<&Trial>,
        ack: Option<&Trial>,
        local: i64,
    ) -> bool;
    fn stand_poll_wait(s: &Core, random: u32) -> i64;
}

#[unsafe(no_mangle)]
extern "C" fn stand_trial_begin_confirmation(
    record: Option<&mut Record>,
    s: Option<&Core>,
    ack: Option<&Trial>,
    pending: bool,
    rollback: bool,
    local: i64,
    save: Option<Save>,
    context: *mut c_void,
) -> bool {
    stand::stand_trial_begin_confirmation(
        record,
        s,
        ack,
        pending,
        rollback,
        local,
        updates::TrialStore { save, context },
    )
}

#[unsafe(no_mangle)]
unsafe extern "C" fn stand_release(
    s: &mut Core,
    image: *const u8,
    size: usize,
    start: i64,
    local: i64,
) -> bool {
    stand::stand_release(
        s,
        unsafe { input(image, size, engine::pp_max_image()) }.unwrap_or_default(),
        start,
        local,
    )
}
