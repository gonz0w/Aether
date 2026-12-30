// SPDX-License-Identifier: BSD-2-Clause
//! Separate dispatcher diagnostic with diagnostic-owned process records.
//! This exercises the actual visible Owner and socket without launching peers.
use super::*;

#[derive(Debug, PartialEq, Eq)]
pub struct Report {
    pub x11_capacity: usize,
    pub command_capacity: usize,
    pub partial_write: usize,
    pub retired_roles: usize,
}
fn request<K: Control>(
    owner: &mut Runtime<K>,
    role: usize,
    op: u32,
    handle: u32,
    count: u32,
    bytes: &[u8],
) -> Result<[u8; 32]> {
    check(bytes.len() <= 16)?;
    let mut raw = [0; 32];
    for (i, value) in [0x534b, op, handle, count].into_iter().enumerate() {
        raw[i * 4..i * 4 + 4].copy_from_slice(&value.to_le_bytes());
    }
    raw[16..16 + bytes.len()].copy_from_slice(bytes);
    owner.stream(role, &raw, None)
}
fn code<K: Control>(
    owner: &mut Runtime<K>,
    role: usize,
    op: u32,
    handle: u32,
    count: u32,
    bytes: &[u8],
) -> Result<i32> {
    Ok(i32::from_le_bytes(
        request(owner, role, op, handle, count, bytes)?[..4]
            .try_into()
            .unwrap(),
    ))
}
fn positive(value: i32) -> Result<u32> {
    check(value > 0)?;
    Ok(value as u32)
}
fn open<K: Control>(owner: &mut Runtime<K>, role: usize, fd: u32) -> Result<u32> {
    positive(code(owner, role, 1, fd, 0, &[])?)
}
fn listen<K: Control>(owner: &mut Runtime<K>, role: usize, name: &[u8]) -> Result<u32> {
    let handle = open(owner, role, 16)?;
    check(code(owner, role, 2, handle, name.len() as u32, name)? == 0)?;
    check(code(owner, role, 3, handle, 2, &[])? == 0)?;
    Ok(handle)
}
fn connect<K: Control>(owner: &mut Runtime<K>, role: usize, name: &[u8]) -> Result<u32> {
    let handle = open(owner, role, 16)?;
    check(code(owner, role, 4, handle, name.len() as u32, name)? == 0)?;
    Ok(handle)
}
fn accept<K: Control>(owner: &mut Runtime<K>, role: usize, listener: u32) -> Result<u32> {
    positive(code(owner, role, 5, listener, 17, &[])?)
}
fn close<K: Control>(owner: &mut Runtime<K>, role: usize, handle: u32) -> Result<()> {
    check(code(owner, role, 8, handle, 0, &[])? == 0)
}
fn admitted<K: Control>(owner: &mut Runtime<K>, generation: u64) -> Result<()> {
    for role in X_SERVER..=TERMINAL_B {
        owner.peers[role].generation = generation;
        owner.socket.admit(role, generation).map_err(i64::from)?;
    }
    owner.socket.inherit();
    owner.socket.exec();
    Ok(())
}

/// Use a fresh isolated Runtime only. Its dispatcher state is consumed.
/// This function makes no kernel calls or installed configuration changes.
pub fn exercise<K: Control>(owner: &mut Runtime<K>) -> Result<Report> {
    check(
        owner.epoch == 1
            && owner.parent.is_none()
            && owner.peers.iter().all(|peer| {
                peer.generation == 0 && peer.read == 0 && peer.write == 0 && !peer.done
            }),
    )?;
    owner.socket.restart().map_err(i64::from)?;
    admitted(owner, 1)?;
    let x = listen(owner, X_SERVER, b"/tmp/X0")?;
    let command = listen(owner, MODULE, b"/tmp/f")?;
    let terminal = connect(owner, TERMINAL_A, b"/tmp/X0")?;
    let server = accept(owner, X_SERVER, x)?;
    let pending = connect(owner, TERMINAL_B, b"/tmp/X0")?;
    let go = connect(owner, GO_CLIENT, b"/tmp/f")?;
    let module = accept(owner, MODULE, command)?;
    check(code(owner, GO_CLIENT, 14, 0, 7, b"/tmp/X0")? == -13)?;
    check(code(owner, TERMINAL_A, 14, 0, 6, b"/tmp/f")? == -13)?;
    check(code(owner, GO_CLIENT, 7, terminal, 1, &[])? == -9)?;
    check(code(owner, TERMINAL_A, 7, go, 1, &[])? == -9)?;
    owner.peers[TERMINAL_A].generation = 2;
    check(request(owner, TERMINAL_A, 7, terminal, 1, &[]) == Err(-5))?;
    owner.peers[TERMINAL_A].generation = 1;
    owner.peers[GO_CLIENT].generation = 2;
    check(request(owner, GO_CLIENT, 7, go, 1, &[]) == Err(-5))?;
    owner.peers[GO_CLIENT].generation = 1;
    for _ in 0..2 {
        check(code(owner, TERMINAL_A, 6, terminal, 16, &[b'x'; 16])? == 16)?;
    }
    check(code(owner, TERMINAL_A, 6, terminal, 1, b"y")? == -11)?;
    check(code(owner, GO_CLIENT, 6, go, 16, &[b'c'; 16])? == 16)?;
    check(code(owner, GO_CLIENT, 6, go, 1, b"d")? == -11)?;
    let data = request(owner, MODULE, 7, module, 16, &[])?;
    check(word(&data, 0) == 16 && data[16..] == [b'c'; 16])?;
    let data = request(owner, X_SERVER, 7, server, 3, &[])?;
    check(word(&data, 0) == 3 && data[16..19] == [b'x'; 3])?;
    check(code(owner, TERMINAL_A, 6, terminal, 4, b"abcd")? == 3)?;
    let first = request(owner, X_SERVER, 7, server, 16, &[])?;
    let second = request(owner, X_SERVER, 7, server, 16, &[])?;
    check(first[16..] == [b'x'; 16] && second[16..29] == [b'x'; 13] && second[29..] == *b"abc")?;
    close(owner, TERMINAL_A, terminal)?;
    close(owner, X_SERVER, server)?;
    let fresh = connect(owner, TERMINAL_A, b"/tmp/X0")?;
    let fresh_server = accept(owner, X_SERVER, x)?;
    check(fresh != terminal && fresh_server != server)?;
    check(code(owner, TERMINAL_A, 7, terminal, 1, &[])? == -9)?;
    check(code(owner, X_SERVER, 7, fresh_server, 1, &[])? == -11)?;
    // Buffered bytes drain before EOF, then the closed peer yields EPIPE.
    check(code(owner, MODULE, 6, module, 16, &[b'r'; 16])? == 16)?;
    close(owner, MODULE, module)?;
    let reply = request(owner, GO_CLIENT, 7, go, 16, &[])?;
    check(word(&reply, 0) == 16 && reply[16..] == [b'r'; 16])?;
    check(code(owner, GO_CLIENT, 7, go, 1, &[])? == 0)?;
    check(code(owner, GO_CLIENT, 6, go, 1, b"z")? == -32)?;
    close(owner, GO_CLIENT, go)?;
    let next_go = connect(owner, GO_CLIENT, b"/tmp/f")?;
    let next_module = accept(owner, MODULE, command)?;
    check(next_go != go && next_module != module)?;
    check(code(owner, GO_CLIENT, 7, go, 1, &[])? == -9)?;
    check(code(owner, MODULE, 7, next_module, 1, &[])? == -11)?;
    owner.socket.retire(X_SERVER);
    check(code(owner, TERMINAL_A, 6, fresh, 1, b"z")? == -32)?;
    check(code(owner, TERMINAL_B, 6, pending, 1, b"z")? == -32)?;
    check(code(owner, TERMINAL_B, 7, pending, 1, &[])? == 0)?;
    check(request(owner, X_SERVER, 7, fresh_server, 1, &[]) == Err(-5))?;
    check(owner.socket.restart() == Err(-16))?;
    for role in 0..=TERMINAL_B {
        owner.socket.retire(role);
    }
    owner.socket.restart().map_err(i64::from)?;
    admitted(owner, 2)?;
    let next_x = listen(owner, X_SERVER, b"/tmp/X0")?;
    let next_terminal = connect(owner, TERMINAL_A, b"/tmp/X0")?;
    let next_server = accept(owner, X_SERVER, next_x)?;
    check(next_x != x && next_terminal != fresh && next_server != fresh_server)?;
    check(code(owner, TERMINAL_A, 7, fresh, 1, &[])? == -9)?;
    check(code(owner, X_SERVER, 7, next_server, 1, &[])? == -11)?;
    for role in 0..=TERMINAL_B {
        owner.socket.retire(role);
    }
    owner.socket.restart().map_err(i64::from)?;
    Ok(Report {
        x11_capacity: 32,
        command_capacity: 16,
        partial_write: 3,
        retired_roles: 6,
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    #[derive(Clone)]
    struct NoKernel;
    impl af07_transport::Kernel for NoKernel {
        fn transfer(&mut self, _: u64, _: &mut [u8], _: bool) -> i64 {
            panic!("unexpected IO")
        }
        fn wait(&mut self, _: u64) -> i64 {
            panic!("unexpected wait")
        }
        fn close(&mut self, _: u64) -> i64 {
            panic!("unexpected close")
        }
    }
    impl Control for NoKernel {
        fn park_events(&mut self, _: u64, _: Option<Deadline>) -> (i64, u64, u64) {
            panic!("unexpected park")
        }
        fn ctl(&mut self, _: u64, _: u64, _: u64) -> (i64, u64, u64) {
            panic!("unexpected control")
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
        fn receipt(&mut self, _: u64) -> (i64, u64, u64) {
            panic!("unexpected receipt")
        }
        fn publish(&mut self, _: u64, _: u64) -> i64 {
            panic!("unexpected publish")
        }
    }
    #[test]
    fn dispatcher_checks_roles_generations_pressure_loss_and_cleanup() {
        let mut owner = Runtime::new(NoKernel).unwrap();
        assert_eq!(
            exercise(&mut owner),
            Ok(Report {
                x11_capacity: 32,
                command_capacity: 16,
                partial_write: 3,
                retired_roles: 6
            })
        );
        assert_eq!(exercise(&mut owner), Err(-5));
    }
}
