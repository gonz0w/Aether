// SPDX-License-Identifier: BSD-2-Clause
//! One Owner's observed namespace. Callers validate backend results before commit.

const CAPACITY: usize = 108;
const NAME_BYTES: usize = 2048;
const ATTACHED: u8 = 1;
const DIRECTORY: u8 = 2;
const VOLATILE: u8 = 4;
const COMPLETE: u8 = 8;

// Keep the slice comparison's linkage out of the arena scan's loop so the
// linked Owner stack audit can follow a direct edge.
#[inline(never)]
fn same_name(stored: &[u8], name: &[u8]) -> bool {
    stored == name
}

#[derive(Clone, Copy, Debug, Eq, PartialEq)]
pub struct Metadata {
    pub object: u64,
    pub generation: u64,
    pub size: u32,
    pub mode: u16,
    pub directory: bool,
    pub volatile: bool,
}

#[derive(Clone, Copy)]
struct Node {
    object: u64,
    generation: u64,
    size: u32,
    name: u16,
    mode: u16,
    parent: u8,
    length: u8,
    flags: u8,
}
impl Node {
    const EMPTY: Self = Self {
        object: 0,
        generation: 0,
        size: 0,
        name: 0,
        mode: 0,
        parent: 0,
        length: 0,
        flags: 0,
    };
}

pub struct Namespace {
    nodes: [Node; CAPACITY],
    names: [u8; NAME_BYTES],
    used: u16,
    count: u8,
}
impl Namespace {
    /// Initialize the statically reserved Owner storage without an on-stack
    /// copy of both the node and name arrays.
    ///
    /// # Safety
    /// `out` is exclusive, writable storage for an uninitialized Namespace.
    pub unsafe fn initialize(out: *mut Self) {
        // SAFETY: all fields are integers and zero is a valid initial value.
        unsafe {
            out.write_bytes(0, 1);
            (*out).count = 1;
            (*out).nodes[0].flags = ATTACHED | DIRECTORY;
            (*out).nodes[0].mode = 0o700;
        }
    }

    pub const fn new() -> Self {
        let mut nodes = [Node::EMPTY; CAPACITY];
        nodes[0].flags = ATTACHED | DIRECTORY;
        nodes[0].mode = 0o700;
        Self {
            nodes,
            names: [0; NAME_BYTES],
            used: 0,
            count: 1,
        }
    }
    fn node(&self, id: u8) -> Result<&Node, i64> {
        self.nodes
            .get(usize::from(id))
            .filter(|_| id < self.count)
            .ok_or(-9)
    }
    fn directory(&self, id: u8) -> Result<&Node, i64> {
        self.node(id).and_then(|n| {
            if n.flags & DIRECTORY != 0 {
                Ok(n)
            } else {
                Err(-20)
            }
        })
    }
    pub fn observe_root(&mut self, meta: Metadata) -> Result<(), i64> {
        if !meta.directory
            || meta.volatile
            || meta.object == 0
            || meta.generation == 0
            || meta.mode & !0o777 != 0
        {
            return Err(-22);
        }
        let root = &mut self.nodes[0];
        if root.object != 0 && (root.object != meta.object || root.generation != meta.generation) {
            return Err(-9);
        }
        root.object = meta.object;
        root.generation = meta.generation;
        root.mode = meta.mode;
        root.size = meta.size;
        Ok(())
    }
    pub fn below(&self, id: u8, directory: u8) -> bool {
        let mut current = id;
        for _ in 0..CAPACITY {
            if !self.attached(current).unwrap_or(false) {
                return false;
            }
            if current == directory {
                return true;
            }
            if current == 0 {
                return false;
            }
            current = match self.parent(current) {
                Ok(parent) => parent,
                Err(_) => return false,
            };
        }
        false
    }
    pub fn update(&mut self, id: u8, size: u32, mode: u16) -> Result<(), i64> {
        self.node(id)?;
        if mode & !0o777 != 0 {
            return Err(-22);
        }
        let node = &mut self.nodes[usize::from(id)];
        node.size = size;
        node.mode = mode;
        Ok(())
    }
    pub fn attached(&self, id: u8) -> Result<bool, i64> {
        Ok(self.node(id)?.flags & ATTACHED != 0)
    }
    pub fn metadata(&self, id: u8) -> Result<Metadata, i64> {
        let n = self.node(id)?;
        Ok(Metadata {
            object: n.object,
            generation: n.generation,
            size: n.size,
            mode: n.mode,
            directory: n.flags & DIRECTORY != 0,
            volatile: n.flags & VOLATILE != 0,
        })
    }
    pub fn name(&self, id: u8) -> Result<&[u8], i64> {
        let n = self.node(id)?;
        Ok(&self.names[usize::from(n.name)..][..usize::from(n.length)])
    }
    pub fn parent(&self, id: u8) -> Result<u8, i64> {
        Ok(self.node(id)?.parent)
    }
    fn component(name: &[u8]) -> Result<(), i64> {
        if name.is_empty()
            || name.len() > 255
            || name == b"."
            || name == b".."
            || name.contains(&0)
            || name.contains(&b'/')
        {
            return Err(-22);
        }
        Ok(())
    }
    fn name_offset(&self, name: &[u8]) -> Result<(u16, bool), i64> {
        Self::component(name)?;
        let mut at = 0;
        while at < usize::from(self.used) {
            let length = self.names[at..usize::from(self.used)]
                .iter()
                .position(|b| *b == 0)
                .ok_or(-5)?;
            if same_name(&self.names[at..at + length], name) {
                return Ok((at as u16, false));
            }
            at += length + 1;
        }
        if name.len() + 1 > NAME_BYTES - at {
            return Err(-28);
        }
        Ok((self.used, true))
    }
    fn intern(&mut self, name: &[u8], offset: u16, fresh: bool) {
        if fresh {
            let at = usize::from(offset);
            self.names[at..at + name.len()].copy_from_slice(name);
            self.names[at + name.len()] = 0;
            self.used += (name.len() + 1) as u16;
        }
    }
    pub fn child(&self, parent: u8, name: &[u8]) -> Result<u8, i64> {
        self.directory(parent)?;
        if name == b"." {
            return Ok(parent);
        }
        if name == b".." {
            return self.parent(parent);
        }
        Self::component(name)?;
        (1..self.count)
            .find(|id| {
                let n = &self.nodes[usize::from(*id)];
                n.flags & ATTACHED != 0 && n.parent == parent && self.name(*id) == Ok(name)
            })
            .ok_or(-2)
    }
    pub fn resolve(&self, cwd: u8, path: &[u8]) -> Result<u8, i64> {
        if path.is_empty() {
            return Err(-2);
        }
        if path.len() > 255 || path.contains(&0) {
            return Err(-22);
        }
        let mut node = if path[0] == b'/' { 0 } else { cwd };
        for part in path.split(|b| *b == b'/').filter(|p| !p.is_empty()) {
            node = self.child(node, part)?;
        }
        if path.ends_with(b"/") {
            self.directory(node)?;
        }
        self.node(node)?;
        Ok(node)
    }
    /// Reserve sufficient ledger capacity before a backend creation is attempted.
    /// The Owner keeps exclusive namespace custody through observation commit.
    pub fn check_insert(&self, parent: u8, name: &[u8]) -> Result<(), i64> {
        if self.directory(parent)?.flags & ATTACHED == 0 {
            return Err(-2);
        }
        Self::component(name)?;
        if self.child(parent, name).is_ok() {
            return Err(-17);
        }
        if usize::from(self.count) == CAPACITY {
            return Err(-28);
        }
        self.name_offset(name)?;
        Ok(())
    }
    /// A successful backend observation supplies identity, never an open handle.
    pub fn observe(&mut self, parent: u8, name: &[u8], meta: Metadata) -> Result<u8, i64> {
        if self.directory(parent)?.flags & ATTACHED == 0 {
            return Err(-2);
        }
        Self::component(name)?;
        if meta.mode & !0o777 != 0
            || (!meta.volatile && (meta.object == 0 || meta.generation == 0))
            || (meta.volatile && (meta.object != 0 || meta.generation != 0))
        {
            return Err(-22);
        }
        if let Ok(id) = self.child(parent, name) {
            let old = self.metadata(id)?;
            if old.object != meta.object
                || old.generation != meta.generation
                || old.directory != meta.directory
                || old.volatile != meta.volatile
            {
                return Err(-9);
            }
            self.nodes[usize::from(id)].size = meta.size;
            self.nodes[usize::from(id)].mode = meta.mode;
            return Ok(id);
        }
        if usize::from(self.count) == CAPACITY {
            return Err(-28);
        }
        let (offset, fresh) = self.name_offset(name)?;
        let id = self.count;
        self.intern(name, offset, fresh);
        self.nodes[usize::from(id)] = Node {
            object: meta.object,
            generation: meta.generation,
            size: meta.size,
            name: offset,
            mode: meta.mode,
            parent,
            length: name.len() as u8,
            flags: ATTACHED
                | if meta.directory { DIRECTORY } else { 0 }
                | if meta.volatile { VOLATILE } else { 0 },
        };
        self.count += 1;
        Ok(id)
    }
    /// Preflight this before the native rename, then commit the same observed IDs.
    pub fn check_rename(&self, id: u8, destination: u8, name: &[u8]) -> Result<(), i64> {
        let n = self.node(id)?;
        if id == 0 || n.flags & ATTACHED == 0 {
            return Err(-9);
        }
        if self.directory(destination)?.flags & ATTACHED == 0 {
            return Err(-2);
        }
        Self::component(name)?;
        if let Ok(existing) = self.child(destination, name) {
            if existing == id {
                return Ok(());
            }
            return Err(-17);
        }
        let mut p = destination;
        for _ in 0..CAPACITY {
            if p == id {
                return Err(-22);
            }
            if p == 0 {
                self.name_offset(name)?;
                return Ok(());
            }
            p = self.parent(p)?;
        }
        Err(-5)
    }
    pub fn renamed(&mut self, id: u8, destination: u8, name: &[u8]) -> Result<(), i64> {
        self.check_rename(id, destination, name)?;
        let (offset, fresh) = self.name_offset(name)?;
        self.intern(name, offset, fresh);
        let node = &mut self.nodes[usize::from(id)];
        node.parent = destination;
        node.name = offset;
        node.length = name.len() as u8;
        Ok(())
    }
    pub fn check_remove(&self, id: u8) -> Result<(), i64> {
        if id == 0 || !self.attached(id)? {
            return Err(-9);
        }
        if (1..self.count).any(|child| {
            let n = &self.nodes[usize::from(child)];
            n.parent == id && n.flags & ATTACHED != 0
        }) {
            return Err(-39);
        }
        Ok(())
    }
    /// Detached nodes stay addressable by existing FDs and are never recycled.
    pub fn removed(&mut self, id: u8) -> Result<(), i64> {
        self.check_remove(id)?;
        self.nodes[usize::from(id)].flags &= !ATTACHED;
        Ok(())
    }
    pub fn links(&self, id: u8) -> Result<u64, i64> {
        let node = self.node(id)?;
        if node.flags & ATTACHED == 0 {
            return Ok(0);
        }
        if node.flags & DIRECTORY == 0 {
            return Ok(1);
        }
        Ok(2 + (1..self.count)
            .filter(|child| {
                let node = &self.nodes[usize::from(*child)];
                node.parent == id && node.flags & (ATTACHED | DIRECTORY) == ATTACHED | DIRECTORY
            })
            .count() as u64)
    }
    pub fn child_prefix(&self, parent: u8, prefix: &[u8]) -> bool {
        (1..self.count).any(|id| {
            let node = &self.nodes[usize::from(id)];
            node.flags & ATTACHED != 0
                && node.parent == parent
                && self.name(id).is_ok_and(|name| name.starts_with(prefix))
        })
    }
    pub fn snapshot_observed(&mut self, id: u8, children: &[u8]) -> Result<(), i64> {
        self.directory(id)?;
        let mut observed = 0;
        for child in 1..self.count {
            let node = &self.nodes[usize::from(child)];
            if node.parent == id && node.flags & ATTACHED != 0 {
                if !children.contains(&child) {
                    return Err(-9);
                }
                observed += 1;
            }
        }
        if observed != children.len() {
            return Err(-5);
        }
        self.snapshot_complete(id)
    }
    /// Call only after validating the complete backend directory snapshot.
    pub fn snapshot_complete(&mut self, id: u8) -> Result<(), i64> {
        self.directory(id)?;
        self.nodes[usize::from(id)].flags |= COMPLETE;
        Ok(())
    }
    pub fn has_complete_snapshot(&self, id: u8) -> Result<bool, i64> {
        Ok(self.directory(id)?.flags & COMPLETE != 0)
    }
    pub fn path(&self, id: u8, out: &mut [u8]) -> Result<usize, i64> {
        let mut reverse = [0u8; 256];
        let mut at = reverse.len();
        let mut node = id;
        for _ in 0..CAPACITY {
            if !self.attached(node)? {
                return Err(-2);
            }
            if node == 0 {
                if at == reverse.len() {
                    at -= 1;
                    reverse[at] = b'/';
                }
                let len = reverse.len() - at;
                if out.len() <= len {
                    return Err(-34);
                }
                out[..len].copy_from_slice(&reverse[at..]);
                out[len] = 0;
                return Ok(len + 1);
            }
            let name = self.name(node)?;
            if at < name.len() + 1 {
                return Err(-36);
            }
            at -= name.len();
            reverse[at..at + name.len()].copy_from_slice(name);
            at -= 1;
            reverse[at] = b'/';
            node = self.parent(node)?;
        }
        Err(-5)
    }
    pub fn getdents(&self, dir: u8, offset: u64, out: &mut [u8]) -> Result<(usize, u64), i64> {
        if self.directory(dir)?.flags & COMPLETE == 0 {
            return Err(-11);
        }
        let mut index = usize::try_from(offset).map_err(|_| -22)?;
        if index > usize::from(self.count) + 2 {
            return Err(-22);
        }
        let mut at = 0;
        while index < usize::from(self.count) + 2 {
            let entry = match index {
                0 => Some((b".".as_slice(), dir)),
                1 => Some((b"..".as_slice(), self.parent(dir)?)),
                i => {
                    let id = (i - 2) as u8;
                    let n = self.node(id)?;
                    (id != 0 && n.parent == dir && n.flags & ATTACHED != 0)
                        .then(|| (self.name(id).unwrap(), id))
                }
            };
            if let Some((name, id)) = entry {
                let length = (20 + name.len()).next_multiple_of(8);
                if length > out.len() - at {
                    if at == 0 {
                        return Err(-22);
                    }
                    break;
                }
                let record = &mut out[at..at + length];
                record.fill(0);
                record[..8].copy_from_slice(&(u64::from(id) + 1).to_le_bytes());
                record[8..16].copy_from_slice(&((index + 1) as u64).to_le_bytes());
                record[16..18].copy_from_slice(&(length as u16).to_le_bytes());
                record[18] = if self.metadata(id)?.directory { 4 } else { 8 };
                record[19..19 + name.len()].copy_from_slice(name);
                at += length;
            }
            index += 1;
        }
        Ok((at, index as u64))
    }
}

#[cfg(test)]
mod tests {
    extern crate std;
    use self::std::format;
    use super::*;
    fn meta(object: u64, directory: bool) -> Metadata {
        Metadata {
            object,
            generation: 1,
            size: 0,
            mode: if directory { 0o700 } else { 0o600 },
            directory,
            volatile: false,
        }
    }
    #[test]
    fn observed_identity_and_detached_descriptors_never_alias() {
        let mut ns = Namespace::new();
        let home = ns.observe(0, b"pkg", meta(10, true)).unwrap();
        let file = ns.observe(home, b"note", meta(11, false)).unwrap();
        assert_eq!(ns.observe(home, b"note", meta(12, false)), Err(-9));
        assert_eq!(ns.resolve(home, b"../pkg/./note"), Ok(file));
        ns.removed(file).unwrap();
        assert_eq!(ns.resolve(0, b"/pkg/note"), Err(-2));
        assert_eq!(ns.metadata(file).unwrap().object, 11);
        let new = ns.observe(home, b"note", meta(12, false)).unwrap();
        assert_ne!(new, file);
        assert_eq!(ns.path(file, &mut [0; 256]), Err(-2));
        assert_eq!(ns.resolve(new, b"child"), Err(-20));
    }
    #[test]
    fn checked_moves_keep_paths_and_reject_cycles_or_occupied_names() {
        let mut ns = Namespace::new();
        let source = ns.observe(0, b"candidate", meta(1, true)).unwrap();
        let stage = ns.observe(0, b"stage", meta(2, true)).unwrap();
        let package = ns.observe(source, b"bytecount", meta(3, true)).unwrap();
        let child = ns.observe(package, b"bin", meta(4, true)).unwrap();
        assert_eq!(ns.check_rename(package, child, b"loop"), Err(-22));
        assert_eq!(ns.check_rename(package, 0, b"stage"), Err(-17));
        ns.renamed(package, stage, b"bytecount").unwrap();
        assert_eq!(ns.resolve(0, b"/stage/bytecount/bin/.."), Ok(package));
        assert_eq!(ns.resolve(source, b"bytecount"), Err(-2));
        let mut path = [0; 256];
        let len = ns.path(child, &mut path).unwrap();
        assert_eq!(&path[..len], b"/stage/bytecount/bin\0");
        assert_eq!(ns.removed(package), Err(-39));
    }
    #[test]
    fn checked_listing_is_complete_and_preserves_cursor_and_name_bound() {
        let mut ns = Namespace::new();
        let dir = ns.observe(0, b"packages", meta(1, true)).unwrap();
        let id = ns.observe(dir, b".hidden", meta(2, false)).unwrap();
        assert_eq!(ns.getdents(dir, 0, &mut [0; 256]), Err(-11));
        ns.snapshot_complete(dir).unwrap();
        let mut out = [0; 32];
        let (bytes, offset) = ns.getdents(dir, 0, &mut out).unwrap();
        assert_eq!(bytes, 24);
        assert_eq!(offset, 1);
        let mut out = [0; 256];
        let (bytes, end) = ns.getdents(dir, offset, &mut out).unwrap();
        assert!(out[..bytes].windows(7).any(|v| v == b".hidden"));
        assert_eq!(ns.getdents(dir, end, &mut out), Ok((0, end)));
        ns.removed(id).unwrap();
        let (bytes, _) = ns.getdents(dir, 0, &mut out).unwrap();
        assert!(!out[..bytes].windows(7).any(|v| v == b".hidden"));
        assert_eq!(ns.observe(dir, &[b'a'; 256], meta(3, false)), Err(-22));
        assert_eq!(ns.observe(dir, b"a/b", meta(3, false)), Err(-22));
        std::println!(
            "namespace_bytes={} node_bytes={}",
            core::mem::size_of::<Namespace>(),
            core::mem::size_of::<Node>()
        );
    }
    #[test]
    fn lifetime_slots_and_name_bytes_refuse_before_effects() {
        let mut ns = Namespace::new();
        for object in 1..CAPACITY as u64 {
            let name = format!("n{object}");
            ns.observe(0, name.as_bytes(), meta(object, false)).unwrap();
        }
        assert_eq!(ns.observe(0, b"full", meta(200, false)), Err(-28));
        let mut ns = Namespace::new();
        for i in 0..8 {
            let mut name = [b'a'; 255];
            name[0] += i;
            ns.observe(0, &name, meta(u64::from(i) + 1, false)).unwrap();
        }
        assert_eq!(ns.observe(0, b"full", meta(200, false)), Err(-28));
        assert_eq!(ns.count, 9);
    }
}
