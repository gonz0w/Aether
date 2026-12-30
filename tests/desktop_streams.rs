// SPDX-License-Identifier: BSD-2-Clause
//! Single-thread host fixture. One real C adapter and wire-driven peers.
#[path = "../sys-init/prototypes/native-filesystem-session/desktop_socket.rs"]
mod desktop_socket;
use desktop_socket::{GO_CLIENT, Socket, TERMINAL_A, TERMINAL_B, X_SERVER};
use std::cell::{Cell, RefCell};

const MODULE: usize = 1;
const X: &[u8] = b"/tmp/X0";
const COMMAND: &[u8] = b"/tmp/f";
thread_local! {
    static OWNER: RefCell<Socket> = RefCell::new(Socket::default());
    static HANDLE: Cell<u32> = const { Cell::new(0) };
}

unsafe extern "C" {
    fn terminal_open();
    fn terminal_fill();
    fn terminal_resume();
    fn terminal_lost();
    fn terminal_fresh();
}

fn result(reply: &[u8; 32]) -> i32 {
    i32::from_le_bytes(reply[..4].try_into().unwrap())
}

// The adapter provides distinct 32-byte request and response arrays for
// this synchronous call. Role and generation come from the fixture only.
#[unsafe(no_mangle)]
extern "C" fn terminal_frame(request: &[u8; 32], reply: &mut [u8; 32]) {
    OWNER.with_borrow_mut(|s| {
        assert!(s.current(TERMINAL_A, 101));
        *reply = s.request(TERMINAL_A, request);
        if request[4] == 1 {
            assert!(result(reply) > 0);
            HANDLE.set(result(reply) as u32);
        }
    });
}

fn frame(role: usize, op: u32, handle: u32, count: u32, data: &[u8]) -> [u8; 32] {
    let mut raw = [0; 32];
    for (dst, word) in raw.chunks_exact_mut(4).zip([0x534b, op, handle, count]) {
        dst.copy_from_slice(&word.to_le_bytes());
    }
    raw[16..16 + data.len()].copy_from_slice(data);
    OWNER.with_borrow_mut(|s| s.request(role, &raw))
}

fn call(role: usize, op: u32, handle: u32, count: u32) -> i32 {
    result(&frame(role, op, handle, count, &[]))
}

fn data(role: usize, op: u32, handle: u32, bytes: &[u8]) -> i32 {
    result(&frame(role, op, handle, bytes.len() as u32, bytes))
}

fn token(value: i32) -> u32 {
    assert!(value > 0);
    value as u32
}

fn listen(role: usize, name: &[u8]) -> u32 {
    let h = token(call(role, 1, 16, 0));
    assert_eq!(data(role, 2, h, name), 0);
    assert_eq!(call(role, 3, h, 2), 0);
    assert!(OWNER.with_borrow(|s| s.listening(role)));
    h
}

fn read(role: usize, handle: u32, count: u32, expected: &[u8]) {
    let reply = frame(role, 7, handle, count, &[]);
    assert_eq!(result(&reply), expected.len() as i32);
    assert_eq!(&reply[16..16 + expected.len()], expected);
    assert!(reply[16 + expected.len()..].iter().all(|&b| b == 0));
}

fn setup(epoch: u64) -> (u32, u32) {
    assert_eq!(call(TERMINAL_A, 1, 16, 0), -13);
    OWNER.with_borrow_mut(|s| {
        s.inherit();
        s.exec();
        for role in [X_SERVER, GO_CLIENT, TERMINAL_A, TERMINAL_B] {
            s.admit(role, epoch).unwrap();
            assert!(!s.current(role, epoch - 1));
        }
    });
    (listen(X_SERVER, X), listen(MODULE, COMMAND))
}

fn main() {
    let (x, command) = setup(101);
    // All C calls here use a single live host adapter, no shared pointers
    // between calls and no outstanding borrow of the socket owner.
    unsafe { terminal_open() };
    let old = HANDLE.get();
    let server = token(call(X_SERVER, 5, x, 17));
    assert_eq!(call(TERMINAL_B, 7, old, 1), -9);
    unsafe { terminal_fill() };

    // Keep the X queue full while the independent command peer makes progress.
    let go = token(call(GO_CLIENT, 1, 16, 0));
    assert_eq!(data(GO_CLIENT, 4, go, X), -13);
    assert_eq!(data(GO_CLIENT, 4, go, COMMAND), 0);
    let module = token(call(MODULE, 5, command, 17));
    assert_eq!(data(GO_CLIENT, 6, go, b"0123456789abcdef"), 16);
    assert_eq!(data(GO_CLIENT, 6, go, b"!"), -11);
    read(MODULE, module, 16, b"0123456789abcdef");
    assert_eq!(data(MODULE, 6, module, b"reply"), 5);
    assert_eq!(call(X_SERVER, 17, server, 0), 16);
    read(X_SERVER, server, 3, b"012");
    unsafe { terminal_resume() };
    read(X_SERVER, server, 16, b"3456789abcdefABC");
    read(X_SERVER, server, 16, b"DEFGHIJKLMNOPxyz");
    assert_eq!(call(X_SERVER, 7, server, 1), -11);

    // Drop the accepted peer mid-frame. Drain exactly the queued prefix.
    assert_eq!(data(X_SERVER, 6, server, b"tail"), 4);
    assert_eq!(call(X_SERVER, 8, server, 0), 0);
    unsafe {
        terminal_lost();
        terminal_open();
    }
    let fresh = HANDLE.get();
    assert_ne!(fresh, old);
    let replacement = token(call(X_SERVER, 5, x, 17));
    assert_ne!(replacement, server);
    assert_eq!(data(TERMINAL_A, 6, old, b"stale"), -9);
    assert_eq!(call(X_SERVER, 7, server, 1), -9);
    unsafe { terminal_fresh() };
    read(X_SERVER, replacement, 16, b"new");
    read(X_SERVER, replacement, 16, b"");
    assert_eq!(call(X_SERVER, 8, replacement, 0), 0);

    // Lose the whole X server with one accepted and one pending client.
    let a = token(call(TERMINAL_A, 1, 16, 0));
    let b = token(call(TERMINAL_B, 1, 16, 0));
    assert_eq!(data(TERMINAL_A, 4, a, X), 0);
    let active = token(call(X_SERVER, 5, x, 17));
    assert_eq!(data(TERMINAL_B, 4, b, X), 0);
    assert_eq!(data(TERMINAL_B, 6, b, b"discard"), 7);
    assert_eq!(data(X_SERVER, 6, active, b"last"), 4);
    OWNER.with_borrow_mut(|s| s.retire(X_SERVER));
    assert_eq!(call(X_SERVER, 9, active, 0), -13);
    read(TERMINAL_A, a, 16, b"last");
    for (role, h) in [(TERMINAL_A, a), (TERMINAL_B, b)] {
        assert_eq!(call(role, 9, h, 0), 17);
        read(role, h, 1, b"");
        assert_eq!(data(role, 6, h, b"!"), -32);
    }
    // A command reply survives X retirement and drains once after module
    // peer loss. Reusing both descriptor numbers must not revive either handle.
    assert_eq!(call(MODULE, 8, module, 0), 0);
    read(GO_CLIENT, go, 16, b"reply");
    read(GO_CLIENT, go, 16, b"");
    assert_eq!(data(GO_CLIENT, 6, go, b"!"), -32);
    assert_eq!(call(GO_CLIENT, 8, go, 0), 0);
    let query = token(call(GO_CLIENT, 1, 16, 0));
    assert_eq!(data(GO_CLIENT, 4, query, COMMAND), 0);
    let responder = token(call(MODULE, 5, command, 17));
    assert_eq!(call(GO_CLIENT, 7, go, 1), -9);
    assert_eq!(call(MODULE, 9, module, 0), -9);
    assert_eq!(call(GO_CLIENT, 7, query, 16), -11);
    assert_eq!(data(GO_CLIENT, 6, query, b"next"), 4);
    read(MODULE, responder, 16, b"next");
    OWNER.with_borrow_mut(|s| {
        assert_eq!(s.restart(), Err(-16));
        for role in 0..6 {
            s.retire(role);
        }
        s.restart().unwrap();
    });
    let (next, _) = setup(102);
    assert_ne!(next, x);
    let client = token(call(TERMINAL_B, 1, 16, 0));
    assert_eq!(data(TERMINAL_B, 4, client, X), 0);
    let peer = token(call(X_SERVER, 5, next, 17));
    assert_eq!(call(TERMINAL_B, 7, b, 1), -9);
    assert_eq!(call(X_SERVER, 7, peer, 16), -11);
    assert_eq!(data(TERMINAL_B, 6, client, b"fresh"), 5);
    read(X_SERVER, peer, 16, b"fresh");
    OWNER.with_borrow_mut(|s| {
        for role in 0..6 {
            s.retire(role);
        }
        s.restart().unwrap();
    });
    println!("PASS visible streams: pressure, interruption, isolation, reconnect, retirement");
}
