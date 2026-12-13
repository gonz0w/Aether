// SPDX-License-Identifier: BSD-2-Clause
//! Actual query Runtime transitions with only clock/native leaf observations doubled.
#![cfg_attr(native_package_import, allow(dead_code, unused_imports))]
use super::*;
use af07_transport::Kernel;
use std::{boxed::Box, vec};
use std::{cell::RefCell, rc::Rc, vec::Vec};

#[derive(Default)]
struct Transfers {
    transfer_result: Option<i64>,
    #[cfg(native_package_import)]
    reply: Option<(Vec<u8>, usize, usize, Option<usize>)>,
    wait: Option<NamespaceWait>,
    #[cfg(native_package_import)]
    fail_transfer: bool,
    #[cfg(native_package_import)]
    serial: Vec<u8>,
    #[cfg(native_package_import)]
    serial_calls: Vec<usize>,
    #[cfg(native_package_import)]
    serial_result: Option<(usize, i64)>,
    bytes: Vec<u8>,
    chunks: Vec<(u64, usize, bool)>,
}
#[derive(Clone, Default)]
struct Clock(Option<Rc<RefCell<Transfers>>>);
impl Kernel for Clock {
    fn transfer(&mut self, cap: u64, bytes: &mut [u8], writing: bool) -> i64 {
        let trace = self.0.as_ref().expect("unexpected transfer");
        let mut trace = trace.borrow_mut();
        if let Some(result) = trace.transfer_result {
            trace.chunks.push((cap, bytes.len(), writing));
            return result;
        }
        if let Some(wait) = &mut trace.wait {
            return wait.transfer(cap, bytes, writing);
        }
        #[cfg(native_package_import)]
        if trace.fail_transfer {
            return -32;
        }
        #[cfg(native_package_import)]
        if !writing {
            trace.chunks.push((cap, bytes.len(), writing));
            let (frame, offset, split, fail_at) = trace.reply.as_mut().expect("unexpected read");
            if fail_at.is_some_and(|at| *offset >= at) {
                return -5;
            }
            let n = bytes.len().min(*split).min(frame.len() - *offset);
            bytes[..n].copy_from_slice(&frame[*offset..*offset + n]);
            *offset += n;
            return n as i64;
        }
        assert!(writing);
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
        if let Some(trace) = &self.0 {
            if let Some(wait) = &mut trace.borrow_mut().wait {
                wait.observes += 1;
                return wait.observe_reply.unwrap_or((0, wait.sequence, wait.tick));
            }
        }
        (0, 1, 100)
    }
    fn park_events(&mut self, sequence: u64, deadline: Option<Deadline>) -> Status {
        let trace = self.0.as_ref().expect("unexpected park");
        let mut trace = trace.borrow_mut();
        trace
            .wait
            .as_mut()
            .expect("unexpected park")
            .park(sequence, deadline)
    }
    fn ctl(&mut self, op: u64, a: u64, b: u64) -> Status {
        assert_eq!((op, a, b), (0x1fffe, 0, 0));
        let trace = self.0.as_ref().expect("unexpected yield");
        let mut trace = trace.borrow_mut();
        let wait = trace.wait.as_mut().expect("unexpected yield");
        wait.yields += 1;
        wait.tick += 1;
        if wait.tick == 1 && (wait.spurious || wait.hint) {
            if wait.spurious {
                wait.sequence += 1;
            }
            wait.spurious = false;
            wait.hint = false;
        }
        if wait.tick == wait.ready_at {
            wait.sequence += 1;
        }
        (0, 0, 0)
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
    fn serial(&mut self, writing: bool, bytes: &mut [u8]) -> i64 {
        #[cfg(native_package_import)]
        if writing && let Some(trace) = &self.0 {
            let mut trace = trace.borrow_mut();
            trace.serial_calls.push(bytes.len());
            let result = trace.serial_result
                .filter(|(call, _)| *call == trace.serial_calls.len())
                .map_or(bytes.len() as i64, |(_, result)| result);
            let accepted = usize::try_from(result).unwrap_or(0).min(bytes.len());
            trace.serial.extend_from_slice(&bytes[..accepted]);
            return result;
        }
        let _ = (writing, bytes);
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
#[cfg(not(native_package_import))]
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
#[cfg(not(native_package_import))]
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
        #[cfg(native_package_import)]
        credit: CreditTrace::new(true),
        #[cfg(native_package_import)]
        last_namespace_op: 0,
        #[cfg(native_package_import)]
        rmdir_reply: [0; 6],
        #[cfg(native_package_import)]
        rmdir_epoch: 0,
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
        import_phase: 0,
        closed: None,
    }
}
// Controlled event leaves for the actual Namespace/Framed wait path. Counts
// compare the same delayed-readiness schedules as the retained host control;
// they do not predict native scheduling or whole-import timing.
#[derive(Default)]
struct NamespaceWait {
    tick: u64,
    sequence: u64,
    ready_at: u64,
    deadline: u64,
    race: bool,
    spurious: bool,
    hint: bool,
    partial: bool,
    observes: u32,
    transfers: u32,
    completed: u32,
    yields: u32,
    holds: u32,
    immediate: u32,
    received: usize,
    sent: Vec<u8>,
    parks: Vec<u64>,
    observe_reply: Option<Status>,
    park_reply: Option<Status>,
}
impl NamespaceWait {
    fn transfer(&mut self, cap: u64, bytes: &mut [u8], writing: bool) -> i64 {
        assert_eq!(cap, if writing { 72 } else { 71 });
        assert!(!bytes.is_empty() && bytes.len() <= 16);
        self.transfers += 1;
        let accepted = if writing {
            self.sent.len()
        } else {
            self.received
        };
        if self.tick < self.ready_at && !(self.partial && accepted == 0) {
            if self.race {
                self.race = false;
                self.ready_at = self.tick;
                self.sequence += 1;
            }
            return -11;
        }
        let n = bytes.len().min(if self.partial { 7 } else { 16 });
        if writing {
            self.sent.extend_from_slice(&bytes[..n]);
        } else {
            for (i, byte) in bytes[..n].iter_mut().enumerate() {
                *byte = (accepted + i) as u8;
            }
            self.received += n;
        }
        self.completed += 1;
        self.sequence += 1;
        n as i64
    }
    fn park(&mut self, sequence: u64, deadline: Option<Deadline>) -> Status {
        self.parks.push(sequence);
        assert_eq!(deadline.unwrap().get(), self.deadline);
        if let Some(reply) = self.park_reply {
            return reply;
        }
        if self.sequence != sequence {
            self.immediate += 1;
            return (0, self.sequence, self.tick);
        }
        self.holds += 1;
        if self.spurious || self.hint {
            if self.spurious {
                self.sequence += 1;
            }
            self.spurious = false;
            self.hint = false;
            self.tick += 1;
            return (0, self.sequence, self.tick);
        }
        if self.tick >= self.ready_at {
            self.tick = self.deadline;
        } else {
            self.tick = self.deadline.min(self.ready_at);
            if self.tick == self.ready_at {
                self.sequence += 1;
            }
        }
        (0, self.sequence, self.tick)
    }
}

#[test]
fn namespace_wait_uses_saved_sequence_only_for_importer_and_keeps_framed_contract() {
    for phase in [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, u8::MAX] {
        for mode in 0..7 {
            for writing in [false, true] {
                let selected = cfg!(native_package_import) && phase == 4;
                let deadline = if mode == 2 || mode == 6 { 20 } else { 2000 };
                let trace = Rc::new(RefCell::new(Transfers {
                    wait: Some(NamespaceWait {
                        sequence: 1,
                        ready_at: if mode == 0 { 1000 } else { 100 },
                        deadline,
                        race: mode == 1,
                        spurious: mode == 3,
                        hint: mode == 4,
                        partial: mode == 5 || mode == 6,
                        ..Default::default()
                    }),
                    ..Default::default()
                }));
                let mut budget = namespace_budget();
                budget.left = 100_000;
                budget.deadline = Deadline::after(0, deadline).unwrap();
                let mut count = 41;
                let mut ends = [End::EMPTY; 4];
                let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
                io.import_phase = phase;
                let original = core::array::from_fn::<_, 64, _>(|i| i as u8);
                let mut frame = original;
                let result = if writing {
                    Framed(&mut io).send(&frame)
                } else {
                    Framed(&mut io).receive(&mut frame)
                };
                io.disarm();
                let trace = trace.borrow();
                let wait = trace.wait.as_ref().unwrap();
                let charges =
                    wait.observes + wait.transfers + wait.yields + wait.parks.len() as u32;
                assert_eq!(100_000 - budget.left, charges);
                assert_eq!(
                    (count, budget.reserve, budget.deadline.get(), budget.failed),
                    (41, 12, deadline, 0)
                );
                assert!(
                    ends.iter().all(|end| end.cap == 0
                        && !end.owned
                        && !end.attempted
                        && end.status == -5)
                );
                #[cfg(native_package_import)]
                assert_eq!(budget.last_namespace_op, 0);
                if mode == 2 || mode == 6 {
                    assert_eq!(result, Err(-110));
                    assert_eq!(wait.completed, if mode == 6 { 1 } else { 0 });
                    assert_eq!(frame, if writing { original } else { [0; 64] });
                } else {
                    assert_eq!(result, Ok(()));
                    assert_eq!(frame, original);
                    if writing {
                        assert_eq!(wait.sent, original);
                    } else {
                        assert_eq!(wait.received, 64);
                    }
                }
                if selected {
                    assert_eq!(wait.yields, 0);
                    if mode == 0 {
                        assert_eq!(
                            (
                                wait.transfers,
                                wait.completed,
                                wait.parks.len(),
                                wait.holds,
                                charges
                            ),
                            (5, 4, 1, 1, 12)
                        );
                    }
                    if mode == 1 {
                        assert_eq!((&wait.parks, wait.immediate), (&vec![1], 1));
                    }
                    if mode == 2 {
                        assert_eq!((wait.transfers, wait.parks.len(), charges), (1, 1, 4));
                    }
                    if mode == 3 || mode == 4 {
                        assert_eq!(wait.parks.len(), 2);
                    }
                    if mode == 5 {
                        assert_eq!((wait.completed, charges), (10, 24));
                    }
                    if mode == 6 {
                        assert_eq!((wait.transfers, wait.parks.len(), charges), (2, 1, 6));
                    }
                } else {
                    assert!(wait.parks.is_empty());
                    if mode == 0 {
                        assert_eq!(
                            (wait.transfers, wait.completed, wait.yields, charges),
                            (1004, 4, 1000, 4008)
                        );
                    }
                    if mode == 2 {
                        assert_eq!((wait.transfers, wait.yields, charges), (20, 20, 81));
                    }
                }
            }
        }
    }
}

#[cfg(native_package_import)]
#[test]
fn namespace_import_wait_rejects_invalid_loans_budget_and_observations_before_park() {
    for closed in [false, true] {
        let trace = Rc::new(RefCell::new(Transfers::default()));
        let mut budget = namespace_budget();
        let mut count = 41;
        let mut ends = [End::EMPTY; 4];
        let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        io.import_phase = 4;
        if closed {
            io.closed = Some([0; 2]);
        } else {
            io.disarm();
        }
        assert_eq!(Io::wait(&mut &mut io, false), -9);
        io.disarm();
        assert_eq!((budget.left, budget.reserve, count), (1000, 12, 41));
        assert!(trace.borrow().bytes.is_empty());
    }
    for (left, failed, observe, park, expected, observes, parks) in [
        (0, 0, (0, 10, 5), (0, 10, 5), -110, 0, 0),
        (1, 0, (0, 10, 5), (0, 10, 5), -110, 1, 0),
        (10, -32, (0, 10, 5), (0, 10, 5), -32, 0, 0),
        (10, 0, (-13, u64::MAX, u64::MAX), (0, 10, 5), -13, 1, 0),
        (10, 0, (1, 10, 5), (0, 10, 5), -5, 1, 0),
        (10, 0, (0, u64::MAX, 5), (0, 10, 5), -28, 1, 0),
        (10, 0, (0, 9, 5), (0, 10, 5), -5, 1, 0),
        (10, 0, (0, 10, 4), (0, 10, 5), -5, 1, 0),
        (10, 0, (0, 10, 20), (0, 10, 5), -110, 1, 0),
        (10, 0, (0, 10, 5), (-13, u64::MAX, u64::MAX), -13, 1, 1),
        (10, 0, (0, 10, 5), (1, 10, 5), -5, 1, 1),
        (10, 0, (0, 10, 5), (0, u64::MAX, 5), -28, 1, 1),
        (10, 0, (0, 10, 5), (0, 9, 5), -5, 1, 1),
        (10, 0, (0, 10, 5), (0, 10, 4), -5, 1, 1),
        (10, 0, (0, 10, 5), (0, 10, 20), -110, 1, 1),
    ] {
        for writing in [false, true] {
            let trace = Rc::new(RefCell::new(Transfers {
                wait: Some(NamespaceWait {
                    deadline: 20,
                    observe_reply: Some(observe),
                    park_reply: Some(park),
                    ..Default::default()
                }),
                ..Default::default()
            }));
            let mut budget = namespace_budget();
            budget.left = left;
            budget.failed = failed;
            budget.tick = 5;
            budget.sequence = 10;
            budget.deadline = Deadline::after(0, 20).unwrap();
            let mut count = 41;
            let mut ends = [End::EMPTY; 4];
            let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
            io.import_phase = 4;
            assert_eq!(Io::wait(&mut &mut io, writing), expected);
            io.disarm();
            let trace = trace.borrow();
            let wait = trace.wait.as_ref().unwrap();
            assert_eq!(
                (wait.observes, wait.parks.len(), wait.yields, wait.transfers),
                (observes, parks, 0, 0)
            );
            assert_eq!(
                (budget.reserve, count, budget.deadline.get(), budget.failed),
                (12, 41, 20, failed)
            );
            if parks != 0 {
                assert_eq!(wait.parks, vec![10]);
            }
        }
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
fn namespace_request_ceiling_reserves_shutdown_for_every_role() {
    assert_eq!(SHUTDOWN_REQUESTS, 6);
    for (phase, import_ceiling) in [
        (0, 256),
        (1, 256),
        (2, 256),
        (3, 256),
        (4, 8192),
        (5, 512),
        (6, 512),
        (7, 2048),
        (8, 256),
        (9, 256),
        (u8::MAX, 256),
    ] {
        let ceiling = if cfg!(native_package_import) {
            import_ceiling
        } else {
            256
        };
        let mut budget = namespace_budget();
        let mut count = ceiling - SHUTDOWN_REQUESTS - 1;
        let mut ends = [End::EMPTY; 4];
        let trace = Rc::new(RefCell::new(Transfers::default()));
        let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        io.import_phase = phase;

        let request = directory_frame(12);
        assert_eq!(io.send(&request), Ok(()));
        assert_eq!(io.send(&request), Err(-28));
        assert_eq!(trace.borrow().bytes.len(), 64);
        io.cleanup = true;
        assert_eq!(io.send(&request), Err(-28));

        let close = directory_frame(3);
        for _ in 0..SHUTDOWN_REQUESTS {
            assert_eq!(io.send(&close), Ok(()));
        }
        assert_eq!(io.send(&close), Err(-28));
        io.disarm();
        assert_eq!(count, ceiling);
        assert_eq!(trace.borrow().bytes.len(), 64 * (1 + SHUTDOWN_REQUESTS as usize));
    }
}
#[test]
fn namespace_request_counts_attempts_once_and_excludes_data_bodies() {
    let mut budget = namespace_budget();
    let mut count = 0;
    let mut ends = [End::EMPTY; 4];
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
    io.import_phase = 4;

    let mut request = directory_frame(1);
    request[40..48].copy_from_slice(&4097u64.to_le_bytes());
    assert_eq!(io.send(&request), Err(-22));
    assert!(trace.borrow().bytes.is_empty());
    request[40..48].copy_from_slice(&65u64.to_le_bytes());
    assert_eq!(io.send(&request), Ok(()));
    let body = [0xa5; 64];
    assert_eq!(io.send(&body), Ok(()));
    assert_eq!(io.send(&body), Ok(()));
    assert_eq!(io.bodies, 0);
    io.disarm();
    assert_eq!(count, 2);
    assert_eq!(trace.borrow().bytes.len(), 3 * 64);
    assert_eq!(budget.reserve, 12);
}
#[cfg(not(native_package_import))]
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
#[cfg(not(native_package_import))]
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
#[cfg(not(native_package_import))]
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

#[cfg(not(native_package_import))]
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

#[cfg(not(native_package_import))]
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

#[cfg(native_package_import)]
#[test]
fn import_wide_trace_preserves_fields_chunks_and_refuses_overflow_without_effects() {
    let state_bytes = core::mem::size_of::<Runtime<Clock>>();
    assert!(
        state_bytes <= 32 * 1024,
        "selected host Runtime state {state_bytes} exceeds owned region"
    );
    std::println!("IMPORT_RUNTIME_HOST_STATE_BYTES={state_bytes}");
    assert_eq!(TRACE_EVENTS, 1024);
    assert_eq!(TRACE_EVENT_BYTES, 5);
    let mut trace = [0; TRACE_EVENTS * TRACE_EVENT_BYTES];
    let mut count: TraceCount = 0;
    record_trace_event(&mut trace, &mut count, 3, 538, (6 << 8) | 64).unwrap();
    assert_eq!(&trace[..5], &[3, 26, 2, 64, 6]);
    for kind in [0, 5, u8::MAX] {
        let before = trace;
        assert_eq!(
            record_trace_event(&mut trace, &mut count, kind, 13, 0),
            Err(-22)
        );
        assert_eq!(count, 1);
        assert_eq!(trace, before);
    }
    let before = trace;
    assert_eq!(
        record_trace_event(&mut trace, &mut count, 1, 65536, 0),
        Err(-5)
    );
    assert_eq!(count, 1);
    assert_eq!(trace, before);
    assert_eq!(
        record_trace_event(&mut trace, &mut count, 1, 13, 65536),
        Err(-5)
    );
    assert_eq!(count, 1);
    assert_eq!(trace, before);
    for _ in 1..TRACE_EVENTS {
        record_trace_event(&mut trace, &mut count, 4, 538, 0).unwrap();
    }
    assert_eq!(usize::from(count), 1024);
    let before = trace;
    assert_eq!(
        record_trace_event(&mut trace, &mut count, 1, 13, 538),
        Err(-28)
    );
    assert_eq!(trace, before);
    let mut work = [0; 4096];
    let n = import_trace_chunk(&trace, count, &mut work, 0, 256).unwrap();
    assert!(n < 4096);
    assert!(
        work[..n]
            .starts_with(b"AETHER IMPORT TRACE v=1 total=1024 offset=0 events=256 data=031a024006")
    );
    let n = import_trace_chunk(&trace, count, &mut work, 768, 256).unwrap();
    assert!(
        work[..n].starts_with(b"AETHER IMPORT TRACE v=1 total=1024 offset=768 events=256 data=")
    );
    assert_eq!(
        import_trace_chunk(&trace, count, &mut work, 0, 257),
        Err(-22)
    );
    assert_eq!(
        import_trace_chunk(&trace, count, &mut work, 1023, 2),
        Err(-22)
    );
    assert_eq!(import_trace_chunk(&trace, count, &mut work, 0, 0), Err(-22));
    let n = import_trace_chunk(&trace, 0, &mut work, 0, 0).unwrap();
    assert_eq!(
        &work[..n],
        b"AETHER IMPORT TRACE v=1 total=0 offset=0 events=0 data=\n"
    );
}

#[cfg(native_package_import)]
#[test]
fn import_namespace_modes_and_moves_transfer_exact_bodies_and_keep_shutdown_reserve() {
    fn put(raw: &mut Message, word: usize, value: u64) {
        raw[word * 8..word * 8 + 8].copy_from_slice(&value.to_le_bytes());
    }
    let mut chmod = directory_frame(16);
    put(&mut chmod, 3, 0x102);
    put(&mut chmod, 4, 0o755);
    let mut moved = directory_frame(17);
    put(&mut moved, 3, 0x101);
    put(&mut moved, 4, 0x201);
    put(&mut moved, 5, 30 | (30 << 32));
    for (header, bodies) in [(chmod, 0), (moved, 2)] {
        let trace = Rc::new(RefCell::new(Transfers::default()));
        let mut budget = namespace_budget();
        let mut count = 40;
        let mut ends = [End::EMPTY; 4];
        let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        io.import_phase = 5;
        assert_eq!(Channel::send(&mut io, &header), Err(-22));
        io.import_phase = 4;
        let got = Channel::send(&mut io, &header);
        if cfg!(native_package_hash_cold) {
            assert_eq!(got, Ok(()));
            assert_eq!(io.bodies, bodies);
            let mut body = [0; 128];
            body[..8].copy_from_slice(&3u64.to_le_bytes());
            body[8..38].fill(b'a');
            body[38..68].fill(b'b');
            for chunk in body[..bodies * 64].chunks_exact(64) {
                Channel::send(&mut io, chunk.try_into().unwrap()).unwrap();
            }
            assert_eq!(io.bodies, 0);
        } else {
            assert_eq!(got, Err(-22));
        }
        io.disarm();
        assert_eq!(
            count,
            if cfg!(native_package_hash_cold) {
                41
            } else {
                40
            }
        );
        if cfg!(native_package_hash_cold) {
            assert_eq!(&trace.borrow().bytes[..64], &header);
            assert_eq!(trace.borrow().bytes.len(), 64 * (1 + bodies));
        } else {
            assert!(trace.borrow().bytes.is_empty());
        }
    }
    if !cfg!(native_package_hash_cold) {
        return;
    }
    for (mut header, word, value) in [
        (chmod, 4, 0o1000),
        (chmod, 5, 1),
        (moved, 5, 0),
        (moved, 5, 256 | (1 << 32)),
        (moved, 6, 1),
    ] {
        put(&mut header, word, value);
        let trace = Rc::new(RefCell::new(Transfers::default()));
        let mut budget = namespace_budget();
        let mut count = 40;
        let mut ends = [End::EMPTY; 4];
        let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        io.import_phase = 4;
        assert_eq!(Channel::send(&mut io, &header), Err(-22));
        io.disarm();
        assert_eq!(count, 41);
        assert!(trace.borrow().bytes.is_empty());
    }
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut budget = namespace_budget();
    let mut count = 8192 - SHUTDOWN_REQUESTS;
    let mut ends = [End::EMPTY; 4];
    let mut io = namespace(&mut budget, &mut count, &mut ends, trace.clone());
    io.import_phase = 4;
    assert_eq!(Channel::send(&mut io, &moved), Err(-28));
    io.cleanup = true;
    assert_eq!(Channel::send(&mut io, &chmod), Err(-28));
    io.disarm();
    assert_eq!(count, 8192 - SHUTDOWN_REQUESTS);
    assert_eq!(budget.reserve, 12);
    assert!(trace.borrow().bytes.is_empty());
}

#[cfg(native_package_import)]
fn import_diagnostic_payload() -> Payload<'static> {
    import_diagnostic_payload_phase(4)
}
#[cfg(native_package_import)]
fn import_diagnostic_payload_phase(phase: u8) -> Payload<'static> {
    let mut raw = vec![0; 2048];
    raw[..8].copy_from_slice(b"AEPQ0002");
    for (at, value) in [(8, 2u32), (12, phase as u32), (16, 19), (20, 2048)] {
        raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
    }
    let lengths = [
        1u32, 19, 0, 18531, 1, 9717, 4422, 41089, 3101, 1757, 519, 1, 1, 1, 1, 0, 1, 1286, 6,
    ];
    for (i, length) in lengths.into_iter().enumerate() {
        let id = i + 1;
        let row = &mut raw[id * 64..][..64];
        row[..4].copy_from_slice(&(id as u32).to_le_bytes());
        let mode = if matches!(id, 1 | 5) { 0o700u32 } else { 0o600 };
        row[4..8].copy_from_slice(&mode.to_le_bytes());
        row[8..12].copy_from_slice(&length.to_le_bytes());
    }
    Payload::parse(Box::leak(raw.into_boxed_slice()), phase).unwrap()
}

#[cfg(native_package_import)]
#[test]
fn import_peer_epipe_retains_failed_endpoint_before_cleanup() {
    let payload = import_diagnostic_payload();
    let trace = Rc::new(RefCell::new(Transfers { fail_transfer: true, ..Default::default() }));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(&mut storage, Clock(Some(trace.clone())), payload).unwrap();
    r.peers[3].frame[0] = 68;
    r.peers[3].at = 32;
    r.budget.last_namespace_op = 17;
    for (writing, expected) in [(true, b"IO P4W S44  N11\n"), (false, b"IO P4R S44  N11\n")] {
        let end = if writing { 3 } else { 0 };
        r.peers[3].ends[end] = End { owned: true, cap: 72, ..End::EMPTY };
        assert_eq!(r.io(3, &mut [0; 16], writing), Err(-32));
        assert_eq!(&ImportFailureSource::row(r.failed_io, r.budget.last_namespace_op), expected);
    }
    assert_eq!(ImportFailureSource::row(Some(ImportFailureSource::NamespaceTransport), 3), *b"IO FS xport N03\n");
    assert_eq!(ImportFailureSource::row(Some(ImportFailureSource::NamespaceReply), 0), *b"IO FS reply N00\n");
    assert_eq!(r.budget.reserve, 12);
    r.failure = Some(Failure {
        code: -32, phase: RunPhase::Dispatch, tick: 8362, requests: 995, left: 633194,
    });
    for (reserve, extra) in [(8, true), (6, false)] {
        r.budget.reserve = reserve;
        trace.borrow_mut().serial.clear();
        r.failure_diagnostic();
        let calls = trace.borrow();
        assert!(calls.serial.starts_with(b"AETHER HASH FAIL v=1 c=-32"));
        assert_eq!(calls.serial.ends_with(b"IO P4R S44  N11\n"), extra);
        assert!(r.budget.reserve >= 2);
    }
}

#[cfg(native_package_import)]
#[test]
fn import_dispatch_eio_reports_only_last_namespace_and_preserves_release_credits() {
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(
        &mut storage,
        Clock(Some(trace.clone())),
        import_diagnostic_payload(),
    )
    .unwrap();
    r.budget.last_namespace_op = 5;
    // An earlier EPIPE observation is not evidence for this dispatch EIO.
    r.failed_io = Some(ImportFailureSource::NamespaceTransport);
    let failure = Failure {
        code: -5,
        phase: RunPhase::Dispatch,
        tick: 15605,
        requests: 2116,
        left: 326843,
    };
    r.failure = Some(failure);
    let mut base = [0; 96];
    let length = failure.row(&mut base).unwrap();
    let chunks = length.div_ceil(16) as u32;
    let ordinary = (r.budget.left, r.budget.tick, r.budget.sequence, r.requests);
    for attempted in [false, true] {
        r.console_attempted = attempted;
        let mandatory = 1 + u32::from(!attempted);
        for spare in 0..=1 {
            r.budget.reserve = chunks + mandatory + spare;
            *trace.borrow_mut() = Transfers::default();
            r.failure_diagnostic();
            let calls = trace.borrow();
            assert!(calls.serial.starts_with(&base[..length]));
            assert_eq!(calls.serial.ends_with(b"IO untraced N05\n"), spare == 1);
            assert_eq!(calls.serial_calls.len(), chunks as usize + spare as usize);
            assert!(calls.serial_calls.iter().all(|n| *n <= 16));
            assert!(calls.serial.len() <= 96 + 16);
            assert_eq!(r.budget.reserve, mandatory);
            assert_eq!(r.console_attempted, attempted);
            assert_eq!(
                (r.budget.left, r.budget.tick, r.budget.sequence, r.requests),
                ordinary
            );
            drop(calls);
            for _ in 0..mandatory {
                assert_eq!(r.reserved(), Ok(()));
            }
            assert_eq!(r.reserved(), Err(-5));
        }
        r.budget.reserve = chunks + mandatory - 1;
        *trace.borrow_mut() = Transfers::default();
        r.failure_diagnostic();
        assert!(trace.borrow().serial_calls.is_empty());
        assert_eq!(r.budget.reserve, chunks + mandatory - 1);
    }
    r.console_attempted = false;
    for (code, phase, extra) in [
        (-5, RunPhase::Ready, false),
        (-5, RunPhase::Greeting, false),
        (-5, RunPhase::Seed, false),
        (-5, RunPhase::ColdAuth, false),
        (-5, RunPhase::Root, false),
        (-5, RunPhase::Finish, false),
        (-22, RunPhase::Dispatch, false),
        (-12, RunPhase::Dispatch, false),
        (-28, RunPhase::Dispatch, false),
        (-110, RunPhase::Dispatch, false),
        (-32, RunPhase::Ready, true),
        (-32, RunPhase::Dispatch, true),
    ] {
        r.failure = Some(Failure {
            code,
            phase,
            ..failure
        });
        r.budget.reserve = 12;
        *trace.borrow_mut() = Transfers::default();
        r.failure_diagnostic();
        assert_eq!(trace.borrow().serial.ends_with(b"IO FS xport N05\n"), extra);
        assert!(r.budget.reserve >= 2);
    }
    r.failure = None;
    r.budget.reserve = 12;
    *trace.borrow_mut() = Transfers::default();
    r.failure_diagnostic();
    assert!(trace.borrow().serial_calls.is_empty());
    assert_eq!(r.budget.reserve, 12);
}

#[cfg(native_package_import)]
#[test]
fn import_dispatch_eio_logging_short_error_and_unknown_results_are_never_retried() {
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(
        &mut storage,
        Clock(Some(trace.clone())),
        import_diagnostic_payload(),
    )
    .unwrap();
    r.budget.last_namespace_op = 17;
    let failure = Failure {
        code: -5,
        phase: RunPhase::Dispatch,
        tick: 15605,
        requests: 2116,
        left: 326843,
    };
    r.failure = Some(failure);
    let mut base = [0; 96];
    let chunks = failure.row(&mut base).unwrap().div_ceil(16);
    for at in 1..=chunks + 1 {
        for result in [-11, -5, 0, 1, 32] {
            r.budget.reserve = chunks as u32 + 3;
            *trace.borrow_mut() = Transfers {
                serial_result: Some((at, result)),
                ..Default::default()
            };
            r.failure_diagnostic();
            assert_eq!(trace.borrow().serial_calls.len(), at);
            assert_eq!(r.budget.reserve, chunks as u32 + 3 - at as u32);
            assert!(r.budget.reserve >= 2);
            assert!(trace.borrow().serial_calls.iter().all(|n| *n <= 16));
        }
    }
}

#[cfg(native_package_import)]
#[test]
fn import_credit_failure_reports_exhaustion_without_changing_primary_or_release() {
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(
        &mut storage,
        Clock(Some(trace.clone())),
        import_diagnostic_payload(),
    )
    .unwrap();
    let left = r.budget.left;
    assert_eq!(r.budget.spend(left), Ok(()));
    assert_eq!(r.budget.spend(1), Err(-110));
    r.failure = Some(Failure {
        code: -110,
        phase: RunPhase::Dispatch,
        tick: 19622,
        requests: 5700,
        left: 0,
    });
    r.budget.failed = -110;
    r.budget.reserve = 8;
    let mut base = [0; 96];
    let n = r.failure.unwrap().row(&mut base).unwrap();
    r.failure_diagnostic();
    let trace = trace.borrow();
    assert!(trace.serial.starts_with(&base[..n]));
    assert!(trace.serial[n..].starts_with(b"CR1 C "));
    assert_eq!(trace.serial.len(), n + 31);
    assert!(trace.serial_calls.iter().all(|n| *n <= 16));
    assert_eq!(r.budget.reserve, 2);
    assert_eq!(r.budget.left, 0);
}

#[cfg(native_package_import)]
#[test]
fn import_poll_keeps_preflight_errors_separate_from_native_transfer_results() {
    for status in [-11, -32] {
        for preflight in [true, false] {
            let trace = Rc::new(RefCell::new(Transfers {
                transfer_result: Some(status),
                wait: Some(NamespaceWait {
                    observe_reply: Some(if preflight {
                        (status, u64::MAX, u64::MAX)
                    } else {
                        (0, 1, 100)
                    }),
                    ..Default::default()
                }),
                ..Default::default()
            }));
            let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
            let r = Runtime::initialize_in_place(
                &mut storage,
                Clock(Some(trace.clone())),
                import_diagnostic_payload(),
            )
            .unwrap();
            r.tree
                .root(Identity::admitted(1, 1, 0xb0000102).unwrap(), 1)
                .unwrap();
            r.peers[0].ends[0] = End {
                cap: 71,
                owned: true,
                ..End::EMPTY
            };
            let got = r.poll(0, &mut [0; 4096], &mut []);
            assert_eq!(
                got,
                if !preflight && status == -11 {
                    Ok(false)
                } else {
                    Err(status)
                }
            );
            assert_eq!(r.failed_io.is_some(), !preflight && status == -32);
            assert_eq!(trace.borrow().chunks.len(), usize::from(!preflight));
            assert_eq!(r.peers[0].at, 0);
            assert_eq!(
                r.budget.credit.counts[CreditKind::PeerProbe as usize],
                if preflight { 1 } else { 2 }
            );
        }
    }
}

#[cfg(native_package_import)]
#[test]
fn import_credit_categories_partition_actual_namespace_peer_control_and_prepay_debits() {
    let trace = Rc::new(RefCell::new(Transfers {
        wait: Some(NamespaceWait {
            sequence: 1,
            ready_at: 1,
            deadline: 6000,
            ..Default::default()
        }),
        ..Default::default()
    }));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(
        &mut storage,
        Clock(Some(trace.clone())),
        import_diagnostic_payload(),
    )
    .unwrap();
    let initial = r.budget.left;
    r.peers[0].ends[3] = End {
        cap: 72,
        owned: true,
        ..End::EMPTY
    };
    assert_eq!(r.io(0, &mut [0x5a; 64], true), Ok(()));
    assert_eq!(r.budget.credit.counts, [0, 0, 0, 8, 2, 2, 0]);
    assert_eq!(r.ctl(0x1fffe, 0, 0), Ok((0, 0, 0)));
    assert_eq!(r.budget.credit.counts[6], 2);
    assert_eq!(r.budget.spend(6), Ok(()));
    let mut count = 0;
    let mut ends = [End::EMPTY; 4];
    {
        let mut t = trace.borrow_mut();
        t.transfer_result = Some(7);
    }
    let mut ns = namespace(&mut r.budget, &mut count, &mut ends, trace.clone());
    ns.import_phase = 4;
    assert_eq!(Io::transfer(&mut &mut ns, true, &mut [1; 16]), 7);
    for raw in [-11, 0, -32, 17] {
        trace.borrow_mut().transfer_result = Some(raw);
        assert_eq!(Io::transfer(&mut &mut ns, true, &mut [1; 16]), raw);
    }
    trace.borrow_mut().transfer_result = None;
    assert_eq!(Io::wait(&mut &mut ns, true), -110);
    ns.disarm();
    assert_eq!(r.budget.credit.counts, [2, 8, 2, 8, 2, 2, 2]);
    assert_eq!(
        initial - r.budget.left - r.budget.credit.counts.iter().sum::<u32>(),
        6
    );
    assert_eq!(r.budget.reserve, 12);
    assert_eq!(r.budget.credit.origin, b'W');
}

#[cfg(native_package_import)]
#[test]
fn import_credit_first_timeout_distinguishes_refusal_observation_deadline_park_and_inherited() {
    for (left, failed, observe, park, waiting, origin, spent) in [
        (0, 0, (0, 10, 5), (0, 10, 5), false, b'C', 0),
        (1, 0, (0, 10, 5), (0, 10, 5), false, b'C', 1),
        (
            10,
            0,
            (-110, u64::MAX, u64::MAX),
            (0, 10, 5),
            false,
            b'O',
            1,
        ),
        (10, 0, (0, 10, 20), (0, 10, 5), false, b'D', 1),
        (2, 0, (0, 10, 5), (-110, u64::MAX, u64::MAX), true, b'K', 2),
        (10, 0, (0, 10, 5), (0, 10, 20), true, b'W', 2),
        (10, -110, (0, 10, 5), (0, 10, 5), false, b'I', 0),
    ] {
        let trace = Rc::new(RefCell::new(Transfers {
            wait: Some(NamespaceWait {
                deadline: 20,
                observe_reply: Some(observe),
                park_reply: Some(park),
                ..Default::default()
            }),
            ..Default::default()
        }));
        let mut k = Clock(Some(trace));
        let mut b = namespace_budget();
        b.left = left;
        b.failed = failed;
        b.tick = 5;
        b.sequence = 10;
        b.deadline = Deadline::after(0, 20).unwrap();
        let got = if waiting {
            b.park_as(&mut k, 10, CreditKind::NamespaceWait)
        } else {
            b.before_as(&mut k, CreditKind::NamespaceProbe)
        };
        assert_eq!(got, Err(-110));
        assert_eq!(b.credit.origin, origin);
        assert_eq!(left - b.left, spent);
        assert_eq!(b.credit.counts.iter().sum::<u32>(), spent);
        b.freeze(-5); // Files/cleanup may translate an earlier timeout.
        let frozen = b.credit;
        assert!(frozen.frozen);
        b.failed = -5;
        assert_eq!(b.before_as(&mut k, CreditKind::ControlScan), Err(-5));
        b.timeout(b'F', -110);
        assert_eq!(b.credit, frozen);
    }
    let trace = Rc::new(RefCell::new(Transfers {
        transfer_result: Some(-110),
        ..Default::default()
    }));
    let mut b = namespace_budget();
    assert_eq!(
        b.transfer(&mut Clock(Some(trace)), 72, &mut [0; 16], true, true),
        Ok(-110)
    );
    assert_eq!(b.credit.origin, b'F');
    assert_eq!(b.credit.counts, [0, 2, 0, 0, 0, 0, 0]);
    let mut b = namespace_budget();
    b.freeze(-110);
    assert_eq!(b.credit.origin, b'F'); // Untagged final boundary, no inferred cause.
}

#[cfg(native_package_import)]
#[test]
fn import_credit_framed_poll_limit_latches_before_channel_retirement() {
    for writing in [false, true] {
        let trace = Rc::new(RefCell::new(Transfers {
            wait: Some(NamespaceWait {
                sequence: 1,
                ready_at: 1000,
                deadline: 6000,
                observe_reply: Some((0, 1, 0)),
                park_reply: Some((0, 1, 0)),
                ..Default::default()
            }),
            ..Default::default()
        }));
        let mut b = namespace_budget();
        b.left = 999_988;
        let mut count = 0;
        let mut ends = [End::EMPTY; 4];
        let mut ns = namespace(&mut b, &mut count, &mut ends, trace);
        ns.import_phase = 4;
        let mut frame = directory_frame(12);
        assert_eq!(
            if writing {
                ns.send(&frame)
            } else {
                ns.receive(&mut frame)
            },
            Err(-110)
        );
        ns.disarm();
        assert_eq!(b.credit.origin, b'P');
        assert_eq!(b.credit.counts, [0, 200_000, 200_000, 0, 0, 0, 0]);
        assert_eq!(b.left, 599_988);
        assert_eq!(b.reserve, 12);
        if !writing {
            assert_eq!(frame, [0; 64]);
        }
    }
}

#[cfg(native_package_import)]
#[test]
fn import_credit_codec_fallback_bounds_and_serial_failures_keep_mandatory_credits() {
    // Independent bit-by-bit decode, including cross-field six-bit groups.
    fn decode(row: &[u8]) -> [u32; 7] {
        let alphabet = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
        assert_eq!(row.len(), 31);
        assert_eq!(&row[..4], b"CR1 ");
        assert_eq!(row[30], b'\n');
        let digits: Vec<_> = row[6..30]
            .iter()
            .map(|b| alphabet.iter().position(|a| a == b).unwrap() as u32)
            .collect();
        assert_eq!(digits[23] & 60, 0);
        core::array::from_fn(|field| {
            (0..20).fold(0, |v, bit| {
                let at = field * 20 + bit;
                v | ((digits[at / 6] >> (at % 6) & 1) << bit)
            })
        })
    }
    let mut credit = CreditTrace::new(true);
    credit.origin = b'C';
    for counts in [[0; 7], [1, 63, 64, 1023, 65535, 999988, (1 << 20) - 1]] {
        credit.counts = counts;
        let mut row = [0; 31];
        assert_eq!(credit.row(&mut row, true), 31);
        assert_eq!(decode(&row), counts);
    }
    let mut row = [0; 31];
    assert_eq!(credit.row(&mut row, false), 6);
    assert_eq!(&row[..6], b"CR0 C\n");
    credit.counts[0] = 1 << 20;
    assert_eq!(credit.row(&mut row, true), 6);
    credit.enabled = false;
    assert_eq!(credit.row(&mut row, true), 0);
    let trace = Rc::new(RefCell::new(Transfers::default()));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(
        &mut storage,
        Clock(Some(trace.clone())),
        import_diagnostic_payload(),
    )
    .unwrap();
    r.budget.credit.origin = b'C';
    r.budget.freeze(-5);
    for (code, legacy) in [(-110, false), (-5, true), (-32, true)] {
        r.failure = Some(Failure {
            code,
            phase: RunPhase::Dispatch,
            tick: 19622,
            requests: 5700,
            left: 0,
        });
        let mut base = [0; 96];
        let n = r.failure.unwrap().row(&mut base).unwrap();
        let chunks = n.div_ceil(16);
        for spare in 0..=3 {
            r.budget.reserve = chunks as u32 + 2 + spare;
            *trace.borrow_mut() = Transfers::default();
            r.failure_diagnostic();
            let calls = trace.borrow();
            assert!(calls.serial.starts_with(&base[..n]));
            let diagnostic_at = n + if legacy && spare > 0 { 16 } else { 0 };
            let remaining = spare.saturating_sub(u32::from(legacy));
            if remaining >= 2 {
                assert_eq!(
                    decode(&calls.serial[diagnostic_at..]),
                    r.budget.credit.counts
                );
            } else if remaining == 1 {
                assert_eq!(&calls.serial[diagnostic_at..], b"CR0 C\n");
            } else {
                assert_eq!(calls.serial.len(), diagnostic_at);
            }
            assert!(calls.serial.len() <= 112);
            assert!(calls.serial_calls.iter().all(|n| *n <= 16));
            assert!(r.budget.reserve >= 2);
        }
        let calls = chunks + usize::from(legacy) + 2;
        for at in 1..=calls {
            for result in [-110, -11, -5, 0, 1, 32] {
                r.budget.reserve = calls as u32 + 2;
                *trace.borrow_mut() = Transfers {
                    serial_result: Some((at, result)),
                    ..Default::default()
                };
                r.failure_diagnostic();
                assert_eq!(trace.borrow().serial_calls.len(), at);
                assert!(r.budget.reserve >= 2);
            }
        }
    }
}

#[cfg(native_package_import)]
#[test]
fn import_credit_trace_is_silent_outside_phase4_and_before_any_timeout() {
    for phase in 4..=8 {
        let trace = Rc::new(RefCell::new(Transfers::default()));
        let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
        let r = Runtime::initialize_in_place(
            &mut storage,
            Clock(Some(trace)),
            import_diagnostic_payload_phase(phase),
        )
        .unwrap();
        assert_eq!(r.budget.credit.enabled, phase == 4);
        let mut row = [0; 31];
        assert_eq!(r.budget.credit.row(&mut row, true), 0);
        assert_eq!(
            r.budget.before_as(&mut r.kernel, CreditKind::ControlScan),
            Ok(())
        );
        r.budget.freeze(-110);
        if phase == 4 {
            assert_eq!(r.budget.credit.counts, [0, 0, 0, 0, 0, 0, 2]);
            assert_eq!(r.budget.credit.origin, b'F');
        } else {
            assert_eq!(r.budget.credit.counts, [0; 7]);
            assert_eq!(r.budget.credit.row(&mut row, true), 0);
        }
        assert_eq!(r.budget.reserve, 12);
    }
}

#[cfg(native_package_import)]
#[test]
fn import_rmdir_raw_reply_is_visible_in_existing_failure_slot() {
    let mut reply = [0; 64];
    reply[..8].copy_from_slice(b"AFSRPC09");
    reply[8..16].copy_from_slice(&(-28i64).to_le_bytes());
    reply[16..24].copy_from_slice(&1u64.to_le_bytes());
    let trace = Rc::new(RefCell::new(Transfers {
        reply: Some((reply.to_vec(), 0, 7, None)),
        ..Default::default()
    }));
    let mut storage = Box::new(MaybeUninit::<Runtime<Clock>>::uninit());
    let r = Runtime::initialize_in_place(
        &mut storage,
        Clock(Some(trace.clone())),
        import_diagnostic_payload(),
    )
    .unwrap();
    let mut count = 0;
    let mut ends = [End::EMPTY; 4];
    let mut ns = namespace(&mut r.budget, &mut count, &mut ends, trace.clone());
    ns.import_phase = 4;
    let mut header = directory_frame(11);
    header[40..48].copy_from_slice(&4u64.to_le_bytes());
    ns.send(&header).unwrap();
    ns.send(&[0; 64]).unwrap();
    let mut actual = [0; 64];
    ns.receive(&mut actual).unwrap();
    assert_eq!(actual, reply);
    ns.disarm();
    assert!(trace.borrow().serial.is_empty()); // no success-path output
    r.budget.freeze(-5);
    r.failure = Some(Failure {
        code: -5,
        phase: RunPhase::Dispatch,
        tick: 23574,
        requests: 6686,
        left: 234635,
    });
    r.budget.reserve = 12;
    r.failure_diagnostic();
    assert!(trace.borrow().serial.ends_with(b"N1 e4ffffff9f00\n"));
    assert!(trace.borrow().serial_calls.iter().all(|n| *n <= 16));
    assert!(trace.borrow().serial.len() <= 112);
    assert!(r.budget.reserve >= 2);
    let ordinary = (r.budget.left, r.budget.tick, r.budget.sequence, r.requests);
    let mut base = [0; 96];
    let chunks = r.failure.unwrap().row(&mut base).unwrap().div_ceil(16);
    for result in [-11, -5, 0, 1, 32] {
        r.budget.reserve = chunks as u32 + 3;
        *trace.borrow_mut() = Transfers {
            serial_result: Some((chunks + 1, result)),
            ..Default::default()
        };
        r.failure_diagnostic();
        assert_eq!(trace.borrow().serial_calls.len(), chunks + 1);
        assert_eq!(r.budget.reserve, 2);
    }
    r.budget.reserve = chunks as u32 + 2;
    *trace.borrow_mut() = Transfers::default();
    r.failure_diagnostic();
    assert_eq!(trace.borrow().serial_calls.len(), chunks);
    assert_eq!(r.budget.reserve, 2);
    r.budget.credit.origin = b'C';
    r.budget.reserve = chunks as u32 + 4;
    *trace.borrow_mut() = Transfers::default();
    r.failure_diagnostic();
    let serial = &trace.borrow().serial;
    assert!(serial.ends_with(b"N1 e4ffffff9f00\nCR0 C\n"));
    assert!(serial.len() <= 112);
    assert_eq!(r.budget.reserve, 2);
    assert_eq!(
        (r.budget.left, r.budget.tick, r.budget.sequence, r.requests),
        ordinary
    );
}

#[cfg(native_package_import)]
#[test]
fn import_rmdir_raw_reply_marks_wrong_stale_short_and_historical_observations() {
    for case in 0..12 {
        let mut reply = [0; 64];
        reply[..8].copy_from_slice(b"AFSRPC09");
        reply[8..16].copy_from_slice(&(-5i64).to_le_bytes());
        reply[16..24].copy_from_slice(&1u64.to_le_bytes());
        reply[32..40].copy_from_slice(&19u64.to_le_bytes());
        reply[48..56].copy_from_slice(&2u64.to_le_bytes());
        match case {
            1 => reply[0] ^= 1,
            2 => reply[16] = 2,
            3 => reply[24] = 1,
            4 => reply[56] = 1,
            5 => reply[8..16].copy_from_slice(&i64::MIN.to_le_bytes()),
            6 => reply[40] = 7,
            7 => reply[48..56].copy_from_slice(&256u64.to_le_bytes()),
            _ => {}
        }
        let trace = Rc::new(RefCell::new(Transfers {
            reply: Some((reply.to_vec(), 0, 7, (case == 8).then_some(14))),
            ..Default::default()
        }));
        let mut budget = namespace_budget();
        let mut count = 0;
        let mut ends = [End::EMPTY; 4];
        let mut ns = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        ns.import_phase = if case == 9 { 5 } else { 4 };
        ns.send(&directory_frame(11)).unwrap();
        if case == 10 {
            ns.send(&directory_frame(12)).unwrap();
        }
        if case == 11 {
            // Frozen failure observations cannot be changed by cleanup traffic.
            ns.disarm();
            budget.freeze(-5);
            ns = namespace(&mut budget, &mut count, &mut ends, trace.clone());
            ns.import_phase = 4;
        }
        let result = ns.receive(&mut [0; 64]);
        assert_eq!(result.is_err(), case == 8);
        ns.disarm();
        let record = budget.rmdir_reply;
        if case == 9 {
            assert_eq!(record, [0; 6]);
            continue;
        }
        if case == 10 {
            assert_eq!(record, [0, 0, 0, 0, 2, 0]);
            continue;
        }
        if case == 11 {
            assert_eq!(record, [0, 0, 0, 0, 3, 0]);
            continue;
        }
        if case == 8 {
            assert_eq!(record, [0, 0, 0, 0, 131, 0]);
            continue;
        }
        let flags = 131
            | 4
            | 32
            | if case == 6 { 64 } else { 0 }
            | if (1..=4).contains(&case) { 0 } else { 8 }
            | if case == 5 { 0 } else { 16 };
        assert_eq!(record[4], flags, "case={case}");
        assert_eq!(record[5], if case == 7 { 255 } else { 2 });
        assert_eq!(
            &record[..4],
            &(if case == 5 { 0i32 } else { -5 }).to_le_bytes()
        );
        // A subsequent header makes this historical; body frames cannot do so.
        let mut ns = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        ns.import_phase = 4;
        ns.send(&directory_frame(12)).unwrap();
        ns.disarm();
        assert_eq!(budget.rmdir_reply[4], flags & !1);
        budget.freeze(-5);
        let frozen = budget.rmdir_reply;
        let mut ns = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        ns.import_phase = 4;
        ns.send(&directory_frame(11)).unwrap();
        ns.disarm();
        assert_eq!(budget.rmdir_reply, frozen);
    }
}

#[cfg(native_package_import)]
#[test]
fn import_rmdir_observation_survives_real_client_validation_and_retirement() {
    use filesystem_client::{
        Client, Error as ClientError, MutationOutcome, MutationProgress, NamespaceMutation,
    };
    for case in 0..6 {
        let mut frames = Vec::new();
        for token in 1u64..=2 {
            let mut greeting = [0; 64];
            greeting[..8].copy_from_slice(b"AFSRPC09");
            for (word, value) in [(2, 1u64), (3, token), (4, 1)] {
                greeting[word * 8..word * 8 + 8].copy_from_slice(&value.to_le_bytes());
            }
            frames.extend_from_slice(&greeting);
        }
        let mut reply = [0; 64];
        reply[..8].copy_from_slice(b"AFSRPC09");
        reply[8..16].copy_from_slice(&(-28i64).to_le_bytes());
        reply[16..24].copy_from_slice(&1u64.to_le_bytes());
        match case {
            1 => reply[16] = 2, // stale epoch
            2 => reply[24] = 1, // wrong token
            3 => {
                reply[32] = 19;
                reply[48] = 2;
            } // validated completed failure
            4 => reply[48] = 9, // structural header, invalid mutation state
            _ => {}
        }
        frames.extend_from_slice(&reply);
        let trace = Rc::new(RefCell::new(Transfers {
            reply: Some((frames, 0, 7, (case == 5).then_some(142))),
            ..Default::default()
        }));
        let mut budget = namespace_budget();
        let mut count = 0;
        let mut ends = [End::EMPTY; 4];
        let mut ns = namespace(&mut budget, &mut count, &mut ends, trace.clone());
        ns.import_phase = 4;
        let mut client = Client::connect_home(ns, 1).unwrap();
        let home = client.home().unwrap();
        let failure = client
            .namespace(home, NamespaceMutation::RemoveDirectory(b"gone"))
            .unwrap_err();
        let expected = match case {
            0 => MutationOutcome::Reported(MutationProgress::Unassigned),
            3 => MutationOutcome::Reported(MutationProgress::Completed {
                txg: 19,
                bytes_staged: 0,
            }),
            _ => MutationOutcome::Unknown,
        };
        assert_eq!(failure.outcome, expected);
        assert_eq!(
            failure.error,
            match case {
                0 | 3 => ClientError::Remote(-28),
                5 => ClientError::Transport(-5),
                _ => ClientError::Protocol,
            }
        );
        assert_eq!(failure.cleanup, Some([-9; 2]));
        let frozen = budget.rmdir_reply;
        assert_eq!(frozen[4] & 4 != 0, case != 5);
        assert_eq!(frozen[4] & 8 != 0, !matches!(case, 1 | 2 | 5));
        assert_eq!(
            frozen[5],
            match case {
                3 => 2,
                4 => 9,
                _ => 0,
            }
        );
        assert_eq!(client.abort(), [-9; 2]);
        assert_eq!(budget.rmdir_reply, frozen);
        assert_eq!(
            client
                .namespace(home, NamespaceMutation::RemoveDirectory(b"again"))
                .unwrap_err()
                .outcome,
            MutationOutcome::NotSent
        );
        assert_eq!(budget.rmdir_reply, frozen);
    }
}
