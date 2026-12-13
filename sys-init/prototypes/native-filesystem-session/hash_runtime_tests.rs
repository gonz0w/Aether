// SPDX-License-Identifier: BSD-2-Clause
//! Actual Runtime controls over recorded native leaves; no native I/O claim.
use super::*;
use af07_transport::Kernel;
use std::{boxed::Box, cell::RefCell, rc::Rc, vec, vec::Vec};
#[derive(Default)]
struct Calls {
    ctl: Vec<(u64, u64, u64)>,
    output: Vec<u8>,
    terminal: Option<Status>,
    closes: Vec<u64>,
    close_error: i64,
    transfer_error: i64,
    serial: Vec<u8>,
    serial_result: Option<i64>,
    serial_calls: Vec<(usize, usize)>,
    observed: Status,
    parked: Option<Status>,
    provision: bool,
    pairs: u32,
    engine_stopped: bool,
    engine_reclaimed: bool,
    input: Vec<u8>,
    input_at: usize,
    after_greetings: Option<Status>,
    process_pairs: u32,
    app_result: i64,
    app_calls: Vec<([u8; 320], u64, u64)>,
    receipts: Vec<u64>,
    receipt: Option<Status>,
}
#[derive(Clone, Default)]
struct Mock(Rc<RefCell<Calls>>);
impl Kernel for Mock {
    fn transfer(&mut self, _: u64, bytes: &mut [u8], writing: bool) -> i64 {
        if self.0.borrow().transfer_error != 0 {
            return self.0.borrow().transfer_error;
        }
        if !writing {
            let mut c = self.0.borrow_mut();
            assert!(c.provision);
            let at = c.input_at;
            let end = (at + bytes.len()).min(c.input.len());
            let n = end - at;
            bytes[..n].copy_from_slice(&c.input[at..end]);
            c.input_at = end;
            return if n == 0 { -5 } else { n as i64 };
        }
        self.0.borrow_mut().output.extend_from_slice(bytes);
        bytes.len() as i64
    }
    fn wait(&mut self, _: u64) -> i64 {
        panic!("no implicit wait")
    }
    fn close(&mut self, cap: u64) -> i64 {
        let mut c = self.0.borrow_mut();
        c.closes.push(cap);
        c.close_error
    }
}
impl Control for Mock {
    fn observe_events(&mut self) -> Status {
        let c = self.0.borrow();
        if c.input_at == 128
            && let Some(raw) = c.after_greetings
        {
            raw
        } else {
            c.observed
        }
    }
    fn park_events(&mut self, _: u64, _: Option<Deadline>) -> Status {
        self.0.borrow().parked.expect("no unexpected park")
    }
    fn ctl(&mut self, op: u64, handle: u64, value: u64) -> Status {
        let mut c = self.0.borrow_mut();
        c.ctl.push((op, handle, value));
        if op == 0x23008 {
            return (-13, 0, 0);
        }
        if c.provision {
            match op {
                0x24000 => {
                    let cap = if handle == 0xd001 {
                        let cap = 0xd1000101 + (u64::from(c.process_pairs) << 16);
                        c.process_pairs += 1;
                        cap
                    } else {
                        let cap = 0xd10a0101 + (u64::from(c.pairs) << 16);
                        c.pairs += 1;
                        cap
                    };
                    return (cap as i64, cap + 1, 0);
                }
                0x20007 => c.engine_stopped = true,
                0x20002 => c.engine_reclaimed = true,
                0x20001 => {
                    return if c.engine_reclaimed {
                        (-9, 0, 0)
                    } else if c.engine_stopped {
                        (1, 0, 2)
                    } else {
                        (0, 1, 0)
                    };
                }
                _ => {}
            }
        }
        c.terminal.unwrap_or((0, 0, 0))
    }
    fn engine(&mut self, _: u64, _: u64) -> i64 {
        assert!(self.0.borrow().provision);
        0xb0000101
    }
    fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 {
        assert!(self.0.borrow().provision);
        0
    }
    fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
        panic!("no root launch")
    }
    fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 {
        panic!("no copy")
    }
    fn serial(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
        assert!(writing);
        let mut c = self.0.borrow_mut();
        let ctl = c.ctl.len();
        c.serial_calls.push((ctl, bytes.len()));
        let result = c.serial_result.unwrap_or(bytes.len() as i64);
        if result > 0 && result as usize <= bytes.len() {
            c.serial.extend_from_slice(&bytes[..result as usize]);
        }
        result
    }
    fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
        panic!("no cached exec")
    }
    fn receipt(&mut self, process: u64) -> Status {
        let mut c = self.0.borrow_mut();
        c.receipts.push(process);
        c.receipt.expect("no unexpected receipt")
    }
    fn publish(&mut self, _: u64, _: u64) -> i64 {
        panic!("no publish")
    }
}
impl owner_control::AppControl for Mock {
    fn launch_app(&mut self, record: &[u8; 320], reader: u64, writer: u64) -> i64 {
        let mut c = self.0.borrow_mut();
        c.app_calls.push((*record, reader, writer));
        c.app_result
    }
}
fn runtime() -> (Box<MaybeUninit<Runtime<Mock>>>, Mock) {
    let sizes = [41089usize, 1, 1, 6];
    let mut raw = vec![0; 128 + sizes.iter().sum::<usize>()];
    raw[..8].copy_from_slice(b"AEPH0001");
    let length = raw.len();
    for (at, value) in [(8, 1), (12, 4), (16, length)] {
        raw[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
    }
    let mut end = 128;
    for (i, n) in sizes.into_iter().enumerate() {
        for (at, v) in [(32 + 24 * i, i + 1), (36 + 24 * i, end), (40 + 24 * i, n)] {
            raw[at..at + 4].copy_from_slice(&(v as u32).to_le_bytes());
        }
        end += n;
    }
    raw[end - 6..].copy_from_slice(b"abcdef");
    let payload = Payload::parse(Box::leak(raw.into_boxed_slice()), [1, 1]).unwrap();
    let k = Mock::default();
    let mut slot = Box::new(MaybeUninit::uninit());
    Runtime::initialize_in_place(&mut slot, k.clone(), payload).unwrap();
    (slot, k)
}
fn root(r: &mut Runtime<Mock>) -> Identity {
    let id = Identity::admitted(1, 1, 0xb0000102).unwrap();
    r.tree.root(id, 1).unwrap();
    r.peers[0].ends[3] = End {
        cap: 0xd1000102,
        owned: true,
        ..End::EMPTY
    };
    id
}
fn child(r: &mut Runtime<Mock>, parent: Identity) -> Identity {
    let id = r.tree.stage(parent, 1, 2).unwrap();
    r.tree.copied(id, id.handle as i64).unwrap();
    r.tree.ready(id).unwrap();
    id
}
#[test]
fn hash_exec_refusal_queries_typed_receipt_before_touching_files_or_cancelling() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let parent = root(r);
    let id = child(r, parent);
    r.tree.exec_begin(id, 2).unwrap();
    k.0.borrow_mut().receipt = Some((17, 0xc004, 1));
    let before = r.budget.left;
    assert_eq!(r.refuse_exec(1, 2, 17, (0, 0, 0), -13), Err(-5));
    assert_eq!(r.budget.left, before - 2);
    let calls = k.0.borrow();
    assert_eq!(calls.receipts, vec![id.handle]);
    assert!(calls.ctl.is_empty());
    assert!(calls.output.is_empty());
    assert_eq!(r.requests, 0);
    assert_eq!(r.tree.peer(id).unwrap().phase, Phase::Frozen);
}
#[test]
fn hash_exec_receipt_preserves_status_and_charges_before_each_native_query() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let before = r.budget.left;
    for status in [(0, 0, 0), (17, 0xc004, 1), (-13, u64::MAX, u64::MAX)] {
        k.0.borrow_mut().receipt = Some(status);
        assert_eq!(r.receipt(0xb0000104), Ok(status));
    }
    assert_eq!(r.budget.left, before - 6);
    assert_eq!(k.0.borrow().receipts, vec![0xb0000104; 3]);
    assert!(k.0.borrow().ctl.is_empty());
    assert_eq!(r.requests, 0);
    assert_eq!(r.budget.reserve, 12);
    k.0.borrow_mut().observed = (0, 1, r.budget.deadline.get());
    assert_eq!(r.receipt(0xb0000104), Err(-110));
    assert_eq!(r.budget.left, before - 7);
    assert_eq!(k.0.borrow().receipts.len(), 3);
}
#[test]
fn hash_in_place_layout_and_exact_noninteractive_root_arguments() {
    let (mut slot, _) = runtime();
    // SAFETY: the actual initializer above published every field in this slot.
    let r = unsafe { slot.assume_init_mut() };
    assert!(core::mem::size_of_val(r) <= 32768);
    assert_eq!(core::mem::align_of_val(r), 8);
    assert!(!r.files_live && r.engine == 0 && r.requests == 0 && !r.contained);
    launch_arguments(&mut r.arguments);
    assert_eq!(
        &r.arguments[..16],
        &[4, 0, 0, 0, 0, 0, 0, 0, 4, 0, 0, 0, 0, 0, 0, 0]
    );
    for (i, value) in [
        b"sh".as_slice(),
        b"mk/verify-metadata.sh",
        b"hash-file",
        b"/pkg/input",
        b"PATH=/pkg/bin",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ]
    .iter()
    .enumerate()
    {
        assert_eq!(&r.arguments[16 + 32 * i..16 + 32 * i + value.len()], *value);
        assert!(
            r.arguments[16 + 32 * i + value.len()..48 + 32 * i]
                .iter()
                .all(|v| *v == 0)
        );
    }
}
#[test]
fn hash_tool_factory_and_large_request_are_denied_before_native_or_filesystem_effects() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let parent = root(r);
    let id = child(r, parent);
    r.tree.exec_begin(id, 2).unwrap();
    r.tree.exec_committed(id, 3).unwrap();
    let mut frame = [0; 32];
    frame[..4].copy_from_slice(&82u32.to_le_bytes());
    assert_eq!(r.stream(1, &frame), Err(-13));
    r.peers[1].at = 16;
    r.peers[1].frame[..8].copy_from_slice(b"AEZFK001");
    let mut work = [0; 4096];
    let mut image = vec![0xa5; 98304];
    assert_eq!(
        r.poll(1, &mut work, image.as_mut_slice().try_into().unwrap()),
        Err(-13)
    );
    assert!(k.0.borrow().ctl.is_empty());
    assert_eq!(r.requests, 0);
    assert_eq!(r.trace_events, 0);
}
#[test]
fn hash_wait_is_direct_parent_only_and_pending_status_is_not_reaped() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let parent = root(r);
    let id = child(r, parent);
    let mut frame = [0; 32];
    frame[..4].copy_from_slice(&68u32.to_le_bytes());
    frame[4..8].copy_from_slice(&id.pid.to_le_bytes());
    assert_eq!(r.stream(0, &frame), Ok(false));
    assert_eq!(k.0.borrow().ctl, vec![(0x20001, id.handle, 0)]);
    assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
    frame[4..8].copy_from_slice(&999u32.to_le_bytes());
    assert_eq!(r.stream(0, &frame), Ok(true));
    assert_eq!(word(&k.0.borrow().output, 0) as i32, -10);
    assert_eq!(k.0.borrow().ctl, vec![(0x20001, id.handle, 0)]);
    assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
    assert_eq!(r.trace_events, 0);
}
#[test]
fn hash_wait_accepts_shell_flags_without_inventing_stop_or_continue_events() {
    for flags in [0, 1, 2, 3, 8, 9, 10, 11] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        let id = child(r, parent);
        let wait = stream_frame(68, id.pid, flags, 0);
        assert_eq!(r.stream(0, &wait), Ok(flags & 1 != 0));
        if flags & 1 != 0 {
            assert_eq!(last_reply(&k), [0; 32]);
        } else {
            assert!(k.0.borrow().output.is_empty());
        }
        assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
        assert_eq!(r.trace_events, 0);
        r.tree.terminal(id, (2, 1, 1)).unwrap();
        for stage in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
            Settlement::NativeReclaim,
        ] {
            r.tree.settled(id, stage, 0).unwrap();
        }
        assert_eq!(r.stream(0, &wait), Ok(true));
        let reply = last_reply(&k);
        assert_eq!(word(&reply, 0), id.pid);
        assert_eq!(word(&reply, 4), 1 << 8);
        assert!(reply[8..].iter().all(|byte| *byte == 0));
        assert_eq!(r.tree.child(parent, id.pid as i32), Err(-10));
        assert_eq!(r.trace_events, 1);
        assert_eq!(&r.trace[..3], &[4, parent.pid as u8, id.pid as u8]);
        assert_eq!(r.requests, 0);
    }
    for flags in [4, 12, 16, u32::MAX] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        let id = child(r, parent);
        assert_eq!(r.stream(0, &stream_frame(68, id.pid, flags, 0)), Err(-22));
        assert!(k.0.borrow().output.is_empty());
        assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
        assert_eq!(r.trace_events, 0);
    }
}
#[test]
fn hash_wait_refreshes_exit_after_scan_before_reply() {
    for status in [0, 1] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        let id = child(r, parent);
        // The dispatch scan sees a running child. It exits and posts SIGCHLD
        // before the handler's WNOHANG request reaches the next poll.
        assert_eq!(r.terminal(1), Ok(false));
        k.0.borrow_mut().terminal = Some((status + 1, 1, 1));
        let wait = stream_frame(68, id.pid, 11, 0);
        assert_eq!(r.stream(0, &wait), Ok(false));
        assert!(k.0.borrow().output.is_empty());
        assert_eq!(r.tree.peer(id).unwrap().phase, Phase::Ready);
        assert_eq!(r.trace_events, 0);
        assert_eq!(k.0.borrow().ctl.len(), 2);

        // Only the existing dispatcher settlement path can make the status
        // eligible. Every observation is required before the receipt is sent.
        r.tree.terminal(id, (status + 1, 1, 1)).unwrap();
        for stage in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
            Settlement::NativeReclaim,
        ] {
            assert_eq!(r.stream(0, &wait), Ok(false));
            r.tree.settled(id, stage, 0).unwrap();
        }
        assert_eq!(r.stream(0, &wait), Ok(true));
        assert_eq!(word(&last_reply(&k), 0), id.pid);
        assert_eq!(word(&last_reply(&k), 4), (status as u32) << 8);
        assert_eq!(r.trace_events, 1);
        assert_eq!(r.tree.child(parent, id.pid as i32), Err(-10));
        assert_eq!(r.stream(0, &wait), Ok(true));
        assert_eq!(word(&last_reply(&k), 0) as i32, -10);
    }
}
#[test]
fn hash_wait_any_prefers_settled_child_over_running_sibling() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let parent = root(r);
    let running = child(r, parent);
    let done = r.tree.stage(parent, 2, 3).unwrap();
    r.tree.copied(done, done.handle as i64).unwrap();
    r.tree.ready(done).unwrap();
    r.tree.terminal(done, (2, 1, 1)).unwrap();
    for stage in [
        Settlement::Streams,
        Settlement::Files,
        Settlement::Endpoints,
        Settlement::NativeReclaim,
    ] {
        r.tree.settled(done, stage, 0).unwrap();
    }
    assert_eq!(r.stream(0, &stream_frame(68, u32::MAX, 11, 0)), Ok(true));
    assert_eq!(word(&last_reply(&k), 0), done.pid);
    assert_eq!(word(&last_reply(&k), 4), 256);
    assert_eq!(r.tree.child(parent, -1), Ok(running));
}
#[test]
fn hash_wait_native_errors_and_unknown_results_cannot_become_zero() {
    for actual in [(-5, 0, 0), (0, 2, 0), (0, 0, 1), (1, 0, 2), (257, 0, 1)] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        let id = child(r, parent);
        k.0.borrow_mut().terminal = Some(actual);
        assert_eq!(r.stream(0, &stream_frame(68, id.pid, 1, 0)), Err(-5));
        assert!(k.0.borrow().output.is_empty());
        assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
        assert_eq!(r.trace_events, 0);
    }
}
#[test]
fn hash_wait_refresh_preserves_deadline_and_charges_existing_budget() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let parent = root(r);
    let id = child(r, parent);
    let wait = stream_frame(68, id.pid, 1, 0);
    r.budget.failed = -110;
    let before = r.budget.left;
    assert_eq!(r.stream(0, &wait), Err(-110));
    assert_eq!(r.budget.left, before);
    assert!(k.0.borrow().ctl.is_empty());
    assert!(k.0.borrow().output.is_empty());
    assert_eq!(r.budget.reserve, 12);
    assert_eq!(r.requests, 0);
    assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
}
#[test]
fn hash_root_exit_with_unsettled_descendant_and_unknown_terminal_contain() {
    for unknown in [false, true] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        if !unknown {
            child(r, parent);
        }
        k.0.borrow_mut().terminal = Some((1, 1, if unknown { 3 } else { 1 }));
        assert_eq!(r.terminal(0), Err(if unknown { -5 } else { -16 }));
        assert_eq!(r.tree.counts(), Err(-5));
        assert!(!r.files_live);
        assert_eq!(r.requests, 0);
        assert_eq!(k.0.borrow().ctl.len(), 1);
    }
}
#[test]
fn hash_snapshot_clears_entire_capacity_on_every_guard_exit() {
    let mut raw = vec![0xa5; 98304];
    {
        let guard = ClearSnapshot(raw.as_mut_slice().try_into().unwrap());
        guard.0[..5].fill(7);
    }
    assert!(raw.iter().all(|b| *b == 0));
}

#[test]
fn hash_namespace_attempts_reserve_shutdown_and_close_both_once_on_error() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let mut count = 248;
    let mut ends = [End::EMPTY; 4];
    ends[1] = End {
        cap: 17,
        owned: true,
        ..End::EMPTY
    };
    ends[2] = End {
        cap: 18,
        owned: true,
        ..End::EMPTY
    };
    let mut io = Namespace {
        kernel: k.clone(),
        reader: 18,
        writer: 17,
        budget: &mut r.budget,
        count: &mut count,
        ends: &mut ends,
        bodies: 0,
        cleanup: false,
        import_phase: 0,
        closed: None,
    };
    let mut frame = [0; 64];
    frame[..8].copy_from_slice(b"AFSRPC09");
    frame[8..16].copy_from_slice(&12u64.to_le_bytes());
    assert_eq!(io.send(&frame), Ok(()));
    assert_eq!(count, 249);
    let bytes = k.0.borrow().output.len();
    assert_eq!(io.send(&frame), Err(-28));
    assert_eq!(count, 249);
    assert_eq!(k.0.borrow().output.len(), bytes);
    io.cleanup = true;
    frame[8..16].copy_from_slice(&3u64.to_le_bytes());
    for _ in 0..6 {
        assert_eq!(io.send(&frame), Ok(()));
    }
    frame[8..16].copy_from_slice(&4u64.to_le_bytes());
    assert_eq!(io.send(&frame), Ok(()));
    assert_eq!(count, 256);
    assert_eq!(io.send(&frame), Err(-28));
    k.0.borrow_mut().close_error = -5;
    assert_eq!(Channel::close(&mut io), [-5, -5]);
    assert_eq!(Channel::close(&mut io), [-5, -5]);
    assert_eq!(k.0.borrow().closes, vec![18, 17]);
    assert!(ends[1].attempted && ends[2].attempted);
}
#[test]
fn hash_fixed_decimal_encoder_preserves_ascii_without_dynamic_format_calls() {
    let mut output = [0; 4096];
    let mut at = 0;
    append(&mut output, &mut at, b"requests=").unwrap();
    decimal(&mut output, &mut at, 256).unwrap();
    append(&mut output, &mut at, b" mutations=").unwrap();
    decimal(&mut output, &mut at, 58).unwrap();
    assert_eq!(&output[..at], b"requests=256 mutations=58");
}

fn stream_frame(op: u32, reference: u32, selector: u32, n: u32) -> [u8; 32] {
    let mut frame = [0; 32];
    for (at, value) in [(0, op), (4, reference), (8, selector), (12, n)] {
        frame[at..at + 4].copy_from_slice(&value.to_le_bytes());
    }
    frame
}
fn last_reply(k: &Mock) -> [u8; 32] {
    let calls = k.0.borrow();
    calls.output[calls.output.len() - 32..].try_into().unwrap()
}
#[test]
fn hash_trace_records_actual_pipe_objects_and_all_reuses_without_denials_or_pending() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    root(r);
    let factory = stream_frame(82, 0x76050001, 1, 0);
    let mut invalid = factory;
    invalid[31] = 1;
    assert_eq!(r.stream(0, &invalid), Ok(true));
    assert_eq!(word(&last_reply(&k), 0) as i32, -22);
    assert_eq!(r.trace_events, 0);
    for object in 0..2 {
        for generation in 1..=9 {
            assert_eq!(r.stream(0, &factory), Ok(true));
            let created = last_reply(&k);
            assert_eq!(word(&created, 0), 0);
            assert_eq!(word(&created, 4), generation);
            let selector = 3 + object * 2;
            assert_eq!(word(&created, 16), selector);
            let count = r.trace_events;
            assert_eq!(
                r.stream(0, &stream_frame(1, word(&created, 8), selector, 1)),
                Ok(false)
            );
            assert_eq!(r.trace_events, count);
            for end in 0..2 {
                assert_eq!(
                    r.stream(
                        0,
                        &stream_frame(3, word(&created, 8 + end as usize * 4), selector + end, 0)
                    ),
                    Ok(true)
                );
                assert_eq!(word(&last_reply(&k), 0), 0);
            }
            r.streams.retire_idle([false; 4]);
        }
    }
    assert_eq!(r.trace_events, 18);
    let expected: Vec<u8> = (0..2)
        .flat_map(|object| (1..=9).flat_map(move |generation| [3, 9, object * 16 + generation]))
        .collect();
    assert_eq!(&r.trace[..54], expected);
    assert!(r.trace[54..].iter().all(|byte| *byte == 0));
    assert_eq!(r.stream(0, &factory), Ok(true));
    assert_eq!(word(&last_reply(&k), 0) as i32, -23);
    assert_eq!(r.trace_events, 18);
    assert!(k.0.borrow().serial.is_empty());
}
#[test]
fn hash_trace_capacity_refuses_factory_before_creation_without_overwrite() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    root(r);
    r.trace_events = (TRACE_EVENTS - 1) as u8;
    r.trace.fill(0xa5);
    let factory = stream_frame(82, 0x76050001, 1, 0);
    assert_eq!(r.stream(0, &factory), Ok(true));
    assert_eq!(&r.trace[r.trace.len() - 3..], &[3, 9, 1]);
    let before = r.trace;
    let bytes = k.0.borrow().output.len();
    assert_eq!(r.stream(0, &factory), Err(-28));
    assert_eq!(k.0.borrow().output.len(), bytes);
    assert_eq!(r.trace, before);
    r.trace_events = 0; // Test-only capacity reset: observe whether refusal created object1.
    assert_eq!(r.stream(0, &factory), Ok(true));
    let created = last_reply(&k);
    assert_eq!(word(&created, 4), 1);
    assert_eq!(word(&created, 16), 5);
    assert_eq!(&r.trace[..3], &[3, 9, 17]);
}
#[test]
fn hash_trace_reap_requires_complete_settlement_and_delivered_wait_reply() {
    for delivered in [false, true] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        let id = child(r, parent);
        let wait = stream_frame(68, id.pid, 0, 0);
        r.tree.terminal(id, (1, 1, 1)).unwrap();
        for stage in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
        ] {
            r.tree.settled(id, stage, 0).unwrap();
        }
        assert_eq!(r.stream(0, &wait), Ok(false));
        assert_eq!(r.trace_events, 0);
        r.tree.settled(id, Settlement::NativeReclaim, 0).unwrap();
        if !delivered {
            k.0.borrow_mut().transfer_error = -5;
        }
        assert_eq!(
            r.stream(0, &wait),
            if delivered { Ok(true) } else { Err(-5) }
        );
        if delivered {
            assert_eq!(r.tree.child(parent, id.pid as i32), Err(-10));
            assert_eq!(r.trace_events, 1);
            assert_eq!(&r.trace[..3], &[4, 9, 10]);
        } else {
            assert_eq!(r.tree.child(parent, id.pid as i32), Ok(id));
            assert_eq!(r.trace_events, 0);
        }
    }
}
#[test]
fn hash_trace_row_is_exact_lowercase_hex_and_oracle_refuses_before_cleanup() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    let mut work = [0xa5; 4096];
    let n = r.trace_row(&mut work).unwrap();
    assert_eq!(&work[..n], b"AETHER HASH TRACE v=1 events=0 data=\n");
    r.trace_event(1, 9, 10).unwrap();
    r.trace_event(2, 10, 3).unwrap();
    r.trace_event(3, 9, 25).unwrap();
    r.trace_event(4, 9, 10).unwrap();
    let n = r.trace_row(&mut work).unwrap();
    assert_eq!(
        &work[..n],
        b"AETHER HASH TRACE v=1 events=4 data=01090a020a0303091904090a\n"
    );
    assert!(work[n..].iter().all(|byte| *byte == 0));
    r.engine = 1;
    assert_eq!(r.oracle(&mut work), Err(-5));
    assert!(k.0.borrow().serial.is_empty());
}
#[cfg(not(native_package_hash_cold))]
#[test]
fn hash_seed_oracle_emits_empty_trace_before_unchanged_summary() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    r.mutations = r.payload.seed_mutations();
    let mut work = [0xa5; 4096];
    assert_eq!(r.oracle(&mut work), Ok(()));
    assert_eq!(&k.0.borrow().serial, b"AETHER HASH TRACE v=1 events=0 data=\nAETHER HASH OWNER v=1 role=seed requests=0 mutations=21 root_status=unused descendants=0 digest_verified=0 mode_cleanup=0\n");
    assert!(work.iter().all(|byte| *byte == 0));
    let before = k.0.borrow().serial.clone();
    r.failure_diagnostic();
    assert!(r.failure.is_none());
    assert_eq!(k.0.borrow().serial, before);
}

#[test]
fn hash_failure_keeps_original_timeout_phase_tick_and_counters_through_containment() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    k.0.borrow_mut().observed = (0, 7, 6000);
    r.requests = 23;
    let mut work = [0xa5; 4096];
    let mut image = vec![0xa5; SNAPSHOT];
    assert_eq!(
        r.run(&mut work, image.as_mut_slice().try_into().unwrap()),
        Err(-110)
    );
    let f = r.failure.unwrap();
    assert_eq!(
        (f.code, f.tick, f.requests, f.left),
        (-110, 6000, 23, 999983)
    );
    assert!(matches!(f.phase, RunPhase::Ready));
    assert!(work.iter().chain(image.iter()).all(|b| *b == 0));
    assert!(k.0.borrow().serial.is_empty());
    r.requests = 24; // Cleanup observations cannot overwrite the original snapshot.
    assert_eq!(r.contain(), Err(-5));
    assert_eq!(
        &k.0.borrow().serial,
        b"AETHER HASH FAIL v=1 c=-110 p=ready t=6000 n=23 b=999983\n"
    );
    assert_eq!(r.budget.failed, -110);
    assert_eq!(r.budget.left, f.left);
    let bytes = k.0.borrow().serial.len();
    assert_eq!(r.contain(), Err(-5));
    assert_eq!(k.0.borrow().serial.len(), bytes);
    assert!(r.console_attempted && r.halt_attempted);
}
#[test]
fn hash_failed_park_keeps_its_last_valid_deadline_observation() {
    let (mut slot, mut k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    k.0.borrow_mut().observed = (0, 1, 10);
    k.0.borrow_mut().parked = Some((0, 2, 6001));
    assert_eq!(r.budget.park(&mut k, 1), Err(-110));
    assert_eq!(r.budget.tick, 6001);
    k.0.borrow_mut().observed = (-5, u64::MAX, u64::MAX);
    assert_eq!(r.budget.observe(&mut k), Err(-5));
    assert_eq!(r.budget.tick, 6001); // Error auxiliary registers remain untrusted.
}
#[test]
fn hash_failure_row_fits_full_code_tick_and_existing_counter_bounds() {
    let mut row = [0; 96];
    let failure = Failure {
        code: i64::MIN,
        phase: RunPhase::ColdAuth,
        tick: u64::MAX,
        requests: 256,
        left: 999988,
    };
    let n = failure.row(&mut row).unwrap();
    assert_eq!(&row[..n], b"AETHER HASH FAIL v=1 c=-9223372036854775808 p=cold-auth t=18446744073709551615 n=256 b=999988\n");
    assert!(n <= 96);
}
#[test]
fn hash_optional_failure_output_never_uses_final_credits_or_retries_a_serial_chunk() {
    for reserve in [2, 3, 7, 8, 12] {
        for result in [Some(-11), Some(0), Some(3), Some(17), None] {
            let (mut slot, k) = runtime();
            let r = unsafe { slot.assume_init_mut() };
            r.failure = Some(Failure {
                code: i64::MIN,
                phase: RunPhase::ColdAuth,
                tick: u64::MAX,
                requests: 256,
                left: 999988,
            });
            r.budget.failed = -110;
            r.budget.left = 0;
            r.budget.reserve = reserve;
            k.0.borrow_mut().serial_result = result;
            assert_eq!(r.contain(), Err(-5));
            let c = k.0.borrow();
            assert_eq!(
                c.ctl.iter().map(|v| v.0).collect::<Vec<_>>(),
                vec![0x26002, 0x100e7]
            );
            assert_eq!(
                c.serial_calls.len(),
                if reserve < 8 {
                    0
                } else if result.is_none() {
                    6
                } else {
                    1
                }
            );
            assert!(
                c.serial_calls
                    .iter()
                    .all(|(before, bytes)| *before == 0 && *bytes <= 16)
            );
            assert_eq!(r.budget.reserve, reserve - 2 - c.serial_calls.len() as u32);
            assert_eq!(r.budget.left, 0);
            assert!(r.console_attempted && r.halt_attempted);
        }
    }
}
fn greetings(bad_second: bool) -> Vec<u8> {
    let mut input = Vec::new();
    for token in 1..=2 {
        let mut frame = [0; 64];
        frame[..8].copy_from_slice(b"AFSRPC09");
        for (at, value) in [(16, 0xd10a0101u64), (24, token), (32, 1), (40, 2)] {
            frame[at..at + 8].copy_from_slice(&value.to_le_bytes());
        }
        if token == 2 && bad_second {
            frame[0] = b'X';
        }
        input.extend_from_slice(&frame);
    }
    input
}
#[test]
fn hash_actual_provision_ready_and_two_greetings_capture_phase_before_cleanup_diagnostic() {
    for bad_second in [false, true] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        {
            let mut c = k.0.borrow_mut();
            c.provision = true;
            c.input = greetings(bad_second);
        }
        let mut work = [0; 4096];
        let mut image = vec![0; SNAPSHOT];
        assert!(
            r.run(&mut work, image.as_mut_slice().try_into().unwrap())
                .is_err()
        );
        let f = r.failure.unwrap();
        assert_eq!(k.0.borrow().input_at, 128);
        assert_eq!(k.0.borrow().pairs, 2);
        if bad_second {
            assert!(matches!(f.phase, RunPhase::Greeting));
            assert!(!r.files_live);
            assert_eq!(f.requests, 0);
        } else {
            assert!(matches!(f.phase, RunPhase::ColdAuth | RunPhase::Seed));
            assert!(r.files_live);
        }
        assert!(k.0.borrow().serial.is_empty());
        let calls = k.0.borrow().ctl.len();
        assert_eq!(r.contain(), Err(-5));
        let c = k.0.borrow();
        assert!(c.engine_stopped && c.engine_reclaimed);
        assert!(!c.serial_calls.is_empty());
        assert!(
            c.serial_calls
                .iter()
                .all(|(before, _)| *before == calls + 4)
        );
        assert_eq!(c.closes, vec![0xd10b0101, 0xd10a0102]);
        assert_eq!(c.ctl[c.ctl.len() - 2].0, 0x26002);
        assert_eq!(c.ctl[c.ctl.len() - 1].0, 0x100e7);
        assert_eq!(r.failure.unwrap().code, f.code);
        assert_eq!(r.failure.unwrap().requests, f.requests);
    }
}
#[cfg(not(native_package_hash_cold))]
#[test]
fn hash_seed_complete_greetings_extend_only_after_fresh_startup_observation() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    {
        let mut c = k.0.borrow_mut();
        c.provision = true;
        c.input = greetings(false);
        c.after_greetings = Some((0, 2, 5999));
    }
    let mut work = [0; 4096];
    // The fixture ends after both greetings: the next FILE response is absent.
    assert!(r.provision(&mut work).is_err());
    assert!(r.files_live);
    assert_eq!(k.0.borrow().input_at, 128);
    assert_eq!(r.budget.tick, 5999);
    assert_eq!(r.budget.deadline.get(), 24000);
    assert!(matches!(r.phase, RunPhase::Seed));
}
#[cfg(not(native_package_hash_cold))]
#[test]
fn hash_seed_startup_expiry_and_invalid_greeting_never_admit_seed_rpc() {
    for valid in [false, true] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        {
            let mut c = k.0.borrow_mut();
            c.provision = true;
            c.input = greetings(!valid);
            c.after_greetings = Some((0, 1, 6000));
        }
        assert!(r.provision(&mut [0; 4096]).is_err());
        assert_eq!(r.budget.deadline.get(), 6000);
        assert!(matches!(r.phase, RunPhase::Greeting));
        assert_eq!(r.requests, 0);
        assert_eq!(r.files_live, valid);
        if valid {
            assert_eq!(r.budget.tick, 6000);
        }
    }
}
fn seed_transition_state(r: &mut Runtime<Mock>) {
    // Only transition predicates are exercised here. Complete Files publication
    // is separately covered through actual provision and both Client greetings.
    r.phase = RunPhase::Greeting;
    r.files_live = true;
    r.engine = 0xb0000101;
    r.requests = 17;
}
#[test]
fn hash_seed_transition_is_absolute_once_only_and_cold_cannot_use_it() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    seed_transition_state(r);
    r.budget.tick = 10;
    r.budget.sequence = 1;
    k.0.borrow_mut().observed = (0, 2, 5999);
    let before = r.budget.left;
    if cfg!(native_package_hash_cold) {
        assert_eq!(r.start_seed(), Err(-9));
        assert_eq!(r.budget.deadline.get(), 6000);
        assert_eq!(r.budget.left, before);
        assert_eq!(r.budget.tick, 10);
    } else {
        assert_eq!(r.start_seed(), Ok(()));
        assert_eq!(r.budget.deadline.get(), 24000);
        assert_eq!((r.budget.tick, r.budget.sequence), (5999, 2));
        assert_eq!(r.budget.left, before - 1);
        assert_eq!(r.start_seed(), Err(-9));
        assert_eq!(r.budget.left, before - 1);
        for tick in [6000, 23999] {
            k.0.borrow_mut().observed = (0, 3, tick);
            assert_eq!(r.budget.before(&mut k.clone()), Ok(()));
        }
        k.0.borrow_mut().observed = (0, 3, 24000);
        assert_eq!(r.budget.before(&mut k.clone()), Err(-110));
        assert_eq!(r.budget.deadline.get(), 24000);
    }
    assert_eq!(r.requests, 17);
    assert_eq!(r.budget.reserve, 12);
    assert_eq!(r.mutations, 0);
    assert_eq!(r.trace_events, 0);
    assert!(k.0.borrow().ctl.is_empty());
}
#[test]
fn hash_seed_transition_rejects_wrong_phase_bound_failed_budget_and_regression() {
    for fault in 0..7 {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        seed_transition_state(r);
        k.0.borrow_mut().observed = (0, 0, 5999);
        match fault {
            0 => r.phase = RunPhase::Ready,
            1 => r.budget.deadline = Deadline::after(0, 24000).unwrap(),
            2 => r.files_live = false,
            3 => r.engine = 0,
            4 => r.budget.failed = -110,
            5 => r.budget.tick = 6000,
            _ => k.0.borrow_mut().observed = (-5, u64::MAX, u64::MAX),
        }
        let bound = r.budget.deadline.get();
        assert!(r.start_seed().is_err());
        assert_eq!(r.budget.deadline.get(), bound);
        assert!(!matches!(r.phase, RunPhase::Seed));
        assert_eq!(r.requests, 17);
        assert!(k.0.borrow().output.is_empty());
    }
}
#[test]
fn hash_seed_finish_uses_fresh_checked_tick_and_strict_capped_deadline() {
    for (tick, expected) in [(6500, 12500), (23999, 29999)] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        seed_transition_state(r);
        r.phase = RunPhase::Seed;
        r.budget.deadline = Deadline::after(0, 24000).unwrap();
        r.budget.tick = 5999;
        r.mutations = r.payload.seed_mutations();
        k.0.borrow_mut().observed = (0, 4, tick);
        let before = r.budget.left;
        if cfg!(native_package_hash_cold) {
            assert_eq!(r.finish_seed(), Err(-9));
            assert_eq!(r.budget.deadline.get(), 24000);
            assert_eq!(r.budget.left, before);
        } else {
            assert_eq!(r.finish_seed(), Ok(()));
            assert_eq!(r.budget.tick, tick);
            assert_eq!(r.budget.deadline.get(), expected);
            assert!(r.budget.deadline.get() < 30000);
            assert_eq!(r.budget.left, before - 1);
            assert!(matches!(r.phase, RunPhase::Finish));
            assert_eq!(r.finish_seed(), Err(-9));
            assert_eq!(r.budget.left, before - 1);
            k.0.borrow_mut().observed = (0, 4, expected - 1);
            assert_eq!(r.budget.observe(&mut k.clone()), Ok(()));
            k.0.borrow_mut().observed = (0, 4, expected);
            assert_eq!(r.budget.observe(&mut k.clone()), Err(-110));
        }
        assert_eq!(r.requests, 17);
        assert_eq!(r.budget.reserve, 12);
        assert!(k.0.borrow().output.is_empty());
    }
}
#[test]
fn hash_seed_finish_expiry_or_incomplete_work_cannot_rearm_or_send_finish_rpc() {
    for fault in 0..8 {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        seed_transition_state(r);
        r.phase = RunPhase::Seed;
        r.budget.deadline = Deadline::after(0, 24000).unwrap();
        r.mutations = r.payload.seed_mutations();
        k.0.borrow_mut().observed = (0, 0, 6500);
        match fault {
            0 => k.0.borrow_mut().observed = (0, 0, 24000),
            1 => r.budget.tick = 6501,
            2 => k.0.borrow_mut().observed = (-5, u64::MAX, u64::MAX),
            3 => r.mutations -= 1,
            4 => r.mutations += 1,
            5 => r.phase = RunPhase::Finish,
            6 => r.budget.deadline = Deadline::after(0, 6000).unwrap(),
            _ => r.budget.failed = -110,
        }
        let bound = r.budget.deadline.get();
        assert!(r.finish_seed().is_err());
        assert_eq!(r.budget.deadline.get(), bound);
        assert_eq!(r.requests, 17);
        assert_eq!(r.budget.reserve, 12);
        assert!(k.0.borrow().output.is_empty());
        if !cfg!(native_package_hash_cold) && fault == 0 {
            assert_eq!(r.budget.tick, 24000);
            assert!(matches!(r.phase, RunPhase::Seed));
        }
    }
}
#[cfg(native_package_hash_cold)]
#[test]
fn hash_cold_dispatch_and_teardown_deadlines_are_unchanged() {
    for tick in [23999, 24000] {
        let (mut slot, k) = runtime();
        let r = unsafe { slot.assume_init_mut() };
        let parent = root(r);
        let id = child(r, parent);
        for identity in [id, parent] {
            r.tree.terminal(identity, (1, 0, 1)).unwrap();
            for stage in [
                Settlement::Streams,
                Settlement::Files,
                Settlement::Endpoints,
                Settlement::NativeReclaim,
            ] {
                r.tree.settled(identity, stage, 0).unwrap();
            }
            if identity == id {
                r.tree.reaped(parent, id).unwrap();
            }
        }
        r.root_status = Some(0);
        r.stdout = OUTPUT.len();
        k.0.borrow_mut().observed = (0, 0, tick);
        let mut image = vec![0; SNAPSHOT];
        let result = r.dispatch(&mut [0; 4096], image.as_mut_slice().try_into().unwrap());
        // No TTY fixture is installed: the existing post-deadline TTY gate fails.
        assert_eq!(result, Err(if tick == 24000 { -110 } else { -9 }));
        assert_eq!(
            r.budget.deadline.get(),
            if tick == 24000 { 24000 } else { 29999 }
        );
        assert_eq!(r.requests, 0);
        assert_eq!(r.budget.reserve, 12);
    }
}
#[test]
fn hash_actual_root_uses_admitted_app_wrapper_and_preserves_known_refusal_custody() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    k.0.borrow_mut().provision = true;
    k.0.borrow_mut().app_result = -13;
    r.engine = 0xb0000101;
    r.engine_ends[2].cap = 0xd10b0101;
    r.engine_ends[1].cap = 0xd10a0102;
    let mut work = [0xa5; 4096];
    assert_eq!(r.root(&mut work), Err(-13));
    let calls = k.0.borrow();
    assert_eq!(calls.app_calls.len(), 1);
    let (record, reader, writer) = calls.app_calls[0];
    assert_eq!((reader, writer), (0xd1010101, 0xd1000102));
    let mut expected = [0; 320];
    expected[..8].copy_from_slice(b"AENAP002");
    expected[8..16].copy_from_slice(&320u64.to_le_bytes());
    let mut args = [0; 272];
    launch_arguments(&mut args);
    expected[16..288].copy_from_slice(&args);
    for (at, value) in [(288, 0xb0000101u64), (296, 0xd10b0101), (304, 0xd10a0102)] {
        expected[at..at + 8].copy_from_slice(&value.to_le_bytes());
    }
    assert_eq!(record, expected);
    assert!(work.iter().all(|byte| *byte == 0));
    assert!(r.peers[0].ends.iter().all(|end| end.owned));
    drop(calls);
    assert_eq!(r.contain(), Err(-5));
    let closes = k.0.borrow().closes.clone();
    assert_eq!(closes, vec![0xd1000101, 0xd1000102, 0xd1010101, 0xd1010102]);
    assert_eq!(r.contain(), Err(-5));
    assert_eq!(k.0.borrow().closes, closes);
    assert_eq!(k.0.borrow().app_calls.len(), 1);
}
#[test]
fn hash_root_unknown_admission_never_restores_transferred_process_ends_or_replays() {
    let (mut slot, k) = runtime();
    let r = unsafe { slot.assume_init_mut() };
    k.0.borrow_mut().provision = true;
    k.0.borrow_mut().app_result = 0xb0000103;
    r.engine = 0xb0000101;
    r.engine_ends[2].cap = 0xd10b0101;
    r.engine_ends[1].cap = 0xd10a0102;
    let mut work = [0xa5; 4096];
    assert_eq!(r.root(&mut work), Err(-5));
    assert!(!r.peers[0].ends[2].owned && !r.peers[0].ends[1].owned);
    assert!(r.peers[0].ends[0].owned && r.peers[0].ends[3].owned);
    assert!(r.tree.at(0).is_none());
    assert!(work.iter().all(|byte| *byte == 0));
    assert_eq!(r.contain(), Err(-5));
    assert_eq!(k.0.borrow().closes, vec![0xd1000101, 0xd1010102]);
    assert_eq!(r.contain(), Err(-5));
    assert_eq!(k.0.borrow().app_calls.len(), 1);
}
