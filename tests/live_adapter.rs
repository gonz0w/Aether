// SPDX-License-Identifier: BSD-2-Clause
//! Host controller. Each adapter has its own descriptor table and fixed role.
#[path = "../sys-init/prototypes/native-filesystem-session/desktop_socket.rs"]
mod desktop_socket;
use desktop_socket::{GO_CLIENT, Socket, TERMINAL_A, TERMINAL_B, X_SERVER};
use std::io::{Read, Write};
use std::process::{Child, Command, Stdio};

const MODULE: usize = 1;
struct Peer {
    role: usize,
    generation: u64,
    child: Child,
}

impl Peer {
    fn start(role: usize, generation: u64) -> Self {
        let mut child = Command::new(std::env::args_os().nth(1).unwrap())
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .spawn()
            .unwrap();
        let path = if matches!(role, GO_CLIENT | MODULE) {
            b"M"
        } else {
            b"X"
        };
        child.stdin.as_mut().unwrap().write_all(path).unwrap();
        Self {
            role,
            generation,
            child,
        }
    }

    fn step(&mut self, socket: &mut Socket, phase: u8) {
        let input = self.child.stdin.as_mut().unwrap();
        let output = self.child.stdout.as_mut().unwrap();
        input.write_all(&[phase]).unwrap();
        for _ in 0..1024 {
            let mut tag = [0];
            output.read_exact(&mut tag).unwrap();
            if tag == [b'+'] {
                return;
            }
            assert_eq!(tag, [b'>']);
            let mut request = [0; 32];
            output.read_exact(&mut request).unwrap();
            if self.role == MODULE {
                assert!(socket.committed);
            } else {
                assert!(socket.current(self.role, self.generation));
            }
            input
                .write_all(&socket.request(self.role, &request))
                .unwrap();
        }
        panic!("adapter exceeded phase request bound");
    }

    fn finish(mut self) {
        self.child.stdin.as_mut().unwrap().write_all(b".").unwrap();
        assert!(self.child.wait().unwrap().success());
    }
}

impl Drop for Peer {
    fn drop(&mut self) {
        drop(self.child.stdin.take());
        let _ = self.child.wait();
    }
}

fn server_loss() {
    let mut socket = Socket::default();
    socket.inherit();
    socket.exec();
    for role in [X_SERVER, TERMINAL_A, TERMINAL_B, GO_CLIENT] {
        socket.admit(role, 101).unwrap();
    }
    let mut module = Peer::start(MODULE, 101);
    let mut command = Peer::start(GO_CLIENT, 101);
    module.step(&mut socket, b'L');
    command.step(&mut socket, b'C');
    module.step(&mut socket, b'A');

    let mut server = Peer::start(X_SERVER, 101);
    let mut accepted = Peer::start(TERMINAL_A, 101);
    let mut pending = Peer::start(TERMINAL_B, 101);
    server.step(&mut socket, b'L');
    accepted.step(&mut socket, b'C');
    server.step(&mut socket, b'A');
    pending.step(&mut socket, b'C');
    accepted.step(&mut socket, b'F');
    pending.step(&mut socket, b'F');

    // Wait for process exit without adapter close, then notify the owner.
    server.finish();
    assert!(socket.listening(X_SERVER));
    socket.retire(X_SERVER);
    assert!(!socket.listening(X_SERVER));
    assert!(!socket.current(X_SERVER, 101));
    assert_eq!(socket.admit(X_SERVER, 102), Err(-13));
    assert!(socket.listening(MODULE));
    command.step(&mut socket, b'N');
    module.step(&mut socket, b'Q');
    command.finish();
    module.finish();
    for mut peer in [accepted, pending] {
        assert_eq!(socket.restart(), Err(-16));
        peer.step(&mut socket, b'H');
        peer.finish();
    }
    socket.restart().unwrap();
    for role in [X_SERVER, TERMINAL_A] {
        socket.admit(role, 102).unwrap();
        assert!(!socket.current(role, 101));
    }
    let mut server = Peer::start(X_SERVER, 102);
    let mut client = Peer::start(TERMINAL_A, 102);
    server.step(&mut socket, b'L');
    client.step(&mut socket, b'C');
    server.step(&mut socket, b'A');
    client.step(&mut socket, b'N');
    server.step(&mut socket, b'Q');
    client.finish();
    server.finish();
    socket.restart().unwrap();
    println!("PASS server loss, accepted and pending hangups, command continuity, fresh X stream");
}

fn main() {
    let mut socket = Socket::default();
    socket.inherit();
    socket.exec();
    for role in [X_SERVER, TERMINAL_A, GO_CLIENT] {
        socket.admit(role, 101).unwrap();
    }
    assert!(!socket.current(desktop_socket::TERMINAL_B, 101));
    let mut display = (Peer::start(X_SERVER, 101), Peer::start(TERMINAL_A, 101));
    let mut module = (Peer::start(MODULE, 101), Peer::start(GO_CLIENT, 101));
    for (server, client) in [&mut display, &mut module] {
        server.step(&mut socket, b'L');
        assert!(socket.listening(server.role));
        client.step(&mut socket, b'C');
        server.step(&mut socket, b'A');
        client.step(&mut socket, b'F');
        client.step(&mut socket, b'I');
    }
    // Complete the command exchange while X remains blocked.
    for (mut server, mut client) in [module, display] {
        server.step(&mut socket, b'R');
        client.step(&mut socket, b'W');
        server.step(&mut socket, b'D');
        client.step(&mut socket, b'E');
        client.step(&mut socket, b'C');
        server.step(&mut socket, b'A');
        client.step(&mut socket, b'N');
        server.step(&mut socket, b'Q');
        assert!(!socket.listening(server.role));
        server.finish();
        client.finish();
    }
    // Require explicit close of every endpoint before any forced retirement.
    socket.restart().unwrap();
    socket.admit(TERMINAL_A, 102).unwrap();
    socket.retire(TERMINAL_A);
    assert!(!socket.current(TERMINAL_A, 102));
    println!("PASS four adapters, two interrupted waits, two reconnects, zero endpoints");
    server_loss();
}
