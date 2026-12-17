// SPDX-License-Identifier: BSD-2-Clause
//! Exercise the actual Owner cleanup reserve with controlled kernel replies.
use super::*;
use af07_transport::Kernel;
use std::{boxed::Box, cell::RefCell, rc::Rc, vec::Vec};

const ENGINE: u64 = 0xb0000101;
#[derive(Default)]
struct Trace {
    calls: Vec<u64>,
    output: Vec<u8>,
    reclaim: i64,
    stale: i64,
    serial_error: bool,
}
#[derive(Clone)]
struct Native(Rc<RefCell<Trace>>);
impl Kernel for Native {
    fn transfer(&mut self, _: u64, _: &mut [u8], _: bool) -> i64 {
        unreachable!()
    }
    fn wait(&mut self, _: u64) -> i64 {
        unreachable!()
    }
    fn close(&mut self, _: u64) -> i64 {
        unreachable!()
    }
}
impl Control for Native {
    fn observe_events(&mut self) -> Status {
        (0, 1, 100)
    }
    fn park_events(&mut self, _: u64, _: Option<Deadline>) -> Status {
        unreachable!()
    }
    fn ctl(&mut self, op: u64, handle: u64, arg: u64) -> Status {
        let mut trace = self.0.borrow_mut();
        trace.calls.push(op);
        match (op, handle, arg) {
            (0x20007, ENGINE, 0) | (0x26002, 0xf001, 0) | (0x100e7, 125, 0) => (0, 0, 0),
            (0x20001, ENGINE, 0) if trace.calls.len() == 2 => (144, 1, 3),
            (0x20002, ENGINE, 0) => (trace.reclaim, 0, 0),
            (0x20001, ENGINE, 0) => (trace.stale, 0, 0),
            _ => panic!("unexpected control {op:x} {handle:x} {arg:x}"),
        }
    }
    fn serial(&mut self, writing: bool, data: &mut [u8]) -> i64 {
        assert!(writing && (1..=16).contains(&data.len()));
        let mut trace = self.0.borrow_mut();
        trace.calls.push(0);
        if trace.serial_error {
            return -5;
        }
        trace.output.extend_from_slice(data);
        data.len() as i64
    }
    fn engine(&mut self, _: u64, _: u64) -> i64 {
        unreachable!()
    }
    fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 {
        unreachable!()
    }
    fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
        unreachable!()
    }
    fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 {
        unreachable!()
    }
    fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
        unreachable!()
    }
    fn receipt(&mut self, _: u64) -> Status {
        unreachable!()
    }
    fn publish(&mut self, _: u64, _: u64) -> i64 {
        unreachable!()
    }
}
impl AppControl for Native {
    fn launch_query(&mut self, _: &[u8; owner_control::QUERY_LAUNCH_BYTES], _: u64, _: u64) -> i64 {
        unreachable!()
    }
    fn launch_app(&mut self, _: &[u8; 320], _: u64, _: u64) -> i64 {
        unreachable!()
    }
}

fn contain(reclaim: i64, stale: i64, reserve: u32, serial_error: bool) -> Vec<u8> {
    let trace = Rc::new(RefCell::new(Trace {
        reclaim,
        stale,
        serial_error,
        ..Trace::default()
    }));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(
        &mut slot,
        Native(trace.clone()),
        Payload {
            image: b"elf",
            installed: b"elf",
            wc_image: b"wc",
            wc_installed: b"wc",
            tools_image: b"pair",
            tools_installed: b"pair",
        },
    )
    .unwrap();
    r.engine = ENGINE;
    r.failure = Some(Failure {
        code: -5,
        phase: RunPhase::Root,
        tick: 9,
        requests: 7,
        left: 20,
    });
    r.budget.reserve = reserve;
    assert_eq!(r.contain(), Err(-5));
    let trace = trace.borrow();
    assert_eq!(r.contain(), Err(-5));
    let calls = &trace.calls;
    assert!(calls.len() <= reserve as usize);
    let cleanup = if reclaim == 0 { 4 } else { 3 };
    assert_eq!(
        calls[..cleanup],
        [0x20007, 0x20001, 0x20002, 0x20001][..cleanup]
    );
    assert_eq!(calls[calls.len() - 2..], [0x26002, 0x100e7]);
    assert!(calls[cleanup..calls.len() - 2].iter().all(|op| *op == 0));
    if serial_error {
        assert_eq!(calls.len(), cleanup + 3);
    }
    trace.output.clone()
}

#[test]
fn development_reclaim_requires_success_and_stale_handle() {
    for (reclaim, stale, expected) in [
        (0, -9, "FS RECLAIMED"),
        (-16, -9, "FS UNCERTAIN"),
        (0, 0, "FS UNCERTAIN"),
        (0, -5, "FS UNCERTAIN"),
    ] {
        let output = contain(reclaim, stale, 12, false);
        let text = core::str::from_utf8(&output).unwrap();
        assert!(text.starts_with("AETHER HASH FAIL v=1 c=-5 p=root "));
        assert_eq!(text.lines().nth(1), Some(expected));
    }
}
#[test]
fn development_cleanup_protects_console_and_fault_before_diagnostics() {
    assert!(contain(0, -9, 6, false).is_empty());
    assert!(contain(0, -9, 12, true).is_empty());
}
