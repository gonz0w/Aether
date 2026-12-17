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
#[cfg(not(fs_package_import))]
pub const TMP: u8 = 7;
pub const PRIVATE: u8 = 8;
pub const FILES_START: u8 = 9;
#[cfg(not(fs_package_import))]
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
#[cfg(not(fs_package_import))]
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
#[cfg(not(fs_package_import))]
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
#[cfg(fs_package_import)]
const IMPORT_CACHE_MEMBERS: [usize; 9] = [2, 3, 4, 6, 7, 8, 9, 10, 11];
#[cfg(fs_package_import)]
const INSTALLED_RECORD: usize = 13;
#[cfg(fs_package_import)]
const IMPORT_MEMBERS: [(usize, &[u8]); assets::COUNT] = [
    (3, b"awk"),
    (1, b".pkg-mgr-root"),
    (5, b"world"),
    (4, b"binary.sh"),
    (3, b"toybox"),
    (4, b"state.sh"),
    (4, b"check-root.sh"),
    (4, b"verify-metadata.sh"),
    (4, b"state-schema.awk"),
    (4, b"state-views.awk"),
    (4, b"file-mode.sh"),
    (7, b"artifact.kv"),
    (7, b"package.tsv"),
    (7, b"target.kv"),
    (7, b"modes.tsv"),
    (7, b"dependencies.tsv"),
    (8, b""),
    (8, b""),
    (1, b"input"),
];
#[cfg(not(fs_package_import))]
const NAMES: [&[u8]; 6] = [
    b"manifest",
    b"build",
    b"database",
    b"roots",
    b"view",
    b"sorted",
];
#[cfg(not(fs_package_import))]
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

#[cfg(fs_package_import)]
const COMMANDS: [&[u8]; 19] = [
    b"basename",
    b"cat",
    b"chmod",
    b"cmp",
    b"cp",
    b"dirname",
    b"find",
    b"id",
    b"ls",
    b"mkdir",
    b"mktemp",
    b"mv",
    b"rm",
    b"sed",
    b"sha256sum",
    b"sort",
    b"stat",
    b"tr",
    b"wc",
];

pub struct Caches<'a> {
    pub awk: &'a mut [u8],
    pub toybox: &'a mut [u8],
    pub records: &'a mut [u8],
    #[cfg(fs_package_import)]
    pub installed: &'a mut [u8],
}
impl Caches<'static> {
    pub fn empty() -> Self {
        Self {
            awk: &mut [],
            toybox: &mut [],
            records: &mut [],
            #[cfg(fs_package_import)]
            installed: &mut [],
        }
    }
    /// # Safety
    /// Call once at the matching cold ABI entry after the kernel has validated
    /// and mapped this manifest. The three disjoint regions are exclusively
    /// owned by the caller and have no aliases or mappings in any child.
    pub unsafe fn claim(payload: Payload<'_>) -> Result<Self, Error> {
        if payload.phase() < if cfg!(fs_package_import) { 4 } else { 3 } {
            return Ok(Self::empty());
        }
        #[cfg(fs_package_import)]
        if payload.phase() == 8 {
            let length = payload.member(17).map_err(|_| Error::Invalid)?.length;
            if !(1..=48 * 1024).contains(&length) {
                return Err(Error::Invalid);
            }
            // SAFETY: the checked Run mapping belongs exclusively to the Owner.
            let installed = unsafe { core::slice::from_raw_parts_mut(0x9c0000 as *mut u8, length) };
            return Ok(Self {
                installed,
                ..Self::empty()
            });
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
        #[cfg(fs_package_import)]
        let records = IMPORT_CACHE_MEMBERS.as_slice();
        #[cfg(not(fs_package_import))]
        let records = &[2, 3, 4, 6, 7, 8, 9, 10];
        for &id in records {
            n += lens(id)?;
        }
        let records_pages = if cfg!(fs_package_import) { 24 } else { 16 };
        if a > assets::TOOL_CAP || t > assets::TOOL_CAP || n > records_pages * 4096 {
            return Err(Error::Invalid);
        }
        // SAFETY: exact kernel-validated lengths and uniqueness as above.
        unsafe {
            Ok(Self {
                awk: core::slice::from_raw_parts_mut(0x910000 as *mut u8, a),
                toybox: core::slice::from_raw_parts_mut(0x954000 as *mut u8, t),
                records: core::slice::from_raw_parts_mut(0x9a0000 as *mut u8, n),
                #[cfg(fs_package_import)]
                installed: &mut [],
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
    #[cfg(fs_package_import)]
    pub physical: Option<Handle>,
}
#[cfg(fs_package_import)]
#[derive(Clone, Copy)]
struct Scratch {
    start: u16,
    length: u16,
    node: u8,
    opens: u8,
}
#[cfg(fs_package_import)]
impl Scratch {
    const EMPTY: Self = Self {
        start: 0,
        length: 0,
        node: u8::MAX,
        opens: 0,
    };
}
pub struct Source<T: Channel> {
    pub client: Client<T>,
    pub payload: Payload<'static>,
    pub ready: bool,
    held: [Option<Handle>; 7],
    pub contents: [&'static [u8]; assets::COUNT],
    #[cfg(not(fs_package_import))]
    meta: [[u8; 112]; 7 + assets::COUNT],
    #[cfg(fs_package_import)]
    pub installed: &'static [u8],
    #[cfg(fs_package_import)]
    pub(crate) namespace: import_namespace::Namespace,
    #[cfg(fs_package_import)]
    import_mutations: usize,
    #[cfg(fs_package_import)]
    cache_nodes: [u8; assets::COUNT],
    #[cfg(fs_package_import)]
    cache_meta: [[u8; 112]; INSTALLED_RECORD],
    #[cfg(not(fs_package_import))]
    listing: [[u8; 128]; 2],
    #[cfg(not(fs_package_import))]
    listing_len: [usize; 2],
    #[cfg(not(fs_package_import))]
    scratch_name: [u8; 48],
    #[cfg(not(fs_package_import))]
    name_len: usize,
    pub scratch_exists: bool,
    #[cfg(not(fs_package_import))]
    existing: [bool; 6],
    #[cfg(not(fs_package_import))]
    size: [usize; 6],
    #[cfg(not(fs_package_import))]
    bytes: [[u8; 1024]; 6],
    #[cfg(fs_package_import)]
    scratch: [Scratch; 11],
    #[cfg(fs_package_import)]
    bytes: [u8; 6 * 1024],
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
            core::ptr::addr_of_mut!((*dst).contents).write([&[]; assets::COUNT]);
            #[cfg(fs_package_import)]
            core::ptr::addr_of_mut!((*dst).installed).write(&[]);
            #[cfg(fs_package_import)]
            import_namespace::Namespace::initialize(core::ptr::addr_of_mut!((*dst).namespace));
            #[cfg(fs_package_import)]
            {
                core::ptr::addr_of_mut!((*dst).import_mutations).write(0);
                core::ptr::addr_of_mut!((*dst).cache_nodes).write([u8::MAX; assets::COUNT]);
                core::ptr::addr_of_mut!((*dst).cache_meta).write_bytes(0, 1);
            }
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).meta).write_bytes(0, 1);
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).listing).write_bytes(0, 1);
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).listing_len).write([0; 2]);
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).scratch_name).write_bytes(0, 1);
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).name_len).write(0);
            core::ptr::addr_of_mut!((*dst).scratch_exists).write(false);
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).existing).write([false; 6]);
            #[cfg(not(fs_package_import))]
            core::ptr::addr_of_mut!((*dst).size).write([0; 6]);
            #[cfg(fs_package_import)]
            core::ptr::addr_of_mut!((*dst).scratch).write([Scratch::EMPTY; 11]);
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
    #[cfg(not(fs_package_import))]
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
    #[cfg(fs_package_import)]
    pub fn seed(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        let phase = self.payload.phase();
        if !(1..=3).contains(&phase) {
            return Err(Error::Invalid);
        }
        self.directories(phase == 1, 31)?;
        let root = self.dir(ROOT)?;
        if phase == 1 {
            self.client
                .namespace(root, NamespaceMutation::MakeDirectory(b"bundle"))
                .map_err(|failure| failure.error)?;
        }
        let bundle = self.client.lookup(root, b"bundle", 31)?;
        if bundle.kind != Kind::Directory {
            return Err(Error::Protocol);
        }
        if phase == 1 {
            self.client
                .namespace(bundle.handle, NamespaceMutation::MakeDirectory(b"files"))
                .map_err(|failure| failure.error)?;
        }
        let bundle_files = self.client.lookup(bundle.handle, b"files", 31)?;
        if bundle_files.kind != Kind::Directory {
            return Err(Error::Protocol);
        }
        let dirs = [
            root,
            self.dir(PKG)?,
            self.dir(PM)?,
            self.dir(BIN)?,
            self.dir(MK)?,
            self.dir(STATE)?,
            self.dir(PACKAGES)?,
            bundle.handle,
            bundle_files.handle,
        ];
        for creating in [true, false] {
            for (index, &(dir, path)) in IMPORT_MEMBERS.iter().enumerate() {
                let member = self.payload.member(index + 1).map_err(|_| Error::Invalid)?;
                let Some(bytes) = member.seed_bytes else {
                    continue;
                };
                let digest_name = assets::hex(member.digest);
                let name = if path.is_empty() {
                    digest_name.as_slice()
                } else {
                    path
                };
                if creating {
                    self.client
                        .namespace(dirs[dir], NamespaceMutation::Create(name))
                        .map_err(|failure| failure.error)?;
                    continue;
                }
                if bytes.is_empty() {
                    continue;
                }
                let entry = self.client.lookup(dirs[dir], name, 22)?;
                if entry.kind != Kind::File || entry.size != 0 {
                    return Err(Error::Protocol);
                }
                for (part, chunk) in bytes.chunks(4096).enumerate() {
                    self.client
                        .write(entry.handle, (part * 4096) as u64, chunk)
                        .map_err(|failure| failure.error)?;
                }
                self.client.close(entry.handle)?;
            }
        }
        self.client.close(bundle_files.handle)?;
        self.client.close(bundle.handle)?;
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
    #[cfg(not(fs_package_import))]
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
    #[cfg(fs_package_import)]
    fn read_import_member(
        &mut self,
        entry: filesystem_client::Entry,
        id: usize,
        mode: u64,
        out: &mut [u8],
        work: &mut [u8; 4096],
    ) -> Result<[u8; 112], Error> {
        let member = self.payload.member(id).map_err(|_| Error::Invalid)?;
        let (meta, object, generation) = self.client.import_metadata(entry.handle)?;
        if entry.kind != Kind::File
            || entry.size != out.len() as u64
            || member.length != out.len()
            || word(&meta, 0) != entry.size
            || word(&meta, 1) != mode
            || word(&meta, 2) != 1
            || word(&meta, 3) != 1000
            || word(&meta, 4) != 1000
        {
            return Err(Error::Protocol);
        }
        let mut at = 0;
        for bytes in out.chunks_mut(4096) {
            if self
                .client
                .read(entry.handle, at as u64, bytes.len(), work)?
                != bytes.len()
            {
                return Err(Error::Protocol);
            }
            bytes.copy_from_slice(&work[..bytes.len()]);
            at += bytes.len();
        }
        if self.client.read(entry.handle, at as u64, 1, work)? != 0 {
            return Err(Error::Protocol);
        }
        let mut digest = [0; 32];
        // SAFETY: the buffers have represented lengths and are disjoint.
        unsafe { aether_query_sha256(out.as_ptr(), out.len(), &mut digest) };
        if &digest != member.digest {
            return Err(Error::Protocol);
        }
        let cache_location = match id {
            1..=11 => Some(IMPORT_MEMBERS[id - 1]),
            INSTALLED_RECORD if matches!(self.payload.phase(), 5..=7) => {
                Some((usize::from(PACKAGES), b"bytecount.tsv".as_slice()))
            }
            _ => None,
        };
        if let Some((parent, name)) = cache_location {
            self.cache_nodes[id - 1] = self
                .namespace
                .observe(
                    parent as u8,
                    name,
                    import_namespace::Metadata {
                        object,
                        generation,
                        size: entry.size as u32,
                        mode: (word(&meta, 1) & 0o777) as u16,
                        directory: false,
                        volatile: false,
                    },
                )
                .map_err(Error::Remote)?;
            self.cache_meta[id - 1] = meta;
        }
        self.client.close(entry.handle)?;
        Ok(meta)
    }

    #[cfg(fs_package_import)]
    fn check_package_guard(&mut self, work: &mut [u8; 4096]) -> Result<(), Error> {
        let root = self.dir(PKG)?;
        let expected = self.namespace.metadata(PKG).map_err(Error::Remote)?;
        // Direct lookup of .removal is denied. Only a complete, validated
        // listing on the held package directory can establish its absence.
        let n = self.client.query_directory(root, work)?;
        let mut entries = &work[8..n];
        while !entries.is_empty() {
            let len = usize::from(u16::from_le_bytes([entries[0], entries[1]]));
            let (name, rest) = entries[4..].split_at(len);
            if matches!(name, b".removal" | b".prepare" | b".replacement") {
                return Err(Error::Invalid);
            }
            entries = rest;
        }
        let (meta, object, generation) = self.client.import_metadata(root)?;
        self.validate_metadata(usize::from(PKG), &meta, 0)?;
        if (object, generation) != (expected.object, expected.generation) {
            return Err(Error::Protocol);
        }
        Ok(())
    }

    #[cfg(fs_package_import)]
    pub fn cold(&mut self, work: &mut [u8; 4096], c: Caches<'static>) -> Result<(), Error> {
        let phase = self.payload.phase();
        if self.ready || !(4..=8).contains(&phase) {
            return Err(Error::Invalid);
        }
        self.directories(false, if phase == 4 || phase == 8 { 31 } else { 19 })?;
        match self.client.lookup(self.dir(PKG)?, b".replacement", 18) {
            Err(Error::Remote(-2)) => (),
            Ok(entry) => {
                self.client.close(entry.handle)?;
                return Err(Error::Invalid);
            }
            Err(error) => return Err(error),
        }
        for index in 0..7 {
            let (meta, object, generation) = self.client.import_metadata(self.dir(index as u8)?)?;
            self.validate_metadata(index, &meta, 0)?;
            if index == 0 {
                self.namespace
                    .observe_root(import_namespace::Metadata {
                        object,
                        generation,
                        size: word(&meta, 0) as u32,
                        mode: (word(&meta, 1) & 0o777) as u16,
                        directory: true,
                        volatile: false,
                    })
                    .map_err(Error::Remote)?;
            } else {
                let (parent, name) = DIRS[index];
                let id = self
                    .namespace
                    .observe(
                        parent,
                        name,
                        import_namespace::Metadata {
                            object,
                            generation,
                            size: 0,
                            mode: (word(&meta, 1) & 0o777) as u16,
                            directory: true,
                            volatile: false,
                        },
                    )
                    .map_err(Error::Remote)?;
                if usize::from(id) != index {
                    return Err(Error::Protocol);
                }
            }
        }
        self.check_package_guard(work)?;
        if phase == 8 {
            let parent = self
                .import_resolve(ROOT, b"/pkg/stage/bytecount/usr/local/bin")
                .map_err(Error::Remote)?;
            let lease = self.import_acquire(parent, 19).map_err(Error::Remote)?;
            let executable = self.client.lookup(lease.0, b"bytecount", 18)?;
            let installed = self
                .import_observe(parent, b"bytecount", executable)
                .map_err(Error::Remote)?;
            self.read_import_member(executable, 17, 0o100755, c.installed, work)?;
            self.import_release(lease).map_err(Error::Remote)?;
            self.cache_nodes[16] = installed;
            self.installed = c.installed;
            self.verify_import_file(b"/pkg/input", 19, 0o600, work)?;
        } else {
            let Caches {
                awk,
                toybox,
                mut records,
                installed: _,
            } = c;
            let bin = self.dir(BIN)?;
            let awk_entry = self.client.lookup(bin, b"awk", 18)?;
            self.read_import_member(awk_entry, 1, 0o100700, awk, work)?;
            self.contents[0] = awk;
            let toybox_entry = self.client.lookup(bin, b"toybox", 18)?;
            self.read_import_member(toybox_entry, 5, 0o100700, toybox, work)?;
            self.contents[4] = toybox;
            for id in IMPORT_CACHE_MEMBERS {
                let member = self.payload.member(id).map_err(|_| Error::Invalid)?;
                let (next, remaining) = records
                    .split_at_mut_checked(member.length)
                    .ok_or(Error::Invalid)?;
                records = remaining;
                if id == 4 && phase != 4 {
                    // Read-only commands use this otherwise idle binary.sh
                    // backing for their verified, immutable installed record.
                    let record = self.payload.member(INSTALLED_RECORD).map_err(|_| Error::Invalid)?;
                    let out = next.get_mut(..record.length).ok_or(Error::Invalid)?;
                    let entry = self.client.lookup(self.dir(PACKAGES)?, b"bytecount.tsv", 18)?;
                    self.read_import_member(entry, INSTALLED_RECORD, 0o100600, out, work)?;
                    self.contents[INSTALLED_RECORD - 1] = out;
                    continue;
                }
                if id == 11 && matches!(phase, 5 | 6) {
                    continue;
                }
                let (dir, name) = IMPORT_MEMBERS[id - 1];
                let entry = self.client.lookup(self.dir(dir as u8)?, name, 18)?;
                self.read_import_member(entry, id, 0o100600, next, work)?;
                self.contents[id - 1] = next;
            }
            if !records.is_empty() {
                return Err(Error::Invalid);
            }
        }
        work.fill(0);
        let tmp = self
            .import_volatile(ROOT, b"tmp", true)
            .map_err(Error::Remote)?;
        self.namespace
            .snapshot_complete(tmp)
            .map_err(Error::Remote)?;
        let shell = self
            .import_volatile(BIN, b"sh", false)
            .map_err(Error::Remote)?;
        self.namespace
            .update(shell, 0, 0o700)
            .map_err(Error::Remote)?;
        self.ready = true;
        Ok(())
    }
    #[cfg(not(fs_package_import))]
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
        self.contents = [&[]; assets::COUNT];
        #[cfg(fs_package_import)]
        {
            self.installed = &[];
        }
        self.ready = false;
        Ok(())
    }
    pub fn clean_scratch(&self) -> bool {
        #[cfg(fs_package_import)]
        return !self.scratch_exists && self.scratch.iter().all(|s| s.node == u8::MAX);
        #[cfg(not(fs_package_import))]
        {
            !self.scratch_exists && !self.existing.iter().any(|v| *v)
        }
    }

    #[cfg(not(fs_package_import))]
    fn scratch_index(n: u8) -> Result<usize, i64> {
        if (SCRATCH_START..COMMAND_START).contains(&n) {
            Ok((n - SCRATCH_START) as usize)
        } else {
            Err(-30)
        }
    }
    #[cfg(not(fs_package_import))]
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
    #[cfg(not(fs_package_import))]
    pub fn directory(n: u8) -> bool {
        n <= PRIVATE
    }
    #[cfg(not(fs_package_import))]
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
        #[cfg(fs_package_import)]
        return self.namespace.path(n, out);
        #[cfg(not(fs_package_import))]
        {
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
    }
    #[cfg(not(fs_package_import))]
    pub fn child(&self, p: u8, name: &[u8]) -> Result<u8, i64> {
        #[cfg(fs_package_import)]
        return self.namespace.child(p, name);
        #[cfg(not(fs_package_import))]
        {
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
    }
    pub fn resolve(&mut self, dir: u8, path: &[u8]) -> Result<u8, i64> {
        #[cfg(fs_package_import)]
        return self.import_resolve(dir, path);
        #[cfg(not(fs_package_import))]
        {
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
    }
    fn split<'a>(&mut self, dir: u8, path: &'a [u8]) -> Result<(u8, &'a [u8]), i64> {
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
        #[cfg(fs_package_import)]
        return self.import_mkdir(dir, path, mode);
        #[cfg(not(fs_package_import))]
        {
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
        #[cfg(fs_package_import)]
        return self.import_open(dir, path, flags, mode);
        #[cfg(not(fs_package_import))]
        {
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
                #[cfg(fs_package_import)]
                physical: None,
            })
        }
    }
    pub fn unlink(&mut self, dir: u8, path: &[u8], directory: bool) -> Result<(), i64> {
        #[cfg(fs_package_import)]
        return self.import_unlink(dir, path, directory);
        #[cfg(not(fs_package_import))]
        {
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
    }
    pub fn write(&mut self, open: Open, offset: u64, data: &[u8]) -> Result<u64, i64> {
        #[cfg(fs_package_import)]
        return self.import_write(open, offset, data);
        #[cfg(not(fs_package_import))]
        {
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
    }
    pub fn metadata(&self, n: u8) -> [u8; 112] {
        #[cfg(fs_package_import)]
        return self.import_meta(n);
        #[cfg(not(fs_package_import))]
        {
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
    }
    #[cfg(not(fs_package_import))]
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
    pub fn getdents(&mut self, dir: u8, offset: u64, out: &mut [u8]) -> Result<(usize, u64), i64> {
        #[cfg(fs_package_import)]
        return self.import_getdents(dir, offset, out);
        #[cfg(not(fs_package_import))]
        {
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
        #[cfg(fs_package_import)]
        return self.import_read(h, off, n, out);
        #[cfg(not(fs_package_import))]
        {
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
    }
    fn size(&mut self, h: Open) -> Result<u64, Error> {
        Ok(word(&self.metadata(h.node), 0))
    }
    fn close(&mut self, open: Open) -> Result<(), Error> {
        #[cfg(fs_package_import)]
        return self.import_close(open);
        #[cfg(not(fs_package_import))]
        {
            let _ = open;
            Ok(())
        }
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

#[cfg(all(test, not(fs_package_import)))]
#[path = "query-store-tests.rs"]
mod tests;

#[cfg(fs_package_import)]
impl<T: Channel> Source<T> {
    fn import_write_path(&self, node: u8) -> Result<(), i64> {
        let mut path = [0; 256];
        let n = self.namespace.path(node, &mut path)?;
        self.import_writable(&path[..n - 1])
    }
    fn import_completed(
        &mut self,
        result: Result<filesystem_client::MutationCompletion, filesystem_client::MutationFailure>,
    ) -> Result<(), i64> {
        let receipt = result.map_err(|failure| error(failure.error))?;
        if receipt.txg != 0 {
            self.import_mutations = self.import_mutations.checked_add(1).ok_or(-28)?;
        }
        Ok(())
    }
    fn import_open(&mut self, dir: u8, path: &[u8], flags: u64, mode: u64) -> Result<Open, i64> {
        if flags & !255 != 0
            || flags & 3 == 0
            || flags & 8 != 0 && flags & 4 == 0
            || flags & (128 | 4) == (128 | 4)
            || mode & !0o777 != 0
            || flags & (16 | 32) != 0 && flags & 2 == 0
        {
            return Err(-22);
        }
        let write = flags & 2 != 0;
        let node = match self.import_resolve(dir, path) {
            Ok(_) if flags & 12 == 12 => return Err(-17),
            Ok(id) => id,
            Err(-2) if flags & 4 != 0 => {
                let (parent, name) = self.split(dir, path)?;
                self.namespace.check_insert(parent, name)?;
                let meta = self.namespace.metadata(parent)?;
                if meta.volatile {
                    let mut parent_path = [0; 256];
                    let n = self.namespace.path(parent, &mut parent_path)? - 1;
                    if !parent_path[..n].starts_with(b"/tmp/pkg-mgr-state.")
                        || n != 25
                        || name.len() > 64
                        || mode != 0o600
                    {
                        return Err(-13);
                    }
                    let index = self
                        .scratch
                        .iter()
                        .position(|s| s.node == u8::MAX)
                        .ok_or(-28)?;
                    let id = self.import_volatile(parent, name, false)?;
                    self.scratch[index] = Scratch {
                        node: id,
                        start: self.import_scratch_end() as u16,
                        length: 0,
                        opens: 0,
                    };
                    id
                } else {
                    self.import_target(parent, name)?;
                    let lease = self.import_acquire(parent, 31)?;
                    let result = self
                        .client
                        .namespace(lease.0, NamespaceMutation::Create(name));
                    self.import_completed(result)?;
                    let rights = if write { 22 } else { 18 };
                    let entry = self.client.lookup(lease.0, name, rights).map_err(error)?;
                    self.import_release(lease)?;
                    let observed = if entry.kind == Kind::File && entry.size == 0 {
                        self.import_observe(parent, name, entry)
                    } else {
                        Err(-5)
                    };
                    return match observed {
                        Ok(node) => Ok(Open {
                            node,
                            read: flags & 1 != 0,
                            write,
                            append: flags & 32 != 0,
                            physical: Some(entry.handle),
                        }),
                        Err(code) => {
                            self.client.close(entry.handle).map_err(error)?;
                            Err(code)
                        }
                    };
                }
            }
            Err(code) => return Err(code),
        };
        let meta = self.namespace.metadata(node)?;
        if meta.directory && write {
            return Err(-21);
        }
        if flags & 128 != 0 && !meta.directory {
            return Err(-20);
        }
        if meta.volatile && !meta.directory {
            let index = self.import_scratch(node)?;
            if write && flags & 16 != 0 {
                self.import_scratch_resize(index, 0)?;
            }
            self.scratch[index].opens = self.scratch[index].opens.checked_add(1).ok_or(-24)?;
            return Ok(Open {
                node,
                read: flags & 1 != 0,
                write,
                append: flags & 32 != 0,
                physical: None,
            });
        }
        if write {
            self.import_write_path(node)?;
            if flags & 16 != 0 && meta.size != 0 {
                if self.payload.phase() != 8 || meta.size != 2 {
                    return Err(-95);
                }
                let lease = self.import_acquire(node, 18)?;
                let work: &mut [u8; 4096] = (&mut self.bytes[..4096]).try_into().map_err(|_| -5)?;
                let n = self.client.read(lease.0, 0, 3, work).map_err(error)?;
                if n != 2 || &work[..n] != b"6\n" {
                    return Err(-5);
                }
                self.import_release(lease)?;
            }
        }
        let cached = self.cache_nodes.contains(&node);
        let physical = if meta.directory || meta.volatile || cached {
            None
        } else {
            let lease = self.import_acquire(node, if write { 22 } else { 18 })?;
            lease.1.then_some(lease.0)
        };
        Ok(Open {
            node,
            read: flags & 1 != 0,
            write,
            append: flags & 32 != 0,
            physical,
        })
    }
    pub fn raw_metadata(&mut self, node: u8, held: Option<Handle>) -> Result<[u8; 112], i64> {
        let expected = self.namespace.metadata(node)?;
        if expected.volatile {
            return Ok(self.import_meta(node));
        }
        if let Some(index) = self.cache_nodes[..INSTALLED_RECORD]
            .iter()
            .position(|id| *id == node)
        {
            return Ok(self.cache_meta[index]);
        }
        let mut raw = [0; 112];
        let lease = match held {
            Some(handle) => (handle, false),
            None => self.import_acquire_into(node, 18, Some(&mut raw))?,
        };
        // A new non-boot lease just observed this exact held object's metadata.
        // No persistent mutation occurs between that check and this use. A
        // caller-held or boot handle still needs its own fresh observation.
        let result = if held.is_none() && lease.1 {
            Ok((expected.object, expected.generation))
        } else {
            self.client
                .import_metadata(lease.0)
                .map(|(fresh, object, generation)| {
                    raw = fresh;
                    (object, generation)
                })
                .map_err(error)
        };
        self.import_release(lease)?;
        let (object, generation) = result?;
        if object != expected.object
            || generation != expected.generation
            || ((word(&raw, 1) & 0o170000) == 0o040000) != expected.directory
            || node != ROOT && (word(&raw, 3) != 1000 || word(&raw, 4) != 1000)
        {
            return Err(-5);
        }
        self.namespace.update(
            node,
            u32::try_from(word(&raw, 0)).map_err(|_| -27)?,
            (word(&raw, 1) & 0o777) as u16,
        )?;
        Ok(raw)
    }
    pub fn is_directory(&self, id: u8) -> bool {
        self.namespace.metadata(id).is_ok_and(|m| m.directory)
    }
    fn import_observe(
        &mut self,
        parent: u8,
        name: &[u8],
        entry: filesystem_client::Entry,
    ) -> Result<u8, i64> {
        let (raw, object, generation) = self.client.import_metadata(entry.handle).map_err(error)?;
        if word(&raw, 0) != entry.size || word(&raw, 3) != 1000 || word(&raw, 4) != 1000 {
            return Err(-5);
        }
        self.namespace.observe(
            parent,
            name,
            import_namespace::Metadata {
                object,
                generation,
                size: u32::try_from(entry.size).map_err(|_| -27)?,
                mode: (word(&raw, 1) & 0o777) as u16,
                directory: entry.kind == Kind::Directory,
                volatile: false,
            },
        )
    }
    // Boot directory handles remain held. Every other lease belongs to this
    // operation or one actual open description, never the namespace inventory.
    fn import_acquire(&mut self, id: u8, rights: u8) -> Result<(Handle, bool), i64> {
        self.import_acquire_into(id, rights, None)
    }
    // Only a newly owned lease writes the optional destination, after the
    // complete metadata reply and object/generation check. Boot grants return
    // owned=false without a receipt; no observation is retained across calls.
    fn import_acquire_into(
        &mut self,
        id: u8,
        rights: u8,
        metadata: Option<&mut [u8; 112]>,
    ) -> Result<(Handle, bool), i64> {
        let expected = self.namespace.metadata(id)?;
        if expected.volatile {
            return Err(-9);
        }
        if id <= PACKAGES {
            return self.dir(id).map(|h| (h, false)).map_err(error);
        }
        let mut path = [0; 256];
        let n = self.namespace.path(id, &mut path)?;
        let mut ancestor = self.namespace.parent(id)?;
        while ancestor > PACKAGES {
            ancestor = self.namespace.parent(ancestor)?;
        }
        let mut prefix = [0; 256];
        let prefix_len = self.namespace.path(ancestor, &mut prefix)? - 1;
        let mut current = self.dir(ancestor).map_err(error)?;
        let mut owned = false;
        let parts = path[prefix_len..n - 1]
            .split(|c| *c == b'/')
            .filter(|p| !p.is_empty());
        let count = parts.clone().count();
        for (i, name) in parts.enumerate() {
            let next = self.client.lookup(
                current,
                name,
                if i + 1 == count {
                    rights
                } else {
                    19 | (rights & 12)
                },
            );
            if owned {
                self.client.close(current).map_err(error)?;
            }
            let entry = next.map_err(error)?;
            current = entry.handle;
            owned = true;
        }
        let checked = self.client.import_metadata(current).map_err(error);
        let valid = checked.as_ref().is_ok_and(|(_, object, generation)| {
            *object == expected.object && *generation == expected.generation
        });
        if !valid {
            if owned {
                self.client.close(current).map_err(error)?;
            }
            return Err(checked.err().unwrap_or(-9));
        }
        if let Some(out) = metadata {
            *out = checked?.0;
        }
        Ok((current, owned))
    }
    fn import_release(&mut self, lease: (Handle, bool)) -> Result<(), i64> {
        if lease.1 {
            self.client.close(lease.0).map_err(error)?;
        }
        Ok(())
    }
    fn import_resolve(&mut self, cwd: u8, path: &[u8]) -> Result<u8, i64> {
        if path.is_empty() {
            return Err(-2);
        }
        if path.len() > 255 || path.contains(&0) {
            return Err(-22);
        }
        let mut current = if path[0] == b'/' { ROOT } else { cwd };
        for name in path.split(|c| *c == b'/').filter(|p| !p.is_empty()) {
            match self.namespace.child(current, name) {
                Ok(id) => current = id,
                Err(-2) => {
                    if current == BIN && COMMANDS.contains(&name) {
                        current = self.cache_nodes[4];
                        if current == u8::MAX {
                            return Err(-2);
                        }
                        continue;
                    }
                    if self.namespace.metadata(current)?.volatile {
                        return Err(-2);
                    }
                    let parent = self.import_acquire(current, 19)?;
                    let result = self.client.lookup(parent.0, name, 18).map_err(error);
                    self.import_release(parent)?;
                    let entry = result?;
                    let observed = self.import_observe(current, name, entry);
                    self.client.close(entry.handle).map_err(error)?;
                    current = observed?;
                }
                Err(code) => return Err(code),
            }
        }
        if path.ends_with(b"/") && !self.is_directory(current) {
            return Err(-20);
        }
        Ok(current)
    }
}

#[cfg(not(fs_package_import))]
impl<T: Channel> Source<T> {
    pub fn is_directory(&self, id: u8) -> bool {
        Self::directory(id)
    }
}

#[cfg(fs_package_import)]
impl<T: Channel> Source<T> {
    fn import_scratch(&self, node: u8) -> Result<usize, i64> {
        self.scratch.iter().position(|s| s.node == node).ok_or(-9)
    }
    fn import_scratch_end(&self) -> usize {
        self.scratch
            .iter()
            .filter(|s| s.node != u8::MAX)
            .map(|s| usize::from(s.start) + usize::from(s.length))
            .max()
            .unwrap_or(0)
    }
    fn import_scratch_resize(&mut self, index: usize, length: usize) -> Result<(), i64> {
        let old = usize::from(self.scratch[index].length);
        let start = usize::from(self.scratch[index].start);
        let end = self.import_scratch_end();
        let new_end = end
            .checked_sub(old)
            .and_then(|n| n.checked_add(length))
            .filter(|n| *n <= self.bytes.len())
            .ok_or(-28)?;
        self.bytes.copy_within(start + old..end, start + length);
        for (i, slot) in self.scratch.iter_mut().enumerate() {
            if i != index && slot.node != u8::MAX && usize::from(slot.start) >= start + old {
                slot.start = (usize::from(slot.start) + length - old) as u16;
            }
        }
        if length > old {
            self.bytes[start + old..start + length].fill(0);
        }
        self.bytes[new_end..end.max(new_end)].fill(0);
        self.scratch[index].length = length as u16;
        let meta = self.namespace.metadata(self.scratch[index].node)?;
        self.namespace
            .update(self.scratch[index].node, length as u32, meta.mode)
    }
    fn import_scratch_collect(&mut self, index: usize) -> Result<(), i64> {
        let slot = self.scratch[index];
        if slot.opens == 0 && !self.namespace.attached(slot.node)? {
            self.import_scratch_resize(index, 0)?;
            self.scratch[index] = Scratch::EMPTY;
        }
        Ok(())
    }
    fn import_volatile(&mut self, parent: u8, name: &[u8], directory: bool) -> Result<u8, i64> {
        self.namespace.observe(
            parent,
            name,
            import_namespace::Metadata {
                object: 0,
                generation: 0,
                size: 0,
                mode: if directory { 0o700 } else { 0o600 },
                directory,
                volatile: true,
            },
        )
    }
    fn import_target(&self, parent: u8, name: &[u8]) -> Result<(), i64> {
        let mut path = [0u8; 256];
        let n = self.namespace.path(parent, &mut path)? - 1;
        let at = if n == 1 {
            n
        } else {
            path[n] = b'/';
            n + 1
        };
        let end = at
            .checked_add(name.len())
            .filter(|n| *n <= 255)
            .ok_or(-36)?;
        path[at..end].copy_from_slice(name);
        self.import_writable(&path[..end])
    }
    fn import_writable(&self, path: &[u8]) -> Result<(), i64> {
        let under = |prefix: &[u8]| {
            path == prefix
                || path
                    .strip_prefix(prefix)
                    .is_some_and(|r| r.starts_with(b"/"))
        };
        let token = |rest: &[u8]| {
            rest.len() >= 6
                && rest[..6].iter().all(u8::is_ascii_alphanumeric)
                && (rest.len() == 6 || rest[6] == b'/')
        };
        match self.payload.phase() {
            4 if path.strip_prefix(b"/pkg/.binary-work.").is_some_and(token)
                || path == b"/pkg/stage"
                || under(b"/pkg/stage/bytecount")
                || path
                    .strip_prefix(b"/pkg/state/packages/.pending.")
                    .is_some_and(|r| r.len() == 6 && token(r))
                || path == b"/pkg/state/packages/bytecount.tsv" =>
            {
                Ok(())
            }
            8 if path == b"/pkg/output" => Ok(()),
            _ => Err(-30),
        }
    }
    fn import_mkdir(&mut self, dir: u8, path: &[u8], mode: u64) -> Result<(), i64> {
        if mode != 0o700 {
            return Err(-13);
        }
        let (parent, name) = self.split(dir, path)?;
        self.namespace.check_insert(parent, name)?;
        let meta = self.namespace.metadata(parent)?;
        if meta.volatile {
            if self.namespace.parent(parent)? != ROOT
                || self.namespace.name(parent)? != b"tmp"
                || !name.starts_with(b"pkg-mgr-state.")
                || name.len() != 20
                || !name[14..].iter().all(u8::is_ascii_alphanumeric)
            {
                return Err(-13);
            }
            if self.scratch_exists {
                return Err(-28);
            }
            let id = self.import_volatile(parent, name, true)?;
            self.namespace.snapshot_complete(id)?;
            self.scratch_exists = true;
            return Ok(());
        }
        self.import_target(parent, name)?;
        let lease = self.import_acquire(parent, 31)?;
        let result = self
            .client
            .namespace(lease.0, NamespaceMutation::MakeDirectory(name));
        self.import_completed(result)?;
        let entry = self.client.lookup(lease.0, name, 19).map_err(error)?;
        self.import_release(lease)?;
        let observed = self.import_observe(parent, name, entry);
        self.client.close(entry.handle).map_err(error)?;
        observed.map(|_| ())
    }
    fn import_unlink(&mut self, dir: u8, path: &[u8], directory: bool) -> Result<(), i64> {
        let node = self.import_resolve(dir, path)?;
        let meta = self.namespace.metadata(node)?;
        if directory != meta.directory {
            return Err(if directory { -20 } else { -21 });
        }
        if directory {
            /* Validate the actual directory is empty before detach. */
            self.namespace.check_remove(node)?;
        }
        if meta.volatile {
            self.namespace.removed(node)?;
            if directory {
                self.scratch_exists = false;
            } else {
                let index = self.import_scratch(node)?;
                self.import_scratch_collect(index)?;
            }
            return Ok(());
        }
        self.import_write_path(node)?;
        let parent = self.namespace.parent(node)?;
        let mut name = [0u8; 255];
        let n = self.namespace.name(node)?.len();
        name[..n].copy_from_slice(self.namespace.name(node)?);
        let lease = self.import_acquire(parent, 31)?;
        let result = self.client.namespace(
            lease.0,
            if directory {
                NamespaceMutation::RemoveDirectory(&name[..n])
            } else {
                NamespaceMutation::Remove(&name[..n])
            },
        );
        self.import_completed(result)?;
        self.import_release(lease)?;
        self.namespace.removed(node)
    }
    fn import_write(&mut self, open: Open, offset: u64, data: &[u8]) -> Result<u64, i64> {
        if !open.write {
            return Err(-9);
        }
        let meta = self.namespace.metadata(open.node)?;
        if meta.directory {
            return Err(-21);
        }
        let start = if open.append {
            u64::from(meta.size)
        } else {
            offset
        };
        let end = start
            .checked_add(data.len() as u64)
            .filter(|n| *n <= u64::from(u32::MAX))
            .ok_or(-27)?;
        if meta.volatile {
            let index = self.import_scratch(open.node)?;
            let size = usize::try_from(end.max(u64::from(meta.size))).map_err(|_| -27)?;
            self.import_scratch_resize(index, size)?;
            let at = usize::from(self.scratch[index].start) + start as usize;
            self.bytes[at..at + data.len()].copy_from_slice(data);
        } else if !data.is_empty() {
            if self.payload.phase() == 8
                && (start != 0 || data != b"6\n" || !matches!(meta.size, 0 | 2))
            {
                return Err(-13);
            }
            let handle = open.physical.ok_or(-9)?;
            let result = self.client.write(handle, start, data);
            self.import_completed(result)?;
            self.namespace
                .update(open.node, meta.size.max(end as u32), meta.mode)?;
        }
        Ok(end)
    }
    fn import_read(
        &mut self,
        open: Open,
        offset: u64,
        n: usize,
        out: &mut [u8; 4096],
    ) -> Result<usize, Error> {
        if n > out.len() {
            return Err(Error::Invalid);
        }
        if let Some(handle) = open.physical {
            return self.client.read(handle, offset, n, out);
        }
        let meta = self.namespace.metadata(open.node).map_err(Error::Remote)?;
        let bytes = if let Some(index) = self.cache_nodes.iter().position(|id| *id == open.node) {
            if index == 16 && self.payload.phase() == 8 {
                self.installed
            } else {
                self.contents[index]
            }
        } else if meta.volatile && !meta.directory {
            let index = self.import_scratch(open.node).map_err(Error::Remote)?;
            let slot = self.scratch[index];
            &self.bytes[usize::from(slot.start)..][..usize::from(slot.length)]
        } else {
            return Err(Error::Remote(if meta.directory { -21 } else { -9 }));
        };
        let at = usize::try_from(offset)
            .unwrap_or(usize::MAX)
            .min(bytes.len());
        let count = n.min(bytes.len() - at);
        out[..count].copy_from_slice(&bytes[at..at + count]);
        Ok(count)
    }
    fn import_close(&mut self, open: Open) -> Result<(), Error> {
        if let Some(handle) = open.physical {
            return self.client.close(handle);
        }
        if let Ok(index) = self.import_scratch(open.node) {
            self.scratch[index].opens = self.scratch[index]
                .opens
                .checked_sub(1)
                .ok_or(Error::Protocol)?;
            self.import_scratch_collect(index).map_err(Error::Remote)?;
        }
        Ok(())
    }
    fn import_meta(&self, node: u8) -> [u8; 112] {
        let mut raw = [0; 112];
        if let Ok(meta) = self.namespace.metadata(node) {
            put(&mut raw, 0, u64::from(meta.size));
            put(
                &mut raw,
                1,
                u64::from(meta.mode) | if meta.directory { 0o040000 } else { 0o100000 },
            );
            put(&mut raw, 2, self.namespace.links(node).unwrap_or(0));
            put(&mut raw, 3, 1000);
            put(&mut raw, 4, 1000);
        }
        raw
    }
    pub fn snapshot_directory(&mut self, dir: u8, work: &mut [u8; 4096]) -> Result<(), i64> {
        let meta = self.namespace.metadata(dir)?;
        if !meta.directory {
            return Err(-20);
        }
        if meta.volatile {
            return self.namespace.snapshot_complete(dir);
        }
        // These phases hold the only session and the engine forbids persistent
        // mutation. Reuse the directory identities from the complete snapshot.
        if matches!(self.payload.phase(), 5..=7) && self.namespace.has_complete_snapshot(dir)? {
            return Ok(());
        }
        let lease = self.import_acquire(dir, 19)?;
        let result = self.client.query_directory(lease.0, work).map_err(error);
        let n = result?;
        let count = u32::from_le_bytes(work[..4].try_into().unwrap()) as usize;
        if count > 16 {
            return Err(-5);
        }
        let mut ids = [u8::MAX; 16];
        let mut at = 8;
        for id in ids.iter_mut().take(count) {
            let length = u16::from_le_bytes(work[at..at + 2].try_into().unwrap()) as usize;
            let dtype = work[at + 2];
            let end = at + 4 + length;
            if end > n || !matches!(dtype, 4 | 8) {
                return Err(-5);
            }
            let entry = self
                .client
                .lookup(lease.0, &work[at + 4..end], 18)
                .map_err(error)?;
            if (entry.kind == Kind::Directory) != (dtype == 4) {
                return Err(-5);
            }
            let observed = self.import_observe(dir, &work[at + 4..end], entry);
            self.client.close(entry.handle).map_err(error)?;
            *id = observed?;
            at = end;
        }
        self.import_release(lease)?;
        self.namespace.snapshot_observed(dir, &ids[..count])
    }
    fn import_getdents(
        &mut self,
        dir: u8,
        offset: u64,
        out: &mut [u8],
    ) -> Result<(usize, u64), i64> {
        self.namespace.getdents(dir, offset, out)
    }
    pub fn chmod(&mut self, dir: u8, path: &[u8], mode: u64) -> Result<(), i64> {
        if !matches!(mode, 0o644 | 0o755) {
            return Err(-13);
        }
        let node = self.import_resolve(dir, path)?;
        self.import_write_path(node)?;
        let lease = self.import_acquire(node, 22)?;
        let result = self.client.import_mode(lease.0, mode as u16);
        self.import_completed(result)?;
        self.import_release(lease)?;
        let meta = self.namespace.metadata(node)?;
        self.namespace.update(node, meta.size, mode as u16)
    }
    pub fn rename(&mut self, from_dir: u8, from: &[u8], to_dir: u8, to: &[u8]) -> Result<(), i64> {
        let node = self.import_resolve(from_dir, from)?;
        let (parent, name) = self.split(to_dir, to)?;
        let meta = self.namespace.metadata(node)?;
        if meta.volatile {
            if meta.directory
                || self.namespace.parent(node)? != parent
                || !self.namespace.metadata(parent)?.volatile
            {
                return Err(-13);
            }
            match self.import_resolve(to_dir, to) {
                Ok(id) if id == node => return Ok(()),
                Ok(id) => {
                    let old = self.namespace.metadata(id)?;
                    if old.directory || !old.volatile {
                        return Err(-13);
                    }
                    self.namespace.check_remove(id)?;
                    // Both names already exist in the arena. The no-replace
                    // ledger rename cannot allocate or fail after this detach.
                    self.namespace.removed(id)?;
                    let index = self.import_scratch(id)?;
                    self.import_scratch_collect(index)?;
                }
                Err(-2) => {
                    self.namespace.check_rename(node, parent, name)?;
                }
                Err(code) => return Err(code),
            }
            return self.namespace.renamed(node, parent, name);
        }
        self.import_write_path(node)?;
        self.import_target(parent, name)?;
        match self.import_resolve(to_dir, to) {
            Err(-2) => (),
            Ok(_) => return Err(-17),
            Err(e) => return Err(e),
        }
        self.namespace.check_rename(node, parent, name)?;
        let source_parent = self.namespace.parent(node)?;
        let mut source_name = [0; 255];
        let length = self.namespace.name(node)?.len();
        source_name[..length].copy_from_slice(self.namespace.name(node)?);
        let source = self.import_acquire(source_parent, 31)?;
        let destination = self.import_acquire(parent, 31)?;
        let child = self.import_acquire(node, 18)?;
        let result = self.client.import_rename(
            source.0,
            &source_name[..length],
            destination.0,
            name,
            child.0,
        );
        self.import_completed(result)?;
        self.import_release(child)?;
        self.import_release(destination)?;
        self.import_release(source)?;
        self.namespace.renamed(node, parent, name)
    }
}

#[cfg(fs_package_import)]
#[repr(C, align(16))]
struct DigestState([u64; 16]);
#[cfg(fs_package_import)]
unsafe extern "C" {
    fn aether_query_sha256_init(state: *mut DigestState);
    fn aether_query_sha256_update(state: *mut DigestState, input: *const u8, n: usize);
    fn aether_query_sha256_final(state: *mut DigestState, out: *mut [u8; 32]);
}
#[cfg(fs_package_import)]
impl<T: Channel> Source<T> {
    fn verify_import_file(
        &mut self,
        path: &[u8],
        member: usize,
        permissions: u16,
        work: &mut [u8; 4096],
    ) -> Result<(), Error> {
        let node = self.import_resolve(ROOT, path).map_err(Error::Remote)?;
        let expected = self.payload.member(member).map_err(|_| Error::Invalid)?;
        let meta = self.namespace.metadata(node).map_err(Error::Remote)?;
        if meta.directory
            || meta.volatile
            || meta.size as usize != expected.length
            || meta.mode != permissions
        {
            return Err(Error::Protocol);
        }
        let mut raw = [0; 112];
        let lease = self
            .import_acquire_into(node, 18, Some(&mut raw))
            .map_err(Error::Remote)?;
        if !lease.1 {
            raw = self.client.import_metadata(lease.0)?.0;
        }
        if word(&raw, 0) != expected.length as u64
            || word(&raw, 1) != u64::from(permissions) | 0o100000
            || word(&raw, 2) != 1
            || word(&raw, 3) != 1000
            || word(&raw, 4) != 1000
        {
            return Err(Error::Protocol);
        }
        let mut state = DigestState([0u64; 16]);
        // SAFETY: opaque state has the documented 128-byte capacity and alignment;
        // only these exclusive updates use it before final clears it.
        unsafe { aether_query_sha256_init(&mut state) };
        let mut at = 0;
        while at < expected.length {
            let count = (expected.length - at).min(work.len());
            if self.client.read(lease.0, at as u64, count, work)? != count {
                return Err(Error::Protocol);
            }
            // SAFETY: this initialized prefix is disjoint from the hash state.
            unsafe { aether_query_sha256_update(&mut state, work.as_ptr(), count) };
            at += count;
        }
        if self.client.read(lease.0, at as u64, 1, work)? != 0 {
            return Err(Error::Protocol);
        }
        let mut digest = [0u8; 32];
        // SAFETY: final consumes the initialized state into a disjoint digest.
        unsafe { aether_query_sha256_final(&mut state, &mut digest) };
        self.import_release(lease).map_err(Error::Remote)?;
        if &digest != expected.digest {
            return Err(Error::Protocol);
        }
        Ok(())
    }
    pub fn verify_import_outcome(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        let phase = self.payload.phase();
        if !self.ready
            || !self.clean_scratch()
            || !(4..=8).contains(&phase)
            || (phase == 4 && !(1..=80).contains(&self.import_mutations))
            || ((5..=7).contains(&phase) && self.import_mutations != 0)
            || (phase == 8 && !matches!(self.import_mutations, 1 | 2))
        {
            return Err(Error::Invalid);
        }
        if phase == 4 {
            self.verify_import_file(
                b"/pkg/state/packages/bytecount.tsv", INSTALLED_RECORD, 0o600, work,
            )?;
            // Check durable publication here. The read-only verify command
            // performs its own complete stage comparison on the reopened disk.
            self.verify_import_file(
                b"/pkg/stage/bytecount/usr/local/bin/bytecount", 17, 0o755, work,
            )?;
            self.verify_import_file(
                b"/pkg/stage/bytecount/usr/local/share/licenses/bytecount/LICENSE", 18, 0o644, work,
            )?;
            self.snapshot_directory(PKG, work).map_err(Error::Remote)?;
            if self.namespace.child_prefix(PKG, b".binary-work.") {
                return Err(Error::Protocol);
            }
        }
        if phase == 8 {
            let node = self
                .import_resolve(ROOT, b"/pkg/output")
                .map_err(Error::Remote)?;
            let meta = self.namespace.metadata(node).map_err(Error::Remote)?;
            if meta.directory || meta.mode != 0o600 || meta.size != 2 {
                return Err(Error::Protocol);
            }
            let lease = self.import_acquire(node, 18).map_err(Error::Remote)?;
            if self.client.read(lease.0, 0, 3, work)? != 2 || &work[..2] != b"6\n" {
                return Err(Error::Protocol);
            }
            self.import_release(lease).map_err(Error::Remote)?;
        }
        work.fill(0);
        Ok(self.import_mutations)
    }
}

#[cfg(all(test, fs_package_import))]
mod import_tests {
    extern crate std;
    use self::std::{boxed::Box, vec};
    use super::*;
    use filesystem_service::Message;

    struct Wire(u8);
    impl Channel for Wire {
        fn send(&mut self, _: &Message) -> Result<(), i64> {
            panic!("volatile operation sent backend work")
        }
        fn receive(&mut self, out: &mut Message) -> Result<(), i64> {
            assert!(self.0 < 2);
            self.0 += 1;
            out.fill(0);
            out[..8].copy_from_slice(filesystem_service::MAGIC);
            put(out, 2, 1);
            put(out, 3, u64::from(self.0));
            put(out, 4, 1);
            Ok(())
        }
        fn close(&mut self) -> [i64; 2] {
            [0; 2]
        }
    }
    fn test_payload_bytes(phase: u8) -> std::vec::Vec<u8> {
        let lengths = [
            4u32, 19, 0, 18531, 4, 9717, 4422, 41089, 3101, 1757, 519, 1, 1, 1, 1, 0, 4, 1286, 6,
        ];
        let mut raw = vec![0; assets::HEADER];
        raw[..8].copy_from_slice(b"AEPQ0002");
        for (at, value) in [(8, 2u32), (12, u32::from(phase)), (16, 19), (20, 2048)] {
            raw[at..at + 4].copy_from_slice(&value.to_le_bytes());
        }
        for (i, length) in lengths.into_iter().enumerate() {
            let id = i + 1;
            let at = id * 64;
            for (offset, value) in [
                (0, id as u32),
                (4, if matches!(id, 1 | 5) { 0o700u32 } else { 0o600 }),
                (8, length),
            ] {
                raw[at + offset..at + offset + 4].copy_from_slice(&value.to_le_bytes());
            }
        }
        raw
    }
    fn test_payload(phase: u8) -> Payload<'static> {
        Payload::parse(
            Box::leak(test_payload_bytes(phase).into_boxed_slice()),
            phase,
        )
        .unwrap()
    }
    fn source_for_phase(phase: u8) -> Box<Source<Wire>> {
        let payload = test_payload(phase);
        let mut slot = Box::<Source<Wire>>::new_uninit();
        // SAFETY: initialize every field in final aligned storage before publication.
        unsafe {
            Source::initialize(slot.as_mut_ptr(), payload);
            core::ptr::addr_of_mut!((*slot.as_mut_ptr()).client)
                .write(Client::connect_home(Wire(0), 1).unwrap());
        }
        // SAFETY: all Source fields have been written exactly once.
        let mut source = unsafe { slot.assume_init() };
        source.import_volatile(ROOT, b"tmp", true).unwrap();
        source.ready = true;
        source
    }
    fn source() -> Box<Source<Wire>> {
        source_for_phase(4)
    }
    #[test]
    fn import_only_readers_reuse_a_complete_persistent_directory_snapshot() {
        for phase in 4..=8 {
            let mut source = source_for_phase(phase);
            let dir = source.namespace.observe(ROOT, b"persisted", import_namespace::Metadata {
                object: 42,
                generation: 7,
                size: 0,
                mode: 0o700,
                directory: true,
                volatile: false,
            }).unwrap();
            let mut work = [0; 4096];
            // The fixture has no backend directory handles. A first snapshot
            // must ask the backend instead of claiming completeness.
            assert!(source.snapshot_directory(dir, &mut work).is_err());
            source.namespace.snapshot_observed(dir, &[]).unwrap();
            for _ in 0..2 {
                assert_eq!(source.snapshot_directory(dir, &mut work).is_ok(), matches!(phase, 5..=7));
            }
        }
    }
    #[test]
    fn import_reader_record_opens_use_verified_bytes_without_a_backend_lease() {
        let mut source = source_for_phase(5);
        let node = source.namespace.observe(ROOT, b"record", import_namespace::Metadata {
            object: 42,
            generation: 7,
            size: 3,
            mode: 0o600,
            directory: false,
            volatile: false,
        }).unwrap();
        source.cache_nodes[INSTALLED_RECORD - 1] = node;
        source.contents[INSTALLED_RECORD - 1] = b"row";
        put(&mut source.cache_meta[INSTALLED_RECORD - 1], 0, 3);
        let handle = source.open(ROOT, b"record", 1, 0).unwrap();
        assert!(handle.physical.is_none());
        let mut work = [0; 4096];
        assert_eq!(source.read(handle, 0, 3, &mut work), Ok(3));
        assert_eq!(&work[..3], b"row");
        assert_eq!(word(&source.raw_metadata(node, None).unwrap(), 0), 3);
        assert!(matches!(source.open(ROOT, b"record", 2, 0), Err(-30)));
        source.close(handle).unwrap();
    }
    fn private(source: &mut Source<Wire>) -> u8 {
        source
            .mkdir(ROOT, b"/tmp/pkg-mgr-state.Ab12Cd", 0o700)
            .unwrap();
        source.resolve(ROOT, b"/tmp/pkg-mgr-state.Ab12Cd").unwrap()
    }
    #[test]
    fn import_pool_keeps_detached_fd_identity_and_replacement_bytes() {
        let mut source = source();
        let dir = private(&mut source);
        let first = source.open(dir, b"rows", 7, 0o600).unwrap();
        source.write(first, 0, b"old").unwrap();
        assert_eq!(word(&source.raw_metadata(first.node, None).unwrap(), 2), 1);
        source.unlink(dir, b"rows", false).unwrap();
        assert_eq!(word(&source.raw_metadata(first.node, None).unwrap(), 2), 0);
        let second = source.open(dir, b"rows", 7, 0o600).unwrap();
        assert_ne!(first.node, second.node);
        source.write(second, 0, b"new").unwrap();
        let sorted = source.open(dir, b"sorted", 7, 0o600).unwrap();
        source.write(sorted, 0, b"published").unwrap();
        source.rename(dir, b"sorted", dir, b"rows").unwrap();
        assert_eq!(source.resolve(dir, b"rows"), Ok(sorted.node));
        let mut work = [0; 4096];
        assert_eq!(source.read(first, 0, 32, &mut work).unwrap(), 3);
        assert_eq!(&work[..3], b"old");
        assert_eq!(source.read(second, 0, 32, &mut work).unwrap(), 3);
        assert_eq!(&work[..3], b"new");
        assert_eq!(source.read(sorted, 0, 32, &mut work).unwrap(), 9);
        assert_eq!(&work[..9], b"published");
        source.close(first).unwrap();
        source.close(second).unwrap();
        source.close(sorted).unwrap();
        source.unlink(dir, b"rows", false).unwrap();
        source
            .unlink(ROOT, b"/tmp/pkg-mgr-state.Ab12Cd", true)
            .unwrap();
        assert!(source.clean_scratch());
    }
    #[test]
    fn import_pool_admits_eleven_files_and_refuses_growth_without_changes() {
        let mut source = source();
        let dir = private(&mut source);
        let mut nodes = [None; 11];
        for (i, slot) in nodes.iter_mut().enumerate() {
            let name = [b'a' + i as u8];
            let open = source.open(dir, &name, 7, 0o600).unwrap();
            source.write(open, 0, &[i as u8; 433]).unwrap();
            *slot = Some(open);
        }
        assert!(matches!(source.open(dir, b"twelfth", 7, 0o600), Err(-28)));
        assert!(matches!(source.open(dir, b"../escape", 7, 0o600), Err(-13)));
        let first = nodes[0].unwrap();
        assert_eq!(source.write(first, 0, &[42; 2048]), Err(-28));
        let mut work = [0; 4096];
        for (i, slot) in nodes.iter_mut().enumerate() {
            let open = slot.take().unwrap();
            assert_eq!(source.read(open, 0, 1000, &mut work).unwrap(), 433);
            assert!(work[..433].iter().all(|n| *n == i as u8));
            source.unlink(dir, &[b'a' + i as u8], false).unwrap();
            source.close(open).unwrap();
        }
        source
            .unlink(ROOT, b"/tmp/pkg-mgr-state.Ab12Cd", true)
            .unwrap();
        assert!(source.clean_scratch());
    }
    // Actual Client framing and Source lease paths; only disk responses are
    // controlled. Boot bindings and operation-local leases remain real Client
    // entries, so request/close counts include their full lifecycle.
    #[derive(Default)]
    struct MetadataDisk {
        replies: std::collections::VecDeque<Message>,
        tokens: std::vec::Vec<u8>,
        lookup: Option<u8>,
        operations: std::vec::Vec<(u64, u8)>,
        listing: std::vec::Vec<u8>,
        listing_error: i64,
        package_object: u64,
        size: u64,
        mode: u64,
        uid: u64,
        object: u64,
        generation: u64,
        fail_metadata: bool,
        fail_close: bool,
        bad_padding: bool,
        closed: usize,
    }
    #[derive(Clone)]
    struct MetadataWire(std::rc::Rc<std::cell::RefCell<MetadataDisk>>);
    fn metadata_reply() -> Message {
        let mut reply = [0; 64];
        reply[..8].copy_from_slice(filesystem_service::MAGIC);
        put(&mut reply, 2, 1);
        reply
    }
    impl MetadataDisk {
        fn entry(&mut self, node: u8) {
            self.tokens.push(node);
            let mut reply = metadata_reply();
            put(&mut reply, 3, self.tokens.len() as u64);
            put(&mut reply, 4, if node == 7 { 2 } else { 1 });
            if node == 7 {
                put(&mut reply, 5, self.size);
            }
            self.replies.push_back(reply);
        }
        fn receive_request(&mut self, request: &Message) {
            if let Some(parent) = self.lookup.take() {
                let end = request.iter().position(|b| *b == 0).unwrap();
                let name = &request[..end];
                if parent == PKG && name == b".replacement" {
                    let mut reply = metadata_reply();
                    put(&mut reply, 1, (-2i64) as u64);
                    self.replies.push_back(reply);
                    return;
                }
                let child = DIRS
                    .iter()
                    .enumerate()
                    .skip(2)
                    .find(|(_, (p, n))| *p == parent && *n == name)
                    .map(|(id, _)| id as u8)
                    .or_else(|| (parent == PACKAGES && name == b"record").then_some(7))
                    .expect("unexpected lookup component");
                self.entry(child);
                return;
            }
            let op = word(request, 1);
            let node = self.tokens[word(request, 3) as usize - 1];
            self.operations.push((op, node));
            match op {
                1 => self.lookup = Some(node),
                3 => {
                    let mut reply = metadata_reply();
                    if self.fail_close {
                        put(&mut reply, 1, (-5i64) as u64);
                    }
                    self.replies.push_back(reply);
                }
                2 => {
                    assert_eq!(node, 7);
                    let data = b"abc";
                    let start = (word(request, 4) as usize).min(data.len());
                    let count = (word(request, 5) as usize).min(data.len() - start);
                    let mut reply = metadata_reply();
                    put(&mut reply, 5, count as u64);
                    self.replies.push_back(reply);
                    if count != 0 {
                        let mut frame = [0; 64];
                        frame[..count].copy_from_slice(&data[start..start + count]);
                        self.replies.push_back(frame);
                    }
                }
                12 => {
                    let mut reply = metadata_reply();
                    if self.fail_metadata {
                        put(&mut reply, 1, (-5i64) as u64);
                        self.replies.push_back(reply);
                        return;
                    }
                    let mut raw = [0; 112];
                    put(&mut raw, 0, if node == 7 { self.size } else { 0 });
                    put(&mut raw, 1, if node == 7 { self.mode } else { 0o40700 });
                    put(&mut raw, 2, if node == 7 { 1 } else { 2 });
                    put(&mut raw, 3, self.uid);
                    put(&mut raw, 4, 1000);
                    put(&mut raw, 5, 123); // Preserve real-looking timestamp bytes.
                    put(&mut reply, 5, 112);
                    put(
                        &mut reply,
                        6,
                        if node == 7 {
                            self.object
                        } else if node == PKG {
                            self.package_object
                        } else {
                            100 + u64::from(node)
                        },
                    );
                    put(&mut reply, 7, self.generation);
                    self.replies.push_back(reply);
                    for chunk in raw.chunks(64) {
                        let mut frame = [0; 64];
                        frame[..chunk.len()].copy_from_slice(chunk);
                        if self.bad_padding && chunk.len() < 64 {
                            frame[63] = 1;
                        }
                        self.replies.push_back(frame);
                    }
                }
                15 => {
                    assert_eq!(node, PKG);
                    let mut reply = metadata_reply();
                    if self.listing_error != 0 {
                        put(&mut reply, 1, self.listing_error as u64);
                        self.replies.push_back(reply);
                        return;
                    }
                    put(&mut reply, 5, self.listing.len() as u64);
                    self.replies.push_back(reply);
                    for chunk in self.listing.chunks(64) {
                        let mut frame = [0; 64];
                        frame[..chunk.len()].copy_from_slice(chunk);
                        self.replies.push_back(frame);
                    }
                }
                _ => panic!("unexpected metadata fixture operation {op}"),
            }
        }
    }
    impl Channel for MetadataWire {
        fn send(&mut self, request: &Message) -> Result<(), i64> {
            self.0.borrow_mut().receive_request(request);
            Ok(())
        }
        fn receive(&mut self, reply: &mut Message) -> Result<(), i64> {
            *reply = self
                .0
                .borrow_mut()
                .replies
                .pop_front()
                .expect("missing reply");
            Ok(())
        }
        fn close(&mut self) -> [i64; 2] {
            self.0.borrow_mut().closed += 1;
            [0; 2]
        }
    }
    fn metadata_boot(
        phase: u8,
    ) -> (
        Box<Source<MetadataWire>>,
        std::rc::Rc<std::cell::RefCell<MetadataDisk>>,
    ) {
        let disk = std::rc::Rc::new(std::cell::RefCell::new(MetadataDisk {
            size: 3,
            mode: 0o100600,
            uid: 1000,
            object: 107,
            package_object: 101,
            generation: 3,
            ..Default::default()
        }));
        disk.borrow_mut().entry(ROOT);
        disk.borrow_mut().entry(PKG);
        let mut raw = test_payload_bytes(phase);
        let record = INSTALLED_RECORD * 64;
        raw[record + 8..record + 12].copy_from_slice(&3u32.to_le_bytes());
        let mut digest = [0; 32];
        // SAFETY: fixed initialized bytes and disjoint complete digest output.
        unsafe {
            aether_query_sha256(b"abc".as_ptr(), 3, &mut digest);
        }
        raw[record + 16..record + 48].copy_from_slice(&digest);
        let payload = Payload::parse(Box::leak(raw.into_boxed_slice()), phase).unwrap();
        let mut slot = Box::<Source<MetadataWire>>::new_uninit();
        // SAFETY: initialize Source and the actual Client in their final slot.
        unsafe {
            Source::initialize(slot.as_mut_ptr(), payload);
            core::ptr::addr_of_mut!((*slot.as_mut_ptr()).client)
                .write(Client::connect_home(MetadataWire(disk.clone()), 1).unwrap());
        }
        // SAFETY: every field was initialized before publication.
        (unsafe { slot.assume_init() }, disk)
    }
    fn metadata_source() -> (
        Box<Source<MetadataWire>>,
        std::rc::Rc<std::cell::RefCell<MetadataDisk>>,
        u8,
    ) {
        let (mut source, disk) = metadata_boot(4);
        source.directories(false, 31).unwrap();
        source
            .namespace
            .observe_root(import_namespace::Metadata {
                object: 100,
                generation: 3,
                size: 0,
                mode: 0o700,
                directory: true,
                volatile: false,
            })
            .unwrap();
        for (id, (parent, name)) in DIRS.iter().enumerate().skip(1) {
            assert_eq!(
                source
                    .namespace
                    .observe(
                        *parent,
                        name,
                        import_namespace::Metadata {
                            object: 100 + id as u64,
                            generation: 3,
                            size: 0,
                            mode: 0o700,
                            directory: true,
                            volatile: false,
                        }
                    )
                    .unwrap(),
                id as u8
            );
        }
        let node = source
            .namespace
            .observe(
                PACKAGES,
                b"record",
                import_namespace::Metadata {
                    object: 107,
                    generation: 3,
                    size: 3,
                    mode: 0o600,
                    directory: false,
                    volatile: false,
                },
            )
            .unwrap();
        source.ready = true;
        disk.borrow_mut().operations.clear();
        (source, disk, node)
    }
    #[test]
    fn import_cold_blocks_pending_removal_before_payload_access() {
        for phase in 4..=8 {
            let (mut source, disk) = metadata_boot(phase);
            disk.borrow_mut().listing = package_listing(b".removal", 4);
            assert_eq!(
                source.cold(&mut [0; 4096], Caches::empty()),
                Err(Error::Invalid)
            );
            assert!(!source.ready);
            assert_eq!(source.import_mutations, 0);
            assert_eq!(disk.borrow().operations.last(), Some(&(15, PKG)));
        }
    }
    fn package_listing(name: &[u8], kind: u8) -> std::vec::Vec<u8> {
        let mut raw = vec![2, 0, 0, 0, 0, 0, 0, 0, 5, 0, 4, 0];
        raw.extend_from_slice(b"state");
        raw.extend_from_slice(&[name.len() as u8, 0, kind, 0]);
        raw.extend_from_slice(name);
        raw
    }
    #[test]
    fn import_guard_checks_exact_names_and_reobserves_the_held_root() {
        let (mut source, disk, _) = metadata_source();
        let mut work = [0; 4096];
        disk.borrow_mut().listing = package_listing(b".removal-old", 4);
        assert_eq!(source.check_package_guard(&mut work), Ok(()));
        assert_eq!(disk.borrow().operations, [(15, PKG), (12, PKG)]);
        for (name, kind) in [
            (b".removal".as_slice(), 8),
            (b".removal", 10),
            (b".prepare", 4),
            (b".replacement", 4),
        ] {
            disk.borrow_mut().operations.clear();
            disk.borrow_mut().listing = package_listing(name, kind);
            assert_eq!(source.check_package_guard(&mut work), Err(Error::Invalid));
            assert_eq!(disk.borrow().operations, [(15, PKG)]);
        }
    }
    #[test]
    fn import_guard_denied_incomplete_or_stale_is_never_absent() {
        for code in [-2, -13, -28, -5] {
            let (mut source, disk, _) = metadata_source();
            disk.borrow_mut().listing_error = code;
            assert_eq!(
                source.check_package_guard(&mut [0; 4096]),
                Err(Error::Remote(code))
            );
            assert_eq!(disk.borrow().operations, [(15, PKG)]);
        }
        let (mut source, disk, _) = metadata_source();
        disk.borrow_mut().listing = package_listing(b".removal", 4);
        disk.borrow_mut().listing.pop();
        assert_eq!(
            source.check_package_guard(&mut [0; 4096]),
            Err(Error::Protocol)
        );
        assert_eq!(disk.borrow().closed, 1);

        for case in 0..5 {
            let (mut source, disk, _) = metadata_source();
            disk.borrow_mut().listing = package_listing(b"stage", 4);
            match case {
                0 => disk.borrow_mut().generation += 1,
                1 => disk.borrow_mut().uid += 1,
                2 => disk.borrow_mut().fail_metadata = true,
                3 => disk.borrow_mut().bad_padding = true,
                _ => disk.borrow_mut().package_object += 100,
            }
            assert!(source.check_package_guard(&mut [0; 4096]).is_err());
            assert_eq!(disk.borrow().operations, [(15, PKG), (12, PKG)]);
        }
    }
    #[test]
    fn import_metadata_path_reuses_one_same_lease_receipt_and_closes_once() {
        let (mut source, disk, node) = metadata_source();
        let raw = source.raw_metadata(node, None).unwrap();
        assert_eq!(
            (word(&raw, 0), word(&raw, 1), word(&raw, 5)),
            (3, 0o100600, 123)
        );
        assert_eq!(
            disk.borrow().operations,
            [(1, PACKAGES), (12, node), (3, node)]
        );
        assert_eq!(source.client.cleanup(), None);
        disk.borrow_mut().size = 4;
        disk.borrow_mut().operations.clear();
        assert_eq!(word(&source.raw_metadata(node, None).unwrap(), 0), 4);
        assert_eq!(source.namespace.metadata(node).unwrap().size, 4);
        assert_eq!(
            disk.borrow().operations,
            [(1, PACKAGES), (12, node), (3, node)]
        );
    }
    #[test]
    fn import_metadata_held_file_and_boot_directory_still_observe_fresh_metadata() {
        let (mut source, disk, node) = metadata_source();
        let open = source.import_open(PACKAGES, b"record", 1, 0).unwrap();
        let physical = open.physical.unwrap();
        disk.borrow_mut().operations.clear();
        disk.borrow_mut().size = 5;
        assert_eq!(
            word(&source.raw_metadata(node, Some(physical)).unwrap(), 0),
            5
        );
        assert_eq!(disk.borrow().operations, [(12, node)]);
        source.import_close(open).unwrap();
        assert_eq!(disk.borrow().operations, [(12, node), (3, node)]);
        disk.borrow_mut().operations.clear();
        assert_eq!(
            word(&source.raw_metadata(PACKAGES, None).unwrap(), 1),
            0o40700
        );
        assert_eq!(disk.borrow().operations, [(12, PACKAGES)]);
    }
    #[test]
    fn import_metadata_receipt_keeps_identity_mode_owner_and_final_close_failures() {
        for bad in 0..7 {
            let (mut source, disk, node) = metadata_source();
            {
                let mut d = disk.borrow_mut();
                match bad {
                    0 => d.object += 1,
                    1 => d.generation += 1,
                    2 => d.mode = 0o40700,
                    3 => d.uid = 0,
                    4 => d.fail_metadata = true,
                    5 => d.fail_close = true,
                    6 => d.bad_padding = true,
                    _ => unreachable!(),
                }
            }
            assert_eq!(
                source.raw_metadata(node, None),
                Err(if bad < 2 { -9 } else { -5 })
            );
            let d = disk.borrow();
            assert_eq!(d.operations.iter().filter(|(op, _)| *op == 12).count(), 1);
            assert_eq!(
                d.operations.iter().filter(|(op, _)| *op == 3).count(),
                usize::from(!matches!(bad, 4 | 6))
            );
            assert_eq!(source.namespace.metadata(node).unwrap().size, 3);
            if matches!(bad, 4..=6) {
                assert_eq!(d.closed, 1);
            } else {
                assert_eq!(source.client.cleanup(), None);
            }
        }
    }

    #[test]
    fn import_verified_file_reuses_same_lease_receipt_and_keeps_read_hash_and_close() {
        let (mut source, disk, node) = metadata_source();
        assert_eq!(
            source.verify_import_file(
                b"/pkg/state/packages/record",
                INSTALLED_RECORD,
                0o600,
                &mut [0; 4096]
            ),
            Ok(())
        );
        assert_eq!(
            disk.borrow().operations,
            [(1, PACKAGES), (12, node), (2, node), (2, node), (3, node)]
        );
        assert_eq!(source.client.cleanup(), None);
    }

    #[test]
    fn import_verified_file_keeps_metadata_and_final_close_failure_order() {
        for bad in [false, true] {
            let (mut source, disk, node) = metadata_source();
            if bad {
                disk.borrow_mut().fail_close = true;
            } else {
                disk.borrow_mut().mode = 0o100700;
            }
            let result = source.verify_import_file(
                b"/pkg/state/packages/record",
                INSTALLED_RECORD,
                0o600,
                &mut [0; 4096],
            );
            if bad {
                assert_eq!(result, Err(Error::Remote(-5)));
                assert_eq!(
                    disk.borrow().operations,
                    [(1, PACKAGES), (12, node), (2, node), (2, node), (3, node)]
                );
                assert!(source.client.cleanup().is_some());
            } else {
                assert_eq!(result, Err(Error::Protocol));
                assert_eq!(disk.borrow().operations, [(1, PACKAGES), (12, node)]);
                assert_eq!(source.client.cleanup(), None);
            }
        }
    }
}
