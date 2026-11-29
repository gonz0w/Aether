// SPDX-License-Identifier: BSD-2-Clause
//! Actual consumer/client functions over a fault-injected AF09 fixture.
//! This checks parsing/custody, not ZFS, guest behavior or native authority.
extern crate std;
use super::*;
use filesystem_service::{Message, put as rpc_put, word as rpc_word};
use std::{boxed::Box, cell::RefCell, collections::VecDeque, rc::Rc, vec, vec::Vec};
struct Fixture {
    queue: VecDeque<Message>,
    tokens: Vec<Node>,
    lookup: Option<Message>,
    payload: Payload<'static>,
    requests: u32,
    closes: u32,
    fault: Option<(Node, u8)>,
    reads: u32,
}
#[derive(Clone)]
struct Wire(Rc<RefCell<Fixture>>);
fn response() -> Message {
    let mut f = [0; 64];
    f[..8].copy_from_slice(filesystem_service::MAGIC);
    rpc_put(&mut f, 2, 1);
    f
}
fn entry(token: usize, node: Node, payload: Payload<'static>) -> Message {
    let mut f = response();
    rpc_put(&mut f, 3, token as u64);
    rpc_put(&mut f, 4, if node.directory() { 1 } else { 2 });
    rpc_put(
        &mut f,
        5,
        node.asset()
            .map_or(2, |id| payload.bytes(id).unwrap().len()) as u64,
    );
    f
}
impl Fixture {
    fn body(&mut self, bytes: &[u8]) {
        for chunk in bytes.chunks(64) {
            let mut f = [0; 64];
            f[..chunk.len()].copy_from_slice(chunk);
            self.queue.push_back(f);
        }
    }
    fn enqueue(&mut self, request: &Message) {
        self.requests += 1;
        let op = rpc_word(request, 1);
        let token = rpc_word(request, 3) as usize;
        if op == 1 {
            self.lookup = Some(*request);
            return;
        }
        let node = if token == 0 {
            Node::Root
        } else {
            self.tokens[token - 1]
        };
        let mut reply = response();
        match op {
            2 => {
                self.reads += 1;
                let data = self.payload.bytes(node.asset().unwrap()).unwrap();
                let at = (rpc_word(request, 4) as usize).min(data.len());
                let n = (rpc_word(request, 5) as usize).min(data.len() - at);
                if self.fault == Some((node, 3)) {
                    rpc_put(&mut reply, 1, (-5i64) as u64);
                    self.queue.push_back(reply);
                    return;
                }
                let mut bytes = data[at..at + n].to_vec();
                if self.fault == Some((node, 1)) && !bytes.is_empty() {
                    bytes[0] ^= 1;
                }
                if self.fault == Some((node, 2)) && n == 0 {
                    bytes.push(7);
                }
                rpc_put(&mut reply, 5, bytes.len() as u64);
                self.queue.push_back(reply);
                self.body(&bytes);
            }
            3 => {
                self.queue.push_back(reply);
            }
            4 => {
                self.queue.push_back(reply);
            }
            6 => {
                self.queue.push_back(entry(token, node, self.payload));
            }
            12 => {
                let mut raw = [0; 112];
                put(
                    &mut raw,
                    0,
                    node.asset()
                        .map_or(2, |id| self.payload.bytes(id).unwrap().len())
                        as u64,
                );
                put(
                    &mut raw,
                    1,
                    if node.directory() {
                        0o040700
                    } else if paths::executable(node) {
                        0o100700
                    } else {
                        0o100600
                    },
                );
                put(&mut raw, 2, if node.directory() { 2 } else { 1 });
                put(&mut raw, 3, 1000);
                put(&mut raw, 4, 1000);
                if self.fault == Some((node, 4)) {
                    put(&mut raw, 1, 0o100777);
                }
                rpc_put(&mut reply, 5, 112);
                self.queue.push_back(reply);
                self.body(&raw);
            }
            14 => {
                let mut path = node.path().to_vec();
                path.push(0);
                rpc_put(&mut reply, 5, path.len() as u64);
                self.queue.push_back(reply);
                self.body(&path);
            }
            _ => panic!("unadmitted fixture operation {op}"),
        }
    }
}
impl Channel for Wire {
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        *out = self
            .0
            .borrow_mut()
            .queue
            .pop_front()
            .expect("expected complete response");
        Ok(())
    }
    fn send(&mut self, frame: &Message) -> Result<(), i64> {
        let mut f = self.0.borrow_mut();
        if let Some(request) = f.lookup.take() {
            let parent = f.tokens[rpc_word(&request, 3) as usize - 1];
            let n = rpc_word(&request, 5) as usize;
            let node = paths::resolve(parent, &frame[..n]).expect("selected flat lookup");
            f.tokens.push(node);
            let reply = entry(f.tokens.len(), node, f.payload);
            f.queue.push_back(reply);
        } else {
            f.enqueue(frame);
        }
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        self.0.borrow_mut().closes += 1;
        [0, 0]
    }
}
fn raw_payload() -> Vec<u8> {
    let sizes = [221, 270264, 3101, 1757, 1208, 270];
    let mut raw = vec![0; 192 + sizes.iter().sum::<usize>()];
    raw[..8].copy_from_slice(b"AEPA0001");
    let length = raw.len();
    for (at, value) in [(8, 1), (12, 6), (16, length)] {
        raw[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
    }
    let mut end = 192;
    for (i, size) in sizes.into_iter().enumerate() {
        for (at, value) in [
            (32 + i * 24, i + 1),
            (36 + i * 24, end),
            (40 + i * 24, size),
        ] {
            raw[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
        }
        for (j, b) in raw[end..end + size].iter_mut().enumerate() {
            *b = (j % 251) as u8;
        }
        end += size;
    }
    raw
}
fn payload() -> Payload<'static> {
    Payload::parse(
        Box::leak(raw_payload().into_boxed_slice()),
        [221, 270264, 3101, 1757, 1208, 270],
    )
    .unwrap()
}
fn setup(fault: Option<(Node, u8)>) -> (Box<MaybeUninit<Files<Wire>>>, Wire, Payload<'static>) {
    let p = payload();
    let mut queue = VecDeque::new();
    queue.push_back(entry(1, Node::Root, p));
    queue.push_back(entry(2, Node::Pkg, p));
    let wire = Wire(Rc::new(RefCell::new(Fixture {
        queue,
        tokens: vec![Node::Root, Node::Pkg],
        lookup: None,
        payload: p,
        requests: 0,
        closes: 0,
        fault,
        reads: 0,
    })));
    (Box::new(MaybeUninit::uninit()), wire, p)
}
fn binding(slot: u8, map_generation: u64) -> Binding {
    Binding {
        slot,
        process_generation: 1,
        handle: 0xb0000100 | u64::from(slot + 1),
        map_generation,
    }
}
fn call(
    files: &mut Files<Wire>,
    b: Binding,
    op: u64,
    args: [u64; 3],
    path: &[u8],
    work: &mut [u8; 4096],
) -> ([u8; 64], usize) {
    work.fill(0);
    work[..path.len()].copy_from_slice(path);
    let i = b.index().unwrap();
    let mut raw = [0; 64];
    raw[..8].copy_from_slice(MAGIC);
    put(&mut raw, 1, op);
    put(&mut raw, 2, b.map_generation);
    put(&mut raw, 3, files.sequence[i]);
    for (n, v) in args.into_iter().enumerate() {
        put(&mut raw, n + 4, v);
    }
    let reply = files.prepare(b, &raw, work).unwrap();
    files.delivered(b).unwrap();
    reply
}
fn arguments(command: usize) -> [u8; ARGUMENT_BYTES] {
    let mut raw = [0; ARGUMENT_BYTES];
    put(&mut raw, 0, 8);
    put(&mut raw, 1, 4);
    let (mode, query, schema, data): (&[u8], &[u8], &[u8], &[u8]) = if command == 0 {
        (
            b"mode=record",
            b"expected=bytecount",
            b"/pkg/state-schema.awk",
            b"/pkg/package.tsv",
        )
    } else {
        (
            b"mode=list",
            b"query=",
            b"/pkg/state-views.awk",
            b"/pkg/database",
        )
    };
    for (i, bytes) in [
        b"awk".as_slice(),
        b"-v",
        mode,
        b"-v",
        query,
        b"-f",
        schema,
        data,
        b"PATH=/pkg",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ]
    .into_iter()
    .enumerate()
    {
        raw[16 + i * 32..16 + i * 32 + bytes.len()].copy_from_slice(bytes);
    }
    raw
}
#[test]
fn descriptor_is_exact_and_never_publishes_corrupt_layout_or_lengths() {
    let raw = raw_payload();
    let lengths = [221, 270264, 3101, 1757, 1208, 270];
    assert_eq!(Payload::parse(&raw, lengths).unwrap().seed_mutations(), 78);
    for at in [
        0, 8, 12, 16, 20, 32, 36, 40, 44, 56, 60, 64, 68, 152, 156, 160, 164, 176, 191,
    ] {
        let mut bad = raw.clone();
        bad[at] ^= 1;
        assert!(Payload::parse(&bad, lengths).is_err(), "offset {at}");
    }
    let mut bad = lengths;
    bad[2] = 3100;
    assert!(Payload::parse(&raw, bad).is_err());
    assert!(Payload::parse(&raw[..raw.len() - 1], lengths).is_err());
}
#[test]
fn six_files_are_verified_before_admission_and_corruption_eof_io_mode_are_fatal() {
    for &node in paths::FILES {
        for fault in 1..=4 {
            let (mut slot, wire, p) = setup(Some((node, fault)));
            let files = Files::connect_in_place(&mut slot, wire.clone(), 1, p).unwrap();
            assert!(files.cold(&mut [0; 4096]).is_err(), "{node:?}/{fault}");
            assert_eq!(files.admit_root(binding(1, 1)), Err(Error::Invalid));
            files.abort();
            assert_eq!(wire.0.borrow().closes, 1);
        }
    }
}
#[test]
fn cold_two_execs_real_data_eof_and_shutdown_match_248_call_ledger() {
    let (mut slot, wire, p) = setup(None);
    let files = Files::connect_in_place(&mut slot, wire.clone(), 1, p).unwrap();
    let mut work = [0; 4096];
    files.cold(&mut work).unwrap();
    assert_eq!(wire.0.borrow().requests, 93);
    let root = binding(1, 1);
    files.admit_root(root).unwrap();
    // Script replay is available only after full cold authentication, with actual shared offsets.
    for node in [Node::Driver, Node::Schema, Node::View] {
        let before = wire.0.borrow().requests;
        let path = node.path();
        let (r, _) = call(files, root, 1, [0, path.len() as u64, 0], path, &mut work);
        let fd = word(&r, 4);
        call(files, root, 2, [fd, 4096, 0], b"", &mut work);
        assert_eq!(
            work[..p.bytes(node.asset().unwrap()).unwrap().len()],
            *p.bytes(node.asset().unwrap()).unwrap()
        );
        call(files, root, 5, [fd, 0, 0], b"", &mut work);
        assert_eq!(wire.0.borrow().requests, before);
    }
    let mut image = vec![0x55; SNAPSHOT_BYTES].into_boxed_slice();
    let image: &mut [u8; SNAPSHOT_BYTES] = (&mut *image).try_into().unwrap();
    for command in 0..2 {
        let child = binding(2 + command as u8, 9 + command as u64 * 3);
        files.inherit(root, child).unwrap();
        let args = arguments(command);
        assert_eq!(mawk_command(&args), Some(command));
        files.validate_exec(child, b"/pkg/awk", &args).unwrap();
        let before = wire.0.borrow().requests;
        assert_eq!(
            files.snapshot_tool(child, b"/pkg/awk", image, &mut work, 256 - before),
            Ok(270264)
        );
        assert_eq!(wire.0.borrow().requests, before + 72);
        let tool = files
            .exec_committed(child, child.map_generation + 1, &args)
            .unwrap();
        assert!(files.validate_exec(child, b"/pkg/awk", &args).is_err());
        assert!(files.inherit(tool, binding(4, 90)).is_err());
        let selected = if command == 0 {
            [Node::Schema, Node::Record]
        } else {
            [Node::View, Node::Database]
        };
        for &node in paths::FILES {
            let path = node.path();
            let (reply, _) = call(files, tool, 1, [0, path.len() as u64, 0], path, &mut work);
            if selected.contains(&node) {
                let fd = word(&reply, 4);
                assert_eq!(word(&reply, 1), 0);
                let (reply, n) = call(files, tool, 2, [fd, 4096, 0], b"", &mut work);
                assert_eq!(word(&reply, 1), 0);
                assert_eq!(n, p.bytes(node.asset().unwrap()).unwrap().len());
                let (_, n) = call(files, tool, 2, [fd, 4096, 0], b"", &mut work);
                assert_eq!(n, 0);
                call(files, tool, 5, [fd, 0, 0], b"", &mut work);
            } else {
                assert_eq!(word(&reply, 1) as i64, -13);
            }
        }
        let (reply, _) = call(files, tool, 13, [0, 4, 0], b"/pkg", &mut work);
        assert_eq!(word(&reply, 1) as i64, -13);
        image.fill(0);
        files.settle(tool).unwrap();
    }
    files.settle(root).unwrap();
    assert_eq!(files.shutdown(|_| Ok(())).unwrap(), [0, 0]);
    assert_eq!(wire.0.borrow().requests, 248);
    assert_eq!(wire.0.borrow().closes, 1);
}
#[test]
fn checked_commands_padding_boundaries_tickets_and_fresh_eof_are_enforced() {
    let (mut slot, wire, p) = setup(None);
    let files = Files::connect_in_place(&mut slot, wire.clone(), 1, p).unwrap();
    let mut work = [0; 4096];
    files.cold(&mut work).unwrap();
    let root = binding(1, 1);
    files.admit_root(root).unwrap();
    let child = binding(2, 9);
    files.inherit(root, child).unwrap();
    let good = arguments(0);
    assert!(files.validate_exec(root, b"/pkg/awk", &good).is_err());
    for index in [
        0, 8, 16, 48, 80, 112, 144, 176, 208, 240, 272, 304, 336, 368, 399,
    ] {
        let mut bad = good;
        bad[index] ^= 1;
        assert!(mawk_command(&bad).is_none(), "offset {index}");
        assert!(files.validate_exec(child, b"/pkg/awk", &bad).is_err());
    }
    assert!(files.validate_exec(child, b"/pkg/bin/awk", &good).is_err());
    let mut image = vec![0x55; SNAPSHOT_BYTES].into_boxed_slice();
    let image: &mut [u8; SNAPSHOT_BYTES] = (&mut *image).try_into().unwrap();
    let before = wire.0.borrow().requests;
    assert_eq!(
        files.snapshot_tool(child, b"/pkg/awk", image, &mut work, 78),
        Err(Error::Remote(-28))
    );
    assert_eq!(wire.0.borrow().requests, before);
    assert!(image.iter().all(|b| *b == 0));
    wire.0.borrow_mut().fault = Some((Node::Mawk, 2));
    assert_eq!(
        files.snapshot_tool(child, b"/pkg/awk", image, &mut work, 256),
        Err(Error::Protocol)
    );
    assert!(image.iter().all(|b| *b == 0));
    assert!(files.ticket.is_none());
    assert!(files.exec_committed(child, 10, &good).is_err());
    wire.0.borrow_mut().fault = None;
    files
        .snapshot_tool(child, b"/pkg/awk", image, &mut work, 256)
        .unwrap();
    files.exec_refused(child).unwrap();
    assert!(files.exec_committed(child, 10, &good).is_err());
    files.settle(child).unwrap();
    files.settle(root).unwrap();
    files.shutdown(|_| Ok(())).unwrap();
}
