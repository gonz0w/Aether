// SPDX-License-Identifier: BSD-2-Clause
//! Actual scratch and shared-description code with a host-only admitted fixture.
extern crate std;
use super::*;
use filesystem_service::{Message, put as rpc_put};
use std::{boxed::Box, collections::VecDeque, vec};

struct Wire {
    queue: VecDeque<Message>,
}
impl Channel for Wire {
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        *out = self.queue.pop_front().ok_or(-5i64)?;
        Ok(())
    }
    fn send(&mut self, _: &Message) -> Result<(), i64> {
        panic!("scratch control attempted engine operation")
    }
    fn close(&mut self) -> [i64; 2] {
        [0; 2]
    }
}
fn payload() -> Payload<'static> {
    let mut raw = vec![0; 1024];
    raw[..8].copy_from_slice(b"AEPQ0001");
    let p = |raw: &mut [u8], at: usize, n: u32| raw[at..at + 4].copy_from_slice(&n.to_le_bytes());
    for (at, n) in [(8, 1), (12, 3), (16, 10), (20, 1024)] {
        p(&mut raw, at, n);
    }
    for (i, n) in [1, 19, 0, 1208, 1, 9717, 4422, 41089, 3101, 1757]
        .into_iter()
        .enumerate()
    {
        let at = 64 + i * 64;
        p(&mut raw, at, i as u32 + 1);
        p(
            &mut raw,
            at + 4,
            if i == 0 || i == 4 { 0o700 } else { 0o600 },
        );
        p(&mut raw, at + 8, n);
    }
    Payload::parse(Box::leak(raw.into_boxed_slice()), 3).unwrap()
}
fn binding(slot: u8) -> Binding {
    Binding {
        slot,
        process_generation: 1,
        handle: 0xb0000100 | u64::from(slot + 1),
        map_generation: u64::from(slot),
    }
}
fn fixture() -> (Box<Files<Wire>>, Binding) {
    let mut queue = VecDeque::new();
    for token in [1, 2] {
        let mut raw = [0; 64];
        raw[..8].copy_from_slice(filesystem_service::MAGIC);
        rpc_put(&mut raw, 2, 1);
        rpc_put(&mut raw, 3, token);
        rpc_put(&mut raw, 4, 1);
        rpc_put(&mut raw, 5, 2);
        queue.push_back(raw);
    }
    let mut storage = Box::new(MaybeUninit::<Files<Wire>>::uninit());
    Files::connect_in_place(&mut storage, Wire { queue }, 1, payload()).unwrap();
    // SAFETY: the two real Client greetings and every enclosing field initialized.
    let mut files = unsafe { storage.assume_init() };
    // This fixture exercises local scratch and descriptions. Persistent cold
    // identity, hashing, engine enumeration and native authority have separate checks.
    files.descriptions.source.ready = true;
    let root = binding(1);
    files.admit_root(root).unwrap();
    (files, root)
}
fn call(
    files: &mut Files<Wire>,
    binding: Binding,
    op: u64,
    a: u64,
    b: u64,
    c: u64,
    input: &[u8],
) -> (i64, u64, std::vec::Vec<u8>) {
    let view = files.view(binding).unwrap();
    let mut request = [0; 64];
    request[..8].copy_from_slice(MAGIC);
    for (at, value) in [
        (1, op),
        (2, binding.map_generation),
        (3, files.sequence[view]),
        (4, a),
        (5, b),
        (6, c),
    ] {
        put(&mut request, at, value);
    }
    let mut workspace = [0; 4096];
    workspace[..input.len()].copy_from_slice(input);
    let (reply, n) = files.prepare(binding, &request, &mut workspace).unwrap();
    files.delivered(binding).unwrap();
    (
        word(&reply, 1) as i64,
        word(&reply, 4),
        workspace[..n].to_vec(),
    )
}
#[test]
fn shared_offsets_append_and_open_lifetimes_cover_real_scratch_cleanup() {
    let (mut f, r) = fixture();
    let dir = b"/tmp/pkg-mgr-state.ABC123";
    assert_eq!(call(&mut f, r, 19, 16, dir.len() as u64, 0o700, dir).0, 0);
    let path = b"/tmp/pkg-mgr-state.ABC123/database";
    let flags = 1 | 2 | 4 | 16 | (0o600 << 16);
    let (status, fd, _) = call(&mut f, r, 16, 16, path.len() as u64, flags, path);
    assert_eq!(status, 0);
    let child = binding(2);
    f.inherit(r, child).unwrap();
    assert_eq!(call(&mut f, child, 17, fd, 5, 0, b"alpha").0, 0);
    assert_eq!(call(&mut f, r, 2, fd, 16, 0, b"").2, b"");
    assert_eq!(call(&mut f, r, 3, fd, 0, 0, b"").1, 0);
    assert_eq!(call(&mut f, child, 2, fd, 16, 0, b"").2, b"alpha");
    let (_, dup, _) = call(&mut f, r, 4, fd, 1, 0, b"");
    assert_ne!(dup, fd);
    call(&mut f, r, 3, dup, 2, 0, b"");
    assert_eq!(call(&mut f, child, 2, fd, 2, 0, b"").2, b"ph");
    let (_, append, _) = call(&mut f, r, 16, 16, path.len() as u64, 2 | 32, path);
    assert_eq!(call(&mut f, r, 24, append, 0, 0, b"").1, 34);
    assert_eq!(call(&mut f, r, 17, append, 1, 0, b"!").1, 1);
    assert_eq!(call(&mut f, r, 20, 16, path.len() as u64, 0, path).0, -16);
    f.settle(child).unwrap();
    for descriptor in [fd, dup, append] {
        assert_eq!(call(&mut f, r, 5, descriptor, 0, 0, b"").0, 0);
    }
    assert_eq!(call(&mut f, r, 20, 16, path.len() as u64, 0, path).0, 0);
    assert_eq!(call(&mut f, r, 20, 16, dir.len() as u64, 1, dir).0, 0);
    assert!(f.descriptions.source.clean_scratch());
}
#[test]
fn write_refusal_is_pre_effect_and_directory_cookies_survive_short_batches() {
    let (mut f, r) = fixture();
    let dir = b"/tmp/pkg-mgr-state.123ABC";
    call(&mut f, r, 19, 16, dir.len() as u64, 0o700, dir);
    let path = b"/tmp/pkg-mgr-state.123ABC/build";
    let (_, fd, _) = call(
        &mut f,
        r,
        16,
        16,
        path.len() as u64,
        1 | 2 | 4 | (0o600 << 16),
        path,
    );
    assert_eq!(call(&mut f, r, 17, fd, 2, 0, b"ok").1, 2);
    let rejected = [b'x'; 4096];
    assert_eq!(call(&mut f, r, 17, fd, 4096, 0, &rejected).0, -28);
    assert_eq!(call(&mut f, r, 3, fd, 0, 1, b"").1, 2);
    let (_, d, _) = call(&mut f, r, 16, 16, dir.len() as u64, 1 | 128, dir);
    let first = call(&mut f, r, 18, d, 24, 0, b"");
    assert_eq!(first.0, 0);
    assert_eq!(first.2[18], 4);
    assert_eq!(&first.2[19..20], b".");
    let second = call(&mut f, r, 18, d, 24, 0, b"");
    assert_eq!(&second.2[19..21], b"..");
    let third = call(&mut f, r, 18, d, 32, 0, b"");
    assert_eq!(&third.2[19..24], b"build");
    assert_eq!(call(&mut f, r, 18, d, 32, 0, b"").2, b"");
    assert_eq!(call(&mut f, r, 20, 16, dir.len() as u64, 1, dir).0, -39);
    let immutable = b"/pkg/state/packages/bytecount.tsv";
    assert_eq!(
        call(&mut f, r, 16, 16, immutable.len() as u64, 2, immutable).0,
        -30
    );
}

#[test]
fn toybox_postorder_removes_the_open_directory_before_closedir() {
    let (mut f, r) = fixture();
    let dir = b"/tmp/pkg-mgr-state.123ABC";
    let length = dir.len() as u64;
    assert_eq!(call(&mut f, r, 19, 16, length, 0o700, dir).0, 0);
    let (status, d, _) = call(&mut f, r, 16, 16, length, 1 | 128, dir);
    assert_eq!(status, 0);
    let (status, alias, _) = call(&mut f, r, 4, d, 1, 0, b"");
    assert_eq!(status, 0);
    assert_eq!(call(&mut f, r, 20, 16, length, 1, dir).0, 0);
    assert_eq!(call(&mut f, r, 16, 16, length, 1, dir).0, -2);
    assert_eq!(call(&mut f, r, 18, d, 64, 0, b"").1, 0);
    let metadata = call(&mut f, r, 14, alias, 0, 0, b"");
    assert_eq!(metadata.0, 0);
    assert_eq!(word(&metadata.2, 2), 0);
    let create = 1 | 2 | 4 | (0o600 << 16);
    assert_eq!(call(&mut f, r, 16, d, 5, create, b"build").0, -2);
    assert_eq!(call(&mut f, r, 5, d, 0, 0, b"").0, 0);
    assert_eq!(call(&mut f, r, 19, 16, length, 0o700, dir).0, -16);
    assert_eq!(call(&mut f, r, 5, alias, 0, 0, b"").0, 0);
    assert_eq!(call(&mut f, r, 19, 16, length, 0o700, dir).0, 0);
}
