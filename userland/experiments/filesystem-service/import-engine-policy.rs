// SPDX-License-Identifier: BSD-2-Clause
//! Closed native bytecount import: held provenance, one invocation, two publications.
use super::*;

const fn number(raw: &str) -> usize {
    let bytes = raw.as_bytes();
    let mut n = 0;
    let mut i = 0;
    while i < bytes.len() {
        assert!(bytes[i] >= b'0' && bytes[i] <= b'9');
        n = n * 10 + (bytes[i] - b'0') as usize;
        i += 1;
    }
    n
}
pub const IMPORT_PHASE: usize = number(env!("AETHER_PACKAGE_IMPORT_PHASE"));
pub const HASH_SEED_MUTATIONS: usize = number(env!("AETHER_PACKAGE_HASH_SEED_MUTATIONS"));
const _: () = {
    assert!(IMPORT_PHASE >= 1 && IMPORT_PHASE <= 8);
    assert!(matches!(HASH_SEED_MUTATIONS, 0..=80));
};
pub const QUERY_FILES: [(usize, &[u8]); 19] = [
    (2, b"awk"),
    (0, b".pkg-mgr-root"),
    (4, b"world"),
    (3, b"binary.sh"),
    (2, b"toybox"),
    (3, b"state.sh"),
    (3, b"check-root.sh"),
    (3, b"verify-metadata.sh"),
    (3, b"state-schema.awk"),
    (3, b"state-views.awk"),
    (3, b"file-mode.sh"),
    (6, b"artifact.kv"),
    (6, b"package.tsv"),
    (6, b"target.kv"),
    (6, b"modes.tsv"),
    (6, b"dependencies.tsv"),
    (7, env!("AETHER_PACKAGE_IMPORT_ELF_SHA256").as_bytes()),
    (7, env!("AETHER_PACKAGE_IMPORT_LICENSE_SHA256").as_bytes()),
    (0, b"input"),
];
pub const QUERY_BYTES: [usize; 19] = [
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_1")),
    19,
    0,
    18531,
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_5")),
    9717,
    4422,
    41089,
    3101,
    1757,
    519,
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_12")),
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_13")),
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_14")),
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_15")),
    0,
    number(env!("AETHER_PACKAGE_IMPORT_BYTES_17")),
    1286,
    6,
];
const DIRECTORIES: [&[u8]; 8] = [
    b"/pkg",
    b"/pm",
    b"/pm/bin",
    b"/pm/mk",
    b"/pkg/state",
    b"/pkg/state/packages",
    b"/bundle",
    b"/bundle/files",
];
// Fixed inputs (19 files +8 directories), plus at most one new object per
// currently admitted mutation. This is storage for provenance, not extra grants.
const LEASES: usize = 27 + 80;
#[derive(Clone, Copy)]
struct Path {
    raw: [u8; 255],
    len: usize,
}
impl Path {
    const fn empty() -> Self {
        Self {
            raw: [0; 255],
            len: 0,
        }
    }
    fn bytes(&self) -> &[u8] {
        &self.raw[..self.len]
    }
    fn append(self, leaf: &[u8]) -> Result<Self, Error> {
        if leaf.is_empty()
            || leaf.len() > 255
            || matches!(leaf, b"." | b"..")
            || leaf.contains(&0)
            || leaf.contains(&b'/')
        {
            return Err(Error::Invalid);
        }
        let mut out = self;
        let end = out
            .len
            .checked_add(1 + leaf.len())
            .filter(|n| *n <= 255)
            .ok_or(Error::Invalid)?;
        out.raw[out.len] = b'/';
        out.raw[out.len + 1..end].copy_from_slice(leaf);
        out.len = end;
        Ok(out)
    }
    fn under(&self, prefix: &[u8]) -> bool {
        self.bytes() == prefix
            || self
                .bytes()
                .strip_prefix(prefix)
                .is_some_and(|rest| rest.starts_with(b"/"))
    }
}
#[derive(Clone, Copy)]
struct Lease {
    node: Node,
    parent: Node,
    name: [u8; 64],
    length: u8,
    created: bool,
}
impl Lease {
    fn name(&self) -> &[u8] {
        &self.name[..usize::from(self.length)]
    }
}
pub(super) struct Guard {
    leases: [Option<Lease>; LEASES],
    root: Node,
    invocation: Option<Node>,
    stage: bool,
    record: bool,
    output: bool,
    output_created: bool,
}
impl Guard {
    pub(super) const fn new(root: Node) -> Self {
        Self {
            leases: [None; LEASES],
            root,
            invocation: None,
            stage: false,
            record: false,
            output: false,
            output_created: false,
        }
    }
    fn lease(&self, node: Node) -> Result<Lease, Error> {
        self.leases
            .iter()
            .flatten()
            .find(|l| l.node.identity() == node.identity())
            .copied()
            .ok_or(Error::Denied)
    }
    fn path(&self, node: Node, root: Node) -> Result<Path, Error> {
        if root.identity() != self.root.identity() {
            return Err(Error::Denied);
        }
        let mut path = Path::empty();
        let mut at = path.raw.len();
        let mut current = node;
        for _ in 0..=LEASES {
            if current.identity() == root.identity() {
                let len = path.raw.len() - at;
                path.raw.copy_within(at.., 0);
                path.len = len;
                return Ok(path);
            }
            let lease = self.lease(current)?;
            let name = lease.name();
            at = at.checked_sub(name.len() + 1).ok_or(Error::Invalid)?;
            path.raw[at] = b'/';
            path.raw[at + 1..at + 1 + name.len()].copy_from_slice(name);
            current = lease.parent;
        }
        Err(Error::InvalidMetadata)
    }
    fn invocation_path(&self) -> Result<Path, Error> {
        self.path(self.invocation.ok_or(Error::Denied)?, self.root)
    }
    fn private(&self, path: Path) -> bool {
        self.invocation_path().is_ok_and(|p| path.under(p.bytes()))
    }
    fn is_new_invocation(path: Path) -> bool {
        path.bytes()
            .strip_prefix(b"/pkg/.binary-work.")
            .is_some_and(|tail| tail.len() == 6 && tail.iter().all(u8::is_ascii_alphanumeric))
    }
    fn record(&mut self, node: Node, parent: Node, path: Path, created: bool) -> Result<(), Error> {
        let leaf = path
            .bytes()
            .rsplit(|v| *v == b'/')
            .next()
            .ok_or(Error::Invalid)?;
        // Every selected component fits64 bytes, including content digest names.
        // Refuse a larger observed name; enumeration still returns its real bytes.
        if leaf.is_empty()
            || leaf.len() > 64
            || self.path(parent, self.root)?.append(leaf)?.bytes() != path.bytes()
        {
            return Err(Error::Invalid);
        }
        if let Some(lease) = self
            .leases
            .iter_mut()
            .flatten()
            .find(|l| l.parent.identity() == parent.identity() && l.name() == leaf)
        {
            if lease.node.identity() != node.identity() || lease.node.kind != node.kind {
                return Err(Error::Stale);
            }
            lease.node = node;
            lease.created |= created;
            return Ok(());
        }
        if self
            .leases
            .iter()
            .flatten()
            .any(|l| l.node.identity() == node.identity())
        {
            return Err(Error::InvalidMetadata);
        }
        if created && Self::is_new_invocation(path) && self.invocation.is_some() {
            return Err(Error::Denied);
        }
        let slot = self
            .leases
            .iter_mut()
            .find(|l| l.is_none())
            .ok_or(Error::Full)?;
        let mut name = [0; 64];
        name[..leaf.len()].copy_from_slice(leaf);
        *slot = Some(Lease {
            node,
            parent,
            name,
            length: leaf.len() as u8,
            created,
        });
        if created && Self::is_new_invocation(path) {
            self.invocation = Some(node)
        }
        Ok(())
    }
    fn read_path(&self, path: Path) -> bool {
        DIRECTORIES.contains(&path.bytes())
            || QUERY_FILES.iter().any(|(i, name)| {
                let base = DIRECTORIES[*i];
                path.bytes()
                    .strip_prefix(base)
                    .is_some_and(|rest| rest.first() == Some(&b'/') && &rest[1..] == *name)
            })
            || path.bytes() == b"/pkg/.replacement"
            || path.under(b"/pkg/state")
            || path.under(b"/pkg/stage")
            || path.bytes() == b"/pkg/output"
            || self.private(path)
            || IMPORT_PHASE == 4 && self.invocation.is_none() && Self::is_new_invocation(path)
    }
    fn creation(&self, path: Path, directory: bool) -> bool {
        if IMPORT_PHASE == 4 {
            return self.private(path)
                || (self.invocation.is_none() && directory && Self::is_new_invocation(path))
                || (directory && path.bytes() == b"/pkg/stage" && !self.record);
        }
        IMPORT_PHASE == 8 && !directory && path.bytes() == b"/pkg/output"
    }
    fn removable(&self, lease: Lease) -> bool {
        IMPORT_PHASE == 4
            && lease.created
            && (self.path(lease.node, self.root).is_ok_and(|path| {
                self.private(path)
                    || self.stage && !self.record && path.under(b"/pkg/stage/bytecount")
            }))
    }
}

impl<B: Backend, C: Clock> Owner<B, C> {
    pub(super) fn import_write_committed(&mut self, file: Node) -> Result<(), Error> {
        if IMPORT_PHASE == 8
            && self
                .import_guard
                .path(file, self.root)
                .is_ok_and(|path| path.bytes() == b"/pkg/output")
        {
            self.import_output(file, 2, true)?;
            self.import_guard.output_created = self.import_guard.lease(file)?.created;
            self.import_guard.output = true;
        }
        Ok(())
    }
    pub(super) fn import_finish(&self) -> Result<(), Error> {
        let complete = match IMPORT_PHASE {
            1..=3 => self.writes == HASH_SEED_MUTATIONS,
            4 => {
                self.import_guard.stage
                    && self.import_guard.record
                    && self
                        .import_guard
                        .invocation
                        .is_some_and(|node| self.import_guard.lease(node).is_err())
            }
            5..=7 => self.writes == 0,
            8 => {
                self.import_guard.output
                    && self.writes
                        == if self.import_guard.output_created {
                            2
                        } else {
                            1
                        }
            }
            _ => false,
        };
        complete.then_some(()).ok_or(Error::Denied)
    }
    pub(super) fn import_directory(&self, node: Node) -> Result<(), Error> {
        let path = self.import_guard.path(node, self.root)?;
        self.import_guard
            .read_path(path)
            .then_some(())
            .ok_or(Error::Denied)
    }
    pub fn select_hash_root(
        &mut self,
        peer: u64,
        session: Session,
        root: Handle,
    ) -> Result<(), Error> {
        self.validate_home_source(peer, session, root)?;
        let node = self.handles[self.open(peer, session, root)?]
            .ok_or(Error::Stale)?
            .node;
        if self.query_directories[0].is_some()
            || self.import_guard.path(node, self.root)?.bytes() != b"/pkg"
        {
            return Err(Error::Denied);
        }
        self.query_directories[0] = Some(node);
        Ok(())
    }
    pub(super) fn hash_lookup(&self, parent: Node, name: &[u8]) -> Result<(), Error> {
        let path = self.import_guard.path(parent, self.root)?.append(name)?;
        self.import_guard
            .read_path(path)
            .then_some(())
            .ok_or(Error::Denied)
    }
    pub(super) fn hash_lookup_observed(
        &mut self,
        parent: Node,
        name: &[u8],
        node: Node,
    ) -> Result<(), Error> {
        let path = self.import_guard.path(parent, self.root)?.append(name)?;
        let metadata = self.backend.as_mut().ok_or(Error::Closed)?.metadata(node)?;
        if metadata.parent != parent.identity().0
            || (metadata.node.object, metadata.node.generation) != node.identity()
        {
            return Err(Error::InvalidMetadata);
        }
        self.import_guard.record(node, parent, path, false)?;
        for (i, expected) in DIRECTORIES.iter().enumerate().take(6).skip(1) {
            if path.bytes() == *expected {
                if node.kind != Kind::Directory {
                    return Err(Error::InvalidMetadata);
                }
                self.query_directories[i] = Some(node);
            }
        }
        Ok(())
    }
    pub(super) fn import_created(
        &mut self,
        parent: Node,
        name: &[u8],
        node: Node,
    ) -> Result<(), Error> {
        let path = self.import_guard.path(parent, self.root)?.append(name)?;
        self.import_guard.record(node, parent, path, true)
    }
    pub(super) fn import_removed(&mut self, node: Node) {
        for lease in &mut self.import_guard.leases {
            if lease.is_some_and(|l| l.node.identity() == node.identity()) {
                *lease = None
            }
        }
    }
    pub(super) fn hash_namespace(&self, parent: Node, op: &Mutation<'_>) -> Result<(), Error> {
        if self
            .identity
            .is_none_or(|id| id.credentials() != (1000, 1000))
        {
            return Err(Error::Denied);
        }
        let (name, directory) = match op {
            Mutation::Create(name) => (*name, false),
            Mutation::MakeDirectory(name) => (*name, true),
            Mutation::Remove(name) | Mutation::RemoveDirectory(name) => {
                let path = self.import_guard.path(parent, self.root)?.append(name)?;
                return self
                    .import_guard
                    .leases
                    .iter()
                    .flatten()
                    .find(|l| {
                        self.import_guard
                            .path(l.node, self.root)
                            .is_ok_and(|p| p.bytes() == path.bytes())
                    })
                    .filter(|l| self.import_guard.removable(**l))
                    .map(|_| ())
                    .ok_or(Error::Denied);
            }
            Mutation::Rename(_, _) => return Err(Error::Denied),
        };
        if name.len() > 64 {
            return Err(Error::Invalid);
        }
        let path = self.import_guard.path(parent, self.root)?.append(name)?;
        let allowed = if IMPORT_PHASE <= 3 {
            if IMPORT_PHASE == 1 && self.writes < 8 {
                directory && path.bytes() == DIRECTORIES[self.writes]
            } else {
                let created = if IMPORT_PHASE == 1 {
                    self.writes.saturating_sub(8)
                } else {
                    self.writes
                };
                let selected = (0..19)
                    .filter(|i| match IMPORT_PHASE {
                        1 => *i < 3,
                        2 => *i == 4,
                        3 => *i == 3 || *i >= 5,
                        _ => false,
                    })
                    .nth(created);
                !directory
                    && selected.is_some_and(|i| {
                        let (dir, leaf) = QUERY_FILES[i];
                        path.bytes()
                            .strip_prefix(DIRECTORIES[dir])
                            .is_some_and(|r| r.first() == Some(&b'/') && &r[1..] == leaf)
                    })
            }
        } else {
            self.import_guard.creation(path, directory)
        };
        allowed.then_some(()).ok_or(Error::Denied)
    }
    pub(super) fn hash_write(
        &mut self,
        file: Node,
        offset: u64,
        bytes: &[u8],
    ) -> Result<(), Error> {
        let lease = self.import_guard.lease(file)?;
        let path = self.import_guard.path(file, self.root)?;
        if IMPORT_PHASE == 4 {
            return (lease.created && self.import_guard.private(path))
                .then_some(())
                .ok_or(Error::Denied);
        }
        if IMPORT_PHASE == 8 {
            if !(path.bytes() == b"/pkg/output"
                && offset == 0
                && bytes == b"6\n"
                && !self.import_guard.output
                && self.writes == usize::from(lease.created))
            {
                return Err(Error::Denied);
            }
            return self.import_output(file, if lease.created { 0 } else { 2 }, !lease.created);
        }
        if IMPORT_PHASE > 3 {
            return Err(Error::Denied);
        }
        let count = if IMPORT_PHASE == 1 {
            11
        } else if IMPORT_PHASE == 2 {
            1
        } else {
            15
        };
        let mut first = count;
        for i in (0..19).filter(|i| match IMPORT_PHASE {
            1 => *i < 3,
            2 => *i == 4,
            3 => *i == 3 || *i >= 5,
            _ => false,
        }) {
            let end = first + QUERY_BYTES[i].div_ceil(MAX_READ);
            if (first..end).contains(&self.writes) {
                let expected = (self.writes - first) * MAX_READ;
                let (dir, name) = QUERY_FILES[i];
                return (path
                    .bytes()
                    .strip_prefix(DIRECTORIES[dir])
                    .is_some_and(|r| r.first() == Some(&b'/') && &r[1..] == name)
                    && offset == expected as u64
                    && file.size == offset
                    && bytes.len() == (QUERY_BYTES[i] - expected).min(MAX_READ))
                .then_some(())
                .ok_or(Error::Denied);
            }
            first = end;
        }
        Err(Error::Denied)
    }
}

impl<B: Backend, C: Clock> Owner<B, C> {
    fn import_output(&mut self, file: Node, size: u64, contents: bool) -> Result<(), Error> {
        self.import_current(file)?;
        let value = self.backend.as_mut().ok_or(Error::Closed)?.metadata(file)?;
        if value.node.mode != 0o100600
            || value.uid != 1000
            || value.gid != 1000
            || value.links != 1
            || value.node.size != size
        {
            return Err(Error::Denied);
        }
        if contents {
            let mut bytes = [0; 2];
            if self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .read(file, 0, &mut bytes)?
                != 2
                || bytes != *b"6\n"
            {
                return Err(Error::InvalidMetadata);
            }
        }
        Ok(())
    }
    fn import_current(&mut self, node: Node) -> Result<(), Error> {
        let lease = self.import_guard.lease(node)?;
        let value = self.backend.as_mut().ok_or(Error::Closed)?.metadata(node)?;
        if (value.node.object, value.node.generation) != node.identity()
            || value.parent != lease.parent.identity().0
            || value.node.mode & 0o170000
                != if node.kind == Kind::Directory {
                    0o040000
                } else {
                    0o100000
                }
        {
            return Err(Error::InvalidMetadata);
        }
        let parent = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .directory(lease.parent)?;
        if parent.identity() != lease.parent.identity() {
            return Err(Error::Stale);
        }
        let name = lease.name();
        let named = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .lookup(parent, name)?;
        if named.identity() != node.identity() || named.kind != node.kind {
            return Err(Error::Stale);
        }
        Ok(())
    }
    fn import_effect(
        &mut self,
        operation: ImportMutation<'_>,
        noop: bool,
    ) -> Result<Completion, Error> {
        if self.writes == MUTATION_LIMIT || self.write_used {
            return Err(Error::WriteLimit);
        }
        let utc = self.clock.utc()?;
        if utc.seconds > i64::MAX as u64 || utc.nanoseconds >= 1_000_000_000 {
            return Err(Error::Clock);
        }
        self.writes = self.writes.checked_add(1).ok_or(Error::WriteLimit)?;
        self.write_used = true;
        let result = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .import_mutation(operation, utc);
        let completion = match result {
            Ok(c) => c,
            Err(Lost) => {
                self.retire();
                return Err(Error::Uncertain);
            }
        };
        if completion.error == 0
            && completion.bytes_staged == 0
            && ((completion.state == 2 && completion.txg > 0)
                || (noop && completion.state == 0 && completion.txg == 0))
        {
            self.write_used = false;
            return Ok(completion);
        }
        self.retire();
        if (1..=4095).contains(&completion.error) && completion.bytes_staged == 0 {
            if completion.state == 0 && completion.txg == 0 {
                return Err(Error::Backend(completion.error));
            }
            if completion.state == 1 || completion.state == 2 && completion.txg > 0 {
                return Err(Error::WriteFailed(completion));
            }
        }
        Err(Error::InvalidCompletion)
    }
    pub fn import_mode(
        &mut self,
        peer: u64,
        session: Session,
        handle: Handle,
        permissions: u64,
    ) -> Result<Completion, Error> {
        let opened = self.handles[self.open(peer, session, handle)?].ok_or(Error::Stale)?;
        if IMPORT_PHASE != 4 || !opened.rights.contains(Rights::WRITE) {
            return Err(Error::Denied);
        }
        let lease = self.import_guard.lease(opened.node)?;
        let path = self.import_guard.path(opened.node, self.root)?;
        if !lease.created
            || !self.import_guard.private(path)
            || !matches!(
                (opened.node.kind, permissions),
                (Kind::File, 0o600 | 0o644 | 0o700 | 0o755) | (Kind::Directory, 0o700)
            )
        {
            return Err(Error::Denied);
        }
        self.import_current(opened.node)?;
        self.import_effect(
            ImportMutation::Mode {
                node: opened.node,
                permissions,
            },
            true,
        )
    }
    pub fn import_rename(
        &mut self,
        peer: u64,
        session: Session,
        directories: (Handle, Handle),
        child: Handle,
        from: &[u8],
        to: &[u8],
    ) -> Result<Completion, Error> {
        let (source, destination) = directories;
        let from_open = self.handles[self.open(peer, session, source)?].ok_or(Error::Stale)?;
        let to_open = self.handles[self.open(peer, session, destination)?].ok_or(Error::Stale)?;
        let child_open = self.handles[self.open(peer, session, child)?].ok_or(Error::Stale)?;
        let required = Rights::new(9)?;
        if IMPORT_PHASE != 4
            || !from_open.rights.contains(required)
            || !to_open.rights.contains(required)
            || from_open.node.kind != Kind::Directory
            || to_open.node.kind != Kind::Directory
        {
            return Err(Error::Denied);
        }
        let old = self
            .import_guard
            .path(from_open.node, self.root)?
            .append(from)?;
        let new = self
            .import_guard
            .path(to_open.node, self.root)?
            .append(to)?;
        let lease = self.import_guard.lease(child_open.node)?;
        if !lease.created
            || self.import_guard.path(child_open.node, self.root)?.bytes() != old.bytes()
            || lease.parent.identity() != from_open.node.identity()
            || old.bytes() == new.bytes()
        {
            return Err(Error::Denied);
        }
        let private = self.import_guard.private(old) && self.import_guard.private(new);
        let stage = self
            .import_guard
            .invocation_path()?
            .append(b"candidate")?
            .append(b"stage")?
            .append(b"bytecount")?;
        let record = self
            .import_guard
            .invocation_path()?
            .append(b"candidate")?
            .append(b"state")?
            .append(b"packages")?
            .append(b"bytecount.tsv")?;
        let publish_stage = !self.import_guard.stage
            && !self.import_guard.record
            && child_open.node.kind == Kind::Directory
            && old.bytes() == stage.bytes()
            && new.bytes() == b"/pkg/stage/bytecount";
        let publish_record = self.import_guard.stage
            && !self.import_guard.record
            && child_open.node.kind == Kind::File
            && old.bytes() == record.bytes()
            && new.bytes() == b"/pkg/state/packages/bytecount.tsv";
        if !private && !publish_stage && !publish_record {
            return Err(Error::Denied);
        }
        self.import_current(from_open.node)?;
        self.import_current(to_open.node)?;
        self.import_current(child_open.node)?;
        let named = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .lookup(from_open.node, from)?;
        if named.identity() != child_open.node.identity() || named.kind != child_open.node.kind {
            return Err(Error::Stale);
        }
        for entry in self.import_guard.leases.iter().flatten() {
            let path = self.import_guard.path(entry.node, self.root)?;
            if path.under(old.bytes()) && new.len + path.len - old.len > 255 {
                return Err(Error::Invalid);
            }
        }
        if to.len() > 64 {
            return Err(Error::Invalid);
        }
        let value = self.import_effect(
            ImportMutation::Rename {
                source: from_open.node,
                destination: to_open.node,
                child: child_open.node,
                from,
                to,
            },
            false,
        )?;
        // Proven descendants retain their parent identities; changing only this
        // held edge updates their reconstructed physical paths automatically.
        if let Some(record) = self
            .import_guard
            .leases
            .iter_mut()
            .flatten()
            .find(|l| l.node.identity() == child_open.node.identity())
        {
            record.parent = to_open.node;
            record.name.fill(0);
            record.name[..to.len()].copy_from_slice(to);
            record.length = to.len() as u8;
        }
        self.import_guard.stage |= publish_stage;
        self.import_guard.record |= publish_record;
        let checked = (|| {
            let named = self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .lookup(to_open.node, to)?;
            if named.identity() != child_open.node.identity() || named.kind != child_open.node.kind
            {
                return Err(Error::InvalidMetadata);
            }
            let actual = self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .metadata(named)?;
            if actual.parent != to_open.node.identity().0 {
                return Err(Error::InvalidMetadata);
            }
            Ok(())
        })();
        if checked.is_err() {
            self.retire();
            return Err(Error::WriteFailed(Completion { error: 5, ..value }));
        }
        for parent in [from_open.node, to_open.node] {
            let refreshed = match self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .directory(parent)
            {
                Ok(node) => node,
                Err(_) => {
                    self.retire();
                    return Err(Error::WriteFailed(Completion { error: 5, ..value }));
                }
            };
            if refreshed.identity() != parent.identity() {
                self.retire();
                return Err(Error::WriteFailed(Completion { error: 5, ..value }));
            }
            for open in self.handles.iter_mut().flatten() {
                if open.node.identity() == refreshed.identity() {
                    open.node = refreshed
                }
            }
        }
        Ok(value)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[derive(Clone, Copy)]
    struct Item {
        node: Node,
        parent: u64,
        name: &'static [u8],
        mode: u64,
    }
    struct Storage {
        items: [Item; 14],
        effects: usize,
        fail: bool,
        output: [u8; 2],
    }
    fn item(id: u64, parent: u64, name: &'static [u8], directory: bool) -> Item {
        Item {
            node: Node::new(
                id,
                1,
                if directory { 2 } else { 0 },
                if directory {
                    Kind::Directory
                } else {
                    Kind::File
                },
            ),
            parent,
            name,
            mode: if directory { 0o040700 } else { 0o100600 },
        }
    }
    impl Storage {
        fn new() -> Self {
            Self {
                items: [
                    item(1, 1, b"", true),
                    item(2, 1, b"pkg", true),
                    item(3, 2, b".binary-work.A1b2C3", true),
                    item(4, 3, b"candidate", true),
                    item(5, 4, b"stage", true),
                    item(6, 5, b"bytecount", true),
                    item(7, 4, b"state", true),
                    item(8, 7, b"packages", true),
                    item(9, 8, b"bytecount.tsv", false),
                    item(10, 2, b"stage", true),
                    item(11, 2, b"state", true),
                    item(12, 11, b"packages", true),
                    item(13, 6, b"payload", false),
                    item(14, 2, b".pkg-mgr-root", false),
                ],
                effects: 0,
                fail: false,
                output: *b"6\n",
            }
        }
    }
    impl Backend for Storage {
        fn root(&mut self) -> Result<Node, Error> {
            Ok(self.items[0].node)
        }
        fn lookup(&mut self, parent: Node, name: &[u8]) -> Result<Node, Error> {
            self.items
                .iter()
                .find(|i| i.parent == parent.identity().0 && i.name == name)
                .map(|i| i.node)
                .ok_or(Error::Backend(2))
        }
        fn directory(&mut self, node: Node) -> Result<Node, Error> {
            Ok(self.items[(node.identity().0 - 1) as usize].node)
        }
        fn directory_entries(
            &mut self,
            directory: Node,
            out: &mut [u8; MAX_READ],
        ) -> Result<usize, Error> {
            assert_eq!(directory.identity(), self.items[1].node.identity());
            out[..20].copy_from_slice(b"\x01\0\0\0\0\0\0\0\x08\0\x04\0.removal");
            Ok(20)
        }
        fn metadata(&mut self, node: Node) -> Result<Metadata, Error> {
            let i = self.items[(node.identity().0 - 1) as usize];
            Ok(Metadata {
                node: filesystem_metadata::Node {
                    object: i.node.object,
                    generation: i.node.generation,
                    size: i.node.size,
                    mode: i.mode,
                },
                parent: i.parent,
                links: 1,
                uid: 1000,
                gid: 1000,
                ..Metadata::default()
            })
        }
        fn read(&mut self, node: Node, offset: u64, bytes: &mut [u8]) -> Result<usize, Error> {
            assert_eq!(node.identity().0, 14);
            assert_eq!(offset, 0);
            assert_eq!(bytes.len(), 2);
            bytes.copy_from_slice(&self.output);
            Ok(2)
        }
        fn write(
            &mut self,
            node: Node,
            offset: u64,
            bytes: &[u8],
            _: Utc,
        ) -> Result<Completion, Lost> {
            assert_eq!(node.identity().0, 14);
            assert_eq!(offset, 0);
            assert_eq!(bytes, b"6\n");
            self.effects += 1;
            self.items[13].node.size = 2;
            self.output = if self.fail { *b"7\n" } else { *b"6\n" };
            Ok(Completion {
                error: 0,
                txg: 10,
                bytes_staged: 2,
                state: 2,
            })
        }
        fn mutate(&mut self, _: Node, _: Namespace<'_>, _: Utc) -> Result<Completion, Lost> {
            panic!("unexpected legacy mutation")
        }
        fn import_mutation(
            &mut self,
            operation: ImportMutation<'_>,
            _: Utc,
        ) -> Result<Completion, Lost> {
            self.effects += 1;
            if self.fail {
                return Ok(Completion {
                    error: 5,
                    txg: 10,
                    bytes_staged: 0,
                    state: 1,
                });
            }
            let mut noop = false;
            match operation {
                ImportMutation::Mode { node, permissions } => {
                    let i = &mut self.items[(node.identity().0 - 1) as usize];
                    noop = i.mode & 0o777 == permissions;
                    i.mode = (i.mode & 0o170000) | permissions
                }
                ImportMutation::Rename {
                    destination,
                    child,
                    to,
                    ..
                } => {
                    let i = &mut self.items[(child.identity().0 - 1) as usize];
                    i.parent = destination.identity().0;
                    i.name = if to == b"bytecount" {
                        b"bytecount"
                    } else if to == b"bytecount.tsv" {
                        b"bytecount.tsv"
                    } else {
                        panic!("unexpected destination")
                    }
                }
            }
            Ok(Completion {
                error: 0,
                txg: if noop { 0 } else { 10 },
                bytes_staged: 0,
                state: if noop { 0 } else { 2 },
            })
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
    fn setup() -> (Owner<Storage, Time>, Session, [Handle; 14]) {
        let mut owner = Owner::new(Storage::new(), Time, 1).unwrap();
        let attachment = owner.attach(7, Rights::ALL).unwrap();
        let mut handles = [attachment.root.handle; 14];
        let items = owner.backend.as_ref().unwrap().items;
        for i in 1..14 {
            let it = items[i];
            let parent = items[(it.parent - 1) as usize].node;
            let path = owner
                .import_guard
                .path(parent, owner.root)
                .unwrap()
                .append(it.name)
                .unwrap();
            owner
                .import_guard
                .record(it.node, parent, path, i != 1 && i < 9 || i == 12)
                .unwrap();
            let serial = owner.issue(1).unwrap();
            owner.handles[i] = Some(Open {
                serial,
                session: attachment.session.serial,
                node: it.node,
                rights: Rights::ALL,
            });
            handles[i] = owner.entry(serial, it.node).handle;
        }
        (owner, attachment.session, handles)
    }
    #[test]
    fn import_reader_can_observe_a_guard_without_opening_it() {
        let mut owner = Owner::new(Storage::new(), Time, 1).unwrap();
        let admin = owner.attach(7, Rights::ALL).unwrap();
        let pkg = owner
            .lookup(7, admin.session, admin.root.handle, b"pkg", Rights::ALL)
            .unwrap();
        owner
            .select_hash_root(7, admin.session, pkg.handle)
            .unwrap();
        let reader = owner.attach_home(7, admin.session, pkg.handle, 8).unwrap();
        let mut work = [0; MAX_READ];
        let root = reader.home.handle;
        let before = owner.metadata(8, reader.session, root).unwrap();
        let n = owner
            .directory_entries(8, reader.session, root, &mut work)
            .unwrap();
        assert_eq!(&work[12..n], b".removal");
        let after = owner.metadata(8, reader.session, root).unwrap();
        assert_eq!(before.node.object, after.node.object);
        assert_eq!(before.node.generation, after.node.generation);
        assert!(matches!(
            owner.lookup(8, reader.session, root, b".removal", Rights::LOOKUP),
            Err(Error::Denied)
        ));
        assert_eq!(owner.mutation_attempts(), 0);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
    }
    #[test]
    fn import_held_modes_and_publication_are_scoped() {
        std::println!(
            "IMPORT_GUARD_BYTES={} OWNER_BYTES={}",
            core::mem::size_of::<Guard>(),
            core::mem::size_of::<Owner<Storage, Time>>()
        );
        let (mut owner, session, h) = setup();
        if IMPORT_PHASE != 4 {
            assert_eq!(
                owner.import_mode(7, session, h[12], 0o755),
                Err(Error::Denied)
            );
            return;
        }
        assert_eq!(
            owner.import_mode(7, session, h[13], 0o755),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.import_mode(7, session, h[12], 0o4755),
            Err(Error::Denied)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        assert_eq!(
            owner.import_mode(7, session, h[12], 0o755).unwrap().state,
            2
        );
        let noop = owner.import_mode(7, session, h[12], 0o755).unwrap();
        assert_eq!((noop.state, noop.txg), (0, 0));
        assert_eq!(owner.mutation_attempts(), 2);
        assert_eq!(
            owner.import_rename(
                7,
                session,
                (h[7], h[11]),
                h[8],
                b"bytecount.tsv",
                b"bytecount.tsv"
            ),
            Err(Error::Denied)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 2);
        assert_eq!(
            owner
                .import_rename(7, session, (h[4], h[9]), h[5], b"bytecount", b"bytecount")
                .unwrap()
                .state,
            2
        );
        assert_eq!(
            owner
                .import_rename(
                    7,
                    session,
                    (h[7], h[11]),
                    h[8],
                    b"bytecount.tsv",
                    b"bytecount.tsv"
                )
                .unwrap()
                .state,
            2
        );
        assert!(!owner
            .import_guard
            .removable(owner.import_guard.lease(items_node(6)).unwrap()));
        assert_eq!(owner.backend.as_ref().unwrap().effects, 4);

        // Even the importing session cannot reuse its private work directory
        // to withdraw the committed stage or record.
        owner.set_namespace_identity(Identity::new(1000, 1000).unwrap());
        for name in [b".removal".as_slice(), b"removals"] {
            assert!(matches!(
                owner.lookup(7, session, h[1], name, Rights::LOOKUP),
                Err(Error::Denied)
            ));
            assert_eq!(
                owner.namespace(7, session, h[1], Mutation::MakeDirectory(name)),
                Err(Error::Denied)
            );
        }
        for (parent, child, name) in [
            (h[9], h[5], b"bytecount".as_slice()),
            (h[11], h[8], b"bytecount.tsv"),
        ] {
            assert_eq!(
                owner.import_rename(7, session, (parent, h[2]), child, name, name),
                Err(Error::Denied)
            );
        }
        for (parent, op) in [
            (h[5], Mutation::Remove(b"payload")),
            (h[9], Mutation::RemoveDirectory(b"bytecount")),
            (h[11], Mutation::Remove(b"bytecount.tsv")),
        ] {
            assert_eq!(owner.namespace(7, session, parent, op), Err(Error::Denied));
        }
        assert_eq!(owner.mutation_attempts(), 4);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 4);
    }
    fn items_node(id: u64) -> Node {
        Node::new(id, 1, 2, Kind::Directory)
    }
    fn output_owner(created: bool) -> (Owner<Storage, Time>, Session, Handle) {
        let (mut owner, session, handles) = setup();
        let node = {
            let item = &mut owner.backend.as_mut().unwrap().items[13];
            item.name = b"output";
            item.node.size = if created { 0 } else { 2 };
            item.node
        };
        let lease = owner
            .import_guard
            .leases
            .iter_mut()
            .flatten()
            .find(|l| l.node.identity() == node.identity())
            .unwrap();
        lease.name.fill(0);
        lease.name[..6].copy_from_slice(b"output");
        lease.length = 6;
        lease.created = created;
        lease.node = node;
        owner.handles[13].as_mut().unwrap().node = node;
        owner.writes = usize::from(created);
        (owner, session, handles[13])
    }
    #[test]
    fn import_output_fresh_and_reboot_repeat_require_exact_preimage_and_readback() {
        if IMPORT_PHASE != 8 {
            return;
        }
        for created in [false, true] {
            let (mut owner, session, handle) = output_owner(created);
            assert!(owner.write(7, session, handle, 0, b"6\n").is_ok());
            assert_eq!(owner.mutation_attempts(), if created { 2 } else { 1 });
            assert_eq!(owner.import_finish(), Ok(()));
            assert_eq!(owner.write(7, session, handle, 0, b"6\n"),
                Err(if created { Error::WriteLimit } else { Error::Denied }));
            assert_eq!(owner.backend.as_ref().unwrap().effects, 1);
        }
        let (mut owner, session, handle) = output_owner(false);
        owner.backend.as_mut().unwrap().output = *b"7\n";
        assert_eq!(
            owner.write(7, session, handle, 0, b"6\n"),
            Err(Error::InvalidMetadata)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        let (mut owner, session, handle) = output_owner(false);
        owner.backend.as_mut().unwrap().items[13].mode = 0o100644;
        assert_eq!(
            owner.write(7, session, handle, 0, b"6\n"),
            Err(Error::Denied)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        let (mut owner, session, handle) = output_owner(false);
        owner.backend.as_mut().unwrap().fail = true;
        assert!(matches!(
            owner.write(7, session, handle, 0, b"6\n"),
            Err(Error::WriteFailed(Completion {
                state: 2,
                txg: 10,
                bytes_staged: 2,
                ..
            }))
        ));
        assert!(owner.namespace_finished());
    }
    #[test]
    fn import_stale_or_changed_parent_never_dispatches() {
        if IMPORT_PHASE != 4 {
            return;
        }
        let (mut owner, session, h) = setup();
        owner.backend.as_mut().unwrap().items[12].parent = 2;
        assert_eq!(
            owner.import_mode(7, session, h[12], 0o755),
            Err(Error::InvalidMetadata)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        owner.close(7, session, h[12]).unwrap();
        assert_eq!(
            owner.import_mode(7, session, h[12], 0o755),
            Err(Error::Stale)
        );
    }
    #[test]
    fn import_assigned_failure_retires_and_keeps_progress() {
        if IMPORT_PHASE != 4 {
            return;
        }
        let (mut owner, session, h) = setup();
        owner.backend.as_mut().unwrap().fail = true;
        assert!(matches!(
            owner.import_mode(7, session, h[12], 0o755),
            Err(Error::WriteFailed(Completion {
                state: 1,
                txg: 10,
                ..
            }))
        ));
        assert!(owner.namespace_finished());
        assert_eq!(
            owner.import_mode(7, session, h[12], 0o755),
            Err(Error::Poisoned)
        );
    }
}
