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
    assert!(value > 0 && value <= 96 * 1024);
    value
}
pub const HASH_SCRIPT_BYTES: usize = 41089;
pub const HASH_DIRNAME_BYTES: usize = size(env!("AETHER_PACKAGE_HASH_DIRNAME_BYTES").as_bytes());
pub const HASH_SHA256SUM_BYTES: usize =
    size(env!("AETHER_PACKAGE_HASH_SHA256SUM_BYTES").as_bytes());
pub const HASH_SEED_MUTATIONS: usize = 7
    + HASH_SCRIPT_BYTES.div_ceil(MAX_READ)
    + HASH_DIRNAME_BYTES.div_ceil(MAX_READ)
    + HASH_SHA256SUM_BYTES.div_ceil(MAX_READ)
    + 1;
const _: () = assert!(HASH_SEED_MUTATIONS <= 67);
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
    pub(super) fn hash_lookup(&self, parent: Node, name: &[u8]) -> Result<(), Error> {
        if parent.identity() == self.root.identity() && name == b"pkg"
            || self.hash_directory_is(0, parent) && matches!(name, b"mk" | b"bin" | b"input")
            || self.hash_directory_is(1, parent) && name == b"verify-metadata.sh"
            || self.hash_directory_is(2, parent) && matches!(name, b"dirname" | b"sha256sum")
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
        } else if self.hash_directory_is(0, parent) && name == b"mk" {
            Some(1)
        } else if self.hash_directory_is(0, parent) && name == b"bin" {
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
        let script_end = 7 + HASH_SCRIPT_BYTES.div_ceil(MAX_READ);
        let dirname_end = script_end + HASH_DIRNAME_BYTES.div_ceil(MAX_READ);
        let sha_end = dirname_end + HASH_SHA256SUM_BYTES.div_ceil(MAX_READ);
        let (directory, name, total, first) = if (7..script_end).contains(&self.writes) {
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

#[cfg(test)]
#[path = "package-hash-policy-tests.rs"]
mod tests;
