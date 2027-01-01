// SPDX-License-Identifier: BSD-2-Clause
//! Private one-attempt namespace policy; credentials are trusted labels only.
use super::*;

#[derive(Clone, Copy)]
pub struct Identity {
    pub(crate) uid: u64,
    pub(crate) gid: u64,
}
impl Identity {
    pub fn new(uid: u64, gid: u64) -> Result<Self, Error> {
        if uid > i32::MAX as u64 || gid > i32::MAX as u64 {
            return Err(Error::Invalid);
        }
        Ok(Self { uid, gid })
    }

    /// Trusted labels for the typed bridge, never namespace authority.
    pub fn credentials(self) -> (u64, u64) {
        (self.uid, self.gid)
    }
}

/// Exact Owner result and typed backend result before Owner normalization.
#[cfg(fs_home_native)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct NamespaceObservation {
    pub result: Result<Completion, Error>,
    pub provider: Option<Result<Completion, Lost>>,
}

pub enum Mutation<'a> {
    Create(&'a [u8]),
    #[cfg(fs_directories)]
    MakeDirectory(&'a [u8]),
    #[cfg(fs_directories)]
    RemoveDirectory(&'a [u8]),
    Rename(&'a [u8], &'a [u8]),
    Remove(&'a [u8]),
}

/// Trusted synchronous provider input; client fields never contain these IDs.
pub enum Namespace<'a> {
    Create {
        name: &'a [u8],
        uid: u64,
        gid: u64,
    },
    #[cfg(fs_directories)]
    MakeDirectory {
        name: &'a [u8],
        uid: u64,
        gid: u64,
    },
    #[cfg(fs_directories)]
    RemoveDirectory {
        name: &'a [u8],
        directory: Node,
    },
    Rename {
        from: &'a [u8],
        to: &'a [u8],
        file: Node,
    },
    Remove {
        name: &'a [u8],
        file: Node,
    },
}

fn name(value: &[u8]) -> Result<(), Error> {
    if value.is_empty()
        || value.len() > if cfg!(fs_names) { 255 } else { 16 }
        || value == b"."
        || value == b".."
        || value.contains(&0)
        || value.contains(&b'/')
    {
        return Err(Error::Invalid);
    }
    Ok(())
}

impl<B: Backend, C: Clock> Owner<B, C> {
    /// Trusted bootstrap configuration, never an opcode or authority source.
    pub fn with_namespace_identity(mut self, identity: Identity) -> Self {
        self.set_namespace_identity(identity);
        self
    }

    /// Set the trusted bootstrap identity before granting namespace access.
    pub fn set_namespace_identity(&mut self, identity: Identity) {
        self.identity = Some(identity);
    }

    #[cfg(fs_mixed)]
    pub fn mutation_attempts(&self) -> MutationCount {
        #[cfg(fs_interactive)]
        { self.settled_mutations.saturating_add(self.writes) }
        #[cfg(not(fs_interactive))]
        { self.writes }
    }

    #[cfg(fs_interactive)]
    pub(super) fn interactive_mutation(&mut self) -> Result<(), Error> {
        if self.settled_mutations.checked_add(self.writes).and_then(|n| n.checked_add(1)).is_none() {
            self.retire();
            return Err(Error::WriteLimit);
        }
        Ok(())
    }

    /// Invoked only after the complete successful reply and body are delivered.
    /// This renews transaction fuel while preserving poison and all identities.
    #[cfg(fs_interactive)]
    pub fn settle_interactive(&mut self) -> Result<(), Error> {
        if self.poisoned || self.backend.is_none() || self.write_used { return Err(Error::Poisoned); }
        let Some(total) = self.settled_mutations.checked_add(self.writes) else {
            self.retire();
            return Err(Error::WriteLimit);
        };
        if let Err(error) = self.backend.as_mut().ok_or(Error::Closed)?.settle_interactive() {
            self.retire();
            return Err(error);
        }
        self.settled_mutations = total;
        self.writes = 0;
        Ok(())
    }

    pub fn namespace_finished(&self) -> bool {
        self.poisoned || self.backend.is_none()
    }

    pub fn namespace(
        &mut self,
        peer: u64,
        session: Session,
        directory: Handle,
        operation: Mutation<'_>,
    ) -> Result<Completion, Error> {
        self.namespace_inner::<false>(peer, session, directory, operation, &mut None)
    }

    /// Trusted bootstrap diagnostic. The provider observation is copied before
    /// Owner validation/parent refresh; it supplies no retry or authority.
    #[cfg(fs_home_native)]
    pub fn namespace_observed(
        &mut self,
        peer: u64,
        session: Session,
        directory: Handle,
        operation: Mutation<'_>,
    ) -> NamespaceObservation {
        let mut provider = None;
        let result =
            self.namespace_inner::<true>(peer, session, directory, operation, &mut provider);
        NamespaceObservation { result, provider }
    }

    #[inline]
    fn namespace_inner<const OBSERVED: bool>(
        &mut self,
        peer: u64,
        session: Session,
        directory: Handle,
        operation: Mutation<'_>,
        provider: &mut Option<Result<Completion, Lost>>,
    ) -> Result<Completion, Error> {
        let index = self.open(peer, session, directory)?;
        let parent = self.handles[index].ok_or(Error::Stale)?;
        if !parent.rights.contains(Rights::LOOKUP) || !parent.rights.contains(Rights::MUTATE_DIR) {
            return Err(Error::Denied);
        }
        if parent.node.kind != Kind::Directory {
            return Err(Error::NotDirectory);
        }
        #[cfg(fs_package_bytecount)]
        self.package_namespace(parent.node, &operation)?;
        #[cfg(fs_package_hash)]
        self.hash_namespace(parent.node, &operation)?;
        let identity = self.identity.ok_or(Error::Denied)?;
        let (source, destination, removing) = match operation {
            Mutation::Create(value) => (value, None, false),
            #[cfg(fs_directories)]
            Mutation::MakeDirectory(value) => (value, None, false),
            #[cfg(fs_directories)]
            Mutation::RemoveDirectory(value) => (value, None, true),
            Mutation::Rename(from, to) => (from, Some(to), false),
            Mutation::Remove(value) => (value, None, true),
        };
        name(source)?;
        if let Some(to) = destination {
            name(to)?;
            if source == to || source.len() + to.len() > if cfg!(fs_names) { 510 } else { 16 } {
                return Err(Error::Invalid);
            }
        }
        #[cfg(fs_mixed)]
        {
            if self.writes == MUTATION_LIMIT {
                return Err(Error::WriteLimit);
            }
            // This finite mixed profile mutates only its provisioned root.
            // Never refresh a child directory through an unrelated root lookup.
            #[cfg(not(fs_directories))]
            if self.root.identity() != parent.node.identity() {
                return Err(Error::Denied);
            }
        }
        if self.write_used {
            return Err(Error::WriteLimit);
        }
        let creating = match operation {
            Mutation::Create(_) => true,
            #[cfg(fs_directories)]
            Mutation::MakeDirectory(_) => true,
            _ => false,
        };
        let expected_kind = Kind::File;
        #[cfg(fs_directories)]
        let expected_kind = if matches!(operation, Mutation::RemoveDirectory(_)) {
            Kind::Directory
        } else {
            expected_kind
        };
        let file = if creating {
            None
        } else {
            let file = self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .lookup(parent.node, source)?;
            if !file.valid() || file.kind != expected_kind {
                return Err(Error::InvalidMetadata);
            }
            #[cfg(all(fs_development, fs_development_cc))]
            if removing {
                self.local_removal_current(parent.node, source, file)?;
            }
            #[cfg(all(fs_development, native_rescue_dirs))]
            if matches!(operation, Mutation::RemoveDirectory(_)) {
                self.rescue_directory_current(file)?;
            }
            if removing
                && self
                    .handles
                    .iter()
                    .flatten()
                    .any(|open| open.node.identity() == file.identity())
            {
                return Err(Error::Denied);
            }
            Some(file)
        };
        let operation = match operation {
            #[cfg(fs_directories)]
            Mutation::MakeDirectory(name) => Namespace::MakeDirectory {
                name,
                uid: identity.uid,
                gid: identity.gid,
            },
            #[cfg(fs_directories)]
            Mutation::RemoveDirectory(name) => Namespace::RemoveDirectory {
                name,
                directory: file.ok_or(Error::InvalidMetadata)?,
            },
            Mutation::Create(name) => Namespace::Create {
                name,
                uid: identity.uid,
                gid: identity.gid,
            },
            Mutation::Rename(from, to) => Namespace::Rename {
                from,
                to,
                file: file.ok_or(Error::InvalidMetadata)?,
            },
            Mutation::Remove(name) => Namespace::Remove {
                name,
                file: file.ok_or(Error::InvalidMetadata)?,
            },
        };
        let utc = self.clock.utc()?;
        if utc.seconds > i64::MAX as u64 || utc.nanoseconds >= 1_000_000_000 {
            return Err(Error::Clock);
        }
        self.write_used = true;
        #[cfg(fs_mixed)]
        {
            #[cfg(fs_interactive)]
            self.interactive_mutation()?;
            self.writes += 1;
        }
        let result =
            self.backend
                .as_mut()
                .ok_or(Error::Closed)?
                .mutate(parent.node, operation, utc);
        if OBSERVED {
            *provider = Some(result);
        }
        // The old one-attempt profile consumes all aliases before its reply.
        // Mixed bridge success already consumed/retired/reopened the C context;
        // only coherent, validated identities may continue in that variant.
        #[cfg(not(fs_mixed))]
        self.retire();
        #[cfg(fs_mixed)]
        if matches!(
            result,
            Ok(Completion {
                error: 0,
                state: 2,
                txg: 1..,
                bytes_staged: 0
            })
        ) {
            #[cfg(not(fs_directories))]
            let root = self.backend.as_mut().ok_or(Error::Closed)?.root();
            #[cfg(fs_directories)]
            let root = self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .directory(parent.node);
            match root {
                Ok(root)
                    if root.valid()
                        && root.kind == Kind::Directory
                        && root.identity() == parent.node.identity() =>
                {
                    if self.root.identity() == root.identity() {
                        self.root = root;
                    }
                    for open in self.handles.iter_mut().flatten() {
                        if open.node.identity() == root.identity() {
                            open.node = root;
                        }
                    }
                    self.write_used = false;
                }
                _ => {
                    self.retire();
                    let mut progress = result.map_err(|Lost| Error::Uncertain)?;
                    progress.error = 5;
                    return Err(Error::WriteFailed(progress));
                }
            }
        } else {
            self.retire();
        }
        let completion = result.map_err(|Lost| Error::Uncertain)?;
        if completion.bytes_staged != 0 {
            return Err(Error::InvalidCompletion);
        }
        if completion.error == 0 && completion.state == 2 && completion.txg > 0 {
            #[cfg(fs_package_import)]
            {
                if creating {
                    let node = self.backend.as_mut().ok_or(Error::Closed)?.lookup(parent.node, source)?;
                    if let Err(error) = self.import_created(parent.node, source, node) {
                        self.retire(); return Err(error);
                    }
                } else if removing {
                    self.import_removed(file.ok_or(Error::InvalidMetadata)?);
                }
            }
            return Ok(completion);
        }
        if (1..=4095).contains(&completion.error) {
            if completion.state == 0 && completion.txg == 0 {
                return Err(Error::Backend(completion.error));
            }
            // The original C mutator explicitly retains COMMITTED with TXG0
            // on assignment anomalies; never erase this irreversible outcome.
            if completion.state == 1 || (completion.state == 2 && completion.txg > 0) {
                return Err(Error::WriteFailed(completion));
            }
        }
        Err(Error::InvalidCompletion)
    }
}

/// Private creation request; existing Completion and wire APIs are unchanged.
#[cfg(fs_mixed)]
#[derive(Clone, Copy)]
pub enum Creation<'a> {
    File(&'a [u8]),
    #[cfg(fs_directories)]
    Directory(&'a [u8]),
}

#[cfg(fs_mixed)]
#[derive(Clone, Copy)]
pub struct CreatedMutation {
    pub completion: Completion,
    pub created: Option<Node>,
}

/// No default mutate/lookup adapter can manufacture a created identity.
#[cfg(fs_mixed)]
pub trait CreatingBackend: Backend {
    fn create_identity(
        &mut self,
        parent: Node,
        creation: Creation<'_>,
        identity: Identity,
        utc: Utc,
    ) -> Result<CreatedMutation, Lost>;
}

#[cfg(fs_mixed)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct CreatedAcquisition {
    pub progress: Result<Completion, Lost>,
    pub entry: Result<Entry, Error>,
}

#[cfg(fs_mixed)]
impl<B: CreatingBackend, C: Clock> Owner<B, C> {
    fn created_parent(&mut self, expected: Node) -> Result<Node, Error> {
        #[cfg(not(fs_directories))]
        let current = self.backend.as_mut().ok_or(Error::Closed)?.root()?;
        #[cfg(fs_directories)]
        let current = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .directory(expected)?;
        if !current.valid()
            || current.kind != Kind::Directory
            || current.identity() != expected.identity()
        {
            return Err(Error::InvalidMetadata);
        }
        Ok(current)
    }

    /// Outer Err is pre-dispatch. After dispatch original progress survives
    /// reopen, identity revalidation and handle acquisition failure.
    pub fn create(
        &mut self,
        peer: u64,
        session: Session,
        directory: Handle,
        creation: Creation<'_>,
        rights: Rights,
    ) -> Result<CreatedAcquisition, Error> {
        let index = self.open(peer, session, directory)?;
        let parent = self.handles[index].ok_or(Error::Stale)?;
        let required = Rights(Rights::LOOKUP.0 | Rights::MUTATE_DIR.0);
        if !parent.rights.contains(required) || !parent.rights.contains(rights) {
            return Err(Error::Denied);
        }
        Rights::new(rights.0)?;
        if parent.node.kind != Kind::Directory {
            return Err(Error::NotDirectory);
        }
        #[cfg(fs_package_bytecount)]
        self.package_namespace(
            parent.node,
            &match creation {
                Creation::File(name) => Mutation::Create(name),
                Creation::Directory(name) => Mutation::MakeDirectory(name),
            },
        )?;
        #[cfg(fs_package_hash)]
        self.hash_namespace(
            parent.node,
            &match creation {
                Creation::File(name) => Mutation::Create(name),
                Creation::Directory(name) => Mutation::MakeDirectory(name),
            },
        )?;
        let identity = self.identity.ok_or(Error::Denied)?;
        let (component, kind, initial_size) = match creation {
            Creation::File(value) => (value, Kind::File, 0),
            #[cfg(fs_directories)]
            Creation::Directory(value) => (value, Kind::Directory, 2),
        };
        name(component)?;
        if kind == Kind::File && rights.contains(Rights::MUTATE_DIR) {
            return Err(Error::Denied);
        }
        if self.writes == MUTATION_LIMIT || self.write_used {
            return Err(Error::WriteLimit);
        }
        #[cfg(not(fs_directories))]
        if self.root.identity() != parent.node.identity() {
            return Err(Error::Denied);
        }
        let free = self
            .handles
            .iter()
            .position(Option::is_none)
            .ok_or(Error::Full)?;
        if self.next_serial == 0 {
            return Err(Error::Full);
        }
        self.created_parent(parent.node)?;
        let utc = self.clock.utc()?;
        if utc.seconds > i64::MAX as u64 || utc.nanoseconds >= 1_000_000_000 {
            return Err(Error::Clock);
        }
        let serial = self.issue(1)?;
        #[cfg(fs_interactive)]
        self.interactive_mutation()?;
        self.writes = self.writes.checked_add(1).ok_or(Error::WriteLimit)?;
        self.write_used = true;
        let result = self.backend.as_mut().ok_or(Error::Closed)?.create_identity(
            parent.node,
            creation,
            identity,
            utc,
        );
        let progress = result.map(|value| value.completion);
        let entry = (|| {
            let reported = result.map_err(|Lost| Error::Uncertain)?;
            let completion = reported.completion;
            if completion.bytes_staged != 0 {
                return Err(Error::InvalidCompletion);
            }
            if completion.error != 0 || completion.state != 2 || completion.txg == 0 {
                if (1..=4095).contains(&completion.error) {
                    if completion.state == 0 && completion.txg == 0 {
                        return Err(Error::Backend(completion.error));
                    }
                    if completion.state == 1 || (completion.state == 2 && completion.txg > 0) {
                        return Err(Error::WriteFailed(completion));
                    }
                }
                return Err(Error::InvalidCompletion);
            }
            let expected = reported.created.ok_or(Error::InvalidMetadata)?;
            if !expected.valid()
                || expected.kind != kind
                || expected.size != initial_size
                || expected.identity() == parent.node.identity()
            {
                return Err(Error::InvalidMetadata);
            }
            let refreshed = self.created_parent(parent.node)?;
            if self.root.identity() == refreshed.identity() {
                self.root = refreshed;
            }
            for open in self.handles.iter_mut().flatten() {
                if open.node.identity() == refreshed.identity() {
                    open.node = refreshed;
                }
            }
            let node = self
                .backend
                .as_mut()
                .ok_or(Error::Closed)?
                .lookup(refreshed, component)?;
            // Compare the retained provider identity, never a same-name replacement.
            if !node.valid()
                || node.identity() != expected.identity()
                || node.kind != expected.kind
                || node.size != expected.size
            {
                return Err(Error::InvalidMetadata);
            }
            if self.handles.iter().flatten().any(|open| {
                open.node.identity() == node.identity()
                    && (open.node.kind != node.kind || open.node.size != node.size)
            }) {
                return Err(Error::InvalidMetadata);
            }
            #[cfg(fs_package_import)]
            self.import_created(parent.node, component, node)?;
            self.handles[free] = Some(Open {
                serial,
                session: session.serial,
                node,
                rights,
            });
            Ok(self.entry(serial, node))
        })();
        if entry.is_err() {
            self.retire();
        } else {
            self.write_used = false;
        }
        Ok(CreatedAcquisition { progress, entry })
    }
}
