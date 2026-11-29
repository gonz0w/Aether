// SPDX-License-Identifier: BSD-2-Clause
//! Actual query stream-owner creation replies for the C boundary control.
use fork_streams::{Caller, Outcome, SessionPipe, State};
/// # Safety
/// Output is one exclusive writable32-byte record in the synchronous C fixture.
/// Native transport and process admission are recorded leaf observations.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn aefd_query_owner_pipe(object: u32, out: *mut u8) -> i64 {
    if object >= 4 || out.is_null() {
        return -22;
    }
    let mut owner = match State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())) {
        Ok(state) => state,
        Err(code) => return i64::from(code),
    };
    let mut request = [0; 32];
    request[..4].copy_from_slice(&82u32.to_le_bytes());
    request[4..8].copy_from_slice(&0x76050001u32.to_le_bytes());
    request[8..12].copy_from_slice(&1u32.to_le_bytes());
    let mut result = [0; 32];
    for _ in 0..=object {
        result = match owner.request(Caller::Parent, &request, |_, _| {
            panic!("unexpected console")
        }) {
            Outcome::Reply(reply) => reply,
            Outcome::Pending => return -11,
        };
        if result[..4] != [0; 4] {
            return -5;
        }
    }
    // SAFETY: C supplies the complete disjoint destination described above.
    unsafe {
        out.copy_from_nonoverlapping(result.as_ptr(), result.len());
    }
    0
}
