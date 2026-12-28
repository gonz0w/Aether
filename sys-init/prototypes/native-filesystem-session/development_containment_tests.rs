// SPDX-License-Identifier: BSD-2-Clause
//! Exercise the actual Owner cleanup reserve with controlled kernel replies.
use super::*;
use af07_transport::Kernel;
use std::{boxed::Box, cell::RefCell, rc::Rc, vec::Vec};

const ENGINE: u64 = 0xb0000101;
#[derive(Default)]
struct Trace {
    calls: Vec<u64>,
    #[cfg(native_interactive)]
    elapsed_ns: i64,
    output: Vec<u8>,
    #[cfg(native_development_desktop)]
    desktop_result: Option<Status>,
    #[cfg(native_development_desktop)]
    pty_result: Option<Status>,
    #[cfg(native_development_desktop)]
    pty_packets: Vec<u64>,
    #[cfg(native_development_desktop)]
    desktop_bytes: Vec<u8>,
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
        #[cfg(native_development_desktop)]
        if self.0.borrow().desktop_result.is_some() {
            assert!(writing);
            self.0.borrow_mut().desktop_bytes.extend_from_slice(bytes);
            return bytes.len() as i64;
        }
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
        #[cfg(native_interactive)]
        if op == 0x2800f {
            assert_eq!((handle, arg), (0, 0));
            return (trace.elapsed_ns, 0, 0);
        }
        #[cfg(native_development_desktop)]
        if op == 0x2801b {
            assert_eq!(handle, 0xa001);
            trace.pty_packets.push(arg);
            return trace.pty_result.unwrap();
        }
        #[cfg(native_desktop_restart)]
        if op == 0x2801c {
            assert_eq!((handle, arg), (0xa001, 0));
            trace.calls.push(op);
            return trace.desktop_result.unwrap();
        }
        #[cfg(native_development_desktop)]
        if op == 0x28018 {
            trace.calls.push(op);
            return trace.desktop_result.unwrap();
        }
        #[cfg(fs_visible_roles)]
        if op == 0x2801c {
            assert_eq!((handle, arg), (0xa001, 0));
            trace.calls.push(op);
            return (-5, 0, 0);
        }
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
        #[cfg(fs_development_cc)]
        runner_image: b"runner",
        #[cfg(fs_development_cc)]
        runner_slot: 0,
        #[cfg(fs_development_cc)]
        runner_delta: 0,
        #[cfg(fs_development_cc)]
        puff_sources: &[],
        #[cfg(fs_development_cc)]
        zlib_sources: &[],
        #[cfg(fs_development_make)]
        make_image: b"make",
        #[cfg(fs_development_make)]
        make_installed: b"make",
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

#[cfg(native_development_desktop)]
#[test]
fn development_desktop_keeps_shell_modes_and_returns_normal_escape_failure() {
    for result in [0, 130, 1, -16, -32] {
        let trace = Rc::new(RefCell::new(Trace::default()));
        let mut slot = Box::new(MaybeUninit::uninit());
        let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
        let id = Identity::admitted(1, 1, 0xb0000102).unwrap();
        r.tree.root(id, 1).unwrap();
        r.peers[0].ends[3] = End { cap: 0xd1000102, owned: true, ..End::EMPTY };
        let who = serial_tty::Caller { identity: id.handle, generation: 1 };
        let (mut terminal, refs) = serial_tty::Terminal::admit(id.handle, who,
            [serial_tty::Rights::READ.union(serial_tty::Rights::MODE), serial_tty::Rights::WRITE, serial_tty::Rights::WRITE],
            serial_tty::Mode::IMMEDIATE).unwrap();
        let state = tty_mode::State::admit(&mut terminal, &refs, who).unwrap();
        let before = terminal.mode_state(who, &refs.stdin).unwrap();
        r.tty = Some((terminal, refs, who, state));
        trace.borrow_mut().desktop_result = Some((result, 0, 0));
        let mut frame = [0; 32];
        frame[..4].copy_from_slice(&0x18u32.to_le_bytes());
        frame[4..8].copy_from_slice(&tty_mode::CONTROL.to_le_bytes());
        #[cfg(fs_visible_roles)]
        if result == 0 {
            // No live filesystem loan. Abort once and clear the entire page.
            for (selector, offset) in [(1, 0), (7, 0), (7, 1)] {
                trace.borrow_mut().desktop_result = Some((4, selector, offset));
                let mut work = [0x55; 4096];
                assert_eq!(r.stream_request(0, &frame, &mut work), Ok(true));
                assert_eq!(work, [0; 4096]);
                assert_eq!(word(&trace.borrow().desktop_bytes, 0) as i32, -5);
                let mut t = trace.borrow_mut();
                // Native::serial records a zero for each 16-byte chunk of the marker.
                assert_eq!(t.output.as_slice(), b"AETHER DESKTOP CONSOLE v=1\n");
                assert_eq!(t.calls.as_slice(), &[0, 0, 0x28018, 0x2801c]);
                t.output.clear();
                t.calls.clear();
                t.desktop_bytes.clear();
                t.desktop_result = Some((0, 0, 0));
            }
        }
        assert_eq!(r.stream(0, &frame), Ok(true));
        let reply: [u8; 32] = trace.borrow().desktop_bytes.as_slice().try_into().unwrap();
        assert_eq!(word(&reply, 0) as i32, if result < 0 { result as i32 } else { 0 });
        assert_eq!(word(&reply, 8), if result < 0 { 0 } else { result as u32 });
        assert_eq!(r.id(0).unwrap(), id);
        if result != -32 {
            let (terminal, refs, who, _) = r.tty.as_ref().unwrap();
            assert_eq!(terminal.mode_state(*who, &refs.stdin).unwrap(), before);
        } else {
            assert!(r.console.closed);
        }
        if result != -32 {
            assert_eq!(r.stream(0, &frame), Ok(true));
            assert_eq!(r.id(0).unwrap(), id);
        }
        assert_eq!(trace.borrow().calls.iter().filter(|&&op| op == 0x28018).count(), if result == -32 { 1 } else { 2 });
    }
}

#[cfg(native_development_desktop)]
#[test]
fn development_desktop_refuses_children_before_kernel_or_terminal_access() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    trace.borrow_mut().desktop_result = Some((0, 0, 0));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    // This rejection writes a reply without first entering desktop control.
    #[cfg(native_interactive)]
    r.budget.observe(&mut r.kernel).unwrap();
    let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
    r.tree.root(root, 1).unwrap();
    r.peers[0].ends[3] = End { cap: 0xd1000102, owned: true, ..End::EMPTY };
    let child = r.tree.stage(root, 1, 2).unwrap();
    r.tree.copied(child, child.handle as i64).unwrap();
    r.tree.ready(child).unwrap();
    let mut frame = [0; 32];
    frame[..4].copy_from_slice(&0x18u32.to_le_bytes());
    frame[4..8].copy_from_slice(&tty_mode::CONTROL.to_le_bytes());
    assert_eq!(r.stream(0, &frame), Ok(true));
    let trace = trace.borrow();
    assert_eq!(word(&trace.desktop_bytes, 0) as i32, -16);
    assert!(!trace.calls.contains(&0x28018));
}

#[cfg(native_development_desktop)]
#[test]
fn graphical_pty_keeps_slave_modes_and_retires_input_before_serial_return() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    let id = Identity::admitted(1, 1, 0xb0000102).unwrap();
    r.tree.root(id, 1).unwrap();
    r.peers[0].ends[3] = End { cap: 0xd1000102, owned: true, ..End::EMPTY };
    let who = serial_tty::Caller { identity: id.handle, generation: 1 };
    let (mut terminal, refs) = serial_tty::Terminal::admit(id.handle, who,
        [serial_tty::Rights::READ.union(serial_tty::Rights::MODE), serial_tty::Rights::WRITE, serial_tty::Rights::WRITE],
        serial_tty::Mode::IMMEDIATE).unwrap();
    let state = tty_mode::State::admit(&mut terminal, &refs, who).unwrap();
    let before = terminal.mode_state(who, &refs.stdin).unwrap();
    r.tty = Some((terminal, refs, who, state));
    trace.borrow_mut().desktop_result = Some((2, 0, 40 | (24 << 16)));
    let mut frame = [0; 32];
    frame[..4].copy_from_slice(&0x18u32.to_le_bytes());
    frame[4..8].copy_from_slice(&tty_mode::CONTROL.to_le_bytes());
    assert_eq!(r.stream(0, &frame), Ok(true));
    assert!(r.console.pty.attached);
    assert_eq!(r.console.pty.write(b"abc"), 3);
    trace.borrow_mut().pty_result = Some((2, 256, 80 | (25 << 16)));
    assert_eq!(r.poll_console(), Ok(true));
    assert_eq!(trace.borrow().pty_packets[0], 0x0300000000636261);
    assert_eq!(r.console.pty.size, 80 | (25 << 16));
    assert_eq!(r.console.read(&mut [0]), 1); // FF is data, never a serial escape.
    frame[..4].copy_from_slice(&0x19u32.to_le_bytes());
    trace.borrow_mut().desktop_bytes.clear();
    assert_eq!(r.stream(0, &frame), Ok(true));
    assert_eq!(word(&trace.borrow().desktop_bytes, 8), 80 | (25 << 16));
    trace.borrow_mut().pty_result = Some((2, 66, 80 | (25 << 16)));
    assert_eq!(r.poll_console(), Ok(true));
    trace.borrow_mut().pty_result = Some((130, 0, 0));
    assert_eq!(r.poll_console(), Ok(true));
    assert!(!r.console.pty.attached);
    let mut byte = [0];
    assert_eq!(r.console.read(&mut byte), 1);
    assert_eq!(byte, [3]);
    assert_eq!(r.console.read(&mut byte), -11);
    let (terminal, refs, who, _) = r.tty.as_ref().unwrap();
    assert_eq!(terminal.mode_state(*who, &refs.stdin).unwrap(), before);
    assert_eq!(r.id(0).unwrap(), id);
}

#[cfg(native_development_desktop)]
#[test]
fn dual_partial_start_returns_failure_only_after_the_first_shell_is_settled() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    trace.borrow_mut().desktop_result = Some((3, 0, 40 | (24 << 16)));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
    r.tree.root(root, 1).unwrap();
    r.peers[0].ends[3] = End { cap: 0xd1000102, owned: true, ..End::EMPTY };
    let who = serial_tty::Caller { identity: root.handle, generation: 1 };
    let (mut terminal, refs) = serial_tty::Terminal::admit(root.handle, who,
        [serial_tty::Rights::READ.union(serial_tty::Rights::MODE), serial_tty::Rights::WRITE, serial_tty::Rights::WRITE],
        serial_tty::Mode::IMMEDIATE).unwrap();
    let state = tty_mode::State::admit(&mut terminal, &refs, who).unwrap();
    r.tty = Some((terminal, refs, who, state));
    let mut frame = [0; 32];
    frame[..4].copy_from_slice(&0x18u32.to_le_bytes());
    frame[4..8].copy_from_slice(&tty_mode::CONTROL.to_le_bytes());
    assert_eq!(r.stream(0, &frame), Ok(true));
    assert!(r.dual.active);
    r.tree.graphical = true;
    let first = r.tree.graphical_root(1, 2).unwrap();
    r.open_graphical_tty(0, first).unwrap();
    // No second process exists. Model the first shell's confirmed stop.
    r.tree.terminal(first, (144, 0, 3)).unwrap();
    for kind in [Settlement::Streams, Settlement::Files, Settlement::Endpoints, Settlement::NativeReclaim] {
        r.tree.settled(first, kind, 0).unwrap();
    }
    assert_eq!(r.finish_dual((3, 0, 0)), Err(-5));
    assert!(trace.borrow().desktop_bytes.is_empty());
    #[cfg(native_interactive)]
    { trace.borrow_mut().elapsed_ns = 1; }
    assert_eq!(r.finish_dual((1, if cfg!(native_interactive) { 1 } else { 0 }, 0)), Ok(true));
    assert_eq!(word(&trace.borrow().desktop_bytes, 8), 1);
    assert!(!r.dual.active);
    assert_eq!(r.id(0).unwrap(), root);
    assert!(r.tree.at(1).is_none() && r.tree.at(2).is_none());
    assert_eq!(r.tty.as_ref().unwrap().2.identity, root.handle);
}

#[cfg(native_development_desktop)]
#[test]
fn development_dual_rejects_retired_master_metadata_before_new_shells() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace), payload()).unwrap();
    for closed in 1..=3 {
        assert_eq!(r.begin_dual(40 | (24 << 16) | (closed << 33)), Err(-5));
        assert!(!r.dual.active);
    }
    r.begin_dual(40 | (24 << 16)).unwrap();
    assert_eq!(r.begin_dual(40 | (24 << 16)), Err(-16));
}

#[cfg(native_development_desktop)]
#[test]
fn development_dual_reopens_with_fresh_shells_modes_and_empty_queues() {
    let trace = Rc::new(RefCell::new(Trace {
        desktop_result: Some((3, 0, 40 | (24 << 16))),
        ..Trace::default()
    }));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
    r.tree.root(root, 1).unwrap();
    r.peers[0].ends[3] = End { cap: 0xd1000102, owned: true, ..End::EMPTY };
    let who = serial_tty::Caller { identity: root.handle, generation: 1 };
    let (mut terminal, refs) = serial_tty::Terminal::admit(root.handle, who,
        [serial_tty::Rights::READ.union(serial_tty::Rights::MODE), serial_tty::Rights::WRITE, serial_tty::Rights::WRITE],
        serial_tty::Mode::IMMEDIATE).unwrap();
    let state = tty_mode::State::admit(&mut terminal, &refs, who).unwrap();
    let mode = terminal.mode_state(who, &refs.stdin).unwrap();
    r.tty = Some((terminal, refs, who, state));
    let mut old = [None; 2];
    for epoch in 1..=2 {
        r.begin_dual(40 | (24 << 16)).unwrap();
        r.tree.graphical = true;
        for index in 0..2 {
            let generation = r.allocate_map().unwrap();
            let id = r.tree.graphical_root(index + 1, generation).unwrap();
            assert_eq!(id.epoch, epoch);
            r.open_graphical_tty(index, id).unwrap();
            r.swap_graphical(index);
            let (terminal, refs, who, _) = r.tty.as_ref().unwrap();
            if let Some((prior, prior_refs, prior_who)) = old[index] {
                assert_ne!(id.handle, prior);
                assert!(terminal.mode_state(prior_who, &prior_refs).is_err());
            }
            old[index] = Some((id.handle, refs.stdin, *who));
            assert_eq!(r.console.pty.len, 0);
            assert_eq!(r.console.read(&mut [0]), -11);
            assert_eq!(r.console.pty.write(b"old-output"), 10);
            r.swap_graphical(index);
            trace.borrow_mut().pty_result = Some((3, b'q' as u64 + 1,
                40 | (24 << 16) | ((index as u64) << 32)));
            assert_eq!(r.poll_dual(#[cfg(native_desktop_restart)] &mut [0; 4096]), Ok(true));
            // Model the kernel's confirmed terminal and all four settlement
            // receipts. finish_dual must reap before reuse can occur.
            r.tree.terminal(id, (144, 0, 3)).unwrap();
            for kind in [Settlement::Streams, Settlement::Files, Settlement::Endpoints, Settlement::NativeReclaim] {
                r.tree.settled(id, kind, 0).unwrap();
            }
        }
        trace.borrow_mut().desktop_bytes.clear();
        #[cfg(native_interactive)]
        { trace.borrow_mut().elapsed_ns = i64::from(epoch); }
        let stop = if cfg!(native_interactive) { u64::from(epoch) } else { 0 };
        assert_eq!(r.finish_dual((0, stop, 0)), Ok(true));
        assert!(!r.dual.active);
        assert!(r.tree.at(1).is_none() && r.tree.at(2).is_none());
        assert_eq!(r.console.read(&mut [0]), -11);
        assert_eq!(r.id(0).unwrap(), root);
        let (terminal, refs, who, _) = r.tty.as_ref().unwrap();
        assert_eq!(terminal.mode_state(*who, &refs.stdin).unwrap(), mode);
        assert_eq!(word(&trace.borrow().desktop_bytes, 8), 0);
    }
    assert_eq!(r.tree.counts(), Ok((4, 4)));
}

#[cfg(native_development_desktop)]
#[test]
fn dual_master_dispatch_routes_bytes_only_to_the_selected_tty() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    r.begin_dual(40 | (24 << 16)).unwrap();
    let first = Identity::admitted(2, 1, 0xb0000103).unwrap();
    let second = Identity::admitted(3, 1, 0xb0000104).unwrap();
    r.open_graphical_tty(0, first).unwrap();
    r.open_graphical_tty(1, second).unwrap();
    for (index, text) in [(0, b"one"), (1, b"two")] {
        r.swap_graphical(index);
        assert_eq!(r.console.pty.write(text), 3);
        r.swap_graphical(index);
    }
    trace.borrow_mut().pty_result = Some((3, b'b' as u64 + 1, 80 | (25 << 16) | (1 << 32)));
    assert_eq!(r.poll_dual(#[cfg(native_desktop_restart)] &mut [0; 4096]), Ok(true));
    assert_eq!(trace.borrow().pty_packets[0] & 0x00ff_ffff_ffff_ffff, 0x656e6f);
    r.swap_graphical(0);
    assert_eq!(r.console.pty.len, 0);
    let mut byte = [0];
    assert_eq!(r.console.read(&mut byte), -11);
    r.swap_graphical(0);
    r.swap_graphical(1);
    assert_eq!(r.console.pty.size, 80 | (25 << 16));
    assert_eq!(r.console.read(&mut byte), 1);
    assert_eq!(byte, *b"b");
    r.swap_graphical(1);
    trace.borrow_mut().pty_result = Some((3, b'a' as u64 + 1, 40 | (24 << 16)));
    assert_eq!(r.poll_dual(#[cfg(native_desktop_restart)] &mut [0; 4096]), Ok(true));
    assert_eq!(trace.borrow().pty_packets[1] & 0x00ff_ffff_ffff_ffff, 0x6f7774);
    r.swap_graphical(0);
    assert_eq!(r.console.read(&mut byte), 1);
    assert_eq!(byte, *b"a");
    r.swap_graphical(0);
    assert!(!r.console.pty.attached);
    assert!(!r.dual.swapped);
}

#[cfg(native_interactive)]
#[test]
fn interactive_runtime_uses_granted_elapsed_clock_and_retains_cleanup_reserve() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    r.budget.observe(&mut r.kernel).unwrap();
    let reserve = r.budget.reserve;
    trace.borrow_mut().elapsed_ns = 180_000_000_000;
    assert_eq!(r.budget.observe(&mut r.kernel), Err(-110));
    r.budget.lifetime.active();
    r.budget.observe(&mut r.kernel).unwrap();
    let saved = r.budget.lifetime.operation().unwrap();
    trace.borrow_mut().elapsed_ns = 240_000_000_000;
    assert_eq!(r.budget.observe(&mut r.kernel), Err(-110));
    r.budget.lifetime.restore(saved);
    trace.borrow_mut().elapsed_ns = 300_000_000_000;
    r.budget.observe(&mut r.kernel).unwrap();
    r.budget.failed = -32;
    assert_eq!(r.budget.lifetime.replenish(r.budget.failed), Err(-32));
    assert_eq!(r.budget.reserve, reserve);
}

#[cfg(all(native_interactive, native_development_desktop))]
#[test]
fn interactive_partial_start_requires_settlement_and_preserves_serial_identity() {
    dual_partial_start_returns_failure_only_after_the_first_shell_is_settled();
}

#[cfg(all(native_interactive, fs_development_cc))]
#[test]
fn interactive_compiler_requires_one_graphical_child_and_file_input() {
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(Default::default()), payload()).unwrap();
    let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
    r.tree.root(root, 1).unwrap();
    r.dual.active = true;
    r.tree.graphical = true;
    let left = r.tree.graphical_root(1, 2).unwrap();
    let right = r.tree.graphical_root(2, 3).unwrap();
    let identity = r.tree.stage(left, 1, 4).unwrap();
    let mut plan = Plan {
        identity, shell: 1, parent: left.pid, generation: 4,
        bindings: [Binding::default(); 16], sources: [Source::default(); SOURCE_COUNT],
        history: [0; PIPE_COUNT],
    };
    for path in [b"/bin/cc".as_slice(), b"/bin/run"] {
        for kind in [2, 4] {
            plan.bindings[0] = Binding { kind, selector: 3, cloexec: 0 };
            assert!(!r.graphical_command(3, path, &plan));
        }
        plan.bindings[0].kind = 3;
        assert!(r.graphical_command(3, path, &plan));
        plan.parent = right.pid;
        assert!(!r.graphical_command(3, path, &plan));
        plan.parent = left.pid;
        plan.bindings[1].kind = 2;
        assert!(!r.graphical_command(3, path, &plan));
        plan.bindings[1].kind = 4;
    }
    r.tree.stage(right, 1, 5).unwrap();
    assert!(!r.graphical_command(3, b"/bin/cc", &plan));
}

#[cfg(all(fs_visible_roles, native_development_desktop))]
#[test]
fn visible_namespace_keeps_network_images_and_personal_config_distinct() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    trace.borrow_mut().desktop_result = Some((0, 0, 0));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    let mut count = 0;
    let mut ends = [End::EMPTY; 4];
    let mut io = Namespace {
        kernel: Native(trace.clone()), reader: 71, writer: 72, budget: &mut r.budget,
        count: &mut count, ends: &mut ends, bodies: 0, cleanup: false,
        import_phase: 8, closed: None,
    };
    let mut expected = Vec::new();
    let network = cfg!(native_desktop_network);
    let personal = cfg!(all(native_desktop_network, native_desktop_personal));
    for (role, offset, reserved, phase, allowed) in [
        (0u64, 0u64, 0u64, 8, false),
        (7, 4096, 0, 8, network), (7, 1, 0, 8, false),
        (8, 0, 0, 8, network), (9, 5 * 1024 * 1024 - 4096, 0, 8, network),
        (9, 5 * 1024 * 1024, 0, 8, false), (10, 0, 0, 8, personal),
        (10, 4096, 0, 8, false), (10, 1, 0, 8, false),
        (10, 0, 1, 8, false), (10, 0, 0, 4, false), (11, 0, 0, 8, false),
        (7, 0, 1, 8, false), (7, 0, 0, 4, false),
        (6, 4096, 0, 8, true), (7, 0, 0, 8, true),
    ] {
        io.import_phase = phase;
        let mut request = [0; 64];
        request[..8].copy_from_slice(b"AFSRPC09");
        for (at, value) in [(8, 20), (16, 1), (24, role), (32, offset), (40, reserved)] {
            request[at..at + 8].copy_from_slice(&value.to_le_bytes());
        }
        assert_eq!(io.send(&request), if allowed { Ok(()) } else { Err(-22) });
        if allowed { expected.extend_from_slice(&request); }
        assert_eq!(trace.borrow().desktop_bytes, expected);
    }
    io.disarm();
    assert_eq!(count, if personal { 6 } else if network { 5 } else { 2 });
}

#[cfg(native_desktop_restart)]
#[test]
fn development_restart_refused_page_resumes_both_shells_without_replay() {
    let trace = Rc::new(RefCell::new(Trace::default()));
    let mut slot = Box::new(MaybeUninit::uninit());
    let r = Runtime::initialize_in_place(&mut slot, Native(trace.clone()), payload()).unwrap();
    r.begin_dual(40 | (24 << 16)).unwrap();
    r.open_graphical_tty(0, Identity::admitted(2, 1, 0xb0000103).unwrap()).unwrap();
    r.open_graphical_tty(1, Identity::admitted(3, 1, 0xb0000104).unwrap()).unwrap();
    assert!(!r.files_live);
    r.swap_graphical(0);
    assert_eq!(r.console.pty.write(b"one"), 3);
    r.swap_graphical(0);
    trace.borrow_mut().pty_result = Some((4, 1, 0));
    trace.borrow_mut().desktop_result = Some((3, 98, 40 | (24 << 16) | (1 << 32)));
    let mut work = [99; 4096];
    assert_eq!(r.poll_dual(&mut work), Ok(true));
    assert_eq!(work, [0; 4096]);
    assert_eq!(trace.borrow().pty_packets.len(), 1);
    assert_eq!(trace.borrow().calls.iter().filter(|&&op| op == 0x2801c).count(), 1);
    assert!(r.dual.active);
    r.swap_graphical(0);
    assert!(r.tty.is_some());
    assert_eq!(r.console.pty.len, 0);
    r.swap_graphical(0);
    r.swap_graphical(1);
    assert!(r.tty.is_some());
    let mut byte = [0];
    assert_eq!(r.console.read(&mut byte), 1);
    assert_eq!(&byte, b"a");
    r.swap_graphical(1);
}
