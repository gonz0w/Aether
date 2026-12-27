// SPDX-License-Identifier: BSD-2-Clause
//! Object-bound home projects and package grants for the interactive development image.
use super::*;
#[cfg(all(fs_development_cc, any(not(fs_development_make), fs_development_disk)))]
compile_error!("development cc requires embedded development Make");

pub const IMPORT_PHASE: usize = 4;
pub const HASH_SEED_MUTATIONS: usize = if cfg!(fs_development_cc) { 192 } else if cfg!(fs_development_make) { 96 } else { 80 };
pub const QUERY_FILES: [(usize, &[u8]); 19] = [(0, b""); 19];
pub const QUERY_BYTES: [usize; 19] = [0; 19];
const BYTECOUNT_BYTES: usize = 48 * 1024;
const WC_BYTES: usize = 100 * 1024;
const TOYBOX_BYTES: usize = 196 * 1024;
// One create, at most 49 writes excluding the envelope header, one rename.
const TOYBOX_INSTALL_MUTATIONS: usize = 2 + (TOYBOX_BYTES - 64).div_ceil(4096);
#[cfg(fs_development_make)]
const MAKE_BYTES: usize = 352 * 1024;
const LEASES: usize = if cfg!(fs_development_cc) { 40 } else { 20 };
const HOME_BYTES: usize = if cfg!(fs_development_cc) { 65536 } else { 4096 };
#[cfg(fs_development_cc)]
#[path = "../../../pkg-mgr/development_name.rs"]
mod local;

fn local_record(name: &[u8], prefix: &[u8]) -> bool {
    #[cfg(fs_development_cc)]
    return name.strip_prefix(prefix).is_some_and(local::local_name);
    #[cfg(not(fs_development_cc))]
    {
        let _ = (name, prefix);
        false
    }
}
fn candidate_limit(name: &[u8]) -> Option<usize> {
    match name {
        b"candidate" => Some(BYTECOUNT_BYTES),
        b"wc-candidate" => Some(WC_BYTES),
        b"toybox-dev-candidate" => Some(TOYBOX_BYTES),
        #[cfg(fs_development_make)]
        b"make-candidate" => Some(MAKE_BYTES),
        #[cfg(fs_development_cc)]
        _ if local_record(name, b"stage-") => Some(64 + HOME_BYTES),
        _ => None,
    }
}

#[derive(Clone, Copy)]
struct Lease {
    node: Node,
    parent: Node,
    name: [u8; 255],
    length: u8,
}
impl Lease {
    fn name(&self) -> &[u8] {
        &self.name[..self.length as usize]
    }
}
pub(super) struct Guard {
    root: Node,
    package: Option<Node>,
    home: Option<Node>,
    leases: [Option<Lease>; LEASES],
}
impl Guard {
    pub(super) const fn new(root: Node) -> Self {
        Self {
            root,
            package: None,
            home: None,
            leases: [None; LEASES],
        }
    }
    fn same(root: Option<Node>, node: Node) -> bool {
        root.is_some_and(|v| v.identity() == node.identity())
    }
    fn lease(&self, node: Node) -> Result<Lease, Error> {
        self.leases
            .iter()
            .flatten()
            .find(|v| v.node.identity() == node.identity())
            .copied()
            .ok_or(Error::Denied)
    }
    fn project(&self, node: Node) -> bool {
        cfg!(fs_development_cc) && !self.personal_directory(node)
            && self.leases.iter().flatten().any(|lease|
            lease.node.identity() == node.identity() && lease.node.kind == Kind::Directory
                && Self::same(self.home, lease.parent))
    }
    fn personal_directory(&self, node: Node) -> bool {
        cfg!(all(fs_visible_roles, any(not(fs_development_cc), all(native_desktop_network, native_desktop_personal))))
            && self.leases.iter().flatten().any(|lease|
                lease.node.identity() == node.identity() && lease.node.kind == Kind::Directory
                    && Self::same(self.home, lease.parent) && lease.name() == b"fvwm")
    }
    fn home_directory(&self, node: Node) -> bool {
        Self::same(self.home, node) || self.project(node) || self.personal_directory(node)
    }
    fn flat(&self, parent: Node, name: &[u8]) -> bool {
        valid_name(name)
            && (Self::same(self.home, parent)
                || self.project(parent) && project_name(name)
                || self.personal_directory(parent) && name == b"config"
                || Self::same(self.package, parent)
                    && (candidate_limit(name).is_some()
                        || matches!(name, b"bytecount" | b"wc" | b"toybox-dev")
                        || cfg!(fs_development_make) && name == b"make"
                        || local_record(name, b"local-")
                        || local_record(name, b"purge-"))
                || parent.identity() == self.root.identity() && matches!(name, b"home" | b"pkg"))
    }
    fn observe(&mut self, parent: Node, name: &[u8], node: Node) -> Result<(), Error> {
        if !self.flat(parent, name) {
            return Err(Error::Denied);
        }
        if parent.identity() == self.root.identity() {
            if node.kind != Kind::Directory {
                return Err(Error::InvalidMetadata);
            }
            if name == b"pkg" {
                self.package = Some(node);
            } else {
                self.home = Some(node);
            }
        } else if node.kind != Kind::File
            && !(cfg!(fs_development_cc) && Self::same(self.home, parent)
                && project_name(name) && node.kind == Kind::Directory)
            && !(cfg!(all(fs_visible_roles, any(not(fs_development_cc), all(native_desktop_network, native_desktop_personal))))
                && Self::same(self.home, parent) && name == b"fvwm" && node.kind == Kind::Directory)
        {
            return Err(Error::Denied);
        }
        if let Some(lease) = self
            .leases
            .iter_mut()
            .flatten()
            .find(|v| v.parent.identity() == parent.identity() && v.name() == name)
        {
            if lease.node.identity() != node.identity() || lease.node.kind != node.kind {
                return Err(Error::Stale);
            }
            lease.node = node;
            return Ok(());
        }
        if self
            .leases
            .iter()
            .flatten()
            .any(|v| v.node.identity() == node.identity())
        {
            return Err(Error::InvalidMetadata);
        }
        let slot = self
            .leases
            .iter_mut()
            .find(|v| v.is_none())
            .ok_or(Error::Full)?;
        let mut bytes = [0; 255];
        bytes[..name.len()].copy_from_slice(name);
        *slot = Some(Lease {
            node,
            parent,
            name: bytes,
            length: name.len() as u8,
        });
        Ok(())
    }
}
fn project_name(name: &[u8]) -> bool {
    (1..=63).contains(&name.len())
        && name[0] != b'.' && name[0] != b'-'
        && name.iter().all(|b| b.is_ascii_alphanumeric() || matches!(*b, b'_' | b'.' | b'-'))
        && !name.windows(2).any(|part| part == b"..")
}
fn valid_name(name: &[u8]) -> bool {
    !name.is_empty()
        && name.len() <= 255
        && !matches!(name, b"." | b"..")
        && !name.contains(&0)
        && !name.contains(&b'/')
}
impl<B: Backend, C: Clock> Owner<B, C> {
    pub fn select_hash_root(
        &mut self,
        peer: u64,
        session: Session,
        handle: Handle,
    ) -> Result<(), Error> {
        let open = self.handles[self.open(peer, session, handle)?].ok_or(Error::Stale)?;
        if !Guard::same(self.import_guard.package, open.node)
            || !open.rights.contains(Rights::new(31)?)
        {
            return Err(Error::Denied);
        }
        self.query_directories[0] = Some(open.node);
        Ok(())
    }
    pub(super) fn hash_lookup(&self, parent: Node, name: &[u8]) -> Result<(), Error> {
        self.import_guard
            .flat(parent, name)
            .then_some(())
            .ok_or(Error::Denied)
    }
    pub(super) fn hash_lookup_observed(
        &mut self,
        parent: Node,
        name: &[u8],
        node: Node,
    ) -> Result<(), Error> {
        let m = self.backend.as_mut().ok_or(Error::Closed)?.metadata(node)?;
        if m.parent != parent.object
            || (m.node.object, m.node.generation) != node.identity()
            || m.uid != 1000
            || m.gid != 1000
            || m.links != 1 && node.kind == Kind::File
            || node.kind == Kind::Directory && Guard::same(self.import_guard.home, parent)
                && (cfg!(fs_development_cc)
                    || cfg!(all(fs_visible_roles, any(not(fs_development_cc), all(native_desktop_network, native_desktop_personal)))) && name == b"fvwm")
                && m.node.mode != 0o040700
        {
            return Err(Error::InvalidMetadata);
        }
        self.import_guard.observe(parent, name, node)
    }
    pub(super) fn import_created(
        &mut self,
        parent: Node,
        name: &[u8],
        node: Node,
    ) -> Result<(), Error> {
        self.hash_lookup_observed(parent, name, node)
    }
    pub(super) fn import_removed(&mut self, node: Node) {
        for slot in &mut self.import_guard.leases {
            if slot.is_some_and(|v| v.node.identity() == node.identity()) {
                *slot = None;
            }
        }
    }
    pub(super) fn hash_namespace(
        &self,
        parent: Node,
        operation: &Mutation<'_>,
    ) -> Result<(), Error> {
        if matches!(operation, Mutation::Create(_) | Mutation::MakeDirectory(_))
            && self.import_guard.leases.iter().all(Option::is_some)
        {
            return Err(Error::Full);
        }
        let allowed = match operation {
            Mutation::MakeDirectory(name) => {
                parent.identity() == self.root.identity() && matches!(*name, b"pkg" | b"home")
                    || cfg!(fs_development_cc) && Guard::same(self.import_guard.home, parent)
                        && project_name(name)
                    || cfg!(all(fs_visible_roles, any(not(fs_development_cc), all(native_desktop_network, native_desktop_personal))))
                        && Guard::same(self.import_guard.home, parent) && *name == b"fvwm"
            }
            Mutation::Create(name) | Mutation::Remove(name) => {
                valid_name(name)
                    && (self.import_guard.home_directory(parent)
                        && (!self.import_guard.project(parent) || project_name(name))
                        && (!self.import_guard.personal_directory(parent)
                            || *name == b"config" && matches!(operation, Mutation::Create(_)))
                        || Guard::same(self.import_guard.package, parent)
                            && (candidate_limit(name).is_some()
                                || matches!(operation, Mutation::Remove(_))
                                    && local_record(name, b"purge-")))
            }
            // The extended rename operation binds the held child and updates provenance.
            Mutation::Rename(_, _) | Mutation::RemoveDirectory(_) => false,
        };
        if !allowed
            || !self
                .identity
                .is_some_and(|id| id.credentials() == (1000, 1000))
        {
            return Err(Error::Denied);
        }
        // Refuse a new candidate before any provider effect when a complete
        // bounded installation cannot fit the current ledger. This does not
        // reserve attempts or exempt later operations from normal accounting.
        if Guard::same(self.import_guard.package, parent) {
            if let Mutation::Create(name) = operation {
                let required = if cfg!(fs_development_make) {
                    // Local records persist their header. Bundled packages
                    // omit theirs. Include create and publish in both cases.
                    let cap = candidate_limit(name).ok_or(Error::Denied)?;
                    let stored = if local_record(name, b"stage-") { cap } else { cap - 64 };
                    2 + stored.div_ceil(4096)
                } else if *name == b"toybox-dev-candidate" {
                    TOYBOX_INSTALL_MUTATIONS
                } else {
                    0
                };
                if MUTATION_LIMIT.saturating_sub(self.writes) < required {
                    return Err(Error::WriteLimit);
                }
            }
        }
        Ok(())
    }
    /// A pending removal must refer to the exact record previously observed by
    /// this session. The caller closes that handle before unlinking, so bind
    /// the fresh lookup to the retained lease before any provider effect.
    #[cfg(fs_development_cc)]
    pub(super) fn local_removal_current(
        &mut self,
        parent: Node,
        name: &[u8],
        file: Node,
    ) -> Result<(), Error> {
        if !Guard::same(self.import_guard.package, parent) || !local_record(name, b"purge-") {
            return Ok(());
        }
        self.local_record_current(parent, name, file)?;
        self.local_removal_absent(parent, b"local-", &name[6..])?;
        self.local_removal_absent(parent, b"stage-", &name[6..])
    }
    #[cfg(fs_development_cc)]
    fn local_record_current(&mut self, parent: Node, name: &[u8], file: Node) -> Result<(), Error> {
        let lease = self.import_guard.lease(file)?;
        let backend = self.backend.as_mut().ok_or(Error::Closed)?;
        let actual = backend.lookup(parent, name)?;
        let metadata = backend.metadata(actual)?;
        if actual.identity() != file.identity()
            || actual.size != file.size
            || actual.kind != Kind::File
            || lease.parent.identity() != parent.identity()
            || lease.name() != name
            || lease.node.size != file.size
            || lease.node.kind != Kind::File
            || metadata.node.object != file.object
            || metadata.node.generation != file.generation
            || metadata.node.size != file.size
            || metadata.parent != parent.object
            || metadata.uid != 1000
            || metadata.gid != 1000
            || metadata.links != 1
            || !(89..=65600).contains(&file.size)
        {
            return Err(Error::Stale);
        }
        Ok(())
    }
    #[cfg(fs_development_cc)]
    fn local_removal_absent(
        &mut self,
        parent: Node,
        prefix: &[u8; 6],
        name: &[u8],
    ) -> Result<(), Error> {
        let mut physical = [0; 30];
        physical[..6].copy_from_slice(prefix);
        physical[6..6 + name.len()].copy_from_slice(name);
        match self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .lookup(parent, &physical[..6 + name.len()])
        {
            Err(Error::Backend(2)) => Ok(()),
            Ok(_) => Err(Error::Backend(17)),
            Err(error) => Err(error),
        }
    }
    pub(super) fn hash_write(
        &mut self,
        file: Node,
        offset: u64,
        bytes: &[u8],
    ) -> Result<(), Error> {
        let lease = self.import_guard.lease(file)?;
        let maximum = if self.import_guard.personal_directory(lease.parent) {
            4095
        } else if self.import_guard.home_directory(lease.parent) {
            HOME_BYTES
        } else if Guard::same(self.import_guard.package, lease.parent) {
            candidate_limit(lease.name()).ok_or(Error::Denied)?
        } else {
            return Err(Error::Denied);
        };
        offset
            .checked_add(bytes.len() as u64)
            .filter(|end| *end <= maximum as u64)
            .map(|_| ())
            .ok_or(Error::Denied)
    }
    pub(super) fn import_write_committed(&mut self, _file: Node) -> Result<(), Error> {
        Ok(())
    }
    pub(super) fn import_finish(&self) -> Result<(), Error> {
        Ok(())
    }
    pub(super) fn import_directory(&self, node: Node) -> Result<(), Error> {
        (self.import_guard.home_directory(node) || Guard::same(self.import_guard.package, node))
            .then_some(())
            .ok_or(Error::Denied)
    }
    fn current(&mut self, lease: Lease) -> Result<(), Error> {
        let backend = self.backend.as_mut().ok_or(Error::Closed)?;
        let actual = backend.lookup(lease.parent, lease.name())?;
        let metadata = backend.metadata(actual)?;
        if actual.identity() != lease.node.identity()
            || metadata.parent != lease.parent.object
            || actual.kind != lease.node.kind
            || metadata.uid != 1000
            || metadata.gid != 1000
        {
            return Err(Error::Stale);
        }
        Ok(())
    }
    fn effect(&mut self, operation: ImportMutation<'_>) -> Result<Completion, Error> {
        if self.writes == MUTATION_LIMIT || self.write_used {
            return Err(Error::WriteLimit);
        }
        let utc = self.clock.utc()?;
        if utc.seconds > i64::MAX as u64 || utc.nanoseconds >= 1_000_000_000 {
            return Err(Error::Clock);
        }
        #[cfg(fs_interactive)]
        self.interactive_mutation()?;
        self.writes = self.writes.checked_add(1).ok_or(Error::WriteLimit)?;
        self.write_used = true;
        let outcome = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .import_mutation(operation, utc);
        match outcome {
            Ok(c) if c.error == 0 && c.bytes_staged == 0 && c.state == 2 && c.txg > 0 => {
                self.write_used = false;
                Ok(c)
            }
            Ok(c) => {
                self.retire();
                if c.bytes_staged == 0
                    && (1..=4095).contains(&c.error)
                    && c.state == 0
                    && c.txg == 0
                {
                    Err(Error::Backend(c.error))
                } else {
                    Err(Error::WriteFailed(c))
                }
            }
            Err(Lost) => {
                self.retire();
                Err(Error::Uncertain)
            }
        }
    }
    /// Empty an existing held home file without replacing its object identity.
    #[cfg(not(fs_installed_root))]
    pub fn truncate_home(
        &mut self,
        peer: u64,
        session: Session,
        handle: Handle,
    ) -> Result<Completion, Error> {
        let index = self.open(peer, session, handle)?;
        let file = self.handles[index].ok_or(Error::Stale)?;
        let lease = self.import_guard.lease(file.node)?;
        if file.node.kind != Kind::File
            || !file.rights.contains(Rights::WRITE)
            || !self.import_guard.home_directory(lease.parent)
            || !self
                .identity
                .is_some_and(|id| id.credentials() == (1000, 1000))
        {
            return Err(Error::Denied);
        }
        if self.handles.iter().enumerate().any(|(at, open)| {
            at != index && open.is_some_and(|v| v.node.identity() == file.node.identity())
        }) {
            return Err(Error::Backend(16));
        }
        let actual = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .lookup(lease.parent, lease.name())?;
        let metadata = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .metadata(actual)?;
        if actual.identity() != file.node.identity()
            || actual.kind != Kind::File
            || actual.size == 0
            || actual.size > HOME_BYTES as u64
            || metadata.node.object != actual.object
            || metadata.node.generation != actual.generation
            || metadata.node.size != actual.size
            || metadata.links != 1
            || metadata.parent != lease.parent.object
            || metadata.uid != 1000
            || metadata.gid != 1000
            || metadata.node.mode != 0o100600
        {
            return Err(Error::Denied);
        }
        let completion = self.effect(ImportMutation::TruncateHome { node: actual })?;
        let refreshed = (|| {
            let backend = self.backend.as_mut().ok_or(Error::Closed)?;
            let node = backend.lookup(lease.parent, lease.name())?;
            let metadata = backend.metadata(node)?;
            if node.identity() != actual.identity()
                || node.kind != Kind::File
                || node.size != 0
                || metadata.node.object != node.object
                || metadata.node.generation != node.generation
                || metadata.node.size != 0
                || metadata.parent != lease.parent.object
                || metadata.links != 1
                || metadata.uid != 1000
                || metadata.gid != 1000
                || metadata.node.mode != 0o100600
            {
                return Err(Error::InvalidMetadata);
            }
            Ok(node)
        })();
        let node = match refreshed {
            Ok(node) => node,
            Err(_) => {
                self.retire();
                return Err(Error::WriteFailed(Completion {
                    error: 5,
                    ..completion
                }));
            }
        };
        self.handles[index].as_mut().ok_or(Error::Stale)?.node = node;
        self.import_guard
            .observe(lease.parent, lease.name(), node)?;
        Ok(completion)
    }

    pub fn import_mode(
        &mut self,
        _peer: u64,
        _session: Session,
        _handle: Handle,
        _mode: u64,
    ) -> Result<Completion, Error> {
        Err(Error::Denied)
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
        let source = self.handles[self.open(peer, session, directories.0)?].ok_or(Error::Stale)?;
        let destination =
            self.handles[self.open(peer, session, directories.1)?].ok_or(Error::Stale)?;
        let file = self.handles[self.open(peer, session, child)?].ok_or(Error::Stale)?;
        let lease = self.import_guard.lease(file.node)?;
        let required = Rights::new(9)?;
        let withdraw = Guard::same(self.import_guard.package, source.node)
            && local_record(from, b"local-")
            && to.strip_prefix(b"purge-") == Some(&from[6..]);
        let publish = Guard::same(self.import_guard.package, source.node)
            && (matches!(
                (from, to),
                (b"candidate", b"bytecount")
                    | (b"wc-candidate", b"wc")
                    | (b"toybox-dev-candidate", b"toybox-dev")
            ) || cfg!(fs_development_make) && from == b"make-candidate" && to == b"make"
                || local_record(from, b"stage-") && to.strip_prefix(b"local-") == Some(&from[6..]));
        if !valid_name(from)
            || !valid_name(to)
            || from == to
            || source.node.identity() != destination.node.identity()
            || !source.rights.contains(required)
            || !destination.rights.contains(required)
            || lease.parent.identity() != source.node.identity()
            || lease.name() != from
            || file.node.kind != Kind::File
            || !(self.import_guard.home_directory(source.node) || publish || withdraw)
            || self.import_guard.project(source.node) && (!project_name(from) || !project_name(to))
        {
            return Err(Error::Denied);
        }
        #[cfg(fs_development_cc)]
        if withdraw {
            if self
                .handles
                .iter()
                .flatten()
                .filter(|open| open.node.identity() == file.node.identity())
                .count()
                != 1
            {
                return Err(Error::Denied);
            }
            self.local_record_current(source.node, from, file.node)?;
            self.local_removal_absent(source.node, b"stage-", &from[6..])?;
        }
        self.current(lease)?;
        match self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .lookup(destination.node, to)
        {
            Err(Error::Backend(2)) => (),
            Ok(_) => return Err(Error::Backend(17)),
            Err(error) => return Err(error),
        }
        let completion = self.effect(ImportMutation::Rename {
            source: source.node,
            destination: destination.node,
            child: file.node,
            from,
            to,
        })?;
        for record in self.import_guard.leases.iter_mut().flatten() {
            if record.node.identity() == file.node.identity() {
                record.name.fill(0);
                record.name[..to.len()].copy_from_slice(to);
                record.length = to.len() as u8;
            }
        }
        let validation = (|| {
            self.current(self.import_guard.lease(file.node)?)?;
            let refreshed = self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .directory(source.node)?;
            if refreshed.identity() != source.node.identity() {
                return Err(Error::Stale);
            }
            for open in self.handles.iter_mut().flatten() {
                if open.node.identity() == refreshed.identity() {
                    open.node = refreshed;
                }
            }
            Ok(())
        })();
        if validation.is_err() {
            self.retire();
            return Err(Error::WriteFailed(Completion {
                error: 5,
                ..completion
            }));
        }
        Ok(completion)
    }
}

#[cfg(test)]
mod development_tests {
    use super::*;
    use std::{cell::Cell, rc::Rc};

    #[derive(Clone, Copy, Default)]
    struct Publication {
        calls: usize,
        applied: usize,
        candidate: bool,
        published: bool,
        drops: usize,
    }
    #[derive(Clone, Copy)]
    enum PublicationFault {
        None,
        BeforeEffect,
        LostAfterEffect,
        WrongCompletion(Completion),
        #[cfg(not(fs_installed_root))]
        UnchangedTruncate,
    }
    struct Storage {
        effects: usize,
        fail: bool,
        published: bool,
        wc_published: bool,
        gc_published: bool,
        gc_occupied: bool,
        make_published: bool,
        make_occupied: bool,
        renamed: bool,
        project_renamed: bool,
        project_exists: bool,
        personal_file: bool,
        size: u64,
        local_state: u8,
        local_size: u64,
        local_object: u64,
        local_links: u64,
        local_stage: bool,
        publication: Option<Rc<Cell<Publication>>>,
        publication_fault: PublicationFault,
    }
    impl Drop for Storage {
        fn drop(&mut self) {
            if let Some(record) = self.publication.clone() {
                let mut observed = record.get();
                observed.candidate = self.lookup(node(2, 2), b"candidate").is_ok();
                observed.published = self.lookup(node(2, 2), b"bytecount").is_ok();
                observed.drops += 1;
                record.set(observed);
            }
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
    fn node(id: u64, size: u64) -> Node {
        Node::new(
            id,
            1,
            size,
            if id <= 3 || id == 11 { Kind::Directory } else { Kind::File },
        )
    }
    impl Backend for Storage {
        fn root(&mut self) -> Result<Node, Error> {
            Ok(node(1, 2))
        }
        fn lookup(&mut self, parent: Node, name: &[u8]) -> Result<Node, Error> {
            match (parent.object, name) {
                (1, b"pkg") => Ok(node(2, 2)),
                (1, b"home") => Ok(node(3, 1)),
                (2, b"candidate") if !self.published => Ok(node(4, 0)),
                (2, b"bytecount") if self.published => Ok(node(4, 0)),
                (2, b"wc-candidate") if !self.wc_published => Ok(node(6, 0)),
                (2, b"wc") if self.wc_published => Ok(node(6, 0)),
                (2, b"toybox-dev-candidate") if !self.gc_published => Ok(node(7, 0)),
                (2, b"toybox-dev") if self.gc_published => Ok(node(7, 0)),
                (2, b"toybox-dev") if self.gc_occupied => Ok(node(8, 0)),
                (2, b"make-candidate") if !self.make_published => Ok(node(9, 0)),
                (2, b"make") if self.make_published => Ok(node(9, 0)),
                (2, b"make") if self.make_occupied => Ok(node(10, 0)),
                (2, b"local-freq") if self.local_state == 0 => {
                    Ok(node(self.local_object, self.local_size))
                }
                (2, b"purge-freq") if self.local_state == 1 => {
                    Ok(node(self.local_object, self.local_size))
                }
                (2, b"stage-freq") if self.local_stage => Ok(node(14, 89)),
                (3, b"src") if self.project_exists => Ok(node(11, 1)),
                (3, b"fvwm") if self.project_exists => Ok(node(11, 1)),
                (11, b"config") if self.personal_file => Ok(node(12, self.size)),
                (11, b"unit.c") if !self.project_renamed => Ok(node(12, self.size)),
                (11, b"saved.c") if self.project_renamed => Ok(node(12, self.size)),
                (3, b"note") if !self.renamed => Ok(node(5, self.size)),
                (3, b"saved") if self.renamed => Ok(node(5, self.size)),
                _ => Err(Error::Backend(2)),
            }
        }
        fn directory(&mut self, node: Node) -> Result<Node, Error> {
            Ok(node)
        }
        fn metadata(&mut self, n: Node) -> Result<Metadata, Error> {
            Ok(Metadata {
                node: filesystem_metadata::Node {
                    object: n.object,
                    generation: n.generation,
                    size: n.size,
                    mode: if n.kind == Kind::Directory {
                        0o040700
                    } else {
                        0o100600
                    },
                },
                parent: match n.object {
                    4 | 6 | 7 | 8 | 9 | 10 | 13 | 14 => 2,
                    5 | 11 => 3,
                    12 => 11,
                    _ => 1,
                },
                links: if n.object == self.local_object {
                    self.local_links
                } else {
                    1
                },
                uid: 1000,
                gid: 1000,
                ..Metadata::default()
            })
        }
        fn read(&mut self, n: Node, offset: u64, out: &mut [u8]) -> Result<usize, Error> {
            assert!(n.object == 12 && self.personal_file);
            let count = out.len().min(n.size.saturating_sub(offset) as usize);
            out[..count].fill(b'x');
            Ok(count)
        }
        fn write(
            &mut self,
            n: Node,
            offset: u64,
            bytes: &[u8],
            _: Utc,
        ) -> Result<Completion, Lost> {
            self.effects += 1;
            if self.fail {
                return Err(Lost);
            }
            if matches!(n.object, 5 | 12) {
                self.size = self.size.max(offset + bytes.len() as u64);
            }
            Ok(Completion {
                error: 0,
                txg: 1,
                bytes_staged: bytes.len() as u64,
                state: 2,
            })
        }
        fn mutate(&mut self, parent: Node, operation: Namespace<'_>, _: Utc) -> Result<Completion, Lost> {
            if parent.object == 2 {
                assert!(
                    matches!(operation, Namespace::Remove { name: b"purge-freq", file }
                    if file.identity() == (13, 1) && file.size == 89)
                );
                self.effects += 1;
                self.local_state = 2;
                if self.fail {
                    return Err(Lost);
                }
                return Ok(Completion {
                    error: 0,
                    txg: 1,
                    bytes_staged: 0,
                    state: 2,
                });
            }
            if parent.object == 11 {
                assert!(matches!(operation, Namespace::Create { name: b"config", uid: 1000, gid: 1000 }));
                self.effects += 1;
                self.personal_file = true;
                self.size = 0;
                return Ok(Completion { error: 0, txg: 1, bytes_staged: 0, state: 2 });
            }
            assert_eq!(parent.object, 3);
            assert!(matches!(operation, Namespace::MakeDirectory { name: b"src" | b"fvwm", uid: 1000, gid: 1000 }));
            self.effects += 1;
            self.project_exists = true;
            Ok(Completion { error: 0, txg: 1, bytes_staged: 0, state: 2 })
        }
        fn directory_entries(&mut self, directory: Node, out: &mut [u8; MAX_READ]) -> Result<usize, Error> {
            assert_eq!(directory.object, 11);
            out[..8].copy_from_slice(&[1, 0, 0, 0, 0, 0, 0, 0]);
            out[8..12].copy_from_slice(&[6, 0, 8, 0]);
            out[12..18].copy_from_slice(b"unit.c");
            Ok(18)
        }
        fn import_mutation(
            &mut self,
            operation: ImportMutation<'_>,
            _: Utc,
        ) -> Result<Completion, Lost> {
            self.effects += 1;
            if let Some(record) = &self.publication {
                assert!(matches!(operation, ImportMutation::Rename {
                    source, destination, child, from: b"candidate", to: b"bytecount"
                } if source.object == 2 && destination.object == 2 && child.object == 4));
                let mut observed = record.get();
                observed.calls += 1;
                record.set(observed);
            }
            if matches!(self.publication_fault, PublicationFault::BeforeEffect) {
                return Err(Lost);
            }
            if self.fail {
                return Err(Lost);
            }
            match operation {
                #[cfg(not(fs_installed_root))]
                ImportMutation::TruncateHome { node } => {
                    assert!(matches!(node.object, 5 | 12));
                    if !matches!(self.publication_fault, PublicationFault::UnchangedTruncate) {
                        self.size = 0;
                    }
                }
                ImportMutation::Rename { child, .. } => {
                    if child.object == 13 {
                        self.local_state = 1;
                    } else if child.object == 4 {
                        self.published = true;
                    } else if child.object == 6 {
                        self.wc_published = true;
                    } else if child.object == 7 {
                        self.gc_published = true;
                    } else if child.object == 9 {
                        self.make_published = true;
                    } else if child.object == 12 {
                        self.project_renamed = true;
                    } else {
                        self.renamed = true;
                    }
                }
                _ => unreachable!(),
            }
            if let Some(record) = &self.publication {
                let mut observed = record.get();
                observed.applied += 1;
                observed.published = self.published;
                record.set(observed);
            }
            match self.publication_fault {
                PublicationFault::LostAfterEffect => return Err(Lost),
                PublicationFault::WrongCompletion(completion) => return Ok(completion),
                _ => (),
            }
            Ok(Completion {
                error: 0,
                txg: 1,
                bytes_staged: 0,
                state: 2,
            })
        }
    }
    fn setup() -> (Owner<Storage, Time>, Attachment, Entry, Entry) {
        let mut owner = Owner::new(
            Storage {
                effects: 0,
                fail: false,
                published: false,
                wc_published: false,
                gc_published: false,
                gc_occupied: false,
                make_published: false,
                make_occupied: false,
                renamed: false,
                project_renamed: false,
                project_exists: true,
                personal_file: false,
                size: 0,
                local_state: 0,
                local_size: 89,
                local_object: 13,
                local_links: 1,
                local_stage: false,
                publication: None,
                publication_fault: PublicationFault::None,
            },
            Time,
            1,
        )
        .unwrap();
        owner.set_namespace_identity(Identity::new(1000, 1000).unwrap());
        let admin = owner.attach(1, Rights::new(31).unwrap()).unwrap();
        let pkg = owner
            .lookup(
                1,
                admin.session,
                admin.root.handle,
                b"pkg",
                Rights::new(31).unwrap(),
            )
            .unwrap();
        let home = owner
            .lookup(
                1,
                admin.session,
                admin.root.handle,
                b"home",
                Rights::new(31).unwrap(),
            )
            .unwrap();
        owner
            .select_hash_root(1, admin.session, pkg.handle)
            .unwrap();
        (owner, admin, pkg, home)
    }
    #[cfg(fs_interactive)]
    #[test]
    fn interactive_transactions_exceed_trial_fuel_without_refunding_failure() {
        let (mut owner, admin, _pkg, home) = setup();
        let file = owner.lookup(1, admin.session, home.handle, b"note", Rights::new(22).unwrap()).unwrap();
        let serial = owner.next_serial;
        for n in 1..=200 {
            owner.write(1, admin.session, file.handle, 0, b"x").unwrap();
            owner.settle_interactive().unwrap();
            assert_eq!(owner.mutation_attempts(), n);
            assert_eq!(owner.next_serial, serial);
        }
        owner.backend.as_mut().unwrap().fail = true;
        assert!(owner.write(1, admin.session, file.handle, 0, b"x").is_err());
        let spent = owner.mutation_attempts();
        assert_eq!(owner.settle_interactive(), Err(Error::Poisoned));
        assert_eq!(owner.mutation_attempts(), spent);
        assert!(owner.poisoned && owner.backend.is_none());
        let (mut owner, admin, _pkg, home) = setup();
        let file = owner.lookup(1, admin.session, home.handle, b"note", Rights::new(22).unwrap()).unwrap();
        owner.settled_mutations = usize::MAX;
        assert_eq!(owner.write(1, admin.session, file.handle, 0, b"x"), Err(Error::WriteLimit));
        assert!(owner.poisoned && owner.backend.is_none());
    }
    #[test]
    fn personal_directory_requires_the_visible_profile_and_an_exact_home_lease() {
        let (mut owner, admin, _pkg, home) = setup();
        let selected = cfg!(all(fs_visible_roles, any(not(fs_development_cc), all(native_desktop_network, native_desktop_personal))));
        let home_node = owner.handles[owner.open(1, admin.session, home.handle).unwrap()].unwrap().node;
        assert_eq!(owner.hash_namespace(home_node, &Mutation::MakeDirectory(b"fvwm")).is_ok(), selected || cfg!(fs_development_cc));
        assert_eq!(owner.import_directory(node(11, 0)), Err(Error::Denied));
        let directory = owner.lookup(1, admin.session, home.handle, b"fvwm", Rights::ALL);
        if !selected {
            assert!(!owner.import_guard.personal_directory(node(11, 0)));
            if !cfg!(fs_development_cc) {
                assert_eq!(directory, Err(Error::Denied));
            }
            assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
            return;
        }
        let directory = directory.unwrap();
        let held = owner.handles[owner.open(1, admin.session, directory.handle).unwrap()].unwrap().node;
        assert!(owner.import_guard.personal_directory(held));
        assert_eq!(owner.hash_lookup(held, b"config"), Ok(()));
        for name in [b"other".as_slice(), b"Config", b".", b"..", b"config/x", b"config\0"] {
            assert_eq!(owner.hash_lookup(held, name), Err(Error::Denied));
            assert_eq!(owner.hash_namespace(held, &Mutation::Create(name)), Err(Error::Denied));
        }
        assert_eq!(owner.hash_namespace(held, &Mutation::Create(b"config")), Ok(()));
        for operation in [Mutation::Remove(b"config"), Mutation::MakeDirectory(b"config"),
            Mutation::RemoveDirectory(b"config"), Mutation::Rename(b"config", b"other")] {
            assert_eq!(owner.hash_namespace(held, &operation), Err(Error::Denied));
        }
        assert_eq!(owner.hash_namespace(home_node, &Mutation::MakeDirectory(b"other")).is_ok(), cfg!(fs_development_cc));
        assert_eq!(owner.import_guard.observe(home_node, b"alias", held),
            Err(if cfg!(fs_development_cc) { Error::InvalidMetadata } else { Error::Denied }));
        assert_eq!(owner.import_guard.observe(held, b"config", Node::new(15, 1, 0, Kind::Directory)), Err(Error::Denied));
        let stale = Node::new(held.object, held.generation + 1, 0, Kind::Directory);
        assert_eq!(owner.hash_lookup(stale, b"config"), Err(Error::Denied));
        assert_eq!(owner.hash_namespace(stale, &Mutation::Create(b"config")), Err(Error::Denied));
        owner.backend.as_mut().unwrap().personal_file = true;
        owner.backend.as_mut().unwrap().size = 1;
        let reader = owner.lookup(1, admin.session, home.handle, b"fvwm", Rights::new(3).unwrap()).unwrap();
        let file = owner.lookup(1, admin.session, reader.handle, b"config", Rights::READ).unwrap();
        let mut out = [0; MAX_READ];
        assert_eq!(owner.read(1, admin.session, file.handle, 0, 1, &mut out), Ok(1));
        assert_eq!(out[0], b'x');
        assert!(out[1..].iter().all(|&byte| byte == 0));
        assert_eq!(owner.write(1, admin.session, file.handle, 0, b"y"), Err(Error::Denied));
        assert_eq!(owner.namespace(1, admin.session, reader.handle, Mutation::Create(b"config")), Err(Error::Denied));
        owner.close(1, admin.session, file.handle).unwrap();
        owner.close(1, admin.session, reader.handle).unwrap();
        owner.identity = Some(Identity::new(1001, 1000).unwrap());
        assert_eq!(owner.hash_namespace(held, &Mutation::Create(b"config")), Err(Error::Denied));
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
    }
    #[cfg(all(fs_visible_roles, any(not(fs_development_cc), all(native_desktop_network, native_desktop_personal)), not(fs_installed_root)))]
    #[test]
    fn personal_config_creation_and_replacement_retain_object_bound_limits() {
        let (mut owner, admin, _pkg, home) = setup();
        owner.backend.as_mut().unwrap().project_exists = false;
        assert_eq!(owner.lookup(1, admin.session, home.handle, b"fvwm", Rights::ALL), Err(Error::Backend(2)));
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        owner.namespace(1, admin.session, home.handle, Mutation::MakeDirectory(b"fvwm")).unwrap();
        let directory = owner.lookup(1, admin.session, home.handle, b"fvwm", Rights::ALL).unwrap();
        assert_eq!(owner.lookup(1, admin.session, directory.handle, b"config", Rights::new(22).unwrap()), Err(Error::Backend(2)));
        owner.namespace(1, admin.session, directory.handle, Mutation::Create(b"config")).unwrap();
        let file = owner.lookup(1, admin.session, directory.handle, b"config", Rights::new(22).unwrap()).unwrap();
        assert_eq!(owner.write(1, admin.session, file.handle, 0, b"Style * BorderWidth 4\n").unwrap().bytes, 22);
        let held = owner.handles[owner.open(1, admin.session, file.handle).unwrap()].unwrap().node;
        assert_eq!(owner.hash_write(held, 4094, b"x"), Ok(()));
        assert_eq!(owner.hash_write(held, 4095, b"x"), Err(Error::Denied));
        assert_eq!(owner.hash_write(held, u64::MAX, b"x"), Err(Error::Denied));
        owner.truncate_home(1, admin.session, file.handle).unwrap();
        let refreshed = owner.handles[owner.open(1, admin.session, file.handle).unwrap()].unwrap().node;
        assert_eq!(refreshed.identity(), held.identity());
        assert_eq!(refreshed.size, 0);
        assert_eq!(owner.write(1, admin.session, file.handle, 0, b"Style * BorderWidth 6\n").unwrap().bytes, 22);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 5);
        owner.close(1, admin.session, file.handle).unwrap();
        owner.close(1, admin.session, directory.handle).unwrap();
    }
    #[test]
    fn development_project_directories_require_the_compiler_and_one_observed_level() {
        let (mut owner, admin, pkg, home) = setup();
        let home_node = owner.handles[owner.open(1, admin.session, home.handle).unwrap()].unwrap().node;
        for bad in [b"".as_slice(), b".", b"..", b".hidden", b"-flag", b"a..b", b"a/b", b"a b", &[b'a'; 64]] {
            assert!(!project_name(bad));
            assert_eq!(owner.hash_namespace(home_node, &Mutation::MakeDirectory(bad)), Err(Error::Denied));
        }
        assert!(project_name(b"src-build_2.c"));
        assert_eq!(owner.hash_namespace(home_node, &Mutation::MakeDirectory(b"src")).is_ok(), cfg!(fs_development_cc));
        if cfg!(fs_development_cc) {
            owner.backend.as_mut().unwrap().project_exists = false;
            owner.namespace(1, admin.session, home.handle, Mutation::MakeDirectory(b"src")).unwrap();
        }
        let project = owner.lookup(1, admin.session, home.handle, b"src", Rights::ALL);
        if !cfg!(fs_development_cc) {
            assert_eq!(project, Err(Error::Denied));
            return;
        }
        let project = project.unwrap();
        let directory = owner.handles[owner.open(1, admin.session, project.handle).unwrap()].unwrap().node;
        assert_eq!(owner.import_directory(directory), Ok(()));
        let mut listing = [0; MAX_READ];
        assert_eq!(owner.directory_entries(1, admin.session, project.handle, &mut listing).unwrap(), 18);
        assert_eq!(&listing[12..18], b"unit.c");
        assert_eq!(owner.hash_namespace(directory, &Mutation::Create(b"new.c")), Ok(()));
        assert_eq!(owner.hash_namespace(directory, &Mutation::Remove(b"unit.c")), Ok(()));
        assert_eq!(owner.hash_namespace(directory, &Mutation::MakeDirectory(b"deep")), Err(Error::Denied));
        assert_eq!(owner.hash_namespace(home_node, &Mutation::RemoveDirectory(b"src")), Err(Error::Denied));
        assert_eq!(owner.import_directory(node(99, 0)), Err(Error::Denied));
        assert_eq!(owner.hash_lookup(Node::new(directory.object, 2, 0, Kind::Directory), b"unit.c"), Err(Error::Denied));
        assert_eq!(owner.import_guard.observe(directory, b"deep", Node::new(13, 1, 0, Kind::Directory)), Err(Error::Denied));
        assert_eq!(owner.import_guard.observe(home_node, b"alias", directory), Err(Error::InvalidMetadata));
        let file = owner.lookup(1, admin.session, project.handle, b"unit.c", Rights::new(22).unwrap()).unwrap();
        assert_eq!(owner.write(1, admin.session, file.handle, 0, b"int unit;" ).unwrap().bytes, 9);
        assert_eq!(owner.import_rename(1, admin.session, (project.handle, home.handle), file.handle, b"unit.c", b"saved.c"), Err(Error::Denied));
        assert_eq!(owner.import_rename(1, admin.session, (project.handle, pkg.handle), file.handle, b"unit.c", b"saved.c"), Err(Error::Denied));
        owner.import_rename(1, admin.session, (project.handle, project.handle), file.handle, b"unit.c", b"saved.c").unwrap();
        assert_eq!(owner.import_guard.lease(node(12, 9)).unwrap().name(), b"saved.c");
        assert_eq!(owner.backend.as_ref().unwrap().effects, 3);
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn development_project_observation_stops_before_the_forty_first_object() {
        let (mut owner, admin, _pkg, home) = setup();
        let home_node = owner.handles[owner.open(1, admin.session, home.handle).unwrap()].unwrap().node;
        assert_eq!(LEASES, 40);
        for index in 0..38 {
            let name = [b'f', b'A' + index];
            owner.import_guard.observe(home_node, &name, node(100 + index as u64, 0)).unwrap();
        }
        assert_eq!(owner.import_guard.observe(home_node, b"overflow", node(200, 0)), Err(Error::Full));
        assert_eq!(owner.hash_namespace(home_node, &Mutation::Create(b"overflow")), Err(Error::Full));
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
    }
    #[cfg(not(fs_development_make))]
    #[test]
    fn development_default_denies_make_names_and_retains_eighty_attempts() {
        let (owner, _, _, _) = setup();
        assert_eq!(MUTATION_LIMIT, 80);
        for name in [b"make".as_slice(), b"make-candidate"] {
            assert_eq!(owner.hash_lookup(node(2, 0), name), Err(Error::Denied));
            assert_eq!(
                owner.hash_namespace(node(2, 0), &Mutation::Create(name)),
                Err(Error::Denied)
            );
        }
    }
    #[cfg(fs_development_make)]
    #[test]
    fn development_make_checks_budget_bounds_held_pair_and_nonreplacement() {
        let (mut owner, admin, pkg, home) = setup();
        assert_eq!(MUTATION_LIMIT, if cfg!(fs_development_cc) { 192 } else { 96 });
        for (name, attempts) in [
            (b"candidate".as_slice(), 14),
            (b"wc-candidate", 27),
            (b"toybox-dev-candidate", 51),
            (b"make-candidate", 90),
        ] {
            owner.writes = MUTATION_LIMIT - attempts;
            assert_eq!(
                owner.hash_namespace(node(2, 0), &Mutation::Create(name)),
                Ok(())
            );
            owner.writes += 1;
            assert_eq!(
                owner.hash_namespace(node(2, 0), &Mutation::Create(name)),
                Err(Error::WriteLimit)
            );
            assert_eq!(
                owner.hash_namespace(node(2, 0), &Mutation::Remove(name)),
                Ok(())
            );
        }
        owner.writes = 0;
        let make = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"make-candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let wc = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"wc-candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let object = node(9, 0);
        assert_eq!(owner.hash_write(object, 360447, b"x"), Ok(()));
        for (offset, bytes) in [(360448, b"x".as_slice()), (360447, b"xy"), (u64::MAX, b"x")] {
            assert_eq!(owner.hash_write(object, offset, bytes), Err(Error::Denied));
        }
        for (directories, child, from, to) in [
            (
                (pkg.handle, pkg.handle),
                make.handle,
                b"make-candidate".as_slice(),
                b"wc".as_slice(),
            ),
            (
                (pkg.handle, pkg.handle),
                wc.handle,
                b"wc-candidate",
                b"make",
            ),
            (
                (pkg.handle, pkg.handle),
                wc.handle,
                b"make-candidate",
                b"make",
            ),
            (
                (pkg.handle, home.handle),
                make.handle,
                b"make-candidate",
                b"make",
            ),
        ] {
            assert_eq!(
                owner.import_rename(1, admin.session, directories, child, from, to),
                Err(Error::Denied)
            );
        }
        owner.backend.as_mut().unwrap().make_occupied = true;
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                make.handle,
                b"make-candidate",
                b"make"
            ),
            Err(Error::Backend(17))
        );
        assert_eq!(owner.mutation_attempts(), 0);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        owner.backend.as_mut().unwrap().make_occupied = false;
        owner.writes = MUTATION_LIMIT;
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                make.handle,
                b"make-candidate",
                b"make"
            ),
            Err(Error::WriteLimit)
        );
        owner.writes = MUTATION_LIMIT - 1;
        owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                make.handle,
                b"make-candidate",
                b"make",
            )
            .unwrap();
        assert_eq!(owner.mutation_attempts(), MUTATION_LIMIT);
        assert_eq!(owner.import_guard.lease(object).unwrap().name(), b"make");
        assert_eq!(owner.hash_write(object, 0, b"x"), Err(Error::Denied));
        assert_eq!(
            owner.hash_namespace(node(2, 0), &Mutation::Remove(b"make")),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                make.handle,
                b"make",
                b"make-candidate"
            ),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                make.handle,
                b"make-candidate",
                b"make"
            ),
            Err(Error::Denied)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 1);
    }
    #[test]
    fn development_grants_bind_distinct_roots_and_reject_escape_before_effect() {
        let (mut owner, admin, pkg, home) = setup();
        let grant = owner.attach_home(1, admin.session, home.handle, 2).unwrap();
        assert_eq!(
            owner.handles[owner.open(2, grant.session, grant.root.handle).unwrap()]
                .unwrap()
                .node
                .identity(),
            (2, 1)
        );
        assert_eq!(
            owner.handles[owner.open(2, grant.session, grant.home.handle).unwrap()]
                .unwrap()
                .node
                .identity(),
            (3, 1)
        );
        assert_eq!(
            owner.lookup(2, grant.session, grant.root.handle, b"home", Rights::READ),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.lookup(2, grant.session, grant.home.handle, b"../pkg", Rights::READ),
            Err(Error::Invalid)
        );
        assert!(owner
            .namespace(
                1,
                admin.session,
                pkg.handle,
                Mutation::Create(b"unapproved")
            )
            .is_err());
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
    }
    #[test]
    fn development_home_write_append_and_limit_preserve_accounting() {
        let (mut owner, admin, _pkg, home) = setup();
        let file = owner
            .lookup(
                1,
                admin.session,
                home.handle,
                b"note",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        assert_eq!(
            owner
                .write(1, admin.session, file.handle, 0, b"hi")
                .unwrap()
                .bytes,
            2
        );
        assert_eq!(
            owner
                .write(1, admin.session, file.handle, 2, b"!")
                .unwrap()
                .bytes,
            1
        );
        assert_eq!(owner.stat(1, admin.session, file.handle).unwrap().size, 3);
        let node = owner.handles[owner.open(1, admin.session, file.handle).unwrap()]
            .unwrap()
            .node;
        assert_eq!(
            owner.hash_write(node, (HOME_BYTES - 1) as u64, &[1, 2]),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.hash_write(node, (HOME_BYTES - 1) as u64, &[1]),
            Ok(())
        );
        assert_eq!(
            HOME_BYTES,
            if cfg!(fs_development_cc) { 65536 } else { 4096 }
        );
        owner.writes = MUTATION_LIMIT;
        assert_eq!(
            owner.write(1, admin.session, file.handle, 3, b"x"),
            Err(Error::WriteLimit)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 2);
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn development_compiler_home_accepts_sixteen_chunks_and_refuses_a_seventeenth() {
        let (mut owner, admin, _pkg, home) = setup();
        let file = owner.lookup(1, admin.session, home.handle, b"note",
            Rights::new(22).unwrap()).unwrap();
        for chunk in 0..16 {
            assert_eq!(owner.write(1, admin.session, file.handle,
                chunk * 4096, &[1; 4096]).unwrap().bytes, 4096);
        }
        assert_eq!(owner.stat(1, admin.session, file.handle).unwrap().size, 65536);
        assert_eq!(owner.write(1, admin.session, file.handle, 65536, &[1]), Err(Error::Denied));
        assert_eq!(owner.backend.as_ref().unwrap().effects, 16);
    }
    #[test]
    fn development_local_package_uses_only_its_own_stage() {
        let (mut owner, admin, pkg, _) = setup();
        let parent = owner.handles[owner.open(1, admin.session, pkg.handle).unwrap()].unwrap().node;
        for name in [b"stage-".as_slice(), b"stage-../a", b"stage-make", b"stage-aa.b",
                     b"stage-wc", b"stage-Upper", b"stage-012", b"stage-abcdefghijklmnopqrstuvwxy"] {
            assert_eq!(candidate_limit(name), None);
        }
        for name in [
            b"purge-make".as_slice(),
            b"purge-../freq",
            b"purge-Upper",
            b"purge-012",
        ] {
            assert_eq!(owner.hash_lookup(parent, name), Err(Error::Denied));
        }
        assert_eq!(
            owner.hash_lookup(parent, b"purge-freq").is_ok(),
            cfg!(fs_development_cc)
        );
        assert_eq!(
            owner.hash_namespace(parent, &Mutation::Create(b"purge-freq")),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.hash_namespace(parent, &Mutation::Remove(b"local-freq")),
            Err(Error::Denied)
        );
        let stage = b"stage-freq";
        assert_eq!(owner.hash_lookup(parent, b"local-freq").is_ok(), cfg!(fs_development_cc));
        assert_eq!(candidate_limit(stage), cfg!(fs_development_cc).then_some(65600));
        assert_eq!(candidate_limit(b"local-freq"), None);
        assert_eq!(owner.hash_namespace(parent, &Mutation::Create(b"local-freq")), Err(Error::Denied));
        if cfg!(fs_development_cc) {
            owner.writes = MUTATION_LIMIT - 18;
            assert_eq!(owner.hash_namespace(parent, &Mutation::Create(stage)), Err(Error::WriteLimit));
            owner.writes -= 1;
            assert_eq!(owner.hash_namespace(parent, &Mutation::Create(stage)), Ok(()));
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn development_local_removal_requires_exact_withdrawal_and_closed_verified_lease() {
        let (mut owner, admin, pkg, home) = setup();
        let lookup = |owner: &mut Owner<Storage, Time>, name: &[u8]| {
            owner.lookup(1, admin.session, pkg.handle, name, Rights::new(18).unwrap())
        };
        let child = lookup(&mut owner, b"local-freq").unwrap();
        for (from, to, destination) in [
            (b"local-freq".as_slice(), b"purge-bc".as_slice(), pkg.handle),
            (b"local-freq", b"purge-freq", home.handle),
            (b"local-freq", b"stage-freq", pkg.handle),
        ] {
            assert!(
                owner
                    .import_rename(
                        1,
                        admin.session,
                        (pkg.handle, destination),
                        child.handle,
                        from,
                        to
                    )
                    .is_err()
            );
        }
        owner.backend.as_mut().unwrap().local_size += 1;
        assert!(
            owner
                .import_rename(
                    1,
                    admin.session,
                    (pkg.handle, pkg.handle),
                    child.handle,
                    b"local-freq",
                    b"purge-freq"
                )
                .is_err()
        );
        owner.backend.as_mut().unwrap().local_size -= 1;
        owner.backend.as_mut().unwrap().local_stage = true;
        assert!(
            owner
                .import_rename(
                    1,
                    admin.session,
                    (pkg.handle, pkg.handle),
                    child.handle,
                    b"local-freq",
                    b"purge-freq"
                )
                .is_err()
        );
        owner.backend.as_mut().unwrap().local_stage = false;
        let alias = lookup(&mut owner, b"local-freq").unwrap();
        assert!(
            owner
                .import_rename(
                    1,
                    admin.session,
                    (pkg.handle, pkg.handle),
                    child.handle,
                    b"local-freq",
                    b"purge-freq"
                )
                .is_err()
        );
        owner.close(1, admin.session, alias.handle).unwrap();
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                child.handle,
                b"local-freq",
                b"purge-freq",
            )
            .unwrap();
        assert!(
            owner
                .namespace(
                    1,
                    admin.session,
                    pkg.handle,
                    Mutation::Remove(b"purge-freq")
                )
                .is_err()
        );
        owner.close(1, admin.session, child.handle).unwrap();
        owner
            .namespace(
                1,
                admin.session,
                pkg.handle,
                Mutation::Remove(b"purge-freq"),
            )
            .unwrap();
        assert_eq!(owner.backend.as_ref().unwrap().effects, 2);
        assert!(lookup(&mut owner, b"purge-freq").is_err());
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn development_local_removal_denies_unobserved_and_changed_pending_objects() {
        for fault in 0..6 {
            let (mut owner, admin, pkg, _) = setup();
            owner.backend.as_mut().unwrap().local_state = 1;
            if fault != 0 {
                let child = owner
                    .lookup(
                        1,
                        admin.session,
                        pkg.handle,
                        b"purge-freq",
                        Rights::new(18).unwrap(),
                    )
                    .unwrap();
                owner.close(1, admin.session, child.handle).unwrap();
            }
            let backend = owner.backend.as_mut().unwrap();
            match fault {
                1 => backend.local_size += 1,
                2 => backend.local_object = 14,
                3 => backend.local_links = 2,
                4 => backend.local_stage = true,
                5 => backend.local_state = 0,
                _ => (),
            }
            assert!(
                owner
                    .namespace(
                        1,
                        admin.session,
                        pkg.handle,
                        Mutation::Remove(b"purge-freq")
                    )
                    .is_err(),
                "fault {fault}"
            );
            assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn development_local_removal_lost_confirmation_retires_without_replay() {
        let (mut owner, admin, pkg, _) = setup();
        owner.backend.as_mut().unwrap().local_state = 1;
        let child = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"purge-freq",
                Rights::new(18).unwrap(),
            )
            .unwrap();
        owner.close(1, admin.session, child.handle).unwrap();
        owner.backend.as_mut().unwrap().fail = true;
        assert_eq!(
            owner.namespace(
                1,
                admin.session,
                pkg.handle,
                Mutation::Remove(b"purge-freq")
            ),
            Err(Error::Uncertain)
        );
        assert!(owner.poisoned && owner.backend.is_none());
        assert!(
            owner
                .namespace(
                    1,
                    admin.session,
                    pkg.handle,
                    Mutation::Remove(b"purge-freq")
                )
                .is_err()
        );
        assert_eq!(owner.writes, 1);
    }
    #[test]
    fn development_package_publication_is_confined_and_installed_write_denied() {
        let (mut owner, admin, pkg, home) = setup();
        let file = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        assert!(owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, home.handle),
                file.handle,
                b"candidate",
                b"bytecount"
            )
            .is_err());
        owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                file.handle,
                b"candidate",
                b"bytecount",
            )
            .unwrap();
        assert_eq!(
            owner.write(1, admin.session, file.handle, 0, b"x"),
            Err(Error::Denied)
        );
        assert!(owner
            .namespace(1, admin.session, pkg.handle, Mutation::Remove(b"bytecount"))
            .is_err());
        assert_eq!(owner.backend.as_ref().unwrap().effects, 1);
    }
    #[test]
    fn development_wc_has_separate_limit_and_publication() {
        let (mut owner, admin, pkg, _home) = setup();
        let bytecount = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let wc = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"wc-candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let byte_node = owner.handles[owner.open(1, admin.session, bytecount.handle).unwrap()]
            .unwrap()
            .node;
        let wc_node = owner.handles[owner.open(1, admin.session, wc.handle).unwrap()]
            .unwrap()
            .node;
        assert_eq!(
            owner.hash_namespace(node(2, 0), &Mutation::Create(b"wc-candidate")),
            Ok(())
        );
        assert_eq!(
            owner.hash_namespace(node(2, 0), &Mutation::Create(b"wc")),
            Err(Error::Denied)
        );
        assert_eq!(owner.hash_write(byte_node, 48 * 1024 - 1, b"x"), Ok(()));
        assert_eq!(
            owner.hash_write(byte_node, 48 * 1024, b"x"),
            Err(Error::Denied)
        );
        assert_eq!(owner.hash_write(wc_node, 100 * 1024 - 1, b"x"), Ok(()));
        assert_eq!(
            owner.hash_write(wc_node, 100 * 1024, b"x"),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.hash_write(wc_node, u64::MAX, b"x"),
            Err(Error::Denied)
        );
        for (child, from, to) in [
            (
                wc.handle,
                b"wc-candidate".as_slice(),
                b"bytecount".as_slice(),
            ),
            (bytecount.handle, b"candidate".as_slice(), b"wc".as_slice()),
        ] {
            assert_eq!(
                owner.import_rename(1, admin.session, (pkg.handle, pkg.handle), child, from, to),
                Err(Error::Denied)
            );
        }
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                wc.handle,
                b"wc-candidate",
                b"wc",
            )
            .unwrap();
        assert_eq!(owner.import_guard.lease(wc_node).unwrap().name(), b"wc");
        assert_eq!(owner.hash_write(wc_node, 0, b"x"), Err(Error::Denied));
        assert_eq!(
            owner.namespace(1, admin.session, pkg.handle, Mutation::Remove(b"wc")),
            Err(Error::Denied)
        );
        owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                bytecount.handle,
                b"candidate",
                b"bytecount",
            )
            .unwrap();
        assert!(
            owner.backend.as_ref().unwrap().wc_published
                && owner.backend.as_ref().unwrap().published
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 2);

        // A package grant cannot host the removal transaction or move
        // either installed executable back to a writable candidate.
        for name in [b".removal".as_slice(), b"removals"] {
            assert!(matches!(
                owner.lookup(1, admin.session, pkg.handle, name, Rights::LOOKUP),
                Err(Error::Denied)
            ));
            assert_eq!(
                owner.namespace(1, admin.session, pkg.handle, Mutation::MakeDirectory(name)),
                Err(Error::Denied)
            );
        }
        for (child, from, to) in [
            (
                bytecount.handle,
                b"bytecount".as_slice(),
                b"candidate".as_slice(),
            ),
            (wc.handle, b"wc", b"wc-candidate"),
        ] {
            assert_eq!(
                owner.import_rename(1, admin.session, (pkg.handle, pkg.handle), child, from, to),
                Err(Error::Denied)
            );
        }
        assert_eq!(owner.mutation_attempts(), 2);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 2);
    }
    #[test]
    fn development_toybox_candidate_preflights_remaining_mutations() {
        let (mut owner, admin, pkg, _home) = setup();
        let operation = Mutation::Create(b"toybox-dev-candidate");
        owner.writes = MUTATION_LIMIT - TOYBOX_INSTALL_MUTATIONS;
        assert_eq!(owner.hash_namespace(node(2, 0), &operation), Ok(()));
        for used in [
            MUTATION_LIMIT - TOYBOX_INSTALL_MUTATIONS + 1,
            MUTATION_LIMIT - 1,
            MUTATION_LIMIT,
        ] {
            owner.writes = used;
            assert_eq!(
                owner.namespace(
                    1,
                    admin.session,
                    pkg.handle,
                    Mutation::Create(b"toybox-dev-candidate")
                ),
                Err(Error::WriteLimit)
            );
            assert_eq!(owner.mutation_attempts(), used);
            assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        }
        // Creation preflight is not a reservation. Existing candidates remain
        // readable/removable and later effects still consume the live ledger.
        assert_eq!(
            owner.hash_namespace(node(2, 0), &Mutation::Remove(b"toybox-dev-candidate")),
            Ok(())
        );
        assert_eq!(
            owner.hash_namespace(node(2, 0), &Mutation::Create(b"wc-candidate")),
            if cfg!(fs_development_make) {
                Err(Error::WriteLimit)
            } else {
                Ok(())
            }
        );
    }
    #[test]
    fn development_toybox_has_separate_bounds_and_exact_publication() {
        let (mut owner, admin, pkg, home) = setup();
        let gc = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"toybox-dev-candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let wc = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"wc-candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let bytecount = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        let gc_node = owner.handles[owner.open(1, admin.session, gc.handle).unwrap()]
            .unwrap()
            .node;
        assert_eq!(owner.hash_write(gc_node, 196 * 1024 - 1, b"x"), Ok(()));
        for (offset, bytes) in [
            (196 * 1024, b"x".as_slice()),
            (196 * 1024 - 1, b"xy"),
            (u64::MAX, b"x"),
        ] {
            assert_eq!(owner.hash_write(gc_node, offset, bytes), Err(Error::Denied));
        }
        assert_eq!(owner.hash_write(node(99, 0), 0, b"x"), Err(Error::Denied));
        assert_eq!(
            owner.hash_namespace(node(2, 0), &Mutation::Create(b"toybox-dev")),
            Err(Error::Denied)
        );
        for (child, from, to) in [
            (
                gc.handle,
                b"toybox-dev-candidate".as_slice(),
                b"wc".as_slice(),
            ),
            (gc.handle, b"toybox-dev-candidate", b"bytecount"),
            (wc.handle, b"wc-candidate", b"toybox-dev"),
            (bytecount.handle, b"candidate", b"toybox-dev"),
            (wc.handle, b"toybox-dev-candidate", b"toybox-dev"),
        ] {
            assert_eq!(
                owner.import_rename(1, admin.session, (pkg.handle, pkg.handle), child, from, to),
                Err(Error::Denied)
            );
        }
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, home.handle),
                gc.handle,
                b"toybox-dev-candidate",
                b"toybox-dev"
            ),
            Err(Error::Denied)
        );
        owner.writes = MUTATION_LIMIT;
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                gc.handle,
                b"toybox-dev-candidate",
                b"toybox-dev"
            ),
            Err(Error::WriteLimit)
        );
        assert_eq!(
            owner.import_guard.lease(gc_node).unwrap().name(),
            b"toybox-dev-candidate"
        );
        owner.writes = 0;
        owner.backend.as_mut().unwrap().gc_occupied = true;
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                gc.handle,
                b"toybox-dev-candidate",
                b"toybox-dev"
            ),
            Err(Error::Backend(17))
        );
        owner.backend.as_mut().unwrap().gc_occupied = false;
        assert_eq!(owner.mutation_attempts(), 0);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        owner
            .import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                gc.handle,
                b"toybox-dev-candidate",
                b"toybox-dev",
            )
            .unwrap();
        assert!(owner.backend.as_ref().unwrap().gc_published);
        assert_eq!(
            owner.import_guard.lease(gc_node).unwrap().name(),
            b"toybox-dev"
        );
        assert_eq!(owner.hash_write(gc_node, 0, b"x"), Err(Error::Denied));
        assert_eq!(
            owner.namespace(
                1,
                admin.session,
                pkg.handle,
                Mutation::Remove(b"toybox-dev")
            ),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                gc.handle,
                b"toybox-dev",
                b"toybox-dev-candidate"
            ),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.import_rename(
                1,
                admin.session,
                (pkg.handle, pkg.handle),
                gc.handle,
                b"toybox-dev-candidate",
                b"toybox-dev"
            ),
            Err(Error::Denied)
        );
        assert_eq!(owner.mutation_attempts(), 1);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 1);
    }
    #[cfg(not(fs_installed_root))]
    fn truncate_file(owner: &mut Owner<Storage, Time>, admin: Attachment, home: Entry) -> Entry {
        owner.backend.as_mut().unwrap().size = 9;
        owner
            .lookup(
                1,
                admin.session,
                home.handle,
                b"note",
                Rights::new(22).unwrap(),
            )
            .unwrap()
    }

    #[cfg(not(fs_installed_root))]
    #[test]
    fn development_truncate_preserves_identity_and_updates_the_existing_handle() {
        let (mut owner, admin, _pkg, home) = setup();
        let file = truncate_file(&mut owner, admin, home);
        let before = owner.handles[owner.open(1, admin.session, file.handle).unwrap()].unwrap();
        let completion = owner.truncate_home(1, admin.session, file.handle).unwrap();
        assert_eq!(
            completion,
            Completion {
                error: 0,
                txg: 1,
                bytes_staged: 0,
                state: 2
            }
        );
        let current = owner.handles[owner.open(1, admin.session, file.handle).unwrap()].unwrap();
        assert_eq!(current.node.identity(), before.node.identity());
        assert_eq!(current.rights, before.rights);
        assert_eq!(current.serial, before.serial);
        assert_eq!(owner.stat(1, admin.session, file.handle).unwrap().size, 0);
        assert_eq!(owner.import_guard.lease(current.node).unwrap().node.size, 0);
        assert_eq!(owner.mutation_attempts(), 1);
        assert_eq!(owner.backend.as_ref().unwrap().effects, 1);
        // A repeated request cannot manufacture another successful mutation.
        assert_eq!(
            owner.truncate_home(1, admin.session, file.handle),
            Err(Error::Denied)
        );
        assert_eq!(owner.mutation_attempts(), 1);
        owner
            .write(1, admin.session, file.handle, 0, b"new")
            .unwrap();
        assert_eq!(owner.stat(1, admin.session, file.handle).unwrap().size, 3);
    }

    #[cfg(not(fs_installed_root))]
    #[test]
    fn development_truncate_denies_aliases_wrong_rights_packages_stale_and_exhaustion() {
        let (mut owner, admin, pkg, home) = setup();
        let file = truncate_file(&mut owner, admin, home);
        let alias = owner
            .lookup(1, admin.session, home.handle, b"note", Rights::READ)
            .unwrap();
        assert_eq!(
            owner.truncate_home(1, admin.session, file.handle),
            Err(Error::Backend(16))
        );
        assert_eq!(
            owner.truncate_home(1, admin.session, alias.handle),
            Err(Error::Denied)
        );
        owner.close(1, admin.session, alias.handle).unwrap();
        assert!(owner.truncate_home(2, admin.session, file.handle).is_err());
        assert!(owner
            .truncate_home(
                1,
                Session {
                    epoch: admin.session.epoch + 1,
                    ..admin.session
                },
                file.handle
            )
            .is_err());
        assert!(owner
            .truncate_home(
                1,
                admin.session,
                Handle {
                    serial: u64::MAX,
                    ..file.handle
                }
            )
            .is_err());
        let candidate = owner
            .lookup(
                1,
                admin.session,
                pkg.handle,
                b"candidate",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        assert_eq!(
            owner.truncate_home(1, admin.session, candidate.handle),
            Err(Error::Denied)
        );
        assert_eq!(
            owner.truncate_home(1, admin.session, home.handle),
            Err(Error::Denied)
        );
        owner.writes = MUTATION_LIMIT;
        assert_eq!(
            owner.truncate_home(1, admin.session, file.handle),
            Err(Error::WriteLimit)
        );
        assert_eq!(owner.backend.as_ref().unwrap().effects, 0);
        assert_eq!(owner.backend.as_ref().unwrap().size, 9);
    }

    #[cfg(not(fs_installed_root))]
    #[test]
    fn development_truncate_failed_or_uncertain_completion_retires_without_replay() {
        for fault in [
            PublicationFault::BeforeEffect,
            PublicationFault::LostAfterEffect,
            PublicationFault::UnchangedTruncate,
            PublicationFault::WrongCompletion(Completion {
                error: 0,
                txg: 0,
                bytes_staged: 0,
                state: 2,
            }),
            PublicationFault::WrongCompletion(Completion {
                error: 0,
                txg: 1,
                bytes_staged: 1,
                state: 2,
            }),
            PublicationFault::WrongCompletion(Completion {
                error: 28,
                txg: 0,
                bytes_staged: 0,
                state: 0,
            }),
            PublicationFault::WrongCompletion(Completion {
                error: 5,
                txg: 1,
                bytes_staged: 0,
                state: 1,
            }),
        ] {
            let (mut owner, admin, _pkg, home) = setup();
            let file = truncate_file(&mut owner, admin, home);
            owner.backend.as_mut().unwrap().publication_fault = fault;
            assert!(owner.truncate_home(1, admin.session, file.handle).is_err());
            assert!(owner.poisoned && owner.backend.is_none());
            assert!(owner.handles.iter().all(Option::is_none));
            assert_eq!(owner.mutation_attempts(), 1);
            for _ in 0..2 {
                assert_eq!(
                    owner.truncate_home(1, admin.session, file.handle),
                    Err(Error::Poisoned)
                );
                assert_eq!(owner.mutation_attempts(), 1);
            }
        }
    }

    fn interrupted_publication(fault: PublicationFault, expected: Error, applied: bool) {
        let (mut owner, admin, pkg, _home) = setup();
        let file = owner
            .lookup(1, admin.session, pkg.handle, b"candidate", Rights::new(22).unwrap())
            .unwrap();
        let observed = Rc::new(Cell::new(Publication::default()));
        let storage = owner.backend.as_mut().unwrap();
        storage.publication = Some(observed.clone());
        storage.publication_fault = fault;
        assert_eq!(
            owner.import_rename(1, admin.session, (pkg.handle, pkg.handle),
                                file.handle, b"candidate", b"bytecount"),
            Err(expected)
        );
        assert!(owner.poisoned && owner.backend.is_none());
        assert!(owner.handles.iter().all(Option::is_none));
        assert!(owner.connections.iter().all(Option::is_none));
        assert_eq!(owner.mutation_attempts(), 1);
        assert_eq!(owner.import_guard.lease(node(4, 0)).unwrap().name(), b"candidate");
        let record = observed.get();
        assert_eq!((record.calls, record.applied, record.drops), (1, usize::from(applied), 1));
        assert_eq!((record.candidate, record.published), (!applied, applied));
        for _ in 0..2 {
            assert_eq!(
                owner.import_rename(1, admin.session, (pkg.handle, pkg.handle),
                                    file.handle, b"candidate", b"bytecount"),
                Err(Error::Poisoned)
            );
            assert_eq!(
                owner.lookup(1, admin.session, pkg.handle, b"bytecount", Rights::READ),
                Err(Error::Poisoned)
            );
        }
        owner.shutdown();
        assert_eq!(owner.mutation_attempts(), 1);
        assert_eq!((observed.get().calls, observed.get().drops), (1, 1));
    }

    #[test]
    fn development_package_publication_interruption_retires_without_replay() {
        interrupted_publication(PublicationFault::BeforeEffect, Error::Uncertain, false);
        interrupted_publication(PublicationFault::LostAfterEffect, Error::Uncertain, true);
    }

    #[test]
    fn development_package_publication_wrong_completion_never_accepts() {
        for completion in [
            Completion { error: 0, txg: 0, bytes_staged: 0, state: 2 },
            Completion { error: 0, txg: 1, bytes_staged: 1, state: 2 },
            Completion { error: 0, txg: 1, bytes_staged: 0, state: 0 },
            Completion { error: 5, txg: 1, bytes_staged: 0, state: 2 },
            Completion { error: 28, txg: 0, bytes_staged: 0, state: 0 },
        ] {
            let expected = if completion.error == 28 {
                Error::Backend(28)
            } else {
                Error::WriteFailed(completion)
            };
            interrupted_publication(PublicationFault::WrongCompletion(completion), expected, true);
        }
    }

    #[test]
    fn development_rename_updates_held_provenance_and_uncertain_effect_retires() {
        let (mut owner, admin, _pkg, home) = setup();
        let file = owner
            .lookup(
                1,
                admin.session,
                home.handle,
                b"note",
                Rights::new(22).unwrap(),
            )
            .unwrap();
        owner
            .import_rename(
                1,
                admin.session,
                (home.handle, home.handle),
                file.handle,
                b"note",
                b"saved",
            )
            .unwrap();
        assert_eq!(
            owner.import_guard.lease(node(5, 0)).unwrap().name(),
            b"saved"
        );
        owner
            .write(1, admin.session, file.handle, 0, b"ok")
            .unwrap();
        owner.backend.as_mut().unwrap().fail = true;
        assert_eq!(
            owner.write(1, admin.session, file.handle, 2, b"x"),
            Err(Error::Uncertain)
        );
        assert!(owner.poisoned && owner.backend.is_none());
    }
}
