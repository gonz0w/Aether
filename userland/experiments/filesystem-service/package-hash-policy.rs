// SPDX-License-Identifier: BSD-2-Clause
//! One fixed hash-leaf seed plan; cold admits no namespace/data mutation.
use super::*;
const fn size(bytes: &[u8]) -> usize {
    let mut value = 0;
    let mut at = 0;
    while at < bytes.len() {
        assert!(bytes[at] >= b'0' && bytes[at] <= b'9');
        value = value * 10 + (bytes[at] - b'0') as usize;
        at += 1;
    }
    assert!(
        value > 0
            && value
                <= if cfg!(fs_package_mawk) {
                    272 * 1024
                } else {
                    96 * 1024
                }
    );
    value
}
#[cfg(not(fs_package_mawk))]
pub const HASH_SCRIPT_BYTES: usize = 41089;
#[cfg(not(fs_package_mawk))]
pub const HASH_DIRNAME_BYTES: usize = size(env!("AETHER_PACKAGE_HASH_DIRNAME_BYTES").as_bytes());
#[cfg(not(fs_package_mawk))]
pub const HASH_SHA256SUM_BYTES: usize =
    size(env!("AETHER_PACKAGE_HASH_SHA256SUM_BYTES").as_bytes());
#[cfg(not(fs_package_mawk))]
pub const HASH_SEED_MUTATIONS: usize = 7
    + HASH_SCRIPT_BYTES.div_ceil(MAX_READ)
    + HASH_DIRNAME_BYTES.div_ceil(MAX_READ)
    + HASH_SHA256SUM_BYTES.div_ceil(MAX_READ)
    + 1;
#[cfg(not(fs_package_mawk))]
const _: () = assert!(HASH_SEED_MUTATIONS <= 67);
#[cfg(fs_package_mawk)]
pub const MAWK_NAMES: [&[u8]; 6] = [
    b"check.sh",
    b"awk",
    b"state-schema.awk",
    b"state-views.awk",
    b"package.tsv",
    b"database",
];
#[cfg(fs_package_mawk)]
pub const MAWK_BYTES: [usize; 6] = [
    size(env!("AETHER_PACKAGE_MAWK_DRIVER_BYTES").as_bytes()),
    size(env!("AETHER_PACKAGE_MAWK_TOOL_BYTES").as_bytes()),
    size(env!("AETHER_PACKAGE_MAWK_SCHEMA_BYTES").as_bytes()),
    size(env!("AETHER_PACKAGE_MAWK_VIEW_BYTES").as_bytes()),
    size(env!("AETHER_PACKAGE_MAWK_RECORD_BYTES").as_bytes()),
    size(env!("AETHER_PACKAGE_MAWK_DATABASE_BYTES").as_bytes()),
];
#[cfg(fs_package_mawk)]
pub const HASH_SEED_MUTATIONS: usize = 7
    + MAWK_BYTES[0].div_ceil(MAX_READ)
    + MAWK_BYTES[1].div_ceil(MAX_READ)
    + MAWK_BYTES[2].div_ceil(MAX_READ)
    + MAWK_BYTES[3].div_ceil(MAX_READ)
    + MAWK_BYTES[4].div_ceil(MAX_READ)
    + MAWK_BYTES[5].div_ceil(MAX_READ);
#[cfg(fs_package_mawk)]
const _: () = {
    assert!(MAWK_BYTES[0] <= 512 && MAWK_BYTES[1] <= 272 * 1024);
    assert!(MAWK_BYTES[2] == 3101 && MAWK_BYTES[3] == 1757);
    assert!(MAWK_BYTES[4] <= 4096 && MAWK_BYTES[5] <= 4096);
    assert!(
        192 + MAWK_BYTES[0]
            + MAWK_BYTES[1]
            + MAWK_BYTES[2]
            + MAWK_BYTES[3]
            + MAWK_BYTES[4]
            + MAWK_BYTES[5]
            <= 72 * 4096
    );
    assert!(HASH_SEED_MUTATIONS <= 80);
};
impl<B: Backend, C: Clock> Owner<B, C> {
    /// Bootstrap binds actual non-root /pkg once; labels never mint authority.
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
        if self.hash_directories[0].is_some()
            || self.writes != usize::from(!cfg!(fs_package_hash_cold))
        {
            return Err(Error::Denied);
        }
        self.hash_directories[0] = Some(node);
        Ok(())
    }
    fn hash_directory_is(&self, index: usize, node: Node) -> bool {
        self.hash_directories[index].is_some_and(|expected| expected.identity() == node.identity())
    }
    fn hash_file_or_directory(&self, parent: Node, name: &[u8]) -> bool {
        #[cfg(not(fs_package_mawk))]
        {
            self.hash_directory_is(0, parent) && matches!(name, b"mk" | b"bin" | b"input")
                || self.hash_directory_is(1, parent) && name == b"verify-metadata.sh"
                || self.hash_directory_is(2, parent) && matches!(name, b"dirname" | b"sha256sum")
        }
        #[cfg(fs_package_mawk)]
        {
            self.hash_directory_is(0, parent) && MAWK_NAMES.contains(&name)
        }
    }
    pub(super) fn hash_lookup(&self, parent: Node, name: &[u8]) -> Result<(), Error> {
        if parent.identity() == self.root.identity() && name == b"pkg"
            || self.hash_file_or_directory(parent, name)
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
        let directory = if parent.identity() == self.root.identity() && name == b"pkg" {
            Some(0)
        } else if !cfg!(fs_package_mawk) && self.hash_directory_is(0, parent) && name == b"mk" {
            Some(1)
        } else if !cfg!(fs_package_mawk) && self.hash_directory_is(0, parent) && name == b"bin" {
            Some(2)
        } else {
            None
        };
        if let Some(index) = directory {
            if node.kind != Kind::Directory
                || node.identity() == self.root.identity()
                || self
                    .hash_directories
                    .iter()
                    .enumerate()
                    .any(|(other, value)| {
                        other != index && value.is_some_and(|n| n.identity() == node.identity())
                    })
            {
                return Err(Error::InvalidMetadata);
            }
            if let Some(old) = self.hash_directories[index] {
                if old.identity() != node.identity() {
                    return Err(Error::Stale);
                }
            } else if index != 0 {
                self.hash_directories[index] = Some(node);
            }
        } else if node.kind != Kind::File {
            return Err(Error::InvalidMetadata);
        }
        Ok(())
    }
    pub(super) fn hash_namespace(&self, parent: Node, op: &Mutation<'_>) -> Result<(), Error> {
        if cfg!(fs_package_hash_cold)
            || self
                .identity
                .as_ref()
                .is_none_or(|id| id.credentials() != (1000, 1000))
        {
            return Err(Error::Denied);
        }
        #[cfg(not(fs_package_mawk))]
        let permitted = match (self.writes, op) {
            (0, Mutation::MakeDirectory(b"pkg")) => {
                self.hash_directories[0].is_none() && parent.identity() == self.root.identity()
            }
            (1, Mutation::MakeDirectory(b"mk")) | (2, Mutation::MakeDirectory(b"bin")) => {
                self.hash_directory_is(0, parent)
            }
            (3, Mutation::Create(b"verify-metadata.sh")) => self.hash_directory_is(1, parent),
            (4, Mutation::Create(b"dirname")) | (5, Mutation::Create(b"sha256sum")) => {
                self.hash_directory_is(2, parent)
            }
            (6, Mutation::Create(b"input")) => self.hash_directory_is(0, parent),
            _ => false,
        };
        #[cfg(fs_package_mawk)]
        let permitted = match (self.writes, op) {
            (0, Mutation::MakeDirectory(b"pkg")) => {
                self.hash_directories[0].is_none() && parent.identity() == self.root.identity()
            }
            (phase @ 1..=6, Mutation::Create(name)) => {
                self.hash_directory_is(0, parent) && *name == MAWK_NAMES[phase - 1]
            }
            _ => false,
        };
        if permitted {
            Ok(())
        } else {
            Err(Error::Denied)
        }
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
        #[cfg(not(fs_package_mawk))]
        let (directory, name, total, first) = {
            let script_end = 7 + HASH_SCRIPT_BYTES.div_ceil(MAX_READ);
            let dirname_end = script_end + HASH_DIRNAME_BYTES.div_ceil(MAX_READ);
            let sha_end = dirname_end + HASH_SHA256SUM_BYTES.div_ceil(MAX_READ);
            let selected = if (7..script_end).contains(&self.writes) {
                (1, &b"verify-metadata.sh"[..], HASH_SCRIPT_BYTES, 7)
            } else if (script_end..dirname_end).contains(&self.writes) {
                (2, &b"dirname"[..], HASH_DIRNAME_BYTES, script_end)
            } else if (dirname_end..sha_end).contains(&self.writes) {
                (2, &b"sha256sum"[..], HASH_SHA256SUM_BYTES, dirname_end)
            } else if self.writes == sha_end && bytes == b"abcdef" {
                (0, &b"input"[..], 6, sha_end)
            } else {
                return Err(Error::Denied);
            };
            selected
        };
        #[cfg(fs_package_mawk)]
        let (directory, name, total, first) = {
            let mut first = 7;
            let mut selected = None;
            for index in 0..6 {
                let end = first + MAWK_BYTES[index].div_ceil(MAX_READ);
                if (first..end).contains(&self.writes) {
                    selected = Some((0, MAWK_NAMES[index], MAWK_BYTES[index], first));
                    break;
                }
                first = end;
            }
            selected.ok_or(Error::Denied)?
        };
        let expected = (self.writes - first) * MAX_READ;
        if offset != expected as u64
            || file.size != offset
            || bytes.len() != (total - expected).min(MAX_READ)
        {
            return Err(Error::Denied);
        }
        let held = self.hash_directories[directory].ok_or(Error::Denied)?;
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

#[cfg(all(test, not(fs_package_mawk)))]
#[path = "package-hash-policy-tests.rs"]
mod tests;

#[cfg(all(test, fs_package_mawk))]
#[path = "package-mawk-policy-tests.rs"]
mod mawk_tests;
