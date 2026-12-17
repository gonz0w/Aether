// SPDX-License-Identifier: BSD-2-Clause
//! Private retained-view adapter for the sealed package transaction.
use super::removal::{Blocked, Package, Store};
use super::*;
type Id = (u64, u64);
type Result<T> = core::result::Result<T, Blocked>;

unsafe extern "C" {
    fn aether_zpl_removal_identity(view: *mut c_void, pool: *mut u64, dataset: *mut u64) -> i32;
    fn aether_zpl_removal_hash(bytes: *const u8, length: usize, out: *mut u8);
    fn aether_zpl_remove_confirmed(
        view: *mut c_void,
        directory: u64,
        directory_generation: u64,
        name: *const u8,
        length: usize,
        object: u64,
        generation: u64,
        seconds: u64,
        nanos: u64,
        progress_object: u64,
        progress_generation: u64,
        pin: *const u8,
        step: u64,
        out: *mut RawWrite,
    ) -> i32;
}

struct RemovalStore<'a, 'context> {
    zpl: &'a mut Zpl<'context>,
    attempts: u64,
    last: Completion,
}
impl RemovalStore<'_, '_> {
    fn budget(&mut self, calls: u64) -> Result<()> {
        self.attempts = self.attempts.checked_add(calls).ok_or(Blocked::Unknown)?;
        if self.zpl.consumed || self.attempts > 8192 {
            return Err(Blocked::Unknown);
        }
        Ok(())
    }
    fn metadata(&mut self, id: Id) -> Result<policy::Metadata> {
        self.budget(1)?;
        // SAFETY: the policy supplies only identities observed through this
        // exclusive view. Output is owned and no borrow escapes the call.
        let value = unsafe { filesystem_metadata::read(self.zpl.pointer, id.0, id.1) }
            .map_err(|_| Blocked::Unknown)?;
        if (value.node.object, value.node.generation) != id || value.links == 0 {
            return Err(Blocked::Unknown);
        }
        Ok(value)
    }
    fn observed(&mut self, id: Id) -> Result<Node> {
        let m = self.metadata(id)?;
        let kind = match m.node.mode & 0o170000 {
            0o040000 => Kind::Directory,
            0o100000 => Kind::File,
            _ => return Err(Blocked::Changed),
        };
        Ok(Node::new(id.0, id.1, m.node.size, kind))
    }
    fn utc(&mut self) -> Result<Utc> {
        self.budget(1)?;
        RuntimeUtc.utc().map_err(|_| Blocked::Unknown)
    }
    fn completion(&mut self, value: Completion, bytes: u64) -> Result<()> {
        self.last = value;
        if value.error != 0 || value.state != 2 || value.txg == 0 || value.bytes_staged != bytes {
            return Err(Blocked::Unknown);
        }
        Ok(())
    }
}
impl Store for RemovalStore<'_, '_> {
    fn root(&mut self) -> Result<(Id, Id)> {
        self.budget(2)?;
        let (mut pool, mut dataset) = (0, 0);
        // SAFETY: exclusive live view, disjoint initialized scalar outputs.
        status(unsafe {
            aether_zpl_removal_identity(self.zpl.pointer.as_ptr(), &mut pool, &mut dataset)
        })
        .map_err(|_| Blocked::Unknown)?;
        if pool == 0 || dataset == 0 {
            return Err(Blocked::Unknown);
        }
        let root = Backend::root(self.zpl).map_err(|_| Blocked::Unknown)?;
        if root.kind() != Kind::Directory {
            return Err(Blocked::Changed);
        }
        Ok(((pool, dataset), root.identity()))
    }
    fn lookup(&mut self, parent: Id, name: &[u8], mode: u64) -> Result<(Id, usize)> {
        let directory = self.observed(parent)?;
        if directory.kind() != Kind::Directory {
            return Err(Blocked::Changed);
        }
        self.budget(1)?;
        let child = Backend::lookup(self.zpl, directory, name).map_err(|_| Blocked::Unknown)?;
        let m = self.metadata(child.identity())?;
        if m.parent != parent.0
            || m.node.mode != mode
            || m.uid != 1000
            || m.gid != 1000
            || child.kind() == Kind::File && m.links != 1
        {
            return Err(Blocked::Changed);
        }
        if child.kind() == Kind::File {
            return usize::try_from(m.node.size)
                .map(|n| (child.identity(), n))
                .map_err(|_| Blocked::Changed);
        }
        self.budget(1)?;
        let mut snapshot = [0; MAX_READ];
        let n = Backend::directory_entries(self.zpl, child, &mut snapshot)
            .map_err(|_| Blocked::Unknown)?;
        policy::validate_directory_entries(&snapshot[..n]).map_err(|_| Blocked::Unknown)?;
        let count = u32::from_le_bytes(snapshot[..4].try_into().unwrap()) as usize;
        let (mut at, mut directories) = (8, 0);
        for _ in 0..count {
            let length = usize::from(u16::from_le_bytes(snapshot[at..at + 2].try_into().unwrap()));
            match snapshot[at + 2] {
                4 => directories += 1,
                8 => (),
                _ => return Err(Blocked::Changed),
            }
            at += 4 + length;
        }
        if m.node.size != count as u64 + 2
            || m.links != directories + 2
            || self.metadata(child.identity())? != m
        {
            return Err(Blocked::Changed);
        }
        Ok((child.identity(), count))
    }
    fn compare(&mut self, file: Id, expected: &[u8]) -> Result<()> {
        let node = self.observed(file)?;
        if node.kind() != Kind::File || self.metadata(file)?.node.size != expected.len() as u64 {
            return Err(Blocked::Changed);
        }
        let mut buffer = [0; MAX_READ];
        for (part, bytes) in expected.chunks(MAX_READ).enumerate() {
            self.budget(1)?;
            let out = &mut buffer[..bytes.len()];
            if Backend::read(self.zpl, node, (part * MAX_READ) as u64, out)
                .map_err(|_| Blocked::Unknown)?
                != out.len()
                || out != bytes
            {
                return Err(Blocked::Changed);
            }
        }
        self.budget(1)?;
        if Backend::read(self.zpl, node, expected.len() as u64, &mut buffer[..1])
            .map_err(|_| Blocked::Unknown)?
            != 0
        {
            return Err(Blocked::Changed);
        }
        Ok(())
    }
    fn read(&mut self, file: Id, out: &mut [u8]) -> Result<()> {
        let node = self.observed(file)?;
        if node.kind() != Kind::File || self.metadata(file)?.node.size != out.len() as u64 {
            return Err(Blocked::Changed);
        }
        for (part, chunk) in out.chunks_mut(MAX_READ).enumerate() {
            self.budget(1)?;
            if Backend::read(self.zpl, node, (part * MAX_READ) as u64, chunk)
                .map_err(|_| Blocked::Unknown)?
                != chunk.len()
            {
                return Err(Blocked::Unknown);
            }
        }
        self.budget(1)?;
        let mut eof = [0];
        if Backend::read(self.zpl, node, out.len() as u64, &mut eof)
            .map_err(|_| Blocked::Unknown)?
            != 0
        {
            return Err(Blocked::Changed);
        }
        Ok(())
    }
    fn create(&mut self, parent: Id, name: &[u8], directory: bool) -> Result<()> {
        let parent = self.observed(parent)?;
        let utc = self.utc()?;
        self.budget(4)?; // namespace call, close, retirement and reopen
        let operation = if directory {
            policy::Namespace::MakeDirectory {
                name,
                uid: 1000,
                gid: 1000,
            }
        } else {
            policy::Namespace::Create {
                name,
                uid: 1000,
                gid: 1000,
            }
        };
        let value = self
            .zpl
            .namespace_mutation(parent, operation, utc)
            .map_err(|_| Blocked::Unknown)?;
        self.completion(value, 0)
    }
    fn write(&mut self, file: Id, bytes: &[u8]) -> Result<()> {
        let file = self.observed(file)?;
        if file.kind() != Kind::File
            || self.metadata(file.identity())?.node.size != 0
            || bytes.is_empty()
            || bytes.len() > MAX_READ
        {
            return Err(Blocked::Changed);
        }
        let utc = self.utc()?;
        self.budget(4 + bytes.len().div_ceil(16) as u64)?;
        let value = Backend::write(self.zpl, file, 0, bytes, utc).map_err(|_| Blocked::Unknown)?;
        self.completion(value, bytes.len() as u64)
    }
    fn rename(
        &mut self,
        source: Id,
        name: &[u8],
        destination: Id,
        new: &[u8],
        child: Id,
        directory: bool,
    ) -> Result<()> {
        let source = self.observed(source)?;
        let destination = self.observed(destination)?;
        let child = self.observed(child)?;
        if (child.kind() == Kind::Directory) != directory {
            return Err(Blocked::Changed);
        }
        let utc = self.utc()?;
        self.budget(4)?;
        let operation = policy::ImportMutation::Rename {
            source,
            destination,
            child,
            from: name,
            to: new,
        };
        let value = self
            .zpl
            .import_mutation_inner(operation, utc)
            .map_err(|_| Blocked::Unknown)?;
        self.completion(value, 0)
    }
    fn cleanup(
        &mut self,
        parent: Id,
        name: &[u8],
        child: Id,
        progress: Id,
        pin: &[u8; 32],
        step: usize,
    ) -> Result<()> {
        self.observed(parent)?;
        self.observed(child)?;
        self.observed(progress)?;
        let utc = self.utc()?;
        self.budget(4)?;
        if self.zpl.writes >= policy::MUTATION_LIMIT {
            return Err(Blocked::Unknown);
        }
        self.zpl.writes += 1;
        let mut raw = RawWrite::default();
        // SAFETY: all identities were observed in this exclusive view and the
        // policy validated the intent/tree. Exact immutable name and pin borrows
        // and disjoint initialized output remain live until return.
        let error = unsafe {
            aether_zpl_remove_confirmed(
                self.zpl.pointer.as_ptr(),
                parent.0,
                parent.1,
                name.as_ptr(),
                name.len(),
                child.0,
                child.1,
                utc.seconds,
                utc.nanoseconds,
                progress.0,
                progress.1,
                pin.as_ptr(),
                step as u64,
                &mut raw,
            )
        };
        let error = if error == 0 && raw.state == 2 && raw.txg > 0 && raw.bytes_staged == 0 {
            self.zpl.finish_mixed(&raw, None)
        } else {
            error
        };
        self.completion(
            Completion {
                error,
                txg: raw.txg,
                bytes_staged: raw.bytes_staged,
                state: raw.state,
            },
            0,
        )
    }
    fn digest(&self, bytes: &[u8]) -> [u8; 32] {
        let mut out = [0; 32];
        // SAFETY: initialized disjoint output and immutable exact represented input.
        unsafe { aether_zpl_removal_hash(bytes.as_ptr(), bytes.len(), out.as_mut_ptr()) };
        out
    }
}
impl Zpl<'_> {
    pub fn removal_attempts(&self) -> u64 {
        self.writes as u64
    }
    pub fn remove_package(
        &mut self,
        request: &[u8; 106],
    ) -> core::result::Result<([u8; 32], u64, Completion), Error> {
        if self.consumed || policy::IMPORT_PHASE != 4 {
            return Err(Error::Denied);
        }
        let package = Package {
            record: include_bytes!(env!("AETHER_REMOVAL_RECORD")),
            binary: include_bytes!(env!("AETHER_REMOVAL_ELF")),
            license: include_bytes!(env!("AETHER_REMOVAL_LICENSE")),
        };
        let mut store = RemovalStore {
            zpl: self,
            attempts: 0,
            last: Completion {
                error: 0,
                txg: 0,
                bytes_staged: 0,
                state: 0,
            },
        };
        let result = removal::run(&mut store, package, request);
        let attempts = store.attempts;
        let last = store.last;
        match result {
            Ok(pin) => Ok((pin, attempts, last)),
            Err(_) => {
                // Retire this private adapter on every refused or uncertain
                // transaction. No subsequent call may replay a mutation.
                if !self.consumed {
                    let mut owned = self.pointer.as_ptr();
                    self.consumed = true;
                    // SAFETY: all Store borrows ended. Consume the only live
                    // view while retaining the exclusive SPA lifetime.
                    unsafe { aether_zpl_close(&mut owned) };
                    assert!(
                        owned.is_null(),
                        "removal error close did not consume context"
                    );
                }
                Err(Error::Uncertain)
            }
        }
    }
}
