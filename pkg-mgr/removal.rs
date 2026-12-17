// SPDX-License-Identifier: BSD-2-Clause
//! One exclusive bytecount v2 root. No request contains a path or object handle.
type Id = (u64, u64);
type Pin = [u8; 32];
type Result<T> = core::result::Result<T, Blocked>;

#[derive(Debug, PartialEq)]
pub enum Blocked {
    Changed,
    Unknown,
}

pub trait Store {
    fn root(&mut self) -> Result<(Id, Id)>; // (pool, dataset), dataset root
    fn lookup(&mut self, parent: Id, name: &[u8], mode: u64) -> Result<(Id, usize)>; // length or complete child count
    fn compare(&mut self, file: Id, bytes: &[u8]) -> Result<()>;
    fn read(&mut self, file: Id, out: &mut [u8]) -> Result<()>;
    fn create(&mut self, parent: Id, name: &[u8], directory: bool) -> Result<()>;
    fn write(&mut self, file: Id, bytes: &[u8]) -> Result<()>;
    fn rename(
        &mut self,
        src: Id,
        name: &[u8],
        dst: Id,
        new: &[u8],
        child: Id,
        dir: bool,
    ) -> Result<()>;
    fn cleanup(
        &mut self,
        parent: Id,
        name: &[u8],
        child: Id,
        progress: Id,
        pin: &Pin,
        step: usize,
    ) -> Result<()>;
    fn digest(&self, bytes: &[u8]) -> Pin;
}
pub struct Package<'a> {
    pub record: &'a [u8; 1221],
    pub binary: &'a [u8],
    pub license: &'a [u8],
}

// Index order fixes the meaning of each identity in the v1 intent.
const PKG: usize = 0;
const PACKAGES: usize = 3;
const STAGE: usize = 5;
const RECORD: usize = 8;
const PAYLOAD: usize = 9;
const HISTORY: usize = 18;
const TX: usize = 19;
const INTENT: usize = 20;
const PROGRESS: usize = 21;
const COUNT: usize = 22;
const DIR: u64 = 0o040700;
const FILE: u64 = 0o100600;
const TREE: [(usize, &[u8], u64); COUNT] = [
    (COUNT, b"pkg", DIR),
    (PKG, b".pkg-mgr-root", FILE),
    (PKG, b"state", DIR),
    (2, b"packages", DIR),
    (2, b"world", FILE),
    (PKG, b"stage", DIR),
    (PKG, b"input", FILE),
    (PKG, b"output", FILE),
    (PACKAGES, b"bytecount.tsv", FILE),
    (STAGE, b"bytecount", DIR),
    (PAYLOAD, b"usr", DIR),
    (10, b"local", DIR),
    (11, b"bin", DIR),
    (11, b"share", DIR),
    (13, b"licenses", DIR),
    (14, b"bytecount", DIR),
    (12, b"bytecount", 0o100755),
    (15, b"LICENSE", 0o100644),
    (PKG, b"removals", DIR),
    (PKG, b".removal", DIR),
    (TX, b"intent", FILE),
    (TX, b"progress", FILE),
];
const CLEAN: [usize; 9] = [16, 17, 15, 14, 12, 13, 11, 10, 9];
const PREPARING: &[u8] = b".prepare";
const HEADER: usize = 72 + (COUNT + 2) * 16;
const INTENT_LEN: usize = HEADER + 1221;

fn check(ok: bool) -> Result<()> {
    if ok {
        Ok(())
    } else {
        Err(Blocked::Changed)
    }
}

fn hex(pin: &Pin) -> [u8; 64] {
    let mut name = [0; 64];
    let digits = b"0123456789abcdef";
    for (chunk, byte) in name.as_chunks_mut::<2>().0.iter_mut().zip(pin) {
        chunk[0] = digits[usize::from(byte >> 4)];
        chunk[1] = digits[usize::from(byte & 15)];
    }
    name
}

fn key(intent: &mut [u8; INTENT_LEN], index: usize, value: Id, binding: bool) -> Result<()> {
    let start = 72 + index * 16;
    let bytes = &mut intent[start..start + 16];
    check(value.0 != 0 && value.1 != 0)?;
    if binding {
        bytes[..8].copy_from_slice(&value.0.to_le_bytes());
        bytes[8..].copy_from_slice(&value.1.to_le_bytes());
    }
    check(bytes[..8] == value.0.to_le_bytes() && bytes[8..] == value.1.to_le_bytes())
}

#[derive(Clone, Copy, PartialEq)]
enum Phase {
    Fresh,
    Preparing,
    Ready,
    Published(u8),
}

struct Operation<'a> {
    package: Package<'a>,
    intent: [u8; INTENT_LEN],
    pin: Pin,
    ids: [Id; COUNT],
}

impl Operation<'_> {
    // A complete listing plus a successful lookup of each distinct expected
    // name excludes extra entries. Never treat a lookup failure as absence.
    fn inspect(&mut self, s: &mut impl Store, phase: Phase) -> Result<()> {
        let checkpoint = match phase {
            Phase::Published(n) => n,
            _ => 0,
        };
        let gone = usize::from(checkpoint.saturating_sub(3).min(9));
        let (storage, root) = s.root()?;
        let binding = phase == Phase::Fresh;
        key(&mut self.intent, COUNT, storage, binding)?;
        key(&mut self.intent, COUNT + 1, root, binding)?;
        let receipt = hex(&self.pin);
        let mut remaining = [0usize; COUNT];
        let mut progress = [0u8; 41];
        progress[..32].copy_from_slice(&self.pin);
        progress[32..32 + gone].fill(1);
        self.ids.fill((0, 0));
        // Observe the transaction before resolving the two movable objects.
        for id in (0..RECORD).chain(HISTORY..COUNT).chain(RECORD..HISTORY) {
            if (binding && id >= HISTORY) || CLEAN[..gone].contains(&id) {
                continue;
            }
            let (parent, name, mode) = TREE[id];
            let (parent, name) = match id {
                TX if checkpoint == 13 => (HISTORY, receipt.as_slice()),
                TX if checkpoint == 0 => (PKG, PREPARING),
                RECORD if checkpoint >= 3 => (TX, b"record".as_slice()),
                PAYLOAD if checkpoint >= 2 => (TX, b"payload".as_slice()),
                _ => (parent, name),
            };
            let base = if id == PKG {
                root
            } else {
                remaining[parent] = remaining[parent].checked_sub(1).ok_or(Blocked::Changed)?;
                self.ids[parent]
            };
            let (node, length) = s.lookup(base, name, mode)?;
            check(node.0 != root.0 && self.ids.iter().all(|other| other.0 != node.0))?;
            self.ids[id] = node;
            key(
                &mut self.intent,
                id,
                node,
                binding || phase == Phase::Preparing && id >= HISTORY,
            )?;
            if mode == DIR {
                remaining[id] = length;
                continue;
            }
            let expected: &[u8] = match id {
                1 => b"pkg-mgr-fixture-v1\n",
                4 => b"",
                6 => b"abcdef",
                7 => b"6\n",
                RECORD => self.package.record,
                16 => self.package.binary,
                17 => self.package.license,
                INTENT | PROGRESS if phase == Phase::Preparing => b"",
                INTENT => &self.intent,
                PROGRESS => &progress,
                _ => return Err(Blocked::Changed),
            };
            check(length == expected.len())?;
            s.compare(node, expected)?;
        }
        check(remaining == [0; COUNT])
    }

    fn prepare(&mut self, s: &mut impl Store) -> Result<()> {
        self.inspect(s, Phase::Fresh)?;
        let pkg = self.ids[PKG];
        s.create(pkg, PREPARING, true)?;
        let (tx, n) = s.lookup(pkg, PREPARING, DIR)?;
        check(n == 0)?;
        s.create(pkg, b"removals", true)?;
        s.create(tx, b"intent", false)?;
        s.create(tx, b"progress", false)?;
        self.inspect(s, Phase::Preparing)?;
        check(self.ids[TX] == tx)?;
        self.pin = s.digest(&self.intent);
        check(self.pin != [0; 32])?;
        s.write(self.ids[INTENT], &self.intent)?;
        let mut progress = [0; 41];
        progress[..32].copy_from_slice(&self.pin);
        s.write(self.ids[PROGRESS], &progress)?;
        self.inspect(s, Phase::Ready)?;
        s.rename(pkg, PREPARING, pkg, b".removal", tx, true)
    }

    fn reopen(&mut self, s: &mut impl Store, checkpoint: u8, request: &[u8; 106]) -> Result<()> {
        let (_, root) = s.root()?;
        let (pkg, _) = s.lookup(root, b"pkg", DIR)?;
        let (tx, _) = if checkpoint == 13 {
            let (history, _) = s.lookup(pkg, b"removals", DIR)?;
            s.lookup(history, &hex(&self.pin), DIR)?
        } else {
            s.lookup(pkg, b".removal", DIR)?
        };
        let (file, n) = s.lookup(tx, b"intent", FILE)?;
        check(n == INTENT_LEN)?;
        s.read(file, &mut self.intent)?;
        self.verify_intent(s, request)
    }

    fn verify_intent(&self, s: &impl Store, request: &[u8; 106]) -> Result<()> {
        check(
            s.digest(&self.intent) == self.pin
                && self.intent[..72] == request[..72]
                && self.intent[HEADER..] == self.package.record[..],
        )
    }

    fn advance(&self, s: &mut impl Store, checkpoint: u8) -> Result<()> {
        let ids = &self.ids;
        match checkpoint {
            1 => s.rename(
                ids[STAGE],
                b"bytecount",
                ids[TX],
                b"payload",
                ids[PAYLOAD],
                true,
            ),
            2 => s.rename(
                ids[PACKAGES],
                b"bytecount.tsv",
                ids[TX],
                b"record",
                ids[RECORD],
                false,
            ),
            3..=11 => {
                let step = usize::from(checkpoint - 3);
                let id = CLEAN[step];
                let (parent, name) = if id == PAYLOAD {
                    (TX, b"payload".as_slice())
                } else {
                    (TREE[id].0, TREE[id].1)
                };
                s.cleanup(ids[parent], name, ids[id], ids[PROGRESS], &self.pin, step)
            }
            12 => s.rename(
                ids[PKG],
                b".removal",
                ids[HISTORY],
                &hex(&self.pin),
                ids[TX],
                true,
            ),
            _ => Err(Blocked::Changed),
        }
    }
}

// Package comes from the independently pinned, verified 19-member build.
// Only the first request may mint an intent. A caller that loses a response
// must inspect the stopped media before selecting an exact recovery point.
pub fn run(s: &mut impl Store, package: Package<'_>, request: &[u8; 106]) -> Result<Pin> {
    let (from, to) = (request[104], request[105]);
    check(
        &request[..8] == b"AERM0001"
            && request[8..40] == s.digest(package.record)
            && request[40..72] != [0; 32]
            && (from < to && to <= 13 || from == 13 && to == 13)
            && (from != 0 || to == 1)
            && (from == 0) == (request[72..104] == [0; 32]),
    )?;
    let mut op = Operation {
        package,
        intent: [0; INTENT_LEN],
        pin: [0; 32],
        ids: [(0, 0); COUNT],
    };
    op.pin.copy_from_slice(&request[72..104]);
    if from == 0 {
        op.intent[..72].copy_from_slice(&request[..72]);
        op.intent[HEADER..].copy_from_slice(op.package.record);
        op.prepare(s)?;
    } else {
        op.reopen(s, from, request)?;
        #[cfg(fs_removal_recovery_controls)]
        if (from, to) == (1, 2) {
            // Only the qualification image for the first recovery includes
            // these negative checks. Exercise the same admission predicate
            // against the real disk bytes before allowing any mutation.
            let mut stale = *request;
            stale[40] ^= 1;
            check(op.verify_intent(s, &stale) == Err(Blocked::Changed))?;
            // Damage a saved object identity in memory. Keep the disk intact.
            op.intent[72] ^= 1;
            check(op.verify_intent(s, request) == Err(Blocked::Changed))?;
            // Never advance from that buffer, even after the expected refusal.
            op.reopen(s, from, request)?;
        }
    }
    for current in from.max(1)..=to {
        op.inspect(s, Phase::Published(current))?;
        if current < to {
            op.advance(s, current)?;
        }
    }
    Ok(op.pin)
}
