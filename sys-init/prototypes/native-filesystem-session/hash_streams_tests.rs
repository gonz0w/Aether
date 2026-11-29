// SPDX-License-Identifier: BSD-2-Clause
//! Actual shared stream cores under the closed hash selection.
use abi29_dispatch_core::startup::Identity;
use fd_startup::{Binding, ForkStreams, Plan, Source};
use fork_streams::{Caller, Outcome, SessionPipe, State};
fn word(raw: &[u8; 32], at: usize) -> i32 {
    i32::from_le_bytes(raw[at..at + 4].try_into().unwrap())
}
fn request(op: u32, reference: u32, selector: u32, n: u32) -> [u8; 32] {
    let mut f = [0; 32];
    for (at, v) in [(0, op), (4, reference), (8, selector), (12, n)] {
        f[at..at + 4].copy_from_slice(&v.to_le_bytes());
    }
    f
}
fn root_plan() -> Plan {
    Plan {
        identity: Identity::admitted(1, 1, 0xb0000102).unwrap(),
        shell: 1,
        parent: 7,
        generation: 1,
        bindings: [Binding::default(); 16],
        sources: [Source::default(); 7],
        history: [0; 2],
    }
}
fn factory(state: &mut State, caller: Caller) -> [u8; 32] {
    let Outcome::Reply(raw) = state.request(caller, &request(82, 0x76050001, 1, 0), |_, _| {
        panic!("not serial")
    }) else {
        panic!("factory pending")
    };
    raw
}
#[test]
fn admitted_shell_descendant_can_create_its_own_pipe() {
    let mut state = State::new([None; 3], [SessionPipe::new(), SessionPipe::new()]).unwrap();
    state.stage_child(10, &root_plan()).unwrap();
    state.child_ready(10).unwrap();
    assert_eq!(word(&factory(&mut state, Caller::Child(1)), 0), 0);
}
#[test]
fn nested_parent_owns_pipe_inheritance_backpressure_eof_and_tool_retirement() {
    let mut state = State::new([None; 3], [SessionPipe::new(), SessionPipe::new()]).unwrap();
    state.stage_child(10, &root_plan()).unwrap();
    assert_eq!(word(&factory(&mut state, Caller::Child(1)), 0), -13);
    state.child_ready(10).unwrap();
    let created = factory(&mut state, Caller::Child(1));
    assert_eq!(word(&created, 0), 0);
    let reader = word(&created, 8) as u32;
    let writer = word(&created, 12) as u32;
    let mut plan = root_plan();
    plan.identity = Identity::admitted(2, 1, 0xb0000103).unwrap();
    plan.parent = 9;
    plan.history = [1, 0];
    for (fd, reference, rights) in [(3, reader, 1), (4, writer, 2)] {
        plan.bindings[fd] = Binding {
            kind: 2,
            selector: fd as u8,
            cloexec: if fd == 4 { 1 } else { 0 },
        };
        plan.sources[fd] = Source {
            reference,
            selector: fd as u32,
            rights,
            bound: 16,
        };
    }
    state.stage_from(Caller::Child(1), 11, &plan).unwrap();
    state.child_ready(11).unwrap();
    let tool = Caller::Participant {
        slot: 2,
        generation: 1,
    };
    state.commit_exec(tool, &mut plan).unwrap();
    state.retire_factory(tool).unwrap();
    assert_eq!(word(&factory(&mut state, tool), 0), -13);
    let mut write = request(2, writer, 4, 16);
    write[16..].fill(b'x');
    for _ in 0..16 {
        assert!(
            matches!(state.request(Caller::Child(1),&write,|_,_|panic!("not serial")),Outcome::Reply(raw) if word(&raw,0)==16)
        );
    }
    assert_eq!(
        state.request(Caller::Child(1), &write, |_, _| panic!("not serial")),
        Outcome::Pending
    );
    assert!(
        matches!(state.request(Caller::Parent,&write,|_,_|panic!("not serial")),Outcome::Reply(raw) if word(&raw,0)==-13)
    );
    assert!(
        matches!(state.request(Caller::Child(1),&request(3,writer,4,0),|_,_|panic!("not serial")),Outcome::Reply(raw) if word(&raw,0)==0)
    );
    for _ in 0..16 {
        assert!(
            matches!(state.request(tool,&request(1,reader,3,16),|_,_|panic!("not serial")),Outcome::Reply(raw) if word(&raw,0)==16 && raw[16..]==[b'x';16])
        );
    }
    assert!(
        matches!(state.request(tool,&request(1,reader,3,16),|_,_|panic!("not serial")),Outcome::Reply(raw) if word(&raw,0)==0)
    );
    state.confirmed_terminal(tool).unwrap();
    assert_eq!(state.stage_from(Caller::Child(1), 18, &plan), Err(-16));
    state.release_reclaimed(11).unwrap();
    assert_eq!(
        word(
            &factory(
                &mut state,
                Caller::Participant {
                    slot: 2,
                    generation: 2
                }
            ),
            0
        ),
        -13
    );
}
#[test]
fn tool_commit_preserves_live_terminal_aliases_and_retires_only_cloexec() {
    let mut plan = root_plan();
    for selector in 1..=2 {
        plan.sources[selector] = Source {
            reference: 0x7a000001 | ((selector as u32) << 16),
            selector: selector as u32,
            rights: 2,
            bound: 16,
        };
        plan.bindings[selector] = Binding {
            kind: 4,
            selector: selector as u8,
            cloexec: if selector == 2 { 1 } else { 0 },
        };
    }
    let mut state = State::new(
        [None, Some(plan.sources[1]), Some(plan.sources[2])],
        [SessionPipe::new(), SessionPipe::new()],
    )
    .unwrap();
    state.stage_child(10, &plan).unwrap();
    state.child_ready(10).unwrap();
    state.commit_exec(Caller::Child(1), &mut plan).unwrap();
    state.retire_factory(Caller::Child(1)).unwrap();
    assert_eq!(plan.bindings[1].kind, 4);
    assert_eq!(plan.bindings[2], Binding::default());
    assert_ne!(plan.sources[1], Source::default());
    assert_eq!(plan.sources[2], Source::default());
    let mut write = request(2, 0x7a010001, 1, 1);
    write[16] = b'x';
    assert!(
        matches!(state.request(Caller::Child(1),&write,|selector,bytes|{assert!(selector);assert_eq!(bytes,b"x");1}),Outcome::Reply(raw) if word(&raw,0)==1)
    );
    assert!(
        matches!(state.request(Caller::Child(1),&request(2,0x7a020001,2,0),|_,_|panic!("retired")),Outcome::Reply(raw) if word(&raw,0)==-13)
    );
    assert!(
        matches!(state.request(Caller::Parent,&request(2,0x7a020001,2,0),|_,_|0),Outcome::Reply(raw) if word(&raw,0)==0)
    );
}

fn copied_plan(plan: &Plan) -> Plan {
    Plan {
        identity: plan.identity,
        shell: plan.shell,
        parent: plan.parent,
        generation: plan.generation,
        bindings: plan.bindings,
        sources: plan.sources,
        history: plan.history,
    }
}
fn close(state: &mut State, caller: Caller, source: Source) {
    assert!(matches!(
        state.request(caller, &request(3, source.reference, source.selector, 0), |_, _| panic!("not serial")),
        Outcome::Reply(raw) if word(&raw, 0) == 0
    ));
}
fn add_pipe(plan: &mut Plan, raw: &[u8; 32]) {
    let first = word(raw, 16) as usize;
    let object = (first - 3) / 2;
    plan.history[object] = word(raw, 4) as u32;
    for end in 0..2 {
        let selector = first + end;
        plan.bindings[selector] = Binding {
            kind: 2,
            selector: selector as u8,
            cloexec: 0,
        };
        plan.sources[selector] = Source {
            reference: word(raw, 8 + 4 * end) as u32,
            selector: selector as u32,
            rights: if end == 0 { 1 } else { 2 },
            bound: 16,
        };
    }
}
fn remove_pipe(plan: &mut Plan, selector: usize) {
    plan.bindings[selector] = Binding::default();
    plan.sources[selector] = Source::default();
}
#[test]
fn nested_creation_history_does_not_invent_parent_observations() {
    let mut state = State::new([None; 3], [SessionPipe::new(), SessionPipe::new()]).unwrap();
    let mut root = root_plan();
    add_pipe(&mut root, &factory(&mut state, Caller::Parent));
    state.stage_child(10, &root).unwrap();
    state.child_ready(10).unwrap();
    let shell = Caller::Child(1);
    let mut inner = copied_plan(&root);
    inner.identity = Identity::admitted(2, 1, 0xb0000103).unwrap();
    inner.parent = 9;
    close(&mut state, Caller::Parent, root.sources[4]);
    remove_pipe(&mut root, 4);
    close(&mut state, shell, inner.sources[3]);
    remove_pipe(&mut inner, 3);
    let created = factory(&mut state, shell);
    assert_eq!(word(&created, 16), 5);
    add_pipe(&mut inner, &created);
    state.stage_from(shell, 11, &inner).unwrap();
    state.child_ready(11).unwrap();
    let tool = Caller::Participant {
        slot: 2,
        generation: 1,
    };
    state.confirmed_terminal(tool).unwrap();
    state.release_reclaimed(11).unwrap();
    state.confirmed_terminal(shell).unwrap();
    state.release_reclaimed(10).unwrap();
    close(&mut state, Caller::Parent, root.sources[3]);
    remove_pipe(&mut root, 3);
    state.retire_idle([false; 4]);
    assert_eq!(root.history, [1, 0]);
    assert_eq!(state.validate_context(Caller::Parent, &root), Ok(()));

    add_pipe(&mut root, &factory(&mut state, Caller::Parent));
    assert_eq!(root.history, [2, 0]);
    // Neither a global observation nor a forged live reference may replace
    // the exact state this participant actually received.
    for bad in [1, 9] {
        let mut forged = copied_plan(&root);
        forged.history[1] = bad;
        assert_eq!(state.validate_context(Caller::Parent, &forged), Err(-9));
    }
    for bad in [1, 3] {
        let mut forged = copied_plan(&root);
        forged.sources[3].reference = 0x79000001 | bad << 8;
        assert_eq!(state.validate_context(Caller::Parent, &forged), Err(-9));
    }
    assert_eq!(state.validate_context(shell, &inner), Err(-13));
    assert_eq!(state.stage_child(17, &root), Ok(()));
    state.cancel_stage(17).unwrap();
    assert_eq!(state.validate_context(Caller::Parent, &root), Ok(()));
    assert_eq!(state.stage_child(17, &root), Ok(()));
    state.child_ready(17).unwrap();
    let next = Caller::Child(2);
    assert_eq!(state.validate_context(next, &root), Ok(()));
    let mut executable = copied_plan(&root);
    state.commit_exec(next, &mut executable).unwrap();
    state.retire_factory(next).unwrap();
    assert_eq!(state.validate_context(next, &executable), Ok(()));
    state.confirmed_terminal(next).unwrap();
    state.release_reclaimed(17).unwrap();
    assert_eq!(state.validate_context(next, &executable), Err(-13));
    // A cancelled copy can reuse its unused epoch. A completed lifetime cannot.
    assert_eq!(state.stage_child(17, &root), Err(-13));
    assert_eq!(state.stage_child(24, &root), Ok(()));
    state.cancel_stage(24).unwrap();
}

#[test]
fn failed_create_preserves_history_and_global_nine_creation_limit() {
    let mut state = State::new([None; 3], [SessionPipe::new(), SessionPipe::new()]).unwrap();
    let mut plan = root_plan();
    let malformed = request(82, 0x76050001, 1, 1);
    assert!(matches!(
        state.request(Caller::Parent, &malformed, |_, _| panic!("not serial")),
        Outcome::Reply(raw) if word(&raw, 0) == -22
    ));
    assert_eq!(state.validate_context(Caller::Parent, &plan), Ok(()));
    for object in 0..2 {
        for generation in 1..=9 {
            let created = factory(&mut state, Caller::Parent);
            assert_eq!(word(&created, 16), (3 + 2 * object) as i32);
            assert_eq!(word(&created, 4), generation);
            add_pipe(&mut plan, &created);
            assert_eq!(state.validate_context(Caller::Parent, &plan), Ok(()));
            for end in 0..2 {
                let selector = 3 + 2 * object + end;
                close(&mut state, Caller::Parent, plan.sources[selector]);
                remove_pipe(&mut plan, selector);
            }
            state.retire_idle([false; 4]);
        }
    }
    assert_eq!(plan.history, [9, 9]);
    assert_eq!(word(&factory(&mut state, Caller::Parent), 0), -23);
    assert_eq!(state.validate_context(Caller::Parent, &plan), Ok(()));
}
