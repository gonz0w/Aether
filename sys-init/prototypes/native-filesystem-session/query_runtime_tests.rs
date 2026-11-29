// SPDX-License-Identifier: BSD-2-Clause
//! Actual query Runtime transitions with only clock/native leaf observations doubled.
use super::*;
use af07_transport::Kernel;
use std::{boxed::Box, vec};
use std::{cell::RefCell, rc::Rc, vec::Vec};

#[derive(Default)]
struct Transfers {
    bytes: Vec<u8>,
    chunks: Vec<(u64, usize, bool)>,
}
#[derive(Clone, Default)]
struct Clock(Option<Rc<RefCell<Transfers>>>);
impl Kernel for Clock {
    fn transfer(&mut self, cap: u64, bytes: &mut [u8], writing: bool) -> i64 {
        let trace = self.0.as_ref().expect("unexpected transfer");
        assert!(writing);
        let mut trace = trace.borrow_mut();
        trace.chunks.push((cap, bytes.len(), writing));
        let accepted = bytes.len().min(7);
        trace.bytes.extend_from_slice(&bytes[..accepted]);
        accepted as i64
    }
    fn wait(&mut self, _: u64) -> i64 {
        panic!("unexpected wait")
    }
    fn close(&mut self, _: u64) -> i64 {
        panic!("unexpected close")
    }
}
impl Control for Clock {
    fn observe_events(&mut self) -> Status {
        (0, 1, 100)
    }
    fn park_events(&mut self, _: u64, _: Option<Deadline>) -> Status {
        panic!("unexpected park")
    }
    fn ctl(&mut self, _: u64, _: u64, _: u64) -> Status {
        panic!("unexpected ctl")
    }
    fn engine(&mut self, _: u64, _: u64) -> i64 {
        panic!("unexpected engine")
    }
    fn delegate(&mut self, _: u64, _: &[u64; 3]) -> i64 {
        panic!("unexpected delegate")
    }
    fn launch(&mut self, _: &[u8; 272], _: u64, _: u64) -> i64 {
        panic!("unexpected launch")
    }
    fn copy(&mut self, _: u64, _: u32, _: u64, _: u64, _: u64) -> i64 {
        panic!("unexpected copy")
    }
    fn serial(&mut self, _: bool, _: &mut [u8]) -> i64 {
        panic!("unexpected serial")
    }
    fn exec(&mut self, _: u64, _: u64, _: &[u8; 272]) -> i64 {
        panic!("unexpected exec")
    }
    fn receipt(&mut self, _: u64) -> Status {
        panic!("unexpected receipt")
    }
    fn publish(&mut self, _: u64, _: u64) -> i64 {
        panic!("unexpected publish")
    }
}
impl AppControl for Clock {
    fn launch_app(&mut self, _: &[u8; 320], _: u64, _: u64) -> i64 {
        panic!("unexpected app")
    }
}
fn payload(phase: u8) -> Payload<'static> {
    let sizes = [
        270264usize,
        19,
        0,
        1208,
        211504,
        9717,
        4422,
        41089,
        3101,
        1757,
    ];
    let selected = match phase {
        1 => 0..4,
        2 => 4..10,
        _ => 0..0,
    };
    let mut raw = vec![0u8; 1024 + sizes[selected.clone()].iter().sum::<usize>()];
    raw[..8].copy_from_slice(b"AEPQ0001");
    let p = |r: &mut [u8], at: usize, n: usize| {
        r[at..at + 4].copy_from_slice(&(n as u32).to_le_bytes())
    };
    let len = raw.len();
    for (at, n) in [(8, 1), (12, phase as usize), (16, 10), (20, len)] {
        p(&mut raw, at, n);
    }
    let mut offset = 1024;
    for (i, n) in sizes.into_iter().enumerate() {
        let at = 64 + i * 64;
        p(&mut raw, at, i + 1);
        p(
            &mut raw,
            at + 4,
            if i == 0 || i == 4 { 0o700 } else { 0o600 },
        );
        p(&mut raw, at + 8, n);
        if selected.contains(&i) && n != 0 {
            p(&mut raw, at + 12, offset);
            offset += n;
        }
    }
    Payload::parse(Box::leak(raw.into_boxed_slice()), phase).unwrap()
}
#[cfg(not(native_package_hash_cold))]
#[test]
fn query_seed_finish_accepts_actual_seventy_eight_effects_without_shell_cleanup() {
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let runtime = Runtime::initialize_in_place(&mut storage, Clock::default(), payload(1)).unwrap();
    runtime.phase = RunPhase::Seed;
    runtime.engine = 0xb0000101;
    runtime.files_live = true;
    runtime.budget.deadline = Deadline::after(0, 24000).unwrap();
    runtime.mutations = runtime.payload.seed_mutations();
    assert_eq!(runtime.mutations, 78);
    // A seed has no admitted root. Its unused stream factory is not an actual
    // caller to terminate; only the cold dispatch path requires that settlement.
    assert_eq!(runtime.finish_seed(), Ok(()));
    assert!(matches!(runtime.phase, RunPhase::Finish));
    assert_eq!(runtime.budget.deadline.get(), 6100);
    assert_eq!(runtime.finish_seed(), Err(-9));
}
#[test]
fn query_root_launch_packs_selected_command_and_six_real_environment_values() {
    for (phase, argc, command) in [(3, 4, b"list".as_slice()), (4, 5, b"files".as_slice())] {
        let mut raw = [0xff; 512];
        query_launch_arguments(&mut raw, phase).unwrap();
        assert_eq!(u16::from_le_bytes(raw[0..2].try_into().unwrap()), argc);
        assert_eq!(u16::from_le_bytes(raw[2..4].try_into().unwrap()), 6);
        assert_eq!(u16::from_le_bytes(raw[6..8].try_into().unwrap()), 1);
        let offset = u16::from_le_bytes(raw[20..22].try_into().unwrap()) as usize;
        assert_eq!(&raw[128 + offset..128 + offset + command.len()], command);
        let strings = &raw[128..];
        for item in [b"ROOT=/pkg".as_slice(), b"TMPDIR=/tmp", b"PWD=/pm"] {
            assert!(strings.windows(item.len()).any(|s| s == item));
        }
    }
    assert_eq!(query_launch_arguments(&mut [0; 512], 1), Err(-22));
}

fn namespace_budget() -> Budget {
    Budget {
        left: 1000,
        reserve: 12,
        deadline: Deadline::after(0, 6000).unwrap(),
        sequence: 0,
        tick: 0,
        failed: 0,
    }
}
fn namespace<'a>(
    budget: &'a mut Budget,
    count: &'a mut u32,
    ends: &'a mut [End; 4],
    trace: Rc<RefCell<Transfers>>,
) -> Namespace<Clock> {
    Namespace {
        kernel: Clock(Some(trace)),
        reader: 71,
        writer: 72,
        budget,
        count,
        ends,
        bodies: 0,
        cleanup: false,
        closed: None,
    }
}
fn directory_frame(op: u64) -> Message {
    let mut frame = [0; 64];
    frame[..8].copy_from_slice(b"AFSRPC09");
    for (offset, value) in [(8, op), (16, 1), (24, 3)] {
        frame[offset..offset + 8].copy_from_slice(&value.to_le_bytes());
    }
    frame
}
#[test]
fn query_namespace_directory_request_has_exact_transfer_and_one_request_credit() {
    let mut budget = namespace_budget();
    let mut count = 41;
    let mut ends = [End::EMPTY; 4];
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let frame = directory_frame(15);
    let input = frame;
    let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
    let result = Channel::send(&mut io, &frame);
    let body_count = io.bodies;
    io.disarm();
    if cfg!(native_package_hash_cold) {
        assert_eq!(result, Ok(()));
        assert_eq!(count, 42);
        assert_eq!(body_count, 0);
        let observed = trace.borrow();
        assert_eq!(observed.bytes, input);
        assert_eq!(observed.chunks.len(), 10);
        assert!(
            observed
                .chunks
                .iter()
                .all(|&(cap, n, writing)| cap == 72 && writing && n > 0 && n <= 16)
        );
        assert_eq!(budget.left, 980);
        assert_eq!(budget.reserve, 12);
        assert_eq!(budget.tick, 100);
    } else {
        assert_eq!(result, Err(-22));
        assert_eq!(count, 41);
        assert_eq!(budget.left, 1000);
        assert!(trace.borrow().chunks.is_empty());
    }
    assert_eq!(frame, input);
}
#[test]
fn query_namespace_reserved_operations_cannot_consume_credit_or_transfer() {
    let mut budget = namespace_budget();
    let mut count = 17;
    let mut ends = [End::EMPTY; 4];
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
    for op in [0, 13, 16, u64::MAX] {
        assert_eq!(Channel::send(&mut io, &directory_frame(op)), Err(-22));
    }
    let mut wrong = directory_frame(15);
    wrong[0] ^= 1;
    assert_eq!(Channel::send(&mut io, &wrong), Err(-22));
    io.disarm();
    assert_eq!(count, 17);
    assert_eq!(budget.left, 1000);
    assert!(trace.borrow().bytes.is_empty());
}
#[cfg(native_package_hash_cold)]
#[test]
fn query_namespace_directory_request_respects_shutdown_and_request_reserve() {
    let mut budget = namespace_budget();
    let mut count = 256 - SHUTDOWN_REQUESTS;
    let mut ends = [End::EMPTY; 4];
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
    assert_eq!(Channel::send(&mut io, &directory_frame(15)), Err(-28));
    io.disarm();
    assert_eq!(count, 256 - SHUTDOWN_REQUESTS);
    count = 0;
    let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
    io.cleanup = true;
    assert_eq!(Channel::send(&mut io, &directory_frame(15)), Err(-28));
    io.disarm();
    assert_eq!(count, 0);
    assert_eq!(budget.left, 1000);
    assert_eq!(budget.reserve, 12);
    assert!(trace.borrow().chunks.is_empty());
}

#[test]
fn query_reentered_shell_allocates_a_child_above_the_committed_map() {
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let runtime = Runtime::initialize_in_place(&mut storage, Clock::default(), payload(3)).unwrap();
    let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
    runtime.tree.root(root, 1).unwrap();
    runtime.next_map = 4;
    let shell = runtime.tree.stage(root, 1, 4).unwrap();
    runtime.tree.copied(shell, shell.handle as i64).unwrap();
    runtime.tree.ready(shell).unwrap();
    runtime.tree.exec_begin(shell, 2).unwrap();
    let committed = runtime.exec_map(4).unwrap();
    runtime.tree.shell_committed(shell, committed).unwrap();
    assert_eq!(committed, 5);
    let mut plan = Plan {
        identity: shell,
        shell: 1,
        parent: root.pid,
        generation: committed,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); SOURCE_COUNT],
        history: [0; PIPE_COUNT],
    };
    plan.bindings[0] = Binding {
        kind: 6,
        selector: 1,
        cloexec: 0,
    };
    let mut request = [0; hash_frames::FORK];
    request[..8].copy_from_slice(hash_frames::FORK_MAGIC);
    request[8..12].copy_from_slice(&1u32.to_le_bytes());
    request[12..16].copy_from_slice(&(hash_frames::FORK as u32).to_le_bytes());
    request[16..24].copy_from_slice(&1u64.to_le_bytes());
    hash_frames::encode(&plan, Role::Shell, (&mut request[32..]).try_into().unwrap()).unwrap();
    let expected = hash_frames::Expected {
        identity: shell,
        parent: root.pid,
        generation: committed,
        role: Role::Shell,
    };
    let (_, sequence) = hash_frames::request(&request, hash_frames::FORK_MAGIC, expected).unwrap();
    let stale = hash_frames::Expected {
        generation: 4,
        ..expected
    };
    assert!(hash_frames::request(&request, hash_frames::FORK_MAGIC, stale).is_err());
    let generation = runtime.allocate_map().unwrap();
    assert_eq!(generation, 6);
    assert_ne!(generation, committed);
    let child = runtime.tree.stage(shell, sequence, generation).unwrap();
    assert_eq!(runtime.tree.peer(child).unwrap().generation, 6);
    assert_eq!(runtime.tree.peer(shell).unwrap().identity, Some(shell));
    assert_eq!(runtime.exec_map(2), Ok(3));
    assert_eq!(runtime.allocate_map(), Ok(7));
    assert_eq!(runtime.exec_map(u64::MAX - 1), Err(-28));
    assert_eq!(runtime.next_map, 7);
}

#[test]
fn query_pipe_retirement_tracks_exact_capture_debt_and_conservative_frames() {
    fn frame(op: u32, reference: u32, selector: u32, count: u32) -> [u8; 32] {
        let mut raw = [0; 32];
        for (at, value) in [(0, op), (4, reference), (8, selector), (12, count)] {
            raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
        }
        raw
    }
    fn create(streams: &mut State, who: Caller) -> [u8; 32] {
        let Outcome::Reply(reply) =
            streams.request(who, &frame(82, 0x76050001, 1, 0), |_, _| panic!("console"))
        else {
            panic!("pending factory")
        };
        reply
    }
    fn close(streams: &mut State, who: Caller, reply: &[u8; 32], end: usize) {
        assert_eq!(
            streams.request(
                who,
                &frame(3, word(reply, 8 + end * 4), word(reply, 16 + end * 4), 0),
                |_, _| panic!("console")
            ),
            Outcome::Reply([0; 32])
        );
    }
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let runtime = Runtime::initialize_in_place(&mut storage, Clock::default(), payload(3)).unwrap();
    runtime.streams = State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())).unwrap();
    let capture = create(&mut runtime.streams, Caller::Parent);
    assert_eq!(word(&capture, 0), 0);
    let root = Identity::admitted(1, 1, 0xb0000102).unwrap();
    let mut plan = Plan {
        identity: root,
        shell: 1,
        parent: 0,
        generation: 1,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); SOURCE_COUNT],
        history: [0; PIPE_COUNT],
    };
    plan.history[0] = 1;
    for end in 0..2 {
        let selector = word(&capture, 16 + end * 4) as usize;
        plan.bindings[selector] = Binding {
            kind: 2,
            selector: selector as u8,
            cloexec: 0,
        };
        plan.sources[selector] = Source {
            reference: word(&capture, 8 + end * 4),
            selector: selector as u32,
            rights: 1 << end,
            bound: 16,
        };
    }
    runtime
        .streams
        .stage_from(Caller::Parent, 10, &plan)
        .unwrap();
    runtime.streams.child_ready(10).unwrap();
    let child = Caller::Child(1);
    close(&mut runtime.streams, Caller::Parent, &capture, 1);
    close(&mut runtime.streams, child, &capture, 0);
    let read = frame(1, word(&capture, 8), word(&capture, 16), 16);
    assert_eq!(
        runtime
            .streams
            .request(Caller::Parent, &read, |_, _| panic!("console")),
        Outcome::Pending
    );
    runtime.peers[0].frame = read;
    runtime.peers[0].at = 32;
    runtime.peers[0].pending = true;
    // The closed startup/synchronization objects must not inherit the outer
    // capture's debt. Reproduce the old global pinning before the correction.
    for _ in 0..3 {
        let temporary = create(&mut runtime.streams, child);
        assert_eq!(word(&temporary, 0), 0);
        close(&mut runtime.streams, child, &temporary, 0);
        close(&mut runtime.streams, child, &temporary, 1);
        runtime
            .streams
            .retire_idle(runtime.peers.map(|p| p.pending));
    }
    assert_eq!(word(&create(&mut runtime.streams, child), 0) as i32, -23);
    // A same-scan complete factory request has no reference to an old pipe.
    runtime.peers[1].frame = frame(82, 0x76050001, 1, 0);
    runtime.peers[1].at = 32;
    runtime.retire_query_pipes();
    let reused = create(&mut runtime.streams, child);
    assert_eq!(word(&reused, 0), 0);
    assert_eq!(word(&reused, 4), 2);
    assert_eq!(
        runtime
            .streams
            .request(Caller::Parent, &read, |_, _| panic!("console")),
        Outcome::Pending
    );
    close(&mut runtime.streams, child, &reused, 0);
    close(&mut runtime.streams, child, &reused, 1);
    // Keep the other two objects live so allocation observes the closed
    // object's occupancy directly, rather than just probing a no-op retirement.
    for _ in 0..2 {
        assert_eq!(word(&create(&mut runtime.streams, child), 0), 0);
    }
    // Incomplete and unknown frames remain conservative, even without pending.
    runtime.peers[1].at = 16;
    runtime.retire_query_pipes();
    assert_eq!(word(&create(&mut runtime.streams, child), 0) as i32, -23);
    runtime.peers[1].at = 32;
    runtime.peers[1].frame = frame(99, 0, 0, 0);
    runtime.retire_query_pipes();
    assert_eq!(word(&create(&mut runtime.streams, child), 0) as i32, -23);
    // A cached blocking wait cannot reference a stream object.
    runtime.peers[1].frame = frame(68, u32::MAX, 0, 0);
    runtime.peers[1].pending = true;
    runtime.retire_query_pipes();
    assert_eq!(word(&create(&mut runtime.streams, child), 0), 0);
    // Four genuinely held objects still exhaust the fixed pool.
    assert_eq!(word(&create(&mut runtime.streams, child), 0) as i32, -23);
}
