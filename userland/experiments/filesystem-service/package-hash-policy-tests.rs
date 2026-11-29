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
        match (parent, name) {
            (1, b"pkg") => Ok(0),
            (2, b"mk") => Ok(1),
            (2, b"bin") => Ok(2),
            (3, b"verify-metadata.sh") => Ok(3),
            (4, b"dirname") => Ok(4),
            (4, b"sha256sum") => Ok(5),
            (2, b"input") => Ok(6),
            _ => Err(Error::Backend(2)),
        }
    }
    fn node(&self, i: usize) -> Node {
        Node::new(
            (i + 2) as u64,
            1,
            self.sizes[i],
            if i < 3 { Kind::Directory } else { Kind::File },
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
fn seed_checks_exact_fixed_roles_phases_offsets_and_final_count() {
    let effects = Cell::new(0);
    let mut owner = Owner::new(store(&effects), Time, 71)
        .unwrap()
        .with_namespace_identity(Identity::new(1000, 1000).unwrap());
    let all = Rights::new(31).unwrap();
    let a = owner.attach(7, all).unwrap();
    let root = a.root.handle;
    let session = a.session;
    assert!(
        owner
            .namespace(7, session, root, Mutation::MakeDirectory(b"other"))
            .is_err()
    );
    assert_eq!(effects.get(), 0);
    owner
        .namespace(7, session, root, Mutation::MakeDirectory(b"pkg"))
        .unwrap();
    let pkg = owner.lookup(7, session, root, b"pkg", all).unwrap().handle;
    owner.select_hash_root(7, session, pkg).unwrap();
    assert!(owner.select_hash_root(7, session, pkg).is_err());
    assert!(
        owner
            .namespace(7, session, pkg, Mutation::MakeDirectory(b"bin"))
            .is_err()
    );
    owner
        .namespace(7, session, pkg, Mutation::MakeDirectory(b"mk"))
        .unwrap();
    owner
        .namespace(7, session, pkg, Mutation::MakeDirectory(b"bin"))
        .unwrap();
    let mk = owner.lookup(7, session, pkg, b"mk", all).unwrap().handle;
    let bin = owner.lookup(7, session, pkg, b"bin", all).unwrap().handle;
    assert!(
        owner
            .namespace(7, session, bin, Mutation::Create(b"verify-metadata.sh"))
            .is_err()
    );
    assert_eq!(effects.get(), 3);
    owner
        .namespace(7, session, mk, Mutation::Create(b"verify-metadata.sh"))
        .unwrap();
    assert!(
        owner
            .namespace(7, session, bin, Mutation::Create(b"sha256sum"))
            .is_err()
    );
    owner
        .namespace(7, session, bin, Mutation::Create(b"dirname"))
        .unwrap();
    owner
        .namespace(7, session, bin, Mutation::Create(b"sha256sum"))
        .unwrap();
    owner
        .namespace(7, session, pkg, Mutation::Create(b"input"))
        .unwrap();
    assert_eq!(effects.get(), 7);
    let rw = Rights::new(22).unwrap();
    let buffer = [0u8; MAX_READ];
    for (parent, name, total) in [
        (mk, &b"verify-metadata.sh"[..], HASH_SCRIPT_BYTES),
        (bin, &b"dirname"[..], HASH_DIRNAME_BYTES),
        (bin, &b"sha256sum"[..], HASH_SHA256SUM_BYTES),
    ] {
        let at = owner.lookup(7, session, parent, name, rw).unwrap().handle;
        assert!(owner.write(7, session, at, 1, &buffer).is_err());
        assert!(owner.write(7, session, at, 0, &buffer[..1]).is_err());
        for offset in (0..total).step_by(MAX_READ) {
            let n = (total - offset).min(MAX_READ);
            owner
                .write(7, session, at, offset as u64, &buffer[..n])
                .unwrap();
        }
        owner.close(7, session, at).unwrap();
    }
    let input = owner.lookup(7, session, pkg, b"input", rw).unwrap().handle;
    assert!(owner.write(7, session, input, 0, b"ABCDEF").is_err());
    owner.write(7, session, input, 0, b"abcdef").unwrap();
    assert_eq!(effects.get(), HASH_SEED_MUTATIONS);
    assert_eq!(owner.mutation_attempts(), HASH_SEED_MUTATIONS);
    assert!(owner.write(7, session, input, 0, b"abcdef").is_err());
    assert_eq!(effects.get(), HASH_SEED_MUTATIONS);
    for (parent, name) in [
        (root, &b"input"[..]),
        (pkg, b"other"),
        (bin, b"verify-metadata.sh"),
    ] {
        assert!(
            owner
                .lookup(7, session, parent, name, Rights::new(18).unwrap())
                .is_err()
        );
    }
}
#[test]
#[cfg(not(fs_package_hash_cold))]
fn seed_rejects_wrong_credentials_before_create() {
    let effects = Cell::new(0);
    let mut owner = Owner::new(store(&effects), Time, 72)
        .unwrap()
        .with_namespace_identity(Identity::new(0, 0).unwrap());
    let a = owner.attach(7, Rights::new(31).unwrap()).unwrap();
    assert!(
        owner
            .namespace(7, a.session, a.root.handle, Mutation::MakeDirectory(b"pkg"))
            .is_err()
    );
    assert_eq!(effects.get(), 0);
}
#[test]
#[cfg(fs_package_hash_cold)]
fn cold_refuses_every_mutation_and_preserves_readonly_metadata_grants() {
    let effects = Cell::new(0);
    let mut existing = store(&effects);
    existing.present = [true; 7];
    existing.sizes = [
        5,
        3,
        4,
        HASH_SCRIPT_BYTES as u64,
        HASH_DIRNAME_BYTES as u64,
        HASH_SHA256SUM_BYTES as u64,
        6,
    ];
    let mut owner = Owner::new(existing, Time, 73)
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
    assert_eq!(
        owner.handles[owner.open(8, grant.session, grant.root.handle).unwrap()]
            .unwrap()
            .rights
            .0,
        19
    );
    assert_eq!(
        owner.handles[owner.open(8, grant.session, grant.home.handle).unwrap()]
            .unwrap()
            .rights
            .0,
        19
    );
    assert!(
        owner
            .namespace(7, a.session, pkg, Mutation::Create(b"input"))
            .is_err()
    );
    assert!(
        owner
            .namespace(7, a.session, pkg, Mutation::MakeDirectory(b"mk"))
            .is_err()
    );
    let at = owner
        .lookup(7, a.session, pkg, b"input", Rights::new(22).unwrap())
        .unwrap()
        .handle;
    assert!(owner.write(7, a.session, at, 0, b"abcdef").is_err());
    assert_eq!(effects.get(), 0);
    assert_eq!(owner.mutation_attempts(), 0);
    assert!(
        owner
            .lookup(
                8,
                grant.session,
                grant.home.handle,
                b"input",
                Rights::new(22).unwrap()
            )
            .is_err()
    );
}
