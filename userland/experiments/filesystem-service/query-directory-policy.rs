// SPDX-License-Identifier: BSD-2-Clause
//! Complete directory observations through the two held package-state identities.
use super::*;

pub const DIRECTORY_ENTRIES: usize = 16;

/// Validate the complete little-endian snapshot before publishing any names.
pub fn validate_directory_entries(raw: &[u8]) -> Result<(), Error> {
    if raw.len() < 8 || raw[4..8] != [0; 4] {
        return Err(Error::InvalidMetadata);
    }
    let count = u32::from_le_bytes(raw[..4].try_into().unwrap()) as usize;
    if count > DIRECTORY_ENTRIES {
        return Err(Error::InvalidMetadata);
    }
    let mut at = 8;
    let mut spans = [(0, 0); DIRECTORY_ENTRIES];
    for span in spans.iter_mut().take(count) {
        let header = raw.get(at..at + 4).ok_or(Error::InvalidMetadata)?;
        let length = u16::from_le_bytes(header[..2].try_into().unwrap()) as usize;
        if !(1..=255).contains(&length) || header[2] > 15 || header[3] != 0 {
            return Err(Error::InvalidMetadata);
        }
        at += 4;
        let name = raw.get(at..at + length).ok_or(Error::InvalidMetadata)?;
        if name == b"." || name == b".." || name.contains(&0) || name.contains(&b'/') {
            return Err(Error::InvalidMetadata);
        }
        *span = (at, length);
        at += length;
    }
    if at != raw.len() {
        return Err(Error::InvalidMetadata);
    }
    for index in 0..count {
        let (at, length) = spans[index];
        if spans[..index]
            .iter()
            .any(|(other, n)| raw[*other..*other + *n] == raw[at..at + length])
        {
            return Err(Error::InvalidMetadata);
        }
    }
    Ok(())
}

impl<B: Backend, C: Clock> Owner<B, C> {
    pub fn directory_entries(
        &mut self,
        peer: u64,
        session: Session,
        handle: Handle,
        out: &mut [u8; MAX_READ],
    ) -> Result<usize, Error> {
        out.fill(0);
        let index = self.open(peer, session, handle)?;
        let opened = self.handles[index].ok_or(Error::Stale)?;
        if !opened.rights.contains(Rights::new(3)?) {
            return Err(Error::Denied);
        }
        if opened.node.kind != Kind::Directory {
            return Err(Error::NotDirectory);
        }
        #[cfg(not(fs_package_import))]
        if !self.query_directories[4..6]
            .iter()
            .any(|held| held.is_some_and(|node| node.identity() == opened.node.identity()))
        {
            return Err(Error::Denied);
        }
        #[cfg(fs_package_import)]
        self.import_directory(opened.node)?;
        let result = self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .directory_entries(opened.node, out);
        let result = result.and_then(|length| {
            let raw = out.get(..length).ok_or(Error::InvalidMetadata)?;
            validate_directory_entries(raw)?;
            #[cfg(all(fs_development, native_rescue_select))]
            self.rescue_select_snapshot(opened.node, raw)?;
            Ok(length)
        });
        match result {
            Ok(length) => {
                out[length..].fill(0);
                Ok(length)
            }
            Err(error) => {
                out.fill(0);
                if matches!(error, Error::InvalidMetadata | Error::InvalidCompletion) {
                    self.retire();
                }
                Err(error)
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{vec, vec::Vec};

    fn snapshot(names: &[&[u8]]) -> Vec<u8> {
        let mut out = Vec::from((names.len() as u32).to_le_bytes());
        out.extend_from_slice(&[0; 4]);
        for name in names {
            out.extend_from_slice(&(name.len() as u16).to_le_bytes());
            out.extend_from_slice(&[10, 0]);
            out.extend_from_slice(name);
        }
        out
    }

    #[test]
    fn query_directory_observes_hidden_and_unknown_names() {
        assert_eq!(validate_directory_entries(&snapshot(&[])), Ok(()));
        assert_eq!(
            validate_directory_entries(&snapshot(&[b"world", b".unexpected"])),
            Ok(())
        );
        let mut out = snapshot(&[b"world"]);
        out.push(0);
        assert_eq!(
            validate_directory_entries(&out),
            Err(Error::InvalidMetadata)
        );
    }

    #[test]
    fn query_directory_rejects_truncation_duplicates_and_invalid_entries() {
        let raw = snapshot(&[b"world", b"packages"]);
        for end in 0..raw.len() {
            assert_eq!(
                validate_directory_entries(&raw[..end]),
                Err(Error::InvalidMetadata)
            );
        }
        for names in [
            vec![&b"world"[..], &b"world"[..]],
            vec![b"."],
            vec![b".."],
            vec![b"a/b"],
            vec![b"a\0b"],
            vec![b""],
        ] {
            assert_eq!(
                validate_directory_entries(&snapshot(&names)),
                Err(Error::InvalidMetadata)
            );
        }
        for (at, value) in [(0, 17), (4, 1), (10, 16), (11, 1)] {
            let mut invalid = raw.clone();
            invalid[at] = value;
            assert_eq!(
                validate_directory_entries(&invalid),
                Err(Error::InvalidMetadata)
            );
        }
    }
}
