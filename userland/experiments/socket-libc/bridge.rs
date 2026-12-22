// SPDX-License-Identifier: BSD-2-Clause
//! Host-only authenticated transport fixture, never linked into a guest.
#![allow(dead_code)]
#[path = "../../../user/native-connections/pipe.rs"]
mod pipe;
#[path = "../../../user/native-connections/socketpair.rs"]
mod socketpair;
use pipe::Caller;
use std::ffi::c_void;
#[repr(C)]
struct Request {
    operation: u32,
    handle: u64,
    bytes: *mut u8,
    length: usize,
}
#[repr(C)]
struct Reply {
    handles: [u64; 2],
    count: usize,
}
#[path = "../../../user/native-connections/socket_dispatch.rs"]
mod socket_dispatch;
use socket_dispatch::Owner as Dispatcher;
struct Owner {
    dispatcher: Dispatcher,
    caller: Caller,
}
unsafe extern "C" fn exchange(raw: *mut c_void, frame: *mut [u8; 32]) -> i32 {
    // SAFETY: the synchronous C transport exclusively borrows the test
    // owner and a distinct initialized 32-byte frame until this call returns.
    let owner = unsafe { &mut *raw.cast::<Owner>() };
    let frame = unsafe { &mut *frame };
    *frame = owner.dispatcher.request(owner.caller, frame);
    1
}
#[repr(C)]
struct Wire {
    channel: *mut c_void,
    exchange: unsafe extern "C" fn(*mut c_void, *mut [u8; 32]) -> i32,
    poisoned: u32,
}
unsafe extern "C" {
    fn aesp_wire_call(raw: *mut c_void, req: *const Request, reply: *mut Reply) -> i32;
}
unsafe extern "C" fn dispatch(raw: *mut c_void, req: *const Request, reply: *mut Reply) -> i32 {
    let mut wire = Wire {
        channel: raw,
        exchange,
        poisoned: 0,
    };
    // SAFETY: the C caller supplied live request and reply storage. The
    // serializer completes synchronously and retains no borrowed pointers.
    unsafe { aesp_wire_call((&mut wire as *mut Wire).cast(), req, reply) }
}
#[unsafe(no_mangle)]
unsafe extern "C" fn aesp_test_control(raw: *mut c_void, action: u32) -> i32 {
    // SAFETY: only the single-threaded test invokes these controls between
    // exchanges, with the same live owner supplied by main.
    let owner = unsafe { &mut *raw.cast::<Owner>() };
    match action {
        0 => {
            owner.dispatcher.stopped(Caller::Parent);
        }
        1 => {
            assert!(owner.dispatcher.admit(Caller::Parent));
        }
        2 => owner.caller = Caller::Child(1),
        3 => owner.caller = Caller::Parent,
        4 => return i32::from(owner.dispatcher.is_clean()),
        _ => panic!("invalid fixture control"),
    }
    0
}
unsafe extern "C" {
    fn aesp_test_run(
        owner: *mut c_void,
        callback: unsafe extern "C" fn(*mut c_void, *const Request, *mut Reply) -> i32,
    ) -> i32;
}
fn main() {
    let mut owner = Owner {
        dispatcher: Dispatcher::new(415),
        caller: Caller::Parent,
    };
    assert_eq!(
        unsafe { aesp_test_run((&mut owner as *mut Owner).cast(), dispatch) },
        0
    );
    assert!(owner.dispatcher.is_clean());
    println!("libc connected-pair host checks passed");
}
