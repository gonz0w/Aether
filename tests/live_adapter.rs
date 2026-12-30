// SPDX-License-Identifier: BSD-2-Clause
//! Host controller. Each adapter has its own descriptor table and fixed role.
#[path = "../sys-init/prototypes/native-filesystem-session/desktop_socket.rs"]
mod desktop_socket;
use desktop_socket::{GO_CLIENT, Socket, TERMINAL_A, X_SERVER};
use std::io::{Read, Write};
use std::process::{Child, Command, Stdio};

const MODULE: usize = 1;
struct Peer {
    role: usize,
    child: Child,
}

impl Peer {
    fn start(role: usize) -> Self {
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
        Self { role, child }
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
                assert!(socket.current(self.role, 101));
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

fn main() {
    let mut socket = Socket::default();
    socket.inherit();
    socket.exec();
    for role in [X_SERVER, TERMINAL_A, GO_CLIENT] {
        socket.admit(role, 101).unwrap();
    }
    assert!(!socket.current(desktop_socket::TERMINAL_B, 101));
    let mut display = (Peer::start(X_SERVER), Peer::start(TERMINAL_A));
    let mut module = (Peer::start(MODULE), Peer::start(GO_CLIENT));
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
}
