// SPDX-License-Identifier: BSD-2-Clause
//! Private AF09 bootstrap. No new directory handles or path-bearing messages.
use super::*;

const MANIFEST: &[u8; 16 + VISIBLE_ROLES * 56] = include_bytes!(env!("AETHER_DESKTOP_MANIFEST"));
const ROLES: [(&[u8], &[u8]); VISIBLE_ROLES] = [
    (b"manager\0", b"usr/local/bin/fvwm3"),
    (b"module\0\0", b"usr/local/libexec/fvwm3/1.1.6/FvwmMFL"),
    (b"xserver\0", b"usr/libexec/aether/Xvfb"),
    (b"goclient", b"usr/local/bin/FvwmCommand"),
    (b"display\0", b"usr/libexec/aether/aether-display"),
    (b"terminal", b"usr/local/bin/aether-terminal"),
    #[cfg(native_desktop_network)]
    (b"netdrv\0\0", b"usr/libexec/aether/netdrv"),
    #[cfg(native_desktop_network)]
    (b"netstack", b"usr/libexec/aether/netstack"),
    #[cfg(native_desktop_network)]
    (b"netcheck", b"usr/libexec/aether/netcheck"),
];

fn resolve<B: Backend>(backend: &mut B, root: Node, path: &[u8]) -> Result<Node, Error> {
    let mut parent = root;
    let mut parts = path.split(|b| *b == b'/').peekable();
    while let Some(name) = parts.next() {
        let child = backend.lookup(parent, name)?;
        let file = parts.peek().is_none();
        if !child.valid()
            || child.object == parent.object
            || child.kind != if file { Kind::File } else { Kind::Directory }
        {
            return Err(Error::InvalidMetadata);
        }
        let meta = backend.metadata(child)?;
        if (meta.node.object, meta.node.generation) != child.identity()
            || meta.node.size != child.size
            || meta.parent != parent.object
            || meta.uid != 1000
            || meta.gid != 1000
            || meta.node.mode != if file { 0o100755 } else { 0o040700 }
            || (file && meta.links != 1)
        {
            return Err(Error::InvalidMetadata);
        }
        parent = child;
    }
    Ok(parent)
}

fn verify<B: Backend>(backend: &mut B, file: Node, pin: &[u8]) -> Result<(), Error> {
    if file.size == 0 || file.size > 5 * 1024 * 1024 || file.size.to_le_bytes() != pin[..8] {
        return Err(Error::InvalidMetadata);
    }
    if backend.visible_digest(file, file.size)? != pin[8..] {
        return Err(Error::InvalidMetadata);
    }
    Ok(())
}

fn personal_metadata<B: Backend>(backend: &mut B, node: Node, parent: u64,
    file: bool) -> Result<Metadata, Error> {
    let meta = backend.metadata(node)?;
    if !node.valid() || node.kind != if file { Kind::File } else { Kind::Directory }
        || meta.node.object != node.object || meta.node.generation != node.generation
        || meta.node.size != node.size || meta.parent != parent
        || meta.uid != 1000 || meta.gid != 1000
        || if file { !matches!(meta.node.mode, 0o100400 | 0o100600) || meta.links != 1 }
            else { meta.node.mode != 0o040700 }
    {
        return Err(Error::InvalidMetadata);
    }
    Ok(meta)
}

impl<B: Backend, C: Clock> Owner<B, C> {
    /// The service supplies its provisioned home handle, never a request token.
    /// Only fixed component lookups occur and no new handles escape this call.
    pub fn personal_read(&mut self, peer: u64, session: Session, home: Handle,
        offset: u64, out: &mut [u8; MAX_READ]) -> Result<usize, Error> {
        out.fill(0);
        let result = (|| {
            if offset != 0 { return Err(Error::Invalid); }
            let slot = self.open(peer, session, home)?;
            let held = self.handles[slot].ok_or(Error::Stale)?;
            if held.node.identity() == self.root.identity()
                || self.query_directories[0].map(Node::identity) == Some(held.node.identity())
                || !held.rights.contains(Rights::new(3)?)
            { return Err(Error::Denied); }
            let backend = self.backend.as_mut().ok_or(Error::Closed)?;
            personal_metadata(backend, held.node, self.root.object, false)?;
            let directory = match backend.lookup(held.node, b"fvwm") {
                Ok(node) => node,
                Err(Error::Backend(2)) => return Ok(0),
                Err(error) => return Err(error),
            };
            let before_directory = personal_metadata(backend, directory, held.node.object, false)?;
            let file = match backend.lookup(directory, b"config") {
                Ok(node) => node,
                Err(Error::Backend(2)) => return Ok(0),
                Err(error) => return Err(error),
            };
            let before = personal_metadata(backend, file, directory.object, true)?;
            if file.size > (MAX_READ - 1) as u64 { return Err(Error::InvalidMetadata); }
            let size = file.size as usize;
            if backend.read(file, 0, &mut out[..size + 1])? != size
                || out[..size].contains(&0)
                || personal_metadata(backend, file, directory.object, true)? != before
                || personal_metadata(backend, directory, held.node.object, false)? != before_directory
            { return Err(Error::InvalidCompletion); }
            Ok(size)
        })();
        match result {
            Ok(size) => {
                out.copy_within(..size, 1);
                out[0] = 1;
                Ok(size + 1)
            }
            Err(error) => { out.fill(0); Err(error) }
        }
    }
    /// Before delegation, bind every selected generation atomically. Neither delegated
    /// tree has a mutation path to usr. Shutdown consumes the backing view.
    pub fn verify_visible_roles(&mut self) -> Result<(), Error> {
        self.active()?;
        if self.visible.is_some()
            || self.next_serial != 1
            || &MANIFEST[..16] != if cfg!(native_desktop_network) {
                b"AEDSK005\0\0\0\0\0\0\0\0"
            } else { b"AEDSK003\0\0\0\0\0\0\0\0" }
        {
            return Err(Error::Denied);
        }
        let backend = self.backend.as_mut().ok_or(Error::Closed)?;
        let mut nodes = [self.root; VISIBLE_ROLES];
        for (i, (tag, path)) in ROLES.iter().enumerate() {
            let at = 16 + i * 56;
            let row = &MANIFEST[at..at + 56];
            if row[..8] != **tag || row[48..] != [0; 8] {
                return Err(Error::InvalidMetadata);
            }
            let node = resolve(backend, self.root, path)?;
            if nodes[..i].iter().any(|n| n.object == node.object) {
                return Err(Error::InvalidMetadata);
            }
            verify(backend, node, &row[8..48])?;
            nodes[i] = node;
        }
        self.visible = Some(nodes);
        Ok(())
    }

    pub fn visible_read(
        &mut self,
        peer: u64,
        session: Session,
        package: Handle,
        role: u64,
        offset: u64,
        out: &mut [u8; MAX_READ],
    ) -> Result<usize, Error> {
        out.fill(0);
        let slot = self.open(peer, session, package)?;
        let held = self.handles[slot].ok_or(Error::Stale)?;
        if self.query_directories[0].map(Node::identity) != Some(held.node.identity())
            || !held.rights.contains(Rights::READ)
            || !(1..=VISIBLE_ROLES as u64).contains(&role)
        {
            return Err(Error::Denied);
        }
        let file = self.visible.as_ref().ok_or(Error::Denied)?[role as usize - 1];
        if offset >= file.size || !offset.is_multiple_of(MAX_READ as u64) {
            return Err(Error::Invalid);
        }
        let count = (file.size - offset).min(MAX_READ as u64) as usize;
        match self
            .backend
            .as_mut()
            .ok_or(Error::Closed)?
            .read(file, offset, &mut out[..count])
        {
            Ok(n) if n == count => Ok(n),
            other => {
                out.fill(0);
                Err(other.err().unwrap_or(Error::InvalidCompletion))
            }
        }
    }
}
