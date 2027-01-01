// SPDX-License-Identifier: BSD-2-Clause
//! Host development profile only. The two owners have independent identity
//! spaces. No native dispatch or executable selection consumes these records.
use abi29_dispatch_core::startup::Identity;
use desktop_exec::{ARGUMENT_BYTES, pack};
use fd_startup::{Binding, ForkStreams, Plan, Source};
use fork_streams::{Caller, Outcome, SessionPipe, State};
use std::io::{Read, Write};

const PANEL: &[u8] = b"/usr/local/libexec/fvwm3/1.1.6/FvwmDesktop";
const WORKER: &[u8] = b"/usr/local/libexec/fvwm3/1.1.6/fvwm-desktop-worker";
type Frame = [u8; 32];

#[derive(Clone, Copy)]
enum Role {
    Panel,
    Worker,
}

struct Start {
    argv: [u8; ARGUMENT_BYTES],
    startup: [u8; fd_startup::BYTES],
    inherited: [u8; 64],
    pid: u32,
    child: Caller,
}

fn owner() -> State {
    State::new([None; 3], std::array::from_fn(|_| SessionPipe::new())).unwrap()
}

fn send(state: &mut State, peer: Caller, frame: &Frame) -> Frame {
    match state.request(peer, frame, |_, _| unreachable!()) {
        Outcome::Reply(bytes) => bytes,
        Outcome::Pending => panic!("pending operation outside one-shot profile"),
    }
}

fn field(bytes: &[u8], index: usize) -> u32 {
    u32::from_le_bytes(bytes[index * 4..][..4].try_into().unwrap())
}

fn allocate(state: &mut State, peer: Caller) -> Frame {
    let mut create = [0; 32];
    create[..4].copy_from_slice(&82u32.to_le_bytes());
    create[4..8].copy_from_slice(&0x76050001u32.to_le_bytes());
    create[8] = 1;
    send(state, peer, &create)
}

// Exercise the normal stream lifecycle with a simulated successful image
// replacement. A failed invariant stops the entire host probe without replay.
fn prepare(state: &mut State, role: Role, epoch: u32) -> Start {
    let mut map = Plan {
        identity: Identity::admitted(1, 1, 0xb0000102).unwrap(),
        shell: 1,
        parent: fd_startup::SUPERVISOR_PID,
        generation: 1,
        bindings: Default::default(),
        sources: Default::default(),
        history: [epoch; 2],
    };
    for (object, pair) in map.sources[3..].chunks_exact_mut(2).enumerate() {
        let result = allocate(state, Caller::Parent);
        assert_eq!(
            [field(&result, 0), field(&result, 1), field(&result, 6)],
            [0, epoch, 256]
        );
        for (side, source) in pair.iter_mut().enumerate() {
            *source = Source {
                reference: field(&result, 2 + side),
                selector: field(&result, 4 + side),
                rights: (side + 1) as u32,
                bound: field(&result, 7),
            };
            assert_eq!(source.selector as usize, 3 + 2 * object + side);
        }
    }
    let mut argv = [0; ARGUMENT_BYTES];
    let fds = match role {
        Role::Panel => {
            pack(&[PANEL, b"4", b"3", b"none", b"0x0", b"0x0"], &mut argv);
            [3, 4, 5, 6]
        }
        Role::Worker => {
            pack(&[WORKER], &mut argv);
            [0, 1, 2, 3]
        }
    };
    for (fd, selector) in fds.into_iter().zip([3, 6, 4, 5]) {
        map.bindings[fd] = Binding {
            kind: 2,
            selector,
            cloexec: u8::from(matches!(selector, 4 | 5)),
        };
    }
    let mut startup = [0; fd_startup::BYTES];
    fd_startup::encode(&map, &mut startup).unwrap();
    let inherited = startup[224..288].try_into().unwrap();
    let identity = Identity::admitted(2, epoch, 0xb0000003 + (u64::from(epoch) << 8)).unwrap();
    let pid = identity.pid;
    let child = Caller::Child(epoch);
    state.stage_child(pid, &map).unwrap();
    state.child_ready(pid).unwrap();
    map.parent = map.identity.pid;
    map.identity = identity;
    state.commit_exec(child, &mut map).unwrap();
    state.retire_factory(child).unwrap();
    state.validate_context(child, &map).unwrap();
    fd_startup::encode(&map, &mut startup).unwrap();
    assert_eq!(field(&allocate(state, child), 0) as i32, -13);
    Start {
        argv,
        startup,
        inherited,
        pid,
        child,
    }
}

fn reap(state: &mut State, start: &Start) {
    state.confirmed_terminal(start.child).unwrap();
    state.release_reclaimed(start.pid).unwrap();
    state.retire_idle(Default::default());
}

// Only this trusted host driver supplies route tags. The manager state is
// deliberately unreachable here, even when references match byte for byte.
fn relay(state: &mut State, worker: &Start, mut rx: impl Read, mut tx: impl Write) {
    tx.write_all(&worker.inherited).unwrap();
    tx.flush().unwrap();
    for _ in 0..128 {
        let mut packet = [0; 33];
        rx.read_exact(&mut packet).unwrap();
        let peer = match packet[0] {
            0 => Caller::Parent,
            1 => worker.child,
            2 if packet == [2; 33] => return,
            _ => panic!("invalid host control"),
        };
        let answer = send(state, peer, packet[1..].try_into().unwrap());
        tx.write_all(&answer).unwrap();
        tx.flush().unwrap();
    }
    panic!("missing worker termination");
}

fn marker(start: &Start, write: bool) -> Frame {
    let mut message = [0; 32];
    let offset = if write { 16 } else { 0 };
    message[0] = if write { 2 } else { 1 };
    message[4..12].copy_from_slice(&start.inherited[offset..offset + 8]);
    message[12] = 1;
    if write {
        message[16] = 97;
    }
    message
}

fn exercise(mut run: impl FnMut(&mut State, &Start)) {
    let mut manager = owner();
    let panel = prepare(&mut manager, Role::Panel, 1);
    assert_eq!(
        field(&allocate(&mut manager, Caller::Parent), 0) as i32,
        -23
    );
    assert_eq!(
        field(
            &send(&mut manager, Caller::Parent, &marker(&panel, true)),
            0
        ),
        1
    );
    let mut service = owner();
    for epoch in 1..=2 {
        let worker = prepare(&mut service, Role::Worker, epoch);
        if epoch == 1 {
            assert_eq!(panel.inherited, worker.inherited);
        }
        for (start, path) in [(&panel, PANEL), (&worker, WORKER)] {
            assert_eq!(&start.argv[128..128 + path.len()], path);
            assert_eq!(&start.startup[224..240], &start.inherited[..16]);
            assert_eq!(&start.startup[240..272], &[0; 32]);
            assert_eq!(&start.startup[272..288], &start.inherited[48..]);
        }
        assert_eq!(
            field(&send(&mut service, worker.child, &marker(&worker, true)), 0) as i32,
            -13
        );
        run(&mut service, &worker);
        reap(&mut service, &worker);
    }
    service.confirmed_terminal(Caller::Parent).unwrap();
    let reply = send(&mut manager, panel.child, &marker(&panel, false));
    assert_eq!((field(&reply, 0), reply[16]), (1, 97));
    reap(&mut manager, &panel);
    manager.confirmed_terminal(Caller::Parent).unwrap();
}

fn main() {
    let (mut input, mut output) = (std::io::stdin().lock(), std::io::stdout().lock());
    exercise(|state, worker| relay(state, worker, &mut input, &mut output));
}

#[test]
fn startup_and_early_worker_exit() {
    let mut state = owner();
    let panel = prepare(&mut state, Role::Panel, 1);
    assert_eq!(&panel.argv[..2], &6u16.to_le_bytes());
    assert_eq!(
        &panel.argv[128 + PANEL.len()..][..17],
        b"\x004\x003\0none\x000x0\x000x0"
    );
    assert_eq!(&panel.startup[124..132], &[2, 3, 0, 0, 2, 6, 0, 0]);
    reap(&mut state, &panel);
    state.confirmed_terminal(Caller::Parent).unwrap();

    let mut old = None;
    exercise(|state, worker| {
        assert_eq!(&worker.argv[..2], &1u16.to_le_bytes());
        assert_eq!(&worker.startup[112..120], &[2, 3, 0, 0, 2, 6, 0, 0]);
        assert_eq!(field(&worker.startup[fd_startup::FACTORY_OFFSET..], 0), 0);
        assert_eq!(state.release_reclaimed(worker.pid), Err(-9));
        if let Some(previous) = old {
            assert_eq!(field(&send(state, worker.child, &previous), 0) as i32, -9);
        }
        old = Some(marker(worker, false));
        // Child exits without receiving the request. Drop all parent copies.
        for source in worker.inherited.chunks_exact(16) {
            let mut close = [0; 32];
            close[0] = 3;
            close[4..12].copy_from_slice(&source[..8]);
            assert_eq!(field(&send(state, Caller::Parent, &close), 0), 0);
        }
    });
}

#[test]
fn relay_preserves_manager_traffic() {
    exercise(|state, worker| {
        let mut input = vec![0];
        input.extend(marker(worker, true));
        input.push(1);
        input.extend(marker(worker, false));
        for source in worker.inherited.chunks_exact(16) {
            let mut packet = [0; 33];
            packet[1] = 3;
            packet[5..13].copy_from_slice(&source[..8]);
            input.extend(packet);
        }
        input.extend([2; 33]);
        let mut output = Vec::new();
        relay(state, worker, input.as_slice(), &mut output);
        assert_eq!(&output[..64], &worker.inherited);
        assert_eq!(field(&output[64..], 0), 1);
        assert_eq!((field(&output[96..], 0), output[112]), (1, 97));
        assert_eq!(&output[128..], &[0; 128]);
    });
}
