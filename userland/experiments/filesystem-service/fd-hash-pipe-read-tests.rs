// SPDX-License-Identifier: BSD-2-Clause
//! Host-only bridge from the real C frame to the unchanged Rust stream owner.
#![no_std]
use fork_streams::{Caller, Outcome, SessionPipe, State};
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    loop {
        core::hint::spin_loop();
    }
}
fn frame(op: u32, reference: u32, selector: u32, count: u32) -> [u8; 32] {
    let mut raw = [0; 32];
    for (at, value) in [(0, op), (4, reference), (8, selector), (12, count)] {
        raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
    }
    raw
}
fn word(raw: &[u8; 32], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn request(state: &mut State, raw: &[u8; 32]) -> Result<[u8; 32], i64> {
    match state.request(Caller::Parent, raw, |_, _| panic!("unexpected console")) {
        Outcome::Reply(reply) => Ok(reply),
        Outcome::Pending => Err(-11),
    }
}
/// # Safety
/// The serialized C fixture supplies disjoint readable/writable32-byte spans.
/// Each call owns a fresh pipe state; no native or cross-call lifetime is claimed.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn hash_pipe_read_test(
    raw: *const u8,
    output: *mut u8,
    available: u32,
) -> i64 {
    if raw.is_null() || output.is_null() || !matches!(available, 0 | 3) {
        return -22;
    }
    // SAFETY: synchronous exclusive spans under the fixture contract above.
    let raw = unsafe { &*raw.cast::<[u8; 32]>() };
    let run = || -> Result<[u8; 32], i64> {
        let selector = word(raw, 8);
        if !matches!(selector, 3 | 5) {
            return Err(-22);
        }
        let mut state = State::new([None; 3], [SessionPipe::new(), SessionPipe::new()])
            .map_err(i64::from)?;
        let create = frame(82, 0x76050001, 1, 0);
        let mut created = request(&mut state, &create)?;
        if selector == 5 {
            created = request(&mut state, &create)?;
        }
        if word(&created, 0) != 0 {
            return Err(-5);
        }
        let writer = word(&created, 12);
        let writer_selector = word(&created, 20);
        if available != 0 {
            let mut write = frame(2, writer, writer_selector, available);
            write[16..19].copy_from_slice(b"mk\n");
            if word(&request(&mut state, &write)?, 0) != available {
                return Err(-5);
            }
        }
        if word(&request(&mut state, &frame(3, writer, writer_selector, 0))?, 0) != 0 {
            return Err(-5);
        }
        request(&mut state, raw)
    };
    match run() {
        Ok(reply) => {
            // SAFETY: the writable32-byte output is disjoint from the input.
            unsafe { output.copy_from_nonoverlapping(reply.as_ptr(), reply.len()) };
            0
        }
        Err(code) => code,
    }
}
