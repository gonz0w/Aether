// SPDX-License-Identifier: BSD-2-Clause
//! Checked local records are immutable package objects, separate from home builds.
use super::*;

const HEADER: usize = 64;
const PROGRAM: usize = 65536;
const LOCAL_COUNT: usize = 8;

fn physical_name(name: &[u8], stage: bool, out: &mut [u8; 30]) -> Result<usize, Error> {
    if !local_name(name) {
        return Err(Error::Remote(-13));
    }
    let prefix = if stage { b"stage-" } else { b"local-" };
    out[..6].copy_from_slice(prefix);
    out[6..6 + name.len()].copy_from_slice(name);
    Ok(6 + name.len())
}

fn pending_name(name: &[u8], out: &mut [u8; 30]) -> Result<usize, Error> {
    let length = physical_name(name, false, out)?;
    out[..6].copy_from_slice(b"purge-");
    Ok(length)
}

fn header(name: &[u8], bytes: &[u8]) -> [u8; HEADER] {
    let mut raw = [0; HEADER];
    raw[..4].copy_from_slice(b"ALP1");
    raw[4..4 + name.len()].copy_from_slice(name);
    raw[28..32].copy_from_slice(&(bytes.len() as u32).to_le_bytes());
    let mut hash = Sha256::new();
    hash.update(&raw[..32]);
    hash.update(bytes);
    raw[32..].copy_from_slice(&hash.finish());
    raw
}

fn header_size(raw: &[u8; HEADER], name: &[u8], total: usize) -> Result<usize, Error> {
    if !local_name(name)
        || &raw[..4] != b"ALP1"
        || &raw[4..4 + name.len()] != name
        || raw[4 + name.len()..28].iter().any(|&byte| byte != 0)
    {
        return Err(Error::Remote(-8));
    }
    let bytes = u32::from_le_bytes(raw[28..32].try_into().unwrap()) as usize;
    if !(25..=PROGRAM).contains(&bytes) || total != HEADER + bytes {
        return Err(Error::Remote(-8));
    }
    Ok(bytes)
}

fn local_program(bytes: &[u8], delta: usize) -> bool {
    bytes.starts_with(b"AETC0003")
        && valid_native_code(bytes)
        && u16::from_le_bytes([bytes[22], bytes[23]]) as usize * 16 == delta
}

impl<T: Channel> Source<T> {
    fn local_absent(&mut self, root: Handle, name: &[u8]) -> Result<(), Error> {
        match self.client.lookup(root, name, 18) {
            Ok(entry) => {
                self.client.close(entry.handle)?;
                Err(Error::Remote(-17))
            }
            Err(Error::Remote(-2)) => Ok(()),
            Err(error) => Err(error),
        }
    }

    fn local_capacity(&mut self, root: Handle) -> Result<(), Error> {
        let size = self.client.query_directory(root, &mut self.workspace)?;
        let entries = &self.workspace[..size];
        let count = u32::from_le_bytes(entries[..4].try_into().unwrap());
        if count >= 16 {
            return Err(Error::Remote(-28));
        }
        let mut offset = 8;
        let mut locals = 0;
        while offset < size {
            let length = u16::from_le_bytes([entries[offset], entries[offset + 1]]) as usize;
            let name = &entries[offset + 4..offset + 4 + length];
            if let Some(name) = name
                .strip_prefix(b"local-")
                .or_else(|| name.strip_prefix(b"purge-"))
            {
                if entries[offset + 2] != 8 || !local_name(name) {
                    return Err(Error::Remote(-8));
                }
                locals += 1;
            }
            offset += 4 + length;
        }
        if locals >= LOCAL_COUNT { Err(Error::Remote(-28)) } else { Ok(()) }
    }

    // Keep the exact validated record open until its caller binds a rename.
    fn local_open(
        &mut self,
        root: Handle,
        physical: &[u8],
        name: &[u8],
        expected: Option<&[u8; 32]>,
    ) -> Result<(Handle, usize, [u8; 32]), Error> {
        let entry = self.client.lookup(root, physical, 18)?;
        let result = (|| {
            if entry.kind != Kind::File || entry.size > (HEADER + PROGRAM) as u64 {
                return Err(Error::Remote(-8));
            }
            if self.client.read(entry.handle, 0, HEADER, &mut self.workspace)? != HEADER {
                return Err(Error::Remote(-8));
            }
            let mut raw = [0; HEADER];
            raw.copy_from_slice(&self.workspace[..HEADER]);
            let size = header_size(&raw, name, entry.size as usize)?;
            let mut hash = Sha256::new();
            hash.update(&raw[..32]);
            for offset in (0..size).step_by(4096) {
                let count = (size - offset).min(4096);
                if self.client.read(entry.handle, (HEADER + offset) as u64, count, &mut self.workspace)? != count {
                    return Err(Error::Remote(-8));
                }
                hash.update(&self.workspace[..count]);
                self.image[offset..offset + count].copy_from_slice(&self.workspace[..count]);
            }
            let observed = hash.finish();
            if observed != raw[32..] || expected.is_some_and(|digest| *digest != observed) || !local_program(&self.image[..size], self.payload.runner_delta) {
                return Err(Error::Remote(-8));
            }
            Ok((entry.handle, size, observed))
        })();
        match result {
            Ok(checked) => Ok(checked),
            Err(error) => self.client.close(entry.handle).and(Err(error)),
        }
    }

    fn local_load(
        &mut self,
        root: Handle,
        physical: &[u8],
        name: &[u8],
        expected: Option<&[u8; 32]>,
    ) -> Result<usize, Error> {
        let (handle, size, _) = self.local_open(root, physical, name, expected)?;
        self.client.close(handle).map(|_| size)
    }

    fn local_no_pending(&mut self, root: Handle, name: &[u8]) -> Result<(), Error> {
        let mut pending = [0; 30];
        let length = pending_name(name, &mut pending)?;
        self.local_absent(root, &pending[..length])
    }

    pub(crate) fn install_local(&mut self, name: &[u8]) -> Result<(), Error> {
        self.image.fill(0);
        let result = (|| {
            let mut target = [0; 30];
            let length = physical_name(name, false, &mut target)?;
            let mut stage = [0; 30];
            physical_name(name, true, &mut stage)?;
            if self.leaves.iter().any(|leaf| leaf.matches(name) && leaf.opens != 0) {
                return Err(Error::Remote(-16));
            }
            let root = self.client.root()?;
            self.local_no_pending(root, name)?;
            self.local_capacity(root)?;
            self.local_absent(root, &target[..length])?;
            self.local_absent(root, &stage[..length])?;
            let home = self.client.home()?;
            let source = self.client.lookup(home, name, 18)?;
            let snapshot = (|| {
                if source.kind != Kind::File || !(25..=PROGRAM as u64).contains(&source.size) {
                    return Err(Error::Remote(-8));
                }
                let size = source.size as usize;
                for offset in (0..size).step_by(4096) {
                    let count = (size - offset).min(4096);
                    if self.client.read(source.handle, offset as u64, count, &mut self.workspace)? != count {
                        return Err(Error::Remote(-8));
                    }
                    self.image[offset..offset + count].copy_from_slice(&self.workspace[..count]);
                }
                if !local_program(&self.image[..size], self.payload.runner_delta) {
                    return Err(Error::Remote(-8));
                }
                Ok(size)
            })();
            let size = self.client.close(source.handle).and(snapshot)?;
            let raw = header(name, &self.image[..size]);
            let expected: [u8; 32] = raw[32..].try_into().unwrap();
            self.client.namespace(root, NamespaceMutation::Create(&stage[..length])).map_err(|failure| failure.error)?;
            let out = self.client.lookup(root, &stage[..length], 22)?;
            let written = (|| {
                if out.kind != Kind::File || out.size != 0 { return Err(Error::Protocol); }
                if self.client.write(out.handle, 0, &raw).map_err(|failure| failure.error)?.bytes != HEADER {
                    return Err(Error::Protocol);
                }
                for offset in (0..size).step_by(4096) {
                    let count = (size - offset).min(4096);
                    if self.client.write(out.handle, (HEADER + offset) as u64, &self.image[offset..offset + count])
                        .map_err(|failure| failure.error)?.bytes != count {
                        return Err(Error::Protocol);
                    }
                }
                Ok(())
            })();
            self.client.close(out.handle).and(written)?;
            self.local_load(root, &stage[..length], name, Some(&expected))?;
            let checked = self.client.lookup(root, &stage[..length], 18)?;
            let published = self.client.import_rename(root, &stage[..length], root, &target[..length], checked.handle)
                .map_err(|failure| failure.error);
            self.client.close(checked.handle).and(published)?;
            self.local_load(root, &target[..length], name, Some(&expected))?;
            Ok(())
        })();
        self.image.fill(0);
        self.workspace.fill(0);
        result
    }

    // Withdrawal is separately callable so a confirmed, exported pending
    // object can be recovered without replaying the original rename.
    pub(crate) fn withdraw_local(&mut self, name: &[u8]) -> Result<(), Error> {
        self.image.fill(0);
        let result = (|| {
            let mut live = [0; 30];
            let length = physical_name(name, false, &mut live)?;
            let mut pending = [0; 30];
            pending_name(name, &mut pending)?;
            let mut stage = [0; 30];
            physical_name(name, true, &mut stage)?;
            let root = self.client.root()?;
            self.local_absent(root, &stage[..length])?;
            self.local_absent(root, &pending[..length])?;
            let (handle, _, expected) = self.local_open(root, &live[..length], name, None)?;
            let moved = self
                .client
                .import_rename(root, &live[..length], root, &pending[..length], handle)
                .map_err(|failure| failure.error);
            self.client.close(handle).and(moved)?;
            self.local_absent(root, &live[..length])?;
            self.local_load(root, &pending[..length], name, Some(&expected))?;
            Ok(())
        })();
        self.image.fill(0);
        self.workspace.fill(0);
        result
    }

    pub(crate) fn recover_local(&mut self, name: &[u8]) -> Result<(), Error> {
        self.image.fill(0);
        let result = (|| {
            let mut live = [0; 30];
            let length = physical_name(name, false, &mut live)?;
            let mut pending = [0; 30];
            pending_name(name, &mut pending)?;
            let mut stage = [0; 30];
            physical_name(name, true, &mut stage)?;
            let root = self.client.root()?;
            self.local_absent(root, &live[..length])?;
            self.local_absent(root, &stage[..length])?;
            // local_load closes the verified handle. The owner preserves its
            // observed lease and checks that identity again before unlink.
            self.local_load(root, &pending[..length], name, None)?;
            self.client
                .namespace(root, NamespaceMutation::Remove(&pending[..length]))
                .map_err(|failure| failure.error)?;
            self.local_absent(root, &pending[..length])?;
            Ok(())
        })();
        self.image.fill(0);
        self.workspace.fill(0);
        result
    }

    pub(crate) fn verify_local(&mut self, name: &[u8]) -> Result<(), Error> {
        self.image.fill(0);
        let result = (|| {
            let mut physical = [0; 30];
            let length = physical_name(name, false, &mut physical)?;
            let root = self.client.root()?;
            self.local_no_pending(root, name)?;
            self.local_load(root, &physical[..length], name, None).map(|_| ())
        })();
        self.image.fill(0);
        self.workspace.fill(0);
        result
    }

    pub(crate) fn list_local(&mut self) -> Result<(), Error> {
        let initial = self.listing_len;
        let result = (|| {
            let root = self.client.root()?;
            let size = self.client.query_directory(root, &mut self.workspace)?;
            let start = self.image.len().checked_sub(4096).filter(|&n| n >= PROGRAM).ok_or(Error::Invalid)?;
            self.image[start..start + size].copy_from_slice(&self.workspace[..size]);
            let mut offset = 8;
            let mut locals = 0;
            while offset < size {
                let at = start + offset;
                let length = u16::from_le_bytes([self.image[at], self.image[at + 1]]) as usize;
                let entry = &self.image[at + 4..at + 4 + length];
                let pending = entry.starts_with(b"purge-");
                if let Some(name) = entry
                    .strip_prefix(b"local-")
                    .or_else(|| entry.strip_prefix(b"purge-"))
                {
                    if !local_name(name) || self.image[at + 2] != 8 || locals == LOCAL_COUNT {
                        return Err(Error::Remote(-8));
                    }
                    let mut name_copy = [0; 24];
                    let name_length = name.len();
                    name_copy[..name_length].copy_from_slice(name);
                    let name = &name_copy[..name_length];
                    let mut physical = [0; 30];
                    let physical_length = physical_name(name, false, &mut physical)?;
                    if pending {
                        self.local_absent(root, &physical[..physical_length])?;
                        let mut stage = [0; 30];
                        physical_name(name, true, &mut stage)?;
                        self.local_absent(root, &stage[..physical_length])?;
                        pending_name(name, &mut physical)?;
                    } else {
                        self.local_no_pending(root, name)?;
                    }
                    self.local_load(root, &physical[..physical_length], name, None)?;
                    let suffix = if pending {
                        b" pending\n".as_slice()
                    } else {
                        b" local\n"
                    };
                    let end = self.listing_len + name_length + suffix.len();
                    if end > self.listing.len() { return Err(Error::Remote(-28)); }
                    self.listing[self.listing_len..self.listing_len + name_length].copy_from_slice(name);
                    self.listing[self.listing_len + name_length..end].copy_from_slice(suffix);
                    self.listing_len = end;
                    locals += 1;
                }
                offset += 4 + length;
            }
            Ok(())
        })();
        self.image.fill(0);
        self.workspace.fill(0);
        if result.is_err() {
            self.listing[initial..].fill(0);
            self.listing_len = initial;
        }
        result
    }

    pub(crate) fn runner_local(&mut self, name: &[u8]) -> Result<&[u8], Error> {
        self.image.fill(0);
        let result = (|| {
            let mut physical = [0; 30];
            let length = physical_name(name, false, &mut physical)?;
            let root = self.client.root()?;
            self.local_no_pending(root, name)?;
            let size = self.local_load(root, &physical[..length], name, None)?;
            let runner = self.payload.runner_image;
            let at = self.payload.runner_slot;
            self.image.copy_within(0..size, at);
            self.image[..at].copy_from_slice(&runner[..at]);
            self.image[at + size..at + PROGRAM].fill(0);
            self.image[at + PROGRAM..runner.len()].copy_from_slice(&runner[at + PROGRAM..]);
            Ok(runner.len())
        })();
        self.runner_result(result)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    extern crate std;
    use std::vec;

    use filesystem_service::{MAGIC, Message, put, word};
    use std::{
        boxed::Box,
        cell::RefCell,
        collections::{BTreeMap, VecDeque},
        rc::Rc,
        vec::Vec,
    };

    // This transport runs the real package/client code against checked frames.
    // The engine's authority and durable provider checks have their own tests.
    #[derive(Default)]
    struct Disk {
        files: BTreeMap<Vec<u8>, Vec<u8>>,
        handles: BTreeMap<u64, Vec<u8>>,
        replies: VecDeque<Result<Message, i64>>,
        body: Option<Message>,
        next: u64,
        mutations: usize,
        lose_reply: bool,
    }
    struct Wire(Rc<RefCell<Disk>>);
    fn reply() -> Message {
        let mut raw = [0; 64];
        raw[..8].copy_from_slice(MAGIC);
        put(&mut raw, 2, 1);
        raw
    }
    fn entry(token: u64, kind: u64, size: usize) -> Message {
        let mut raw = reply();
        put(&mut raw, 3, token);
        put(&mut raw, 4, kind);
        put(&mut raw, 5, size as u64);
        raw
    }
    impl Channel for Wire {
        fn send(&mut self, frame: &Message) -> Result<(), i64> {
            let mut d = self.0.borrow_mut();
            let mut raw = reply();
            if let Some(request) = d.body.take() {
                let size = word(&request, 5) as u32 as usize;
                let name = &frame[..size];
                match word(&request, 1) {
                    1 => {
                        assert_eq!(word(&request, 3), 1);
                        if let Some(file) = d.files.get(name) {
                            let token = d.next;
                            raw = entry(token, 2, file.len());
                            d.next += 1;
                            d.handles.insert(token, name.to_vec());
                        } else {
                            put(&mut raw, 1, (-2i64) as u64);
                        }
                    }
                    17 => {
                        let token = u64::from_le_bytes(frame[..8].try_into().unwrap());
                        let from = &frame[8..8 + size];
                        let to_len = (word(&request, 5) >> 32) as usize;
                        let to = &frame[8 + size..8 + size + to_len];
                        assert_eq!(d.handles.get(&token).unwrap(), from);
                        assert!(!d.files.contains_key(to));
                        let file = d.files.remove(from).unwrap();
                        d.files.insert(to.to_vec(), file);
                        *d.handles.get_mut(&token).unwrap() = to.to_vec();
                        d.mutations += 1;
                        put(&mut raw, 4, 1);
                        put(&mut raw, 6, 2);
                    }
                    9 => {
                        assert!(!d.handles.values().any(|n| n.as_slice() == name));
                        assert!(d.files.remove(name).is_some());
                        d.mutations += 1;
                        put(&mut raw, 4, 1);
                        put(&mut raw, 6, 2);
                    }
                    op => panic!("unexpected body {op}"),
                }
                if d.lose_reply && matches!(word(&request, 1), 9 | 17) {
                    d.lose_reply = false;
                    d.replies.push_back(Err(-5));
                } else {
                    d.replies.push_back(Ok(raw));
                }
                return Ok(());
            }
            match word(frame, 1) {
                1 | 9 | 17 => {
                    d.body = Some(*frame);
                    return Ok(());
                }
                2 => {
                    let name = d.handles.get(&word(frame, 3)).unwrap();
                    let file = d.files.get(name).unwrap();
                    let at = word(frame, 4) as usize;
                    let count = (word(frame, 5) as usize).min(file.len().saturating_sub(at));
                    let bytes = file[at..at + count].to_vec();
                    put(&mut raw, 5, count as u64);
                    d.replies.push_back(Ok(raw));
                    for chunk in bytes.chunks(64) {
                        let mut body = [0; 64];
                        body[..chunk.len()].copy_from_slice(chunk);
                        d.replies.push_back(Ok(body));
                    }
                    return Ok(());
                }
                3 => {
                    assert!(d.handles.remove(&word(frame, 3)).is_some());
                }
                op => panic!("unexpected request {op}"),
            }
            d.replies.push_back(Ok(raw));
            Ok(())
        }
        fn receive(&mut self, frame: &mut Message) -> Result<(), i64> {
            *frame = self.0.borrow_mut().replies.pop_front().unwrap()?;
            Ok(())
        }
        fn close(&mut self) -> [i64; 2] {
            [0, 0]
        }
    }
    fn session(disk: Rc<RefCell<Disk>>) -> Source<Wire> {
        {
            let mut d = disk.borrow_mut();
            d.replies.clear();
            d.handles.clear();
            d.body = None;
            d.next = 3;
            d.replies.extend([Ok(entry(1, 1, 0)), Ok(entry(2, 1, 0))]);
        }
        let client = Client::connect_home(Wire(disk), 1).ok().unwrap();
        let payload = Payload {
            image: &[],
            installed: &[],
            wc_image: &[],
            tools_image: &[],
            tools_installed: &[],
            runner_image: &[],
            runner_slot: 0,
            runner_delta: 65536,
            puff_sources: &[],
            zlib_sources: &[],
            make_image: &[],
            make_installed: &[],
            wc_installed: &[],
            #[cfg(fs_development_choices)]
            make_choice: None,
        };
        let mut slot = Box::<Source<Wire>>::new_uninit();
        // SAFETY: the box is exclusive. Initialize every field, then supply
        // the client and cache before constructing the initialized value.
        unsafe {
            Source::initialize(slot.as_mut_ptr(), payload);
            core::ptr::addr_of_mut!((*slot.as_mut_ptr()).client).write(client);
            core::ptr::addr_of_mut!((*slot.as_mut_ptr()).image)
                .write(Box::leak(vec![0; PROGRAM + 4096].into_boxed_slice()));
            *slot.assume_init()
        }
    }
    fn disk() -> Rc<RefCell<Disk>> {
        let mut file = header(b"freq", &program()).to_vec();
        file.extend_from_slice(&program());
        let mut d = Disk::default();
        d.files.insert(b"local-freq".to_vec(), file);
        d.files.insert(b"local-bc".to_vec(), b"unrelated".to_vec());
        Rc::new(RefCell::new(d))
    }

    #[test]
    fn pending_removal_rechecks_the_actual_record_across_sessions() {
        let disk = disk();
        let original = disk.borrow().files[b"local-freq".as_slice()].clone();
        let mut source = session(disk.clone());
        assert_eq!(source.withdraw_local(b"freq"), Ok(()));
        assert_eq!(disk.borrow().files[b"purge-freq".as_slice()], original);
        assert!(!disk.borrow().files.contains_key(b"local-freq".as_slice()));
        assert!(source.install_local(b"freq").is_err());
        assert!(source.verify_local(b"freq").is_err());
        assert_eq!(disk.borrow().mutations, 1);
        let mut cold = session(disk.clone());
        assert_eq!(cold.recover_local(b"freq"), Ok(()));
        assert_eq!(disk.borrow().mutations, 2);
        assert_eq!(disk.borrow().files[b"local-bc".as_slice()], b"unrelated");
        assert!(cold.recover_local(b"freq").is_err());
        assert!(cold.image.iter().chain(&cold.workspace).all(|b| *b == 0));
    }

    #[test]
    fn withdrawal_and_recovery_refuse_damage_foreign_records_and_collisions() {
        for case in 0..5 {
            let disk = disk();
            {
                let mut d = disk.borrow_mut();
                match case {
                    0 => {
                        d.files.get_mut(b"local-freq".as_slice()).unwrap()[0] ^= 1;
                    }
                    1 => {
                        d.files.get_mut(b"local-freq".as_slice()).unwrap()[88] ^= 1;
                    }
                    2 => {
                        d.files.insert(b"stage-freq".to_vec(), vec![]);
                    }
                    3 => {
                        d.files.insert(b"purge-freq".to_vec(), vec![]);
                    }
                    _ => {
                        let mut wrong = header(b"other", &program()).to_vec();
                        wrong.extend_from_slice(&program());
                        d.files.insert(b"local-freq".to_vec(), wrong);
                    }
                }
            }
            let before = disk.borrow().files.clone();
            assert!(session(disk.clone()).withdraw_local(b"freq").is_err());
            assert_eq!(disk.borrow().files, before);
            assert_eq!(disk.borrow().mutations, 0);
        }
        let disk = disk();
        assert_eq!(session(disk.clone()).withdraw_local(b"freq"), Ok(()));
        disk.borrow_mut()
            .files
            .get_mut(b"purge-freq".as_slice())
            .unwrap()[88] ^= 1;
        assert!(session(disk.clone()).recover_local(b"freq").is_err());
        assert_eq!(disk.borrow().mutations, 1);
    }

    #[test]
    fn lost_mutation_reply_never_replays_or_reports_missing_as_recovered() {
        for withdraw in [true, false] {
            let disk = disk();
            if !withdraw {
                assert_eq!(session(disk.clone()).withdraw_local(b"freq"), Ok(()));
            }
            disk.borrow_mut().lose_reply = true;
            let mut source = session(disk.clone());
            if withdraw {
                assert!(source.withdraw_local(b"freq").is_err());
            } else {
                assert!(source.recover_local(b"freq").is_err());
            }
            let mutations = disk.borrow().mutations;
            assert!(source.recover_local(b"freq").is_err());
            assert_eq!(disk.borrow().mutations, mutations);
            assert!(
                source
                    .image
                    .iter()
                    .chain(&source.workspace)
                    .all(|b| *b == 0)
            );
            let mut cold = session(disk.clone());
            if withdraw {
                assert_eq!(cold.recover_local(b"freq"), Ok(()));
            } else {
                assert!(cold.recover_local(b"freq").is_err());
            }
        }
    }

    fn program() -> [u8; 25] {
        let mut raw = [0; 25];
        raw[..8].copy_from_slice(b"AETC0003");
        raw[8] = 9;
        raw[16] = 1;
        raw[22..24].copy_from_slice(&4096u16.to_le_bytes());
        raw[24] = 0xc3;
        let checksum = raw[8..12].iter().chain(&raw[16..]).fold(2166136261u32, |h, b| {
            (h ^ u32::from(*b)).wrapping_mul(16777619)
        });
        raw[12..16].copy_from_slice(&checksum.to_le_bytes());
        raw
    }

    #[test]
    fn local_record_binds_name_size_bytes_and_current_runner() {
        let program = program();
        let raw = header(b"wordfreq", &program);
        assert_eq!(header_size(&raw, b"wordfreq", 89), Ok(25));
        assert!(local_program(&program, 65536));
        assert!(!local_program(&program, 65552));
        assert!(header_size(&raw, b"different", 89).is_err());
        for total in [0, 64, 88, 90, HEADER + PROGRAM + 1] {
            assert!(header_size(&raw, b"wordfreq", total).is_err());
        }
        for at in 0..32 {
            let mut changed = raw;
            changed[at] ^= 1;
            assert!(header_size(&changed, b"wordfreq", 89).is_err());
        }
        let mut changed = program;
        changed[24] ^= 1;
        assert_ne!(header(b"wordfreq", &changed)[32..], raw[32..]);
        assert!(!local_program(&changed, 65536));
        assert_ne!(header(b"other", &program)[32..], raw[32..]);
        assert_ne!(header(b"wordfreq", &program[..24])[32..], raw[32..]);
    }

    #[test]
    fn local_record_uses_sha256_and_protects_short_and_large_inputs() {
        // SHA-256 over the fixed prefix and payload is separately checked by
        // this known vector through the actual linked digest implementation.
        let mut digest = Sha256::new();
        digest.update(b"abc");
        assert_eq!(digest.finish(), [
            0xba, 0x78, 0x16, 0xbf, 0x8f, 0x01, 0xcf, 0xea,
            0x41, 0x41, 0x40, 0xde, 0x5d, 0xae, 0x22, 0x23,
            0xb0, 0x03, 0x61, 0xa3, 0x96, 0x17, 0x7a, 0x9c,
            0xb4, 0x10, 0xff, 0x61, 0xf2, 0x00, 0x15, 0xad,
        ]);
        for size in 0..25 {
            assert!(!local_program(&program()[..size], 65536));
        }
        let mut large = vec![0; PROGRAM];
        large[..25].copy_from_slice(&program());
        large[8..10].copy_from_slice(&((PROGRAM - 16) as u16).to_le_bytes());
        large[16..18].copy_from_slice(&((PROGRAM - 24) as u16).to_le_bytes());
        let checksum = large[8..12].iter().chain(&large[16..]).fold(2166136261u32, |h, b| {
            (h ^ u32::from(*b)).wrapping_mul(16777619)
        });
        large[12..16].copy_from_slice(&checksum.to_le_bytes());
        assert!(local_program(&large, 65536));
        let raw = header(b"wordfreq", &large);
        assert_eq!(header_size(&raw, b"wordfreq", HEADER + PROGRAM), Ok(PROGRAM));
        large.push(0);
        assert!(!local_program(&large, 65536));
    }

    #[test]
    fn physical_package_names_are_separate_from_commands_and_builtins() {
        let mut name = [0; 30];
        assert_eq!(physical_name(b"wordfreq", false, &mut name), Ok(14));
        assert_eq!(&name[..14], b"local-wordfreq");
        assert_eq!(physical_name(b"wordfreq", true, &mut name), Ok(14));
        assert_eq!(&name[..14], b"stage-wordfreq");
        assert_eq!(pending_name(b"wordfreq", &mut name), Ok(14));
        assert_eq!(&name[..14], b"purge-wordfreq");
        let longest = b"abcdefghijklmnopqrstuvwx";
        assert_eq!(pending_name(longest, &mut name), Ok(30));
        assert_eq!(&name[6..], longest);
        for bad in [b"".as_slice(), b"a/b", b"../x", b".hidden", b"bytecount", b"wc", b"make", b"cc", b"run", b"x.o"] {
            assert!(physical_name(bad, false, &mut name).is_err());
            assert!(pending_name(bad, &mut name).is_err());
        }
    }
}
