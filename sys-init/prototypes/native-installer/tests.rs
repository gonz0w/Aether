// SPDX-License-Identifier: BSD-2-Clause
//! Exercise the actual paired owner with deterministic ABI22 replies.
use super::*;
use std::cell::RefCell;

#[derive(Default)]
struct Fixture {
    deny: bool,
    #[cfg(storage_inventory)]
    inspection_closed: bool,
    #[cfg(storage_inventory)]
    unavailable: bool,
    #[cfg(storage_inventory)]
    sent: u64,
    timeout: bool,
    failed_close: bool,
    stopped: bool,
    creates: u64,
    closed: Vec<u64>,
    reclaimed: bool,
}

thread_local! { static VM: RefCell<Fixture> = RefCell::default(); }

pub fn call(op: u64, cap: u64, a: u64, b: u64, _: u64, d: u64, e: u64) -> (i64, u64, u64) {
    VM.with_borrow_mut(|vm| {
        match op {
            #[cfg(storage_inventory)]
            0x27010 => {
                assert_eq!(cap, 0xf102);
                if vm.inspection_closed {
                    return (-9, 0, 0);
                }
                assert_eq!(b, 112);
                return (if vm.unavailable { -5 } else { 112 }, 0, 0);
            }
            #[cfg(storage_inventory)]
            0x27011 => {
                assert_eq!(cap, 0xf102);
                assert!(!vm.inspection_closed);
                vm.inspection_closed = true;
            }
            #[cfg(storage_inventory)]
            0x24002 => {
                assert_eq!(cap, 11);
                assert!((1..=16).contains(&b));
                let n = b.min(5);
                vm.sent += n;
                return (n as i64, 0, 0);
            }
            0x24000 => {
                #[cfg(storage_inventory)]
                assert!(vm.inspection_closed);
                vm.creates += 1;
                return (vm.creates as i64, vm.creates + 10, 0);
            }
            0x23002 => {
                assert_eq!((cap, a, b, d, e), (0xa001, 0xc001, 0, 1, 12));
                return (if vm.deny { -13 } else { CHILD as i64 }, 0, 0);
            }
            0x2a000 => {
                #[cfg(storage_inventory)]
                assert_eq!(vm.sent, 112);
                return (0, 1, 1);
            }
            0x24001 if vm.timeout => return (-11, 0, 0),
            0x24001 => return (0, 0, 0),
            0x26000 => return (-11, 0, 0),
            0x2a001 => return (-110, 1, 2000),
            0x20001 => {
                assert_eq!(cap, CHILD);
                if vm.reclaimed {
                    return (-9, 0, 0);
                }
                if vm.stopped {
                    return (144, 0, 3);
                }
                if !vm.timeout {
                    return (1, 0, 1);
                }
            }
            0x20007 => {
                assert!(vm.timeout && !vm.stopped);
                vm.stopped = true;
            }
            0x24003 => {
                vm.closed.push(cap);
                if vm.failed_close {
                    return (-9, 0, 0);
                }
            }
            0x20002 => {
                assert_eq!(vm.closed, [11, 2]);
                assert!(!vm.reclaimed && !vm.deny);
                vm.reclaimed = true;
            }
            _ => panic!("unexpected operation {op:x}"),
        }
        (0, 0, 0)
    })
}

#[test]
fn denied_launch_releases_all_four_ends() {
    VM.with_borrow_mut(|vm| vm.deny = true);
    assert_eq!(session(), Ok(false));
    VM.with_borrow(|vm| {
        assert_eq!(vm.closed, [11, 1, 12, 2]);
        assert!(!vm.reclaimed);
    });
}

#[test]
fn early_clean_exit_is_not_cancellation() {
    assert_eq!(session(), Ok(false));
    VM.with_borrow(|vm| assert!(vm.reclaimed && !vm.stopped));
}

#[test]
fn missing_input_stops_and_collects() {
    VM.with_borrow_mut(|vm| vm.timeout = true);
    assert_eq!(session(), Ok(false));
    VM.with_borrow(|vm| assert!(vm.stopped && vm.reclaimed));
}

#[test]
fn uncertain_close_stops_cleanup() {
    VM.with_borrow_mut(|vm| vm.failed_close = true);
    assert_eq!(session(), Err(()));
    VM.with_borrow(|vm| assert!(vm.closed == [11] && !vm.reclaimed));
}

#[cfg(storage_inventory)]
#[test]
fn failed_inspection_closes_before_any_launch() {
    VM.with_borrow_mut(|vm| vm.unavailable = true);
    assert_eq!(session(), Err(()));
    VM.with_borrow(|vm| assert!(vm.inspection_closed && vm.creates == 0));
}
