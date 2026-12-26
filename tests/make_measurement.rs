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
        if (delta.reads == 0) != (delta.read_bytes == 0)
            || (delta.writes == 0) != (delta.write_bytes == 0)
            || delta.reads > delta.read_bytes
            || delta.writes > delta.write_bytes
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
    let mut emit = |key: Key, event: Event, state: super::Charge| {
        assert!(samples.len() < MAX_RECORDS);
        if event == Reopen {
            now = 0;
        }
        now += if event == Drain { 7 } else { 1 };
        let dirty = matches!(event, Create | Write(_) | Rename);
        let allocated = 8192 + state.spent + if dirty { 2048 } else { 0 };
        let io = match event {
            Sync => Io {
                writes: 1,
                write_bytes: 8192,
                flushes: 1,
                ..Io::default()
            },
            Cold(_) => Io {
                reads: 1,
                read_bytes: 4096,
                ..Io::default()
            },
            Export => Io {
                writes: 1,
                write_bytes: 512,
                ..Io::default()
            },
            _ => Io::default(),
        };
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
            ordinal: samples.len() + 1,
            attempts: state.attempts,
            event,
            tick_ms: now,
            allocated,
            available: POOL - allocated - 1024,
            owner: if dirty { 8192 } else { 4096 },
            service: if dirty { 4096 } else { 6144 },
            shared: 1024,
            submitted: io,
            completed: io,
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
        let (keys, mut records) = fixture(profile, size);
        let mut expected = measure(records.iter().copied(), keys, size, 6).unwrap();
        // Add pool traffic outside this service's attempt ledger. Include
        // create and rename, plus full and short writes in the same trace.
        let mut index = 0;
        for s in &mut records {
            if let Group::Synced(target, _) = s.group {
                let companion = [Home, OtherInstall, Internal, Unknown][index % 4];
                s.group = Group::Synced(target, companion);
                s.completed.writes += 1;
                s.completed.write_bytes += 4096;
                s.submitted = s.completed;
                index += 1;
            }
        }
        assert_eq!(index as u64, mutations);
        expected.shared_groups = mutations * 3 / 4;
        expected.unknown_groups = mutations / 4;
        expected.pool.writes = 2 * mutations;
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
