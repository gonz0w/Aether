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
                    } else if matches!(node, Node::Dirname | Node::Sha256) {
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
            let node = match (parent, &frame[..n]) {
                (Node::Pkg, b"mk") => Node::Mk,
                (Node::Pkg, b"bin") => Node::Bin,
                (Node::Mk, b"verify-metadata.sh") => Node::Script,
                (Node::Bin, b"dirname") => Node::Dirname,
                (Node::Bin, b"sha256sum") => Node::Sha256,
                (Node::Pkg, b"input") => Node::Input,
                _ => panic!("unexpected lookup"),
            };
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
fn payload() -> Payload<'static> {
    let sizes = [assets::SCRIPT_BYTES, 25, 31, 6];
    let mut raw = vec![0; 128 + sizes.iter().sum::<usize>()];
    raw[..8].copy_from_slice(b"AEPH0001");
    let length = raw.len();
    for (at, value) in [(8, 1), (12, 4), (16, length)] {
        raw[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
    }
    let mut end = 128;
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
    raw[end - 6..].copy_from_slice(b"abcdef");
    Payload::parse(Box::leak(raw.into_boxed_slice()), [25, 31]).unwrap()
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
#[test]
fn persisted_corruption_eof_read_error_and_modes_prevent_root_admission() {
    for fault in [
        (Node::Script, 1),
        (Node::Sha256, 2),
        (Node::Input, 3),
        (Node::Dirname, 4),
    ] {
        let (mut slot, wire, p) = setup(Some(fault));
        let files = Files::connect_in_place(&mut slot, wire.clone(), 1, p).unwrap();
        let mut work = [0; 4096];
        assert!(files.cold(&mut work).is_err());
        assert_eq!(files.admit_root(binding(1, 1)), Err(Error::Invalid));
        files.abort();
        assert_eq!(wire.0.borrow().closes, 1);
    }
}
#[test]
fn validated_script_offsets_fork_aliases_input_rpc_and_tool_denials() {
    let (mut slot, wire, p) = setup(None);
    let files = Files::connect_in_place(&mut slot, wire.clone(), 1, p).unwrap();
    let mut work = [0; 4096];
    files.cold(&mut work).unwrap();
    let root = binding(1, 1);
    files.admit_root(root).unwrap();
    let path = b"mk/verify-metadata.sh";
    let (reply, _) = call(files, root, 1, [0, path.len() as u64, 0], path, &mut work);
    let fd = word(&reply, 4);
    let reads = wire.0.borrow().reads;
    call(files, root, 2, [fd, 1, 0], b"", &mut work);
    assert_eq!(work[0], 0);
    let child = binding(2, 9);
    files.inherit(root, child).unwrap();
    call(files, child, 2, [fd, 1, 0], b"", &mut work);
    assert_eq!(work[0], 1);
    assert_eq!(wire.0.borrow().reads, reads);
    let path = b"/pkg/input";
    let (reply, _) = call(files, child, 1, [0, path.len() as u64, 0], path, &mut work);
    let input = word(&reply, 4);
    call(files, child, 2, [input, 6, 0], b"", &mut work);
    assert_eq!(&work[..6], b"abcdef");
    assert_eq!(wire.0.borrow().reads, reads + 1);
    let mut image = vec![0x55; SNAPSHOT_BYTES].into_boxed_slice();
    let image: &mut [u8; SNAPSHOT_BYTES] = (&mut *image).try_into().unwrap();
    let requests = wire.0.borrow().requests;
    let mut arguments = [0; 272];
    put(&mut arguments, 0, 2);
    put(&mut arguments, 1, 4);
    for (index, value) in [
        b"dirname".as_slice(),
        b"mk/verify-metadata.sh",
        b"",
        b"",
        b"PATH=/pkg/bin",
        b"LC_ALL=C",
        b"HOME=/pkg",
        b"PWD=/pkg",
    ]
    .into_iter()
    .enumerate()
    {
        arguments[16 + index * 32..16 + index * 32 + value.len()].copy_from_slice(value);
    }
    assert_eq!(
        files.validate_exec(child, b"/pkg/bin/dirname", &arguments),
        Ok(())
    );
    assert_eq!(
        files.validate_exec(root, b"/pkg/bin/dirname", &arguments),
        Err(Error::Remote(-13))
    );
    arguments[271] = 1;
    assert!(
        files
            .validate_exec(child, b"/pkg/bin/dirname", &arguments)
            .is_err()
    );
    arguments[271] = 0;
    arguments[16 + 7 * 32 + 5] = b'x';
    assert!(
        files
            .validate_exec(child, b"/pkg/bin/dirname", &arguments)
            .is_err()
    );
    assert_eq!(wire.0.borrow().requests, requests);
    assert_eq!(
        files.snapshot_tool(child, b"/pkg/bin/dirname", image, &mut work, 7),
        Err(Error::Remote(-28))
    );
    assert_eq!(wire.0.borrow().requests, requests);
    assert!(image.iter().all(|b| *b == 0));
    assert_eq!(
        files.snapshot_tool(child, b"/pkg/bin/dirname", image, &mut work, 256),
        Ok(25)
    );
    let tool = files.exec_committed(child, 10).unwrap();
    assert_eq!(files.file_view(tool).unwrap().0, 1u16 << input);
    let (reply, _) = call(
        files,
        tool,
        1,
        [0, b"/pkg/mk/verify-metadata.sh".len() as u64, 0],
        b"/pkg/mk/verify-metadata.sh",
        &mut work,
    );
    assert_eq!(word(&reply, 1) as i64, -13);
    let (reply, _) = call(files, tool, 13, [0, 4, 0], b"/pkg", &mut work);
    assert_eq!(word(&reply, 1) as i64, -13);
    image.fill(0);
    files.settle(tool).unwrap();
    files.settle(root).unwrap();
    assert_eq!(files.shutdown(|_| Ok(())).unwrap(), [0, 0]);
    assert_eq!(wire.0.borrow().closes, 1);
}
#[test]
fn physical_dot_parent_metadata_aliases_and_readonly_access_are_truthful() {
    let (mut slot, wire, p) = setup(None);
    let files = Files::connect_in_place(&mut slot, wire, 1, p).unwrap();
    let mut work = [0; 4096];
    files.cold(&mut work).unwrap();
    let root = binding(1, 1);
    files.admit_root(root).unwrap();
    let (reply, _) = call(files, root, 10, [0, 1, 0], b".", &mut work);
    assert_eq!(word(&reply, 4), 2);
    let (reply, _) = call(files, root, 13, [0, 2, 0], b"mk", &mut work);
    assert_eq!(word(&reply, 1), 0);
    let (reply, _) = call(files, root, 10, [0, 1, 0], b".", &mut work);
    assert_eq!(word(&reply, 4), 3);
    let (reply, _) = call(files, root, 10, [0, 2, 0], b"..", &mut work);
    assert_eq!(word(&reply, 4), 2);
    let (reply, _) = call(files, root, 8, [2, 1, 0], b".", &mut work);
    assert_eq!(word(&reply, 1) as i64, -13);
    let (reply, _) = call(files, root, 13, [0, 2, 0], b"..", &mut work);
    assert_eq!(word(&reply, 1), 0);
    assert_eq!(files.cwd_path(root).unwrap(), b"/pkg");
    files.settle(root).unwrap();
    files.shutdown(|_| Ok(())).unwrap();
}
#[test]
fn each_exec_revalidates_eof_and_clears_partial_snapshot_and_ticket_on_rejection() {
    let (mut slot, wire, payload) = setup(None);
    let files = Files::connect_in_place(&mut slot, wire.clone(), 1, payload).unwrap();
    let mut workspace = [0; 4096];
    files.cold(&mut workspace).unwrap();
    let root = binding(1, 1);
    files.admit_root(root).unwrap();
    let child = binding(3, 17);
    files.inherit(root, child).unwrap();
    let mut image = vec![0x55; SNAPSHOT_BYTES].into_boxed_slice();
    let image: &mut [u8; SNAPSHOT_BYTES] = (&mut *image).try_into().unwrap();
    wire.0.borrow_mut().fault = Some((Node::Dirname, 2));
    assert_eq!(
        files.snapshot_tool(child, b"/pkg/bin/dirname", image, &mut workspace, 256),
        Err(Error::Protocol)
    );
    assert!(image.iter().all(|byte| *byte == 0));
    assert!(files.ticket.is_none());
    files.exec_refused(child).unwrap();
    wire.0.borrow_mut().fault = None;
    let before = wire.0.borrow().reads;
    assert_eq!(
        files.snapshot_tool(child, b"/pkg/bin/dirname", image, &mut workspace, 256),
        Ok(25)
    );
    assert_eq!(wire.0.borrow().reads, before + 2);
    assert_eq!(&image[..25], payload.bytes(2).unwrap());
    files.exec_refused(child).unwrap();
    image.fill(0);
    files.settle(child).unwrap();
    files.settle(root).unwrap();
    files.shutdown(|_| Ok(())).unwrap();
}
