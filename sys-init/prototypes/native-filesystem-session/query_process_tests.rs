// SPDX-License-Identifier: BSD-2-Clause
//! The selected query ledger and actual stream core, without native effects.
#![allow(dead_code)]
#[path = "hash_frames.rs"]
mod frames;
#[path = "hash_process.rs"]
mod hash_process;
use abi29_dispatch_core::startup::Identity;
use fd_startup::{Binding, PIPE_COUNT, Plan, SOURCE_COUNT, Source};
use fork_streams::{Caller, Outcome, SessionPipe, State};
use hash_process::{Role, Settlement, Tree};

fn id(slot: u32, epoch: u32) -> Identity {
    Identity::admitted(
        slot,
        epoch,
        0xb0000000 | u64::from(epoch) << 8 | u64::from(slot + 1),
    )
    .unwrap()
}
fn settle(t: &mut Tree, parent: Identity, child: Identity) {
    t.terminal(child, (1, 0, 1)).unwrap();
    for k in [
        Settlement::Streams,
        Settlement::Files,
        Settlement::Endpoints,
        Settlement::NativeReclaim,
    ] {
        t.settled(child, k, 0).unwrap();
    }
    assert_eq!(t.reaped(parent, child), Ok(0));
}
#[cfg(not(native_package_import))]
#[test]
fn child_slots_balance_without_generation_reset_and_shell_role_is_explicit() {
    let root = id(1, 1);
    let mut t = Tree::new();
    t.root(root, 100).unwrap();
    let mut epochs = [0; 4];
    for sequence in 1..=60 {
        let child = t.stage(root, sequence, 200 + sequence).unwrap();
        epochs[child.slot as usize - 2] = child.epoch;
        t.copied(child, child.handle as i64).unwrap();
        t.ready(child).unwrap();
        t.exec_begin(child, sequence + 1).unwrap();
        if sequence == 1 {
            t.shell_committed(child, 202).unwrap();
            assert_eq!(t.shell(child), Ok(()));
        } else {
            t.exec_committed(child, 201 + sequence).unwrap();
            assert_eq!(t.shell(child), Err(-13));
        }
        settle(&mut t, root, child);
    }
    assert_eq!(epochs, [15; 4]);
    assert_eq!(t.stage(root, 61, 999), Err(-28));
    assert_eq!(t.counts(), Ok((60, 60)));
}
fn word(raw: &[u8; 32], at: usize) -> u32 {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn put(raw: &mut [u8; 32], at: usize, value: u32) {
    raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
}
#[cfg(not(native_package_import))]
#[test]
fn four_actual_pipes_distribute_fifty_three_creations_and_refuse_after_sixty() {
    let mut streams = State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())).unwrap();
    let mut generations = [0; PIPE_COUNT];
    for number in 1..=60 {
        let mut request = [0; 32];
        put(&mut request, 0, 82);
        put(&mut request, 4, 0x76050001);
        put(&mut request, 8, 1);
        let Outcome::Reply(reply) =
            streams.request(Caller::Parent, &request, |_, _| panic!("console"))
        else {
            panic!("pending create")
        };
        assert_eq!(word(&reply, 0), 0);
        let selector = word(&reply, 16);
        let object = (selector - 3) / 2;
        generations[object as usize] = word(&reply, 4);
        for end in 0..2 {
            let mut close = [0; 32];
            put(&mut close, 0, 3);
            put(&mut close, 4, word(&reply, 8 + end * 4));
            put(&mut close, 8, selector + end as u32);
            assert_eq!(
                streams.request(Caller::Parent, &close, |_, _| panic!("console")),
                Outcome::Reply([0; 32])
            );
        }
        streams.retire_idle([false; 5]);
        if number == 53 {
            assert_eq!(generations, [14, 13, 13, 13]);
        }
    }
    assert_eq!(generations, [15; 4]);
    let mut request = [0; 32];
    put(&mut request, 0, 82);
    put(&mut request, 4, 0x76050001);
    put(&mut request, 8, 1);
    let Outcome::Reply(reply) = streams.request(Caller::Parent, &request, |_, _| panic!("console"))
    else {
        panic!("pending refusal")
    };
    assert_eq!(word(&reply, 0) as i32, -23);
    assert_eq!(streams.finish_session([false; 5]), Err(-16));
    streams.confirmed_terminal(Caller::Parent).unwrap();
    assert_eq!(streams.finish_session([false; 5]), Ok(()));
}
#[cfg(not(native_package_import))]
#[test]
fn query_snapshot_carries_all_pipe_sources_and_exact_fifth_slot_identity() {
    let mut plan = Plan {
        identity: id(5, 15),
        shell: 1,
        parent: 9,
        generation: 55,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); SOURCE_COUNT],
        history: [1, 2, 3, 4],
    };
    for selector in 3..SOURCE_COUNT {
        let object = (selector - 3) / 2;
        plan.bindings[selector] = Binding {
            kind: 2,
            selector: selector as u8,
            cloexec: 0,
        };
        plan.sources[selector] = Source {
            reference: 0x79000000
                | (object as u32) << 16
                | plan.history[object] << 8
                | ((selector - 3) % 2 + 1) as u32,
            selector: selector as u32,
            rights: if selector % 2 == 1 { 1 } else { 2 },
            bound: 16,
        };
    }
    let mut raw = [0; frames::STARTUP];
    frames::encode(&plan, Role::Shell, &mut raw).unwrap();
    let expected = frames::Expected {
        identity: plan.identity,
        parent: 9,
        generation: 55,
        role: Role::Shell,
    };
    assert_eq!(
        frames::snapshot(&raw, expected).unwrap().sources[10],
        plan.sources[10]
    );
    assert_eq!(&raw[..8], b"AEFDB011");
    raw[352 + 3 * 4] = 16;
    assert!(frames::snapshot(&raw, expected).is_err());
    assert!(frames::snapshot(&raw[..336], expected).is_err());
    let receipt = frames::receipt(b"AEZFR001", 12, 111).unwrap();
    assert_eq!(frames::decode_receipt(&receipt, b"AEZFR001", 12), Ok(111));
}

#[cfg(not(native_package_import))]
#[test]
fn sealed_shell_reentry_uses_fresh_map_and_first_request_without_reusing_identity() {
    let root = id(1, 1);
    let mut tree = Tree::new();
    tree.root(root, 100).unwrap();
    let shell = tree.stage(root, 1, 200).unwrap();
    tree.copied(shell, shell.handle as i64).unwrap();
    tree.ready(shell).unwrap();
    tree.exec_begin(shell, 2).unwrap();
    let mut plan = Plan {
        identity: shell,
        shell: 1,
        parent: root.pid,
        generation: 200,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); SOURCE_COUNT],
        history: [0; PIPE_COUNT],
    };
    plan.bindings[0] = Binding {
        kind: 6,
        selector: 1,
        cloexec: 0,
    };
    let mut old = [0; frames::STARTUP];
    frames::encode(&plan, Role::Shell, &mut old).unwrap();
    tree.shell_committed(shell, 201).unwrap();
    let expected = frames::Expected {
        identity: shell,
        parent: root.pid,
        generation: 201,
        role: Role::Shell,
    };
    assert!(frames::snapshot(&old, expected).is_err());
    assert_eq!(tree.peer(shell).unwrap().identity, Some(shell));
    assert_eq!(tree.peer(shell).unwrap().generation, 201);
    plan.generation = 201;
    let mut request = [0; frames::FORK];
    request[..8].copy_from_slice(frames::FORK_MAGIC);
    request[8..12].copy_from_slice(&1u32.to_le_bytes());
    request[12..16].copy_from_slice(&(frames::FORK as u32).to_le_bytes());
    request[16..24].copy_from_slice(&1u64.to_le_bytes());
    frames::encode(&plan, Role::Shell, (&mut request[32..]).try_into().unwrap()).unwrap();
    let (decoded, sequence) = frames::request(&request, frames::FORK_MAGIC, expected).unwrap();
    assert_eq!(decoded.identity, shell);
    assert_eq!(sequence, 1);
    let old_expected = frames::Expected {
        generation: 200,
        ..expected
    };
    assert!(frames::request(&request, frames::FORK_MAGIC, old_expected).is_err());
    assert!(tree.shell_committed(shell, 201).is_err());
    let child = tree.stage(shell, sequence, 300).unwrap();
    assert_eq!(child.epoch, 1);
    assert_eq!(tree.peer(shell).unwrap().identity, Some(shell));
}

#[cfg(not(native_package_import))]
#[test]
fn refused_exec_and_tool_commit_keep_the_current_request_sequence() {
    let root = id(1, 1);
    let mut tree = Tree::new();
    tree.root(root, 100).unwrap();
    let shell = tree.stage(root, 1, 200).unwrap();
    tree.copied(shell, shell.handle as i64).unwrap();
    tree.ready(shell).unwrap();
    tree.exec_begin(shell, 2).unwrap();
    tree.exec_refused(shell, -13).unwrap();
    assert_eq!(tree.peer(shell).unwrap().sequence, 2);
    tree.exec_begin(shell, 3).unwrap();
    tree.exec_committed(shell, 201).unwrap();
    assert_eq!(tree.peer(shell).unwrap().sequence, 3);
    assert_eq!(tree.shell(shell), Err(-13));
}

#[cfg(native_package_import)]
mod import {
    use super::*;
    use fd_startup::ForkStreams;
    fn id(slot: u32, epoch: u32) -> Identity {
        Identity::admitted(
            slot,
            epoch,
            0xb0000000 | u64::from(epoch) << 8 | u64::from(slot + 1),
        )
        .unwrap()
    }
    fn settle(t: &mut Tree, parent: Identity, child: Identity) {
        t.terminal(child, (1, 0, 1)).unwrap();
        for kind in [
            Settlement::Streams,
            Settlement::Files,
            Settlement::Endpoints,
            Settlement::NativeReclaim,
        ] {
            t.settled(child, kind, 0).unwrap();
        }
        assert_eq!(t.reaped(parent, child), Ok(0));
    }
    fn put(raw: &mut [u8; 32], at: usize, n: u32) {
        raw[at..at + 4].copy_from_slice(&n.to_le_bytes());
    }
    fn word(raw: &[u8; 32], at: usize) -> u32 {
        u32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
    }
    #[test]
    fn import_geometry_and_noncolliding_full_epoch_identities() {
        assert_eq!(
            (fd_startup::PEER_COUNT, PIPE_COUNT, SOURCE_COUNT),
            (9, 7, 17)
        );
        assert_eq!(
            (
                fd_startup::HISTORY_OFFSET,
                fd_startup::FACTORY_OFFSET,
                fd_startup::BYTES
            ),
            (448, 476, 516)
        );
        assert_eq!(
            (
                frames::STARTUP,
                frames::FORK,
                frames::PATH_BYTES,
                frames::ARGUMENT_OFFSET,
                frames::EXEC
            ),
            (516, 548, 64, 612, 1764)
        );
        assert_eq!(frames::FORK_MAGIC, b"AEZFK003");
        assert_eq!(frames::EXEC_MAGIC, b"AEZEX004");
        let mut ids = std::collections::BTreeSet::new();
        for epoch in 1..=48 {
            for slot in 1..=9 {
                let actual = id(slot, epoch);
                assert!(ids.insert(actual.pid));
                assert_eq!(actual.pid, epoch * 11 + slot + 1);
            }
        }
        assert_eq!(id(1, 1).pid, 13);
        assert_eq!(id(9, 48).pid, 538);
        assert!(Identity::admitted(9, 49, 0xb000310a).is_err());
        let receipt = frames::receipt(b"AEZFR001", 1, 538).unwrap();
        assert_eq!(frames::decode_receipt(&receipt, b"AEZFR001", 1), Ok(538));
    }
    #[test]
    fn import_nine_live_applications_and_forty_eight_epochs_without_reset() {
        let root = id(1, 1);
        let mut tree = Tree::new();
        tree.root(root, 1).unwrap();
        let mut epochs = [0; 8];
        for sequence in 1..=384 {
            let child = tree.stage(root, sequence, 100 + sequence).unwrap();
            epochs[child.slot as usize - 2] = child.epoch;
            tree.copied(child, child.handle as i64).unwrap();
            tree.ready(child).unwrap();
            settle(&mut tree, root, child);
        }
        assert_eq!(epochs, [48; 8]);
        assert_eq!(tree.counts(), Ok((384, 384)));
        assert_eq!(tree.stage(root, 385, 999), Err(-28));
        let mut tree = Tree::new();
        tree.root(root, 1).unwrap();
        for sequence in 1..=8 {
            let c = tree.stage(root, sequence, 100 + sequence).unwrap();
            tree.copied(c, c.handle as i64).unwrap();
            tree.ready(c).unwrap();
        }
        assert_eq!(tree.stage(root, 9, 999), Err(-28));
    }
    #[test]
    fn import_seven_pipe_objects_keep_sixty_four_generations_and_actual_exhaustion() {
        let mut streams =
            State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())).unwrap();
        let mut generations = [0; 7];
        let mut request = [0; 32];
        put(&mut request, 0, 82);
        put(&mut request, 4, 0x76050001);
        put(&mut request, 8, 1);
        for _ in 0..448 {
            let Outcome::Reply(reply) =
                streams.request(Caller::Parent, &request, |_, _| panic!("console"))
            else {
                panic!("factory")
            };
            assert_eq!(word(&reply, 0), 0);
            let object = (word(&reply, 16) - 3) / 2;
            generations[object as usize] = word(&reply, 4);
            for end in 0..2 {
                let mut close = [0; 32];
                put(&mut close, 0, 3);
                put(&mut close, 4, word(&reply, 8 + end * 4));
                put(&mut close, 8, word(&reply, 16 + end * 4));
                assert_eq!(
                    streams.request(Caller::Parent, &close, |_, _| panic!("console")),
                    Outcome::Reply([0; 32])
                );
            }
            streams.retire_idle([false; 9]);
        }
        assert_eq!(generations, [64; 7]);
        let Outcome::Reply(reply) =
            streams.request(Caller::Parent, &request, |_, _| panic!("console"))
        else {
            panic!("refusal")
        };
        assert_eq!(word(&reply, 0) as i32, -23);
    }
    #[test]
    fn import_exact_find_forks_one_level_and_only_callback_shell_gains_factory() {
        let root = id(1, 1);
        let mut t = Tree::new();
        t.root(root, 1).unwrap();
        let find = t.stage(root, 1, 2).unwrap();
        t.copied(find, find.handle as i64).unwrap();
        t.ready(find).unwrap();
        t.exec_begin(find, 2).unwrap();
        t.find_committed(find, 3).unwrap();
        assert_eq!(t.shell(find), Err(-13));
        assert_eq!(t.forker(find), Ok(()));
        assert_eq!(t.exec_begin(find, 1), Err(-13));
        let find_plan = Plan {
            identity: find,
            shell: 1,
            parent: root.pid,
            generation: 3,
            bindings: [Binding::default(); 16],
            sources: [Source::default(); SOURCE_COUNT],
            history: [0; PIPE_COUNT],
        };
        let expected = frames::Expected {
            identity: find,
            parent: root.pid,
            generation: 3,
            role: Role::Find,
        };
        let mut request = [0; frames::FORK];
        request[..8].copy_from_slice(frames::FORK_MAGIC);
        request[8..12].copy_from_slice(&1u32.to_le_bytes());
        request[12..16].copy_from_slice(&(frames::FORK as u32).to_le_bytes());
        request[16..24].copy_from_slice(&1u64.to_le_bytes());
        frames::encode(
            &find_plan,
            Role::Find,
            (&mut request[32..]).try_into().unwrap(),
        )
        .unwrap();
        assert_eq!(
            frames::request(&request, frames::FORK_MAGIC, expected)
                .unwrap()
                .1,
            1
        );
        assert!(
            frames::request(
                &request,
                frames::FORK_MAGIC,
                frames::Expected {
                    generation: 2,
                    ..expected
                }
            )
            .is_err()
        );
        let callback = t.stage(find, 1, 4).unwrap();
        t.copied(callback, callback.handle as i64).unwrap();
        t.ready(callback).unwrap();
        assert_eq!(t.forker(callback), Err(-13));
        assert_eq!(t.stage(callback, 2, 5), Err(-13));
        t.exec_begin(callback, 2).unwrap();
        assert_eq!(t.exec_committed(callback, 5), Err(-9));
        t.shell_committed(callback, 5).unwrap();
        assert_eq!(t.shell(callback), Ok(()));
        let next = t.stage(callback, 1, 6).unwrap();
        assert_ne!(next.pid, find.pid);
        // Stream state independently retains the missing factory in Find copies.
        let mut streams =
            State::new([None; 3], core::array::from_fn(|_| SessionPipe::new())).unwrap();
        let plan = Plan {
            identity: root,
            shell: 1,
            parent: 11,
            generation: 1,
            bindings: [Binding::default(); 16],
            sources: [Source::default(); SOURCE_COUNT],
            history: [0; PIPE_COUNT],
        };
        streams.retire_factory(Caller::Parent).unwrap();
        streams.stage_from(Caller::Parent, find.pid, &plan).unwrap();
        streams.child_ready(find.pid).unwrap();
        let caller = Caller::Participant {
            slot: find.slot as usize - 1,
            generation: find.epoch,
        };
        let mut create = [0; 32];
        put(&mut create, 0, 82);
        put(&mut create, 4, 0x76050001);
        put(&mut create, 8, 1);
        let Outcome::Reply(reply) = streams.request(caller, &create, |_, _| panic!("console"))
        else {
            panic!("refusal")
        };
        assert_eq!(word(&reply, 0) as i32, -13);
        streams.restore_factory(caller).unwrap();
        let Outcome::Reply(reply) = streams.request(caller, &create, |_, _| panic!("console"))
        else {
            panic!("create")
        };
        assert_eq!(word(&reply, 0), 0);
    }
    #[test]
    fn import_seventh_pipe_and_find_role_have_exact_startup_frame() {
        let mut plan = Plan {
            identity: id(9, 48),
            shell: 1,
            parent: 13,
            generation: 99,
            bindings: [Binding::default(); 16],
            sources: [Source::default(); SOURCE_COUNT],
            history: [64; 7],
        };
        for i in 3..SOURCE_COUNT {
            plan.bindings[i - 3] = Binding {
                kind: 2,
                selector: i as u8,
                cloexec: 0,
            };
            plan.sources[i] = Source {
                reference: 0x79000000
                    | (((i - 3) / 2) as u32) << 16
                    | 64 << 8
                    | (((i - 3) % 2 + 1) as u32),
                selector: i as u32,
                rights: if i % 2 == 1 { 1 } else { 2 },
                bound: 16,
            };
        }
        let expected = frames::Expected {
            identity: plan.identity,
            parent: 13,
            generation: 99,
            role: Role::Find,
        };
        let mut raw = [0; frames::STARTUP];
        frames::encode(&plan, Role::Find, &mut raw).unwrap();
        assert_eq!(&raw[..8], b"AEFDB012");
        assert_eq!(
            frames::snapshot(&raw, expected).unwrap().sources[16],
            plan.sources[16]
        );
        assert_eq!(
            u32::from_le_bytes(
                raw[fd_startup::FACTORY_OFFSET..fd_startup::FACTORY_OFFSET + 4]
                    .try_into()
                    .unwrap()
            ),
            0
        );
        let mut forged = raw;
        forged[fd_startup::FACTORY_OFFSET..fd_startup::FACTORY_OFFSET + 4]
            .copy_from_slice(&0x76050001u32.to_le_bytes());
        assert!(frames::snapshot(&forged, expected).is_err());
        assert!(
            frames::snapshot(
                &raw,
                frames::Expected {
                    role: Role::Tool,
                    ..expected
                }
            )
            .is_err()
        );
        assert!(frames::snapshot(&raw[..408], expected).is_err());
        raw[fd_startup::HISTORY_OFFSET..fd_startup::HISTORY_OFFSET + 4]
            .copy_from_slice(&65u32.to_le_bytes());
        assert!(frames::snapshot(&raw, expected).is_err());
    }
}
