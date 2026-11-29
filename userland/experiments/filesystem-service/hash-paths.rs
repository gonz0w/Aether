// SPDX-License-Identifier: BSD-2-Clause
//! Fixed exposed namespace. Each directory ID denotes its actual retained handle.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
#[repr(u8)]
pub enum Node {
    Root,
    Pkg,
    Mk,
    Bin,
    Script,
    Dirname,
    Sha256,
    Input,
}
impl Node {
    pub fn directory(self) -> bool {
        (self as u8) < 4
    }
    pub fn path(self) -> &'static [u8] {
        match self {
            Self::Root => b"/",
            Self::Pkg => b"/pkg",
            Self::Mk => b"/pkg/mk",
            Self::Bin => b"/pkg/bin",
            Self::Script => b"/pkg/mk/verify-metadata.sh",
            Self::Dirname => b"/pkg/bin/dirname",
            Self::Sha256 => b"/pkg/bin/sha256sum",
            Self::Input => b"/pkg/input",
        }
    }
    pub fn parent(self) -> Self {
        match self {
            Self::Root | Self::Pkg => Self::Root,
            Self::Mk | Self::Bin | Self::Input => Self::Pkg,
            Self::Script => Self::Mk,
            Self::Dirname | Self::Sha256 => Self::Bin,
        }
    }
    pub fn asset(self) -> Option<usize> {
        match self {
            Self::Script => Some(1),
            Self::Dirname => Some(2),
            Self::Sha256 => Some(3),
            Self::Input => Some(4),
            _ => None,
        }
    }
}
pub fn resolve(cwd: Node, path: &[u8]) -> Result<Node, i64> {
    if !cwd.directory() || path.is_empty() {
        return Err(-2);
    }
    if path.len() > 255 || path.contains(&0) {
        return Err(-22);
    }
    let mut node = if path[0] == b'/' { Node::Root } else { cwd };
    for name in path.split(|b| *b == b'/').filter(|p| !p.is_empty()) {
        if !node.directory() {
            return Err(-20);
        }
        node = match name {
            b"." => node,
            b".." => node.parent(),
            _ => match (node, name) {
                (Node::Root, b"pkg") => Node::Pkg,
                (Node::Pkg, b"mk") => Node::Mk,
                (Node::Pkg, b"bin") => Node::Bin,
                (Node::Pkg, b"input") => Node::Input,
                (Node::Mk, b"verify-metadata.sh") => Node::Script,
                (Node::Bin, b"dirname") => Node::Dirname,
                (Node::Bin, b"sha256sum") => Node::Sha256,
                _ => return Err(-2),
            },
        };
    }
    if path.last() == Some(&b'/') && !node.directory() {
        return Err(-20);
    }
    Ok(node)
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn consumed_dot_parent_paths_preserve_physical_directory_identity() {
        assert_eq!(
            resolve(Node::Pkg, b"mk/verify-metadata.sh"),
            Ok(Node::Script)
        );
        assert_eq!(resolve(Node::Pkg, b"/pkg/mk/.."), Ok(Node::Pkg));
        assert_eq!(resolve(Node::Mk, b"../bin/dirname"), Ok(Node::Dirname));
        assert_eq!(resolve(Node::Bin, b"../../.."), Ok(Node::Root));
        assert_eq!(resolve(Node::Root, b"/pkg/input/.."), Err(-20));
        assert_eq!(resolve(Node::Pkg, b"/etc/zshenv"), Err(-2));
        assert_eq!(resolve(Node::Pkg, b"/pkg/bin/other"), Err(-2));
        assert_eq!(resolve(Node::Pkg, b"input/"), Err(-20));
        assert_eq!(resolve(Node::Pkg, b"input\0other"), Err(-22));
    }
}
