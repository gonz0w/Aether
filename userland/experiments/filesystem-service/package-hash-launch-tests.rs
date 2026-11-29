// SPDX-License-Identifier: BSD-2-Clause
//! Final result consumers use actual policy; no fake OpenZFS/runtime claim.
use super::*;
use std::{cell::RefCell, vec::Vec};
#[derive(Default)]
struct Case {
    mutation: Option<u64>,
    requests: Option<u64>,
    corrupt: u8,
    closes: Vec<u64>,
}
std::thread_local! {static CASE:RefCell<Case>=RefCell::new(Case::default());}
pub unsafe fn getauxval(_: usize) -> usize {
    0
}
pub unsafe fn close(token: u64) -> i64 {
    CASE.with(|s| s.borrow_mut().closes.push(token));
    0
}
fn receipt() -> BootstrapReceipt {
    BootstrapReceipt {
        provider: 1,
        returned: 1,
        returned_txg: 800,
        returned_state: 2,
        provider_txg: 800,
        provider_state: 2,
        ..BootstrapReceipt::default()
    }
}
fn healthy() -> HomeResult {
    let mut h = HomeResult {
        flags: CALLBACK | ENTRY | ACCEPTED | CLOSE_ATTEMPTED | ACTIVATION,
        service: ServiceResult {
            ready: 1,
            requests: 200,
            ..ServiceResult::default()
        },
        ..HomeResult::initial()
    };
    if !cfg!(fs_package_hash_cold) {
        h.flags |= ORDERED;
        h.mkdir = receipt();
        h.mutation_attempts = result::hash_seed_mutations();
        h.service.state = 2;
        h.service.txg = 900;
        h.service.bytes_staged = 6;
    }
    h
}
pub unsafe fn aether_fs_home_engine_run(_: u64, pointer: *mut HomeLaunchState) -> i32 {
    // SAFETY: actual run supplies one initialized exclusive live carrier.
    let s = unsafe { &mut *pointer };
    s.phases = FINISHED;
    s.home = healthy();
    CASE.with(|c| {
        let c = c.borrow();
        if let Some(n) = c.mutation {
            s.home.mutation_attempts = n;
        }
        if let Some(n) = c.requests {
            s.home.service.requests = n;
        }
        match c.corrupt {
            0 => {}
            1 => s.home.service.reader_close = -5,
            2 => s.home.service.writer_close = -5,
            3 => s.home.service.ready = 0,
            4 => s.home.service.stop = 2,
            5 => s.home.service.error = -5,
            6 => s.home.create = receipt(),
            7 => s.home.flags ^= ORDERED,
            8 => s.home.flags &= !CALLBACK,
            9 => s.home.flags &= !CLOSE_ATTEMPTED,
            10 => s.phases = FINISHED - 1,
            11 => s.home.version = 2,
            12 => s.home.service.state = 3,
            _ => panic!("test case"),
        }
    });
    0
}
#[allow(clippy::too_many_arguments)]
pub unsafe fn aether_fs_home_run(
    _: *mut c_void,
    _: *const u8,
    _: usize,
    _: u64,
    _: u64,
    _: u64,
    _: u64,
    _: *mut HomeResult,
    _: usize,
) -> i32 {
    panic!("callback not selected by final consumer tests")
}
fn state() -> HomeLaunchState {
    HomeLaunchState {
        version: 1,
        bytes: 384,
        reader: 0x10001,
        writer: 0x20002,
        home: HomeResult::initial(),
        ..HomeLaunchState::default()
    }
}
#[test]
fn final_seed_or_cold_requires_exact_effects_and_all_cleanup() {
    let expected = if cfg!(fs_package_hash_cold) {
        0
    } else {
        result::hash_seed_mutations()
    };
    for attempts in [0, 1, 17, expected, 67, 68, u64::MAX] {
        CASE.with(|c| {
            *c.borrow_mut() = Case {
                mutation: Some(attempts),
                ..Case::default()
            }
        });
        assert_eq!(
            run(&mut state()),
            if attempts == expected { 0 } else { 5 },
            "HASH_FINAL_COUNT:{attempts}"
        );
    }
    for corrupt in 1..=12 {
        CASE.with(|c| {
            *c.borrow_mut() = Case {
                corrupt,
                ..Case::default()
            }
        });
        assert_eq!(run(&mut state()), 5, "HASH_FINAL_CLEAN:{corrupt}");
    }
    for requests in [0, 1, 96, 97, 255, 256, 257, u64::MAX] {
        CASE.with(|c| {
            *c.borrow_mut() = Case {
                requests: Some(requests),
                ..Case::default()
            }
        });
        let valid = (1..=256).contains(&requests)
            && expected <= usize::from(!cfg!(fs_package_hash_cold)) as u64 + requests;
        assert_eq!(
            run(&mut state()),
            if valid { 0 } else { 5 },
            "HASH_REQUEST_BOUND:{requests}"
        );
    }
}
