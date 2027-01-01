// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! One query session owns verified persisted inputs and its volatile scratch.
#[cfg(all(
    fs_development_cc,
    any(not(fs_development_make), not(fs_development), fs_development_disk)
))]
compile_error!("development cc requires the embedded development Make profile");
#[cfg(all(
    fs_development_terminal,
    any(not(fs_development), all(fs_development_make, not(fs_development_cc)))
))]
compile_error!("development terminal requires base or compiler development");
#[cfg(all(native_rescue_tr, any(not(native_rescue_tools), not(fs_development),
    not(fs_package_import), fs_development_make, fs_development_disk, fs_development_cc)))]
compile_error!("rescue tr requires the base diskless tools filesystem profile");
#[cfg(all(native_rescue_set, any(not(native_rescue_tools), native_rescue_tr,
    not(fs_development), not(fs_package_import), fs_development_make,
    fs_development_disk, fs_development_cc)))]
compile_error!("rescue set requires the exclusive base rescue tools filesystem profile");
#[cfg(all(native_rescue_storage, any(not(native_rescue_set), not(native_rescue_tools), native_rescue_diskless)))]
compile_error!("storage rescue requires the closed storage set filesystem profile");
#[cfg(all(native_rescue_paths, not(native_rescue_storage)))]
compile_error!("path rescue requires the storage rescue profile");
#[cfg(all(native_rescue_names, not(native_rescue_paths)))]
compile_error!("name rescue requires the path rescue profile");
#[cfg(all(native_rescue_inspect, not(native_rescue_names)))]
compile_error!("inspection rescue requires the named rescue profile");
#[cfg(all(native_rescue_transform, not(native_rescue_inspect)))]
compile_error!("transformation rescue requires the inspection rescue profile");
#[cfg(all(native_rescue_dirs, not(native_rescue_transform)))]
compile_error!("directory rescue requires transformation rescue");
#[cfg(all(native_rescue_backup, not(native_rescue_dirs)))]
compile_error!("backup rescue requires directory rescue");
#[cfg(all(native_rescue_select,not(native_rescue_backup)))]
compile_error!("selection rescue requires backup rescue");
#[cfg(all(native_rescue_move, not(native_rescue_select)))]
compile_error!("move rescue requires selection rescue");
use core::mem::MaybeUninit;
use filesystem_client::{Client, Handle, Kind, NamespaceMutation};
pub use filesystem_client::{ConnectFailure, Error};
use filesystem_service::Channel;
#[cfg(not(fs_package_import))]
#[path = "../../../sys-init/prototypes/native-filesystem-session/query_assets.rs"]
pub mod assets;
#[cfg(all(fs_package_import, not(fs_development)))]
#[path = "../../../sys-init/prototypes/native-filesystem-session/import_assets.rs"]
pub mod assets;
#[cfg(not(fs_development))]
pub use assets::Payload;
#[cfg(fs_development)]
pub use source::Payload;
#[path = "file-descriptions.rs"]
#[allow(dead_code)]
mod descriptions;
use descriptions::{Descriptions, Failure, Seek, Store};
#[cfg(all(fs_package_import, not(fs_development)))]
#[path = "import-namespace.rs"]
pub mod import_namespace;
#[cfg_attr(not(fs_development), path = "query-store.rs")]
#[cfg_attr(fs_development, path = "development-store.rs")]
mod source;
pub use source::Caches;
use source::{Open, Source};
#[cfg(all(fs_package_import, not(fs_development)))]
#[path = "import-callback.rs"]
mod import_callback;
#[cfg(all(fs_package_import, not(fs_development)))]
use import_callback::Grant;
#[cfg(all(fs_package_import, not(fs_development)))]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Scope {
    Full,
    Find {
        grant: Grant,
        output: Option<u8>,
    },
    FindCopy {
        grant: Grant,
        output: Option<u8>,
        origin: Binding,
    },
    Callback {
        grant: Grant,
        output: Option<u8>,
    },
}
pub const MAGIC: &[u8; 8] = b"AEFP0009";
pub const SNAPSHOT_BYTES: usize = 0;
pub const SHUTDOWN_REQUESTS: u32 = 6;
const VIEWS: usize = if cfg!(fs_package_import) { 9 } else { 5 };
const PROCESS_EPOCHS: u8 = if cfg!(fs_development_cc) { 96 } else if cfg!(fs_package_import) { 48 } else { 15 };
const ENV_COUNT: usize = if cfg!(fs_package_import) { 12 } else { 10 };
const ENV_BYTES: usize = if cfg!(fs_package_import) { 80 } else { 32 };
const ARG_BYTES: usize = if cfg!(fs_package_import) { 1152 } else { 512 };
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Binding {
    pub slot: u8,
    pub process_generation: u8,
    pub handle: u64,
    pub map_generation: u64,
}
impl Binding {
    fn index(self) -> Result<usize, Error> {
        if !(1..=VIEWS as u8).contains(&self.slot)
            || !(1..=PROCESS_EPOCHS).contains(&self.process_generation)
            || self.map_generation == 0
            || self.map_generation == u64::MAX
            || self.handle
                != 0xb0000000 | u64::from(self.process_generation) << 8 | u64::from(self.slot + 1)
        {
            return Err(Error::Invalid);
        }
        Ok(self.slot as usize - 1)
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Exec {
    Shell,
    Tool {
        address: usize,
        length: usize,
    },
    #[cfg(fs_package_import)]
    Find {
        address: usize,
        length: usize,
    },
}
fn word(raw: &[u8], n: usize) -> u64 {
    u64::from_le_bytes(raw[n * 8..n * 8 + 8].try_into().unwrap())
}
fn put(raw: &mut [u8], n: usize, v: u64) {
    raw[n * 8..n * 8 + 8].copy_from_slice(&v.to_le_bytes());
}
fn request_length(raw: &[u8; 64]) -> Result<usize, Error> {
    let op = word(raw, 1);
    let n = word(raw, 5);
    if cfg!(fs_package_import) && op == 26 {
        if !(2..=510).contains(&n) {
            return Err(Error::Invalid);
        }
        Ok((n as usize).div_ceil(64) * 64)
    } else if matches!(op, 1 | 8 | 10 | 13 | 16 | 19..=22)
        || cfg!(fs_package_import) && op == 25
    {
        if !(1..=255).contains(&n) {
            return Err(Error::Invalid);
        }
        Ok((n as usize).div_ceil(64) * 64)
    } else if op == 17 {
        if n > 4096 {
            return Err(Error::Invalid);
        }
        Ok((n as usize).div_ceil(64) * 64)
    } else if matches!(op, 2..=7 | 9 | 14 | 18 | 23 | 24)
        || op == 27 && cfg!(all(fs_development_make, not(fs_development_disk)))
    {
        Ok(0)
    } else {
        Err(Error::Invalid)
    }
}

fn request_shape(op: u64, a: u64, b: u64, c: u64) -> Result<(), Error> {
    let shape = match op {
        1 => a <= 1 && (1..=255).contains(&b) && c == 0,
        2 | 17 | 18 => a <= 15 && b <= 4096 && c == 0,
        3 => a <= 15 && c <= 2,
        4 => a <= 15 && b <= 15 && c <= 1,
        5 | 14 | 23 | 24 => a <= 15 && b == 0 && c == 0,
        6 => a <= 15 && b <= 1 && c == 0,
        7 => a <= 15 && b <= 15 && c == 0,
        8 => a <= 7 && (1..=255).contains(&b) && c == 0,
        9 => a == 0 && b == 0 && c == 0,
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        27 => a == 0 && b == 0 && c == 0,
        10 | 13 => a == 0 && (1..=255).contains(&b) && c == 0,
        16 => a <= 16 && (1..=255).contains(&b) && c & !(255 | (0o777 << 16)) == 0,
        19 => a <= 16 && (1..=255).contains(&b) && c & !0o777 == 0,
        20 | 21 => a <= 16 && (1..=255).contains(&b) && c <= 1,
        22 => a <= 16 && (1..=255).contains(&b) && c <= 7,
        #[cfg(fs_package_import)]
        25 => a <= 16 && (1..=255).contains(&b) && (matches!(c, 0o644 | 0o755) || cfg!(native_rescue_dirs) && c == 0o700),
        #[cfg(fs_package_import)]
        26 => {
            let first = c & 255;
            a <= 16
                && c >> 8 <= 16
                && (1..=255).contains(&first)
                && b.checked_sub(first)
                    .is_some_and(|second| (1..=255).contains(&second))
        }
        _ => false,
    };
    if !shape {
        return Err(Error::Invalid);
    }
    Ok(())
}

// Each live map has an independent sequence. No persistent Client or open files.
#[cfg(fs_development)]
pub fn rescue_request(raw: &[u8; 64], generation: u64, sequence: u64) -> Result<usize, Error> {
    if raw[..8] != MAGIC[..] || generation == 0 || word(raw, 2) != generation || word(raw, 3) != sequence
        || sequence == 0 || sequence == u64::MAX || word(raw, 7) != 0
    {
        return Err(Error::Protocol);
    }
    request_shape(word(raw, 1), word(raw, 4), word(raw, 5), word(raw, 6))?;
    request_length(raw)
}

#[cfg(fs_development)]
pub fn rescue_reply(raw: &[u8; 64], workspace: &mut [u8; 4096]) -> ([u8; 64], usize) {
    let mut reply = [0; 64];
    reply[..8].copy_from_slice(MAGIC);
    reply[16..32].copy_from_slice(&raw[16..32]);
    // The only diskless cwd is already root. Restoring it changes no state.
    let restore_root = cfg!(native_rescue_set) && word(raw, 1) == 13
        && word(raw, 5) == 1 && workspace[0] == b'/';
    workspace.fill(0);
    if word(raw, 1) == 9 {
        workspace[0] = b'/';
        put(&mut reply, 5, 2);
        (reply, 2)
    } else if restore_root {
        (reply, 0)
    } else {
        put(&mut reply, 1, (-13i64) as u64);
        (reply, 0)
    }
}

#[cfg(all(test, native_rescue_set))]
#[test]
fn rescue_restores_only_the_existing_root() {
    let mut raw = [0; 64];
    raw[..8].copy_from_slice(MAGIC);
    for (field, value) in [(1, 13), (2, 1), (3, 1)] {
        put(&mut raw, field, value);
    }
    for (path, status) in [(&b"/"[..], 0), (b"//", -13), (b".", -13), (b"/home", -13)] {
        put(&mut raw, 5, path.len() as u64);
        assert_eq!(rescue_request(&raw, 1, 1), Ok(64));
        let mut bytes = [0; 4096];
        bytes[..path.len()].copy_from_slice(path);
        let (reply, n) = rescue_reply(&raw, &mut bytes);
        assert_eq!((n, word(&reply, 1) as i64), (0, status));
        assert!(bytes.iter().all(|v| *v == 0));
    }
}

#[cfg(all(test, fs_development))]
#[test]
fn rescue_has_only_root_and_no_persistent_namespace() {
    let mut raw = [0; 64];
    raw[..8].copy_from_slice(MAGIC);
    put(&mut raw, 1, 9);
    put(&mut raw, 2, 1);
    put(&mut raw, 3, 1);
    let mut bytes = [255; 4096];
    assert_eq!(rescue_request(&raw, 1, 1), Ok(0));
    let (reply, n) = rescue_reply(&raw, &mut bytes);
    assert_eq!((n, word(&reply, 5)), (2, 2));
    assert_eq!(&bytes[..2], b"/\0");
    assert!(rescue_request(&raw, 1, 2).is_err());
    put(&mut raw, 1, 16);
    put(&mut raw, 5, 5);
    assert_eq!(rescue_request(&raw, 1, 1), Ok(64));
    bytes[..5].copy_from_slice(b"/home");
    let (reply, n) = rescue_reply(&raw, &mut bytes);
    assert_eq!((n, word(&reply, 1) as i64), (0, -13));
    assert!(bytes.iter().all(|v| *v == 0));
    for (field, value) in [(0, 0), (1, 99), (2, 2), (4, 17), (5, 256), (7, 1)] {
        let mut invalid = raw;
        put(&mut invalid, field, value);
        assert!(rescue_request(&invalid, 1, 1).is_err());
    }
}

fn error(e: Error) -> i64 {
    match e {
        Error::Remote(n) | Error::Transport(n) => n,
        Error::Full => -24,
        Error::Invalid => -22,
        _ => -5,
    }
}
fn failure(e: Failure<Error>) -> i64 {
    match e {
        Failure::BadFd => -9,
        Failure::Full => -24,
        Failure::Invalid => -22,
        Failure::Overflow => -75,
        Failure::Source(e) => error(e),
        _ => -5,
    }
}
fn permissions(m: &[u8; 112]) -> u64 {
    let shift = if word(m, 3) == 1000 {
        6
    } else if word(m, 4) == 1000 {
        3
    } else {
        0
    };
    word(m, 1) >> shift & 7
}
struct Arguments<'a> {
    args: [&'a [u8]; 20],
    env: [&'a [u8]; ENV_COUNT],
    argc: usize,
    envc: usize,
}
impl<'a> Arguments<'a> {
    fn parse(raw: &'a [u8; ARG_BYTES]) -> Result<Self, Error> {
        let short = |at| u16::from_le_bytes([raw[at], raw[at + 1]]) as usize;
        let (argc, envc, used) = (short(0), short(2), short(4));
        if !(1..=20).contains(&argc)
            || envc > ENV_COUNT
            || used > ARG_BYTES - 128
            || short(6) != 1
            || raw[8..16]
                .iter()
                .chain(raw[56 + ENV_COUNT * 2..128].iter())
                .any(|b| *b != 0)
        {
            return Err(Error::Invalid);
        }
        let mut result = Self {
            args: [&[]; 20],
            env: [&[]; ENV_COUNT],
            argc,
            envc,
        };
        let mut position = 0;
        for which in 0..2 {
            let (count, slots, base, bound) = if which == 0 {
                (argc, 20, 16, 160)
            } else {
                (envc, ENV_COUNT, 56, ENV_BYTES)
            };
            for i in 0..slots {
                let offset = short(base + i * 2);
                if i >= count {
                    if offset != 0 {
                        return Err(Error::Invalid);
                    }
                    continue;
                }
                if offset != position || position >= used {
                    return Err(Error::Invalid);
                }
                let length = raw[128 + position..128 + used]
                    .iter()
                    .position(|b| *b == 0)
                    .ok_or(Error::Invalid)?;
                if length + 1 > bound || which == 0 && i == 0 && length == 0 {
                    return Err(Error::Invalid);
                }
                let value = &raw[128 + position..128 + position + length];
                if which == 0 {
                    result.args[i] = value;
                } else {
                    result.env[i] = value;
                }
                position += length + 1;
            }
        }
        if position != used || raw[128 + used..].iter().any(|b| *b != 0) {
            return Err(Error::Invalid);
        }
        Ok(result)
    }
}
#[cfg(native_rescue_names)]
fn rescue_leaf(path: &[u8]) -> Option<&[u8]> {
    let leaf = path.strip_prefix(b"/home/")?;
    if !(1..=16).contains(&leaf.len()) || !(leaf[0].is_ascii_alphanumeric() || leaf[0] == b'_')
        || !leaf.iter().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
        || leaf.windows(2).any(|pair| pair == b"..") { return None; }
    Some(leaf)
}

#[cfg(native_rescue_backup)]
fn rescue_backup_name(name: &[u8]) -> bool {
    if name.len() > 16 { return false; }
    let component = |leaf: &[u8]| !leaf.is_empty() && (leaf[0].is_ascii_alphanumeric() || leaf[0] == b'_')
        && leaf.iter().all(|b| b.is_ascii_alphanumeric() || matches!(b,b'_'|b'.'|b'-'))
        && !leaf.windows(2).any(|pair|pair==b"..");
    match name.iter().position(|b|*b==b'/') {
        Some(at) => component(&name[..at]) && component(&name[at+1..]),
        None => component(name),
    }
}
#[cfg(native_rescue_backup)]
fn rescue_backup_leaf(path: &[u8]) -> Option<&[u8]> {
    let name=path.strip_prefix(b"/home/")?;
    rescue_backup_name(name).then_some(name)
}
#[cfg(native_rescue_backup)]
fn nested_backup_path(path: &[u8]) -> bool {
    match path.strip_prefix(b"/home/") {
        Some(name) => name.contains(&b'/'),
        None => !path.starts_with(b"/") && path.contains(&b'/'),
    }
}

#[cfg(native_rescue_inspect)]
fn inspect_operands(a: &Arguments<'_>) -> Option<(usize, usize)> {
    match &a.args[..a.argc] {
        #[cfg(native_rescue_select)]
        [b"ls",b"-1",_] => Some((2,1)),
        #[cfg(native_rescue_dirs)]
        [b"mkdir", dir] | [b"rmdir", dir] if *dir != b"/missing" => Some((1, 1)),
        #[cfg(native_rescue_dirs)]
        [b"ls", b"-d", _] => Some((2, 1)),
        #[cfg(native_rescue_dirs)]
        [b"find", _, b"-maxdepth", b"0", b"-type", b"d", b"-perm", b"0700" | b"0755"] => Some((1, 1)),
        #[cfg(native_rescue_dirs)]
        [b"chmod", b"700" | b"755", _] => Some((2, 1)),
        #[cfg(native_rescue_transform)]
        [b"head", b"-n", b"2", _] => Some((3, 1)),
        #[cfg(native_rescue_transform)]
        [b"wc", b"-l", _] => Some((2, 1)),
        #[cfg(native_rescue_transform)]
        [b"sort", b"--parallel=1", b"-S", b"64K", _] => Some((4, 1)),
        #[cfg(native_rescue_transform)]
        [b"awk", b"{print $1}", _] => Some((2, 1)),
        [b"grep", b"-F", b"Aether", _] => Some((3, 1)),
        [b"sed", b"s/old/new/g", _] => Some((2, 1)),
        [b"tail", b"-n", b"2", _] => Some((3, 1)),
        [b"sha256sum", _] => Some((1, 1)),
        // This exact older negative invocation keeps its original no-path grant.
        [b"cmp", first, second] if *first != b"/missing" || *second != b"/absent" => Some((1, 2)),
        _ => None,
    }
}

#[cfg(native_rescue_names)]
#[derive(Clone, Copy)]
struct RescueNames { lengths: [u8; 2], leaves: [[u8; 16]; 2] }
#[cfg(native_rescue_names)]
impl RescueNames {
    const EMPTY: Self = Self { lengths: [0; 2], leaves: [[0; 16]; 2] };
    fn parse(a: &Arguments<'_>) -> Result<Self, Error> {
        let fixed = match a.args[0] {
            #[cfg(native_rescue_dirs)]
            b"ls" if a.argc == 3 && (a.args[1] == b"-d" || cfg!(native_rescue_select) && a.args[1] == b"-1") => Some((2, 1)),
            b"cat" | b"ls" | b"rm" => Some((1, 1)),
            b"cp" | b"mv" => Some((1, 2)), _ => None,
        };
        #[cfg(native_rescue_inspect)]
        let selected = fixed.or_else(|| inspect_operands(a));
        #[cfg(not(native_rescue_inspect))]
        let selected = fixed;
        let Some((first, count)) = selected else { return Ok(Self::EMPTY); };
        if (fixed.is_some() && a.argc != first + count) || (count == 2 && a.args[first] == a.args[first + 1]) { return Err(Error::Remote(-13)); }
        let mut names = Self::EMPTY;
        #[cfg(native_rescue_backup)]
        let mut nested=0;
        for i in 0..count {
            #[cfg(native_rescue_backup)]
            let leaf = if matches!(a.args[0],b"cp"|b"cat"|b"cmp"|b"rm"|b"sha256sum") || cfg!(native_rescue_move) && a.args[0] == b"mv" {
                rescue_backup_leaf(a.args[i+first])
            } else { rescue_leaf(a.args[i+first]) }.ok_or(Error::Remote(-13))?;
            #[cfg(not(native_rescue_backup))]
            let leaf = rescue_leaf(a.args[i + first]).ok_or(Error::Remote(-13))?;
            #[cfg(native_rescue_backup)]
            { nested += usize::from(leaf.contains(&b'/')); }
            names.lengths[i] = leaf.len() as u8;
            names.leaves[i][..leaf.len()].copy_from_slice(leaf);
        }
        #[cfg(native_rescue_backup)]
        if count == 2 && (nested > 1 && !(cfg!(native_rescue_move) && a.args[0] == b"mv")
            || a.args[0] == b"mv" && nested == 1) { return Err(Error::Remote(-13)); }
        Ok(names)
    }
    fn path<'a>(&self, index: usize, out: &'a mut [u8; 22]) -> &'a [u8] {
        let n = self.lengths[index] as usize;
        out[..6].copy_from_slice(b"/home/"); out[6..6+n].copy_from_slice(&self.leaves[index][..n]);
        &out[..6+n]
    }
}

// The kernel binds this descriptor to the same immutable tr bytes. There are
// no ordinary development package images or installed records in this module.
#[cfg(native_rescue_tr)]
pub fn rescue_tr_payload(raw: &[u8], phase: u8) -> Result<Payload<'_>, Error> {
    if phase != 8 || raw.len() < 64 || &raw[..8] != b"AERTR001"
        || raw[12..64].iter().any(|b| *b != 0) {
        return Err(Error::Invalid);
    }
    let length = u32::from_le_bytes(raw[8..12].try_into().unwrap()) as usize;
    if !(64..=176 * 1024).contains(&length) || raw.len() != 64 + length {
        return Err(Error::Invalid);
    }
    Ok(Payload { image: &[], installed: &[], wc_image: &[], wc_installed: &[],
        tools_image: &raw[64..], tools_installed: &[] })
}

// Only the fixed reference is mapped into the Owner. Its complete digest is
// verified at entry; the contained digest binds the kernel-held closed archive.
#[cfg(native_rescue_set)]
pub fn rescue_set_payload(raw: &[u8], phase: u8) -> Result<Payload<'_>, Error> {
    if phase != 8 || raw.len() != 1024 || &raw[..8] != b"AERSET01"
        || raw[40..].iter().any(|b| *b != 0) {
        return Err(Error::Invalid);
    }
    Ok(Payload { image: &[], installed: &[], wc_image: &[], wc_installed: &[],
        tools_image: &[], tools_installed: &[] })
}

// An empty Rust slice has no mapped backing or alias to an absent cache grant.
#[cfg(native_rescue_set)]
pub fn rescue_set_caches() -> Caches<'static> {
    Caches(&mut [])
}

#[cfg(fs_development)]
pub fn rescue_exec(path: &[u8], raw: &[u8; ARG_BYTES], length: usize) -> Result<Exec, Error> {
    let a = Arguments::parse(raw)?;
    #[cfg(native_rescue_set)]
    {
        #[cfg(native_rescue_inspect)]
        if inspect_operands(&a).is_some() {
            RescueNames::parse(&a)?;
            if length != 0 || a.envc != 0 || path.strip_prefix(b"/bin/") != Some(a.args[0]) {
                return Err(Error::Remote(-13));
            }
            return Ok(Exec::Tool { address: 0x9c0000, length: 1 });
        }
        #[cfg(native_rescue_names)]
        if matches!(a.args[0], b"cat" | b"ls" | b"cp" | b"mv" | b"rm") {
            RescueNames::parse(&a)?;
            if length != 0 || a.envc != 0 || path.strip_prefix(b"/bin/") != Some(a.args[0]) {
                return Err(Error::Remote(-13));
            }
            return Ok(Exec::Tool { address: 0x9c0000, length: 1 });
        }
        let expected: &[&[u8]] = match a.args[0] {
            b"awk" => &[b"awk", b"{print $1}"],
            b"chmod" => &[b"chmod", b"600", b"/missing"],
            b"cmp" => &[b"cmp", b"/missing", b"/absent"],
            #[cfg(native_rescue_paths)]
            b"cp" => &[b"cp", b"/home/backup", b"/home/active"],
            #[cfg(not(native_rescue_paths))]
            b"cp" => &[b"cp", b"/missing", b"/absent"],
            b"find" => &[b"find", b"/missing", b"-print"],
            b"grep" => &[b"grep", b"-F", b"Aether"],
            #[cfg(native_rescue_paths)]
            b"ls" => &[b"ls", b"/home/active"],
            #[cfg(not(native_rescue_paths))]
            b"ls" => &[b"ls", b"/missing"],
            #[cfg(native_rescue_paths)]
            b"mv" => &[b"mv", b"/home/active", b"/home/moved"],
            #[cfg(not(native_rescue_paths))]
            b"mv" => &[b"mv", b"/missing", b"/absent"],
            #[cfg(native_rescue_paths)]
            b"rm" => &[b"rm", b"/home/moved"],
            #[cfg(not(native_rescue_paths))]
            b"rm" => &[b"rm", b"/missing"],
            b"sed" => &[b"sed", b"s/old/new/g"],
            b"sha256sum" => &[b"sha256sum"],
            b"sort" => &[b"sort", b"--parallel=1", b"-S", b"64K"],
            b"stty" => &[b"stty", b"-a"],
            b"tail" => &[b"tail", b"-n", b"2"],
            b"tr" => &[b"tr", b"-d", b"[:space:]"],
            b"true" => &[b"true"],
            b"false" => &[b"false"],
            b"printf" => &[b"printf", b"TOOL:%s:%d\\n", b"ok", b"7"],
            b"echo" => &[b"echo", b"TOOLS", b"ok"],
            b"[" => &[b"[", b"yes", b"=", b"yes", b"]"],
            b"pwd" => &[b"pwd"],
            b"basename" => &[b"basename", b"/a/b"],
            b"dirname" => &[b"dirname", b"/a/b"],
            b"test" => &[b"test", b"-e", b"/missing"],
            #[cfg(native_rescue_paths)]
            b"cat" => &[b"cat", b"/home/active"],
            #[cfg(not(native_rescue_paths))]
            b"cat" => &[b"cat", b"/missing"],
            b"head" => &[b"head", b"/missing"],
            b"wc" => &[b"wc", b"/missing"],
            b"mkdir" => &[b"mkdir", b"/missing"],
            b"rmdir" => &[b"rmdir", b"/missing"],
            b"ln" => &[b"ln", b"/missing", b"/new"],
            b"mktemp" => &[b"mktemp", b"-q", b"/tmp/rXXXXXX"],
            _ => return Err(Error::Remote(-13)),
        };
        if length != 0 || a.envc != 0 || a.args[..a.argc] != *expected
            || path.strip_prefix(b"/bin/") != Some(a.args[0]) {
            return Err(Error::Remote(-13));
        }
        // This is a selector sentinel. The kernel selects immutable bytes and
        // never reads a user cache pointer in the dedicated rescue-set profile.
        return Ok(Exec::Tool { address: 0x9c0000, length: 1 });
    }
    #[cfg(native_rescue_tr)]
    {
        if path != b"/bin/tr" || a.argc != 3 || a.envc != 0
            || a.args[..3] != [b"tr".as_slice(), b"-d", b"[:space:]"]
            || !(64..=176 * 1024).contains(&length) {
            return Err(Error::Remote(-13));
        }
        return Ok(Exec::Tool { address: 0x9c0000, length });
    }
    #[cfg(not(any(native_rescue_tr, native_rescue_set)))]
    {
        let name = a.args[0];
        if a.envc != 0 || path.strip_prefix(b"/bin/") != Some(name)
            || !matches!(name, b"[" | b"basename" | b"cat" | b"dirname" | b"echo" | b"false"
                | b"head" | b"ln" | b"mkdir" | b"mktemp" | b"printf" | b"pwd" | b"rmdir"
                | b"test" | b"true" | b"wc")
            || !(64..=176 * 1024).contains(&length)
        {
            return Err(Error::Remote(-13));
        }
        Ok(Exec::Tool { address: 0x9c0000, length })
    }
}

#[cfg(all(test, fs_development, not(any(native_rescue_tr, native_rescue_set))))]
#[test]
fn rescue_exec_requires_canonical_name_path_and_empty_environment() {
    let mut raw = [0; ARG_BYTES];
    raw[..7].copy_from_slice(&[1, 0, 0, 0, 5, 0, 1]);
    raw[128..132].copy_from_slice(b"true");
    assert_eq!(rescue_exec(b"/bin/true", &raw, 64),
               Ok(Exec::Tool { address: 0x9c0000, length: 64 }));
    for path in [b"/bin/echo".as_slice(), b"/pkg/true", b"/bin/../true", b"true"] {
        assert!(rescue_exec(path, &raw, 64).is_err());
    }
    raw[128..132].copy_from_slice(b"evil");
    assert!(rescue_exec(b"/bin/evil", &raw, 64).is_err());
    raw[128..132].copy_from_slice(b"true");
    raw[2] = 1;
    raw[4] = 9;
    raw[56] = 5;
    raw[133..136].copy_from_slice(b"A=B");
    assert!(rescue_exec(b"/bin/true", &raw, 64).is_err());
}

#[cfg(fs_development)]
fn development_command(path: &[u8], a: &Arguments<'_>) -> Result<source::Package, Error> {
    if a.envc != 6
        || ![
            b"PATH=/pkg".as_slice(),
            b"LC_ALL=C",
            b"HOME=/home",
            b"PWD=/home",
            b"ROOT=/pkg",
            b"TMPDIR=/home",
        ]
        .iter()
        .all(|v| a.env[..a.envc].contains(v))
    {
        return Err(Error::Remote(-13));
    }
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    if path == b"/pkg/make"
        && matches!(a.args[0], b"make" | b"/pkg/make")
        && a.args[1] == b"-f/home/Makefile"
        && (a.argc == 2 || a.argc == 3 && make_target(a.args[2]))
    {
        return Ok(source::Package::Make);
    }
    #[cfg(fs_development_cc)]
    if matches!(path, b"/bin/cc" | b"/bin/run") {
        // Offline Slate can launch one verified local package. No named
        // home programs, extra arguments or new file grants on the desktop.
        let installed = cfg!(all(native_interactive, fs_visible_roles, native_desktop_personal,
            not(native_desktop_network))) && path == b"/bin/run" && a.argc == 2
            && a.args[1].strip_prefix(b"@").is_some_and(source::local_name);
        if a.args[0] != path || (cfg!(fs_development_desktop) && a.argc != 1 && !installed) {
            return Err(Error::Remote(-13));
        }
        if path == b"/bin/cc" {
            compiler_start(&a.args[..a.argc])?;
        } else {
            runner_start(&a.args[..a.argc])?;
        }
        return Ok(if path == b"/bin/cc" {
            source::Package::Cc
        } else {
            source::Package::Runner
        });
    }
    if a.argc != 2 {
        return Err(Error::Remote(-13));
    }
    let (name, argument, package): (&[u8], &[u8], _) = match path {
        b"/pkg/bytecount" => (b"bytecount", b"--decimal", source::Package::Bytecount),
        b"/pkg/wc" => (b"wc", b"-l", source::Package::Wc),
        #[cfg(not(fs_development_cc))]
        b"/pkg/cut" => (b"cut", b"-f3", source::Package::ToyboxDev),
        #[cfg(not(fs_development_cc))]
        b"/pkg/grep" => (
            b"grep",
            b"GENERATE_STDIO_H_FALSE\"]=\"\"",
            source::Package::ToyboxDev,
        ),
        #[cfg(fs_development_make)]
        b"/pkg/make" => (b"make", b"--version", source::Package::Make),
        _ => return Err(Error::Remote(-13)),
    };
    if a.args[0] != name && a.args[0] != path || a.args[1] != argument {
        return Err(Error::Remote(-13));
    }
    Ok(package)
}
#[cfg(fs_development)]
fn development_requires_stdin(path: &[u8]) -> bool {
    (cfg!(all(fs_development_terminal, not(fs_development_cc))) || path != b"/pkg/bytecount")
        && !(cfg!(fs_development_make) && path == b"/pkg/make")
}

#[cfg(fs_development_terminal)]
fn terminal_command(path: &[u8]) -> bool {
    matches!(path, b"/pkg/bytecount" | b"/pkg/wc")
        || !cfg!(fs_development_cc) && matches!(path, b"/pkg/grep" | b"/pkg/cut")
}

#[cfg(fs_development_terminal)]
fn terminal_input(
    path: &[u8],
    stdin: Option<u8>,
    terminal_stdin: bool,
    pipe_stdin: bool,
) -> Result<bool, Error> {
    if terminal_stdin && pipe_stdin
        || (terminal_stdin || pipe_stdin) && (stdin.is_some() || !terminal_command(path))
    {
        return Err(Error::Remote(-13));
    }
    Ok(terminal_stdin || pipe_stdin)
}

#[cfg(all(fs_development_make, not(fs_development_disk)))]
fn make_target(name: &[u8]) -> bool {
    #[cfg(fs_development_cc)]
    if source::cc_path(name, false)
        && (name.ends_with(b".o") || name.ends_with(b".a")
            || !name.rsplit(|&c| c == b'/').next().unwrap().contains(&b'.'))
    {
        return true;
    }
    (1..=64).contains(&name.len())
        && name[0] != b'-'
        && name
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'-'))
}

#[cfg(all(fs_development_make, not(fs_development_disk)))]
fn make_observation(op: u64, flags: u64, path: &[u8]) -> bool {
    match op {
        9 | 27 => true, // getcwd and realtime
        1 => path == b"/home/Makefile",
        16 => path == b"/home/Makefile" && flags & !64 == 1,
        8 | 22 => matches!(path, b"/home" | b"/home/Makefile"),
        10 | 21 => {
            path == b"/home"
                || source::home_name(source::PM, path).is_ok_and(|name| !name.starts_with(b"."))
        }
        _ => false,
    }
}
#[cfg(fs_development_cc)]
fn runner_options<'a>(args: &[&'a [u8]]) -> Result<(usize, &'a [u8], &'a [u8]), Error> {
    if !(1..=9).contains(&args.len()) {
        return Err(Error::Remote(-13));
    }
    let mut start = 1;
    let mut reads: &[u8] = b"";
    let mut creates: &[u8] = b"";
    if args.get(start) == Some(&b"--read".as_slice()) {
        if args.len() < 4 || !source::cc_path(args[2], false) {
            return Err(Error::Remote(-13));
        }
        reads = args[2];
        start = 3;
    } else {
        if let Some(list) = args.get(start).and_then(|arg| arg.strip_prefix(b"--read=")) {
            runner_list(list, 2)?;
            reads = list;
            start += 1;
        }
        if let Some(list) = args.get(start).and_then(|arg| arg.strip_prefix(b"--create=")) {
            runner_list(list, 3)?;
            creates = list;
            start += 1;
        }
        if !reads.is_empty() && !creates.is_empty()
            && reads.split(|&c| c == b',').any(|read| creates.split(|&c| c == b',').any(|create| create == read))
        {
            return Err(Error::Remote(-13));
        }
    }
    if args.len() > 1
        && (start >= args.len()
            || !(source::cc_path(args[start], false)
                || args[start].strip_prefix(b"@").is_some_and(source::local_name))
            || ((start != 1 || args[start].starts_with(b"@") || args[start].contains(&b'/'))
                && args[start + 1..].iter().any(|arg| arg.is_empty())))
    {
        return Err(Error::Remote(-13));
    }
    Ok((start, reads, creates))
}
#[cfg(fs_development_cc)]
fn runner_list(list: &[u8], limit: usize) -> Result<(), Error> {
    let mut count = 0;
    for name in list.split(|&c| c == b',') {
        count += 1;
        if count > limit || !source::cc_path(name, false)
            || list.split(|&c| c == b',').filter(|other| *other == name).count() != 1
        {
            return Err(Error::Remote(-13));
        }
    }
    Ok(())
}
#[cfg(fs_development_cc)]
fn runner_start(args: &[&[u8]]) -> Result<usize, Error> {
    runner_options(args).map(|(start, _, _)| start)
}

#[cfg(fs_development_cc)]
fn compiler_end(args: &[&[u8]]) -> usize {
    if args.len() >= 3 && args[args.len() - 2] == b"-o" {
        args.len() - 2
    } else {
        args.len()
    }
}
#[cfg(fs_development_cc)]
fn compiler_start(args: &[&[u8]]) -> Result<usize, Error> {
    if args.is_empty() || args.len() > 10 {
        return Err(Error::Remote(-13));
    }
    let compile = args.get(1) == Some(&b"-c".as_slice());
    let archive = args.get(1) == Some(&b"-ar".as_slice());
    let start = if compile || archive { 2 } else { 1 };
    if args.len() == 1 {
        return Ok(start);
    }
    let end = compiler_end(args);
    let names = args.get(start..end).ok_or(Error::Remote(-13))?;
    if names.is_empty()
        || names.len() > 8
        || names
            .iter()
            .enumerate()
            .any(|(i, name)| !source::cc_path(name, true) || names[..i].contains(name))
    {
        return Err(Error::Remote(-13));
    }
    let sources = names.iter().filter(|name| name.ends_with(b".c")).count();
    let headers = names.iter().filter(|name| name.ends_with(b".h")).count();
    let objects = names.iter().filter(|name| name.ends_with(b".o")).count();
    let archives = names.iter().filter(|name| name.ends_with(b".a")).count();
    let valid = if compile {
        sources == 1 && sources + headers == names.len()
    } else if archive {
        objects == names.len() && names.iter().all(|name| name.rsplit(|&c| c == b'/').next().unwrap().len() <= 15)
    } else {
        sources > 0 && sources + headers == names.len()
            || objects > 0 && objects + archives == names.len()
    };
    if !valid {
        return Err(Error::Remote(-13));
    }
    if end != args.len() {
        let output = args[end + 1];
        // The mode's required output suffix is disjoint from all permitted
        // input suffixes. Program outputs cannot have a suffix at all.
        let leaf = output.rsplit(|&c| c == b'/').next().unwrap();
        if !source::cc_path(output, false)
            || if compile {
                !output.ends_with(b".o")
            } else if archive {
                !output.ends_with(b".a")
            } else {
                leaf.contains(&b'.') || leaf == b"Makefile"
            }
        {
            return Err(Error::Remote(-13));
        }
    }
    Ok(start)
}

#[cfg(fs_development_cc)]
struct CompilerGrant {
    binding: Binding,
    committed: bool,
    names: [[u8; 64]; 8],
    lengths: [u8; 8],
    output: [u8; 64],
    output_length: u8,
    output_opened: bool,
    // Runner reads use slots 0..2; exclusive creates use slots 5..8.
    runner: bool,
    created: u8,
}
#[cfg(fs_development_cc)]
impl CompilerGrant {
    fn permits(
        &self,
        binding: Binding,
        cwd: u8,
        op: u64,
        dir: u64,
        flags: u64,
        path: &[u8],
    ) -> bool {
        self.committed
            && self.binding == binding
            && cwd == source::PM
            && op == 16
            && dir == 16
            && (flags & !64 == 1
                && self
                    .names
                    .iter()
                    .zip(self.lengths)
                    .enumerate()
                    .any(|(i, (name, length))| (!self.runner || i < 2)
                        && length != 0 && &name[..usize::from(length)] == path)
                || if self.runner {
                    flags & !64 == (30 | (0o600 << 16))
                        && self.names[5..].iter().zip(&self.lengths[5..]).enumerate()
                            .any(|(i, (name, &length))| self.created & (1 << i) == 0
                                && length != 0 && &name[..usize::from(length)] == path)
                } else {
                    !self.output_opened
                        && self.output_length != 0
                        && flags & !64 == (22 | (0o600 << 16))
                        && &self.output[..usize::from(self.output_length)] == path
                })
    }
}
#[cfg(native_rescue_paths)]
fn rescue_operand_request(grant: u8, op: u64, a: u64, c: u64, body: &[u8], first: &[u8], second: &[u8], exclusive: bool) -> bool {
    let named = match grant {
        1 | 2 | 5 => body == first, 3 | 4 => body == first || body == second,
        #[cfg(native_rescue_inspect)]
        6..=9 => body == first,
        #[cfg(native_rescue_inspect)]
        10 => body == first || body == second,
        #[cfg(native_rescue_transform)]
        11..=14 => body == first,
        #[cfg(native_rescue_dirs)]
        15..=20 => body == first,
        #[cfg(native_rescue_select)]
        21 => body == first,
        _ => return false,
    };
    match op {
        #[cfg(native_rescue_dirs)]
        9 => grant == 18,
        #[cfg(native_rescue_dirs)]
        13 => grant == 18 && matches!(body,b"/" | b"/home"),
        #[cfg(native_rescue_select)]
        18 => grant==21,
        8 | 10 => named,
        21 | 22 => a == 16 && named,
        1 | 16 => {
            if op == 16 && a != 16 { return false; }
            let flags = if op == 1 { 1 | a << 6 } else { c & 255 };
            let mode = if op == 1 { 0 } else { c >> 16 };
            let readable = matches!(grant, 1 | 3) && body == first
                || cfg!(native_rescue_inspect) && (matches!(grant, 6..=10) && body == first || grant == 10 && body == second)
                || cfg!(native_rescue_transform) && matches!(grant, 11..=14) && body == first;
            if readable && flags & !64 == 1 && mode == 0 { return true; }
            #[cfg(native_rescue_select)]
            if grant==21 && body==first && flags & !64 == 129 && mode==0 { return true; }
            grant == 3 && body == second && flags & 3 == 2
                && flags & !(2 | 4 | 8 | 16 | 64) == 0
                && (flags & 8 == 0 || flags & 4 != 0)
                && (!exclusive || flags & !64 == 14)
                && mode & !0o777 == 0 && (flags & 4 != 0 || mode == 0)
        }
        #[cfg(native_rescue_dirs)]
        19 => grant == 15 && a == 16 && c == 0o700 && body == first,
        #[cfg(native_rescue_dirs)]
        25 => a == 16 && body == first && ((grant == 19 && c == 0o700) || (grant == 20 && c == 0o755)),
        20 => a == 16 && body == first && (grant == 5 && c == 0 || cfg!(native_rescue_dirs) && grant == 16 && c == 1),
        26 => grant == 4 && a == 16 && c == (16 << 8 | first.len() as u64)
            && body.len() == first.len() + second.len() && body.starts_with(first) && &body[first.len()..] == second,
        _ => false,
    }
}
#[cfg(all(native_rescue_paths, any(not(native_rescue_names), test)))]
fn rescue_path_request(grant: u8, op: u64, a: u64, c: u64, body: &[u8]) -> bool {
    let (first, second): (&[u8], &[u8]) = match grant {
        3 => (b"/home/backup", b"/home/active"), 4 => (b"/home/active", b"/home/moved"),
        5 => (b"/home/moved", b""), _ => (b"/home/active", b""),
    };
    rescue_operand_request(grant, op, a, c, body, first, second, false)
}
#[cfg(native_rescue_names)]
fn rescue_name_request(names: &RescueNames, grant: u8, op: u64, a: u64, c: u64, body: &[u8]) -> bool {
    let mut first = [0; 22]; let mut second = [0; 22];
    rescue_operand_request(grant, op, a, c, body, names.path(0, &mut first), names.path(1, &mut second), true)
}

pub struct Files<T: Channel> {
    descriptions: Descriptions<Source<T>, VIEWS>,
    views: [Option<Binding>; VIEWS],
    cwd: [u8; VIEWS],
    shell: [bool; VIEWS],
    #[cfg(fs_development_desktop)]
    graphical: [bool; VIEWS],
    sequence: [u64; VIEWS],
    pending: [bool; VIEWS],
    ticket: Option<(Binding, Exec)>,
    #[cfg(native_rescue_paths)]
    path_grants: [u8; VIEWS],
    // Only authenticated slot 2 may bind operands. Views carry its complete map identity.
    #[cfg(native_rescue_names)]
    name_grant: RescueNames,
    // At most one foreground Make and one uncommitted copy. Bind both
    // to complete process and map generations, never a reusable slot.
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    maker: Option<Binding>,
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    recipe_copy: Option<Binding>,
    #[cfg(fs_development_cc)]
    compiler: Option<CompilerGrant>,
    #[cfg(all(fs_package_import, not(fs_development)))]
    scopes: [Scope; VIEWS],
    #[cfg(all(fs_package_import, not(fs_development)))]
    enumerated: [[u64; 2]; VIEWS],
    #[cfg(all(fs_package_import, not(fs_development)))]
    pending_enumerated: [[u64; 2]; VIEWS],
    #[cfg(all(fs_package_import, not(fs_development)))]
    ticket_scope: Option<Scope>,
    retired: bool,
}
impl<T: Channel> Files<T> {
    pub fn connect_in_place<'a>(
        slot: &'a mut MaybeUninit<Self>,
        channel: T,
        epoch: u64,
        payload: Payload<'static>,
    ) -> Result<&'a mut Self, ConnectFailure> {
        let pointer = slot.as_mut_ptr();
        // SAFETY: unique final storage. Initialize disjoint fields and then the
        // only Client in place, with no whole Source/Files stack temporary.
        let client = unsafe {
            core::ptr::addr_of_mut!((*pointer).views).write([None; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).cwd).write([source::PM; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).shell).write([false; VIEWS]);
            #[cfg(fs_development_desktop)]
            core::ptr::addr_of_mut!((*pointer).graphical).write([false; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).sequence).write([1; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).pending).write([false; VIEWS]);
            core::ptr::addr_of_mut!((*pointer).ticket).write(None);
            #[cfg(native_rescue_paths)]
            core::ptr::addr_of_mut!((*pointer).path_grants).write([0; VIEWS]);
            #[cfg(native_rescue_names)]
            core::ptr::addr_of_mut!((*pointer).name_grant).write(RescueNames::EMPTY);
            #[cfg(fs_development_cc)]
            core::ptr::addr_of_mut!((*pointer).compiler).write(None);
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            {
                core::ptr::addr_of_mut!((*pointer).maker).write(None);
                core::ptr::addr_of_mut!((*pointer).recipe_copy).write(None);
            }
            #[cfg(all(fs_package_import, not(fs_development)))]
            {
                core::ptr::addr_of_mut!((*pointer).scopes).write([Scope::Full; VIEWS]);
                core::ptr::addr_of_mut!((*pointer).enumerated).write([[0; 2]; VIEWS]);
                core::ptr::addr_of_mut!((*pointer).pending_enumerated).write([[0; 2]; VIEWS]);
                core::ptr::addr_of_mut!((*pointer).ticket_scope).write(None);
            }
            core::ptr::addr_of_mut!((*pointer).retired).write(false);
            let desc = &mut *core::ptr::addr_of_mut!((*pointer).descriptions)
                .cast::<MaybeUninit<Descriptions<Source<T>, VIEWS>>>();
            let source = Descriptions::prepare_in_place(desc).as_mut_ptr();
            Source::initialize(source, payload);
            &mut *core::ptr::addr_of_mut!((*source).client).cast::<MaybeUninit<Client<T>>>()
        };
        Client::connect_home_in_place(client, channel, epoch)?;
        // SAFETY: all fields, including Client, are initialized on success.
        Ok(unsafe { slot.assume_init_mut() })
    }
    // Supervisor-only loan. No process FILE operation routes here.
    #[cfg(fs_visible_roles)]
    pub fn visible_read(&mut self, role: u64, offset: u64, work: &mut [u8; 4096]) -> Result<usize, Error> {
        #[cfg(native_desktop_restart)]
        {
            // Check the exact set of views in one pass. Only the two pinned
            // images may be read with both graphical shells still present.
            let last = if matches!(role, 1 | 2) && self.graphical[1] && self.graphical[2]
                && self.shell[..3] == [true; 3] { 2 } else { 0 };
            if self.retired || !self.descriptions.source.ready || self.ticket.is_some()
                || self.views.iter().enumerate().any(|(i, v)| {
                    self.pending[i] || v.is_some() != (i <= last)
                })
            {
                return Err(Error::Invalid);
            }
        }
        #[cfg(not(native_desktop_restart))]
        if self.retired || !self.descriptions.source.ready || self.views[0].is_none()
            || self.views[1..].iter().any(Option::is_some) || self.pending.iter().any(|p| *p)
            || self.ticket.is_some()
        {
            return Err(Error::Invalid);
        }
        self.descriptions.source.client.visible_read(role, offset, work)
    }
    pub fn configure(&mut self, f: impl FnOnce(&mut T) -> Result<(), Error>) -> Result<(), Error> {
        self.descriptions.source.client.configure_channel(f)
    }
    pub fn cleanup(&self) -> Option<[i64; 2]> {
        self.descriptions.source.client.cleanup()
    }
    pub fn abort(&mut self) -> [i64; 2] {
        self.retired = true;
        #[cfg(fs_development_cc)]
        {
            self.compiler = None;
        }
        self.descriptions.source.ready = false;
        self.descriptions.source.client.abort()
    }
    #[cfg(not(fs_development))]
    pub fn seed(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        self.descriptions.source.seed(work)
    }
    pub fn cold(&mut self, work: &mut [u8; 4096], caches: Caches<'static>) -> Result<(), Error> {
        self.descriptions.source.cold(work, caches)
    }
    pub fn admit_root(&mut self, b: Binding) -> Result<(), Error> {
        if b.index() != Ok(0)
            || b.process_generation != 1
            || self.views[0].is_some()
            || !self.descriptions.source.ready
        {
            return Err(Error::Invalid);
        }
        self.views[0] = Some(b);
        self.shell[0] = true;
        Ok(())
    }
    fn view(&self, b: Binding) -> Result<usize, Error> {
        let i = b.index()?;
        if self.retired || self.views[i] != Some(b) {
            Err(Error::Invalid)
        } else {
            Ok(i)
        }
    }
    // A fresh interactive image owns an empty description table and starts
    // at /home. It never inherits the waiting serial shell's cwd or handles.
    #[cfg(fs_development_desktop)]
    pub fn admit_graphical_shell(&mut self, b: Binding) -> Result<(), Error> {
        let i = b.index()?;
        if !(1..=2).contains(&i) || self.retired || self.views[0].is_none()
            || self.views[i].is_some() || self.pending[i] || self.ticket.is_some()
            || !self.descriptions.source.ready {
            return Err(Error::Invalid);
        }
        self.descriptions.fresh_view(i).map_err(|_| Error::Protocol)?;
        self.views[i] = Some(b);
        self.cwd[i] = source::PM;
        self.shell[i] = true;
        self.sequence[i] = 1;
        self.graphical[i] = true;
        Ok(())
    }
    pub fn inherit(&mut self, parent: Binding, child: Binding) -> Result<(), Error> {
        let p = self.view(parent)?;
        let c = child.index()?;
        #[cfg(fs_package_import)]
        self.fork_allowed(parent)?;
        if (!cfg!(fs_package_import) && !self.shell[p])
            || c == 0
            || self.views[c].is_some()
            || self.pending[p]
            || self.ticket.is_some()
            || child.map_generation == parent.map_generation
        {
            return Err(Error::Invalid);
        }
        self.descriptions
            .inherit_view(p, c)
            .map_err(|_| Error::Protocol)?;
        self.views[c] = Some(child);
        self.cwd[c] = self.cwd[p];
        self.shell[c] = true;
        #[cfg(fs_development_desktop)]
        { self.graphical[c] = false; }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        if self.maker == Some(parent) {
            self.shell[c] = false;
            self.recipe_copy = Some(child);
        }
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.scopes[c] = match self.scopes[p] {
                Scope::Find { grant, output } => Scope::FindCopy {
                    grant,
                    output,
                    origin: parent,
                },
                scope => scope,
            };
            self.shell[c] = self.shell[p];
            self.enumerated[c] = self.enumerated[p];
            self.pending_enumerated[c] = [0; 2];
        }
        self.sequence[c] = 1;
        self.pending[c] = false;
        #[cfg(native_rescue_paths)]
        { self.path_grants[c] = 0; }
        #[cfg(native_rescue_names)]
        if c == 1 { self.name_grant = RescueNames::EMPTY; }
        Ok(())
    }
    pub fn file_view(&self, b: Binding) -> Result<(u16, u16), Error> {
        self.descriptions
            .file_view_in(self.view(b)?)
            .map_err(|_| Error::Protocol)
    }
    pub fn settle(&mut self, b: Binding) -> Result<(), Error> {
        let i = self.view(b)?;
        #[cfg(fs_development_cc)]
        if self
            .compiler
            .as_ref()
            .is_some_and(|grant| grant.binding == b)
        {
            self.compiler = None;
        }
        self.descriptions
            .settle_view(i)
            .map_err(|_| Error::Protocol)?;
        self.pending[i] = false;
        self.views[i] = None;
        self.shell[i] = false;
        #[cfg(fs_development_desktop)]
        { self.graphical[i] = false; }
        #[cfg(native_rescue_paths)]
        { self.path_grants[i] = 0; }
        #[cfg(native_rescue_names)]
        if i == 1 { self.name_grant = RescueNames::EMPTY; }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        {
            if self.maker == Some(b) {
                self.maker = None;
                self.recipe_copy = None;
            }
            if self.recipe_copy == Some(b) {
                self.recipe_copy = None;
            }
        }
        self.cwd[i] = source::PM;
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.scopes[i] = Scope::Full;
            self.enumerated[i] = [0; 2];
            self.pending_enumerated[i] = [0; 2];
            if self.ticket.is_some_and(|t| t.0 == b) {
                self.ticket_scope = None;
            }
        }
        if self.ticket.is_some_and(|t| t.0 == b) {
            self.ticket = None;
        }
        Ok(())
    }
    fn authenticate(&self, b: Binding, raw: &[u8; 64]) -> Result<usize, Error> {
        let i = self.view(b)?;
        if self.pending[i]
            || raw[..8] != MAGIC[..]
            || word(raw, 2) != b.map_generation
            || word(raw, 3) != self.sequence[i]
            || word(raw, 7) != 0
            || self.sequence[i] == u64::MAX
        {
            return Err(Error::Protocol);
        }
        Ok(i)
    }
    pub fn body_length(&self, b: Binding, raw: &[u8; 64]) -> Result<usize, Error> {
        self.authenticate(b, raw)?;
        request_length(raw)
    }
    #[cfg(all(fs_package_import, not(fs_development)))]
    pub fn fork_allowed(&mut self, binding: Binding) -> Result<(), Error> {
        let i = self.view(binding)?;
        let role = match self.scopes[i] {
            Scope::Full | Scope::Callback { .. } => self.shell[i],
            Scope::Find { .. } => !self.shell[i],
            Scope::FindCopy { .. } => false,
        };
        if role && !self.pending[i] && self.ticket.is_none() && self.ticket_scope.is_none() {
            Ok(())
        } else {
            Err(Error::Remote(-13))
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    pub fn verify_outcome(&mut self, work: &mut [u8; 4096]) -> Result<usize, Error> {
        self.descriptions.source.verify_import_outcome(work)
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn mark_node(bits: &mut [u64; 2], node: u8) -> Result<(), Error> {
        if node >= 128 {
            return Err(Error::Invalid);
        }
        bits[usize::from(node) / 64] |= 1u64 << (node % 64);
        Ok(())
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn seen_node(&self, view: usize, node: u8) -> bool {
        node < 128 && self.enumerated[view][usize::from(node) / 64] & (1u64 << (node % 64)) != 0
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn inherited_output(&self, view: usize, grant: Grant) -> Result<Option<u8>, Error> {
        if grant.rows.is_some() {
            return Ok(None);
        }
        let ns = &self.descriptions.source.namespace;
        let parent = ns
            .parent(grant.failure.ok_or(Error::Invalid)?)
            .map_err(Error::Remote)?;
        let output = ns.child(parent, b"observed").map_err(Error::Remote)?;
        if ns.metadata(output).map_err(Error::Remote)?.directory
            || !(0..16).any(|fd| {
                self.handle(view, fd)
                    .is_ok_and(|(_, h, _)| h.node == output && h.write)
            })
        {
            return Err(Error::Remote(-13));
        }
        Ok(Some(output))
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn import_root(&self, path: &[u8]) -> bool {
        let shape = path == b"/pkg"
            || path
                .strip_prefix(b"/pkg/.binary-work.")
                .and_then(|p| p.strip_suffix(b"/candidate"))
                .is_some_and(|p| p.len() == 6 && p.iter().all(u8::is_ascii_alphanumeric));
        shape
            && self
                .descriptions
                .source
                .namespace
                .resolve(source::PM, path)
                .is_ok_and(|id| self.descriptions.source.is_directory(id))
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn import_stage(&self, path: &[u8]) -> bool {
        let root = path.strip_suffix(b"/stage/bytecount");
        root.is_some_and(|root| self.import_root(root))
            && self
                .descriptions
                .source
                .namespace
                .resolve(source::PM, path)
                .is_ok_and(|id| self.descriptions.source.is_directory(id))
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn import_script(&self, args: &[&[u8]], root: &[u8]) -> bool {
        let ns = &self.descriptions.source.namespace;
        let file = |p: &[u8]| {
            ns.resolve(source::PM, p)
                .is_ok_and(|id| ns.metadata(id).is_ok_and(|m| !m.directory))
        };
        let joined =
            |p: &[u8], prefix: &[u8], suffix: &[u8]| p.strip_prefix(prefix) == Some(suffix);
        match args {
            [_, b"/pm/mk/check-root.sh", b"state"] => self.import_root(root),
            [_, b"/pm/mk/state.sh", b"verify", r] => *r == root && self.import_root(r),
            [_, b"/pm/mk/state.sh", b"list", b"/pkg"] => root == b"/pkg",
            [_, b"/pm/mk/state.sh", b"files", b"/pkg", b"bytecount"] => root == b"/pkg",
            [_, b"/pm/mk/state.sh", b"register", r, manifest, build, deps] => {
                root == b"/pkg"
                    && *r != root
                    && self.import_root(r)
                    && r.strip_suffix(b"/candidate").is_some_and(|base| {
                        joined(manifest, base, b"/manifest.tsv")
                            && joined(build, base, b"/build.kv")
                            && joined(deps, base, b"/deps")
                    })
                    && file(manifest)
                    && file(build)
                    && file(deps)
            }
            [_, b"/pm/mk/verify-metadata.sh", b"hash-file", path] => file(path),
            [_, b"/pm/mk/verify-metadata.sh", b"manifest", stage, output] => {
                let parent = output.strip_suffix(b"/actual.manifest");
                self.import_stage(stage)
                    && parent.is_some_and(|p| {
                        p.strip_prefix(b"/tmp/pkg-mgr-state.").is_some_and(|token| {
                            token.len() == 6 && token.iter().all(u8::is_ascii_alphanumeric)
                        }) && ns
                            .resolve(source::PM, p)
                            .is_ok_and(|id| self.descriptions.source.is_directory(id))
                    })
            }
            [_, b"/pm/mk/file-mode.sh", path] => {
                file(path)
                    && path
                        .windows(b"/stage/bytecount/".len())
                        .any(|p| p == b"/stage/bytecount/")
            }
            [
                _,
                b"/pm/mk/binary.sh",
                b"native-import",
                b"/pkg",
                b"/bundle",
                descriptor,
                target,
            ] => {
                let digest_matches = |value: &&[u8], id| {
                    let Ok(member) = self.descriptions.source.payload.member(id) else {
                        return false;
                    };
                    value.len() == 64
                        && member.digest.iter().enumerate().all(|(i, byte)| {
                            let hex = b"0123456789abcdef";
                            value[i * 2] == hex[(byte >> 4) as usize]
                                && value[i * 2 + 1] == hex[(byte & 15) as usize]
                        })
                };
                self.descriptions.source.payload.phase() == 4
                    && root == b"/pkg"
                    && digest_matches(descriptor, 12)
                    && digest_matches(target, 14)
            }
            _ => false,
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_read(&self, view: usize, node: u8) -> Result<(), i64> {
        let (grant, output) = match self.scopes[view] {
            Scope::Full => return Ok(()),
            Scope::Find { grant, output }
            | Scope::FindCopy { grant, output, .. }
            | Scope::Callback { grant, output } => (grant, output),
        };
        let ns = &self.descriptions.source.namespace;
        if !ns.attached(node)? {
            return Err(-9);
        }
        let meta = ns.metadata(node)?;
        let failure = grant.failure_matches(node, ns.parent(node)?, ns.name(node)?);
        if ns.below(node, grant.stage)
            || ns.below(node, source::PM)
            || meta.directory && (ns.below(grant.stage, node) || ns.below(source::PM, node))
            || grant.rows == Some(node)
            || output == Some(node)
            || failure
        {
            Ok(())
        } else {
            Err(-13)
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_directory(&self, view: usize, node: u8) -> Result<(), i64> {
        let grant = match self.scopes[view] {
            Scope::Full => return Ok(()),
            Scope::Find { grant, .. }
            | Scope::FindCopy { grant, .. }
            | Scope::Callback { grant, .. } => grant,
        };
        let ns = &self.descriptions.source.namespace;
        if ns.below(node, grant.stage) || ns.below(node, source::PM) {
            Ok(())
        } else {
            Err(-13)
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_write(&self, view: usize, node: u8) -> Result<(), i64> {
        let ns = &self.descriptions.source.namespace;
        match self.scopes[view] {
            Scope::Full => Ok(()),
            Scope::Find { output, .. } | Scope::FindCopy { output, .. } => {
                if output == Some(node) && ns.attached(node)? {
                    Ok(())
                } else {
                    Err(-13)
                }
            }
            Scope::Callback { grant, output } => {
                if ns.attached(node)?
                    && (grant.rows == Some(node)
                        || output == Some(node)
                        || grant.failure_matches(node, ns.parent(node)?, ns.name(node)?))
                {
                    Ok(())
                } else {
                    Err(-13)
                }
            }
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_mutation(&self, view: usize) -> Result<(), i64> {
        if self.scopes[view] == Scope::Full {
            Ok(())
        } else {
            Err(-13)
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn scope_open(&self, view: usize, dir: u8, path: &[u8], flags: u64) -> Result<(), i64> {
        if self.scopes[view] == Scope::Full {
            return Ok(());
        }
        let ns = &self.descriptions.source.namespace;
        let node = ns.resolve(dir, path);
        if flags & 2 == 0 {
            if flags & (4 | 8 | 16 | 32) != 0 {
                return Err(-13);
            }
            return self.scope_read(view, node?);
        }
        let Scope::Callback { grant, .. } = self.scopes[view] else {
            return Err(-13);
        };
        if flags & (1 | 8 | 128) != 0 {
            return Err(-13);
        }
        match node {
            Ok(node) => {
                if grant.rows == Some(node) {
                    if flags & 32 == 0 || flags & 16 != 0 {
                        return Err(-13);
                    }
                } else if !grant.failure_matches(node, ns.parent(node)?, ns.name(node)?) {
                    return Err(-13);
                }
                Ok(())
            }
            Err(-2) => {
                let (parent, name) = match path.iter().rposition(|c| *c == b'/') {
                    None => (dir, path),
                    Some(0) => (source::ROOT, &path[1..]),
                    Some(at) => (ns.resolve(dir, &path[..at])?, &path[at + 1..]),
                };
                if flags & 4 != 0 && grant.may_create(parent, name) {
                    Ok(())
                } else {
                    Err(-13)
                }
            }
            Err(e) => Err(e),
        }
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn enumeration_reply(&self, view: usize, bytes: &[u8]) -> Result<[u64; 2], Error> {
        let Scope::Find { grant, .. } = self.scopes[view] else {
            return Ok([0; 2]);
        };
        let mut result = [0; 2];
        let mut at = 0;
        while at < bytes.len() {
            if bytes.len() - at < 24 {
                return Err(Error::Protocol);
            }
            let row = &bytes[at..];
            let n = u16::from_le_bytes([row[16], row[17]]) as usize;
            let node = u64::from_le_bytes(row[..8].try_into().unwrap())
                .checked_sub(1)
                .and_then(|n| u8::try_from(n).ok())
                .ok_or(Error::Protocol)?;
            if n < 24 || n % 8 != 0 || n > row.len() {
                return Err(Error::Protocol);
            }
            if self.descriptions.source.namespace.below(node, grant.stage) {
                Self::mark_node(&mut result, node)?;
            }
            at += n;
        }
        Ok(result)
    }

    #[cfg(all(fs_package_import, not(fs_development)))]
    fn validate_import_exec(
        &mut self,
        b: Binding,
        path: &[u8],
        raw: &[u8; ARG_BYTES],
    ) -> Result<Exec, Error> {
        let i = self.view(b)?;
        if i == 0
            || self.pending[i]
            || self.ticket.is_some()
            || self.ticket_scope.is_some()
            || !self.descriptions.source.ready
        {
            return Err(Error::Invalid);
        }
        let current = self.scopes[i];
        if !self.shell[i] && !matches!(current, Scope::FindCopy { .. }) {
            return Err(Error::Remote(-13));
        }
        let a = Arguments::parse(raw)?;
        let args = &a.args[..a.argc];
        let name = path.strip_prefix(b"/pm/bin/");
        let installed = path == b"/pkg/stage/bytecount/usr/local/bin/bytecount";
        if (!installed && Source::<T>::called_tool(path).is_none())
            || (a.args[0] != path
                && Some(a.args[0]) != name
                && !(installed && a.args[0] == b"bytecount"))
        {
            return Err(Error::Remote(-13));
        }
        let mut cwd = [0; 256];
        let cwd_len = self
            .descriptions
            .source
            .path(self.cwd[i], &mut cwd)
            .map_err(Error::Remote)?;
        if cwd_len == 0 {
            return Err(Error::Invalid);
        }
        let names: [&[u8]; 12] = [
            b"PATH=",
            b"LC_ALL=",
            b"HOME=",
            b"PWD=",
            b"ROOT=",
            b"TMPDIR=",
            b"SHLVL=",
            b"OLDPWD=",
            b"_=",
            b"LOGNAME=",
            b"KEY=",
            b"DIGEST=",
        ];
        let mut seen = 0u16;
        let mut root = &b""[..];
        for entry in &a.env[..a.envc] {
            let k = names
                .iter()
                .position(|n| entry.starts_with(n))
                .ok_or(Error::Invalid)?;
            if seen & (1 << k) != 0 {
                return Err(Error::Invalid);
            }
            seen |= 1 << k;
            let v = &entry[names[k].len()..];
            let okay = match k {
                0 => v == b"/pm/bin",
                1 => v == b"C",
                2 => v == b"/pm",
                3 => v == &cwd[..cwd_len - 1],
                4 => {
                    root = v;
                    self.import_root(v)
                }
                5 => v == b"/tmp",
                6 => !v.is_empty() && v.iter().all(u8::is_ascii_digit),
                7 => self
                    .descriptions
                    .source
                    .namespace
                    .resolve(self.cwd[i], v)
                    .is_ok_and(|n| self.descriptions.source.is_directory(n)),
                10 => matches!(v, b"source_sha256" | b"tools_sha256" | b"source_hash"),
                11 => v.len() == 64 && v.iter().all(|c| matches!(c,b'0'..=b'9'|b'a'..=b'f')),
                _ => v.iter().all(|c| (32..=126).contains(c)),
            };
            if !okay {
                return Err(Error::Remote(-13));
            }
        }
        if seen & 63 != 63 {
            return Err(Error::Invalid);
        }
        let mut next_scope = current;
        let exec = if name == Some(b"sh".as_slice()) {
            match current {
                Scope::FindCopy {
                    grant,
                    output,
                    origin,
                } => {
                    let parent = self.view(origin)?;
                    if self.scopes[parent] != (Scope::Find { grant, output }) {
                        return Err(Error::Remote(-13));
                    }
                    let ns = &self.descriptions.source.namespace;
                    let valid = grant.accepts(
                        args,
                        |p, dirs| {
                            let id = ns.resolve(self.cwd[i], p).ok()?;
                            if !dirs && ns.metadata(id).ok()?.directory {
                                return None;
                            }
                            (grant.context_node(id) || self.seen_node(i, id)).then_some(id)
                        },
                        |id, stage| ns.below(id, stage),
                    );
                    if !valid {
                        return Err(Error::Remote(-13));
                    }
                    next_scope = Scope::Callback { grant, output };
                }
                Scope::Full if self.import_script(args, root) => (),
                _ => return Err(Error::Remote(-13)),
            }
            Exec::Shell
        } else if installed {
            if current != Scope::Full
                || self.descriptions.source.payload.phase() != 8
                || args.len() != 2
                || args[1] != b"--decimal"
            {
                return Err(Error::Remote(-13));
            }
            let bytes = self.descriptions.source.installed;
            if bytes.is_empty() {
                return Err(Error::Protocol);
            }
            Exec::Tool {
                address: bytes.as_ptr() as usize,
                length: bytes.len(),
            }
        } else {
            if matches!(current, Scope::FindCopy { .. } | Scope::Find { .. }) {
                return Err(Error::Remote(-13));
            }
            if let Scope::Callback { grant, .. } = current {
                let allowed = name == Some(b"dirname".as_slice())
                    || grant.rows.is_some() && matches!(name, Some(b"sha256sum" | b"wc" | b"tr"));
                if !allowed {
                    return Err(Error::Remote(-13));
                }
            }
            let bytes = self.descriptions.source.contents[if name == Some(b"awk".as_slice()) {
                0
            } else {
                4
            }];
            if bytes.is_empty() {
                return Err(Error::Protocol);
            }
            if name == Some(b"find".as_slice()) && args.iter().any(|a| *a == b"-exec") {
                if current != Scope::Full {
                    return Err(Error::Remote(-13));
                }
                let ns = &self.descriptions.source.namespace;
                let grant = Grant::bind(args, |p| ns.resolve(self.cwd[i], p).ok())
                    .ok_or(Error::Remote(-13))?;
                if !self.descriptions.source.is_directory(grant.stage) {
                    return Err(Error::Remote(-13));
                }
                let output = self.inherited_output(i, grant)?;
                next_scope = Scope::Find { grant, output };
                Exec::Find {
                    address: bytes.as_ptr() as usize,
                    length: bytes.len(),
                }
            } else {
                Exec::Tool {
                    address: bytes.as_ptr() as usize,
                    length: bytes.len(),
                }
            }
        };
        self.ticket = Some((b, exec));
        self.ticket_scope = Some(next_scope);
        Ok(exec)
    }

    #[cfg(fs_development)]
    pub fn fork_allowed(&mut self, b: Binding) -> Result<(), Error> {
        let i = self.view(b)?;
        let allowed = i == 0 && self.shell[i];
        #[cfg(fs_development_desktop)]
        let allowed = allowed || self.graphical[i] && self.shell[i];
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        let allowed = allowed || self.maker == Some(b);
        #[cfg(fs_development_terminal)]
        let children_allowed = self.views[1..].iter().enumerate().filter(|&(offset, v)| {
            #[cfg(fs_development_desktop)]
            if self.graphical[offset + 1] { return false; }
            #[cfg(not(fs_development_desktop))]
            let _ = offset;
            v.is_some()
        }).count() < 2;
        #[cfg(not(fs_development_terminal))]
        let children_allowed = self.views[1..].iter().flatten().all(|v| *v == b);
        if allowed
            && !self.pending[i]
            && self.ticket.is_none()
            && !self.open_node(source::WC_IMPORT)
            && !self.open_node(source::TOOLS_IMPORT)
            && !(cfg!(fs_development_make) && self.open_node(20))
            && children_allowed
        {
            Ok(())
        } else {
            Err(Error::Remote(-11))
        }
    }

    #[cfg(all(fs_development_desktop, fs_development_cc))]
    fn serial_package_window(&self) -> bool {
        // Fork copies do not carry the graphical flag. Wait for both
        // graphical shell views to settle before admitting installed names.
        !self.graphical.contains(&true)
    }

    // The supervisor has validated every stream selector against this live view.
    // Only the direct copied shell can obtain one immutable-image exec ticket.
    #[cfg(native_rescue_storage)]
    pub fn validate_rescue_exec(&mut self, b: Binding, path: &[u8], raw: &[u8; ARG_BYTES], stdin: Option<u8>) -> Result<Exec, Error> {
        let i = self.view(b)?;
        if b.slot != 2 || !self.shell[i] || self.pending[i] || self.ticket.is_some() {
            return Err(Error::Remote(-13));
        }
        let exec = rescue_exec(path, raw, 0)?;
        if let Some(selector) = stdin {
            let (_, input, _) = self.handle(i, u64::from(selector)).map_err(Error::Remote)?;
            let (_, cloexec) = self.file_view(b)?;
            if selector >= 16 || !Source::<T>::ordinary_home_input(input) || cloexec & (1 << selector) != 0 {
                return Err(Error::Remote(-13));
            }
        }
        #[cfg(native_rescue_paths)]
        { self.path_grants[i] = match path {
            b"/bin/cat" => 1, b"/bin/ls" => 2, b"/bin/cp" => 3,
            b"/bin/mv" => 4, b"/bin/rm" => 5, _ => 0,
        }; }
        #[cfg(native_rescue_names)]
        { self.name_grant = RescueNames::parse(&Arguments::parse(raw)?)?; }
        #[cfg(native_rescue_inspect)]
        if self.name_grant.lengths[0] != 0 {
            self.path_grants[i] = match path {
                b"/bin/grep" => 6, b"/bin/sed" => 7, b"/bin/tail" => 8,
                b"/bin/sha256sum" => 9, b"/bin/cmp" => 10,
                #[cfg(native_rescue_transform)]
                b"/bin/head" => 11,
                #[cfg(native_rescue_transform)]
                b"/bin/wc" => 12,
                #[cfg(native_rescue_transform)]
                b"/bin/sort" => 13,
                #[cfg(native_rescue_transform)]
                b"/bin/awk" => 14,
                _ => self.path_grants[i],
            };
        }
        #[cfg(native_rescue_dirs)]
        if self.name_grant.lengths[0] != 0 {
            let parsed = Arguments::parse(raw)?;
            self.path_grants[i] = match &parsed.args[..parsed.argc] {
                [b"mkdir", _] => 15, [b"rmdir", _] => 16, [b"ls", b"-d", _] => 17,
                #[cfg(native_rescue_select)]
                [b"ls",b"-1",_] => 21,
                [b"find", _, b"-maxdepth", b"0", b"-type", b"d", b"-perm", _] => 18,
                [b"chmod", b"700", _] => 19, [b"chmod", b"755", _] => 20,
                _ => self.path_grants[i],
            };
        }
        self.ticket = Some((b, exec));
        Ok(exec)
    }

    // Stream flags are supplied by the supervisor after authenticating the
    // process and validating its inherited terminal or pipe binding. A missing
    // file selector alone never supplies either proof.
    pub fn validate_exec(
        &mut self,
        b: Binding,
        path: &[u8],
        raw: &[u8; ARG_BYTES],
        #[cfg(fs_development)] stdin: Option<u8>,
        #[cfg(fs_development_terminal)] terminal_stdin: bool,
        #[cfg(fs_development_terminal)] pipe_stdin: bool,
    ) -> Result<Exec, Error> {
        #[cfg(all(fs_package_import, not(fs_development)))]
        return self.validate_import_exec(b, path, raw);
        #[cfg(fs_development)]
        {
            let i = self.view(b)?;
            let a = Arguments::parse(raw)?;
            #[cfg(fs_development_desktop)]
            if self.graphical[i] { return Err(Error::Remote(-13)); }
            let allowed = self.shell[i];
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            let allowed = allowed || self.recipe_copy == Some(b) && path != b"/pkg/make";
            if i == 0 || !allowed || self.pending[i] || self.ticket.is_some() {
                return Err(Error::Remote(-13));
            }
            let package = development_command(path, &a)?;
            #[cfg(fs_development_terminal)]
            let stream_stdin = {
                // Compiler and Make callbacks retain their original inherited
                // streams. Only direct shell tools receive a terminal grant.
                let foreground =
                    !cfg!(fs_development_cc) || self.shell[i] && terminal_command(path);
                if !foreground && pipe_stdin {
                    return Err(Error::Remote(-13));
                }
                terminal_input(path, stdin, terminal_stdin && foreground, pipe_stdin)?
            };
            #[cfg(fs_development_cc)]
            let (program_index, reads, creates) = if package == source::Package::Runner {
                runner_options(&a.args[..a.argc])?
            } else {
                (0, b"".as_slice(), b"".as_slice())
            };
            #[cfg(fs_development_cc)]
            let needs_grant = package == source::Package::Cc && a.argc > 1 || program_index > 1;
            #[cfg(fs_development_cc)]
            if self.compiler.is_some() && needs_grant {
                return Err(Error::Remote(-16));
            }
            #[cfg(fs_development_cc)]
            if package == source::Package::Runner && !self.shell[i] {
                return Err(Error::Remote(-13));
            }
            #[cfg(fs_development_cc)]
            let mut cc_input = None;
            let needs_file = development_requires_stdin(path);
            #[cfg(fs_development_terminal)]
            let needs_file = needs_file && !stream_stdin;
            if needs_file
                && !(cfg!(all(fs_development_cc, not(fs_development_desktop)))
                    && matches!(path, b"/bin/cc" | b"/bin/run")
                    && a.argc > 1)
            {
                let selector = stdin.filter(|&v| v < 16).ok_or(Error::Remote(-13))?;
                let (_, input, _) = self.handle(i, u64::from(selector)).map_err(Error::Remote)?;
                let (_, cloexec) = self.file_view(b)?;
                if !input.read
                    || input.write
                    || input.physical.is_none()
                    || cloexec & (1 << selector) != 0
                {
                    return Err(Error::Remote(-13));
                }
                #[cfg(fs_development_cc)]
                if matches!(package, source::Package::Cc | source::Package::Runner) {
                    if !Source::<T>::ordinary_home_input(input) {
                        return Err(Error::Remote(-13));
                    }
                    cc_input = Some(input);
                }
            }
            #[cfg(fs_development_cc)]
            let image = if package == source::Package::Runner {
                if a.argc == 1 {
                    self.descriptions
                        .source
                        .runner_for(cc_input.ok_or(Error::Remote(-13))?)?
                } else {
                    let program = a.args[program_index];
                    if let Some(name) = program.strip_prefix(b"@") {
                        #[cfg(fs_development_desktop)]
                        if !self.serial_package_window() {
                            return Err(Error::Remote(-13));
                        }
                        self.descriptions.source.runner_local(name)?
                    } else if cfg!(fs_development_desktop) {
                        return Err(Error::Remote(-13));
                    } else {
                        self.descriptions.source.runner_named(program)?
                    }
                }
            } else {
                self.descriptions.source.executable_for(package)?
            };
            #[cfg(not(fs_development_cc))]
            let image = self.descriptions.source.executable_for(package)?;
            let address = image.as_ptr() as usize;
            let length = image.len();
            let exec = Exec::Tool { address, length };
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            let exec = if package == source::Package::Make && a.args[1] == b"-f/home/Makefile" {
                // Role 3 is the existing one-level fork-capable tool role.
                Exec::Find { address, length }
            } else {
                exec
            };
            self.ticket = Some((b, exec));
            #[cfg(fs_development_cc)]
            if needs_grant {
                // Reuse the same lifetime-bound foreground grant. Runner
                // creation never uses the compiler replacement output.
                self.compiler = Some(CompilerGrant {
                    binding: b,
                    committed: false,
                    names: [[0; 64]; 8],
                    lengths: [0; 8],
                    output: [0; 64],
                    output_length: 0,
                    output_opened: false,
                    runner: package == source::Package::Runner,
                    created: 0,
                });
                let grant = self.compiler.as_mut().ok_or(Error::Invalid)?;
                if package == source::Package::Runner {
                    for (offset, list) in [(0, reads), (5, creates)] {
                        if !list.is_empty() {
                            for (i, name) in list.split(|&c| c == b',').enumerate() {
                                grant.names[offset + i][..name.len()].copy_from_slice(name);
                                grant.lengths[offset + i] = name.len() as u8;
                            }
                        }
                    }
                } else {
                    let start = compiler_start(&a.args[..a.argc])?;
                    let end = compiler_end(&a.args[..a.argc]);
                    if end != a.argc {
                        let output = a.args[end + 1];
                        grant.output[..output.len()].copy_from_slice(output);
                        grant.output_length = output.len() as u8;
                    }
                    for (i, name) in a.args[start..end].iter().enumerate() {
                        grant.names[i][..name.len()].copy_from_slice(name);
                        grant.lengths[i] = name.len() as u8;
                    }
                }
            }
            Ok(exec)
        }
        #[cfg(not(fs_package_import))]
        {
            let i = self.view(b)?;
            if i == 0
                || !self.shell[i]
                || self.pending[i]
                || self.ticket.is_some()
                || !self.descriptions.source.ready
            {
                return Err(Error::Invalid);
            }
            let a = Arguments::parse(raw)?;
            let node = Source::<T>::called_tool(path).ok_or(Error::Remote(-13))?;
            let name = path.strip_prefix(b"/pm/bin/").ok_or(Error::Invalid)?;
            if a.args[0] != name && a.args[0] != path {
                return Err(Error::Remote(-13));
            }
            let mut actual_cwd = [0; 256];
            let n = self
                .descriptions
                .source
                .path(self.cwd[i], &mut actual_cwd)
                .map_err(Error::Remote)?;
            let names: [&[u8]; ENV_COUNT] = [
                b"PATH=",
                b"LC_ALL=",
                b"HOME=",
                b"PWD=",
                b"ROOT=",
                b"TMPDIR=",
                b"SHLVL=",
                b"OLDPWD=",
                b"_=",
                b"LOGNAME=",
                #[cfg(all(fs_package_import, not(fs_development)))]
                b"KEY=",
                #[cfg(all(fs_package_import, not(fs_development)))]
                b"DIGEST=",
            ];
            let mut seen = 0u16;
            for entry in &a.env[..a.envc] {
                let k = names
                    .iter()
                    .position(|name| entry.starts_with(name))
                    .ok_or(Error::Invalid)?;
                if seen & (1 << k) != 0 {
                    return Err(Error::Invalid);
                }
                seen |= 1 << k;
                let v = &entry[names[k].len()..];
                let okay = match k {
                    0 => v == b"/pm/bin",
                    1 => v == b"C",
                    2 => v == b"/pm",
                    3 => v == &actual_cwd[..n - 1],
                    4 => v == b"/pkg",
                    5 => v == b"/tmp",
                    6 => !v.is_empty() && v.iter().all(u8::is_ascii_digit),
                    7 => self
                        .descriptions
                        .source
                        .resolve(self.cwd[i], v)
                        .is_ok_and(|node| self.descriptions.source.is_directory(node)),
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    10 => matches!(v, b"source_sha256" | b"tools_sha256"),
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    11 => v.len() == 64 && v.iter().all(|c| matches!(c, b'0'..=b'9' | b'a'..=b'f')),
                    _ => v.iter().all(|c| (32..=126).contains(c)),
                };
                if !okay {
                    return Err(Error::Remote(-13));
                }
            }
            if seen & 63 != 63 {
                return Err(Error::Invalid);
            }
            let exec = if node == source::SHELL {
                let args = &a.args[..a.argc];
                let check =
                    args.len() == 3 && args[1] == b"/pm/mk/check-root.sh" && args[2] == b"state";
                let hash = args.len() == 4
                    && args[1] == b"/pm/mk/verify-metadata.sh"
                    && args[2] == b"hash-file"
                    && self
                        .descriptions
                        .source
                        .resolve(self.cwd[i], args[3])
                        .is_ok_and(|n| {
                            n == source::SCRATCH_START || n == source::SCRATCH_START + 1
                        });
                if !check && !hash {
                    return Err(Error::Remote(-13));
                }
                Exec::Shell
            } else {
                let member = if node == source::FILES_START { 0 } else { 4 };
                let bytes = self.descriptions.source.contents[member];
                if bytes.is_empty() {
                    return Err(Error::Protocol);
                }
                Exec::Tool {
                    address: bytes.as_ptr() as usize,
                    length: bytes.len(),
                }
            };
            self.ticket = Some((b, exec));
            Ok(exec)
        }
    }
    pub fn exec_refused(&mut self, b: Binding) -> Result<(), Error> {
        self.view(b)?;
        if self.ticket.is_some_and(|t| t.0 != b) {
            return Err(Error::Invalid);
        }
        self.ticket = None;
        #[cfg(native_rescue_paths)]
        { self.path_grants[b.index()?] = 0; }
        #[cfg(native_rescue_names)]
        if b.slot == 2 { self.name_grant = RescueNames::EMPTY; }
        #[cfg(fs_development_cc)]
        if self
            .compiler
            .as_ref()
            .is_some_and(|grant| grant.binding == b)
        {
            self.compiler = None;
        }
        #[cfg(fs_development_make)]
        self.descriptions.source.clear_image();
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.ticket_scope = None;
        }
        Ok(())
    }
    pub fn exec_committed(
        &mut self,
        b: Binding,
        generation: u64,
        exec: Exec,
    ) -> Result<Binding, Error> {
        let i = self.view(b)?;
        if self.ticket != Some((b, exec)) || b.map_generation.checked_add(1) != Some(generation) {
            return Err(Error::Invalid);
        }
        #[cfg(all(fs_package_import, not(fs_development)))]
        let scope = self.ticket_scope.ok_or(Error::Invalid)?;
        #[cfg(all(fs_package_import, not(fs_development)))]
        let enumeration = if let Scope::Find { grant, .. } = scope {
            let mut bits = [0; 2];
            Self::mark_node(&mut bits, grant.stage)?;
            bits
        } else {
            self.enumerated[i]
        };
        self.descriptions
            .commit_exec_close_in(i)
            .map_err(|_| Error::Protocol)?;
        #[cfg(fs_development_make)]
        self.descriptions.source.clear_image();
        let next = Binding {
            map_generation: generation,
            ..b
        };
        self.views[i] = Some(next);
        self.shell[i] = exec == Exec::Shell;
        #[cfg(native_rescue_paths)]
        if self.shell[i] { self.path_grants[i] = 0; }
        #[cfg(native_rescue_names)]
        if i == 1 && self.shell[i] { self.name_grant = RescueNames::EMPTY; }
        #[cfg(fs_development_cc)]
        if let Some(grant) = self.compiler.as_mut().filter(|grant| grant.binding == b) {
            grant.binding = next;
            grant.committed = true;
        }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        {
            if matches!(exec, Exec::Find { .. }) {
                self.maker = Some(next);
            }
            if self.recipe_copy == Some(b) {
                self.recipe_copy = None;
            }
        }
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            self.scopes[i] = scope;
            self.enumerated[i] = enumeration;
            self.pending_enumerated[i] = [0; 2];
            self.ticket_scope = None;
        }
        self.sequence[i] = 1;
        self.ticket = None;
        Ok(next)
    }
    fn handle(&self, view: usize, fd: u64) -> Result<(usize, Open, u64), i64> {
        let fd = i32::try_from(fd).map_err(|_| -9i64)?;
        let (_, binding) = self.descriptions.binding_in(view, fd).map_err(failure)?;
        let d = binding.description as usize;
        let description = self.descriptions.descriptions[d].ok_or(-9i64)?;
        Ok((d, description.handle, description.offset))
    }
    fn directory(&self, view: usize, fd: u64) -> Result<u8, i64> {
        if fd == 16 {
            return Ok(self.cwd[view]);
        }
        let (_, handle, _) = self.handle(view, fd)?;
        if self.descriptions.source.is_directory(handle.node) {
            Ok(handle.node)
        } else {
            Err(-20)
        }
    }
    fn open_node(&self, node: u8) -> bool {
        self.descriptions
            .descriptions
            .iter()
            .flatten()
            .any(|d| d.handle.node == node)
    }
    fn access(&self, node: u8, mode: u64) -> Result<u64, i64> {
        let m = self.descriptions.source.metadata(node);
        if permissions(&m) & mode != mode {
            Err(-13)
        } else {
            Ok(0)
        }
    }
    pub fn prepare(
        &mut self,
        binding: Binding,
        raw: &[u8; 64],
        workspace: &mut [u8; 4096],
    ) -> Result<([u8; 64], usize), Error> {
        let i = self.authenticate(binding, raw)?;
        let (op, a, b, c) = (word(raw, 1), word(raw, 4), word(raw, 5), word(raw, 6));
        request_shape(op, a, b, c)?;
        let mut body = 0;
        #[cfg(all(fs_package_import, not(fs_development)))]
        let mut enumeration = [0; 2];
        let result = (|| -> Result<u64, i64> {
            #[cfg(native_rescue_backup)]
            {
                let nested=if op==26 {
                    let split=(c&255) as usize;
                    nested_backup_path(&workspace[..split]) || nested_backup_path(&workspace[split..b as usize])
                } else { matches!(op,1|8|10|13|16|19|20|21|22|25) && nested_backup_path(&workspace[..b as usize]) };
                if nested && (i!=1 || self.shell[i] || !(matches!(self.path_grants[i],1|3|5|9|10) || cfg!(native_rescue_move) && self.path_grants[i] == 4)) { return Err(-13); }
            }
            #[cfg(native_rescue_select)]
            {
                if op==16 && c&128!=0 && (i!=1 || self.shell[i] || self.path_grants[i]!=21) { return Err(-13); }
                if matches!(op,4|7) && (self.handle(i,a).is_ok_and(|(_,h,_)|self.descriptions.source.is_directory(h.node))
                    || op==7 && self.handle(i,b).is_ok_and(|(_,h,_)|self.descriptions.source.is_directory(h.node))) { return Err(-13); }
            }
            // Ordinary tools get inherited descriptors. Make observes build
            // metadata; compiler and runner grants read explicit input names.
            #[cfg(fs_development)]
            let allowed = self.shell[i] || matches!(op, 2..=7 | 14 | 17 | 24);
            #[cfg(all(native_rescue_paths, not(native_rescue_names)))]
            let allowed = allowed || rescue_path_request(self.path_grants[i], op, a, c, &workspace[..b as usize]);
            #[cfg(native_rescue_names)]
            let allowed = allowed || i == 1 && rescue_name_request(&self.name_grant, self.path_grants[i], op, a, c, &workspace[..b as usize]);
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            let allowed = allowed
                || self.maker == Some(binding) && make_observation(op, c, &workspace[..b as usize]);
            #[cfg(fs_development_cc)]
            let allowed = allowed
                || self.compiler.as_ref().is_some_and(|grant| {
                    grant.permits(binding, self.cwd[i], op, a, c, &workspace[..b as usize])
                });
            #[cfg(fs_development)]
            #[cfg(native_rescue_dirs)]
            if (matches!(op, 19 | 25) || op == 20 && c == 1) && (i != 1 || self.shell[i]) { return Err(-13); }
            if !allowed
                || (i != 0
                    && matches!(op, 1 | 16)
                    && workspace[..b as usize].starts_with(b"/dev/pkg/"))
            {
                return Err(-13);
            }
            #[cfg(all(fs_package_import, not(fs_development)))]
            if matches!(op, 19 | 20 | 25 | 26) {
                self.scope_mutation(i)?;
            }
            match op {
                1 | 16 => {
                    let dir = if op == 1 {
                        self.cwd[i]
                    } else {
                        self.directory(i, a)?
                    };
                    let (flags, mode) = if op == 1 {
                        (1 | (a << 6), 0)
                    } else {
                        (c & 255, c >> 16)
                    };
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_open(i, dir, &workspace[..b as usize], flags)?;
                    #[cfg(fs_development)]
                    if matches!(
                        &workspace[..b as usize],
                        b"/dev/pkg/import" | b"/dev/pkg/wc/import" | b"/dev/pkg/toybox-dev/import"
                    ) && (self.open_node(source::WC_IMPORT)
                        || self.open_node(source::TOOLS_IMPORT))
                    {
                        return Err(-16);
                    }
                    #[cfg(fs_development_cc)]
                    if self
                        .compiler
                        .as_ref()
                        .is_some_and(|grant| grant.binding == binding && flags & 2 != 0)
                    {
                        // Consume before storage observations. An uncertain or
                        // refused output open cannot replay the write grant.
                        let grant = self.compiler.as_mut().unwrap();
                        if grant.runner {
                            for (i, (name, &length)) in grant.names[5..].iter().zip(&grant.lengths[5..]).enumerate() {
                                if length != 0 && &name[..usize::from(length)] == &workspace[..b as usize] {
                                    grant.created |= 1 << i;
                                }
                            }
                        } else {
                            grant.output_opened = true;
                            self.descriptions.source.compiler_output(dir, &workspace[..b as usize])?;
                        }
                    }
                    #[cfg(fs_development)]
                    if flags & 16 != 0 && !(cfg!(fs_development_cc) && !self.shell[i] && flags & 8 != 0) {
                        let path = &workspace[..b as usize];
                        if let Ok(node) = self.descriptions.source.resolve(dir, path) {
                            if self.open_node(node) {
                                return Err(-16);
                            }
                        }
                    }
                    self.descriptions
                        .open_read_using(i, flags & 64 != 0, |s| {
                            let opened = s.open(dir, &workspace[..b as usize], flags, mode)
                                .map_err(Error::Remote)?;
                            #[cfg(fs_development_cc)]
                            if !self.shell[i] && s.is_directory(opened.node) {
                                // A declared source name can resolve to a directory.
                                // Directory views have no physical descriptor to close.
                                return Err(Error::Remote(-5));
                            }
                            Ok(opened)
                        })
                        .map(|n| n as u64)
                        .map_err(failure)
                }
                2 => {
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, self.handle(i, a)?.1.node)?;
                    self.descriptions
                        .read_in(i, a as i32, b as usize, workspace)
                        .map(|n| {
                            body = n;
                            n as u64
                        })
                        .map_err(failure)
                }
                3 => {
                    #[cfg(fs_development)]
                    if source::import_node(self.handle(i, a)?.1.node) {
                        return Err(-29);
                    }
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, self.handle(i, a)?.1.node)?;
                    let seek = match c {
                        0 => Seek::Set(b as i64),
                        1 => Seek::Current(b as i64),
                        _ => Seek::End(b as i64),
                    };
                    self.descriptions
                        .seek_in(i, a as i32, seek)
                        .map_err(failure)
                }
                4 => self
                    .descriptions
                    .duplicate_in(i, a as i32, b as i32, c != 0)
                    .map(|n| n as u64)
                    .map_err(failure),
                5 => self
                    .descriptions
                    .close_in(i, a as i32)
                    .map(|_| 0)
                    .map_err(failure),
                6 => self
                    .descriptions
                    .set_close_on_exec_in(i, a as i32, b != 0)
                    .map(|_| 0)
                    .map_err(failure),
                7 => self
                    .descriptions
                    .replace_in(i, a as i32, b as i32)
                    .map(|n| n as u64)
                    .map_err(failure),
                8 | 10 | 21 | 22 => {
                    let dir = if op <= 10 {
                        self.cwd[i]
                    } else {
                        self.directory(i, a)?
                    };
                    let node = self
                        .descriptions
                        .source
                        .resolve(dir, &workspace[..b as usize])?;
                    #[cfg(native_rescue_dirs)]
                    if i == 1 && matches!(self.path_grants[i], 15..=21) && !self.descriptions.source.is_directory(node) { return Err(-20); }
                    #[cfg(native_rescue_select)]
                    if i==1 && self.path_grants[i]==21 && word(&self.descriptions.source.metadata(node),1)!=0o40700 { return Err(-13); }
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, node)?;
                    if op == 8 || op == 22 {
                        self.access(node, if op == 8 { a } else { c })
                    } else {
                        workspace.fill(0);
                        #[cfg(fs_package_import)]
                        workspace[..112]
                            .copy_from_slice(&self.descriptions.source.raw_metadata(node, None)?);
                        #[cfg(not(fs_package_import))]
                        workspace[..112].copy_from_slice(&self.descriptions.source.metadata(node));
                        body = 112;
                        Ok(u64::from(node) + 1)
                    }
                }
                #[cfg(all(fs_development_make, not(fs_development_disk)))]
                27 => {
                    let (seconds, nanos) =
                        self.descriptions.source.client.realtime().map_err(error)?;
                    workspace.fill(0);
                    put(workspace, 0, seconds);
                    put(workspace, 1, nanos);
                    body = 16;
                    Ok(0)
                }
                9 => {
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, self.cwd[i])?;
                    workspace.fill(0);
                    body = self.descriptions.source.path(self.cwd[i], workspace)?;
                    Ok(0)
                }
                13 | 23 => {
                    #[cfg(native_rescue_dirs)]
                    if op == 13 && i == 1 && self.path_grants[i] == 18 {
                        // GNU find restores its initial cwd. Confirm the exact
                        // current selector's canonical path; do not change it
                        // or acquire any directory/lookup authority.
                        let mut current = [0; 16];
                        let n = self.descriptions.source.path(self.cwd[i], &mut current)?;
                        if n == 0 || current[n-1] != 0 || workspace[..b as usize] != current[..n-1] { return Err(-13); }
                        return Ok(0);
                    }
                    let node = if op == 13 {
                        self.descriptions
                            .source
                            .resolve(self.cwd[i], &workspace[..b as usize])?
                    } else {
                        self.handle(i, a)?.1.node
                    };
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_directory(i, node)?;
                    if !self.descriptions.source.is_directory(node) {
                        return Err(-20);
                    }
                    self.access(node, 1)?;
                    self.cwd[i] = node;
                    Ok(0)
                }
                14 => {
                    let (_, handle, _) = self.handle(i, a)?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, handle.node)?;
                    workspace.fill(0);
                    #[cfg(fs_package_import)]
                    workspace[..112].copy_from_slice(
                        &self
                            .descriptions
                            .source
                            .raw_metadata(handle.node, handle.physical)?,
                    );
                    #[cfg(not(fs_package_import))]
                    workspace[..112]
                        .copy_from_slice(&self.descriptions.source.metadata(handle.node));
                    body = 112;
                    Ok(u64::from(handle.node) + 1)
                }
                24 => {
                    let (_, handle, _) = self.handle(i, a)?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_read(i, handle.node)?;
                    Ok(u64::from(handle.read)
                        | u64::from(handle.write) << 1
                        | if handle.append { 32 } else { 0 }
                        | if self.descriptions.source.is_directory(handle.node) {
                            128
                        } else {
                            0
                        })
                }
                17 => {
                    let (d, handle, offset) = self.handle(i, a)?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    self.scope_write(i, handle.node)?;
                    if b == 0 {
                        return Ok(0);
                    }
                    let next =
                        self.descriptions
                            .source
                            .write(handle, offset, &workspace[..b as usize])?;
                    self.descriptions.descriptions[d]
                        .as_mut()
                        .ok_or(-9i64)?
                        .offset = next;
                    Ok(b)
                }
                18 => {
                    let (d, handle, offset) = self.handle(i, a)?;
                    if !handle.read {
                        return Err(-9);
                    }
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    {
                        self.scope_directory(i, handle.node)?;
                        self.descriptions
                            .source
                            .snapshot_directory(handle.node, workspace)?;
                    }
                    #[cfg(native_rescue_select)]
                    let selected = i==1 && self.path_grants[i]==21;
                    #[cfg(native_rescue_select)]
                    let (n,next)=if selected {
                        self.descriptions.source.getdents_held(handle.node,handle.physical.ok_or(-9i64)?,offset,&mut workspace[..b as usize])?
                    } else { self.descriptions.source.getdents(handle.node,offset,&mut workspace[..b as usize])? };
                    #[cfg(not(native_rescue_select))]
                    let (n, next) = self.descriptions.source.getdents(
                        handle.node,
                        offset,
                        &mut workspace[..b as usize],
                    )?;
                    #[cfg(all(fs_package_import, not(fs_development)))]
                    {
                        enumeration = self.enumeration_reply(i, &workspace[..n]).map_err(error)?;
                    }
                    self.descriptions.descriptions[d]
                        .as_mut()
                        .ok_or(-9i64)?
                        .offset = next;
                    body = n;
                    Ok(n as u64)
                }
                #[cfg(not(fs_development))]
                19 => {
                    let dir = self.directory(i, a)?;
                    // A removed directory keeps its identity until the last open
                    // description closes. The single scratch slot cannot be reused yet.
                    if !cfg!(fs_package_import)
                        && !self.descriptions.source.scratch_exists
                        && self.open_node(source::PRIVATE)
                    {
                        return Err(-16);
                    }
                    self.descriptions
                        .source
                        .mkdir(dir, &workspace[..b as usize], c)?;
                    Ok(0)
                }
                #[cfg(any(fs_development_cc, native_rescue_dirs))]
                19 => {
                    let dir = self.directory(i, a)?;
                    self.descriptions.source.mkdir(dir, &workspace[..b as usize])?;
                    Ok(0)
                }
                #[cfg(all(fs_development, not(fs_development_cc), not(native_rescue_dirs)))]
                19 => Err(-13),
                #[cfg(native_rescue_dirs)]
                25 => {
                    let dir = self.directory(i, a)?;
                    self.descriptions.source.chmod_directory(dir, &workspace[..b as usize], c)?;
                    Ok(0)
                }
                #[cfg(all(fs_development, not(native_rescue_dirs)))]
                25 => Err(-13),
                #[cfg(all(fs_package_import, not(fs_development)))]
                25 => {
                    let dir = self.directory(i, a)?;
                    self.descriptions
                        .source
                        .chmod(dir, &workspace[..b as usize], c)?;
                    Ok(0)
                }
                #[cfg(fs_package_import)]
                26 => {
                    let source = self.directory(i, a)?;
                    let destination = self.directory(i, c >> 8)?;
                    let (from, to) = workspace[..b as usize].split_at((c & 255) as usize);
                    self.descriptions
                        .source
                        .rename(source, from, destination, to)?;
                    Ok(0)
                }
                20 => {
                    let dir = self.directory(i, a)?;
                    let node = self
                        .descriptions
                        .source
                        .resolve(dir, &workspace[..b as usize])?;
                    if c == 0 && self.open_node(node)
                        || c == 1
                            && self
                                .views
                                .iter()
                                .zip(self.cwd)
                                .any(|(v, cwd)| v.is_some() && cwd == node)
                    {
                        return Err(-16);
                    }
                    self.descriptions
                        .source
                        .unlink(dir, &workspace[..b as usize], c != 0)?;
                    Ok(0)
                }
                _ => Err(-38),
            }
        })();
        if self.cleanup().is_some() {
            return Err(Error::Closed);
        }
        let mut reply = [0; 64];
        reply[..8].copy_from_slice(MAGIC);
        put(&mut reply, 2, binding.map_generation);
        put(&mut reply, 3, self.sequence[i]);
        match result {
            Ok(value) => {
                #[cfg(all(fs_package_import, not(fs_development)))]
                {
                    self.pending_enumerated[i] = enumeration;
                }
                put(&mut reply, 4, value);
                put(&mut reply, 5, body as u64);
            }
            Err(code) => {
                #[cfg(all(fs_package_import, not(fs_development)))]
                {
                    self.pending_enumerated[i] = [0; 2];
                }
                workspace.fill(0);
                body = 0;
                put(&mut reply, 1, code as u64);
            }
        }
        if body == 0 {
            workspace.fill(0);
        }
        self.pending[i] = true;
        Ok((reply, body))
    }
    pub fn delivered(&mut self, b: Binding) -> Result<(), Error> {
        let i = self.view(b)?;
        if !self.pending[i] {
            return Err(Error::Invalid);
        }
        self.sequence[i] = self.sequence[i]
            .checked_add(1)
            .filter(|n| *n != u64::MAX)
            .ok_or(Error::Full)?;
        #[cfg(all(fs_package_import, not(fs_development)))]
        {
            for word in 0..2 {
                self.enumerated[i][word] |= self.pending_enumerated[i][word];
            }
            self.pending_enumerated[i] = [0; 2];
        }
        self.pending[i] = false;
        Ok(())
    }
    fn scratch_clean(&self) -> bool {
        #[cfg(not(fs_development))]
        return self.descriptions.source.clean_scratch();
        #[cfg(fs_development)]
        true
    }
    pub fn shutdown(
        &mut self,
        verify: impl FnOnce(&mut T) -> Result<(), Error>,
    ) -> Result<[i64; 2], Error> {
        if self.views.iter().any(Option::is_some)
            || self.pending.iter().any(|p| *p)
            || self.ticket.is_some()
            || !self.scratch_clean()
        {
            return Err(Error::Invalid);
        }
        self.descriptions.source.release()?;
        self.retired = true;
        self.descriptions.source.client.disconnect_checked(verify)
    }
}

#[cfg(all(test, not(fs_package_import)))]
#[path = "query-files-tests.rs"]
mod tests;

#[cfg(all(test, fs_package_import, not(fs_development)))]
#[path = "import-files-tests.rs"]
mod import_tests;

#[cfg(all(test, fs_development))]
mod development_command_tests {
    use super::*;
    #[test]
    fn development_process_binding_limit_preserves_exact_generation() {
        let maximum = if cfg!(fs_development_cc) { 96 } else { 48 };
        assert_eq!(PROCESS_EPOCHS, maximum);
        for generation in 1..=maximum {
            let binding = Binding {
                slot: 9,
                process_generation: generation,
                handle: 0xb0000000 | u64::from(generation) << 8 | 10,
                map_generation: 2,
            };
            assert_eq!(binding.index(), Ok(8));
            assert_eq!(Binding { handle: binding.handle ^ 256, ..binding }.index(), Err(Error::Invalid));
        }
        let generation = maximum + 1;
        assert_eq!(Binding {
            slot: 9,
            process_generation: generation,
            handle: 0xb0000000 | u64::from(generation) << 8 | 10,
            map_generation: 2,
        }.index(), Err(Error::Invalid));
    }
    #[cfg(fs_development_cc)]
    extern crate std;
    #[cfg(fs_development_cc)]
    use std::vec;
    fn arguments() -> Arguments<'static> {
        let mut a = Arguments {
            args: [&[]; 20],
            env: [&[]; ENV_COUNT],
            argc: 2,
            envc: 6,
        };
        a.args[..2].copy_from_slice(&[b"make", b"--version"]);
        a.env[..6].copy_from_slice(&[
            b"PATH=/pkg",
            b"LC_ALL=C",
            b"HOME=/home",
            b"PWD=/home",
            b"ROOT=/pkg",
            b"TMPDIR=/home",
        ]);
        a
    }
    #[test]
    fn compiler_commands_require_the_profile_and_exact_argument() {
        let mut a = arguments();
        a.argc = 1;
        for path in [b"/bin/cc".as_slice(), b"/bin/run"] {
            a.args[0] = path;
            assert_eq!(
                development_command(path, &a).is_ok(),
                cfg!(fs_development_cc)
            );
            assert!(development_requires_stdin(path));
            a.argc = 2;
            assert!(development_command(path, &a).is_err());
            a.argc = 1;
            a.args[0] = b"cc";
            assert!(development_command(path, &a).is_err());
        }
        for path in [
            b"cc".as_slice(),
            b"/home/cc",
            b"/pkg/cc",
            b"/bin/cc/",
            b"/bin/run/",
        ] {
            a.args[0] = path;
            assert!(development_command(path, &a).is_err());
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_object_modes_select_only_distinct_input_names() {
        for valid in [
            vec![b"/bin/cc".as_slice(), b"-c", b"one.c", b"defs.h"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"two.o"],
        ] {
            assert!(compiler_start(&valid).is_ok());
        }
        for bad in [
            vec![b"/bin/cc".as_slice(), b"-c"],
            vec![b"/bin/cc".as_slice(), b"-c", b"one.c", b"two.c"],
            vec![b"/bin/cc".as_slice(), b"-c", b"one.o"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"defs.h"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"one.c"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"one.o"],
        ] {
            assert!(compiler_start(&bad).is_err());
        }
        let names = [
            b"/bin/cc".as_slice(),
            b"-c",
            b"a.c",
            b"b.h",
            b"c.h",
            b"d.h",
            b"e.h",
            b"f.h",
            b"g.h",
            b"h.h",
        ];
        assert_eq!(compiler_start(&names), Ok(2));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_archives_and_outputs_have_exact_shapes() {
        for valid in [
            vec![
                b"/bin/cc".as_slice(),
                b"-c",
                b"one.c",
                b"defs.h",
                b"-o",
                b"one.o",
            ],
            vec![
                b"/bin/cc".as_slice(),
                b"-ar",
                b"one.o",
                b"two.o",
                b"-o",
                b"lib.a",
            ],
            vec![b"/bin/cc".as_slice(), b"lib.a", b"one.o", b"-o", b"app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"app"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"one.o"],
        ] {
            assert!(compiler_start(&valid).is_ok(), "{valid:?}");
            assert!(compiler_end(&valid) <= valid.len());
        }
        for bad in [
            vec![b"/bin/cc".as_slice(), b"-o", b"app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"Makefile"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"one.c"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"defs.h"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"../app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"/home/app"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"-o", b"app.exe"],
            vec![b"/bin/cc".as_slice(), b"-c", b"one.c", b"-o", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"one.o", b"-o", b"one.o"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"one.c"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"long-object-name.o"],
            vec![b"/bin/cc".as_slice(), b"-ar", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"one.c", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"one.o", b"lib.a", b"lib.a"],
            vec![b"/bin/cc".as_slice(), b"-o", b"app", b"one.c"],
        ] {
            assert!(compiler_start(&bad).is_err(), "{bad:?}");
        }
        assert!(make_target(b"lib.a"));
        assert!(make_target(b"obj/cache.o"));
        assert!(make_observation(10, 0, b"/home/src/foo.c"));
        assert!(!make_observation(16, 1, b"/home/src/foo.c"));
        assert!(compiler_start(&[b"/bin/cc", b"-c", b"src/main.c", b"include/a.h", b"-o", b"out/main.o"]).is_ok());
        assert!(compiler_start(&[b"/bin/cc", b"src/main.c", b"-o", b"out/Makefile"]).is_err());
        assert!(!make_target(b"../lib.a"));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn named_compiler_inputs_are_distinct_project_sources_and_runner_arguments_are_bounded() {
        let mut a = arguments();
        a.args[..4].copy_from_slice(&[b"/bin/cc", b"one.c", b"two.c", b"defs.h"]);
        a.argc = 4;
        assert!(development_command(b"/bin/cc", &a).is_ok());
        for name in [
            b"".as_slice(),
            b"../a.c",
            b"a..c",
            b"/home/a.c",
            b"./a.c",
            b"dir/sub/a.c",
            b"dir//a.c",
            b"dir/../a.c",
            b"-a.c",
            b"a.o",
            b".a.c",
            b"a.c\0",
            b"a c.c",
            b"a:c",
        ] {
            a.args[1] = name;
            assert!(development_command(b"/bin/cc", &a).is_err());
        }
        a.args[1] = b"two.c";
        assert!(development_command(b"/bin/cc", &a).is_err());
        a.argc = 2;
        a.args[1] = b"defs.h";
        assert!(development_command(b"/bin/cc", &a).is_err());
        a.args[1] = b"one.c";
        a.argc = 10;
        assert!(development_command(b"/bin/cc", &a).is_err());
        a.argc = 3;
        a.args[..3].copy_from_slice(&[b"/bin/run", b"app", b"--decimal"]);
        assert!(development_command(b"/bin/run", &a).is_ok());
        a.args[1] = b"@freq-1";
        assert!(development_command(b"/bin/run", &a).is_ok());
        for name in [b"@".as_slice(), b"@make", b"@bc.o", b"@../freq", b"@Upper"] {
            a.args[1] = name;
            assert!(development_command(b"/bin/run", &a).is_err());
        }
        a.args[1] = b"app";
        a.args[2] = b"";
        assert!(development_command(b"/bin/run", &a).is_ok());
        a.args[1] = b"";
        assert!(development_command(b"/bin/run", &a).is_err());
        a.argc = 2;
        for name in [
            b"../app".as_slice(),
            b"/home/app",
            b"./app",
            b"-app",
            b".app",
        ] {
            a.args[1] = name;
            assert!(development_command(b"/bin/run", &a).is_err());
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_read_option_selects_one_relative_input_without_changing_plain_arguments() {
        let mut a = arguments();
        for (program, file) in [
            (b"puff".as_slice(), b"input.deflate".as_slice()),
            (b"build/puff".as_slice(), b"data/input.deflate".as_slice()),
            (b"@puff".as_slice(), b"Makefile".as_slice()),
        ] {
            a.args[..5].copy_from_slice(&[b"/bin/run", b"--read", file, program, file]);
            a.argc = 5;
            assert!(development_command(b"/bin/run", &a).is_ok());
            assert_eq!(runner_start(&a.args[..a.argc]), Ok(3));
        }
        for file in [
            b"".as_slice(), b"/home/input", b"/dev/pkg/list", b"../input",
            b"./input", b"a/b/c", b"a//b", b"a/../b", b".hidden", b"-input",
        ] {
            a.args[2] = file;
            assert!(development_command(b"/bin/run", &a).is_err(), "{file:?}");
        }
        a.args[2] = b"input";
        for argc in [2, 3] {
            a.argc = argc;
            assert!(development_command(b"/bin/run", &a).is_err());
        }
        a.args[3] = b"@../puff";
        a.argc = 4;
        assert!(development_command(b"/bin/run", &a).is_err());
        a.args[..10].copy_from_slice(&[
            b"/bin/run", b"--read", b"input", b"@puff", b"1", b"2", b"3", b"4", b"5", b"6",
        ]);
        a.argc = 9;
        assert!(development_command(b"/bin/run", &a).is_ok());
        a.argc = 10;
        assert!(development_command(b"/bin/run", &a).is_err());
        a.argc = 5;
        a.args[4] = b"";
        assert!(development_command(b"/bin/run", &a).is_err());
        a.args[..4].copy_from_slice(&[b"/bin/run", b"puff", b"--read", b"input"]);
        a.argc = 4;
        assert!(development_command(b"/bin/run", &a).is_ok());
        assert_eq!(runner_start(&a.args[..a.argc]), Ok(1));
        assert_eq!(runner_start(&[b"/bin/run"]), Ok(1));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_lists_have_exact_order_distinct_paths_and_unchanged_argument_bounds() {
        for args in [
            vec![b"/bin/run".as_slice(), b"--read=a,b", b"--create=x,y,z", b"@comm", b"a", b"b"],
            vec![b"/bin/run".as_slice(), b"--create=out/x,out/y", b"bin/comm"],
            vec![b"/bin/run".as_slice(), b"--read=a", b"app"],
            vec![b"/bin/run".as_slice(), b"app", b"--read=a,a", b"--create="],
        ] {
            assert!(runner_start(&args).is_ok(), "{args:?}");
        }
        for options in [
            vec![b"--read=".as_slice()], vec![b"--create=".as_slice()],
            vec![b"--read=a,b,c".as_slice()], vec![b"--create=x,y,z,w".as_slice()],
            vec![b"--read=a,a".as_slice()], vec![b"--create=x,x".as_slice()],
            vec![b"--read=a,,b".as_slice()], vec![b"--create=x,".as_slice()],
            vec![b"--read=a,b".as_slice(), b"--create=x,a"],
            vec![b"--create=x".as_slice(), b"--read=a"],
            vec![b"--read=a".as_slice(), b"--read=b"],
            vec![b"--create=x".as_slice(), b"--create=y"],
            vec![b"--read=a".as_slice(), b"--create=/home/x"],
            vec![b"--read=./a".as_slice()], vec![b"--create=a/b/c".as_slice()],
            vec![b"--read=../a".as_slice()], vec![b"--create=.hidden".as_slice()],
            vec![b"--read".as_slice(), b"a", b"--create=x"],
        ] {
            let mut args = vec![b"/bin/run".as_slice()];
            args.extend(options);
            args.push(b"app");
            assert!(runner_start(&args).is_err(), "{args:?}");
        }
        assert!(runner_start(&[b"/bin/run", b"--read=a,b"]).is_err());
        assert!(runner_start(&[b"/bin/run", b"--create=x"]).is_err());
        let mut args: std::vec::Vec<&[u8]> = vec![b"/bin/run", b"--read=a,b", b"--create=x,y,z", b"app", b"1", b"2", b"3", b"4", b"5"];
        assert_eq!(runner_start(&args), Ok(3));
        args.push(b"6");
        assert!(runner_start(&args).is_err());
        let long = [b'a'; 64];
        assert!(runner_list(&long, 2).is_err());
        assert!(runner_list(&long[..63], 2).is_ok());
    }
    #[test]
    fn make_command_is_selected_only_in_its_profile() {
        let mut a = arguments();
        assert_eq!(
            development_command(b"/pkg/make", &a).is_ok(),
            cfg!(fs_development_make)
        );
        assert_eq!(
            development_requires_stdin(b"/pkg/make"),
            !cfg!(fs_development_make)
        );
        a.args[0] = b"/pkg/make";
        assert_eq!(
            development_command(b"/pkg/make", &a).is_ok(),
            cfg!(fs_development_make)
        );
        for path in [b"make".as_slice(), b"/pkg/make-candidate", b"/home/make"] {
            assert!(development_command(path, &a).is_err());
        }
    }
    #[test]
    fn make_rejects_build_arguments_and_uncontrolled_environment() {
        let mut a = arguments();
        for arg in [b"-f".as_slice(), b"all", b"--version=1", b""] {
            a.args[1] = arg;
            assert!(development_command(b"/pkg/make", &a).is_err());
        }
        a.args[1] = b"--version";
        a.argc = 3;
        assert!(development_command(b"/pkg/make", &a).is_err());
        a.argc = 2;
        for env in [
            b"MAKEFLAGS=-f /home/x".as_slice(),
            b"MAKEFILES=/home/x",
            b"PATH=/home",
            b"PWD=/pkg",
            b"LC_ALL=en_US",
            b"HOME=/pkg",
            b"ROOT=/",
            b"TMPDIR=/pkg",
        ] {
            a.env[0] = env;
            assert!(development_command(b"/pkg/make", &a).is_err());
        }
        a = arguments();
        a.env[6] = b"MAKEFLAGS=";
        a.envc = 7;
        assert!(development_command(b"/pkg/make", &a).is_err());
    }
    #[test]
    fn only_embedded_make_accepts_the_fixed_recipe_path() {
        let mut a = arguments();
        let enabled = cfg!(all(fs_development_make, not(fs_development_disk)));
        a.args[1] = b"-f/home/Makefile";
        assert_eq!(development_command(b"/pkg/make", &a).is_ok(), enabled);
        a.argc = 3;
        a.args[2] = b"count-files";
        assert_eq!(development_command(b"/pkg/make", &a).is_ok(), enabled);
        a.args[2] = b"main.o";
        assert_eq!(
            development_command(b"/pkg/make", &a).is_ok(),
            cfg!(fs_development_cc)
        );
        for target in [
            b"".as_slice(),
            b"main.c",
            b"../main.o",
            b"/home/main.o",
            b"-j8",
            b"X=1",
            b"../other",
            b"two words",
            &[b'a'; 65],
        ] {
            a.args[2] = target;
            assert!(development_command(b"/pkg/make", &a).is_err());
        }
        a.argc = 2;
        a.args[1] = b"-f/home/other";
        assert!(development_command(b"/pkg/make", &a).is_err());
    }
    #[cfg(all(fs_development_make, not(fs_development_disk)))]
    #[test]
    fn make_may_only_open_the_makefile_for_reading() {
        assert!(make_observation(9, 0, b""));
        assert!(make_observation(27, 0, b""));
        assert!(make_observation(21, 0, b"/home"));
        assert!(make_observation(10, 0, b"/home/Makefile"));
        for flags in 0..256 {
            assert_eq!(
                make_observation(16, flags, b"/home/Makefile"),
                matches!(flags, 1 | 65)
            );
        }
        for path in [
            b"/pkg/wc".as_slice(),
            b"/dev/pkg/import",
            b"/home/.terminfo",
            b"/home/.hidden",
            b"../sources",
            b"/home/nested/sub/input",
            b"/home/../Makefile",
        ] {
            for op in [1, 8, 10, 16, 21, 22] {
                assert!(!make_observation(op, 1, path));
            }
        }
        for op in [13, 18, 19, 20, 23, 25, 26] {
            assert!(!make_observation(op, 0, b"/home/Makefile"));
        }
        for path in [b"sources".as_slice(), b"./count", b"/home/main.c"] {
            for op in [10, 21] {
                assert!(make_observation(op, 0, path));
            }
            for op in [1, 8, 16, 22] {
                assert!(!make_observation(op, 1, path));
            }
        }
    }
    #[cfg(fs_development_terminal)]
    #[test]
    fn terminal_input_requires_an_explicit_grant_and_no_file_alias() {
        for path in [
            b"/pkg/bytecount".as_slice(),
            b"/pkg/wc",
            b"/pkg/grep",
            b"/pkg/cut",
        ] {
            assert_eq!(terminal_input(path, None, false, false), Ok(false));
            let grant = if terminal_command(path) {
                Ok(true)
            } else {
                Err(Error::Remote(-13))
            };
            assert_eq!(terminal_input(path, None, true, false), grant);
            assert_eq!(terminal_input(path, None, false, true), grant);
            assert_eq!(
                terminal_input(path, None, true, true),
                Err(Error::Remote(-13))
            );
            assert_eq!(
                development_requires_stdin(path),
                !cfg!(fs_development_cc) || path != b"/pkg/bytecount"
            );
            for selector in 0..=u8::MAX {
                for (terminal, pipe) in [(true, false), (false, true), (true, true)] {
                    assert_eq!(
                        terminal_input(path, Some(selector), terminal, pipe),
                        Err(Error::Remote(-13))
                    );
                }
                assert_eq!(
                    terminal_input(path, Some(selector), false, false),
                    Ok(false)
                );
            }
        }
        for path in [
            b"/pkg/make".as_slice(),
            b"/bin/cc",
            b"/bin/run",
            b"/home/wc",
            b"/pkg/wc/",
            b"wc",
            b"",
        ] {
            for (terminal, pipe) in [(true, false), (false, true), (true, true)] {
                assert_eq!(
                    terminal_input(path, None, terminal, pipe),
                    Err(Error::Remote(-13))
                );
            }
        }
    }
    #[cfg(fs_development_terminal)]
    #[test]
    fn compiler_terminal_profile_keeps_the_two_tool_allowlist() {
        for path in [b"/pkg/grep".as_slice(), b"/pkg/cut"] {
            assert_eq!(terminal_command(path), !cfg!(fs_development_cc));
            assert_eq!(
                terminal_input(path, None, true, false).is_ok(),
                !cfg!(fs_development_cc)
            );
            assert_eq!(
                terminal_input(path, None, false, true).is_ok(),
                !cfg!(fs_development_cc)
            );
        }
        for path in [b"/bin/cc".as_slice(), b"/bin/run", b"/pkg/make"] {
            assert!(!terminal_command(path));
        }
    }
    #[test]
    fn existing_commands_keep_their_arguments_and_input_rules() {
        let mut a = arguments();
        for (name, arg, path, stdin) in [
            (
                b"bytecount".as_slice(),
                b"--decimal".as_slice(),
                b"/pkg/bytecount".as_slice(),
                cfg!(all(fs_development_terminal, not(fs_development_cc))),
            ),
            (b"wc", b"-l", b"/pkg/wc", true),
            (b"cut", b"-f3", b"/pkg/cut", true),
            (
                b"grep",
                b"GENERATE_STDIO_H_FALSE\"]=\"\"",
                b"/pkg/grep",
                true,
            ),
        ] {
            a.args[..2].copy_from_slice(&[name, arg]);
            assert_eq!(
                development_command(path, &a).is_ok(),
                !(cfg!(fs_development_cc) && matches!(path, b"/pkg/cut" | b"/pkg/grep"))
            );
            assert_eq!(development_requires_stdin(path), stdin);
            a.args[1] = b"--version";
            assert!(development_command(path, &a).is_err());
        }
    }
}

#[cfg(all(test, fs_development_desktop))]
#[path = "graphical-files-tests.rs"]
mod graphical_files_tests;
#[cfg(all(test, native_rescue_tr))]
mod rescue_tr_tests {
    extern crate std;
    use super::*;
    use std::vec;

    #[test]
    fn rescue_tr_payload_has_only_one_exact_immutable_image() {
        let mut raw = vec![0u8; 128];
        raw[..8].copy_from_slice(b"AERTR001");
        raw[8..12].copy_from_slice(&64u32.to_le_bytes());
        raw[64..].fill(0x5a);
        let payload = rescue_tr_payload(&raw, 8).unwrap();
        assert_eq!(payload.tools_image, &raw[64..]);
        assert_eq!(payload.cache_len(), 64);
        assert!(payload.image.is_empty() && payload.installed.is_empty()
            && payload.wc_image.is_empty() && payload.wc_installed.is_empty()
            && payload.tools_installed.is_empty());
        for phase in [0, 1, 7, 9, 255] { assert!(rescue_tr_payload(&raw, phase).is_err()); }
        for at in (0..8).chain(12..64) {
            let mut bad = raw.clone(); bad[at] ^= 1;
            assert!(rescue_tr_payload(&bad, 8).is_err(), "header offset {at}");
        }
        for n in [0u32, 63, 65, 176 * 1024 + 1, u32::MAX] {
            let mut bad = raw.clone(); bad[8..12].copy_from_slice(&n.to_le_bytes());
            assert!(rescue_tr_payload(&bad, 8).is_err());
        }
        for n in [0usize, 7, 11, 63, 64, 127] { assert!(rescue_tr_payload(&raw[..n], 8).is_err()); }
        raw.push(0); assert!(rescue_tr_payload(&raw, 8).is_err());
        let mut largest = vec![0u8; 64 + 176 * 1024];
        largest[..8].copy_from_slice(b"AERTR001");
        largest[8..12].copy_from_slice(&(176u32 * 1024).to_le_bytes());
        assert_eq!(rescue_tr_payload(&largest, 8).unwrap().tools_image.len(), 176 * 1024);
        assert!(rescue_tr_payload(b"AEDEV001", 8).is_err());
    }

    #[test]
    fn rescue_tr_exec_has_one_path_and_exact_arguments_without_environment() {
        let mut raw = [0u8; ARG_BYTES];
        raw[..8].copy_from_slice(&[3, 0, 0, 0, 16, 0, 1, 0]);
        raw[18] = 3; raw[20] = 6;
        raw[128..144].copy_from_slice(b"tr\0-d\0[:space:]\0");
        assert_eq!(rescue_exec(b"/bin/tr", &raw, 64),
            Ok(Exec::Tool { address: 0x9c0000, length: 64 }));
        for path in [b"tr".as_slice(), b"/pkg/tr", b"/bin/../tr", b"/bin//tr", b"/bin/true", b"/bin/tr/", b"/bin/tr\0"] {
            assert!(rescue_exec(path, &raw, 64).is_err());
        }
        for at in [0usize, 2, 4, 6, 8, 16, 18, 20, 22, 56, 80, 127, 128, 131, 134, 143, 144, ARG_BYTES - 1] {
            let mut bad = raw; bad[at] ^= 1;
            assert!(rescue_exec(b"/bin/tr", &bad, 64).is_err(), "argument offset {at}");
        }
        let mut env = raw; env[2] = 1; env[4] = 20; env[56] = 16;
        env[144..148].copy_from_slice(b"A=B\0");
        assert!(rescue_exec(b"/bin/tr", &env, 64).is_err());
        for n in [0usize, 63, 176 * 1024 + 1, usize::MAX] { assert!(rescue_exec(b"/bin/tr", &raw, n).is_err()); }
        assert!(rescue_exec(b"/bin/tr", &raw, 176 * 1024).is_ok());
    }
}

#[cfg(all(test, native_rescue_set))]
mod rescue_set_tests {
    extern crate std;
    use super::*;
    use std::vec::Vec;

    fn arguments(args: &[&[u8]], env: &[&[u8]]) -> [u8; ARG_BYTES] {
        let mut raw = [0; ARG_BYTES];
        raw[..2].copy_from_slice(&(args.len() as u16).to_le_bytes());
        raw[2..4].copy_from_slice(&(env.len() as u16).to_le_bytes());
        raw[6] = 1;
        let mut used = 0usize;
        for (entries, base) in [(args, 16), (env, 56)] {
            for (index, entry) in entries.iter().enumerate() {
                raw[base + index * 2..base + index * 2 + 2].copy_from_slice(&(used as u16).to_le_bytes());
                raw[128 + used..128 + used + entry.len()].copy_from_slice(entry);
                used += entry.len() + 1;
            }
        }
        raw[4..6].copy_from_slice(&(used as u16).to_le_bytes());
        raw
    }

    #[test]
    fn rescue_set_reference_is_exact_and_claims_no_cache_or_package_bytes() {
        let mut raw = [0u8; 1024];
        raw[..8].copy_from_slice(b"AERSET01");
        raw[8..40].fill(0x59); // Full reference identity is checked by Owner entry.
        let payload = rescue_set_payload(&raw, 8).unwrap();
        assert_eq!(payload.cache_len(), 0);
        assert!(payload.image.is_empty() && payload.installed.is_empty()
            && payload.wc_image.is_empty() && payload.wc_installed.is_empty()
            && payload.tools_image.is_empty() && payload.tools_installed.is_empty());
        assert!(rescue_set_caches().0.is_empty());
        for phase in [0, 1, 7, 9, 255] { assert!(rescue_set_payload(&raw, phase).is_err()); }
        for offset in (0..8).chain(40..1024) {
            let mut bad = raw; bad[offset] ^= 1;
            assert!(rescue_set_payload(&bad, 8).is_err(), "offset {offset}");
        }
        for length in [0usize, 7, 39, 40, 1023] { assert!(rescue_set_payload(&raw[..length], 8).is_err()); }
        let mut bad = raw.to_vec(); bad.push(0);
        assert!(rescue_set_payload(&bad, 8).is_err());
        raw[..8].copy_from_slice(b"AERTR001");
        assert!(rescue_set_payload(&raw, 8).is_err());
    }

    #[test]
    fn rescue_set_has_only_31_fixed_invocations_and_kernel_selector() {
        let commands: &[&[&[u8]]] = &[
            &[b"awk", b"{print $1}"], &[b"chmod", b"600", b"/missing"],
            &[b"cmp", b"/missing", b"/absent"], if cfg!(native_rescue_paths) { &[b"cp", b"/home/backup", b"/home/active"] } else { &[b"cp", b"/missing", b"/absent"] },
            &[b"find", b"/missing", b"-print"], &[b"grep", b"-F", b"Aether"],
            if cfg!(native_rescue_paths) { &[b"ls", b"/home/active"] } else { &[b"ls", b"/missing"] }, if cfg!(native_rescue_paths) { &[b"mv", b"/home/active", b"/home/moved"] } else { &[b"mv", b"/missing", b"/absent"] },
            if cfg!(native_rescue_paths) { &[b"rm", b"/home/moved"] } else { &[b"rm", b"/missing"] }, &[b"sed", b"s/old/new/g"], &[b"sha256sum"],
            &[b"sort", b"--parallel=1", b"-S", b"64K"], &[b"stty", b"-a"],
            &[b"tail", b"-n", b"2"], &[b"tr", b"-d", b"[:space:]"],
            &[b"true"],
            &[b"false"],
            &[b"printf", b"TOOL:%s:%d\\n", b"ok", b"7"],
            &[b"echo", b"TOOLS", b"ok"],
            &[b"[", b"yes", b"=", b"yes", b"]"],
            &[b"pwd"],
            &[b"basename", b"/a/b"],
            &[b"dirname", b"/a/b"],
            &[b"test", b"-e", b"/missing"],
            if cfg!(native_rescue_paths) { &[b"cat", b"/home/active"] } else { &[b"cat", b"/missing"] },
            &[b"head", b"/missing"],
            &[b"wc", b"/missing"],
            &[b"mkdir", b"/missing"],
            &[b"rmdir", b"/missing"],
            &[b"ln", b"/missing", b"/new"],
            &[b"mktemp", b"-q", b"/tmp/rXXXXXX"],
        ];
        for args in commands {
            let mut path = b"/bin/".to_vec(); path.extend_from_slice(args[0]);
            let raw = arguments(args, &[]);
            assert_eq!(rescue_exec(&path, &raw, 0), Ok(Exec::Tool { address: 0x9c0000, length: 1 }));
            for length in [1usize, 64, 176 * 1024, usize::MAX] { assert!(rescue_exec(&path, &raw, length).is_err()); }
            for prefix in [b"".as_slice(), b"/pkg/", b"/bin/../", b"/bin//"] {
                let mut bad = prefix.to_vec(); bad.extend_from_slice(args[0]);
                assert!(rescue_exec(&bad, &raw, 0).is_err());
            }
            let mut nul = path.clone(); nul.push(0);
            assert!(rescue_exec(&nul, &raw, 0).is_err());
            assert!(rescue_exec(&path, &arguments(args, &[b"A=B"]), 0).is_err());
            let mut extra = args.to_vec(); extra.push(b"extra");
            assert!(rescue_exec(&path, &arguments(&extra, &[]), 0).is_err());
            if args.len() > 1 { assert!(rescue_exec(&path, &arguments(&args[..args.len()-1], &[]), 0).is_err()); }
            for index in 0..args.len() {
                if cfg!(native_rescue_names) && index > 0 && matches!(args[0], b"cat" | b"ls" | b"cp" | b"mv" | b"rm") { continue; }
                let mut values: Vec<Vec<u8>> = args.iter().map(|v| v.to_vec()).collect();
                values[index][0] ^= 1;
                let changed: Vec<&[u8]> = values.iter().map(|v| v.as_slice()).collect();
                assert!(rescue_exec(&path, &arguments(&changed, &[]), 0).is_err());
            }
            for offset in [0usize, 2, 4, 6, 8, 16, 54, 56, 80, 127, ARG_BYTES-1] {
                let mut bad = raw; bad[offset] ^= 1;
                assert!(rescue_exec(&path, &bad, 0).is_err(), "metadata offset {offset}");
            }
        }
        for name in [b"toybox".as_slice(), b"sh", b"env", b":", b"echo", b"/bin/tr"] {
            let mut path = b"/bin/".to_vec(); path.extend_from_slice(name);
            assert!(rescue_exec(&path, &arguments(&[name], &[]), 0).is_err());
        }
        let split_awk = arguments(&[b"awk", b"{print", b"$1}"], &[]);
        assert!(rescue_exec(b"/bin/awk", &split_awk, 0).is_err());
        let arbitrary = arguments(&[b"awk", b"BEGIN {system(\"sh\")}"], &[]);
        assert!(rescue_exec(b"/bin/awk", &arbitrary, 0).is_err());
        assert!(rescue_exec(b"/bin/sha256sum", &arguments(&[], &[]), 0).is_err());
    }
}

#[cfg(all(test, native_rescue_storage))]
mod rescue_storage_tests {
    extern crate std;
    use super::*;
    use std::{boxed::Box, collections::VecDeque};
    struct Wire(VecDeque<filesystem_service::Message>, Option<usize>);
    impl Channel for Wire {
        fn receive(&mut self, out: &mut filesystem_service::Message) -> Result<(), i64> {
            *out = self.0.pop_front().ok_or(-5i64)?; Ok(())
        }
        fn send(&mut self, raw: &filesystem_service::Message) -> Result<(), i64> {
            if let Some(step) = self.1.as_mut() {
                match *step {
                    0 => assert_eq!(filesystem_service::word(raw, 1), 1),
                    1 => { assert_eq!(&raw[..4], b"dest"); assert!(raw[4..].iter().all(|b| *b == 0)); }
                    2 => assert_eq!(filesystem_service::word(raw, 1), 3),
                    _ => panic!("exclusive create attempted a storage mutation"),
                }
                *step += 1; return Ok(());
            }
            panic!("descriptor/ticket control attempted storage I/O")
        }
        fn close(&mut self) -> [i64; 2] { [0; 2] }
    }
    fn fixture() -> (Box<Files<Wire>>, Binding, Binding) {
        let mut queue = VecDeque::new();
        for token in [1, 2] {
            let mut raw = [0; 64]; raw[..8].copy_from_slice(filesystem_service::MAGIC);
            for (at, value) in [(2, 1), (3, token), (4, 1), (5, 2)] { filesystem_service::put(&mut raw, at, value); }
            queue.push_back(raw);
        }
        let mut reference = Box::new([0; 1024]); reference[..8].copy_from_slice(b"AERSET01");
        let payload = rescue_set_payload(Box::leak(reference), 8).unwrap();
        let mut slot = Box::new(MaybeUninit::<Files<Wire>>::uninit());
        Files::connect_in_place(&mut slot, Wire(queue, None), 1, payload).unwrap();
        // SAFETY: successful real Client greetings initialized all enclosing fields.
        let mut files = unsafe { slot.assume_init() };
        files.cold(&mut [0; 4096], rescue_set_caches()).unwrap();
        let root = Binding { slot: 1, process_generation: 1, handle: 0xb0000102, map_generation: 1 };
        let child = Binding { slot: 2, process_generation: 1, handle: 0xb0000103, map_generation: 2 };
        files.admit_root(root).unwrap();
        (files, root, child)
    }
    fn tr_arguments() -> [u8; ARG_BYTES] {
        let mut raw = [0; ARG_BYTES]; raw[..8].copy_from_slice(&[3, 0, 0, 0, 16, 0, 1, 0]);
        raw[18] = 3; raw[20] = 6; raw[128..144].copy_from_slice(b"tr\0-d\0[:space:]\0"); raw
    }
    #[test]
    fn storage_exec_ticket_preserves_inherited_input_output_and_exact_commit() {
        let (mut f, root, child) = fixture();
        // Real descriptor admission around modeled held /home file handles. No disk I/O is claimed.
        let home = f.descriptions.source.client.home().unwrap();
        for write in [false, true] {
            f.descriptions.open_read_using(0, false, |_| Ok(source::Open {
                node: 255, physical: Some(home), read: !write, write, append: false,
            })).unwrap();
        }
        f.inherit(root, child).unwrap();
        let raw = tr_arguments();
        assert!(f.validate_rescue_exec(root, b"/bin/tr", &raw, Some(0)).is_err());
        assert!(f.validate_rescue_exec(child, b"/pkg/tr", &raw, Some(0)).is_err());
        assert!(f.validate_rescue_exec(child, b"/bin/tr", &raw, Some(1)).is_err());
        f.descriptions.set_close_on_exec_in(1, 0, true).unwrap();
        assert!(f.validate_rescue_exec(child, b"/bin/tr", &raw, Some(0)).is_err());
        f.descriptions.set_close_on_exec_in(1, 0, false).unwrap();
        let exec = f.validate_rescue_exec(child, b"/bin/tr", &raw, Some(0)).unwrap();
        assert!(f.validate_rescue_exec(child, b"/bin/tr", &raw, Some(0)).is_err());
        assert!(f.exec_committed(child, 4, exec).is_err());
        f.exec_refused(child).unwrap(); assert!(f.ticket.is_none());
        let exec = f.validate_rescue_exec(child, b"/bin/tr", &raw, Some(0)).unwrap();
        let next = f.exec_committed(child, 3, exec).unwrap();
        assert_eq!(f.file_view(next), Ok((3, 0)));
        assert_eq!(f.file_view(root), Ok((3, 0)));
        assert!(f.file_view(child).is_err());
        assert!(f.validate_rescue_exec(next, b"/bin/tr", &raw, Some(0)).is_err());
        assert!(f.exec_committed(next, 4, exec).is_err());
    }
    #[cfg(native_rescue_paths)]
    #[test]
    fn path_grant_lifetime_is_bound_to_refusal_commit_and_settlement() {
        fn args(name: &[u8], path: &[u8]) -> [u8; ARG_BYTES] {
            let mut raw = [0; ARG_BYTES]; raw[0] = 2; raw[6] = 1;
            raw[18] = (name.len() + 1) as u8;
            raw[128..128+name.len()].copy_from_slice(name);
            raw[129+name.len()..129+name.len()+path.len()].copy_from_slice(path);
            raw[4] = (name.len() + path.len() + 2) as u8; raw
        }
        let (mut f, root, child) = fixture(); f.inherit(root, child).unwrap();
        let raw = args(b"ls", b"/home/active");
        f.validate_rescue_exec(child, b"/bin/ls", &raw, None).unwrap();
        assert_eq!(f.path_grants[1], 2);
        #[cfg(native_rescue_names)]
        assert_eq!(f.name_grant.lengths, [6, 0]);
        f.exec_refused(child).unwrap(); assert_eq!(f.path_grants[1], 0);
        #[cfg(native_rescue_names)]
        assert_eq!(f.name_grant.lengths, [0, 0]);
        let exec = f.validate_rescue_exec(child, b"/bin/ls", &raw, None).unwrap();
        let next = f.exec_committed(child, 3, exec).unwrap();
        assert_eq!(f.path_grants[1], 2);
        #[cfg(native_rescue_names)]
        assert_eq!(f.name_grant.lengths, [6, 0]);
        // Real prepare/delivery must refuse another path before the panic-on-I/O channel.
        let mut wire = [0; 64]; wire[..8].copy_from_slice(MAGIC);
        for (at, value) in [(1, 10), (2, 3), (3, 1), (5, 12)] { put(&mut wire, at, value); }
        let mut work = [0; 4096]; work[..12].copy_from_slice(b"/home/backup");
        let (reply, n) = f.prepare(next, &wire, &mut work).unwrap();
        assert_eq!((word(&reply, 1) as i64, n), (-13, 0)); f.delivered(next).unwrap();
        assert!(f.fork_allowed(next).is_err());
        f.settle(next).unwrap(); assert_eq!(f.path_grants[1], 0);
        #[cfg(native_rescue_names)]
        assert_eq!(f.name_grant.lengths, [0, 0]);
        let later = Binding { process_generation: 2, handle: 0xb0000203, map_generation: 4, ..child };
        f.inherit(root, later).unwrap(); assert_eq!(f.path_grants[1], 0);
    }

    #[cfg(native_rescue_names)]
    #[test]
    fn exclusive_copy_existing_destination_has_no_storage_mutation() {
        let (mut f, _, _) = fixture();
        f.configure(|wire| {
            wire.1 = Some(0);
            let mut found = [0; 64]; found[..8].copy_from_slice(filesystem_service::MAGIC);
            for (at, value) in [(2, 1), (3, 3), (4, 2), (5, 4)] { filesystem_service::put(&mut found, at, value); }
            let mut closed = [0; 64]; closed[..8].copy_from_slice(filesystem_service::MAGIC);
            filesystem_service::put(&mut closed, 2, 1);
            wire.0.push_back(found); wire.0.push_back(closed); Ok(())
        }).unwrap();
        assert!(matches!(f.descriptions.source.open(1, b"/home/dest", 14, 0o600), Err(-17)));
        f.configure(|wire| { assert_eq!(wire.1, Some(3)); assert!(wire.0.is_empty()); Ok(()) }).unwrap();
    }

    #[cfg(native_rescue_inspect)]
    #[test]
    fn inspector_ticket_binds_read_only_names_and_clears_through_settlement() {
        let (mut f, root, child) = fixture(); f.inherit(root, child).unwrap();
        let raw = super::rescue_inspect_tests::args(&[b"grep", b"-F", b"Aether", b"/home/source"]);
        let exec = f.validate_rescue_exec(child, b"/bin/grep", &raw, None).unwrap();
        assert_eq!(f.path_grants[1], 6); assert_eq!(f.name_grant.lengths, [6, 0]);
        let next = f.exec_committed(child, 3, exec).unwrap();
        let mut wire = [0; 64]; wire[..8].copy_from_slice(MAGIC);
        for (at, value) in [(1, 16), (2, 3), (3, 1), (4, 16), (5, 12), (6, 14 | (0o600 << 16))] { put(&mut wire, at, value); }
        let mut work = [0; 4096]; work[..12].copy_from_slice(b"/home/source");
        let (reply, n) = f.prepare(next, &wire, &mut work).unwrap();
        assert_eq!((word(&reply, 1) as i64, n), (-13, 0)); f.delivered(next).unwrap();
        f.settle(next).unwrap(); assert_eq!(f.path_grants[1], 0); assert_eq!(f.name_grant.lengths, [0, 0]);
        let later = Binding { process_generation: 2, handle: 0xb0000203, map_generation: 4, ..child };
        f.inherit(root, later).unwrap();
        let old = super::rescue_inspect_tests::args(&[b"grep", b"-F", b"Aether"]);
        f.validate_rescue_exec(later, b"/bin/grep", &old, None).unwrap();
        assert_eq!(f.path_grants[1], 0); assert_eq!(f.name_grant.lengths, [0, 0]);
    }

    #[cfg(native_rescue_transform)]
    #[test]
    fn transformer_and_stdin_tr_preserve_inherited_input_and_redirected_output() {
        for (path, values, grant) in [
            (b"/bin/wc".as_slice(), &[b"wc".as_slice(), b"-l", b"/home/source"][..], 12),
            (b"/bin/tr", &[b"tr".as_slice(), b"-d", b"[:space:]"][..], 0),
        ] {
            let (mut f, root, child) = fixture();
            let home = f.descriptions.source.client.home().unwrap();
            for write in [false, true] {
                f.descriptions.open_read_using(0, false, |_| Ok(source::Open {
                    node: 255, physical: Some(home), read: !write, write, append: false,
                })).unwrap();
            }
            f.inherit(root, child).unwrap();
            let raw = super::rescue_inspect_tests::args(values);
            let exec = f.validate_rescue_exec(child, path, &raw, Some(0)).unwrap();
            assert_eq!(f.path_grants[1], grant);
            let next = f.exec_committed(child, 3, exec).unwrap();
            assert_eq!(f.file_view(next), Ok((3, 0))); assert_eq!(f.file_view(root), Ok((3, 0)));
            assert!(f.handle(1, 0).unwrap().1.read); assert!(!f.handle(1, 0).unwrap().1.write);
            assert!(f.handle(1, 1).unwrap().1.write); assert!(!f.handle(1, 1).unwrap().1.read);
            assert!(f.file_view(child).is_err());
            // Named mutation remains forbidden while the held output stream survives.
            let mut wire = [0; 64]; wire[..8].copy_from_slice(MAGIC);
            for (at, value) in [(1, 16), (2, 3), (3, 1), (4, 16), (5, 12), (6, 14 | (0o600 << 16))] { put(&mut wire, at, value); }
            let mut work = [0; 4096]; work[..12].copy_from_slice(b"/home/source");
            let (reply, n) = f.prepare(next, &wire, &mut work).unwrap();
            assert_eq!((word(&reply, 1) as i64, n), (-13, 0)); f.delivered(next).unwrap();
        }
    }

    #[cfg(native_rescue_dirs)]
    #[test]
    fn find_restores_only_its_exact_existing_working_directory_without_io() {
        let (mut f, root, child) = fixture(); f.inherit(root, child).unwrap();
        let raw=super::rescue_inspect_tests::args(&[b"find",b"/home/work",b"-maxdepth",b"0",b"-type",b"d",b"-perm",b"0700"]);
        let exec=f.validate_rescue_exec(child,b"/bin/find",&raw,None).unwrap();
        let next=f.exec_committed(child,3,exec).unwrap();
        fn restore(f:&mut Files<Wire>,binding:Binding,path:&[u8])->i64 {
            let mut raw=[0;64];raw[..8].copy_from_slice(MAGIC);
            for(at,value)in[(1,13),(2,binding.map_generation),(3,f.sequence[1]),(5,path.len() as u64)]{put(&mut raw,at,value);}
            let mut work=[0;4096];work[..path.len()].copy_from_slice(path);
            let(reply,n)=f.prepare(binding,&raw,&mut work).unwrap();assert_eq!(n,0);f.delivered(binding).unwrap();word(&reply,1) as i64
        }
        assert_eq!(f.cwd[1],source::PM);
        assert_eq!(restore(&mut f,next,b"/home"),0);assert_eq!(f.cwd[1],source::PM);
        for path in [b"/".as_slice(),b"/home/",b"/home/work",b".",b"/pkg"]{
            assert_eq!(restore(&mut f,next,path),-13);assert_eq!(f.cwd[1],source::PM);
        }
        f.cwd[1]=0; // Model the same existing ROOT selector, without admitting another directory.
        assert_eq!(restore(&mut f,next,b"/"),0);assert_eq!(f.cwd[1],0);
        assert_eq!(restore(&mut f,next,b"/home"),-13);assert_eq!(f.cwd[1],0);
    }

    #[cfg(native_rescue_backup)]
    #[test]
    fn nested_file_requests_are_unavailable_to_shell_and_copied_shell_redirection(){
        let(mut f,root,child)=fixture();
        fn denied(f:&mut Files<Wire>,b:Binding,path:&[u8]){
            let i=f.view(b).unwrap();let mut raw=[0;64];raw[..8].copy_from_slice(MAGIC);
            for(at,v)in[(1,16),(2,b.map_generation),(3,f.sequence[i]),(4,16),(5,path.len() as u64),(6,14|(0o600<<16))]{put(&mut raw,at,v);}
            let mut work=[0;4096];work[..path.len()].copy_from_slice(path);
            let(reply,n)=f.prepare(b,&raw,&mut work).unwrap();assert_eq!((word(&reply,1) as i64,n),(-13,0));f.delivered(b).unwrap();
        }
        for path in [b"/home/dir/file".as_slice(),b"dir/file",b"./dir/file"]{denied(&mut f,root,path);}
        f.inherit(root,child).unwrap();denied(&mut f,child,b"dir/file");
        let raw=tr_arguments();let exec=f.validate_rescue_exec(child,b"/bin/tr",&raw,None).unwrap();let next=f.exec_committed(child,3,exec).unwrap();denied(&mut f,next,b"/home/dir/file");
    }

    #[test]
    fn storage_rescue_rejects_package_and_pseudo_paths_before_engine_access() {
        let (mut f, _, _) = fixture();
        for path in [b"/pkg".as_slice(), b"/pkg/bytecount", b"/dev/pkg/import", b"/dev/pkg/list",
            b"/dev/.zshrc", b"/home/.terminfo", b"/home/../pkg", b"../pkg", b"/missing"] {
            assert_eq!(f.descriptions.source.resolve(1, path), Err(-13));
        }
        for path in [b"/".as_slice(), b".", b"/home", b"/home/"] {
            assert!(f.descriptions.source.resolve(1, path).is_ok());
        }
    }
}

#[cfg(all(test, native_rescue_paths))]
mod rescue_paths_tests {
    use super::*;
    #[test]
    fn five_path_grants_allow_only_exact_operations_and_flags() {
        for grant in [1u8, 2] {
            assert!(rescue_path_request(grant, 10, 0, 0, b"/home/active"));
            assert!(!rescue_path_request(grant, 10, 0, 0, b"/home/backup"));
        }
        assert!(rescue_path_request(1, 1, 0, 0, b"/home/active"));
        assert!(!rescue_path_request(2, 1, 0, 0, b"/home/active"));
        assert!(rescue_path_request(3, 16, 16, 1, b"/home/backup"));
        for flags in [2u64, 6, 14, 18, 22, 30, 78] {
            let mode = if flags & 4 != 0 { 0o600 << 16 } else { 0 };
            assert!(rescue_path_request(3, 16, 16, flags | mode, b"/home/active"));
        }
        for flags in [0u64, 1, 3, 8, 10, 34, 128, 255, 6 | (0o1000 << 16)] {
            assert!(!rescue_path_request(3, 16, 16, flags, b"/home/active"));
        }
        assert!(rescue_path_request(4, 26, 16, 16 << 8 | 12, b"/home/active/home/moved"));
        assert!(rescue_path_request(5, 20, 16, 0, b"/home/moved"));
        for grant in 0..=5 {
            for path in [b"active".as_slice(), b"/home//active", b"/home/../active", b"/home/other",
                b"/pkg/active", b"/home/active\0", b"/home/active/child", b"/home"] {
                for op in [1, 8, 10, 16, 20, 21, 22, 26] {
                    assert!(!rescue_path_request(grant, op, 16, 0, path));
                }
            }
        }
        for grant in 1..=5 {
            assert!(!rescue_path_request(grant, 19, 16, 0o700, b"/home/active"));
            assert!(!rescue_path_request(grant, 25, 16, 0o644, b"/home/active"));
            assert!(!rescue_path_request(grant, 16, 0, 1, b"/home/active"));
        }
        assert!(!rescue_path_request(4, 26, 16, 16 << 8 | 11, b"/home/active/home/moved"));
        assert!(!rescue_path_request(4, 26, 16, 16 << 8 | 11, b"/home/moved/home/active"));
        assert!(!rescue_path_request(5, 20, 16, 1, b"/home/moved"));
        assert!(!rescue_path_request(3, 20, 16, 0, b"/home/active"));
    }
}

#[cfg(all(test, native_rescue_names))]
mod rescue_names_tests {
    use super::*;
    fn args(values: &[&[u8]]) -> [u8; ARG_BYTES] {
        let mut raw = [0; ARG_BYTES]; raw[0] = values.len() as u8; raw[6] = 1;
        let mut used = 0;
        for (i, value) in values.iter().enumerate() {
            raw[16+i*2..18+i*2].copy_from_slice(&(used as u16).to_le_bytes());
            raw[128+used..128+used+value.len()].copy_from_slice(value); used += value.len()+1;
        }
        raw[4..6].copy_from_slice(&(used as u16).to_le_bytes()); raw
    }
    #[test]
    fn names_are_bounded_canonical_ascii_and_operands_remain_distinct() {
        for name in [b"/home/a".as_slice(), b"/home/_", b"/home/Ab_9.z-", b"/home/1234567890123456"] {
            assert!(rescue_leaf(name).is_some());
            assert!(rescue_exec(b"/bin/cat", &args(&[b"cat", name]), 0).is_ok());
        }
        for name in [b"/home/".as_slice(), b"a", b"/pkg/a", b"/home/.a", b"/home/-a", b"/home/a..b",
            b"/home/a/b", b"/home//a", b"/home/a/", b"/home/a b", b"/home/a\0", b"/home/a\xff", b"/home/12345678901234567"] {
            assert!(rescue_leaf(name).is_none());
            if cfg!(native_rescue_backup) && name==b"/home/a/b" { assert!(rescue_exec(b"/bin/cat", &args(&[b"cat",name]),0).is_ok()); }
            else { assert!(rescue_exec(b"/bin/cat", &args(&[b"cat", name]), 0).is_err()); }
        }
        for command in [b"cat".as_slice(), b"ls", b"rm", b"cp", b"mv"] {
            let mut path = [0; 8]; path[..5].copy_from_slice(b"/bin/"); path[5..5+command.len()].copy_from_slice(command);
            let path = &path[..5+command.len()];
            if matches!(command, b"cp" | b"mv") {
                assert!(rescue_exec(&path, &args(&[command, b"/home/source", b"/home/dest"]), 0).is_ok());
                assert!(rescue_exec(&path, &args(&[command, b"/home/source", b"/home/source"]), 0).is_err());
            }
        }
    }
    #[test]
    fn argument_bound_names_are_copied_and_exclusive_before_file_requests() {
        let mut raw = args(&[b"cp", b"/home/source", b"/home/dest"]);
        let parsed = Arguments::parse(&raw).unwrap();
        let names = RescueNames::parse(&parsed).unwrap();
        raw[128..].fill(0); // Later workspace reuse cannot substitute operands.
        assert!(rescue_name_request(&names, 3, 16, 16, 1, b"/home/source"));
        assert!(rescue_name_request(&names, 3, 16, 16, 14 | (0o600 << 16), b"/home/dest"));
        for flags in [2u64, 6, 18, 22, 30, 34, 3, 142] {
            assert!(!rescue_name_request(&names, 3, 16, 16, flags, b"/home/dest"));
        }
        for path in [b"/home/other".as_slice(), b"/home/source2", b"dest", b"/home/dest/child"] {
            assert!(!rescue_name_request(&names, 3, 10, 0, 0, path));
        }
        assert!(!rescue_name_request(&names, 3, 20, 16, 0, b"/home/source"));
        let mv = args(&[b"mv", b"/home/source", b"/home/dest"]);
        let moved = RescueNames::parse(&Arguments::parse(&mv).unwrap()).unwrap();
        assert!(rescue_name_request(&moved, 4, 26, 16, 16 << 8 | 12, b"/home/source/home/dest"));
        assert!(!rescue_name_request(&moved, 4, 26, 16, 16 << 8 | 10, b"/home/dest/home/source"));
        assert!(!rescue_name_request(&RescueNames::EMPTY, 0, 10, 0, 0, b"/home/source"));
    }
}

#[cfg(all(test, native_rescue_inspect))]
mod rescue_inspect_tests {
    use super::*;
    pub(super) fn args(values: &[&[u8]]) -> [u8; ARG_BYTES] {
        let mut raw = [0; ARG_BYTES]; raw[0] = values.len() as u8; raw[6] = 1;
        let mut used = 0;
        for (i, value) in values.iter().enumerate() {
            raw[16+i*2..18+i*2].copy_from_slice(&(used as u16).to_le_bytes());
            raw[128+used..128+used+value.len()].copy_from_slice(value); used += value.len()+1;
        }
        raw[4..6].copy_from_slice(&(used as u16).to_le_bytes()); raw
    }
    #[test]
    fn inspection_forms_have_exact_options_grammar_and_old_forms() {
        let cases: &[(&[u8], &[&[u8]])] = &[
            (b"/bin/grep", &[b"grep", b"-F", b"Aether", b"/home/Ab_9.z-"]),
            (b"/bin/sed", &[b"sed", b"s/old/new/g", b"/home/source"]),
            (b"/bin/tail", &[b"tail", b"-n", b"2", b"/home/source"]),
            (b"/bin/sha256sum", &[b"sha256sum", b"/home/source"]),
            (b"/bin/cmp", &[b"cmp", b"/home/source", b"/home/other"]),
        ];
        for (path, values) in cases {
            let raw = args(values);
            assert_eq!(rescue_exec(path, &raw, 0), Ok(Exec::Tool { address: 0x9c0000, length: 1 }));
            for suffix in [b"/missing".as_slice(), b"/home/a..b", b"/home/sub/file", b"/home/.dot", b"/home/12345678901234567"] {
                let mut bad = values.to_vec(); *bad.last_mut().unwrap() = suffix;
                if cfg!(native_rescue_backup) && suffix==b"/home/sub/file" && matches!(*path,b"/bin/sha256sum"|b"/bin/cmp") { assert!(rescue_exec(path,&args(&bad),0).is_ok()); }
                else { assert!(rescue_exec(path, &args(&bad), 0).is_err()); }
            }
            let mut extra = values.to_vec(); extra.push(b"extra");
            assert!(rescue_exec(path, &args(&extra), 0).is_err());
            assert!(rescue_exec(path, &raw, 1).is_err());
            let mut env = raw; env[2] = 1;
            assert!(rescue_exec(path, &env, 0).is_err());
        }
        for (path, values) in [
            (b"/bin/grep".as_slice(), &[b"grep".as_slice(), b"-E", b"Aether", b"/home/source"][..]),
            (b"/bin/sed", &[b"sed".as_slice(), b"s/other/new/g", b"/home/source"][..]),
            (b"/bin/tail", &[b"tail".as_slice(), b"-n", b"3", b"/home/source"][..]),
            (b"/bin/cmp", &[b"cmp".as_slice(), b"/home/source", b"/home/source"][..]),
        ] { assert!(rescue_exec(path, &args(values), 0).is_err()); }
        for values in [
            &[b"grep".as_slice(), b"-F", b"Aether"][..], &[b"sed".as_slice(), b"s/old/new/g"][..],
            &[b"tail".as_slice(), b"-n", b"2"][..], &[b"sha256sum".as_slice()][..],
            &[b"cmp".as_slice(), b"/missing", b"/absent"][..],
        ] {
            assert!(RescueNames::parse(&Arguments::parse(&args(values)).unwrap()).unwrap().lengths == [0, 0]);
        }
    }
    #[test]
    fn inspector_grants_cannot_open_other_operands_or_mutate_names() {
        for (grant, values) in [
            (6, &[b"grep".as_slice(), b"-F", b"Aether", b"/home/source"][..]),
            (7, &[b"sed".as_slice(), b"s/old/new/g", b"/home/source"][..]),
            (8, &[b"tail".as_slice(), b"-n", b"2", b"/home/source"][..]),
            (9, &[b"sha256sum".as_slice(), b"/home/source"][..]),
            (10, &[b"cmp".as_slice(), b"/home/source", b"/home/other"][..]),
        ] {
            let raw = args(values); let names = RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
            for path in [b"/home/source".as_slice(), b"/home/other"] {
                let allowed = path == b"/home/source" || grant == 10;
                assert_eq!(rescue_name_request(&names, grant, 16, 16, 1, path), allowed);
                assert_eq!(rescue_name_request(&names, grant, 16, 16, 65, path), allowed);
                assert_eq!(rescue_name_request(&names, grant, 10, 0, 0, path), allowed);
                for flags in [2u64, 3, 6, 14, 18, 22, 30, 34, 128] {
                    assert!(!rescue_name_request(&names, grant, 16, 16, flags, path));
                }
                for op in [19, 20, 25, 26] { assert!(!rescue_name_request(&names, grant, op, 16, 0, path)); }
            }
            assert!(!rescue_name_request(&names, grant, 10, 0, 0, b"/home/unrelated"));
            assert!(!rescue_name_request(&names, grant, 16, 0, 1, b"/home/source"));
        }
    }
}

#[cfg(all(test, native_rescue_transform))]
mod rescue_transform_tests {
    use super::*;
    use super::rescue_inspect_tests::args;
    #[test]
    fn four_transformers_have_exact_options_and_a_single_read_only_operand() {
        let cases: &[(&[u8], &[&[u8]], u8)] = &[
            (b"/bin/head", &[b"head", b"-n", b"2", b"/home/source"], 11),
            (b"/bin/wc", &[b"wc", b"-l", b"/home/source"], 12),
            (b"/bin/sort", &[b"sort", b"--parallel=1", b"-S", b"64K", b"/home/source"], 13),
            (b"/bin/awk", &[b"awk", b"{print $1}", b"/home/source"], 14),
        ];
        for (path, values, grant) in cases {
            let raw = args(values);
            assert_eq!(rescue_exec(path, &raw, 0), Ok(Exec::Tool { address: 0x9c0000, length: 1 }));
            let names = RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
            assert_eq!(names.lengths, [6, 0]);
            assert!(rescue_name_request(&names, *grant, 16, 16, 1, b"/home/source"));
            assert!(rescue_name_request(&names, *grant, 16, 16, 65, b"/home/source"));
            assert!(rescue_name_request(&names, *grant, 10, 0, 0, b"/home/source"));
            for other in [b"/home/other".as_slice(), b"source", b"/home/source/child"] {
                assert!(!rescue_name_request(&names, *grant, 10, 0, 0, other));
            }
            for flags in [2u64, 3, 6, 14, 18, 22, 30, 34, 128] {
                assert!(!rescue_name_request(&names, *grant, 16, 16, flags, b"/home/source"));
            }
            for op in [19, 20, 25, 26] { assert!(!rescue_name_request(&names, *grant, op, 16, 0, b"/home/source")); }
            for suffix in [b"/missing".as_slice(), b"/home/a..b", b"/home/.hidden", b"/home/sub/file", b"/home/12345678901234567"] {
                let mut bad = values.to_vec(); *bad.last_mut().unwrap() = suffix;
                assert!(rescue_exec(path, &args(&bad), 0).is_err());
            }
            let mut extra = values.to_vec(); extra.push(b"/home/other");
            assert!(rescue_exec(path, &args(&extra), 0).is_err());
            let mut env = raw; env[2] = 1;
            assert!(rescue_exec(path, &env, 0).is_err());
        }
    }
    #[test]
    fn altered_options_and_tr_filename_are_rejected_without_changing_prior_forms() {
        for (path, values) in [
            (b"/bin/head".as_slice(), &[b"head".as_slice(), b"-n", b"3", b"/home/source"][..]),
            (b"/bin/wc", &[b"wc".as_slice(), b"-c", b"/home/source"][..]),
            (b"/bin/sort", &[b"sort".as_slice(), b"--parallel=2", b"-S", b"64K", b"/home/source"][..]),
            (b"/bin/sort", &[b"sort".as_slice(), b"--parallel=1", b"-S", b"128K", b"/home/source"][..]),
            (b"/bin/awk", &[b"awk".as_slice(), b"{print $2}", b"/home/source"][..]),
            (b"/bin/tr", &[b"tr".as_slice(), b"-d", b"[:space:]", b"/home/source"][..]),
        ] { assert!(rescue_exec(path, &args(values), 0).is_err()); }
        for (path, values) in [
            (b"/bin/head".as_slice(), &[b"head".as_slice(), b"/missing"][..]),
            (b"/bin/wc", &[b"wc".as_slice(), b"/missing"][..]),
            (b"/bin/sort", &[b"sort".as_slice(), b"--parallel=1", b"-S", b"64K"][..]),
            (b"/bin/awk", &[b"awk".as_slice(), b"{print $1}"][..]),
            (b"/bin/tr", &[b"tr".as_slice(), b"-d", b"[:space:]"][..]),
        ] {
            let raw = args(values); assert!(rescue_exec(path, &raw, 0).is_ok());
            assert_eq!(RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap().lengths, [0, 0]);
        }
    }
}

#[cfg(all(test,native_rescue_dirs))]
mod rescue_dirs_tests {
    use super::*;
    use super::rescue_inspect_tests::args;
    #[test]
    fn exact_directory_forms_keep_flat_names_and_selected_modes(){
        let cases:&[(&[u8],&[&[u8]],u8)]=&[
            (b"/bin/mkdir",&[b"mkdir",b"/home/dir"],15),(b"/bin/rmdir",&[b"rmdir",b"/home/dir"],16),
            (b"/bin/ls",&[b"ls",b"-d",b"/home/dir"],17),
            (b"/bin/find",&[b"find",b"/home/dir",b"-maxdepth",b"0",b"-type",b"d",b"-perm",b"0700"],18),
            (b"/bin/find",&[b"find",b"/home/dir",b"-maxdepth",b"0",b"-type",b"d",b"-perm",b"0755"],18),
            (b"/bin/chmod",&[b"chmod",b"700",b"/home/dir"],19),(b"/bin/chmod",&[b"chmod",b"755",b"/home/dir"],20),
        ];
        for(path,values,grant)in cases{let raw=args(values);assert!(rescue_exec(path,&raw,0).is_ok());let names=RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
            assert!(rescue_name_request(&names,*grant,10,0,0,b"/home/dir"));assert!(!rescue_name_request(&names,*grant,10,0,0,b"/home/other"));
            assert!(!rescue_name_request(&names,*grant,16,16,1,b"/home/dir"));
        }
        for(path,values)in[
            (b"/bin/chmod".as_slice(),&[b"chmod".as_slice(),b"777",b"/home/dir"][..]),
            (b"/bin/find",&[b"find".as_slice(),b"/home/dir",b"-maxdepth",b"1",b"-type",b"d",b"-perm",b"0700"][..]),
            (b"/bin/mkdir",&[b"mkdir".as_slice(),b"/home/dir/sub"][..]),
            (b"/bin/ls",&[b"ls".as_slice(),b"-R",b"/home/dir"][..]),
        ]{assert!(rescue_exec(path,&args(values),0).is_err());}
        assert!(rescue_path_request(15,19,16,0o700,b"/home/dir")==false);
        assert!(request_shape(25,16,9,0o700).is_ok());assert!(request_shape(25,16,9,0o777).is_err());
        let raw=args(&[b"chmod",b"700",b"/home/dir"]);let names=RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
        assert!(rescue_name_request(&names,19,25,16,0o700,b"/home/dir"));assert!(!rescue_name_request(&names,19,25,16,0o755,b"/home/dir"));
        assert!(rescue_name_request(&names,18,13,0,0,b"/"));assert!(!rescue_name_request(&names,18,13,0,0,b"/home/dir"));
    }
}

#[cfg(all(test,native_rescue_backup))]
mod rescue_backup_tests {
    use super::*;
    use super::rescue_inspect_tests::args;
    #[test]
    fn backup_forms_bind_one_flat_and_one_bounded_single_level_operand(){
        for(path,values)in[
            (b"/bin/cp".as_slice(),&[b"cp".as_slice(),b"/home/source",b"/home/dir/file"][..]),
            (b"/bin/cp",&[b"cp".as_slice(),b"/home/dir/file",b"/home/restored"][..]),
            (b"/bin/cmp",&[b"cmp".as_slice(),b"/home/source",b"/home/dir/file"][..]),
            (b"/bin/cmp",&[b"cmp".as_slice(),b"/home/dir/file",b"/home/source"][..]),
            (b"/bin/cat",&[b"cat".as_slice(),b"/home/dir/file"][..]),
            (b"/bin/rm",&[b"rm".as_slice(),b"/home/dir/file"][..]),
            (b"/bin/sha256sum",&[b"sha256sum".as_slice(),b"/home/dir/file"][..]),
        ]{assert!(rescue_exec(path,&args(values),0).is_ok());}
        for path in [b"/home/a/b".as_slice(),b"/home/1234567/12345678"]{assert!(rescue_backup_leaf(path).is_some());}
        for path in [b"/home/a/b/c".as_slice(),b"/home/a//b",b"/home/.a/b",b"/home/a/..b",b"/home/a/",b"/home//b",b"/home/12345678/12345678"]{
            assert!(rescue_backup_leaf(path).is_none());assert!(rescue_exec(b"/bin/cat",&args(&[b"cat",path]),0).is_err());
        }
        for name in [b"cp".as_slice(),b"cmp"]{let mut path=[0;8];path[..5].copy_from_slice(b"/bin/");path[5..5+name.len()].copy_from_slice(name);
            assert!(rescue_exec(&path[..5+name.len()],&args(&[name,b"/home/a/b",b"/home/c/d"]),0).is_err());}
        for(path,values)in[
            (b"/bin/mv".as_slice(),&[b"mv".as_slice(),b"/home/a/b",b"/home/flat"][..]),
            (b"/bin/grep",&[b"grep".as_slice(),b"-F",b"Aether",b"/home/a/b"][..]),
            (b"/bin/mkdir",&[b"mkdir".as_slice(),b"/home/a/b"][..]),
            (b"/bin/chmod",&[b"chmod".as_slice(),b"700",b"/home/a/b"][..]),
        ]{assert!(rescue_exec(path,&args(values),0).is_err());}
    }
    #[test]
    fn backup_names_preserve_exact_rights_and_exclusive_copy(){
        let raw=args(&[b"cp",b"/home/source",b"/home/dir/file"]);let names=RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
        assert!(rescue_name_request(&names,3,16,16,14|(0o600<<16),b"/home/dir/file"));
        assert!(!rescue_name_request(&names,3,16,16,18,b"/home/dir/file"));
        assert!(!rescue_name_request(&names,3,10,0,0,b"/home/dir/other"));
        assert!(!rescue_name_request(&names,3,10,0,0,b"/home/dir"));
        assert!(source::home_name(source::PM,b"/home/dir/file").is_ok());
        assert!(source::home_name(source::PM,b"/home/dir/file/deeper").is_err());
    }
}

#[cfg(all(test, native_rescue_select))]
mod rescue_select_tests {
    use super::*;
    use super::rescue_inspect_tests::args;
    #[test]
    fn selection_is_exact_and_directory_permissions_never_navigate() {
        let raw = args(&[b"ls", b"-1", b"/home/dir"]);
        assert!(rescue_exec(b"/bin/ls", &raw, 0).is_ok());
        let names = RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
        assert!(rescue_name_request(&names, 21, 16, 16, 193, b"/home/dir"));
        assert!(rescue_name_request(&names, 21, 18, 0, 0, b""));
        for flags in [1u64, 2, 3, 14, 129 | 2, 255] {
            assert!(!rescue_name_request(&names, 21, 16, 16, flags, b"/home/dir"));
        }
        for op in [13, 19, 20, 23, 25, 26] { assert!(!rescue_name_request(&names, 21, op, 16, 0, b"/home/dir")); }
        for path in [b"/home/dir/file".as_slice(), b"dir", b"/home/dir/", b"/home/.dir"] {
            assert!(rescue_exec(b"/bin/ls", &args(&[b"ls", b"-1", path]), 0).is_err());
        }
        assert!(rescue_exec(b"/bin/ls", &args(&[b"ls", b"-R", b"/home/dir"]), 0).is_err());
    }
}

#[cfg(all(test, native_rescue_move))]
mod rescue_move_tests {
    use super::*;
    use super::rescue_inspect_tests::args;
    #[test]
    fn nested_moves_bind_both_names_without_fallback_grants() {
        for (from, to) in [
            (b"/home/a/one".as_slice(), b"/home/a/two".as_slice()),
            (b"/home/a/one", b"/home/b/one"),
        ] {
            let raw = args(&[b"mv", from, to]);
            assert!(rescue_exec(b"/bin/mv", &raw, 0).is_ok());
            let names = RescueNames::parse(&Arguments::parse(&raw).unwrap()).unwrap();
            for path in [from, to] {
                assert!(rescue_name_request(&names, 4, 21, 16, 0, path));
                assert!(rescue_name_request(&names, 4, 10, 0, 0, path));
                for op in [1, 16, 19, 20, 25] {
                    assert!(!rescue_name_request(&names, 4, op, 16, 14, path));
                }
            }
            let mut joined = [0; 44];
            joined[..from.len()].copy_from_slice(from);
            joined[from.len()..from.len()+to.len()].copy_from_slice(to);
            assert!(rescue_name_request(&names, 4, 26, 16, 16 << 8 | from.len() as u64, &joined[..from.len()+to.len()]));
        }
        for (from, to) in [
            (b"/home/a/one".as_slice(), b"/home/a/one".as_slice()),
            (b"/home/a/one", b"/home/flat"),
            (b"/home/flat", b"/home/b/one"),
            (b"/home/a/one/deep", b"/home/b/one"),
            (b"/home/a/one", b"/home/b/.hidden"),
        ] {
            assert!(rescue_exec(b"/bin/mv", &args(&[b"mv", from, to]), 0).is_err());
        }
    }
}
