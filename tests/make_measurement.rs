// SPDX-License-Identifier: BSD-2-Clause
//! Offline observer for one modeled Make stage and its cold read.
//! Only mutation progress comes from Gate. Provider counters are test inputs.
use super::{EXTRA, FLOOR, Gate, OTHER, PROFILES, Phase};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Event {
    Baseline,
    Create,
    Write(u64),
    Sync,
    Candidate(u64),
    Rename,
    Published(u64),
    Fence,
    Drain,
    Export,
    Reopen,
    Cold(u64),
    Launch,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Key {
    session: u64,
    boot: u8,
    generation: u64,
    operation: u64,
}

// Per-interval device deltas. This fixture has one synchronous device queue.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
struct Io {
    reads: u64,
    read_bytes: u64,
    writes: u64,
    write_bytes: u64,
    flushes: u64,
}

// One serialized pool queue. Package reads use a separate driver and never
// supply a pool completion. The wide sequence survives a u16 ring wrap.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Kind {
    Read,
    Write,
    Flush,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Request {
    key: Key,
    ordinal: usize,
    sequence: u64,
    kind: Kind,
}

#[derive(Clone, Copy, Debug)]
enum Device {
    PackageRead,
    Submit(Request),
    Complete {
        request: Request,
        used: u16,
        descriptor: u32,
        status: u8,
        length: u32,
    },
}

const MAX_REQUESTS: u64 = 25;

fn account(
    key: Key,
    ordinal: usize,
    start: u64,
    end: u64,
    events: impl Iterator<Item = Device>,
) -> Option<(Io, Io)> {
    // Largest synthetic interval is 24 sectors plus one flush. Allow the
    // larger package snapshot as well, without buffering a device trace.
    if end == u64::MAX || end.checked_sub(start)? > MAX_REQUESTS {
        return None;
    }
    let mut pending = None;
    let mut sequence = start;
    let mut submitted = Io::default();
    let mut completed = Io::default();
    for (index, event) in events.enumerate() {
        if index >= 688 + 2 * MAX_REQUESTS as usize {
            return None;
        }
        match event {
            Device::PackageRead => continue,
            Device::Submit(r) => {
                if pending.is_some()
                    || r.key != key
                    || r.ordinal != ordinal
                    || r.sequence != sequence
                    || sequence >= end
                {
                    return None;
                }
                submitted.count(r.kind);
                pending = Some(r);
            }
            Device::Complete {
                request,
                used,
                descriptor,
                status,
                length,
            } => {
                if pending.take() != Some(request)
                    || used != (sequence as u16).wrapping_add(1)
                    || descriptor != 0
                    || status != 0
                    || length != if request.kind == Kind::Read { 513 } else { 1 }
                {
                    return None;
                }
                completed.count(request.kind);
                sequence += 1;
            }
        }
    }
    (pending.is_none() && sequence == end).then_some((submitted, completed))
}

impl Io {
    // At most 25 requests per fixture interval.
    fn count(&mut self, kind: Kind) {
        match kind {
            Kind::Read => {
                self.reads += 1;
                self.read_bytes += 512;
            }
            Kind::Write => {
                self.writes += 1;
                self.write_bytes += 512;
            }
            Kind::Flush => self.flushes += 1,
        }
    }
}

fn pair(request: Request) -> [Device; 2] {
    [
        Device::Submit(request),
        Device::Complete {
            request,
            used: (request.sequence + 1) as u16,
            descriptor: 0,
            status: 0,
            length: match request.kind {
                Kind::Read => 513,
                _ => 1,
            },
        },
    ]
}

// Synthetic observations of other work in a group, never proof of exclusivity.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Companion {
    NoneObserved,
    Home,
    OtherInstall,
    Internal,
    Unknown,
}

#[derive(Clone, Copy, Debug)]
enum Group {
    Outside,
    Assigned(u64),
    Synced(u64, Companion),
}

#[derive(Clone, Copy, Debug)]
struct Sample {
    key: Key,
    ordinal: usize,
    // Stage ledger snapshot, retained as evidence across the modeled restart.
    attempts: u64,
    event: Event,
    group: Group,
    device_covered: bool,
    device_end: u64,
    tick_ms: u64,
    allocated: u64,
    available: u64,
    owner: u64,
    service: u64,
    shared: u64,
    submitted: Io,
    completed: Io,
    // Writer work, independent of the synchronous device queue.
    outstanding: u64,
    fenced: bool,
    invalid: bool,
}

#[derive(Debug, Default, PartialEq, Eq)]
struct Report {
    peak_growth: u64,
    minimum_available: u64,
    peak_backing: u64,
    pool: Io,
    late: Io,
    cold: Io,
    // Only the logical mutations and staged bytes belong to Make.
    mutations: u64,
    staged: u64,
    shared_groups: u64,
    unknown_groups: u64,
    sync_ms: u64,
    drain_ms: [u64; 2],
    cold_ms: u64,
    client_reads: [u64; 3],
    client_bytes: [u64; 3],
}

const MAX_WRITES: usize = 86;
// Two samples per mutation, three full passes, baseline, reopen, launch,
// and two sets of fence, drain and export.
const MAX_RECORDS: usize = 2 * (MAX_WRITES + 2) + 3 * MAX_WRITES + 9;
const POOL: u64 = 64 << 20;
const _: () = assert!(size_of::<Sample>() <= 256 && size_of::<Report>() <= 512);

impl Io {
    fn add(&mut self, delta: Self) -> Option<()> {
        if delta.reads.checked_mul(512)? != delta.read_bytes
            || delta.writes.checked_mul(512)? != delta.write_bytes
        {
            return None;
        }
        for (total, value) in [
            (&mut self.reads, delta.reads),
            (&mut self.read_bytes, delta.read_bytes),
            (&mut self.writes, delta.writes),
            (&mut self.write_bytes, delta.write_bytes),
            (&mut self.flushes, delta.flushes),
        ] {
            *total = total.checked_add(value)?;
            if *total == u64::MAX {
                return None;
            }
        }
        Some(())
    }
}

// Consume the stream once. No partial report escapes on a bad or missing sample.
fn measure(
    mut input: impl Iterator<Item = Sample>,
    keys: [Key; 2],
    size: u64,
    prior: u64,
) -> Option<Report> {
    use Event::*;
    if !PROFILES.iter().any(|&(_, n)| n == size)
        || prior > 6
        || keys[0].boot != 3
        || keys[1].boot != 4
        || keys[0].session != keys[1].session
        || keys[0].operation != keys[1].operation
        || keys.iter().any(|k| {
            [k.session, k.operation, k.generation]
                .iter()
                .any(|&v| v == 0 || v == u64::MAX)
        })
    {
        return None;
    }
    let mut report = Report {
        minimum_available: POOL,
        ..Report::default()
    };
    let mut ordinal = 0;
    let mut baseline = 0;
    let mut attempts = prior;
    for (boot, key) in keys.into_iter().enumerate() {
        let mut device_start = 0u64;
        let mut last_target = 0;
        let mut previous = 0;
        let mut closed = false;
        let mut next = |expected: Event, io: &mut Io| {
            let s = input.next()?;
            ordinal += 1;
            // The event sequence pairs each assignment with exactly one sync.
            match (expected, s.group) {
                (Create | Write(_) | Rename, Group::Assigned(target))
                    if target > last_target && target != u64::MAX =>
                {
                    last_target = target;
                    attempts += 1;
                }
                (Sync, Group::Synced(target, companion)) if target == last_target => {
                    match companion {
                        Companion::NoneObserved => {}
                        Companion::Unknown => report.unknown_groups += 1,
                        Companion::Home | Companion::OtherInstall | Companion::Internal => {
                            report.shared_groups += 1
                        }
                    }
                }
                (Create | Write(_) | Rename | Sync, _) => return None,
                (_, Group::Outside) => {}
                _ => return None,
            }
            if expected == Fence {
                closed = true;
            }
            if s.invalid
                || s.key != key
                || s.attempts != attempts
                || s.ordinal != ordinal
                || ordinal > MAX_RECORDS
                || s.event != expected
                || s.tick_ms < previous
                || s.tick_ms > 360_000
                || s.allocated.checked_add(s.available)? > POOL
                || s.shared > s.owner.min(s.service)
                || s.owner == u64::MAX
                || s.service == u64::MAX
                || s.fenced != closed
                || s.outstanding == u64::MAX
                || matches!(expected, Drain | Export) && s.outstanding != 0
                || !s.device_covered
                || s.submitted != s.completed
            {
                return None;
            }
            let requests = s
                .completed
                .reads
                .checked_add(s.completed.writes)?
                .checked_add(s.completed.flushes)?;
            if requests > MAX_REQUESTS
                || s.device_end == u64::MAX
                || s.device_end.checked_sub(device_start)? != requests
            {
                return None;
            }
            device_start = s.device_end;
            io.add(s.completed)?;
            let backing = (s.owner - s.shared).checked_add(s.service)?;
            if backing == u64::MAX {
                return None;
            }
            report.peak_backing = report.peak_backing.max(backing);
            report.minimum_available = report.minimum_available.min(s.available);
            if expected == Baseline {
                baseline = s.allocated;
            }
            if boot == 0 {
                report.peak_growth = report.peak_growth.max(s.allocated.saturating_sub(baseline));
            }
            previous = s.tick_ms;
            Some(previous)
        };
        let writes = size.div_ceil(4096);
        let mut pass =
            |index: usize,
             kind: fn(u64) -> Event,
             io: &mut Io,
             next: &mut dyn FnMut(Event, &mut Io) -> Option<u64>| {
                let mut end = 0;
                for offset in (0..size).step_by(4096) {
                    let bytes = (size - offset).min(4096);
                    end = next(kind(bytes), io)?;
                    report.client_reads[index] += 1;
                    report.client_bytes[index] += bytes;
                }
                Some(end)
            };
        if boot == 0 {
            next(Baseline, &mut report.pool)?;
            for index in 0..writes + 2 {
                let event = if index == 0 {
                    Create
                } else if index == writes + 1 {
                    pass(0, Candidate, &mut report.pool, &mut next)?;
                    Rename
                } else {
                    Write((size - (index - 1) * 4096).min(4096))
                };
                let start = next(event, &mut report.pool)?;
                report.sync_ms += next(Sync, &mut report.pool)? - start;
                report.mutations += 1;
                if let Write(bytes) = event {
                    report.staged += bytes;
                }
            }
            pass(1, Published, &mut report.pool, &mut next)?;
        } else {
            let start = next(Reopen, &mut report.cold)?;
            report.cold_ms = pass(2, Cold, &mut report.cold, &mut next)? - start;
            next(Launch, &mut report.cold)?;
        }
        let tail = if boot == 0 {
            &mut report.late
        } else {
            &mut report.cold
        };
        let fence = next(Fence, tail)?;
        report.drain_ms[boot] = next(Drain, tail)? - fence;
        next(Export, tail)?;
    }
    // The combined install interval must also be representable.
    let mut install = report.pool;
    install.add(report.late)?;
    input.next().is_none().then_some(report)
}

// Synthetic provider. Use the model's committed byte deltas, including the
// short fixed tail. Deliberately return memory and transient space before export.
fn fixture(profile: development_space::Profile, size: u64) -> ([Key; 2], Vec<Sample>) {
    trace(profile, size, false)
}

fn trace(profile: development_space::Profile, size: u64, shared: bool) -> ([Key; 2], Vec<Sample>) {
    use Event::*;
    let mut live = Gate::new(FLOOR + OTHER + size + EXTRA, 6);
    assert!(live.reserve(profile, 1));
    let key = Key {
        session: size,
        boot: 3,
        generation: 7,
        operation: live.disk.sequence,
    };
    let cold = Key {
        boot: 4,
        generation: 8,
        ..key
    };
    let mut samples = Vec::with_capacity(MAX_RECORDS);
    let mut now = 0;
    let mut device_start = 0;
    let mut emit = |key: Key, event: Event, state: super::Charge| {
        assert!(samples.len() < MAX_RECORDS);
        if event == Reopen {
            now = 0;
            device_start = 0;
        }
        now += if event == Drain { 7 } else { 1 };
        let dirty = matches!(event, Create | Write(_) | Rename);
        let allocated = 8192 + state.spent + if dirty { 2048 } else { 0 };
        let ordinal = samples.len() + 1;
        let (kind, sectors, flush) = match event {
            Sync => (Kind::Write, if shared { 24 } else { 16 }, true),
            Cold(_) => (Kind::Read, 8, false),
            Export => (Kind::Write, 1, false),
            _ => (Kind::Read, 0, false),
        };
        let intake = if event != Baseline {
            0
        } else if size == 333141 {
            651
        } else {
            688
        };
        let device_end = device_start + sectors + u64::from(flush);
        let events = std::iter::repeat_n(Device::PackageRead, intake).chain(
            (device_start..device_end).flat_map(|sequence| {
                pair(Request {
                    key,
                    ordinal,
                    sequence,
                    kind: if sequence == device_start + sectors {
                        Kind::Flush
                    } else {
                        kind
                    },
                })
            }),
        );
        let (submitted, completed) =
            account(key, ordinal, device_start, device_end, events).unwrap();
        device_start = device_end;
        // Leave gaps between targets. A TXG number is not a mutation count.
        let target = 2 * state.attempts;
        let group = match event {
            Create | Write(_) | Rename => Group::Assigned(target),
            Sync => Group::Synced(target, Companion::NoneObserved),
            _ => Group::Outside,
        };
        samples.push(Sample {
            group,
            device_covered: true,
            key,
            ordinal,
            attempts: state.attempts,
            event,
            tick_ms: now,
            allocated,
            available: POOL - allocated - 1024,
            owner: if dirty { 8192 } else { 4096 },
            service: if dirty { 4096 } else { 6144 },
            shared: 1024,
            submitted,
            completed,
            device_end,
            outstanding: u64::from(event == Fence),
            fenced: matches!(event, Fence | Drain | Export),
            invalid: false,
        });
    };
    emit(key, Baseline, live.disk.charge.unwrap());
    let read = |kind: fn(u64) -> Event, length: u64, send: &mut dyn FnMut(Event)| {
        for start in (0..length).step_by(4096) {
            send(kind((length - start).min(4096)));
        }
    };
    while live.disk.charge.unwrap().phase != Phase::Published {
        let before = live.disk.charge.unwrap();
        if before.written == before.size {
            read(Candidate, before.written, &mut |e| emit(key, e, before));
        }
        assert!(live.step());
        let after = live.disk.charge.unwrap();
        let event = match (before.phase, after.phase) {
            (Phase::Unused, Phase::Candidate) => Create,
            (Phase::Candidate, Phase::Candidate) => Write(after.written - before.written),
            (Phase::Candidate, Phase::Published) => Rename,
            _ => panic!("invalid model transition"),
        };
        emit(key, event, after);
        emit(key, Sync, after);
    }
    let published = live.disk.charge.unwrap();
    read(Published, published.written, &mut |e| {
        emit(key, e, published)
    });
    for e in [Fence, Drain, Export] {
        emit(key, e, published);
    }
    let mut restored = Gate::restart(live.disk);
    assert!(restored.settle(Some(published), true));
    emit(cold, Reopen, published);
    read(Cold, restored.disk.charge.unwrap().written, &mut |e| {
        emit(cold, e, published)
    });
    for e in [Launch, Fence, Drain, Export] {
        emit(cold, e, published);
    }
    ([key, cold], samples)
}

#[test]
fn observed_costs() {
    for ((profile, size), writes) in PROFILES.into_iter().zip([82, 86]) {
        let (keys, records) = fixture(profile, size);
        let r = measure(records.iter().copied(), keys, size, 6).unwrap();
        assert_eq!(records.len() as u64, 5 * writes + 13);
        assert_eq!(r.mutations, writes + 2);
        assert_eq!(r.staged, size);
        assert_eq!((r.shared_groups, r.unknown_groups), (0, 0));
        assert_eq!(r.sync_ms, writes + 2);
        assert_eq!(r.peak_growth, size + 2 + 2048);
        assert_eq!(r.minimum_available, POOL - 8192 - r.peak_growth - 1024);
        assert_eq!(r.peak_backing, 11264);
        assert_eq!(r.pool.writes, 16 * r.mutations);
        assert_eq!(r.cold.reads, 8 * writes);
        assert_eq!(r.pool.write_bytes, 8192 * r.mutations);
        assert_eq!(r.pool.flushes, r.mutations);
        assert_eq!(r.pool.reads, 0);
        assert_eq!(r.late.write_bytes, 512);
        assert_eq!(r.cold.read_bytes, writes * 4096);
        assert_eq!(r.cold.write_bytes, 512);
        assert_eq!(r.client_bytes, [size; 3]);
        assert_eq!(r.client_reads, [writes; 3]);
        assert_eq!(r.drain_ms, [7, 7]);
        assert_eq!(r.cold_ms, writes);
        assert!(measure(records.into_iter(), keys, size, 7).is_none());
    }
}

#[test]
fn reject_loss_replay_and_wrong_writer_at_every_boundary() {
    for (profile, size) in PROFILES {
        let (keys, records) = fixture(profile, size);
        for i in 0..records.len() {
            let (prefix, tail) = records.split_at(i);
            for replacement in [
                None,
                Some(Sample {
                    key: Key {
                        generation: 99,
                        ..tail[0].key
                    },
                    ..tail[0]
                }),
            ] {
                let stream = prefix
                    .iter()
                    .copied()
                    .chain(replacement)
                    .chain(tail[1..].iter().copied());
                assert!(measure(stream, keys, size, 6).is_none(), "index {i}");
            }
            let duplicate = prefix.iter().chain(&tail[..1]).chain(tail).copied();
            assert!(measure(duplicate, keys, size, 6).is_none(), "index {i}");
        }
    }
}

#[test]
fn reject_bad_counters_timing_and_cleanup() {
    use Event::*;
    for (profile, size) in PROFILES {
        let (keys, mut records) = fixture(profile, size);
        let bad = |r: &[Sample]| assert!(measure(r.iter().copied(), keys, size, 6).is_none());
        let mut corrupt = |event: Event, change: fn(&mut Sample)| {
            let i = records.iter().position(|r| r.event == event).unwrap();
            let original = records[i];
            change(&mut records[i]);
            bad(&records);
            records[i] = original;
        };
        corrupt(Baseline, |s| s.invalid = true);
        corrupt(Create, |s| s.attempts += 1);
        corrupt(Create, |s| s.allocated = u64::MAX);
        corrupt(Sync, |s| s.submitted.writes = 0);
        corrupt(Sync, |s| s.device_end -= 1);
        corrupt(Sync, |s| {
            s.completed.writes -= 1;
            s.completed.write_bytes -= 512;
            s.submitted = s.completed;
        });
        corrupt(Cold(4096), |s| {
            s.completed.read_bytes -= 1;
            s.submitted = s.completed;
        });
        corrupt(Sync, |s| {
            s.completed.flushes = u64::MAX;
            s.submitted = s.completed;
        });
        corrupt(Sync, |s| {
            s.completed.write_bytes = u64::MAX - 1;
            s.submitted = s.completed;
        });
        corrupt(Export, |s| {
            s.completed.write_bytes = u64::MAX - 512;
            s.submitted = s.completed;
        });
        corrupt(Write(4096), |s| s.event = Write(4095));
        corrupt(Rename, |s| s.tick_ms = 0);
        corrupt(Fence, |s| s.fenced = false);
        corrupt(Drain, |s| s.outstanding = 1);
        corrupt(Export, |s| s.fenced = false);
        corrupt(Reopen, |s| s.key.boot = 3);
        corrupt(Cold(4096), |s| s.shared = s.owner + 1);
        corrupt(Cold(4096), |s| s.key.session += 1);
        corrupt(Cold(4096), |s| s.key.operation += 1);
        corrupt(Launch, |s| s.tick_ms = 360001);
        let last = records.len() - 1;
        records[last].outstanding = 1;
        bad(&records);
        records[last].outstanding = 0;
        records.swap(1, 2);
        bad(&records);
    }
}

#[test]
fn shared_groups_count_pool_activity_once() {
    use Companion::*;
    for ((profile, size), mutations) in PROFILES.into_iter().zip([84, 88]) {
        let (keys, base) = fixture(profile, size);
        let mut expected = measure(base.into_iter(), keys, size, 6).unwrap();
        let (keys, mut records) = trace(profile, size, true);
        // Add pool traffic outside this service's attempt ledger. Include
        // create and rename, plus full and short writes in the same trace.
        let mut index = 0;
        for s in &mut records {
            if let Group::Synced(target, _) = s.group {
                let companion = [Home, OtherInstall, Internal, Unknown][index % 4];
                s.group = Group::Synced(target, companion);
                index += 1;
            }
        }
        assert_eq!(index as u64, mutations);
        expected.shared_groups = mutations * 3 / 4;
        expected.unknown_groups = mutations / 4;
        expected.pool.writes = 24 * mutations;
        expected.pool.write_bytes = (8192 + 4096) * mutations;
        assert_eq!(
            measure(records.iter().copied(), keys, size, 6).unwrap(),
            expected
        );
        // Keep the same pool deltas when every contributor is unidentified.
        for s in &mut records {
            if let Group::Synced(target, _) = s.group {
                s.group = Group::Synced(target, Unknown);
            }
        }
        expected.shared_groups = 0;
        expected.unknown_groups = mutations;
        assert_eq!(
            measure(records.iter().copied(), keys, size, 6),
            Some(expected)
        );
        // A second charged service mutation would break the clean sequence.
        records[2].attempts += 1;
        assert!(measure(records.into_iter(), keys, size, 6).is_none());
    }
}

#[test]
fn reject_inconsistent_group_evidence() {
    use Group::*;
    for (profile, size) in PROFILES {
        let (keys, mut records) = fixture(profile, size);
        let mut previous = 0u64;
        for i in 0..records.len() {
            let original = records[i];
            let mut reject = |group| {
                records[i].group = group;
                assert!(
                    measure(records.iter().copied(), keys, size, 6).is_none(),
                    "index {i}"
                );
                records[i] = original;
            };
            match original.group {
                Assigned(target) => {
                    reject(Outside);
                    reject(Synced(target, Companion::Home));
                    let sync = records[i + 1];
                    // Change both halves so equality alone cannot catch replay.
                    for bad in [0, previous, previous.saturating_sub(1), u64::MAX] {
                        records[i].group = Assigned(bad);
                        records[i + 1].group = Synced(bad, Companion::Unknown);
                        assert!(measure(records.iter().copied(), keys, size, 6).is_none());
                    }
                    records[i] = original;
                    records[i + 1] = sync;
                    previous = target;
                }
                Synced(target, _) => {
                    reject(Outside);
                    reject(Assigned(target));
                    reject(Synced(target + 1, Companion::Home));
                }
                Outside => reject(Assigned(1)),
            }
            // Equal submitted/completed deltas cannot establish coverage.
            records[i].device_covered = false;
            assert!(measure(records.iter().copied(), keys, size, 6).is_none());
            records[i] = original;
        }
    }
}

#[test]
fn pool_queue_wrap_and_media_separation() {
    for (profile, size) in PROFILES {
        let (keys, _) = fixture(profile, size);
        let key = keys[0];
        let start = 65534;
        let trace = [Kind::Read, Kind::Write, Kind::Flush]
            .into_iter()
            .enumerate()
            .flat_map(|(i, kind)| {
                pair(Request {
                    key,
                    ordinal: 3,
                    sequence: start + i as u64,
                    kind,
                })
            })
            .flat_map(|e| [e, Device::PackageRead]);
        let expected = Io {
            reads: 1,
            read_bytes: 512,
            writes: 1,
            write_bytes: 512,
            flushes: 1,
        };
        assert_eq!(
            account(key, 3, start, start + 3, trace),
            Some((expected, expected))
        );
    }
}

#[test]
fn reject_broken_pool_queue() {
    use Device::*;
    for (profile, size) in PROFILES {
        let (keys, _) = fixture(profile, size);
        let key = keys[0];
        for kind in [Kind::Read, Kind::Write, Kind::Flush] {
            let r = Request {
                key,
                ordinal: 3,
                sequence: 7,
                kind,
            };
            let [submit, done] = pair(r);
            let bad = |events: &[Device]| {
                assert!(account(key, 3, 7, 8, events.iter().copied()).is_none())
            };
            bad(&[]);
            bad(&[PackageRead]);
            bad(&[submit]);
            let other_kind = if kind == Kind::Read {
                Kind::Write
            } else {
                Kind::Read
            };
            bad(&[
                submit,
                pair(Request {
                    kind: other_kind,
                    ..r
                })[1],
            ]);
            assert!(account(key, 3, 7, 9, [submit, done].into_iter()).is_none());
            assert!(account(key, 3, 7, 7, std::iter::repeat_n(PackageRead, 739)).is_none());
            bad(&[done, submit]);
            bad(&[submit, submit, done]);
            let next = pair(Request { sequence: 8, ..r });
            // Keep the total number of events correct while reversing pairs.
            assert!(account(key, 3, 7, 9, next.into_iter().chain([submit, done])).is_none());
            assert!(account(key, 3, 7, 9, [submit, done, submit, done].into_iter()).is_none());
            bad(&[submit, done, done]);
            bad(&[submit, done, submit, done]);
            for other in [
                Request { key: keys[1], ..r },
                Request {
                    key: Key {
                        generation: key.generation - 1,
                        ..key
                    },
                    ..r
                },
                Request {
                    key: Key {
                        operation: key.operation + 1,
                        ..key
                    },
                    ..r
                },
                Request { ordinal: 4, ..r },
                Request {
                    sequence: 7 + 65536,
                    ..r
                },
            ] {
                bad(&pair(other));
                bad(&[submit, pair(other)[1]]);
            }
            for (used, descriptor, status, length) in
                [(7, 0, 0, 0), (8, 1, 0, 0), (8, 0, 1, 0), (8, 0, 0, 1)]
            {
                let expected = if kind == Kind::Read { 513 } else { 1 };
                bad(&[
                    submit,
                    Complete {
                        request: r,
                        used,
                        descriptor,
                        status,
                        length: expected - length,
                    },
                ]);
            }
        }
    }
}

// Offline only. The expected keys and slot 5 observations must come from
// outside the report. No success for an incomplete session.
#[derive(Clone, Copy)]
struct BootEvidence {
    key: Key,
    start: u64,
    end: u64,
    counts: [u64; 3],
    complete: bool,
}

fn whole_boot(
    profile: development_space::Profile,
    expected: &[BootEvidence; 4],
    bytes: &[u8],
) -> Option<[Io; 4]> {
    let records: &[u8; 320] = bytes.try_into().ok()?;
    let tag = match profile {
        development_space::Profile::Fixed => 16,
        development_space::Profile::Choices => 19,
    };
    let mut totals = [Io::default(); 4];
    for (i, row) in records.chunks_exact(80).enumerate() {
        let evidence = expected[i];
        let key = evidence.key;
        if !evidence.complete
            || evidence.start != 0
            || key.boot != i as u8 + 1
            || key.session != expected[0].key.session
            || key.operation != expected[0].key.operation
            || &row[..4] != b"AIO1"
            || row[4..8] != [tag, key.boot, 5, 0]
        {
            return None;
        }
        let mut words = row[8..].chunks_exact(8);
        for id in [key.session, key.generation, key.operation] {
            if id == 0 || id == u64::MAX || words.next()? != id.to_le_bytes() {
                return None;
            }
        }
        // Compare both halves independently, including every kind. Equal
        // submitted and completed totals alone could hide a missing pair.
        for count in evidence.counts.into_iter().chain(evidence.counts) {
            if words.next()? != count.to_le_bytes() {
                return None;
            }
        }
        let [reads, writes, flushes] = evidence.counts;
        let sectors = reads.checked_add(writes)?;
        let requests = sectors.checked_add(flushes)?;
        if requests == 0 || requests == u64::MAX || requests != evidence.end {
            return None;
        }
        sectors.checked_mul(512)?;
        totals[i] = Io {
            reads,
            read_bytes: reads * 512,
            writes,
            write_bytes: writes * 512,
            flushes,
        };
    }
    Some(totals)
}

// A separate synthetic device observer supplies whole-boot boundaries. The
// wire fixture below uses the existing phase model instead of these totals.
fn boot_fixture(profile: development_space::Profile, size: u64) -> ([BootEvidence; 4], [u8; 320]) {
    let (keys, samples) = fixture(profile, size);
    let report = measure(samples.into_iter(), keys, size, 6).unwrap();
    let mut install = report.pool;
    install.add(report.late).unwrap();
    let writes = size.div_ceil(4096);
    let expected = [
        [12, 3, 1],
        [21, 6, 2],
        [5, 16 * (writes + 2) + 1, writes + 2],
        [5 + 8 * writes, 1, 0],
    ];
    let observed = [
        [12, 3, 1],
        [21, 6, 2],
        [5 + install.reads, install.writes, install.flushes],
        [
            5 + report.cold.reads,
            report.cold.writes,
            report.cold.flushes,
        ],
    ];
    let mut bytes = [0; 320];
    let boots = std::array::from_fn(|i| {
        let key = match i {
            0 | 1 => Key {
                boot: i as u8 + 1,
                generation: i as u64 + 5,
                ..keys[0]
            },
            _ => keys[i - 2],
        };
        let row = &mut bytes[i * 80..][..80];
        row[..4].copy_from_slice(b"AIO1");
        row[4..8].copy_from_slice(&[if size == 333141 { 16 } else { 19 }, key.boot, 5, 0]);
        let words = [key.session, key.generation, key.operation];
        for (dst, word) in row[8..]
            .chunks_exact_mut(8)
            .zip(words.into_iter().chain(observed[i]).chain(observed[i]))
        {
            dst.copy_from_slice(&word.to_le_bytes());
        }
        BootEvidence {
            key,
            start: 0,
            end: expected[i].iter().sum(),
            counts: expected[i],
            complete: true,
        }
    });
    (boots, bytes)
}

#[test]
fn whole_boot_requires_exact_order_identity_and_length() {
    for (profile, size) in PROFILES {
        let (boots, bytes) = boot_fixture(profile, size);
        let totals = whole_boot(profile, &boots, &bytes).unwrap();
        assert_eq!(totals[2].read_bytes, 5 * 512);
        assert_eq!(totals[3].read_bytes, size.div_ceil(4096) * 4096 + 5 * 512);
        let other = PROFILES.iter().find(|(_, n)| *n != size).unwrap().0;
        assert!(whole_boot(other, &boots, &bytes).is_none());
        // Even a matching record cannot repair inconsistent external keys.
        for (offset, value) in [(8, 99u64), (16, 0), (16, u64::MAX), (24, 99)] {
            let mut altered = boots;
            let mut data = bytes;
            let key = &mut altered[1].key;
            match offset {
                8 => key.session = value,
                16 => key.generation = value,
                _ => key.operation = value,
            }
            data[80 + offset..88 + offset].copy_from_slice(&value.to_le_bytes());
            assert!(whole_boot(profile, &altered, &data).is_none());
        }
        for n in 0..bytes.len() {
            assert!(whole_boot(profile, &boots, &bytes[..n]).is_none());
            let mut changed = bytes;
            changed[n] ^= 1;
            assert!(whole_boot(profile, &boots, &changed).is_none(), "byte {n}");
        }
        let mut extra = bytes.to_vec();
        extra.push(0);
        assert!(whole_boot(profile, &boots, &extra).is_none());
        for i in 0..4 {
            let mut replay = bytes;
            replay.copy_within(i * 80..i * 80 + 80, ((i + 1) % 4) * 80);
            assert!(whole_boot(profile, &boots, &replay).is_none());
            let mut missing = boots;
            missing[i].complete = false;
            assert!(whole_boot(profile, &missing, &bytes).is_none());
            let mut gap = boots;
            gap[i].end += 1;
            assert!(whole_boot(profile, &gap, &bytes).is_none());
            gap[i].start = 1;
            gap[i].end -= 1;
            assert!(whole_boot(profile, &gap, &bytes).is_none());
        }
    }
}

#[test]
fn whole_boot_rejects_balanced_loss_and_unrepresentable_totals() {
    for (profile, size) in PROFILES {
        let (boots, bytes) = boot_fixture(profile, size);
        let mut lost = bytes;
        // Remove the same boot 3 read from submissions and completions.
        lost[2 * 80 + 32] -= 1;
        lost[2 * 80 + 56] -= 1;
        assert!(whole_boot(profile, &boots, &lost).is_none());
        let max = u64::MAX;
        for counts in [
            [0, 0, 0],
            [max, 1, 0],
            [max / 512, 1, 0],
            [1, 0, max - 1],
            [1, 0, max],
        ] {
            let mut altered = boots;
            altered[0].counts = counts;
            altered[0].end = counts.into_iter().fold(0u64, u64::saturating_add);
            let mut data = bytes;
            for (dst, n) in data[32..80]
                .chunks_exact_mut(8)
                .zip(counts.into_iter().cycle())
            {
                dst.copy_from_slice(&n.to_le_bytes());
            }
            assert!(whole_boot(profile, &altered, &data).is_none());
        }
    }
}

// Synthetic inputs from separate queue and backend observation points.
// Cap one boot just beyond a complete ring wrap. No native limit changes.
const HOST_LIMIT: u64 = 65537;

#[derive(Clone, Copy, Debug)]
struct Binding {
    key: Key,
    handoff: bool,
}

#[derive(Clone, Copy, Debug)]
struct Pop {
    key: Key,
    slot: u8,
    queue: u16,
    ordinal: u64,
    available: u16,
    opcode: u32,
    bytes: u32,
    retry: bool,
}

#[derive(Clone, Copy, Debug)]
struct Completion {
    key: Key,
    slot: u8,
    queue: u16,
    ordinal: u64,
    result: i32,
    status: u8,
    head: u32,
    length: u32,
    entry_written: bool,
    index_written: bool,
    used: u16,
}

#[derive(Clone, Copy, Debug)]
struct Boundary {
    available_advances: u64,
    used_advances: u64,
    available: u16,
    used: u16,
    exported: bool,
}

#[derive(Clone, Copy, Debug)]
enum Host {
    Start(Binding),
    Decode(Pop),
    Publish(Completion),
    Drain(Boundary),
    Stop(bool),
}

// Consume exactly one session boot. Invalid input permanently ends this
// attempt. No partial counts or restart within the stream.
fn observe(key: Key, mut events: impl Iterator<Item = Host>) -> Option<BootEvidence> {
    use Host::*;
    let Start(binding) = events.next()? else {
        return None;
    };
    if binding.key != key || !binding.handoff {
        return None;
    }
    let mut submitted = [0u64; 3];
    let mut completed = [0u64; 3];
    let mut position = 0u64;
    loop {
        let pop = match events.next()? {
            Drain(end) => {
                if position == 0
                    || !end.exported
                    || end.available_advances != position
                    || end.used_advances != position
                    || end.available != position as u16
                    || end.used != position as u16
                    || submitted != completed
                    || !matches!(events.next(), Some(Stop(true)))
                    || events.next().is_some()
                {
                    return None;
                }
                return Some(BootEvidence {
                    key,
                    start: 0,
                    end: position,
                    counts: completed,
                    complete: true,
                });
            }
            Decode(pop) => pop,
            _ => return None,
        };
        // This bound also protects every per-kind counter from overflow.
        if position >= HOST_LIMIT {
            return None;
        }
        position += 1;
        if pop.key != key
            || pop.slot != 5
            || pop.queue != 0
            || pop.retry
            || pop.ordinal != position
            || pop.available != position as u16
        {
            return None;
        }
        let (kind, length) = match (pop.opcode, pop.bytes) {
            (0, 512) => (0, 513),
            (1, 512) => (1, 1),
            (4, 0) => (2, 1),
            _ => return None,
        };
        submitted[kind] += 1;
        let Publish(done) = events.next()? else {
            return None;
        };
        if done.key != key
            || done.slot != 5
            || done.queue != 0
            || done.ordinal != position
            || done.result != 0
            || done.status != 0
            || done.head != 0
            || done.length != length
            || !done.entry_written
            || !done.index_written
            || done.used != position as u16
        {
            return None;
        }
        completed[kind] += 1;
    }
}

fn host_stream(
    key: Key,
    ops: impl Iterator<Item = Kind>,
    advances: u64,
) -> impl Iterator<Item = Host> {
    use Host::*;
    let pairs = ops.enumerate().flat_map(move |(i, kind)| {
        let ordinal = i as u64 + 1;
        let (opcode, bytes, length) = match kind {
            Kind::Read => (0, 512, 513),
            Kind::Write => (1, 512, 1),
            Kind::Flush => (4, 0, 1),
        };
        [
            Decode(Pop {
                key,
                slot: 5,
                queue: 0,
                ordinal,
                available: ordinal as u16,
                opcode,
                bytes,
                retry: false,
            }),
            Publish(Completion {
                key,
                slot: 5,
                queue: 0,
                ordinal,
                result: 0,
                status: 0,
                head: 0,
                length,
                entry_written: true,
                index_written: true,
                used: ordinal as u16,
            }),
        ]
    });
    std::iter::once(Start(Binding { key, handoff: true }))
        .chain(pairs)
        .chain([
            Drain(Boundary {
                available_advances: advances,
                used_advances: advances,
                available: advances as u16,
                used: advances as u16,
                exported: true,
            }),
            Stop(true),
        ])
}

#[test]
fn host_queue_matches_four_boot_reports() {
    for (profile, size) in PROFILES {
        let (mut boots, bytes) = boot_fixture(profile, size);
        let chunks = size.div_ceil(4096);
        for boot in &mut boots {
            let key = boot.key;
            let (reads, writes, flushes) = match key.boot {
                1 => (12, 3, 1),
                2 => (21, 6, 2),
                3 => (5, (chunks + 2) * 16, chunks + 2),
                4 => (5 + chunks * 8, 0, 0),
                _ => unreachable!(),
            };
            let ops = std::iter::repeat_n(Kind::Read, reads as usize)
                .chain(std::iter::repeat_n(Kind::Write, writes as usize))
                .chain(std::iter::repeat_n(Kind::Flush, flushes as usize))
                .chain((key.boot >= 3).then_some(Kind::Write));
            let witness = observe(key, host_stream(key, ops, boot.end)).unwrap();
            assert_eq!(witness.counts, boot.counts);
            *boot = witness;
        }
        assert!(whole_boot(profile, &boots, &bytes).is_some());
        // A valid host stream with equal work but the wrong operation mix.
        let wrong = std::iter::repeat_n(Kind::Read, boots[2].end as usize);
        boots[2] = observe(boots[2].key, host_stream(boots[2].key, wrong, boots[2].end)).unwrap();
        assert!(whole_boot(profile, &boots, &bytes).is_none());
    }
}

#[test]
fn host_queue_requires_wide_continuity() {
    for (profile, size) in PROFILES {
        let key = boot_fixture(profile, size).0[2].key;
        let reads = |n| std::iter::repeat_n(Kind::Read, n);
        let full = observe(key, host_stream(key, reads(65537), 65537)).unwrap();
        assert_eq!(full.counts, [65537, 0, 0]);
        // The one remaining pair and both final ring indices still agree.
        assert!(observe(key, host_stream(key, reads(1), 65537)).is_none());
        // Retain the first and last pairs but lose everything between.
        let gap = host_stream(key, reads(65537), 65537)
            .enumerate()
            .filter_map(|(i, event)| (!(3..131071).contains(&i)).then_some(event));
        assert!(observe(key, gap).is_none());
        assert!(observe(key, host_stream(key, reads(65538), 65538)).is_none());
        assert!(observe(key, host_stream(key, reads(0), 0)).is_none());
    }
}

#[test]
fn host_queue_rejects_bad_transitions_and_shutdown() {
    use Host::*;
    for (profile, size) in PROFILES {
        let key = boot_fixture(profile, size).0[2].key;
        for kind in [Kind::Read, Kind::Write, Kind::Flush] {
            let events: Vec<_> = host_stream(key, [kind].into_iter(), 1).collect();
            let bad = |v: &[Host]| assert!(observe(key, v.iter().copied()).is_none(), "{v:?}");
            assert!(observe(key, events.iter().copied()).is_some());
            for i in 0..events.len() {
                let mut missing = events.clone();
                missing.remove(i);
                bad(&missing);
                let mut repeated = events.clone();
                repeated.insert(i, events[i]);
                bad(&repeated);
            }
            let [
                Start(mut binding),
                Decode(mut pop),
                Publish(done),
                Drain(end),
                Stop(_),
            ] = events[..]
            else {
                unreachable!()
            };
            let mut changed = events.clone();
            let mut replace = |i, event| {
                changed[i] = event;
                bad(&changed);
                changed[i] = events[i];
            };
            replace(
                0,
                Start(Binding {
                    key: Key { boot: 4, ..key },
                    ..binding
                }),
            );
            binding.handoff = false;
            replace(0, Start(binding));
            for wrong in [
                Pop { slot: 6, ..pop },
                Pop { queue: 1, ..pop },
                Pop {
                    key: Key {
                        generation: key.generation + 1,
                        ..key
                    },
                    ..pop
                },
                Pop {
                    available: 0,
                    ..pop
                },
                Pop {
                    ordinal: 65537,
                    ..pop
                },
                Pop { opcode: 5, ..pop },
                Pop { bytes: 1024, ..pop },
                Pop { retry: true, ..pop },
            ] {
                replace(1, Decode(wrong));
            }
            for wrong in [
                Completion {
                    key: Key { boot: 4, ..key },
                    ..done
                },
                Completion { slot: 6, ..done },
                Completion { queue: 1, ..done },
                Completion { result: -1, ..done },
                Completion { status: 1, ..done },
                Completion { head: 1, ..done },
                Completion { length: 0, ..done },
                Completion {
                    entry_written: false,
                    ..done
                },
                Completion {
                    index_written: false,
                    ..done
                },
                Completion { used: 0, ..done },
                Completion {
                    ordinal: 65537,
                    ..done
                },
            ] {
                replace(2, Publish(wrong));
            }
            for wrong in [
                Boundary {
                    available: 2,
                    ..end
                },
                Boundary { used: 2, ..end },
                Boundary {
                    available_advances: 65537,
                    ..end
                },
                Boundary {
                    used_advances: 65537,
                    ..end
                },
                Boundary {
                    exported: false,
                    ..end
                },
            ] {
                replace(3, Drain(wrong));
            }
            replace(4, Stop(false));
            pop.ordinal += 1;
            pop.available += 1;
            bad(&[
                events[0],
                events[1],
                events[2],
                events[3],
                Decode(pop),
                events[4],
            ]);
        }
    }
}
