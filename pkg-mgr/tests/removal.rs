// SPDX-License-Identifier: BSD-2-Clause
//! Actual transaction policy with controlled storage observations and effects.
//! AETHER_REMOVAL_FIXTURE selects the reviewed nineteen-member offline build.
#[path = "../removal.rs"]
mod removal;
use removal::{Blocked, Package, Store};
use std::collections::BTreeMap;
use std::path::PathBuf;

type Id = (u64, u64);
type Result<T> = std::result::Result<T, Blocked>;

// The installed host's existing SHA-256 implementation. This test creates no
// digest implementation and makes no runtime product claim for the host.
#[link(name = "System")]
extern "C" {
    fn CC_SHA256(data: *const u8, length: u32, output: *mut u8) -> *mut u8;
}
fn digest(data: &[u8]) -> [u8; 32] {
    let mut out = [0; 32];
    // SAFETY: immutable initialized input and disjoint writable32-byte output.
    unsafe {
        CC_SHA256(
            data.as_ptr(),
            data.len().try_into().unwrap(),
            out.as_mut_ptr(),
        )
    };
    out
}

struct Inputs {
    record: [u8; 1221],
    binary: Vec<u8>,
    license: Vec<u8>,
}
impl Inputs {
    fn load() -> Self {
        let root = PathBuf::from(
            std::env::var_os("AETHER_REMOVAL_FIXTURE").expect("set AETHER_REMOVAL_FIXTURE"),
        );
        Self {
            record: std::fs::read(root.join("package.tsv"))
                .unwrap()
                .try_into()
                .unwrap(),
            binary: std::fs::read(root.join("bytecount.elf")).unwrap(),
            license: std::fs::read(root.join("LICENSE")).unwrap(),
        }
    }
    fn package(&self) -> Package<'_> {
        Package {
            record: &self.record,
            binary: &self.binary,
            license: &self.license,
        }
    }
    fn request(&self, from: u8, to: u8, pin: [u8; 32]) -> [u8; 106] {
        let mut out = [0; 106];
        out[..8].copy_from_slice(b"AERM0001");
        out[8..40].copy_from_slice(&digest(&self.record));
        out[40..72].fill(7);
        out[72..104].copy_from_slice(&pin);
        out[104] = from;
        out[105] = to;
        out
    }
}
#[derive(Clone, Debug, PartialEq)]
struct Entry {
    parent: Id,
    name: Vec<u8>,
    mode: u64,
    data: Vec<u8>,
}
#[derive(Clone)]
struct Disk {
    entries: BTreeMap<Id, Entry>,
    pool: Id,
    root: Id,
    next: u64,
    mutations: usize,
    fail: Option<(usize, bool)>,
    effects: Vec<String>,
    failed: bool,
    reads: usize,
    fail_read: Option<usize>,
}
impl Disk {
    fn new(input: &Inputs) -> Self {
        let mut disk = Self {
            entries: BTreeMap::new(),
            pool: (11, 22),
            root: (1, 1),
            next: 100,
            mutations: 0,
            fail: None,
            effects: vec![],
            failed: false,
            reads: 0,
            fail_read: None,
        };
        disk.entries.insert(
            disk.root,
            Entry {
                parent: disk.root,
                name: vec![],
                mode: 0o040700,
                data: vec![],
            },
        );
        let dirs = [
            "pkg",
            "pkg/state",
            "pkg/state/packages",
            "pkg/stage",
            "pkg/stage/bytecount",
            "pkg/stage/bytecount/usr",
            "pkg/stage/bytecount/usr/local",
            "pkg/stage/bytecount/usr/local/bin",
            "pkg/stage/bytecount/usr/local/share",
            "pkg/stage/bytecount/usr/local/share/licenses",
            "pkg/stage/bytecount/usr/local/share/licenses/bytecount",
        ];
        for path in dirs {
            disk.add(path, 0o040700, vec![]);
        }
        disk.add(
            "pkg/.pkg-mgr-root",
            0o100600,
            b"pkg-mgr-fixture-v1\n".to_vec(),
        );
        disk.add("pkg/state/world", 0o100600, vec![]);
        disk.add(
            "pkg/state/packages/bytecount.tsv",
            0o100600,
            input.record.to_vec(),
        );
        disk.add("pkg/input", 0o100600, b"abcdef".to_vec());
        disk.add("pkg/output", 0o100600, b"6\n".to_vec());
        disk.add(
            "pkg/stage/bytecount/usr/local/bin/bytecount",
            0o100755,
            input.binary.clone(),
        );
        disk.add(
            "pkg/stage/bytecount/usr/local/share/licenses/bytecount/LICENSE",
            0o100644,
            input.license.clone(),
        );
        disk.add("outside-sentinel", 0o100600, b"unrelated bytes".to_vec());
        disk
    }
    fn find(&self, path: &str) -> Id {
        let mut current = self.root;
        for name in path.split('/').filter(|p| !p.is_empty()) {
            current = self
                .entries
                .iter()
                .find(|(_, e)| e.parent == current && e.name == name.as_bytes())
                .map(|(id, _)| *id)
                .unwrap_or_else(|| panic!("missing {path}"));
        }
        current
    }
    fn add(&mut self, path: &str, mode: u64, data: Vec<u8>) -> Id {
        let (parent, name) = path
            .rsplit_once('/')
            .map_or((self.root, path), |(p, n)| (self.find(p), n));
        let id = (self.next, 9);
        self.next += 1;
        self.entries.insert(
            id,
            Entry {
                parent,
                name: name.as_bytes().to_vec(),
                mode,
                data,
            },
        );
        id
    }
    fn child(&self, parent: Id, name: &[u8]) -> Result<Id> {
        self.entries
            .iter()
            .find(|(id, e)| **id != self.root && e.parent == parent && e.name == name)
            .map(|(id, _)| *id)
            .ok_or(Blocked::Changed)
    }
    fn begin(&mut self) -> Result<()> {
        assert!(!self.failed, "policy retried after unknown mutation");
        self.mutations += 1;
        if self.fail == Some((self.mutations, false)) {
            self.failed = true;
            Err(Blocked::Unknown)
        } else {
            Ok(())
        }
    }
    fn finish(&mut self, label: String) -> Result<()> {
        self.effects.push(label);
        if self.fail == Some((self.mutations, true)) {
            self.failed = true;
            Err(Blocked::Unknown)
        } else {
            Ok(())
        }
    }
    fn read_attempt(&mut self) -> Result<()> {
        self.reads += 1;
        if self.fail_read == Some(self.reads) {
            Err(Blocked::Unknown)
        } else {
            Ok(())
        }
    }
    fn observe(&mut self) {
        self.fail = None;
        self.failed = false;
    }
    fn sentinel(&self) -> Entry {
        self.entries[&self.find("outside-sentinel")].clone()
    }
}
impl Store for Disk {
    fn root(&mut self) -> Result<(Id, Id)> {
        self.read_attempt()?;
        Ok((self.pool, self.root))
    }
    fn lookup(&mut self, parent: Id, name: &[u8], mode: u64) -> Result<(Id, usize)> {
        self.read_attempt()?;
        let id = self.child(parent, name)?;
        let entry = &self.entries[&id];
        if entry.mode != mode {
            return Err(Blocked::Changed);
        }
        let count = if mode & 0o170000 == 0o040000 {
            self.entries
                .iter()
                .filter(|(key, e)| **key != id && e.parent == id)
                .count()
        } else {
            entry.data.len()
        };
        Ok((id, count))
    }
    fn compare(&mut self, file: Id, bytes: &[u8]) -> Result<()> {
        self.read_attempt()?;
        if self.entries.get(&file).is_some_and(|e| e.data == bytes) {
            Ok(())
        } else {
            Err(Blocked::Changed)
        }
    }
    fn read(&mut self, file: Id, out: &mut [u8]) -> Result<()> {
        self.read_attempt()?;
        let entry = self.entries.get(&file).ok_or(Blocked::Changed)?;
        if out.len() != entry.data.len() {
            return Err(Blocked::Changed);
        }
        out.copy_from_slice(&entry.data);
        Ok(())
    }
    fn create(&mut self, parent: Id, name: &[u8], directory: bool) -> Result<()> {
        self.begin()?;
        if self.child(parent, name).is_ok() {
            return Err(Blocked::Changed);
        }
        let id = (self.next, 9);
        self.next += 1;
        self.entries.insert(
            id,
            Entry {
                parent,
                name: name.to_vec(),
                mode: if directory { 0o040700 } else { 0o100600 },
                data: vec![],
            },
        );
        self.finish(format!("create {}", String::from_utf8_lossy(name)))
    }
    fn write(&mut self, file: Id, bytes: &[u8]) -> Result<()> {
        self.begin()?;
        self.entries.get_mut(&file).ok_or(Blocked::Changed)?.data = bytes.to_vec();
        self.finish("write".into())
    }
    fn rename(
        &mut self,
        src: Id,
        name: &[u8],
        dst: Id,
        new: &[u8],
        child: Id,
        dir: bool,
    ) -> Result<()> {
        self.begin()?;
        if self.child(src, name)? != child
            || self.child(dst, new).is_ok()
            || (self.entries[&child].mode & 0o170000 == 0o040000) != dir
        {
            return Err(Blocked::Changed);
        }
        let e = self.entries.get_mut(&child).unwrap();
        e.parent = dst;
        e.name = new.to_vec();
        self.finish(format!("move {}", String::from_utf8_lossy(name)))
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
        self.begin()?;
        let p = &self.entries[&progress].data;
        assert_eq!(p.len(), 41);
        assert_eq!(&p[..32], pin);
        assert_eq!(&p[32..32 + step], vec![1; step]);
        assert!(p[32 + step..].iter().all(|v| *v == 0));
        assert_eq!(self.child(parent, name)?, child);
        assert!(!self
            .entries
            .iter()
            .any(|(key, e)| *key != child && e.parent == child));
        self.entries.remove(&child);
        self.entries.get_mut(&progress).unwrap().data[32 + step] = 1;
        self.finish(format!("cleanup {step}"))
    }
    fn digest(&self, bytes: &[u8]) -> [u8; 32] {
        digest(bytes)
    }
}

fn prepare(input: &Inputs) -> (Disk, [u8; 32]) {
    let mut disk = Disk::new(input);
    let request = input.request(0, 1, [0; 32]);
    let pin =
        removal::run(&mut disk, input.package(), &request).expect("prepare exact installed tree");
    (disk, pin)
}
#[test]
fn every_checkpoint_reopens_and_finishes_with_retained_record() {
    let input = Inputs::load();
    let (mut disk, pin) = prepare(&input);
    let sentinel = disk.sentinel();
    for checkpoint in 1..13 {
        let request = input.request(checkpoint, checkpoint + 1, pin);
        assert_eq!(
            removal::run(&mut disk, input.package(), &request),
            Ok(pin),
            "checkpoint {checkpoint}"
        );
        assert_eq!(disk.sentinel(), sentinel);
    }
    assert_eq!(
        disk.effects
            .iter()
            .filter(|s| s.starts_with("cleanup"))
            .count(),
        9
    );
    assert_eq!(disk.mutations, 19);
    let before = disk.entries.clone();
    assert_eq!(
        removal::run(&mut disk, input.package(), &input.request(13, 13, pin)),
        Ok(pin)
    );
    assert_eq!(disk.entries, before);
    assert_eq!(disk.mutations, 19);
}
#[test]
fn complete_suffix_can_finish_in_one_invocation() {
    let input = Inputs::load();
    let (mut disk, pin) = prepare(&input);
    assert_eq!(
        removal::run(&mut disk, input.package(), &input.request(1, 13, pin)),
        Ok(pin)
    );
    assert_eq!(disk.mutations, 19);
    assert!(disk.reads < 8192);
}

#[test]
fn interrupted_preparation_preserves_the_installed_package() {
    let input = Inputs::load();
    for boundary in 1..=7 {
        for after in [false, true] {
            let mut disk = Disk::new(&input);
            let sentinel = disk.sentinel();
            let original_record =
                disk.entries[&disk.find("pkg/state/packages/bytecount.tsv")].clone();
            let original_binary =
                disk.entries[&disk.find("pkg/stage/bytecount/usr/local/bin/bytecount")].clone();
            disk.fail = Some((boundary, after));
            assert_eq!(
                removal::run(&mut disk, input.package(), &input.request(0, 1, [0; 32])),
                Err(Blocked::Unknown)
            );
            assert_eq!(disk.mutations, boundary);
            assert_eq!(
                disk.entries[&disk.find("pkg/state/packages/bytecount.tsv")],
                original_record
            );
            assert_eq!(
                disk.entries[&disk.find("pkg/stage/bytecount/usr/local/bin/bytecount")],
                original_binary
            );
            assert_eq!(disk.sentinel(), sentinel);
            // Only an independently observed published intent can be resumed.
            if boundary == 7 && after {
                disk.observe();
                let intent = disk.find("pkg/.removal/intent");
                let pin = digest(&disk.entries[&intent].data);
                assert_eq!(
                    removal::run(&mut disk, input.package(), &input.request(1, 13, pin)),
                    Ok(pin)
                );
            }
        }
    }
}

#[test]
fn lost_effect_responses_stop_and_require_the_observed_checkpoint() {
    let input = Inputs::load();
    let (mut reference, pin) = prepare(&input);
    for checkpoint in 1..13 {
        for after in [false, true] {
            let mut disk = reference.clone();
            let sentinel = disk.sentinel();
            let n = disk.mutations;
            disk.fail = Some((n + 1, after));
            assert_eq!(
                removal::run(
                    &mut disk,
                    input.package(),
                    &input.request(checkpoint, checkpoint + 1, pin)
                ),
                Err(Blocked::Unknown)
            );
            assert_eq!(disk.mutations, n + 1, "no retry at checkpoint {checkpoint}");
            assert_eq!(disk.sentinel(), sentinel);
            // In the real system this choice belongs to the stopped-media
            // observer. The fixture knows which atomic effect happened.
            disk.observe();
            let actual = checkpoint + u8::from(after);
            let before = disk.entries.clone();
            if after && checkpoint < 12 {
                assert_eq!(
                    removal::run(
                        &mut disk,
                        input.package(),
                        &input.request(checkpoint, checkpoint + 1, pin)
                    ),
                    Err(Blocked::Changed)
                );
                assert_eq!(disk.entries, before);
            }
            assert_eq!(
                removal::run(&mut disk, input.package(), &input.request(actual, 13, pin)),
                Ok(pin)
            );
            assert_eq!(disk.sentinel(), sentinel);
        }
        assert_eq!(
            removal::run(
                &mut reference,
                input.package(),
                &input.request(checkpoint, checkpoint + 1, pin)
            ),
            Ok(pin)
        );
    }
}

#[test]
fn changed_inputs_stop_before_preparing_any_transaction() {
    let input = Inputs::load();
    for change in 0..8 {
        let mut disk = Disk::new(&input);
        match change {
            0 => {
                let id = disk.find("pkg/state/world");
                disk.entries.get_mut(&id).unwrap().data = b"bytecount\n".to_vec();
            }
            1 => {
                disk.add(
                    "pkg/state/packages/dependent.tsv",
                    0o100600,
                    b"dependency\tbytecount\n".to_vec(),
                );
            }
            2 => {
                let id = disk.find("pkg/stage/bytecount/usr/local/bin/bytecount");
                disk.entries.get_mut(&id).unwrap().data[0] ^= 1;
            }
            3 => {
                let id =
                    disk.find("pkg/stage/bytecount/usr/local/share/licenses/bytecount/LICENSE");
                disk.entries.get_mut(&id).unwrap().mode = 0o100600;
            }
            4 => {
                disk.add(
                    "pkg/stage/bytecount/unowned",
                    0o100600,
                    b"preserve".to_vec(),
                );
            }
            5 => {
                disk.add("pkg/.replacement", 0o040700, vec![]);
            }
            6 => {
                disk.add("pkg/.removal", 0o040700, vec![]);
            }
            _ => {
                let id = disk.find("pkg/.pkg-mgr-root");
                disk.entries.get_mut(&id).unwrap().mode = 0o120777;
            }
        }
        let before = disk.entries.clone();
        assert_eq!(
            removal::run(&mut disk, input.package(), &input.request(0, 1, [0; 32])),
            Err(Blocked::Changed),
            "change {change}"
        );
        assert_eq!(disk.entries, before);
        assert_eq!(disk.mutations, 0);
    }
}

#[test]
fn recovery_rejects_changed_identity_content_progress_and_pin() {
    let input = Inputs::load();
    let (original, pin) = prepare(&input);
    for change in 0..10 {
        let mut disk = original.clone();
        let mut request = input.request(1, 13, pin);
        match change {
            0 => disk.pool.0 += 1,
            1 => disk.pool.1 += 1,
            2 => {
                let id = disk.find("pkg/state/packages/bytecount.tsv");
                let e = disk.entries.remove(&id).unwrap();
                disk.entries.insert((id.0, id.1 + 1), e);
            }
            3 => {
                let id = disk.find("pkg/state/world");
                disk.entries.get_mut(&id).unwrap().data = b"other\n".to_vec();
            }
            4 => {
                let id = disk.find("pkg/.removal/intent");
                disk.entries.get_mut(&id).unwrap().data[60] ^= 1;
            }
            5 => {
                let id = disk.find("pkg/.removal/progress");
                disk.entries.get_mut(&id).unwrap().data[32] = 1;
            }
            6 => {
                let id = disk.find("pkg/.removal/progress");
                disk.entries.get_mut(&id).unwrap().data[40] = 1;
            }
            7 => request[72] ^= 1,
            8 => {
                disk.add("pkg/.removal/injected", 0o100600, vec![]);
            }
            _ => {
                let id = disk.find("pkg/input");
                disk.entries.get_mut(&id).unwrap().data = b"changed".to_vec();
            }
        }
        let before = disk.entries.clone();
        let mutations = disk.mutations;
        assert_eq!(
            removal::run(&mut disk, input.package(), &request),
            Err(Blocked::Changed),
            "change {change}"
        );
        assert_eq!(disk.entries, before);
        assert_eq!(disk.mutations, mutations);
    }
}

#[test]
fn completed_receipt_cannot_remove_a_reinstalled_package() {
    let input = Inputs::load();
    let (mut disk, pin) = prepare(&input);
    assert_eq!(
        removal::run(&mut disk, input.package(), &input.request(1, 13, pin)),
        Ok(pin)
    );
    disk.add(
        "pkg/state/packages/bytecount.tsv",
        0o100600,
        input.record.to_vec(),
    );
    disk.add("pkg/stage/bytecount", 0o040700, vec![]);
    let before = disk.entries.clone();
    let n = disk.mutations;
    assert_eq!(
        removal::run(&mut disk, input.package(), &input.request(13, 13, pin)),
        Err(Blocked::Changed)
    );
    assert_eq!(disk.entries, before);
    assert_eq!(disk.mutations, n);
}

#[test]
fn malformed_requests_never_start_effects() {
    let input = Inputs::load();
    for change in 0..7 {
        let mut disk = Disk::new(&input);
        let mut request = input.request(0, 1, [0; 32]);
        match change {
            0 => request[0] ^= 1,
            1 => request[8] ^= 1,
            2 => request[40..72].fill(0),
            3 => request[72] = 1,
            4 => request[105] = 2,
            5 => request[104] = 14,
            _ => request[105] = 0,
        }
        let before = disk.entries.clone();
        assert_eq!(
            removal::run(&mut disk, input.package(), &request),
            Err(Blocked::Changed)
        );
        assert_eq!(disk.entries, before);
        assert_eq!(disk.mutations, 0);
    }
}

#[test]
fn denied_or_lost_observation_never_authorizes_a_cleanup() {
    let input = Inputs::load();
    let (original, pin) = prepare(&input);
    let mut measured = original.clone();
    let start = measured.reads;
    assert_eq!(
        removal::run(&mut measured, input.package(), &input.request(1, 2, pin)),
        Ok(pin)
    );
    for at in start + 1..=measured.reads {
        let mut disk = original.clone();
        disk.fail_read = Some(at);
        let sentinel = disk.sentinel();
        assert_eq!(
            removal::run(&mut disk, input.package(), &input.request(1, 2, pin)),
            Err(Blocked::Unknown)
        );
        assert_eq!(disk.reads, at);
        assert_eq!(disk.sentinel(), sentinel);
        assert!(!disk.effects.iter().any(|e| e.starts_with("cleanup")));
    }
}
