// SPDX-License-Identifier: BSD-2-Clause
//! Two ordered seed stages and immutable package query inputs.
use super::*;

const fn size(value: &str) -> usize {
    let bytes = value.as_bytes();
    let mut result = 0;
    let mut at = 0;
    while at < bytes.len() {
        assert!(bytes[at] >= b'0' && bytes[at] <= b'9');
        result = result * 10 + (bytes[at] - b'0') as usize;
        at += 1;
    }
    assert!(result <= 272 * 1024);
    result
}

/// Parent directory index, component. The ordering is the public input manifest.
pub const QUERY_FILES: [(usize, &[u8]); 10] = [
    (2, b"awk"),
    (0, b".pkg-mgr-root"),
    (4, b"world"),
    (5, b"bytecount.tsv"),
    (2, b"toybox"),
    (3, b"state.sh"),
    (3, b"check-root.sh"),
    (3, b"verify-metadata.sh"),
    (3, b"state-schema.awk"),
    (3, b"state-views.awk"),
];
pub const QUERY_BYTES: [usize; 10] = [
    size(env!("AETHER_PACKAGE_QUERY_AWK_BYTES")),
    19,
    0,
    1208,
    size(env!("AETHER_PACKAGE_QUERY_TOYBOX_BYTES")),
    9717,
    4422,
    41089,
    3101,
    1757,
];
const SECOND: bool = cfg!(fs_package_query_second);
const FIRST_FILE: usize = if SECOND { 4 } else { 0 };
const END_FILE: usize = if SECOND { 10 } else { 4 };
const CREATE_COUNT: usize = if SECOND { 6 } else { 10 };
const fn effects() -> usize {
    let mut count = CREATE_COUNT;
    let mut index = FIRST_FILE;
    while index < END_FILE {
        count += QUERY_BYTES[index].div_ceil(MAX_READ);
        index += 1;
    }
    count
}
pub const HASH_SEED_MUTATIONS: usize = effects();
const _: () = {
    assert!(QUERY_BYTES[0] > 0 && QUERY_BYTES[4] > 0);
    assert!(HASH_SEED_MUTATIONS <= 80);
};

impl<B: Backend, C: Clock> Owner<B, C> {
    fn query_directory_is(&self, index: usize, node: Node) -> bool {
        self.query_directories[index].is_some_and(|held| held.identity() == node.identity())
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
            || self.writes != usize::from(!cfg!(fs_package_hash_cold) && !SECOND)
        {
            return Err(Error::Denied);
        }
        self.query_directories[0] = Some(node);
        Ok(())
    }

    fn query_child_directory(&self, parent: Node, name: &[u8]) -> Option<usize> {
        if parent.identity() == self.root.identity() {
            return match name {
                b"pkg" => Some(0),
                b"pm" => Some(1),
                _ => None,
            };
        }
        for (up, component, index) in [
            (1, &b"bin"[..], 2),
            (1, &b"mk"[..], 3),
            (0, &b"state"[..], 4),
            (4, &b"packages"[..], 5),
        ] {
            if self.query_directory_is(up, parent) && name == component {
                return Some(index);
            }
        }
        None
    }

    pub(super) fn hash_lookup(&self, parent: Node, name: &[u8]) -> Result<(), Error> {
        if self.query_child_directory(parent, name).is_some()
            || self.query_directory_is(0, parent) && name == b".replacement"
            || QUERY_FILES.iter().any(|(directory, leaf)| {
                self.query_directory_is(*directory, parent) && name == *leaf
            })
            // Readers must observe actual unexpected state entries. These
            // directory holds remain read-only in the cold profile.
            || [4, 5].iter().any(|index| self.query_directory_is(*index, parent))
        {
            Ok(())
        } else {
            Err(Error::Denied)
        }
    }

    pub(super) fn hash_lookup_observed(
        &mut self,
        parent: Node,
        name: &[u8],
        node: Node,
    ) -> Result<(), Error> {
        if let Some(index) = self.query_child_directory(parent, name) {
            if node.kind != Kind::Directory
                || node.identity() == self.root.identity()
                || self
                    .query_directories
                    .iter()
                    .enumerate()
                    .any(|(other, held)| {
                        other != index && held.is_some_and(|n| n.identity() == node.identity())
                    })
            {
                return Err(Error::InvalidMetadata);
            }
            if let Some(held) = self.query_directories[index] {
                if held.identity() != node.identity() {
                    return Err(Error::Stale);
                }
            } else if index != 0 {
                self.query_directories[index] = Some(node);
            }
        }
        Ok(())
    }

    pub(super) fn hash_namespace(&self, parent: Node, op: &Mutation<'_>) -> Result<(), Error> {
        if cfg!(fs_package_hash_cold)
            || self
                .identity
                .is_none_or(|id| id.credentials() != (1000, 1000))
        {
            return Err(Error::Denied);
        }
        let permitted = if !SECOND && self.writes < 6 {
            let (directory, name) = match self.writes {
                0 => (None, &b"pkg"[..]),
                1 => (None, &b"pm"[..]),
                2 => (Some(1), &b"bin"[..]),
                3 => (Some(1), &b"mk"[..]),
                4 => (Some(0), &b"state"[..]),
                _ => (Some(4), &b"packages"[..]),
            };
            matches!(op, Mutation::MakeDirectory(leaf) if *leaf == name)
                && directory.map_or(parent.identity() == self.root.identity(), |i| {
                    self.query_directory_is(i, parent)
                })
        } else {
            let offset = if SECOND {
                self.writes
            } else {
                self.writes.saturating_sub(6)
            };
            let file = FIRST_FILE + offset;
            file < END_FILE
                && matches!(op, Mutation::Create(name)
                    if *name == QUERY_FILES[file].1
                    && self.query_directory_is(QUERY_FILES[file].0, parent))
        };
        permitted.then_some(()).ok_or(Error::Denied)
    }

    pub(super) fn hash_write(
        &mut self,
        file: Node,
        offset: u64,
        bytes: &[u8],
    ) -> Result<(), Error> {
        if cfg!(fs_package_hash_cold) {
            return Err(Error::Denied);
        }
        let mut first = CREATE_COUNT;
        let mut selected = None;
        for (index, length) in QUERY_BYTES.iter().enumerate().take(END_FILE).skip(FIRST_FILE) {
            let end = first + length.div_ceil(MAX_READ);
            if (first..end).contains(&self.writes) {
                selected = Some((index, first));
                break;
            }
            first = end;
        }
        let (index, first) = selected.ok_or(Error::Denied)?;
        let expected = (self.writes - first) * MAX_READ;
        if offset != expected as u64
            || file.size != offset
            || bytes.len() != (QUERY_BYTES[index] - expected).min(MAX_READ)
        {
            return Err(Error::Denied);
        }
        let (directory, name) = QUERY_FILES[index];
        let held = self.query_directories[directory].ok_or(Error::Denied)?;
        let backend = self.backend.as_mut().ok_or(Error::Closed)?;
        let parent = backend.directory(held)?;
        if parent.identity() != held.identity() || parent.kind != Kind::Directory {
            return Err(Error::InvalidMetadata);
        }
        let named = backend.lookup(parent, name)?;
        if named.identity() != file.identity()
            || named.kind != Kind::File
            || named.size != file.size
        {
            return Err(Error::Denied);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    struct Storage;
    impl Backend for Storage {
        fn root(&mut self) -> Result<Node, Error> {
            Ok(Node::new(1, 1, 2, Kind::Directory))
        }
        fn lookup(&mut self, _: Node, _: &[u8]) -> Result<Node, Error> {
            Err(Error::Backend(2))
        }
        fn read(&mut self, _: Node, _: u64, _: &mut [u8]) -> Result<usize, Error> {
            panic!("unexpected read")
        }
        fn write(&mut self, _: Node, _: u64, _: &[u8], _: Utc) -> Result<Completion, Lost> {
            panic!("unexpected write")
        }
        fn mutate(&mut self, _: Node, _: Namespace<'_>, _: Utc) -> Result<Completion, Lost> {
            panic!("unexpected mutation")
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
    fn owner() -> Owner<Storage, Time> {
        let mut owner = Owner::new(Storage, Time, 1)
            .unwrap()
            .with_namespace_identity(Identity::new(1000, 1000).unwrap());
        for index in 0..6 {
            owner.query_directories[index] =
                Some(Node::new(index as u64 + 10, 1, 2, Kind::Directory));
        }
        owner
    }
    #[test]
    fn query_namespace_requires_exact_order_and_parent_before_any_backend_effect() {
        let mut owner = owner();
        for phase in 0..CREATE_COUNT {
            owner.writes = phase;
            let (parent, operation) = if !SECOND && phase < 6 {
                let (parent, name) = [
                    (owner.root, &b"pkg"[..]),
                    (owner.root, b"pm"),
                    (owner.query_directories[1].unwrap(), b"bin"),
                    (owner.query_directories[1].unwrap(), b"mk"),
                    (owner.query_directories[0].unwrap(), b"state"),
                    (owner.query_directories[4].unwrap(), b"packages"),
                ][phase];
                (parent, Mutation::MakeDirectory(name))
            } else {
                let index = FIRST_FILE + phase - if SECOND { 0 } else { 6 };
                (
                    owner.query_directories[QUERY_FILES[index].0].unwrap(),
                    Mutation::Create(QUERY_FILES[index].1),
                )
            };
            assert_eq!(
                owner.hash_namespace(parent, &operation),
                if cfg!(fs_package_hash_cold) {
                    Err(Error::Denied)
                } else {
                    Ok(())
                }
            );
            assert_eq!(
                owner.hash_namespace(Node::new(999, 1, 2, Kind::Directory), &operation),
                Err(Error::Denied)
            );
            assert_eq!(
                owner.hash_namespace(parent, &Mutation::Create(b"other")),
                Err(Error::Denied)
            );
            assert_eq!(
                owner.hash_namespace(parent, &Mutation::Remove(b"world")),
                Err(Error::Denied)
            );
        }
        owner.writes = CREATE_COUNT;
        assert_eq!(
            owner.hash_namespace(owner.root, &Mutation::Create(b"awk")),
            Err(Error::Denied)
        );
    }
    #[test]
    fn query_state_observation_keeps_unknown_entries_and_exact_directory_generations() {
        let mut owner = owner();
        let package = owner.query_directories[0].unwrap();
        let state = owner.query_directories[4].unwrap();
        assert_eq!(owner.hash_lookup(package, b".replacement"), Ok(()));
        assert_eq!(owner.hash_lookup(state, b".unexpected"), Ok(()));
        assert_eq!(owner.hash_lookup(package, b"unrelated"), Err(Error::Denied));
        assert_eq!(
            owner.hash_lookup_observed(package, b"state", Node::new(14, 2, 2, Kind::Directory)),
            Err(Error::Stale)
        );
        assert_eq!(
            owner.hash_lookup_observed(package, b"state", Node::new(14, 1, 0, Kind::File)),
            Err(Error::InvalidMetadata)
        );
    }
}
