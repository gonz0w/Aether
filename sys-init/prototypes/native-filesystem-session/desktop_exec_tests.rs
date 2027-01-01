// SPDX-License-Identifier: BSD-2-Clause
extern crate std;
use super::*;
use abi29_dispatch_core::startup::Identity;
use fd_startup::ForkStreams;
use fork_streams::{Outcome, SessionPipe};
fn request(op: u32, source: Source, payload: &[u8]) -> [u8; 32] {
    let mut raw = [0; 32];
    for (at, word) in [
        (0, op),
        (4, source.reference),
        (8, source.selector),
        (12, payload.len() as u32),
    ] {
        raw[at..at + 4].copy_from_slice(&word.to_le_bytes());
    }
    if op == 2 {
        raw[16..16 + payload.len()].copy_from_slice(payload);
    }
    raw
}
fn reply(state: &mut State, caller: Caller, raw: [u8; 32]) -> [u8; 32] {
    let Outcome::Reply(raw) = state.request(caller, &raw, |_, _| panic!("no console")) else {
        panic!(
            "unexpected pending: caller={caller:?}, op={:?}, selector={:?}",
            &raw[..4],
            &raw[8..12]
        )
    };
    raw
}
fn status(raw: [u8; 32]) -> i32 {
    i32::from_le_bytes(raw[..4].try_into().unwrap())
}
fn fixture() -> (State, Plan, Plan) { fixture_at(1) }
fn fixture_at(epoch: u32) -> (State, Plan, Plan) {
    let mut state = State::new([None; 3], [SessionPipe::new(), SessionPipe::new()]).unwrap();
    let mut parent = Plan {
        identity: Identity::admitted(1, epoch, 0xb0000002 | (u64::from(epoch) << 8)).unwrap(),
        shell: epoch,
        parent: 7,
        generation: 1,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); 7],
        history: [0; 2],
    };
    for _ in 0..2 {
        let raw = reply(
            &mut state,
            Caller::Parent,
            request(
                82,
                Source {
                    reference: 0x76050001,
                    selector: 1,
                    ..Source::default()
                },
                &[],
            ),
        );
        assert_eq!(status(raw), 0);
        let word = |at| u32::from_le_bytes(raw[at..at + 4].try_into().unwrap());
        let first = word(16) as usize;
        parent.history[(first - 3) / 2] = word(4);
        for end in 0..2 {
            let s = first + end;
            parent.bindings[s] = Binding {
                kind: 2,
                selector: s as u8,
                cloexec: 0,
            };
            parent.sources[s] = Source {
                reference: word(8 + end * 4),
                selector: s as u32,
                rights: if end == 0 { 1 } else { 2 },
                bound: 16,
            };
        }
    }
    state.stage_child(epoch * 7 + 3, &parent).unwrap();
    state.child_ready(epoch * 7 + 3).unwrap();
    let mut child = Plan {
        identity: Identity::admitted(2, epoch, 0xb0000003 | (u64::from(epoch) << 8)).unwrap(),
        shell: epoch,
        parent: epoch * 7 + 2,
        generation: 1,
        bindings: parent.bindings,
        sources: parent.sources,
        history: parent.history,
    };
    child.bindings[3].cloexec = 1;
    child.bindings[6].cloexec = 1;
    (state, parent, child)
}
fn run(state: &mut State, parent: &Plan, child: &mut Plan, result: i64) -> Result<(), Error> {
    let process = child.identity.handle;
    execute(
        state,
        parent,
        child,
        4,
        5,
        17,
        &mut [0; 512],
        &mut [0; fd_startup::BYTES],
        |_| Ok(()),
        |op, args| {
            assert_eq!(args[0], 0xa001);
            assert_eq!(args[1], process);
            match op {
                EXEC_OP => {
                    assert_eq!(args[2], MODULE_CACHE);
                    assert_eq!(args[3], 17);
                    assert_ne!(args[4], 0);
                    assert_eq!(args[5], 0);
                    (result, 0, 0)
                }
                0x23008 => {
                    assert_eq!(&args[2..], &[0; 4]);
                    (17, MODULE_CACHE, 1)
                }
                0x23009 => {
                    assert_eq!(&args[2..], &[17, 0, 0, 0]);
                    (0, 0, 0)
                }
                _ => panic!("unexpected trap"),
            }
        },
    )
}
#[test]
fn confirmed_exec_keeps_two_directions_retires_leaf_and_delivers_eof() {
    let (mut state, parent, mut child) = fixture();
    let (write, read) = (child.sources[4], child.sources[5]);
    assert_eq!(run(&mut state, &parent, &mut child, 0), Ok(()));
    assert_eq!(child.bindings.iter().filter(|b| b.kind != 0).count(), 2);
    let mut startup = [0; fd_startup::BYTES];
    fd_startup::encode(&child, &mut startup).unwrap();
    assert_eq!(
        &startup[fd_startup::FACTORY_OFFSET..fd_startup::FACTORY_OFFSET + 4],
        &[0; 4]
    );
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Child(1),
            request(82, Source::default(), &[])
        )),
        -13
    );
    assert_eq!(state.stage_from(Caller::Child(1), 11, &child), Err(-13));
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Child(1),
            request(2, write, b"module")
        )),
        6
    );
    let raw = reply(
        &mut state,
        Caller::Parent,
        request(1, parent.sources[3], &[0; 6]),
    );
    assert_eq!(&raw[16..22], b"module");
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Parent,
            request(2, parent.sources[6], b"manager")
        )),
        7
    );
    let raw = reply(&mut state, Caller::Child(1), request(1, read, &[0; 7]));
    assert_eq!(&raw[16..23], b"manager");
    // The child cannot retain the manager's writer; closing the sole parent
    // writer therefore exposes EOF on the child's reader.
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Parent,
            request(3, parent.sources[6], &[])
        )),
        0
    );
    assert_eq!(
        status(reply(&mut state, Caller::Child(1), request(1, read, &[0]))),
        0
    );
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Child(1),
            request(2, parent.sources[6], b"x")
        )),
        -13
    );
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Parent,
            request(3, parent.sources[4], &[])
        )),
        0
    );
    state.confirmed_terminal(Caller::Child(1)).unwrap();
    state.release_reclaimed(10).unwrap();
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Parent,
            request(1, parent.sources[3], &[0])
        )),
        0
    );
}
#[test]
fn failed_and_unknown_exec_preserve_plan_holders_and_factory() {
    for result in [-8, 1] {
        let (mut state, parent, mut child) = fixture();
        let bindings = child.bindings;
        assert_eq!(
            run(&mut state, &parent, &mut child, result),
            Err(if result < 0 {
                Error::Denied(result)
            } else {
                Error::Contain(result)
            })
        );
        assert_eq!(child.bindings, bindings);
        state.validate_context(Caller::Child(1), &child).unwrap();
        // Factory still permits a child copy after known refusal; unknown
        // positive outcome is checked only as a model, no retry is authorized.
        state.stage_from(Caller::Child(1), 11, &child).unwrap();
        state.cancel_stage(11).unwrap();
    }
}
#[test]
fn bad_directions_cloexec_stale_alias_and_extra_rights_deny_before_exec() {
    for case in 0..8 {
        let (mut state, parent, mut child) = fixture();
        let (mut write, mut read) = (4, 5);
        match case {
            0 => child.bindings[4].cloexec = 1,
            1 => {
                write = 5;
                read = 4;
            }
            2 => {
                read = 3;
                child.bindings[3].cloexec = 0;
                child.bindings[5].cloexec = 1;
            }
            3 => child.history[0] = 2,
            4 => child.bindings[6].cloexec = 0,
            5 => child.identity.epoch = 2,
            6 => child.bindings[12] = child.bindings[4],
            _ => child.sources[4].rights = 1,
        }
        let before = child.bindings;
        let mut arguments = [0xa5; 512];
        let mut startup = [0xa5; fd_startup::BYTES];
        assert!(
            execute(
                &mut state,
                &parent,
                &mut child,
                write,
                read,
                17,
                &mut arguments,
                &mut startup,
                |_| Ok(()),
                |_, _| panic!("denied exec called")
            )
            .is_err()
        );
        assert_eq!(child.bindings, before);
        assert_eq!(arguments, [0xa5; 512]);
        assert_eq!(startup, [0xa5; fd_startup::BYTES]);
    }
}
#[test]
fn host_exports_actual_validated_launch_records() {
    let (state, _parent, child) = fixture();
    let mut module = [0; 512];
    let mut startup = [0; fd_startup::BYTES];
    prepare(&state, &child, 4, 5, &mut module, &mut startup).unwrap();
    let mut manager = [0; 512];
    manager_arguments(&mut manager);
    // Exercise decimal two-digit descriptors independently of pipe selectors.
    let mut shifted = [0; 512];
    module_arguments(15, 10, &mut shifted).unwrap();
    assert!(shifted.windows(6).any(|s| s == b"15\x0010\x00"));
    if let Some(path) = std::env::var_os("DESKTOP_RECORD_DIR") {
        let path = std::path::PathBuf::from(path);
        std::fs::write(path.join("module-arguments.bin"), module).unwrap();
        std::fs::write(path.join("manager-arguments.bin"), manager).unwrap();
        std::fs::write(path.join("module-startup.bin"), startup).unwrap();
    }
}

#[test]
#[cfg(native_desktop_visible)]
fn visible_manager_record_matches_the_closed_selection() {
    let input = include_bytes!(env!("AETHER_VISIBLE_ARGV"));
    let argv: std::vec::Vec<_> = input.split(|byte| *byte == b'\n')
        .filter(|arg| !arg.is_empty()).collect();
    assert!(matches!(argv.len(), 7 | 9));
    let mut record = [0xa5; ARGUMENT_BYTES];
    manager_arguments(&mut record);
    assert_eq!(record[0] as usize, argv.len());
    assert_eq!(record[2], 3);
    for (i, arg) in argv.iter().enumerate() {
        let offset = u16::from_le_bytes([record[16 + i * 2], record[17 + i * 2]]) as usize;
        assert_eq!(&record[128 + offset..128 + offset + arg.len()], *arg);
        assert_eq!(record[128 + offset + arg.len()], 0);
    }
    if argv.len() == 9 {
        assert_eq!(argv[7], b"-c");
        assert_eq!(argv[8], b"Read /usr/local/share/fvwm3/aether-decorations.fvwm");
    }
}

#[test]
fn descriptor_indices_are_independent_of_source_selectors() {
    let (mut state, parent, mut child) = fixture();
    child.bindings[12] = child.bindings[4];
    child.bindings[15] = child.bindings[5];
    child.bindings[4] = Binding::default();
    child.bindings[5] = Binding::default();
    let mut arguments = [0; 512];
    let mut startup = [0; fd_startup::BYTES];
    execute(
        &mut state,
        &parent,
        &mut child,
        12,
        15,
        17,
        &mut arguments,
        &mut startup,
        |_| Ok(()),
        |op, _| match op {
            EXEC_OP | 0x23009 => (0, 0, 0),
            0x23008 => (17, MODULE_CACHE, 1),
            _ => panic!("unexpected trap"),
        },
    )
    .unwrap();
    assert!(arguments.windows(6).any(|s| s == b"12\x0015\x00"));
    assert_eq!(&startup[112 + 12 * 4..112 + 12 * 4 + 4], &[2, 4, 0, 0]);
    assert_eq!(&startup[112 + 15 * 4..112 + 15 * 4 + 4], &[2, 5, 0, 0]);
}
#[test]
fn false_parent_identity_or_closed_parent_endpoint_denies_before_exec() {
    for case in 0..2 {
        let (mut state, mut parent, mut child) = fixture();
        if case == 0 {
            parent.identity.handle ^= 256;
        } else {
            assert_eq!(
                status(reply(
                    &mut state,
                    Caller::Parent,
                    request(3, parent.sources[3], &[])
                )),
                0
            );
        }
        assert!(
            execute(
                &mut state,
                &parent,
                &mut child,
                4,
                5,
                17,
                &mut [0; 512],
                &mut [0; fd_startup::BYTES],
                |_| Ok(()),
                |_, _| panic!("invalid parent exec")
            )
            .is_err()
        );
    }
}

#[test]
fn typed_manager_launch_has_exact_arguments_and_no_retry() {
    for result in [0xb0000102i64, -12, 1] {
        let mut arguments = [0; 512];
        let pointer = arguments.as_ptr() as u64;
        let mut calls = 0;
        let outcome = launch_manager(&mut arguments, 0xd001, 0xd102, |op, args| {
            calls += 1;
            assert_eq!(op, 0x23002);
            assert_eq!(args, [0xa001, 0xc001, 1, pointer, 0xd001, 0xd102]);
            (result, 0, 0)
        });
        assert_eq!(calls, 1);
        assert_eq!(
            outcome,
            if result < 0 {
                Err(Error::Denied(result))
            } else if result == 0xb0000102 {
                Ok(result as u64)
            } else {
                Err(Error::Contain(result))
            }
        );
    }
    assert_eq!(
        launch_manager(&mut [0; 512], 1, 1, |_, _| panic!("bad endpoints")),
        Err(Error::Denied(-22))
    );
}
#[test]
fn typed_exec_receipt_and_publication_are_ordered_and_never_retried() {
    for case in 0..8 {
        let (mut state, mut parent, mut child) = fixture();
        // Mirror the real manager closing the child's ends after copying. The
        // child still holds the full inherited Plan until its successful exec.
        for selector in [4, 5] {
            assert_eq!(
                status(reply(
                    &mut state,
                    Caller::Parent,
                    request(3, parent.sources[selector], &[])
                )),
                0
            );
            parent.sources[selector] = Source::default();
            parent.bindings[selector] = Binding::default();
        }
        // The child may already have closed the manager's ends. Match the
        // opposite parent sources from endpoint identity, not child leftovers.
        for selector in [3, 6] {
            assert_eq!(
                status(reply(
                    &mut state,
                    Caller::Child(1),
                    request(3, child.sources[selector], &[])
                )),
                0
            );
            child.sources[selector] = Source::default();
            child.bindings[selector] = Binding::default();
        }
        let before = child.bindings;
        let mut events = std::vec::Vec::new();
        let mut args = [0; 512];
        let pointer = args.as_ptr() as u64;
        let mut startup = [0; fd_startup::BYTES];
        let outcome = execute(
            &mut state,
            &parent,
            &mut child,
            4,
            5,
            17,
            &mut args,
            &mut startup,
            |_| Ok(()),
            |op, raw| {
                events.push(op);
                match op {
                    EXEC_OP => {
                        assert_eq!(raw, [0xa001, 0xb0000103, 0xc002, 17, pointer, 0]);
                        (
                            if case == 1 {
                                -12
                            } else if case == 2 {
                                1
                            } else {
                                0
                            },
                            0,
                            0,
                        )
                    }
                    0x23008 => {
                        assert_eq!(raw, [0xa001, 0xb0000103, 0, 0, 0, 0]);
                        match case {
                            3 => (18, 0xc002, 1),
                            4 => (17, 0xc001, 1),
                            5 => (17, 0xc002, 0),
                            6 => (-9, 0, 0),
                            _ => (17, 0xc002, 1),
                        }
                    }
                    0x23009 => {
                        assert_eq!(raw, [0xa001, 0xb0000103, 17, 0, 0, 0]);
                        (if case == 7 { -5 } else { 0 }, 0, 0)
                    }
                    _ => panic!("unexpected trap"),
                }
            },
        );
        if case == 0 || case == 7 {
            assert_eq!(events, [EXEC_OP, 0x23008, 0x23009]);
            assert_eq!(child.bindings.iter().filter(|b| b.kind != 0).count(), 2);
            assert_eq!(
                status(reply(
                    &mut state,
                    Caller::Child(1),
                    request(82, Source::default(), &[])
                )),
                -13
            );
            assert_eq!(
                outcome,
                if case == 0 {
                    Ok(())
                } else {
                    Err(Error::Contain(-5))
                }
            );
            let mut actual = [0; fd_startup::BYTES];
            fd_startup::encode(&child, &mut actual).unwrap();
            assert_eq!(actual, startup);
        } else {
            assert!(outcome.is_err());
            assert_eq!(child.bindings, before);
            assert_eq!(
                events,
                if case <= 2 {
                    std::vec![EXEC_OP]
                } else {
                    std::vec![EXEC_OP, 0x23008]
                }
            );
            state.validate_context(Caller::Child(1), &child).unwrap();
            // Every rejected or uncertain receipt leaves inherited factory and
            // holders untouched; model observation only, not an exec retry.
            state.stage_from(Caller::Child(1), 11, &child).unwrap();
            state.cancel_stage(11).unwrap();
        }
    }
}

#[test]
fn startup_queue_is_mandatory_before_publish_and_failure_contains() {
    for fail_queue in [false, true] {
        let (mut state, parent, mut child) = fixture();
        let events = std::cell::RefCell::new(std::vec::Vec::new());
        let result = execute(
            &mut state,
            &parent,
            &mut child,
            4,
            5,
            17,
            &mut [0; 512],
            &mut [0; fd_startup::BYTES],
            |record| {
                assert_eq!(*events.borrow(), [EXEC_OP, 0x23008]);
                assert_eq!(
                    &record[fd_startup::FACTORY_OFFSET..fd_startup::FACTORY_OFFSET + 4],
                    &[0; 4]
                );
                assert_eq!(&record[112 + 3 * 4..112 + 3 * 4 + 4], &[0; 4]);
                events.borrow_mut().push(0xff);
                if fail_queue { Err(-28) } else { Ok(()) }
            },
            |op, _| {
                if op == 0x23009 {
                    assert_eq!(*events.borrow(), [EXEC_OP, 0x23008, 0xff]);
                }
                events.borrow_mut().push(op);
                if op == 0x23008 {
                    (17, MODULE_CACHE, 1)
                } else {
                    (0, 0, 0)
                }
            },
        );
        assert_eq!(
            result,
            if fail_queue {
                Err(Error::Contain(-28))
            } else {
                Ok(())
            }
        );
        assert_eq!(child.bindings.iter().filter(|b| b.kind != 0).count(), 2);
        assert_eq!(
            status(reply(
                &mut state,
                Caller::Child(1),
                request(82, Source::default(), &[])
            )),
            -13
        );
        assert_eq!(
            *events.borrow(),
            if fail_queue {
                std::vec![EXEC_OP, 0x23008, 0xff]
            } else {
                std::vec![EXEC_OP, 0x23008, 0xff, 0x23009]
            }
        );
    }
}

#[test]
fn fvwm_creation_order_and_parent_cloexec_keep_valid_opposite_ends() {
    let (mut state, mut parent, mut child) = fixture();
    // fvwm_to_app first: child reads3; app_to_fvwm second: child writes6.
    for fd in 3..=6 {
        parent.bindings[fd].cloexec = 1;
        child.bindings[fd].cloexec = if fd == 3 || fd == 6 { 0 } else { 1 };
    }
    for selector in [3, 6] {
        assert_eq!(
            status(reply(
                &mut state,
                Caller::Parent,
                request(3, parent.sources[selector], &[])
            )),
            0
        );
        parent.sources[selector] = Source::default();
        parent.bindings[selector] = Binding::default();
    }
    execute(
        &mut state,
        &parent,
        &mut child,
        6,
        3,
        17,
        &mut [0; 512],
        &mut [0; fd_startup::BYTES],
        |_| Ok(()),
        |op, _| {
            if op == 0x23008 {
                (17, MODULE_CACHE, 1)
            } else {
                (0, 0, 0)
            }
        },
    )
    .unwrap();
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Child(1),
            request(2, child.sources[6], b"x")
        )),
        1
    );
    assert_eq!(
        reply(
            &mut state,
            Caller::Parent,
            request(1, parent.sources[5], &[0])
        )[16],
        b'x'
    );
    assert_eq!(
        status(reply(
            &mut state,
            Caller::Parent,
            request(2, parent.sources[4], b"y")
        )),
        1
    );
    assert_eq!(
        reply(
            &mut state,
            Caller::Child(1),
            request(1, child.sources[3], &[0])
        )[16],
        b'y'
    );
}

#[test]
fn selected_module_image_requires_its_exact_pending_receipt() {
    for wrong in [false, true] {
        let (mut streams, parent, mut child) = fixture();
        let image = 0xc1000001;
        let mut calls = std::vec::Vec::new();
        let result = execute_image_context(
            image,
            &mut streams,
            &parent,
            &mut child,
            4,
            5,
            17,
            None,
            &mut [0; 512],
            &mut [0; 304],
            |_| Ok(()),
            |operation| match operation {
                Operation::Exec { .. } => {
                    calls.push(1);
                    (0, 0, 0)
                }
                Operation::Receipt(_) => {
                    calls.push(2);
                    (17, if wrong { MODULE_CACHE } else { image }, 1)
                }
                Operation::Publish { .. } => {
                    calls.push(3);
                    (0, 0, 0)
                }
            },
        );
        if wrong {
            assert_eq!(result, Err(Error::Contain(-5)));
            assert_eq!(calls, [1, 2]);
        } else {
            assert_eq!(result, Ok(()));
            assert_eq!(calls, [1, 2, 3]);
        }
    }
}

#[cfg(native_desktop_visible)]
#[test]
fn terminal_second_session_exec_binds_the_new_manager_and_child() {
    let (mut state, mut parent, mut child) = fixture_at(2);
    let mut startup = [0; fd_startup::BYTES];
    prepare(&state, &child, 4, 5, &mut [0; ARGUMENT_BYTES], &mut startup).unwrap();
    assert_eq!(u32::from_le_bytes(startup[36..40].try_into().unwrap()), 2);
    assert_eq!(u32::from_le_bytes(startup[40..44].try_into().unwrap()), 16);
    assert_eq!(u32::from_le_bytes(startup[44..48].try_into().unwrap()), 2);
    let current = parent.identity;
    parent.identity = Identity::admitted(1, 1, 0xb0000102).unwrap();
    assert!(run(&mut state, &parent, &mut child, 0).is_err());
    parent.identity = current;
    run(&mut state, &parent, &mut child, 0).unwrap();
    assert_eq!(child.identity.handle, 0xb0000203);
    assert_eq!(child.identity.pid, 17);
}

#[cfg(native_desktop_visible)]
#[test]
fn terminal_startup_matches_the_installed_frontend_contract() {
    for (slot, handle, generation) in [(5, 0xb0000106, 1), (7, 0xb0000108, 37), (5, 0xb0000206, 38), (7, 0xb0000208, 39)] {
        let mut raw = [0xa5; 304];
        terminal_startup(slot, handle, generation, &mut raw).unwrap();
        let mut expected = [0; 304];
        expected[..24].copy_from_slice(b"AEFDB001\x01\x00\x00\x00\x30\x01\x00\x00AEFSH001");
        let epoch = ((handle >> 8) & 0xffff) as u8;
        expected[24..48].copy_from_slice(&[
            29, 0, 0, 0, 7, 0, 0, 0, slot as u8, 0, 0, 0,
            epoch, 0, 0, 0, epoch * 7 + 2, 0, 0, 0, epoch, 0, 0, 0,
        ]);
        expected[48..56].copy_from_slice(b"AEFDT001");
        expected[56..64].copy_from_slice(&generation.to_le_bytes());
        expected[64] = 16;
        assert_eq!(raw, expected);
    }
    for (slot, handle, generation, error) in [
        (0, 0xb0000101, 1, -13),
        (1, 0xb0000102, 1, -13),
        (6, 0xb0000107, 1, -13),
        (8, 0xb0000109, 1, -13),
        (5, 0xb0000306, 1, -9),
        (7, 0xb0000106, 1, -9),
        (5, 0xb0000106, 0, -22),
    ] {
        let mut raw = [0xa5; 304];
        assert_eq!(terminal_startup(slot, handle, generation, &mut raw), Err(error));
        assert_eq!(raw, [0; 304]);
    }
}

#[cfg(native_desktop_visible)]
#[test]
fn terminal_launch_uses_one_literal_name_and_the_display_environment() {
    for (slot, strings, env_offset) in [
        (5, &b"aether-terminal\0DISPLAY=:0\0"[..], 16u8),
        (7, &b"aether-terminal-2\0DISPLAY=:0\0"[..], 18u8),
    ] {
        let mut raw = [0xa5; 512];
        terminal_arguments(slot, &mut raw).unwrap();
        let mut expected = [0; 512];
        expected[0] = 1;
        expected[2] = 1;
        expected[4] = strings.len() as u8;
        expected[6] = 1;
        expected[56] = env_offset;
        expected[128..128 + strings.len()].copy_from_slice(strings);
        assert_eq!(raw, expected);
    }
    for slot in [0, 1, 4, 6, 8, u32::MAX] {
        let mut raw = [0xa5; 512];
        assert_eq!(terminal_arguments(slot, &mut raw), Err(-13));
        assert_eq!(raw, [0; 512]);
    }
}

#[test]
fn command_client_query_preserves_the_full_argument() {
    let query = br#"{"version":1,"id":"one","method":"query","resource":"files"}"#;
    let mut record = [0; ARGUMENT_BYTES];
    command_arguments(&mut record);
    let at = 128 + usize::from(u16::from_le_bytes([record[24], record[25]]));
    assert_eq!(&record[at..at + 60], query);
    assert_eq!(record[at + 60], 0);
    if let Some(path) = std::env::var_os("FVWM_COMMAND_RECORD") {
        use std::io::Write;
        std::fs::File::create_new(path)
            .unwrap()
            .write_all(&record)
            .unwrap();
    }
}

#[cfg(native_desktop_stock)]
#[test]
fn stock_exec_requires_the_exact_panel_command() {
    let mut raw = [0; 304];
    raw[..11].copy_from_slice(b"FvwmDesktop");
    raw[32] = 4;
    for (i, value) in b"4300".iter().enumerate() {
        raw[48 + i * 32] = *value;
    }
    assert_eq!(super::request(&raw), Ok((4, 3, &b"0"[..], &b"0"[..])));
    let mut arguments = [0; ARGUMENT_BYTES];
    module_arguments(4, 3, &mut arguments).unwrap();
    assert!(
        arguments[128..].starts_with(b"/usr/local/libexec/fvwm3/1.1.6/FvwmDesktop\x004\x003\0")
    );
    raw[31] = 1;
    assert_eq!(super::request(&raw), Err(-13));
    for name in [
        b"FvwmMFL".as_slice(),
        b"fvwm-desktop-worker",
        b"FvwmDesktopX",
    ] {
        raw[..32].fill(0);
        raw[..name.len()].copy_from_slice(name);
        assert_eq!(super::request(&raw), Err(-13));
    }
}
