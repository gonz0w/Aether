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
    session: Option<Session>,
}

#[derive(Default)]
struct Session {
    generation: u64,
    factories: u64,
    input: Vec<u8>,
    sent: Vec<u8>,
    closes: Vec<u64>,
    reclaimed: bool,
}

impl Session {
    fn handle(&self) -> u64 {
        0xb0000001 | (self.generation << 8)
    }
    fn cap(&self, pair: u64, end: u64) -> u64 {
        0xd1120000 | (pair << 16) | (self.generation << 8) | end
    }
    fn control(&mut self, op: u64, handle: u64) -> Status {
        if op == 0x24000 {
            assert_eq!(handle, 0xd002);
            let pair = self.factories % 2;
            if pair == 0 {
                assert!(self.generation == 0 || self.reclaimed);
                self.generation += 1;
                self.sent.clear();
                self.closes.clear();
                self.reclaimed = false;
            }
            self.factories += 1;
            return (self.cap(pair, 1) as i64, self.cap(pair, 2), 0);
        }
        assert_eq!(handle, self.handle());
        match op {
            0x20001 if self.reclaimed => (-9, 0, 0),
            0x20001 if self.input.is_empty() => (1, 1, 1),
            0x20001 => (0, 1, 0),
            0x20002 => {
                assert_eq!(self.closes, [self.cap(1, 1), self.cap(0, 2)]);
                assert_eq!(self.sent.len(), 64);
                assert_eq!(self.sent[8..16], 4u64.to_le_bytes());
                assert_eq!(self.sent[16..24], self.cap(0, 1).to_le_bytes());
                self.reclaimed = true;
                (0, 0, 0)
            }
            _ => panic!("unexpected session control {op:x}"),
        }
    }
}
#[derive(Clone)]
struct Native(Rc<RefCell<Trace>>);
impl Kernel for Native {
    fn transfer(&mut self, cap: u64, bytes: &mut [u8], writing: bool) -> i64 {
        let mut trace = self.0.borrow_mut();
        let s = trace.session.as_mut().unwrap();
        if writing {
            assert_eq!(cap, s.cap(0, 2));
            if s.input.is_empty() {
                return -32;
            }
            s.sent.extend_from_slice(bytes);
        } else {
            assert_eq!(cap, s.cap(1, 1));
            if s.input.is_empty() {
                return 0;
            }
            bytes.copy_from_slice(&s.input[..bytes.len()]);
            s.input.drain(..bytes.len());
        }
        bytes.len() as i64
    }
    fn wait(&mut self, _: u64) -> i64 {
        unreachable!()
    }
    fn close(&mut self, cap: u64) -> i64 {
        self.0
            .borrow_mut()
            .session
            .as_mut()
            .unwrap()
            .closes
            .push(cap);
        0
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
        if let Some(s) = trace.session.as_mut() {
            assert_eq!(arg, 0);
            return s.control(op, handle);
        }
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
    fn engine(&mut self, reader: u64, writer: u64) -> i64 {
        let trace = self.0.borrow();
        let s = trace.session.as_ref().unwrap();
        assert_eq!((reader, writer), (s.cap(0, 1), s.cap(1, 2)));
        s.handle() as i64
    }
    fn delegate(&mut self, handle: u64, region: &[u64; 3]) -> i64 {
        assert_eq!(*region, [8, 2097152, 7]);
        let mut trace = self.0.borrow_mut();
        let s = trace.session.as_mut().unwrap();
        assert_eq!(handle, s.handle());
        let epoch = s.cap(0, 1);
        assert!(s.input.is_empty());
        // Two grants followed by the disconnect acknowledgment.
        for token in [1u64, 2, 0] {
            let mut frame = [0; 64];
            frame[..8].copy_from_slice(b"AFSRPC09");
            frame[16..24].copy_from_slice(&epoch.to_le_bytes());
            frame[24..32].copy_from_slice(&token.to_le_bytes());
            frame[32] = u8::from(token != 0);
            s.input.extend_from_slice(&frame);
        }
        0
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

#[cfg(native_engine_restart)]
#[test]
fn development_connect_disconnect_and_reopen_with_fresh_epochs() {
    let trace = Rc::new(RefCell::new(Trace {
        session: Some(Session::default()),
        ..Trace::default()
    }));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    for generation in 1..=3 {
        r.connect_engine(generation).unwrap();
        assert_eq!(r.engine, 0xb0000001 | ((generation as u64) << 8));
        assert_eq!(r.connect_engine(generation + 1), Err(-16));
        r.reclaim_engine().unwrap();
        assert_eq!(r.connect_engine(generation + 1), Err(-16));
        r.confirm_retired().unwrap();
        assert_eq!(r.requests, generation as u32);
    }
    assert_eq!(trace.borrow().session.as_ref().unwrap().factories, 6);
}

fn payload() -> Payload<'static> {
    Payload {
        image: b"elf",
        installed: b"elf",
        wc_image: b"wc",
        wc_installed: b"wc",
        tools_image: b"pair",
        tools_installed: b"pair",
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
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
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

#[test]
fn development_fork_checks_full_sequence_profile_and_map_before_admission() {
    use hash_frames::{Expected, FORK, FORK_MAGIC, encode, request};

    let parent = Identity::admitted(1, 1, 0xb0000102).unwrap();
    let plan = Plan {
        identity: parent,
        shell: 1,
        parent: fd_startup::SUPERVISOR_PID,
        generation: (1 << 32) + 1,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); SOURCE_COUNT],
        history: [0; PIPE_COUNT],
    };
    let expected = Expected {
        identity: parent,
        parent: plan.parent,
        generation: plan.generation,
        role: Role::Shell,
    };
    let mut raw = [0; FORK];
    raw[..8].copy_from_slice(FORK_MAGIC);
    raw[8..12].copy_from_slice(&1u32.to_le_bytes());
    raw[12..16].copy_from_slice(&(FORK as u32).to_le_bytes());
    raw[16..24].copy_from_slice(&1u64.to_le_bytes());
    encode(&plan, Role::Shell, (&mut raw[32..]).try_into().unwrap()).unwrap();
    let mut tree = Tree::new();
    tree.root(parent, plan.generation).unwrap();
    let (_, sequence) = request(&raw, FORK_MAGIC, expected).unwrap();
    tree.refused_fork(parent, sequence).unwrap();
    assert!(tree.stage(parent, sequence, 2).is_err());
    assert!(request(&raw[..FORK - 1], FORK_MAGIC, expected).is_err());
    for offset in [7, 8, 12, 24, 31, 32, 68, 72, 80, FORK - 1] {
        let mut changed = raw;
        changed[offset] ^= 1;
        assert!(request(&changed, FORK_MAGIC, expected).is_err());
    }
    let mut stale = expected;
    stale.generation = 1;
    assert!(request(&raw, FORK_MAGIC, stale).is_err());
    stale = expected;
    stale.role = Role::Tool;
    assert!(request(&raw, FORK_MAGIC, stale).is_err());
    for bad in [0, u64::MAX] {
        raw[16..24].copy_from_slice(&bad.to_le_bytes());
        assert!(request(&raw, FORK_MAGIC, expected).is_err());
    }
    raw[16..24].copy_from_slice(&((1u64 << 32) + 2).to_le_bytes());
    let (_, future) = request(&raw, FORK_MAGIC, expected).unwrap();
    assert_eq!(tree.stage(parent, future, 2), Err(-22));
    let child = tree.stage(parent, 2, 2).unwrap();
    assert_eq!((child.slot, child.epoch), (2, 1));
    tree.copied(child, child.handle as i64).unwrap();
    tree.ready(child).unwrap();
    tree.terminal(child, (24, 1, 1)).unwrap();
    for step in [
        Settlement::Streams,
        Settlement::Files,
        Settlement::Endpoints,
        Settlement::NativeReclaim,
    ] {
        assert_eq!(tree.reaped(parent, child), Err(-11));
        tree.settled(child, step, 0).unwrap();
    }
    assert_eq!(tree.reaped(parent, child), Ok(23 << 8));
    assert!(tree.reaped(parent, child).is_err());
}

#[test]
fn development_results_bind_role_full_sequence_and_closed_status() {
    use hash_frames::{decode_receipt, receipt};

    let child = i64::from(Identity::admitted(2, 1, 0xb0000103).unwrap().pid);
    for (tag, value) in [
        (b"AEZFR001", child),
        (b"AEZFC001", child),
        (b"AEZER001", -13),
    ] {
        for sequence in [65535, 65536, (1u64 << 32) + 1, u64::MAX - 1] {
            let raw = receipt(tag, sequence, value).unwrap();
            assert_eq!(decode_receipt(&raw, tag, sequence), Ok(value));
            assert!(decode_receipt(&raw, tag, sequence ^ (1 << 32)).is_err());
            for offset in (0..8).chain(24..32) {
                let mut changed = raw;
                changed[offset] ^= 1;
                assert!(decode_receipt(&changed, tag, sequence).is_err());
            }
            for invalid in [0, i64::MIN, i64::MAX, value + (1 << 32)] {
                let mut changed = raw;
                changed[16..24].copy_from_slice(&invalid.to_le_bytes());
                assert!(decode_receipt(&changed, tag, sequence).is_err());
            }
        }
        for invalid in [0, u64::MAX] {
            assert!(receipt(tag, invalid, value).is_err());
            let mut raw = receipt(tag, 1, value).unwrap();
            raw[8..16].copy_from_slice(&invalid.to_le_bytes());
            assert!(decode_receipt(&raw, tag, invalid).is_err());
        }
    }
}
