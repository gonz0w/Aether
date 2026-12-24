// SPDX-License-Identifier: BSD-2-Clause
#[allow(dead_code)]
#[path = "../../../sys-init/prototypes/native-filesystem-session/desktop_socket.rs"]
mod desktop_socket;
use desktop_socket::{Socket, X_SERVER};
extern "C" {
    fn trace(owner: *mut core::ffi::c_void, exhaust: i32) -> i32;
}
#[no_mangle]
extern "C" fn respond(owner: &mut Socket, request: &[u8; 32], reply: &mut [u8; 32]) {
    *reply = owner.request(X_SERVER, request);
    let result = i32::from_le_bytes(reply[..4].try_into().unwrap());
    let (operation, expected) = match request[4] {
        1 => ("socket", 1),
        16 => ("unlink", -2),
        2 => ("bind", 0),
        3 => ("listen", 0),
        _ => panic!("unexpected operation"),
    };
    eprintln!("{operation} result={result}");
    assert_eq!(result, expected);
}

fn main() {
    let mut owner = Socket::default();
    owner.admit(X_SERVER, 10).unwrap();
    let exhaust = std::env::args().len() > 1;
    // The synchronous C fixture borrows this owner only during trace.
    // Each callback receives distinct, complete request and reply frames.
    assert_eq!(
        unsafe { trace(core::ptr::from_mut(&mut owner).cast(), exhaust as i32) },
        1
    );
    assert_eq!(owner.listening(X_SERVER), !exhaust);
    owner.retire(X_SERVER);
    assert!(!owner.listening(X_SERVER));
}
