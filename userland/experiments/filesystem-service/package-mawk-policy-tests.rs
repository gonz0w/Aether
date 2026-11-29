// SPDX-License-Identifier: BSD-2-Clause
//! Actual enforcing Owner over typed host storage, not on-disk/native evidence.
use super::*;
use core::cell::Cell;
struct Store<'a> {
    effects: &'a Cell<usize>,
    present: [bool; 7],
    sizes: [u64; 7],
}
fn dir(id: u64, size: u64) -> Node {
    Node::new(id, 1, size, Kind::Directory)
}
impl Store<'_> {
    fn done(&self, bytes: usize) -> Completion {
        let n = self.effects.get() + 1;
        self.effects.set(n);
        Completion {
            error: 0,
            txg: n as u64,
            bytes_staged: bytes as u64,
            state: 2,
        }
    }
    fn index(parent: u64, name: &[u8]) -> Result<usize, Error> {
        if parent == 1 && name == b"pkg" {
            return Ok(0);
        }
        if parent == 2 {
            return MAWK_NAMES
                .iter()
                .position(|n| *n == name)
                .map(|i| i + 1)
                .ok_or(Error::Backend(2));
        }
        Err(Error::Backend(2))
    }

    fn node(&self, i: usize) -> Node {
        Node::new(
            (i + 2) as u64,
            1,
            self.sizes[i],
            if i == 0 { Kind::Directory } else { Kind::File },
        )
    }
}
impl Backend for Store<'_> {
    fn root(&mut self) -> Result<Node, Error> {
        Ok(dir(1, 3))
    }
    fn directory(&mut self, at: Node) -> Result<Node, Error> {
        if at.object == 1 {
            return Ok(dir(1, 3));
        }
        Ok(self.node(at.object as usize - 2))
    }
    fn lookup(&mut self, at: Node, name: &[u8]) -> Result<Node, Error> {
        let i = Self::index(at.object, name)?;
        if !self.present[i] {
            return Err(Error::Backend(2));
        }
        Ok(self.node(i))
    }
    fn read(&mut self, _: Node, _: u64, _: &mut [u8]) -> Result<usize, Error> {
        panic!("mutation policy never reads payload")
    }
    fn mutate(&mut self, parent: Node, op: Namespace<'_>, _: Utc) -> Result<Completion, Lost> {
        let (name, uid, gid, directory) = match op {
            Namespace::Create { name, uid, gid } => (name, uid, gid, false),
            Namespace::MakeDirectory { name, uid, gid } => (name, uid, gid, true),
            _ => panic!("unselected mutation"),
        };
        assert_eq!((uid, gid), (1000, 1000));
        let i = Self::index(parent.object, name).unwrap();
        assert!(!self.present[i]);
        self.present[i] = true;
        self.sizes[i] = if directory { 2 } else { 0 };
        if parent.object != 1 {
            self.sizes[parent.object as usize - 2] += 1;
        }
        Ok(self.done(0))
    }
    fn write(&mut self, at: Node, offset: u64, bytes: &[u8], _: Utc) -> Result<Completion, Lost> {
        let i = at.object as usize - 2;
        assert_eq!(self.sizes[i], offset);
        self.sizes[i] = offset + bytes.len() as u64;
        Ok(self.done(bytes.len()))
    }
}
struct Time;
impl Clock for Time {
    fn utc(&mut self) -> Result<Utc, Error> {
        Ok(Utc {
            seconds: 1,
            nanoseconds: 0,
        })
    }
}
fn store(effects: &Cell<usize>) -> Store<'_> {
    Store {
        effects,
        present: [false; 7],
        sizes: [0; 7],
    }
}
#[test]
#[cfg(not(fs_package_hash_cold))]
fn seed_enforces_six_names_order_actual_identity_and_exact_chunks_before_effects() {
    let effects = Cell::new(0);
    let mut owner = Owner::new(store(&effects), Time, 71)
        .unwrap()
        .with_namespace_identity(Identity::new(1000, 1000).unwrap());
    let all = Rights::new(31).unwrap();
    let a = owner.attach(7, all).unwrap();
    let session = a.session;
    assert!(
        owner
            .namespace(7, session, a.root.handle, Mutation::MakeDirectory(b"other"))
            .is_err()
    );
    owner
        .namespace(7, session, a.root.handle, Mutation::MakeDirectory(b"pkg"))
        .unwrap();
    let pkg = owner
        .lookup(7, session, a.root.handle, b"pkg", all)
        .unwrap()
        .handle;
    owner.select_hash_root(7, session, pkg).unwrap();
    assert!(owner.select_hash_root(7, session, pkg).is_err());
    for name in MAWK_NAMES {
        assert!(
            owner
                .namespace(7, session, pkg, Mutation::Create(b"other"))
                .is_err()
        );
        owner
            .namespace(7, session, pkg, Mutation::Create(name))
            .unwrap();
    }
    assert_eq!(effects.get(), 7);
    let bytes = [0; MAX_READ];
    let rw = Rights::new(22).unwrap();
    for (name, total) in MAWK_NAMES.into_iter().zip(MAWK_BYTES) {
        let at = owner.lookup(7, session, pkg, name, rw).unwrap().handle;
        assert!(owner.write(7, session, at, 1, &bytes[..1]).is_err());
        assert!(
            owner
                .write(7, session, at, 0, &bytes[..total.min(MAX_READ) - 1])
                .is_err()
        );
        for offset in (0..total).step_by(MAX_READ) {
            let n = (total - offset).min(MAX_READ);
            owner
                .write(7, session, at, offset as u64, &bytes[..n])
                .unwrap();
        }
        assert!(owner.write(7, session, at, 0, &bytes[..1]).is_err());
        owner.close(7, session, at).unwrap();
    }
    assert_eq!(effects.get(), HASH_SEED_MUTATIONS);
    assert_eq!(owner.mutation_attempts(), HASH_SEED_MUTATIONS);
    for name in [b"mk".as_slice(), b"bin", b"input", b"other"] {
        assert!(owner.lookup(7, session, pkg, name, rw).is_err());
    }
    assert!(
        owner
            .namespace(7, session, pkg, Mutation::Create(b"check.sh"))
            .is_err()
    );
    assert_eq!(effects.get(), HASH_SEED_MUTATIONS);
}
#[test]
#[cfg(fs_package_hash_cold)]
fn cold_keeps_actual_files_readonly_and_all_effects_zero() {
    let effects = Cell::new(0);
    let mut existing = store(&effects);
    existing.present = [true; 7];
    existing.sizes[0] = 8;
    for (at, n) in MAWK_BYTES.into_iter().enumerate() {
        existing.sizes[at + 1] = n as u64;
    }
    let mut owner = Owner::new(existing, Time, 71)
        .unwrap()
        .with_namespace_identity(Identity::new(1000, 1000).unwrap());
    let all = Rights::new(31).unwrap();
    let a = owner.attach(7, all).unwrap();
    let pkg = owner
        .lookup(7, a.session, a.root.handle, b"pkg", all)
        .unwrap()
        .handle;
    owner.select_hash_root(7, a.session, pkg).unwrap();
    let grant = owner.attach_home(7, a.session, pkg, 8).unwrap();
    for name in MAWK_NAMES {
        assert!(
            owner
                .namespace(7, a.session, pkg, Mutation::Create(name))
                .is_err()
        );
        let at = owner
            .lookup(7, a.session, pkg, name, Rights::new(22).unwrap())
            .unwrap()
            .handle;
        assert!(owner.write(7, a.session, at, 0, b"x").is_err());
        assert!(
            owner
                .lookup(
                    8,
                    grant.session,
                    grant.home.handle,
                    name,
                    Rights::new(22).unwrap()
                )
                .is_err()
        );
        owner.close(7, a.session, at).unwrap();
    }
    assert_eq!(effects.get(), 0);
    assert_eq!(owner.mutation_attempts(), 0);
}
