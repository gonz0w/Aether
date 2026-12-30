// SPDX-License-Identifier: BSD-2-Clause
//! Isolated dispatcher preflight linked into the private drawing client.
//! Synthetic roles exercise dispatch policy. No kernel operation is permitted.
use super::*;

#[derive(Clone)]
struct NoKernel;
impl af07_transport::Kernel for NoKernel {
    fn transfer(&mut self, _: u64, _: &mut [u8], _: bool) -> i64 {
        panic!("diagnostic IO")
    }
    fn wait(&mut self, _: u64) -> i64 {
        panic!("diagnostic wait")
    }
    fn close(&mut self, _: u64) -> i64 {
        panic!("diagnostic close")
    }
}
impl Control for NoKernel {
    fn park_events(&mut self, _: u64, _: Option<Deadline>) -> (i64, u64, u64) {
        panic!("diagnostic park")
    }
    fn ctl(&mut self, _: u64, _: u64, _: u64) -> (i64, u64, u64) {
        panic!("diagnostic control")
    }
    fn engine(&mut self, _: u64, _: u64) -> i64 {
        panic!("diagnostic engine")
    }
    fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 {
        panic!("diagnostic delegate")
    }
    fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
        panic!("diagnostic launch")
    }
    fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 {
        panic!("diagnostic copy")
    }
    fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 {
        panic!("diagnostic serial")
    }
    fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
        panic!("diagnostic exec")
    }
    fn receipt(&mut self, _: u64) -> (i64, u64, u64) {
        panic!("diagnostic receipt")
    }
    fn publish(&mut self, _: u64, _: u64) -> i64 {
        panic!("diagnostic publish")
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn candidate_streams() -> i32 {
    let Ok(mut owner) = Runtime::new(NoKernel) else {
        return 1;
    };
    let expected = live_streams::Report {
        x11_capacity: 32,
        command_capacity: 16,
        partial_write: 3,
        retired_roles: 6,
    };
    if live_streams::exercise(&mut owner) != Ok(expected) {
        return 2;
    }
    if live_streams::exercise(&mut owner) != Err(-5) {
        return 3;
    }
    0
}

#[cfg(test)]
#[test]
fn candidate_dispatcher_matches_the_reviewed_oracle() {
    unsafe extern "C" {
        fn candidate_seat() -> i32;
    }
    assert_eq!(candidate_streams(), 0);
    assert_eq!(unsafe { candidate_seat() }, 0);
    assert_eq!(candidate_streams(), 0);
    assert_eq!(unsafe { candidate_seat() }, 0);
}
