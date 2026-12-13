// SPDX-License-Identifier: BSD-2-Clause
//! The real FILE facade with local, explicitly observed nodes and no backend work.
extern crate std;
use super::*;
use filesystem_service::Message;
use std::{boxed::Box, vec};

struct Wire(u8);
impl Channel for Wire {
    fn send(&mut self, _: &Message) -> Result<(), i64> {
        panic!("local authority control attempted backend work")
    }
    fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
        assert!(self.0 < 2);
        self.0 += 1;
        out.fill(0);
        out[..8].copy_from_slice(filesystem_service::MAGIC);
        put(out, 2, 1);
        put(out, 3, u64::from(self.0));
        put(out, 4, 1);
        Ok(())
    }
    fn close(&mut self) -> [i64; 2] {
        [0; 2]
    }
}
fn payload() -> Payload<'static> {
    let lengths = [
        4u32, 19, 0, 18531, 4, 9717, 4422, 41089, 3101, 1757, 519, 1, 1, 1, 1, 0, 4, 1286, 6,
    ];
    let mut raw = vec![0; assets::HEADER];
    raw[..8].copy_from_slice(b"AEPQ0002");
    for (at, value) in [(8, 2u32), (12, 4), (16, 19), (20, 2048)] {
        raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
    }
    for (i, length) in lengths.into_iter().enumerate() {
        let id = i + 1;
        let at = id * 64;
        for (offset, value) in [
            (0, id as u32),
            (4, if matches!(id, 1 | 5) { 0o700u32 } else { 0o600 }),
            (8, length),
        ] {
            raw[at + offset..at + offset + 4].copy_from_slice(&value.to_le_bytes());
        }
    }
    Payload::parse(Box::leak(raw.into_boxed_slice()), 4).unwrap()
}
fn binding(slot: u8) -> Binding {
    Binding {
        slot,
        process_generation: 1,
        handle: 0xb0000100 | u64::from(slot + 1),
        map_generation: u64::from(slot) * 10,
    }
}
fn observe(f: &mut Files<Wire>, parent: u8, name: &[u8], directory: bool) -> u8 {
    f.descriptions
        .source
        .namespace
        .observe(
            parent,
            name,
            import_namespace::Metadata {
                object: 0,
                generation: 0,
                size: 0,
                mode: if directory { 0o700 } else { 0o600 },
                directory,
                volatile: true,
            },
        )
        .unwrap()
}
fn fixture() -> (Box<Files<Wire>>, Binding, u8, u8) {
    let mut slot = Box::new(MaybeUninit::<Files<Wire>>::uninit());
    Files::connect_in_place(&mut slot, Wire(0), 1, payload()).unwrap();
    // SAFETY: connect_in_place initialized all fields and the real Client greetings.
    let mut f = unsafe { slot.assume_init() };
    assert_eq!(observe(&mut f, 0, b"pkg", true), source::PKG);
    assert_eq!(observe(&mut f, 0, b"pm", true), source::PM);
    assert_eq!(observe(&mut f, source::PM, b"bin", true), source::BIN);
    assert_eq!(observe(&mut f, source::PM, b"mk", true), source::MK);
    assert_eq!(observe(&mut f, source::PKG, b"state", true), source::STATE);
    assert_eq!(
        observe(&mut f, source::STATE, b"packages", true),
        source::PACKAGES
    );
    observe(&mut f, 0, b"tmp", true);
    let stage = observe(&mut f, source::PKG, b"stage", true);
    let stage = observe(&mut f, stage, b"bytecount", true);
    let entry = observe(&mut f, stage, b"payload", false);
    f.descriptions.source.ready = true;
    f.descriptions.source.contents[0] = b"mawk";
    f.descriptions.source.contents[4] = b"tool";
    let root = binding(1);
    f.admit_root(root).unwrap();
    (f, root, stage, entry)
}
fn pack(args: &[&[u8]]) -> [u8; ARG_BYTES] {
    let env: [&[u8]; 6] = [
        b"PATH=/pm/bin",
        b"LC_ALL=C",
        b"HOME=/pm",
        b"PWD=/pm",
        b"ROOT=/pkg",
        b"TMPDIR=/tmp",
    ];
    let mut raw = [0; ARG_BYTES];
    let mut used = 0usize;
    raw[..2].copy_from_slice(&(args.len() as u16).to_le_bytes());
    raw[2..4].copy_from_slice(&(env.len() as u16).to_le_bytes());
    raw[6..8].copy_from_slice(&1u16.to_le_bytes());
    for (base, values) in [(16, args), (56, env.as_slice())] {
        for (i, value) in values.iter().enumerate() {
            raw[base + i * 2..base + i * 2 + 2].copy_from_slice(&(used as u16).to_le_bytes());
            raw[128 + used..128 + used + value.len()].copy_from_slice(value);
            used += value.len() + 1;
        }
    }
    raw[4..6].copy_from_slice(&(used as u16).to_le_bytes());
    raw
}
fn request(f: &Files<Wire>, b: Binding, op: u64, a: u64, n: u64, c: u64) -> [u8; 64] {
    let mut raw = [0; 64];
    raw[..8].copy_from_slice(MAGIC);
    for (at, v) in [
        (1, op),
        (2, b.map_generation),
        (3, f.sequence[f.view(b).unwrap()]),
        (4, a),
        (5, n),
        (6, c),
    ] {
        put(&mut raw, at, v);
    }
    raw
}
fn call(
    f: &mut Files<Wire>,
    b: Binding,
    op: u64,
    a: u64,
    n: u64,
    c: u64,
    input: &[u8],
) -> (i64, u64) {
    let raw = request(f, b, op, a, n, c);
    let mut work = [0; 4096];
    work[..input.len()].copy_from_slice(input);
    let (reply, _) = f.prepare(b, &raw, &mut work).unwrap();
    f.delivered(b).unwrap();
    (word(&reply, 1) as i64, word(&reply, 4))
}

#[test]
fn find_callback_requires_delivered_entries_current_origin_and_exact_output_scope() {
    let (mut f, root, stage, entry) = fixture();
    let private = b"/tmp/pkg-mgr-state.Ab12Cd";
    assert_eq!(
        call(&mut f, root, 19, 16, private.len() as u64, 0o700, private).0,
        0
    );
    let rows = b"/tmp/pkg-mgr-state.Ab12Cd/.actual.manifest.tmp.Xy12Z3.rows";
    assert_eq!(
        call(
            &mut f,
            root,
            16,
            16,
            rows.len() as u64,
            7 | (0o600 << 16),
            rows
        )
        .0,
        0
    );
    let stage_path = b"/pkg/stage/bytecount";
    let failure = b"/tmp/pkg-mgr-state.Ab12Cd/.actual.manifest.tmp.Xy12Z3.failure";
    let parent = binding(2);
    f.inherit(root, parent).unwrap();
    let find = pack(&[
        b"find",
        stage_path,
        b"-type",
        b"f",
        b"-exec",
        b"sh",
        b"/pm/mk/verify-metadata.sh",
        b"_manifest-rows",
        stage_path,
        rows,
        failure,
        b"{}",
        b"+",
    ]);
    let exec = f.validate_exec(parent, b"/pm/bin/find", &find).unwrap();
    assert!(matches!(exec, Exec::Find { .. }));
    let parent = f
        .exec_committed(parent, parent.map_generation + 1, exec)
        .unwrap();
    assert!(f.fork_allowed(parent).is_ok());
    let callback = pack(&[
        b"sh",
        b"/pm/mk/verify-metadata.sh",
        b"_manifest-rows",
        stage_path,
        rows,
        failure,
        b"/pkg/stage/bytecount/payload",
    ]);
    let first = binding(3);
    f.inherit(parent, first).unwrap();
    assert_eq!(f.fork_allowed(first), Err(Error::Remote(-13)));
    assert_eq!(
        f.validate_exec(first, b"/pm/bin/sh", &callback),
        Err(Error::Remote(-13))
    );
    f.settle(first).unwrap();
    let (status, fd) = call(
        &mut f,
        parent,
        16,
        16,
        stage_path.len() as u64,
        129,
        stage_path,
    );
    assert_eq!(status, 0);
    let raw = request(&f, parent, 18, fd, 4096, 0);
    let mut work = [0; 4096];
    let (reply, n) = f.prepare(parent, &raw, &mut work).unwrap();
    assert_eq!(word(&reply, 1), 0);
    assert!(n > 0);
    assert!(!f.seen_node(parent.slot as usize - 1, entry));
    assert_eq!(f.inherit(parent, binding(4)), Err(Error::Remote(-13)));
    f.delivered(parent).unwrap();
    assert!(f.seen_node(parent.slot as usize - 1, entry));
    let child = binding(4);
    f.inherit(parent, child).unwrap();
    let mut stale = parent;
    stale.map_generation += 1;
    f.views[parent.slot as usize - 1] = Some(stale);
    assert_eq!(
        f.validate_exec(child, b"/pm/bin/sh", &callback),
        Err(Error::Invalid)
    );
    f.views[parent.slot as usize - 1] = Some(parent);
    let exec = f.validate_exec(child, b"/pm/bin/sh", &callback).unwrap();
    assert_eq!(exec, Exec::Shell);
    let child = f
        .exec_committed(child, child.map_generation + 1, exec)
        .unwrap();
    assert_eq!(
        f.validate_exec(child, b"/pm/bin/sh", &callback),
        Err(Error::Remote(-13))
    );
    assert_eq!(
        f.validate_exec(child, b"/pm/bin/rm", &pack(&[b"rm", b"-rf", b"/pkg"])),
        Err(Error::Remote(-13))
    );
    let other = b"/tmp/pkg-mgr-state.Ab12Cd/unrelated";
    assert_eq!(
        call(
            &mut f,
            child,
            16,
            16,
            other.len() as u64,
            6 | (0o600 << 16),
            other
        )
        .0,
        -13
    );
    assert_eq!(
        f.descriptions.source.namespace.resolve(source::ROOT, other),
        Err(-2)
    );
    for op in [19, 20, 25] {
        let c = if op == 19 {
            0o700
        } else if op == 25 {
            0o644
        } else {
            0
        };
        assert_eq!(
            call(&mut f, child, op, 16, rows.len() as u64, c, rows).0,
            -13
        );
    }
    assert_eq!(call(&mut f, child, 26, 16, 2, 16 << 8 | 1, b"ab").0, -13);
    assert_eq!(
        call(&mut f, child, 16, 16, rows.len() as u64, 18, rows).0,
        -13
    );
    let (status, fd) = call(
        &mut f,
        child,
        16,
        16,
        rows.len() as u64,
        38 | (0o600 << 16),
        rows,
    );
    assert_eq!(status, 0);
    assert_eq!(call(&mut f, child, 17, fd, 4, 0, b"row\n"), (0, 4));
    let (status, fd) = call(
        &mut f,
        child,
        16,
        16,
        failure.len() as u64,
        22 | (0o600 << 16),
        failure,
    );
    assert_eq!(status, 0);
    assert_eq!(call(&mut f, child, 17, fd, 4, 0, b"bad\n"), (0, 4));
    assert!(f.descriptions.source.namespace.below(entry, stage));
}

#[test]
fn register_accepts_producer_root_before_script_changes_its_environment() {
    let (mut f, _, _, _) = fixture();
    let work = observe(&mut f, source::PKG, b".binary-work.Ab12Cd", true);
    observe(&mut f, work, b"candidate", true);
    for name in [b"manifest.tsv".as_slice(), b"build.kv", b"deps"] {
        observe(&mut f, work, name, false);
    }
    let args: [&[u8]; 7] = [
        b"sh",
        b"/pm/mk/state.sh",
        b"register",
        b"/pkg/.binary-work.Ab12Cd/candidate",
        b"/pkg/.binary-work.Ab12Cd/manifest.tsv",
        b"/pkg/.binary-work.Ab12Cd/build.kv",
        b"/pkg/.binary-work.Ab12Cd/deps",
    ];
    assert!(f.import_script(&args, b"/pkg"));
    assert!(!f.import_script(&args, b"/pkg/.binary-work.Ab12Cd/candidate"));
}
