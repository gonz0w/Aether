// SPDX-License-Identifier: BSD-2-Clause
//! Verified package fixture and its single volatile scratch directory.
use super::*;

pub const ROOT: u8 = 0;
pub const PKG: u8 = 1;
pub const PM: u8 = 2;
pub const BIN: u8 = 3;
pub const MK: u8 = 4;
pub const STATE: u8 = 5;
pub const PACKAGES: u8 = 6;
pub const TMP: u8 = 7;
pub const PRIVATE: u8 = 8;
pub const FILES_START: u8 = 9;
pub const SCRATCH_START: u8 = 19;
pub const COMMAND_START: u8 = 25;
pub const SHELL: u8 = 34;
const DIRS: [(u8, &[u8]); 7] = [
    (ROOT, b""),
    (ROOT, b"pkg"),
    (ROOT, b"pm"),
    (PM, b"bin"),
    (PM, b"mk"),
    (PKG, b"state"),
    (STATE, b"packages"),
];
const DIR_PATHS: [&[u8]; 8] = [
    b"/",
    b"/pkg",
    b"/pm",
    b"/pm/bin",
    b"/pm/mk",
    b"/pkg/state",
    b"/pkg/state/packages",
    b"/tmp",
];
const MEMBERS: [(u8, &[u8]); 10] = [
    (BIN, b"awk"),
    (PKG, b".pkg-mgr-root"),
    (STATE, b"world"),
    (PACKAGES, b"bytecount.tsv"),
    (BIN, b"toybox"),
    (MK, b"state.sh"),
    (MK, b"check-root.sh"),
    (MK, b"verify-metadata.sh"),
    (MK, b"state-schema.awk"),
    (MK, b"state-views.awk"),
];
const NAMES: [&[u8]; 6] = [
    b"manifest",
    b"build",
    b"database",
    b"roots",
    b"view",
    b"sorted",
];
const COMMANDS: [&[u8]; 9] = [
    b"cat",
    b"dirname",
    b"find",
    b"id",
    b"ls",
    b"mktemp",
    b"rm",
    b"sha256sum",
    b"sort",
];

pub struct Caches<'a> {
    pub awk: &'a mut [u8],
    pub toybox: &'a mut [u8],
    pub records: &'a mut [u8],
}
impl Caches<'static> {
    pub fn empty() -> Self {
        Self {
            awk: &mut [],
            toybox: &mut [],
            records: &mut [],
        }
    }
    /// # Safety
    /// Call once at the matching cold ABI entry after the kernel has validated
    /// and mapped this manifest. The three disjoint regions are exclusively
    /// owned by the caller and have no aliases or mappings in any child.
    pub unsafe fn claim(payload: Payload<'_>) -> Result<Self, Error> {
        if payload.phase() < 3 {
            return Ok(Self::empty());
        }
        let lens = |id| {
            payload
                .member(id)
                .map(|m| m.length)
                .map_err(|_| Error::Invalid)
        };
        let a = lens(1)?;
        let t = lens(5)?;
        let mut n = 0;
        for id in [2, 3, 4, 6, 7, 8, 9, 10] {
            n += lens(id)?;
        }
        if a > assets::TOOL_CAP || t > assets::TOOL_CAP || n > 16 * 4096 {
            return Err(Error::Invalid);
        }
        // SAFETY: exact kernel-validated lengths and uniqueness as above.
        unsafe {
            Ok(Self {
                awk: core::slice::from_raw_parts_mut(0x910000 as *mut u8, a),
                toybox: core::slice::from_raw_parts_mut(0x954000 as *mut u8, t),
                records: core::slice::from_raw_parts_mut(0x9a0000 as *mut u8, n),
            })
        }
    }
}

#[derive(Clone, Copy)]
pub struct Open {
    pub node: u8,
    pub read: bool,
    pub write: bool,
    pub append: bool,
}
pub struct Source<T: Channel> {
    pub client: Client<T>,
    pub payload: Payload<'static>,
    pub ready: bool,
    held: [Option<Handle>; 7],
    pub contents: [&'static [u8]; 10],
    meta: [[u8; 112]; 17],
    listing: [[u8; 128]; 2],
    listing_len: [usize; 2],
    scratch_name: [u8; 48],
    name_len: usize,
    pub scratch_exists: bool,
    existing: [bool; 6],
    size: [usize; 6],
    bytes: [[u8; 1024]; 6],
}
unsafe extern "C" {
    fn aether_query_sha256(input: *const u8, n: usize, out: *mut [u8; 32]);
}

impl<T: Channel> Source<T> {
    pub unsafe fn initialize(dst: *mut Self, payload: Payload<'static>) {
        // SAFETY: caller supplied a unique uninitialized slot. Keep the Client
        // field uninitialized for its in-place connection handshake.
        unsafe {
            core::ptr::addr_of_mut!((*dst).payload).write(payload);
            core::ptr::addr_of_mut!((*dst).ready).write(false);
            core::ptr::addr_of_mut!((*dst).held).write([None; 7]);
            core::ptr::addr_of_mut!((*dst).contents).write([&[]; 10]);
            core::ptr::addr_of_mut!((*dst).meta).write_bytes(0, 1);
            core::ptr::addr_of_mut!((*dst).listing).write_bytes(0, 1);
            core::ptr::addr_of_mut!((*dst).listing_len).write([0; 2]);
            core::ptr::addr_of_mut!((*dst).scratch_name).write_bytes(0, 1);
            core::ptr::addr_of_mut!((*dst).name_len).write(0);
            core::ptr::addr_of_mut!((*dst).scratch_exists).write(false);
            core::ptr::addr_of_mut!((*dst).existing).write([false; 6]);
            core::ptr::addr_of_mut!((*dst).size).write([0; 6]);
            core::ptr::addr_of_mut!((*dst).bytes).write_bytes(0, 1);
        }
    }
    pub fn directories(&mut self, create: bool, rights: u8) -> Result<(), Error> {
        self.held[0] = Some(self.client.root()?);
        self.held[1] = Some(self.client.home()?);
        for (i, &(parent, name)) in DIRS.iter().enumerate().skip(2) {
            let parent = self.dir(parent)?;
            if create {
                self.client
                    .namespace(parent, NamespaceMutation::MakeDirectory(name))
                    .map_err(|e| e.error)?;
            }
            let e = self.client.lookup(parent, name, rights)?;
            if e.kind != Kind::Directory {
                return Err(Error::Protocol);
            }
            self.held[i] = Some(e.handle);
        }
        Ok(())
    }
    fn dir(&self, n: u8) -> Result<Handle, Error> {
        self.held[n as usize].ok_or(Error::Closed)
    }
    pub fn seed(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        let phase = self.payload.phase();
        if phase > 2 {
            return Err(Error::Invalid);
        }
        self.directories(phase == 1, 31)?;
        let ids = if phase == 1 { 1..=4 } else { 5..=10 };
        // The engine requires each phase's creates first, then contiguous writes.
        for id in ids.clone() {
            let (dir, name) = MEMBERS[id - 1];
            self.client
                .namespace(self.dir(dir)?, NamespaceMutation::Create(name))
                .map_err(|e| e.error)?;
        }
        for id in ids {
            let b = self
                .payload
                .member(id)
                .map_err(|_| Error::Protocol)?
                .seed_bytes
                .ok_or(Error::Protocol)?;
            if b.is_empty() {
                continue;
            }
            let (dir, name) = MEMBERS[id - 1];
            let e = self.client.lookup(self.dir(dir)?, name, 22)?;
            if e.kind != Kind::File || e.size != 0 {
                return Err(Error::Protocol);
            }
            for (i, p) in b.chunks(4096).enumerate() {
                self.client
                    .write(e.handle, (i * 4096) as u64, p)
                    .map_err(|e| e.error)?;
            }
            self.client.close(e.handle)?;
        }
        work.fill(0);
        Ok(self.payload.seed_mutations())
    }
    fn validate_metadata(&self, index: usize, m: &[u8; 112], len: usize) -> Result<(), Error> {
        let mode = if index < 7 {
            0o40700
        } else if index == 7 || index == 11 {
            0o100700
        } else {
            0o100600
        };
        if index == 0 {
            if word(m, 1) & 0o170000 != 0o040000 {
                return Err(Error::Protocol);
            }
            return Ok(());
        }
        if word(m, 1) != mode
            || word(m, 3) != 1000
            || word(m, 4) != 1000
            || index >= 7 && (word(m, 0) != len as u64 || word(m, 2) != 1)
        {
            return Err(Error::Protocol);
        }
        Ok(())
    }
    fn read_member(
        &mut self,
        id: usize,
        out: &mut [u8],
        work: &mut [u8; 4096],
    ) -> Result<(), Error> {
        let (dir, name) = MEMBERS[id - 1];
        let e = self.client.lookup(self.dir(dir)?, name, 18)?;
        if e.kind != Kind::File || e.size != out.len() as u64 {
            return Err(Error::Protocol);
        }
        let m = self.client.hash_metadata(e.handle)?;
        self.validate_metadata(6 + id, &m, out.len())?;
        self.meta[6 + id] = m;
        let mut offset = 0;
        for dst in out.chunks_mut(4096) {
            if self.client.read(e.handle, offset, dst.len(), work)? != dst.len() {
                return Err(Error::Protocol);
            }
            dst.copy_from_slice(&work[..dst.len()]);
            offset += dst.len() as u64;
        }
        if self.client.read(e.handle, offset, 1, work)? != 0 {
            return Err(Error::Protocol);
        }
        let mut digest = [0; 32];
        // SAFETY: the two borrowed ranges have exactly these sizes and cannot overlap.
        unsafe {
            aether_query_sha256(out.as_ptr(), out.len(), &mut digest);
        }
        if &digest != self.payload.member(id).map_err(|_| Error::Protocol)?.digest {
            return Err(Error::Protocol);
        }
        self.client.close(e.handle)
    }
    pub fn cold(&mut self, work: &mut [u8; 4096], c: Caches<'static>) -> Result<(), Error> {
        if self.ready || self.payload.phase() < 3 {
            return Err(Error::Invalid);
        }
        self.directories(false, 19)?;
        for i in 0..7 {
            let h = self.dir(i as u8)?;
            let m = self.client.hash_metadata(h)?;
            self.validate_metadata(i, &m, 0)?;
            self.meta[i] = m;
            let mut path = [0u8; 256];
            let len = self.client.directory_path(h, &mut path)?;
            if len != DIR_PATHS[i].len() + 1
                || path[len - 1] != 0
                || &path[..len - 1] != DIR_PATHS[i]
            {
                return Err(Error::Protocol);
            }
        }
        match self.client.lookup(self.dir(PKG)?, b".replacement", 18) {
            Err(Error::Remote(-2)) => (),
            Ok(_) => return Err(Error::Invalid),
            Err(e) => return Err(e),
        }
        for (i, dir) in [STATE, PACKAGES].into_iter().enumerate() {
            let n = self.client.query_directory(self.dir(dir)?, work)?;
            let expected: &[(&[u8], u8)] = if i == 0 {
                &[(b"packages", 4), (b"world", 8)]
            } else {
                &[(b"bytecount.tsv", 8)]
            };
            if n > 128 || work[0] as usize != expected.len() {
                return Err(Error::Protocol);
            }
            let mut at = 8;
            for _ in 0..expected.len() {
                let len = u16::from_le_bytes([work[at], work[at + 1]]) as usize;
                let dtype = work[at + 2];
                let name = &work[at + 4..at + 4 + len];
                at += 4 + len;
                if !expected.contains(&(name, dtype)) {
                    return Err(Error::Invalid);
                }
            }
            self.listing[i][..n].copy_from_slice(&work[..n]);
            self.listing_len[i] = n;
        }
        let Caches {
            awk,
            toybox,
            mut records,
        } = c;
        for id in [1, 5] {
            let length = self.payload.member(id).map_err(|_| Error::Protocol)?.length;
            if length != if id == 1 { awk.len() } else { toybox.len() } {
                return Err(Error::Invalid);
            }
        }
        self.read_member(1, awk, work)?;
        self.contents[0] = awk;
        self.read_member(5, toybox, work)?;
        self.contents[4] = toybox;
        for id in [2, 3, 4, 6, 7, 8, 9, 10] {
            let n = self.payload.member(id).map_err(|_| Error::Protocol)?.length;
            let (dst, rest) = records.split_at_mut_checked(n).ok_or(Error::Invalid)?;
            records = rest;
            self.read_member(id, dst, work)?;
            self.contents[id - 1] = dst;
        }
        if !records.is_empty() {
            return Err(Error::Invalid);
        }
        work.fill(0);
        self.ready = true;
        Ok(())
    }
    pub fn release(&mut self) -> Result<(), Error> {
        for h in self.held[2..].iter_mut().rev() {
            if let Some(h) = h.take() {
                self.client.close(h)?;
            }
        }
        self.contents = [&[]; 10];
        self.ready = false;
        Ok(())
    }
    pub fn clean_scratch(&self) -> bool {
        !self.scratch_exists && !self.existing.iter().any(|v| *v)
    }

    fn scratch_index(n: u8) -> Result<usize, i64> {
        if (SCRATCH_START..COMMAND_START).contains(&n) {
            Ok((n - SCRATCH_START) as usize)
        } else {
            Err(-30)
        }
    }
    pub fn parent(n: u8) -> u8 {
        match n {
            0..=6 => DIRS[n as usize].0,
            TMP => ROOT,
            PRIVATE => TMP,
            9..=18 => MEMBERS[(n - FILES_START) as usize].0,
            SCRATCH_START..=24 => PRIVATE,
            _ => BIN,
        }
    }
    pub fn directory(n: u8) -> bool {
        n <= PRIVATE
    }
    fn name(&self, n: u8) -> &[u8] {
        match n {
            0..=6 => DIRS[n as usize].1,
            TMP => b"tmp",
            PRIVATE => &self.scratch_name[..self.name_len],
            9..=18 => MEMBERS[(n - FILES_START) as usize].1,
            19..=24 => NAMES[(n - SCRATCH_START) as usize],
            COMMAND_START..=33 => COMMANDS[(n - COMMAND_START) as usize],
            SHELL => b"sh",
            _ => b"",
        }
    }
    pub fn path(&self, n: u8, out: &mut [u8]) -> Result<usize, i64> {
        if !Self::directory(n) {
            return Err(-20);
        }
        let (prefix, name) = if n == PRIVATE {
            (&b"/tmp/"[..], self.name(n))
        } else {
            (DIR_PATHS[n as usize], &[][..])
        };
        let len = prefix.len() + name.len();
        if len + 1 > out.len() {
            return Err(-34);
        }
        out[..prefix.len()].copy_from_slice(prefix);
        out[prefix.len()..len].copy_from_slice(name);
        out[len] = 0;
        Ok(len + 1)
    }
    pub fn child(&self, p: u8, name: &[u8]) -> Result<u8, i64> {
        if !Self::directory(p) {
            return Err(-20);
        }
        if p == PRIVATE && !self.scratch_exists {
            return Err(-2);
        }
        if name == b"." {
            return Ok(p);
        }
        if name == b".." {
            return Ok(Self::parent(p));
        }
        for n in 1..=SHELL {
            if Self::parent(n) == p && self.name(n) == name {
                if n == PRIVATE && !self.scratch_exists {
                    return Err(-2);
                }
                if (SCRATCH_START..COMMAND_START).contains(&n)
                    && !self.existing[(n - SCRATCH_START) as usize]
                {
                    return Err(-2);
                }
                return Ok(n);
            }
        }
        Err(-2)
    }
    pub fn resolve(&self, dir: u8, path: &[u8]) -> Result<u8, i64> {
        if path.is_empty() {
            return Err(-2);
        }
        if path.len() > 255 || path.contains(&0) {
            return Err(-22);
        }
        let mut n = if path.starts_with(b"/") { ROOT } else { dir };
        for part in path.split(|b| *b == b'/').filter(|p| !p.is_empty()) {
            n = self.child(n, part)?;
        }
        if path.ends_with(b"/") && !Self::directory(n) {
            return Err(-20);
        }
        Ok(n)
    }
    fn split<'a>(&self, dir: u8, path: &'a [u8]) -> Result<(u8, &'a [u8]), i64> {
        if path.is_empty() || path.len() > 255 || path.contains(&0) {
            return Err(-22);
        }
        let (p, name) = match path.iter().rposition(|b| *b == b'/') {
            None => (dir, path),
            Some(0) => (ROOT, &path[1..]),
            Some(i) => (self.resolve(dir, &path[..i])?, &path[i + 1..]),
        };
        if name.is_empty() || name == b"." || name == b".." {
            return Err(-22);
        }
        Ok((p, name))
    }
    pub fn mkdir(&mut self, dir: u8, path: &[u8], mode: u64) -> Result<(), i64> {
        let (p, name) = self.split(dir, path)?;
        if p != TMP
            || mode != 0o700
            || !name.starts_with(b"pkg-mgr-state.")
            || name.len() != 20
            || !name[14..].iter().all(|c| c.is_ascii_alphanumeric())
        {
            return Err(-13);
        }
        if self.scratch_exists {
            return Err(if self.name(PRIVATE) == name { -17 } else { -28 });
        }
        self.scratch_name[..name.len()].copy_from_slice(name);
        self.name_len = name.len();
        self.scratch_exists = true;
        Ok(())
    }
    pub fn called_tool(path: &[u8]) -> Option<u8> {
        let name = path.strip_prefix(b"/pm/bin/")?;
        if name == b"awk" {
            return Some(FILES_START);
        }
        if name == b"sh" {
            return Some(SHELL);
        }
        COMMANDS
            .iter()
            .position(|n| *n == name)
            .map(|v| v as u8 + COMMAND_START)
    }
    pub fn open(&mut self, dir: u8, path: &[u8], flags: u64, mode: u64) -> Result<Open, i64> {
        let write = flags & 2 != 0;
        let read = flags & 1 != 0;
        let append = flags & 32 != 0;
        if flags & !255 != 0
            || (!write && !read)
            || ((flags & (16 | 32)) != 0 && !write)
            || flags & 8 != 0 && flags & 4 == 0
            || mode & !0o777 != 0
        {
            return Err(-22);
        }
        let found = self.resolve(dir, path);
        let n = match found {
            Ok(_) if flags & 12 == 12 => return Err(-17),
            Ok(n) => n,
            Err(-2) if flags & 4 != 0 => {
                let (p, name) = self.split(dir, path)?;
                if p != PRIVATE {
                    return Err(-30);
                }
                if !self.scratch_exists {
                    return Err(-2);
                }
                let i = NAMES.iter().position(|v| *v == name).ok_or(-13i64)?;
                if flags & 128 != 0 || mode & 0o600 != 0o600 {
                    return Err(-22);
                }
                self.bytes[i].fill(0);
                self.existing[i] = true;
                self.size[i] = 0;
                SCRATCH_START + i as u8
            }
            Err(e) => return Err(e),
        };
        if flags & 128 != 0 && !Self::directory(n) {
            return Err(-20);
        }
        if Self::directory(n) && write {
            return Err(-21);
        }
        if write {
            let i = Self::scratch_index(n)?;
            if flags & 16 != 0 {
                self.bytes[i].fill(0);
                self.size[i] = 0;
            }
        }
        if n == SHELL || n >= COMMAND_START || matches!(n, 9 | 13) {
            return Err(-13);
        }
        Ok(Open {
            node: n,
            read,
            write,
            append,
        })
    }
    pub fn unlink(&mut self, dir: u8, path: &[u8], directory: bool) -> Result<(), i64> {
        let n = self.resolve(dir, path)?;
        if n == PRIVATE {
            if !directory {
                return Err(-21);
            }
            if self.existing.iter().any(|x| *x) {
                return Err(-39);
            }
            self.scratch_exists = false;
            self.name_len = 0;
            self.scratch_name.fill(0);
            return Ok(());
        }
        if directory {
            return Err(if Self::directory(n) { -30 } else { -20 });
        }
        let i = Self::scratch_index(n)?;
        self.existing[i] = false;
        self.size[i] = 0;
        self.bytes[i].fill(0);
        Ok(())
    }
    pub fn write(&mut self, open: Open, offset: u64, data: &[u8]) -> Result<u64, i64> {
        if !open.write {
            return Err(-9);
        }
        let i = Self::scratch_index(open.node)?;
        if !self.existing[i] {
            return Err(-9);
        }
        let start = if open.append {
            self.size[i]
        } else {
            usize::try_from(offset).map_err(|_| -27i64)?
        };
        let end = start
            .checked_add(data.len())
            .filter(|n| *n <= self.bytes[i].len())
            .ok_or(-28i64)?;
        if !data.is_empty() {
            let size = self.size[i].max(end);
            if self.size.iter().sum::<usize>() - self.size[i] + size > 2048 {
                return Err(-28);
            }
            self.bytes[i][start..end].copy_from_slice(data);
            self.size[i] = size;
        }
        Ok(end as u64)
    }
    pub fn metadata(&self, n: u8) -> [u8; 112] {
        if n <= 6 {
            return self.meta[n as usize];
        }
        if (FILES_START..SCRATCH_START).contains(&n) {
            return self.meta[(n - FILES_START + 7) as usize];
        }
        if (COMMAND_START..SHELL).contains(&n) {
            return self.meta[11];
        }
        let mut m = [0u8; 112];
        let dir = Self::directory(n);
        let size = Self::scratch_index(n).map_or(0, |i| self.size[i] as u64);
        put(&mut m, 0, size);
        put(
            &mut m,
            1,
            if dir {
                0o40700
            } else if n == SHELL {
                0o100700
            } else {
                0o100600
            },
        );
        let links = if n == PRIVATE && !self.scratch_exists {
            0
        } else if dir {
            2
        } else {
            1
        };
        put(&mut m, 2, links);
        put(&mut m, 3, 1000);
        put(&mut m, 4, 1000);
        m
    }
    fn entry(&self, dir: u8, cookie: usize) -> Option<(&[u8], u8, u8)> {
        if cookie == 0 {
            return Some((b".", 4, dir));
        }
        if cookie == 1 {
            return Some((b"..", 4, Self::parent(dir)));
        }
        if matches!(dir, STATE | PACKAGES) {
            let i = usize::from(dir == PACKAGES);
            let data = &self.listing[i][..self.listing_len[i]];
            let mut at = 8;
            for j in 0..data[0] as usize {
                let len = u16::from_le_bytes([data[at], data[at + 1]]) as usize;
                let ty = data[at + 2];
                let name = &data[at + 4..at + 4 + len];
                at += 4 + len;
                if cookie == j + 2 {
                    return self.child(dir, name).ok().map(|n| (name, ty, n));
                }
            }
            return None;
        }
        let n = u8::try_from(cookie - 1).ok()?;
        if n > SHELL
            || Self::parent(n) != dir
            || n == PRIVATE && !self.scratch_exists
            || (SCRATCH_START..COMMAND_START).contains(&n)
                && !self.existing[(n - SCRATCH_START) as usize]
        {
            return None;
        }
        Some((self.name(n), if Self::directory(n) { 4 } else { 8 }, n))
    }
    pub fn getdents(&self, dir: u8, offset: u64, out: &mut [u8]) -> Result<(usize, u64), i64> {
        if !Self::directory(dir) {
            return Err(-20);
        }
        // The delegated view exposes these two disk directory streams and the
        // local scratch/command namespaces. Other disk directory contents are private.
        if !matches!(dir, STATE | PACKAGES | TMP | PRIVATE | BIN) {
            return Err(-13);
        }
        if dir == PRIVATE && !self.scratch_exists {
            return Ok((0, offset));
        }
        let mut at = 0;
        let mut next = usize::try_from(offset).map_err(|_| -22i64)?;
        while next <= usize::from(SHELL) + 1 {
            if let Some((name, dtype, id)) = self.entry(dir, next) {
                let len = (20 + name.len()).next_multiple_of(8);
                if len > out.len() - at {
                    if at == 0 {
                        return Err(-22);
                    }
                    break;
                }
                let d = &mut out[at..at + len];
                d.fill(0);
                d[..8].copy_from_slice(&(u64::from(id) + 1).to_le_bytes());
                d[8..16].copy_from_slice(&((next + 1) as u64).to_le_bytes());
                d[16..18].copy_from_slice(&(len as u16).to_le_bytes());
                d[18] = dtype;
                d[19..19 + name.len()].copy_from_slice(name);
                at += len;
            }
            next += 1;
        }
        Ok((at, next as u64))
    }
}
impl<T: Channel> Store for Source<T> {
    type Handle = Open;
    type Error = Error;
    type Cleanup = [i64; 2];
    fn open_read(&mut self, name: &[u8]) -> Result<Open, Error> {
        self.open(ROOT, name, 1, 0).map_err(Error::Remote)
    }
    fn read(&mut self, h: Open, off: u64, n: usize, out: &mut [u8; 4096]) -> Result<usize, Error> {
        if !self.ready || !h.read {
            return Err(Error::Remote(-9));
        }
        let bytes = if (FILES_START..SCRATCH_START).contains(&h.node) {
            self.contents[(h.node - FILES_START) as usize]
        } else if let Ok(i) = Self::scratch_index(h.node) {
            &self.bytes[i][..self.size[i]]
        } else {
            return Err(Error::Remote(-21));
        };
        let at = usize::try_from(off).unwrap_or(usize::MAX).min(bytes.len());
        let count = n.min(bytes.len() - at);
        out[..count].copy_from_slice(&bytes[at..at + count]);
        Ok(count)
    }
    fn size(&mut self, h: Open) -> Result<u64, Error> {
        Ok(word(&self.metadata(h.node), 0))
    }
    fn close(&mut self, _: Open) -> Result<(), Error> {
        Ok(())
    }
    fn failure_is_fatal(&self, _: Error) -> bool {
        self.client.cleanup().is_some()
    }
    fn retire(&mut self) {
        self.ready = false;
        self.client.abort();
    }
    fn disconnect(&mut self) -> Result<[i64; 2], Error> {
        self.client.disconnect_checked(|_| Ok(()))
    }
}

#[cfg(test)]
#[path = "query-store-tests.rs"]
mod tests;
