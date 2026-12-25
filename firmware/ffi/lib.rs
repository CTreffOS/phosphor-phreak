#![cfg_attr(target_os = "none", no_std)]
#![deny(unsafe_op_in_unsafe_fn)]

use core::mem::MaybeUninit;
use phosphor_core as engine;

#[cfg(target_os = "none")]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo) -> ! {
    loop {
        core::hint::spin_loop()
    }
}

macro_rules! export {
    ($module:ident; $(fn $name:ident($($arg:ident: $ty:ty),* $(,)?) $(-> $ret:ty)?;)*) => {
        $(
            #[unsafe(no_mangle)]
            extern "C" fn $name($($arg: $ty),*) $(-> $ret)? {
                $module::$name($($arg),*)
            }
        )*
    };
}

unsafe fn input<'a>(ptr: *const u8, len: usize, max: usize) -> Option<&'a [u8]> {
    if ptr.is_null() || len > max || len > isize::MAX as usize {
        return None;
    }
    Some(unsafe { core::slice::from_raw_parts(ptr, len) })
}

export! { engine;
    fn pp_max_image() -> usize;
}

#[unsafe(no_mangle)]
extern "C" fn pp_offline(local_ms: i64, out: &mut MaybeUninit<[u8; 4]>) {
    out.write(engine::offline(local_ms));
}

#[cfg(not(target_os = "none"))]
export! { engine;
    fn pp_duration_ds(seconds: f64) -> u16;
}

#[cfg(not(any(target_os = "none", target_arch = "wasm32")))]
use engine::{Assignment, Cue};
#[cfg(not(any(target_os = "none", target_arch = "wasm32")))]
#[unsafe(no_mangle)]
unsafe extern "C" fn pp_encode(
    revision: u64,
    assignments: *const Assignment,
    assignment_count: usize,
    timeline: *const Cue,
    cue_count: usize,
    out: *mut u8,
    capacity: usize,
) -> usize {
    if assignments.is_null() || timeline.is_null() || out.is_null() || !timeline.is_aligned() {
        return 0;
    }
    let Some(size) = engine::encoded_size(assignment_count, cue_count) else {
        return 0;
    };
    if size > capacity {
        return 0;
    }
    let assignments = unsafe { core::slice::from_raw_parts(assignments, assignment_count) };
    let timeline = unsafe { core::slice::from_raw_parts(timeline, cue_count) };
    let output = unsafe { core::slice::from_raw_parts_mut(out.cast::<MaybeUninit<u8>>(), size) };
    engine::pp_encode(revision, assignments, timeline, output).map_or(0, |image| image.len())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_length(p: *const u8, n: usize) -> u32 {
    let bytes = unsafe { input(p, n, engine::pp_max_image()) }.unwrap_or_default();
    engine::pp_length(bytes)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_cue_ms(p: *const u8, n: usize, index: usize) -> u32 {
    let bytes = unsafe { input(p, n, engine::pp_max_image()) }.unwrap_or_default();
    engine::pp_cue_ms(bytes, index)
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_place(p: *const u8, n: usize, mac: &[u8; 6]) -> *const u8 {
    let bytes = unsafe { input(p, n, engine::pp_max_image()) }.unwrap_or_default();
    engine::pp_place(bytes, mac).map_or(core::ptr::null(), |xy| xy.as_ptr())
}

#[unsafe(no_mangle)]
unsafe extern "C" fn pp_color(
    p: *const u8,
    n: usize,
    x: u8,
    y: u8,
    t: u32,
    out: &mut MaybeUninit<[u8; 4]>,
) {
    let bytes = unsafe { input(p, n, engine::pp_max_image()) }.unwrap_or_default();
    out.write(engine::pp_color(bytes, x, y, t));
}

#[cfg(not(target_arch = "wasm32"))]
mod strings {
    use core::ffi::{CStr, c_char};
    use core::marker::PhantomData;
    use core::ptr::NonNull;

    // C lends a NUL-terminated string for the duration of the call.
    // Option<CStrRef> uses the null pointer for an absent field.
    #[repr(transparent)]
    #[derive(Clone, Copy)]
    pub struct CStrRef<'a>(NonNull<c_char>, PhantomData<&'a CStr>);

    impl<'a> CStrRef<'a> {
        pub fn get(self) -> &'a CStr {
            unsafe { CStr::from_ptr(self.0.as_ptr()) }
        }
    }
}

#[cfg(not(target_arch = "wasm32"))]
unsafe fn output<'a>(ptr: *mut MaybeUninit<u8>, len: usize) -> &'a mut [MaybeUninit<u8>] {
    if ptr.is_null() || len > isize::MAX as usize {
        return &mut [];
    }
    unsafe { core::slice::from_raw_parts_mut(ptr, len) }
}

#[cfg(not(target_arch = "wasm32"))]
mod boot;

#[cfg(not(target_arch = "wasm32"))]
mod poll;

#[cfg(not(target_arch = "wasm32"))]
mod stand;

#[cfg(not(target_arch = "wasm32"))]
mod updates;
