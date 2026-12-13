// SPDX-License-Identifier: BSD-2-Clause
//! Closed find invocation and checked callback shape for the bytecount import.

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) enum Scan {
    Stage,
    Manifest,
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Find<'a> {
    scan: Scan,
    stage: &'a [u8],
    rows: &'a [u8],
    failure: &'a [u8],
}

fn component(value: &[u8]) -> bool {
    value.len() == 6 && value.iter().all(u8::is_ascii_alphanumeric)
}

fn stage_path(path: &[u8]) -> bool {
    path == b"/pkg/stage/bytecount"
        || path
            .strip_prefix(b"/pkg/.binary-work.")
            .and_then(|p| p.strip_suffix(b"/candidate/stage/bytecount"))
            .is_some_and(component)
}

fn scratch_name(path: &[u8]) -> Option<(&[u8], &[u8])> {
    let suffix = path.strip_prefix(b"/tmp/pkg-mgr-state.")?;
    let split = suffix.iter().position(|c| *c == b'/')?;
    if !component(&suffix[..split]) {
        return None;
    }
    Some((&suffix[..split], &suffix[split + 1..]))
}

impl<'a> Find<'a> {
    /// The caller must bind the returned paths to the actual held stage and
    /// invocation-owned outputs before attaching this invocation to a process.
    pub(crate) fn parse(args: &[&'a [u8]]) -> Option<Self> {
        if !matches!(args.first(), Some(&b"find") | Some(&b"/pm/bin/find")) {
            return None;
        }
        match &args[1..] {
            [
                stage,
                b"-exec",
                b"sh",
                b"/pm/mk/state.sh",
                b"_scan",
                target,
                failure,
                b"{}",
                b"+",
            ] if stage == target
                && stage_path(stage)
                && scratch_name(failure).is_some_and(|(_, name)| name == b"scan-failure") =>
            {
                Some(Self {
                    scan: Scan::Stage,
                    stage,
                    rows: b"",
                    failure,
                })
            }
            [
                stage,
                b"-type",
                b"f",
                b"-exec",
                b"sh",
                b"/pm/mk/verify-metadata.sh",
                b"_manifest-rows",
                target,
                rows,
                failure,
                b"{}",
                b"+",
            ] if stage == target && stage_path(stage) => {
                let (rows_dir, rows_name) = scratch_name(rows)?;
                let (failure_dir, failure_name) = scratch_name(failure)?;
                let prefix = b".actual.manifest.tmp.";
                let rows_token = rows_name.strip_prefix(prefix)?.strip_suffix(b".rows")?;
                let failure_token = failure_name
                    .strip_prefix(prefix)?
                    .strip_suffix(b".failure")?;
                if rows_dir != failure_dir || rows_token != failure_token || !component(rows_token)
                {
                    return None;
                }
                Some(Self {
                    scan: Scan::Manifest,
                    stage,
                    rows,
                    failure,
                })
            }
            _ => None,
        }
    }

    pub(crate) fn paths(self) -> (&'a [u8], Option<&'a [u8]>, &'a [u8]) {
        (
            self.stage,
            (self.scan == Scan::Manifest).then_some(self.rows),
            self.failure,
        )
    }

    /// Validate the batched tail against the stage enumeration authenticated
    /// by the filesystem Owner. Reject duplicate or substituted entries.
    #[cfg(test)]
    pub(crate) fn callback(
        self,
        args: &[&[u8]],
        mut enumerated: impl FnMut(&[u8], bool) -> bool,
    ) -> bool {
        if !matches!(args.first(), Some(&b"sh") | Some(&b"/pm/bin/sh")) {
            return false;
        }
        let entries = match (&args[1..], self.scan) {
            ([b"/pm/mk/state.sh", b"_scan", stage, failure, entries @ ..], Scan::Stage)
                if *stage == self.stage && *failure == self.failure =>
            {
                entries
            }
            (
                [
                    b"/pm/mk/verify-metadata.sh",
                    b"_manifest-rows",
                    stage,
                    rows,
                    failure,
                    entries @ ..,
                ],
                Scan::Manifest,
            ) if *stage == self.stage && *rows == self.rows && *failure == self.failure => entries,
            _ => return false,
        };
        !entries.is_empty()
            && entries.iter().enumerate().all(|(n, path)| {
                let below_stage = path
                    .strip_prefix(self.stage)
                    .is_some_and(|suffix| suffix.starts_with(b"/"));
                (below_stage || (self.scan == Scan::Stage && *path == self.stage))
                    && !entries[..n].contains(path)
                    && enumerated(path, self.scan == Scan::Manifest)
            })
    }
}

/// Stable observed IDs and one held-parent failure destination for a checked find.
#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub(crate) struct Grant {
    pub(crate) stage: u8,
    pub(crate) rows: Option<u8>,
    pub(crate) failure: Option<u8>,
    failure_parent: u8,
    token: [u8; 6],
    scan: Scan,
}
impl Grant {
    pub(crate) fn bind(
        args: &[&[u8]],
        mut resolve: impl FnMut(&[u8]) -> Option<u8>,
    ) -> Option<Self> {
        let find = Find::parse(args)?;
        let (stage, rows, failure) = find.paths();
        let split = failure.iter().rposition(|c| *c == b'/')?;
        let parent = resolve(&failure[..split])?;
        let observed = resolve(failure);
        let mut token = [0; 6];
        if find.scan == Scan::Stage {
            observed?;
        } else {
            let name = &failure[split + 1..];
            token.copy_from_slice(
                name.strip_prefix(b".actual.manifest.tmp.")?
                    .strip_suffix(b".failure")?,
            );
        }
        Some(Self {
            stage: resolve(stage)?,
            rows: match rows {
                Some(path) => Some(resolve(path)?),
                None => None,
            },
            failure: observed,
            failure_parent: parent,
            token,
            scan: find.scan,
        })
    }
    pub(crate) fn context_node(self, id: u8) -> bool {
        id == self.stage
            || self.rows == Some(id)
            || self.failure == Some(id)
            || id == self.failure_parent
    }
    #[cfg(test)]
    pub(crate) fn failure_parent(self) -> u8 {
        self.failure_parent
    }
    fn leaf_matches(self, name: &[u8]) -> bool {
        if self.scan == Scan::Stage {
            return name == b"scan-failure";
        }
        name.strip_prefix(b".actual.manifest.tmp.")
            .and_then(|s| s.strip_suffix(b".failure"))
            == Some(self.token.as_slice())
    }
    pub(crate) fn may_create(self, parent: u8, name: &[u8]) -> bool {
        self.scan == Scan::Manifest
            && self.failure.is_none()
            && parent == self.failure_parent
            && self.leaf_matches(name)
    }
    pub(crate) fn failure_matches(self, id: u8, parent: u8, name: &[u8]) -> bool {
        match self.failure {
            Some(expected) => id == expected,
            None => self.may_create(parent, name),
        }
    }
    pub(crate) fn accepts(
        self,
        args: &[&[u8]],
        mut resolve: impl FnMut(&[u8], bool) -> Option<u8>,
        mut below: impl FnMut(u8, u8) -> bool,
    ) -> bool {
        if !matches!(args.first(), Some(&b"sh") | Some(&b"/pm/bin/sh")) {
            return false;
        }
        let valid_failure = |path: &[u8], resolve: &mut dyn FnMut(&[u8], bool) -> Option<u8>| {
            if let Some(id) = self.failure {
                return resolve(path, false) == Some(id);
            }
            let Some(split) = path.iter().rposition(|c| *c == b'/') else {
                return false;
            };
            resolve(&path[..split], true) == Some(self.failure_parent)
                && self.leaf_matches(&path[split + 1..])
        };
        let entries = match (&args[1..], self.scan) {
            ([b"/pm/mk/state.sh", b"_scan", stage, failure, entries @ ..], Scan::Stage)
                if resolve(stage, true) == Some(self.stage)
                    && valid_failure(failure, &mut resolve) =>
            {
                entries
            }
            (
                [
                    b"/pm/mk/verify-metadata.sh",
                    b"_manifest-rows",
                    stage,
                    rows,
                    failure,
                    entries @ ..,
                ],
                Scan::Manifest,
            ) if resolve(stage, true) == Some(self.stage)
                && resolve(rows, false) == self.rows
                && valid_failure(failure, &mut resolve) =>
            {
                entries
            }
            _ => return false,
        };
        !entries.is_empty()
            && entries.iter().enumerate().all(|(i, entry)| {
                !entries[..i].contains(entry)
                    && resolve(entry, self.scan == Scan::Stage).is_some_and(|id| {
                        (self.scan == Scan::Stage && id == self.stage) || below(id, self.stage)
                    })
            })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn scan_requires_same_stage_output_and_enumerated_entries() {
        let stage = b"/pkg/stage/bytecount";
        let failure = b"/tmp/pkg-mgr-state.Abc012/scan-failure";
        let request: [&[u8]; 10] = [
            b"find",
            stage,
            b"-exec",
            b"sh",
            b"/pm/mk/state.sh",
            b"_scan",
            stage,
            failure,
            b"{}",
            b"+",
        ];
        let find = Find::parse(&request).unwrap();
        assert_eq!(find.paths(), (stage.as_slice(), None, failure.as_slice()));
        let file = b"/pkg/stage/bytecount/usr/local/bin/bytecount";
        let mut callback: [&[u8]; 7] = [
            b"sh",
            b"/pm/mk/state.sh",
            b"_scan",
            stage,
            failure,
            stage,
            file,
        ];
        assert!(find.callback(&callback, |path, files| !files
            && (path == stage || path == file)));
        callback[6] = b"/pkg/stage/bytecount-other/usr";
        assert!(!find.callback(&callback, |_, _| true));
        callback[6] = stage;
        assert!(!find.callback(&callback, |_, _| true));
    }

    #[test]
    fn manifest_requires_file_entries_and_paired_scratch_identity() {
        let stage = b"/pkg/.binary-work.Ab12Cd/candidate/stage/bytecount";
        let rows = b"/tmp/pkg-mgr-state.Abc012/.actual.manifest.tmp.Ab12Cd.rows";
        let failure = b"/tmp/pkg-mgr-state.Abc012/.actual.manifest.tmp.Ab12Cd.failure";
        let mut request: [&[u8]; 13] = [
            b"find",
            stage,
            b"-type",
            b"f",
            b"-exec",
            b"sh",
            b"/pm/mk/verify-metadata.sh",
            b"_manifest-rows",
            stage,
            rows,
            failure,
            b"{}",
            b"+",
        ];
        let find = Find::parse(&request).unwrap();
        assert_eq!(
            find.paths(),
            (stage.as_slice(), Some(rows.as_slice()), failure.as_slice())
        );
        request[10] = b"/tmp/pkg-mgr-state.Zbc012/.actual.manifest.tmp.Ab12Cd.failure";
        assert!(Find::parse(&request).is_none());
        let file = b"/pkg/.binary-work.Ab12Cd/candidate/stage/bytecount/usr/local/bin/bytecount";
        let callback: [&[u8]; 7] = [
            b"sh",
            b"/pm/mk/verify-metadata.sh",
            b"_manifest-rows",
            stage,
            rows,
            failure,
            file,
        ];
        assert!(find.callback(&callback, |path, files| files && path == file));
        assert!(!find.callback(&callback, |_, _| false));
    }
    #[test]
    fn manifest_grant_binds_missing_failure_to_exact_held_parent_and_leaf() {
        let stage = b"/pkg/stage/bytecount".as_slice();
        let parent = b"/tmp/pkg-mgr-state.Abc012".as_slice();
        let rows = b"/tmp/pkg-mgr-state.Abc012/.actual.manifest.tmp.Ab12Cd.rows".as_slice();
        let failure = b"/tmp/pkg-mgr-state.Abc012/.actual.manifest.tmp.Ab12Cd.failure".as_slice();
        let request: [&[u8]; 13] = [
            b"find",
            stage,
            b"-type",
            b"f",
            b"-exec",
            b"sh",
            b"/pm/mk/verify-metadata.sh",
            b"_manifest-rows",
            stage,
            rows,
            failure,
            b"{}",
            b"+",
        ];
        let resolve = |p: &[u8]| {
            if p == stage {
                Some(10)
            } else if p == rows {
                Some(20)
            } else if p == parent {
                Some(30)
            } else {
                None
            }
        };
        let grant = Grant::bind(&request, resolve).unwrap();
        assert_eq!(grant.failure, None);
        assert_eq!(grant.failure_parent(), 30);
        assert!(grant.context_node(10));
        assert!(grant.context_node(20));
        assert!(grant.context_node(30));
        assert!(!grant.context_node(40));
        let leaf = b".actual.manifest.tmp.Ab12Cd.failure";
        assert!(grant.may_create(30, leaf));
        assert!(!grant.may_create(31, leaf));
        assert!(!grant.may_create(30, b".actual.manifest.tmp.Ab12Ce.failure"));
        assert!(grant.failure_matches(41, 30, leaf));
        let file = b"/pkg/stage/bytecount/usr/local/bin/bytecount".as_slice();
        let mut callback: [&[u8]; 7] = [
            b"sh",
            b"/pm/mk/verify-metadata.sh",
            b"_manifest-rows",
            stage,
            rows,
            failure,
            file,
        ];
        assert!(grant.accepts(
            &callback,
            |p, _| if p == file { Some(40) } else { resolve(p) },
            |n, p| n == 40 && p == 10
        ));
        callback[5] = b"/tmp/pkg-mgr-state.Abc013/.actual.manifest.tmp.Ab12Cd.failure";
        assert!(!grant.accepts(
            &callback,
            |p, _| if p == file { Some(40) } else { resolve(p) },
            |_, _| true
        ));
    }
}
