// SPDX-License-Identifier: BSD-2-Clause
//! One serialized shell. Only live open descriptions pin name slots.
use super::*;
#[cfg(all(fs_development_desktop, fs_development_make, not(all(fs_development_cc, native_interactive))))]
compile_error!("desktop file selection requires the base development profile");
#[cfg(all(
    fs_installed_identity,
    any(
        fs_candidate_wc,
        fs_installed_root,
        fs_development_terminal,
        all(fs_development_cc, target_os = "none"),
        fs_development_desktop,
        fs_development_disk,
        all(fs_development_make, not(fs_development_cc)),
    )
))]
compile_error!("installed identity requires base development or the development-cc host fixture");
#[path = "../../../pkg-mgr/development.rs"]
mod package;
pub use package::{Caches, Package, Payload};
#[cfg(fs_development_cc)]
#[path = "../../../pkg-mgr/development_name.rs"]
mod local;
#[cfg(fs_development_cc)]
pub(super) use local::local_name;
pub const PM: u8 = 1; // initial /home cwd
const ROOT: u8 = 0;
const PKG: u8 = 2;
const TERM: u8 = 3;
const RC: u8 = 4;
const IMPORT: u8 = 5;
const LIST: u8 = 6;
const VERIFY: u8 = 7;
const COMMAND: u8 = 8;
const TERM_DIR: u8 = 9;
pub(super) const WC_IMPORT: u8 = 10;
const WC_LIST: u8 = 11;
const WC_VERIFY: u8 = 12;
const WC_COMMAND: u8 = 13;
const ALL_LIST: u8 = 14;
pub(super) const TOOLS_IMPORT: u8 = 15;
const TOOLS_LIST: u8 = 16;
const TOOLS_VERIFY: u8 = 17;
const GREP_COMMAND: u8 = 18;
const CUT_COMMAND: u8 = 19;
#[cfg(fs_development_make)]
pub(super) const MAKE_IMPORT: u8 = 20;
#[cfg(fs_development_make)]
const MAKE_LIST: u8 = 21;
#[cfg(fs_development_make)]
const MAKE_VERIFY: u8 = 22;
#[cfg(fs_development_make)]
const MAKE_COMMAND: u8 = 23;
#[cfg(fs_development_cc)]
const CC_COMMAND: u8 = 24;
#[cfg(fs_development_cc)]
const RUN_COMMAND: u8 = 25;
#[cfg(fs_development_cc)]
const LOCAL_INSTALL: u8 = 26;
#[cfg(fs_development_cc)]
const LOCAL_VERIFY: u8 = 27;
#[cfg(fs_development_cc)]
const PUFF_OFFSETS: [usize; 4] = [0, 37891, 39306, 44300];
#[cfg(fs_development_cc)]
const LOCAL_WITHDRAW: u8 = 28;
#[cfg(fs_development_cc)]
const LOCAL_RECOVER: u8 = 29;
#[cfg(fs_development_cc)]
const PUFF: u8 = 30;
#[cfg(fs_development_cc)]
const ZLIB: u8 = PUFF + 3;
const PROJECT: u8 = if cfg!(fs_development_cc) { 46 } else { 28 };
const PROJECTS: usize = if cfg!(fs_development_cc) { 16 } else { 0 };
const BASE: u8 = if cfg!(all(fs_development_desktop, fs_development_cc)) {
    PROJECT + PROJECTS as u8 + 4
} else if cfg!(fs_development_desktop) {
    24
} else if cfg!(fs_development_cc) {
    PROJECT + PROJECTS as u8
} else if cfg!(fs_development_make) {
    24
} else {
    20
};
#[cfg(fs_development_desktop)]
const DESKTOP_RESULT_OK: u8 = BASE - 4;
#[cfg(fs_development_desktop)]
const DESKTOP_RESULT_INTERRUPT: u8 = BASE - 3;
#[cfg(fs_development_desktop)]
const DESKTOP_RESULT_FAILURE: u8 = BASE - 2;
#[cfg(fs_development_desktop)]
const DESKTOP_RESULT_CLOSED: u8 = BASE - 1;
const LISTING_BYTES: usize = if cfg!(fs_development_cc) {
    512
} else if cfg!(fs_development_make) {
    128
} else {
    46
};
pub(super) fn import_node(node: u8) -> bool {
    matches!(node, WC_IMPORT | TOOLS_IMPORT) || cfg!(fs_development_make) && node == 20
}
fn import_package(node: u8) -> Package {
    match node {
        WC_IMPORT => Package::Wc,
        #[cfg(fs_development_make)]
        MAKE_IMPORT => Package::Make,
        _ => Package::ToyboxDev,
    }
}
const LIMIT: usize = if cfg!(fs_development_cc) { 65536 } else { 4096 };
#[derive(Clone, Copy)]
pub struct Open {
    pub node: u8,
    pub physical: Option<Handle>,
    pub read: bool,
    pub write: bool,
    pub append: bool,
}
#[derive(Clone, Copy)]
struct Leaf {
    name: [u8; 64],
    len: u8,
    size: u64,
    opens: u8,
    #[cfg(native_rescue_dirs)]
    dir_mode: u16,
}
impl Leaf {
    const EMPTY: Self = Self {
        name: [0; 64],
        len: 0,
        size: 0,
        opens: 0,
        #[cfg(native_rescue_dirs)]
        dir_mode: 0,
    };
    fn bytes(&self) -> &[u8] {
        &self.name[..self.len as usize]
    }
    // Keep the comparison out of the scan loops. Hoisting the comparison
    // routine into a register hides the call edge from the Owner stack audit.
    #[inline(never)]
    fn matches(&self, name: &[u8]) -> bool {
        self.bytes() == name
    }
    fn set(&mut self, name: &[u8]) {
        #[cfg(native_rescue_dirs)]
        { self.dir_mode = 0; }
        self.name[..name.len()].copy_from_slice(name);
        self.len = name.len() as u8;
    }
}
#[cfg(fs_installed_identity)]
fn identity_index(node: u8) -> Option<usize> {
    match node {
        VERIFY => Some(0),
        WC_VERIFY => Some(1),
        _ => None,
    }
}
#[cfg(fs_installed_identity)]
#[derive(Clone, Copy)]
struct InstalledIdentity {
    bytes: [u8; 128],
    len: u8,
}
#[cfg(fs_installed_identity)]
impl InstalledIdentity {
    const EMPTY: Self = Self {
        bytes: [0; 128],
        len: 0,
    };
    fn record(&mut self, node: u8, length: usize, digest: [u8; 32]) {
        let prefix = contents(node);
        let mut at = prefix.len() - 1;
        self.bytes[..at].copy_from_slice(&prefix[..at]);
        self.bytes[at..at + 7].copy_from_slice(b" bytes=");
        at += 7;
        let mut decimal = [0; 20];
        let mut start = decimal.len();
        let mut value = length;
        loop {
            start -= 1;
            decimal[start] = b'0' + (value % 10) as u8;
            value /= 10;
            if value == 0 {
                break;
            }
        }
        let digits = &decimal[start..];
        self.bytes[at..at + digits.len()].copy_from_slice(digits);
        at += digits.len();
        self.bytes[at..at + 8].copy_from_slice(b" sha256=");
        at += 8;
        const HEX: &[u8; 16] = b"0123456789abcdef";
        for byte in digest {
            self.bytes[at] = HEX[usize::from(byte >> 4)];
            self.bytes[at + 1] = HEX[usize::from(byte & 15)];
            at += 2;
        }
        self.bytes[at] = b'\n';
        self.len = (at + 1) as u8;
    }
    fn as_bytes(&self) -> &[u8] {
        &self.bytes[..usize::from(self.len)]
    }
}
pub struct Source<T: Channel> {
    pub client: Client<T>,
    pub ready: bool,
    payload: Payload<'static>,
    image: &'static mut [u8],
    workspace: [u8; 4096],
    leaves: [Leaf; 16],
    // Stable cwd and descriptor identities. Project directories cannot be
    // removed or renamed. A name is bound only after a physical lookup.
    projects: [[u8; 64]; PROJECTS],
    listing: [u8; LISTING_BYTES],
    listing_len: usize,
    install_next: Option<(Package, usize)>,
    install_published: bool,
    #[cfg(fs_installed_identity)]
    identities: [InstalledIdentity; 2],
    #[cfg(fs_development_choices)]
    make_verified: Option<u8>,
}
pub(super) fn home_name(dir: u8, path: &[u8]) -> Result<&[u8], i64> {
    let name = if let Some(n) = path.strip_prefix(b"/home/") {
        n
    } else if dir == PM {
        path.strip_prefix(b"./").unwrap_or(path)
    } else {
        return Err(-13);
    };
    if personal_config(name) {
        return Ok(name);
    }
    #[cfg(native_rescue_backup)]
    if project_parts(name).is_some() { return rescue_backup_name(name).then_some(name).ok_or(-13); }
    #[cfg(fs_development_cc)]
    if let Some((parent, child)) = project_parts(name) {
        return (name.len() <= 64 && cc_name(parent, false) && cc_name(child, false))
            .then_some(name).ok_or(-13);
    }
    flat_home(name).then_some(name).ok_or(-13)
}
fn flat_home(name: &[u8]) -> bool {
    (1..=64).contains(&name.len())
        && !matches!(name, b"." | b".." | b".terminfo")
        && !name.contains(&0) && !name.contains(&b'/')
}
fn project_parts(name: &[u8]) -> Option<(&[u8], &[u8])> {
    if personal_config(name) {
        return Some((b"fvwm", b"config"));
    }
    if !cfg!(any(fs_development_cc,native_rescue_backup)) {
        return None;
    }
    let slash = name.iter().position(|&c| c == b'/')?;
    Some((&name[..slash], &name[slash + 1..]))
}
fn personal_config(name: &[u8]) -> bool {
    cfg!(all(fs_visible_roles, any(not(fs_development_cc), native_desktop_personal))) && name == b"fvwm/config"
}
#[cfg(fs_development_cc)]
pub(super) fn cc_path(name: &[u8], source: bool) -> bool {
    match project_parts(name) {
        Some((parent, child)) => name.len() <= 63 && cc_name(parent, false) && cc_name(child, source),
        None => cc_name(name, source),
    }
}
#[cfg(fs_development_cc)]
pub(super) fn cc_name(name: &[u8], source: bool) -> bool {
    (1..=63).contains(&name.len())
        && (name[0].is_ascii_alphanumeric() || name[0] == b'_')
        && name
            .iter()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'_' | b'.' | b'-'))
        && !name.windows(2).any(|bytes| bytes == b"..")
        && (!source
            || name.ends_with(b".c")
            || name.ends_with(b".h")
            || name.ends_with(b".o")
            || name.ends_with(b".a"))
}
#[cfg(fs_development_cc)]
fn build_object(raw: &[u8]) -> bool {
    if !(32..=LIMIT).contains(&raw.len()) || &raw[..8] != b"AETO0001" {
        return false;
    }
    let word = |at| u16::from_le_bytes([raw[at], raw[at + 1]]) as usize;
    let hash = raw[8..28]
        .iter()
        .chain(&raw[32..])
        .fold(2166136261u32, |h, b| {
            (h ^ u32::from(*b)).wrapping_mul(16777619)
        });
    32 + word(8) + word(10) + 16 * (word(14) + word(16)) + word(18) == raw.len()
        && word(10) + word(12) <= LIMIT
        && word(14) <= 1024
        && [20, 22, 24].iter().all(|&at| {
            let align = word(at);
            align != 0 && align <= 16 && align.is_power_of_two()
        })
        && word(26) == 0
        && u32::from_le_bytes(raw[28..32].try_into().unwrap()) == hash
}
#[cfg(fs_development_cc)]
fn build_artifact(name: &[u8], raw: &[u8]) -> bool {
    if name.ends_with(b".o") {
        return build_object(raw);
    }
    if name.ends_with(b".a") {
        if raw.len() > LIMIT || !raw.starts_with(b"!<arch>\n") {
            return false;
        }
        let mut offset = 8;
        let mut count = 0;
        while offset < raw.len() {
            let Some(header) = raw.get(offset..offset + 60) else {
                return false;
            };
            let Some(end) = header[..16].iter().position(|&b| b == b'/') else {
                return false;
            };
            if end > 15
                || !cc_name(&header[..end], true)
                || !header[..end].ends_with(b".o")
                || header[end + 1..16].iter().any(|&b| b != b' ')
                || &header[16..48] != b"0           0     0     100644  "
                || &header[58..] != b"`\n"
            {
                return false;
            }
            let mut size = 0usize;
            let mut digits = 0;
            for &byte in &header[48..58] {
                if byte == b' ' {
                    break;
                }
                if !byte.is_ascii_digit() {
                    return false;
                }
                size = size * 10 + usize::from(byte - b'0');
                digits += 1;
            }
            if digits == 0 || header[48 + digits..58].iter().any(|&b| b != b' ') {
                return false;
            }
            offset += 60;
            let Some(member) = raw.get(offset..offset + size) else {
                return false;
            };
            if !build_object(member) {
                return false;
            }
            offset += size;
            if size & 1 != 0 {
                if raw.get(offset) != Some(&b'\n') {
                    return false;
                }
                offset += 1;
            }
            count += 1;
            if count > 8 {
                return false;
            }
        }
        return count > 0;
    }
    raw.starts_with(b"AETC0003") && package::valid_native_code(raw)
}

fn directory_name(bytes: &[u8; 64]) -> &[u8] {
    &bytes[..bytes.iter().position(|&c| c == 0).unwrap_or(bytes.len())]
}
fn project(node: u8) -> bool {
    (PROJECT..PROJECT + PROJECTS as u8).contains(&node)
}
fn readable_directory(node: u8) -> Result<(), i64> {
    match node {
        _ if project(node) => Ok(()),
        PM => Ok(()),
        ROOT | PKG | TERM_DIR => Err(-13),
        _ => Err(-20),
    }
}

// Client::query_directory has checked framing, uniqueness and EOF. Validate
// the complete directory before emitting even the first short read.
#[cfg(test)]
fn home_entries(snapshot: &[u8], offset: u64, out: &mut [u8]) -> Result<(usize, u64), i64> {
    directory_entries(snapshot, offset, out, false)
}
#[cfg(native_rescue_select)]
fn validate_select_snapshot(raw: &[u8], parent: &[u8]) -> Result<(), i64> {
    // Client already checked record framing, duplicates and EOF.
    if raw.len() < 8 || word(raw, 0) > 4 || parent.contains(&b'/') || !rescue_backup_name(parent) {
        return Err(-13);
    }
    let mut at = 8;
    for _ in 0..word(raw, 0) {
        let header = raw.get(at..at + 4).ok_or(-5)?;
        let n = u16::from_le_bytes([header[0], header[1]]) as usize;
        let name = raw.get(at + 4..at + 4 + n).ok_or(-5)?;
        if header[2] != 8 || parent.len() + 1 + n > 16 { return Err(-13); }
        let mut relative = [0; 16];
        relative[..parent.len()].copy_from_slice(parent);
        relative[parent.len()] = b'/';
        relative[parent.len() + 1..parent.len() + 1 + n].copy_from_slice(name);
        if !rescue_backup_name(&relative[..parent.len() + 1 + n]) { return Err(-13); }
        at += 4 + n;
    }
    Ok(())
}
fn directory_entries(snapshot: &[u8], offset: u64, out: &mut [u8], _home: bool) -> Result<(usize, u64), i64> {
    let mut names = [&[][..]; 2 + 16];
    let mut kinds = [4u8; 2 + 16];
    names[0] = b".";
    names[1] = b"..";
    let mut count = 2;
    let mut entries = &snapshot[8..];
    while !entries.is_empty() {
        let len = u16::from_le_bytes([entries[0], entries[1]]) as usize;
        let name = &entries[4..4 + len];
        let valid = entries[2] == 8 && flat_home(name);
        let valid = valid || cfg!(all(fs_visible_roles, any(not(fs_development_cc), native_desktop_personal)))
            && _home && entries[2] == 4 && name == b"fvwm";
        #[cfg(fs_development_cc)]
        let valid = valid || _home && entries[2] == 4 && cc_name(name, false);
        if !valid {
            return Err(-13);
        }
        names[count] = name;
        kinds[count] = entries[2];
        count += 1;
        entries = &entries[4 + len..];
    }

    let mut used = 0;
    let mut next = offset;
    for (index, name) in names[..count].iter().enumerate().skip(offset as usize) {
        let len = (20 + name.len()).next_multiple_of(8);
        if len > out.len() - used {
            if used == 0 {
                return Err(-22);
            }
            break;
        }
        // Stream-local numbers only. No storage identity or open slot escapes.
        let id = match index {
            0 => PM,
            1 => ROOT,
            _ => BASE + index as u8 - 2,
        };
        next += 1;
        let record = &mut out[used..used + len];
        record.fill(0);
        record[..8].copy_from_slice(&(u64::from(id) + 1).to_le_bytes());
        record[8..16].copy_from_slice(&next.to_le_bytes());
        record[16..18].copy_from_slice(&(len as u16).to_le_bytes());
        record[18] = kinds[index];
        record[19..19 + name.len()].copy_from_slice(name);
        used += len;
    }
    Ok((used, next))
}

fn contents(node: u8) -> &'static [u8] {
    match node {
        TERM => include_bytes!(env!("AETHER_ZSH_TERMINFO")),
        #[cfg(all(not(fs_development_make), not(fs_development_desktop)))]
        RC => include_bytes!("development.zshrc"),
        #[cfg(all(fs_development_desktop, fs_development_cc))]
        RC => concat!(include_str!("development-cc.zshrc"), include_str!("development-desktop.zshrc")).as_bytes(),
        #[cfg(all(fs_development_desktop, not(fs_development_cc)))]
        RC => concat!(include_str!("development.zshrc"), include_str!("development-desktop.zshrc")).as_bytes(),
        #[cfg(fs_development_desktop)]
        DESKTOP_RESULT_OK => b"0\n",
        #[cfg(fs_development_desktop)]
        DESKTOP_RESULT_INTERRUPT => b"130\n",
        #[cfg(fs_development_desktop)]
        DESKTOP_RESULT_FAILURE => b"1\n",
        #[cfg(fs_development_desktop)]
        DESKTOP_RESULT_CLOSED => b"2\n",
        #[cfg(all(fs_development_make, not(fs_development_cc)))]
        RC => include_bytes!("development-make.zshrc"),
        #[cfg(all(fs_development_cc, not(fs_development_desktop)))]
        RC => include_bytes!("development-cc.zshrc"),
        #[cfg(fs_development_cc)]
        LOCAL_INSTALL => b"installed\n",
        #[cfg(fs_development_cc)]
        LOCAL_VERIFY => b"verified\n",
        #[cfg(fs_development_cc)]
        LOCAL_WITHDRAW => b"pending\n",
        #[cfg(fs_development_cc)]
        LOCAL_RECOVER => b"removed\n",
        IMPORT => b"installed bytecount 0.1\n",
        LIST => b"bytecount 0.1\n",
        VERIFY => b"verified bytecount 0.1\n",
        WC_IMPORT => {
            if cfg!(fs_candidate_wc) {
                b"installed wc 0.8.15\n"
            } else {
                b"installed wc 0.8.14\n"
            }
        }
        WC_LIST => {
            if cfg!(fs_candidate_wc) {
                b"wc 0.8.15\n"
            } else {
                b"wc 0.8.14\n"
            }
        }
        WC_VERIFY => {
            if cfg!(fs_candidate_wc) {
                b"verified wc 0.8.15\n"
            } else {
                b"verified wc 0.8.14\n"
            }
        }
        TOOLS_IMPORT => b"installed toybox-dev 0.8.14\n",
        TOOLS_LIST => b"toybox-dev 0.8.14\n",
        TOOLS_VERIFY => b"verified toybox-dev 0.8.14\n",
        #[cfg(fs_development_make)]
        MAKE_IMPORT => b"installed make 4.4.1\n",
        #[cfg(fs_development_make)]
        MAKE_LIST => b"make 4.4.1\n",
        #[cfg(fs_development_make)]
        MAKE_VERIFY => b"verified make 4.4.1\n",
        _ => b"",
    }
}
impl<T: Channel> Source<T> {
    pub unsafe fn initialize(p: *mut Self, payload: Payload<'static>) {
        // SAFETY: unique final allocation. Caller initializes Client before publishing.
        unsafe {
            core::ptr::addr_of_mut!((*p).ready).write(false);
            core::ptr::addr_of_mut!((*p).payload).write(payload);
            core::ptr::addr_of_mut!((*p).image).write(&mut []);
            core::ptr::addr_of_mut!((*p).workspace).write_bytes(0, 1);
            core::ptr::addr_of_mut!((*p).projects).write_bytes(0, 1);
            core::ptr::addr_of_mut!((*p).leaves).write([Leaf::EMPTY; 16]);
            core::ptr::addr_of_mut!((*p).listing).write([0; LISTING_BYTES]);
            core::ptr::addr_of_mut!((*p).listing_len).write(0);
            core::ptr::addr_of_mut!((*p).install_next).write(None);
            core::ptr::addr_of_mut!((*p).install_published).write(false);
            #[cfg(fs_installed_identity)]
            core::ptr::addr_of_mut!((*p).identities).write([InstalledIdentity::EMPTY; 2]);
            #[cfg(fs_development_choices)]
            core::ptr::addr_of_mut!((*p).make_verified).write(None);
        }
    }
    pub fn cold(&mut self, _: &mut [u8; 4096], c: Caches<'static>) -> Result<(), Error> {
        if self.ready || c.0.len() != self.payload.cache_len() {
            return Err(Error::Invalid);
        }
        self.image = c.0;
        self.image.fill(0);
        self.ready = true;
        Ok(())
    }
    pub fn is_directory(&self, node: u8) -> bool {
        #[cfg(native_rescue_dirs)]
        if node >= BASE { return self.leaves[(node - BASE) as usize].dir_mode != 0; }
        node <= PKG || node == TERM_DIR || project(node)
    }
    pub fn getdents(&mut self, dir: u8, offset: u64, out: &mut [u8]) -> Result<(usize, u64), i64> {
        readable_directory(dir)?;
        let home = self.client.home().map_err(error)?;
        let handle = if dir == PM {
            home
        } else {
            let name = self.projects[usize::from(dir - PROJECT)];
            // A listing requires LOOKUP | READ on the directory itself.
            self.client.lookup(home, directory_name(&name), 3).map_err(error)?.handle
        };
        let size = self.client.query_directory(handle, &mut self.workspace);
        if dir != PM {
            self.client.close(handle).map_err(error)?;
        }
        directory_entries(&self.workspace[..size.map_err(error)?], offset, out, dir == PM)
    }
    #[cfg(native_rescue_select)]
    pub fn getdents_held(&mut self, node: u8, handle: Handle, offset: u64, out: &mut [u8]) -> Result<(usize, u64), i64> {
        if node < BASE || !self.is_directory(node) || self.info(node).opens != 1 { return Err(-13); }
        let mut parent = [0; 16];
        let n = self.leaves[(node - BASE) as usize].len as usize;
        if n > parent.len() { return Err(-13); }
        parent[..n].copy_from_slice(&self.leaves[(node - BASE) as usize].name[..n]);
        let size = self.directory_metadata(handle).and_then(|raw| {
            (word(&raw, 1) == 0o40700).then_some(word(&raw, 0)).ok_or(-13)
        })?;
        let count = self.client.query_directory(handle, &mut self.workspace).map_err(error)?;
        // The engine validates actual child metadata before this complete snapshot.
        validate_select_snapshot(&self.workspace[..count], &parent[..n])?;
        if size != word(&self.workspace, 0) + 2 { return Err(-5); }
        directory_entries(&self.workspace[..count], offset, out, false)
    }
    pub fn path(&self, node: u8, out: &mut [u8]) -> Result<usize, i64> {
        if project(node) {
            let name = directory_name(&self.projects[usize::from(node - PROJECT)]);
            out[..6].copy_from_slice(b"/home/");
            out[6..6 + name.len()].copy_from_slice(name);
            out[6 + name.len()] = 0;
            return Ok(7 + name.len());
        }
        let path: &[u8] = match node {
            ROOT => b"/\0",
            PM => b"/home\0",
            PKG => b"/pkg\0",
            TERM_DIR => b"/home/.terminfo\0",
            _ => return Err(-20),
        };
        out[..path.len()].copy_from_slice(path);
        Ok(path.len())
    }
    fn scoped_name<'a>(&self, dir: u8, path: &'a [u8], buf: &'a mut [u8; 64]) -> Result<&'a [u8], i64> {
        if !project(dir) || path.starts_with(b"/") {
            return home_name(dir, path);
        }
        let parent = directory_name(&self.projects[usize::from(dir - PROJECT)]);
        let child = path.strip_prefix(b"./").unwrap_or(path);
        let n = parent.len() + 1 + child.len();
        if !flat_home(child) || n > buf.len() {
            return Err(-13);
        }
        buf[..parent.len()].copy_from_slice(parent);
        buf[parent.len()] = b'/';
        buf[parent.len() + 1..n].copy_from_slice(child);
        home_name(PM, &buf[..n])
    }

    // Walk only from held home. Acquire and close the parent within the
    // operation, including when a child lookup or mutation fails.
    fn in_parent<R>(&mut self, name: &[u8], create: bool, f: impl FnOnce(&mut Client<T>, Handle, &[u8]) -> Result<R, Error>) -> Result<R, Error> {
        let home = self.client.home()?;
        let Some((parent, child)) = project_parts(name) else {
            return f(&mut self.client, home, name);
        };
        // Provision only this leaf's parent on an explicit user create.
        let entry = match self.client.lookup(home, parent, 31) {
            Err(Error::Remote(-2)) if create && personal_config(name) => {
                self.client.namespace(home, NamespaceMutation::MakeDirectory(parent))
                    .map_err(|failure| failure.error)?;
                self.client.lookup(home, parent, 31)?
            }
            other => other?,
        };
        let result = if entry.kind == Kind::Directory {
            #[cfg(native_rescue_backup)]
            let valid = self.directory_metadata(entry.handle).and_then(|raw| {
                (word(&raw,1)==0o40700).then_some(()).ok_or(-13)
            }).map_err(Error::Remote);
            #[cfg(not(native_rescue_backup))]
            let valid: Result<(),Error> = Ok(());
            valid.and_then(|_| f(&mut self.client,entry.handle,child))
        } else {
            Err(Error::Remote(-20))
        };
        if self.client.cleanup().is_none() { self.client.close(entry.handle).and(result) } else { result }
    }
    fn lookup_home(&mut self, name: &[u8], rights: u8) -> Result<filesystem_client::Entry, Error> {
        self.in_parent(name, false, |client, parent, child| client.lookup(parent, child, rights))
    }
    fn mutate_home(&mut self, name: &[u8], create: bool) -> Result<(), i64> {
        self.in_parent(name, create, |client, parent, child| {
            #[cfg(native_rescue_select)]
            if create && project_parts(name).is_some() {
                let (raw,_,_)=client.import_metadata(parent)?;
                if word(&raw,0)>=6 { return Err(Error::Remote(-28)); }
            }
            let op = if create { NamespaceMutation::Create(child) } else { NamespaceMutation::Remove(child) };
            client.namespace(parent, op).map(|_| ()).map_err(|failure| failure.error)
        }).map_err(error)
    }
    #[cfg(any(fs_development_cc, native_rescue_dirs))]
    pub fn mkdir(&mut self, dir: u8, path: &[u8]) -> Result<(), i64> {
        let name = home_name(dir, path)?;
        #[cfg(fs_development_cc)]
        if !cc_name(name, false) { return Err(-13); }
        #[cfg(native_rescue_dirs)]
        if rescue_leaf(path).is_none() { return Err(-13); }
        let home = self.client.home().map_err(error)?;
        match self.client.lookup(home, name, 18) {
            Ok(entry) => {
                self.client.close(entry.handle).map_err(error)?;
                return Err(-17);
            }
            Err(Error::Remote(-2)) => (),
            Err(e) => return Err(error(e)),
        }
        self.client.namespace(home, NamespaceMutation::MakeDirectory(name))
            .map(|_| ()).map_err(|failure| error(failure.error))
    }
    #[cfg(fs_development_cc)]
    fn bind_directory(&mut self, name: &[u8]) -> Result<u8, i64> {
        if !cc_name(name, false) {
            return Err(-13);
        }
        let i = self.projects.iter().position(|p| directory_name(p) == name)
            .or_else(|| self.projects.iter().position(|p| p[0] == 0)).ok_or(-28)?;
        self.projects[i][..name.len()].copy_from_slice(name);
        Ok(PROJECT + i as u8)
    }
    fn leaf(&mut self, name: &[u8]) -> Result<u8, i64> {
        let i = self
            .leaves
            .iter()
            .position(|l| l.matches(name))
            .or_else(|| self.leaves.iter().position(|l| l.opens == 0))
            .ok_or(-24)?;
        self.leaves[i].set(name);
        Ok(BASE + i as u8)
    }
    fn info(&mut self, node: u8) -> &mut Leaf {
        &mut self.leaves[(node - BASE) as usize]
    }
    fn file_bytes(&self, node: u8) -> &[u8] {
        #[cfg(fs_installed_identity)]
        if let Some(index) = identity_index(node) {
            return self.identities[index].as_bytes();
        }
        #[cfg(fs_development_choices)]
        if node == MAKE_VERIFY {
            return self.make_verification();
        }
        // Virtual source files are slices of the verified, immutable
        // reference. They never have physical home handles or executable roles.
        #[cfg(fs_development_cc)]
        if (PUFF..PUFF + 3).contains(&node) {
            let i = usize::from(node - PUFF);
            return &self.payload.puff_sources[PUFF_OFFSETS[i]..PUFF_OFFSETS[i + 1]];
        }
        #[cfg(fs_development_cc)]
        if (ZLIB..PROJECT).contains(&node) {
            let i = usize::from(node - ZLIB);
            return &self.payload.zlib_sources[package::ZLIB_SOURCE_OFFSETS[i]..package::ZLIB_SOURCE_OFFSETS[i + 1]];
        }
        contents(node)
    }
    pub fn resolve(&mut self, dir: u8, path: &[u8]) -> Result<u8, i64> {
        #[cfg(native_rescue_storage)]
        if !matches!(dir, ROOT | PM)
            || (!matches!(path, b"/" | b"." | b"/home" | b"/home/") && home_name(dir, path).is_err()) {
            return Err(-13);
        }
        #[cfg(fs_development_cc)]
        if !self.payload.zlib_sources.is_empty() {
            // Keep the comparison a direct call. Hoisting memcmp into a
            // register would hide the call edge from the Owner stack check.
            #[inline(never)]
            fn matches_source(name: &[u8], path: &[u8]) -> bool {
                name == path
            }
            if let Some(i) = package::ZLIB_SOURCE_PATHS.iter().position(|name| matches_source(name, path)) {
                return Ok(ZLIB + i as u8);
            }
        }
        match path {
            #[cfg(fs_development_cc)]
            b"/src/puff.c" if !self.payload.puff_sources.is_empty() => Ok(PUFF),
            #[cfg(fs_development_cc)]
            b"/src/puff.h" if !self.payload.puff_sources.is_empty() => Ok(PUFF + 1),
            #[cfg(fs_development_cc)]
            b"/src/pufftest.c" if !self.payload.puff_sources.is_empty() => Ok(PUFF + 2),
            b"/" => Ok(ROOT),
            b"." => Ok(dir),
            b".." if project(dir) => Ok(PM),
            b"/home" | b"/home/" => Ok(PM),
            b"/pkg" => Ok(PKG),
            b"/home/.terminfo" => Ok(TERM_DIR),
            b"/home/.terminfo/v/vt100" | b"/home/.terminfo/76/vt100" => Ok(TERM),
            b"/dev/.zshrc" => Ok(RC),
            #[cfg(fs_development_desktop)]
            b"/dev/desktop-result/0" => Ok(DESKTOP_RESULT_OK),
            #[cfg(fs_development_desktop)]
            b"/dev/desktop-result/130" => Ok(DESKTOP_RESULT_INTERRUPT),
            #[cfg(fs_development_desktop)]
            b"/dev/desktop-result/1" => Ok(DESKTOP_RESULT_FAILURE),
            #[cfg(fs_development_desktop)]
            b"/dev/desktop-result/2" => Ok(DESKTOP_RESULT_CLOSED),
            #[cfg(fs_development_cc)]
            _ if path.strip_prefix(b"/dev/pkg/install/").is_some_and(local_name) => Ok(LOCAL_INSTALL),
            #[cfg(fs_development_cc)]
            _ if path.strip_prefix(b"/dev/pkg/verify/").is_some_and(local_name) => Ok(LOCAL_VERIFY),
            #[cfg(fs_development_cc)]
            _ if path
                .strip_prefix(b"/dev/pkg/remove/")
                .is_some_and(local_name) =>
            {
                Ok(LOCAL_WITHDRAW)
            }
            #[cfg(fs_development_cc)]
            _ if path
                .strip_prefix(b"/dev/pkg/recover/")
                .is_some_and(local_name) =>
            {
                Ok(LOCAL_RECOVER)
            }
            b"/dev/pkg/import" => Ok(IMPORT),
            b"/dev/pkg/list" => Ok(ALL_LIST),
            b"/dev/pkg/bytecount/list" => Ok(LIST),
            b"/dev/pkg/verify" => Ok(VERIFY),
            b"/dev/pkg/wc/import" => Ok(WC_IMPORT),
            b"/dev/pkg/wc/list" => Ok(WC_LIST),
            b"/dev/pkg/wc/verify" => Ok(WC_VERIFY),
            #[cfg(not(fs_development_cc))]
            b"/dev/pkg/toybox-dev/import" => Ok(TOOLS_IMPORT),
            #[cfg(not(fs_development_cc))]
            b"/dev/pkg/toybox-dev/list" => Ok(TOOLS_LIST),
            #[cfg(not(fs_development_cc))]
            b"/dev/pkg/toybox-dev/verify" => Ok(TOOLS_VERIFY),
            #[cfg(fs_development_make)]
            b"/dev/pkg/make/import" => Ok(MAKE_IMPORT),
            #[cfg(fs_development_make)]
            b"/dev/pkg/make/list" => Ok(MAKE_LIST),
            #[cfg(fs_development_make)]
            b"/dev/pkg/make/verify" => Ok(MAKE_VERIFY),
            #[cfg(fs_development_make)]
            b"/pkg/make" => {
                let root = self.client.root().map_err(error)?;
                let e = self.client.lookup(root, b"make", 18).map_err(error)?;
                self.client.close(e.handle).map_err(error)?;
                if e.kind != Kind::File
                    || e.size != self.payload.installed_len(Package::Make) as u64
                {
                    return Err(-8);
                }
                Ok(MAKE_COMMAND)
            }
            #[cfg(fs_development_cc)]
            b"/bin/cc" => Ok(CC_COMMAND),
            #[cfg(fs_development_cc)]
            b"/bin/run" => Ok(RUN_COMMAND),
            b"/pkg/bytecount" | b"/pkg/wc" | b"/pkg/grep" | b"/pkg/cut" => {
                if cfg!(fs_development_cc) && matches!(path, b"/pkg/grep" | b"/pkg/cut") {
                    return Err(-2);
                }
                let (package, node, name): (_, _, &[u8]) = match path {
                    b"/pkg/bytecount" => (Package::Bytecount, COMMAND, b"bytecount"),
                    b"/pkg/wc" => (Package::Wc, WC_COMMAND, b"wc"),
                    b"/pkg/grep" => (Package::ToyboxDev, GREP_COMMAND, b"toybox-dev"),
                    _ => (Package::ToyboxDev, CUT_COMMAND, b"toybox-dev"),
                };
                let root = self.client.root().map_err(error)?;
                let e = self.client.lookup(root, name, 18).map_err(error)?;
                self.client.close(e.handle).map_err(error)?;
                if e.kind != Kind::File || e.size != self.payload.selected(package).1.len() as u64 {
                    return Err(-8);
                }
                Ok(node)
            }
            _ => {
                if path.starts_with(b"/") && !path.starts_with(b"/home/") {
                    return Err(-2);
                }
                let mut buf = [0; 64];
                let directory = cfg!(fs_development_cc) && path.ends_with(b"/");
                let target = if directory { &path[..path.len() - 1] } else { path };
                let name = self.scoped_name(dir, target, &mut buf)?;
                let e = self.lookup_home(name, 18).map_err(error)?;
                #[cfg(native_rescue_dirs)]
                if e.kind == Kind::Directory {
                    #[cfg(native_rescue_backup)]
                    if project_parts(name).is_some() { self.client.close(e.handle).map_err(error)?; return Err(-20); }
                    let observed = self.directory_metadata(e.handle);
                    if self.client.cleanup().is_none() { self.client.close(e.handle).map_err(error)?; }
                    let observed = observed?;
                    let id = self.leaf(name)?;
                    self.info(id).size = e.size;
                    self.info(id).dir_mode = (word(&observed, 1) & 0o777) as u16;
                    return Ok(id);
                }
                self.client.close(e.handle).map_err(error)?;
                #[cfg(fs_development_cc)]
                if e.kind == Kind::Directory {
                    return self.bind_directory(name);
                }
                if directory {
                    return Err(-20);
                }
                if e.kind != Kind::File || e.size > LIMIT as u64 {
                    return Err(-5);
                }
                let id = self.leaf(name)?;
                self.info(id).size = e.size;
                #[cfg(native_rescue_dirs)]
                { self.info(id).dir_mode = 0; }
                Ok(id)
            }
        }
    }
    #[cfg(any(fs_development_cc, native_rescue_storage))]
    pub fn ordinary_home_input(input: Open) -> bool {
        input.node >= BASE && input.read && !input.write && input.physical.is_some()
    }
    pub fn metadata(&self, node: u8) -> [u8; 112] {
        let mut raw = [0; 112];
        let (mode, size) = match node {
            ROOT | PKG | TERM_DIR => (0o40500, 0),
            PM => (0o40700, 0),
            _ if project(node) => (0o40700, 0),
            COMMAND => (0o100500, self.payload.image.len() as u64),
            WC_COMMAND => (0o100500, self.payload.wc_image.len() as u64),
            GREP_COMMAND | CUT_COMMAND => (0o100500, self.payload.tools_image.len() as u64),
            #[cfg(fs_development_make)]
            MAKE_COMMAND => (0o100500, self.payload.image_len(Package::Make) as u64),
            #[cfg(fs_development_cc)]
            CC_COMMAND => (0o100500, self.payload.tools_image.len() as u64),
            #[cfg(fs_development_cc)]
            RUN_COMMAND => (0o100500, self.payload.runner_image.len() as u64),
            ALL_LIST => (0o100400, self.listing_len as u64),
            #[cfg(native_rescue_dirs)]
            BASE..=u8::MAX if self.leaves[(node - BASE) as usize].dir_mode != 0 => (0o40000 | u64::from(self.leaves[(node - BASE) as usize].dir_mode), self.leaves[(node - BASE) as usize].size),
            BASE..=u8::MAX => (0o100600, self.leaves[(node - BASE) as usize].size),
            _ => (0o100400, self.file_bytes(node).len() as u64),
        };
        for (i, v) in [size, mode, 1, 1000, 1000].into_iter().enumerate() {
            put(&mut raw, i, v);
        }
        raw
    }
    #[cfg(native_rescue_dirs)]
    fn directory_metadata(&mut self, handle: Handle) -> Result<[u8; 112], i64> {
        let (raw, _, _) = self.client.import_metadata(handle).map_err(error)?;
        let size=word(&raw,0);
        let occupied=cfg!(native_rescue_backup) && (3..=if cfg!(native_rescue_select){6}else{3}).contains(&size) && word(&raw,1)==0o40700;
        if (size != 2 && !occupied) || word(&raw, 1) & 0o170000 != 0o40000 || !matches!(word(&raw, 1) & 0o7777, 0o700 | 0o755)
            || word(&raw, 2) == 0 || word(&raw, 3) != 1000 || word(&raw, 4) != 1000
            || word(&raw, 5) & 1 != 0 || [7, 9, 11, 13].into_iter().any(|i| word(&raw, i) >= 1_000_000_000) { return Err(-5); }
        Ok(raw)
    }
    #[cfg(native_rescue_dirs)]
    pub fn chmod_directory(&mut self, dir: u8, path: &[u8], mode: u64) -> Result<(), i64> {
        if rescue_leaf(path).is_none() || !matches!(mode, 0o700 | 0o755) { return Err(-13); }
        let mut buf = [0; 64]; let name = self.scoped_name(dir, path, &mut buf)?;
        let entry = self.lookup_home(name, 20).map_err(error)?;
        let result = if entry.kind != Kind::Directory { Err(-20) } else {
            self.directory_metadata(entry.handle).and_then(|raw| {
                if word(&raw,0)!=2 { return Err(-39); }
                self.client.import_mode(entry.handle, mode as u16).map(|_| ()).map_err(|f| error(f.error))
            })
        };
        if self.client.cleanup().is_none() { self.client.close(entry.handle).map_err(error)?; }
        result?;
        for leaf in &mut self.leaves { if leaf.matches(name) { leaf.dir_mode = mode as u16; } }
        Ok(())
    }
    pub fn raw_metadata(&mut self, node: u8, _held: Option<Handle>) -> Result<[u8; 112], i64> {
        #[cfg(native_rescue_dirs)]
        if node >= BASE && self.is_directory(node) {
            #[cfg(native_rescue_select)]
            if let Some(handle)=_held { return self.directory_metadata(handle).and_then(|raw|(word(&raw,1)==0o40700).then_some(raw).ok_or(-13)); }
            let leaf = self.leaves[(node - BASE) as usize];
            let entry = self.lookup_home(leaf.bytes(), 18).map_err(error)?;
            let result = if entry.kind != Kind::Directory { Err(-20) } else { self.directory_metadata(entry.handle) };
            if self.client.cleanup().is_none() { self.client.close(entry.handle).map_err(error)?; }
            return result;
        }
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        if node >= BASE {
            let leaf = self.leaves[(node - BASE) as usize];
            let (handle, temporary) = match _held {
                Some(handle) => (handle, None),
                None => {
                    let entry = self.lookup_home(leaf.bytes(), 18).map_err(error)?;
                    (entry.handle, Some(entry))
                }
            };
            let observed = self.client.import_metadata(handle);
            // A borrowed description retains its handle. Every transient lease
            // closes even after a known refusal; fatal errors close the channel.
            if temporary.is_some() && self.client.cleanup().is_none() {
                self.client.close(handle).map_err(error)?;
            }
            let (observed, _, _) = observed.map_err(error)?;
            if temporary.is_some_and(|entry| entry.kind != Kind::File || entry.size != leaf.size)
                || word(&observed, 0) != leaf.size
                || word(&observed, 1) & 0o170000 != 0o100000
                || word(&observed, 2) == 0
                || word(&observed, 3) != 1000
                || word(&observed, 4) != 1000
                || word(&observed, 5) & 1 != 0
                || [7, 9, 11, 13]
                    .into_iter()
                    .any(|index| word(&observed, index) >= 1_000_000_000)
            {
                return Err(-5);
            }
            // Preserve the development view's mode and local identity. Only
            // the actual held file's four timestamps replace synthetic fields.
            let mut raw = self.metadata(node);
            raw[48..].copy_from_slice(&observed[48..]);
            return Ok(raw);
        }
        Ok(self.metadata(node))
    }
    #[cfg(fs_development_cc)]
    pub fn compiler_output(&mut self, dir: u8, path: &[u8]) -> Result<(), i64> {
        let name = home_name(dir, path)?;
        let entry = match self.lookup_home(name, 18) {
            Ok(entry) => entry,
            Err(Error::Remote(-2)) => return Ok(()),
            Err(e) => return Err(error(e)),
        };
        let result = (|| {
            if entry.kind != Kind::File || entry.size == 0 || entry.size > LIMIT as u64 {
                return Err(-13);
            }
            if self
                .leaves
                .iter()
                .any(|leaf| leaf.matches(name) && leaf.opens != 0)
            {
                return Err(-16);
            }
            let size = entry.size as usize;
            if self.image.len() < size {
                return Err(-5);
            }
            let mut offset = 0;
            while offset < size {
                let wanted = (size - offset).min(self.workspace.len());
                let count = self
                    .client
                    .read(entry.handle, offset as u64, wanted, &mut self.workspace)
                    .map_err(error)?;
                if count != wanted {
                    return Err(-5);
                }
                self.image[offset..offset + count].copy_from_slice(&self.workspace[..count]);
                offset += count;
            }
            if build_artifact(name, &self.image[..size]) {
                Ok(())
            } else {
                Err(-13)
            }
        })();
        let clear = LIMIT.min(self.image.len());
        self.image[..clear].fill(0);
        self.client.close(entry.handle).map_err(error).and(result)
    }
    pub fn open(&mut self, dir: u8, path: &[u8], flags: u64, mode: u64) -> Result<Open, i64> {
        let read = flags & 1 != 0;
        let write = flags & 2 != 0;
        if !read && !write || flags & 60 != 0 && !write || flags & 8 != 0 && flags & 4 == 0
            || cfg!(fs_development_cc) && (flags & !255 != 0 || mode & !0o777 != 0)
        {
            return Err(-22);
        }
        let mut buf = [0; 64];
        let node = match self.resolve(dir, path) {
            Ok(_) if flags & 12 == 12 => return Err(-17),
            Ok(id) => id,
            Err(-2) if flags & 4 != 0 && flags & 128 == 0 => {
                let name = self.scoped_name(dir, path, &mut buf)?;
                let id = self.leaf(name)?;
                self.mutate_home(name, true)?;
                self.info(id).size = 0;
                id
            }
            Err(e) => return Err(e),
        };
        #[cfg(native_rescue_dirs)]
        if node >= BASE && self.is_directory(node) {
            #[cfg(native_rescue_select)]
            if flags & !64==129 && mode==0 && rescue_leaf(path).is_some() {
                if self.info(node).opens!=0 { return Err(-16); }
                let name=self.scoped_name(dir,path,&mut buf)?;
                let entry=self.lookup_home(name,19).map_err(error)?;
                let valid=if entry.kind!=Kind::Directory { Err(-20) } else {
                    self.directory_metadata(entry.handle).and_then(|raw|(word(&raw,1)==0o40700).then_some(()).ok_or(-13))
                };
                if let Err(error)=valid {
                    if self.client.cleanup().is_none(){self.client.close(entry.handle).map_err(super::error)?;}return Err(error);
                }
                self.info(node).opens+=1;
                return Ok(Open{node,physical:Some(entry.handle),read:true,write:false,append:false});
            }
            return Err(-21);
        }
        if flags & 128 != 0 && !self.is_directory(node) {
            return Err(-20);
        }
        if write && node < BASE {
            return Err(-13);
        }
        let physical = if node >= BASE {
            let name = self.scoped_name(dir, path, &mut buf)?;
            let truncate = flags & 16 != 0 && self.info(node).size != 0;
            if truncate && self.info(node).opens != 0 {
                return Err(-16);
            }
            // Installed images retain the original namespace-only protocol.
            #[cfg(fs_installed_root)]
            if truncate {
                self.mutate_home(name, false)?;
                self.mutate_home(name, true)?;
                self.info(node).size = 0;
            }
            let entry = self
                .lookup_home(name, if write { 22 } else { 18 })
                .map_err(error)?;
            if entry.kind != Kind::File || entry.size != self.info(node).size {
                self.client.close(entry.handle).map_err(error)?;
                return Err(-5);
            }
            #[cfg(not(fs_installed_root))]
            if truncate {
                if let Err(failure) = self.client.truncate_home(entry.handle) {
                    // A sent mutation failure already retired the client. Only
                    // release the lookup locally refused before transmission.
                    if failure.cleanup.is_none() {
                        self.client.close(entry.handle).map_err(error)?;
                    }
                    return Err(error(failure.error));
                }
                self.info(node).size = 0;
            }
            self.info(node).opens += 1;
            Some(entry.handle)
        } else {
            match node {
                #[cfg(fs_development_cc)]
                LOCAL_INSTALL | LOCAL_VERIFY | LOCAL_WITHDRAW | LOCAL_RECOVER => {
                    if flags & !64 != 1 || self.install_next.is_some() {
                        return Err(-13);
                    }
                    let name = path.rsplit(|&b| b == b'/').next().ok_or(-13i64)?;
                    match node {
                        LOCAL_INSTALL => self.install_local(name),
                        LOCAL_WITHDRAW => self.withdraw_local(name),
                        LOCAL_RECOVER => self.recover_local(name),
                        _ => self.verify_local(name),
                    }
                    .map_err(error)?;
                }
                IMPORT => self.install_bytecount().map_err(error)?,
                node if import_node(node) => {
                    if self.install_next.is_some() {
                        return Err(-16);
                    }
                    let package = import_package(node);
                    self.begin_install(package).map_err(error)?;
                    self.install_next = Some((package, 0));
                    self.install_published = false;
                }
                #[cfg(fs_development_make)]
                MAKE_VERIFY | MAKE_LIST => self.verify(Package::Make).map_err(error)?,
                VERIFY | LIST | WC_VERIFY | WC_LIST | TOOLS_VERIFY | TOOLS_LIST => {
                    let package = match node {
                        WC_VERIFY | WC_LIST => Package::Wc,
                        TOOLS_VERIFY | TOOLS_LIST => Package::ToyboxDev,
                        _ => Package::Bytecount,
                    };
                    #[cfg(fs_installed_identity)]
                    if let Some(index) = identity_index(node) {
                        // An older open must not expose success from a failed reread.
                        self.identities[index] = InstalledIdentity::EMPTY;
                        let (length, digest) = self.installed_identity(package).map_err(error)?;
                        self.identities[index].record(node, length, digest);
                    } else {
                        self.verify(package).map_err(error)?;
                    }
                    #[cfg(not(fs_installed_identity))]
                    self.verify(package).map_err(error)?;
                }
                ALL_LIST => {
                    self.listing_len = 0;
                    let entries = [
                        (Package::Bytecount, contents(LIST)),
                        (Package::Wc, contents(WC_LIST)),
                        #[cfg(not(fs_development_cc))]
                        (Package::ToyboxDev, contents(TOOLS_LIST)),
                        #[cfg(fs_development_make)]
                        (Package::Make, contents(MAKE_LIST)),
                    ];
                    // Fund the entire selected listing before producing any line.
                    if entries.iter().map(|(_, entry)| entry.len()).sum::<usize>()
                        > self.listing.len()
                    {
                        return Err(-28);
                    }
                    for (package, entry) in entries {
                        match self.verify(package) {
                            Ok(()) => {
                                let start = self.listing_len;
                                self.listing[start..start + entry.len()].copy_from_slice(entry);
                                self.listing_len += entry.len();
                            }
                            Err(Error::Remote(-2)) => (),
                            Err(e) => return Err(error(e)),
                        }
                    }
                    #[cfg(fs_development_cc)]
                    self.list_local().map_err(error)?;
                }
                #[cfg(fs_development_make)]
                MAKE_COMMAND => return Err(-13),
                #[cfg(fs_development_cc)]
                CC_COMMAND | RUN_COMMAND => return Err(-13),
                COMMAND | WC_COMMAND | GREP_COMMAND | CUT_COMMAND => return Err(-13),
                _ => (),
            }
            None
        };
        Ok(Open {
            node,
            physical,
            read,
            write,
            append: flags & 32 != 0,
        })
    }
    pub fn write(&mut self, h: Open, offset: u64, data: &[u8]) -> Result<u64, i64> {
        if !h.write {
            return Err(-9);
        }
        let handle = h.physical.ok_or(-9)?;
        let size = self.info(h.node).size;
        let maximum = if personal_config(self.info(h.node).bytes()) { 4095 } else { LIMIT };
        let start = if h.append { size } else { offset };
        let end = start
            .checked_add(data.len() as u64)
            .filter(|&n| n <= maximum as u64)
            .ok_or(-27)?;
        if start > size {
            return Err(-22);
        }
        let done = self
            .client
            .write(handle, start, data)
            .map_err(|f| error(f.error))?;
        if done.bytes != data.len() {
            self.client.abort();
            return Err(-5);
        }
        self.info(h.node).size = size.max(end);
        Ok(end)
    }
    pub fn unlink(&mut self, dir: u8, path: &[u8], directory: bool) -> Result<(), i64> {
        #[cfg(not(native_rescue_dirs))]
        if directory { return Err(-13); }
        #[cfg(native_rescue_dirs)]
        {
            let node = self.resolve(dir, path)?;
            if directory != self.is_directory(node) { return Err(if directory { -20 } else { -21 }); }
            if directory {
                #[cfg(native_rescue_backup)]
                if word(&self.raw_metadata(node,None)?,0)!=2 { return Err(-39); }
                if rescue_leaf(path).is_none() { return Err(-13); }
                let mut buf = [0; 64]; let name = self.scoped_name(dir, path, &mut buf)?;
                let home = self.client.home().map_err(error)?;
                self.client.namespace(home, NamespaceMutation::RemoveDirectory(name)).map_err(|f| error(f.error))?;
                self.leaves.iter_mut().filter(|l| l.matches(name)).for_each(|l| *l = Leaf::EMPTY);
                return Ok(());
            }
        }
        let mut buf = [0; 64];
        let name = self.scoped_name(dir, path, &mut buf)?;
        self.mutate_home(name, false)?;
        self.leaves
            .iter_mut()
            .filter(|l| l.matches(name))
            .for_each(|l| *l = Leaf::EMPTY);
        Ok(())
    }
    pub fn rename(&mut self, src: u8, from: &[u8], dst: u8, to: &[u8]) -> Result<(), i64> {
        let mut a = [0; 64];
        let mut b = [0; 64];
        let name = self.scoped_name(src, from, &mut a)?;
        let dest = self.scoped_name(dst, to, &mut b)?;
        #[cfg(native_rescue_backup)]
        if (project_parts(name).is_some() || project_parts(dest).is_some())
            && !(cfg!(native_rescue_move) && project_parts(name).is_some() && project_parts(dest).is_some()) { return Err(-13); }
        if project_parts(name).map(|p| p.0) != project_parts(dest).map(|p| p.0) && !cfg!(native_rescue_move) {
            return Err(-13);
        }
        let node = self.resolve(src, from)?;
        if node < BASE || cfg!(native_rescue_dirs) && self.is_directory(node) { return Err(-13); }
        if name == dest {
            return if cfg!(native_rescue_move) && project_parts(name).is_some() { Err(-13) } else { Ok(()) };
        }
        if self.info(node).opens != 0 {
            return Err(-16);
        }
        #[cfg(native_rescue_move)]
        if project_parts(name).is_some() {
            self.rename_nested(name, dest)?;
            self.info(node).set(dest);
            return Ok(());
        }
        self.in_parent(name, false, |client, parent, child| {
            let to = project_parts(dest).map_or(dest, |p| p.1);
            let e = client.lookup(parent, child, 18)?;
            let result = client.import_rename(parent, child, parent, to, e.handle);
            client.close(e.handle).and(result.map_err(|f| f.error))
        }).map_err(error)?;
        self.info(node).set(dest);
        Ok(())
    }
    #[cfg(native_rescue_move)]
    fn rename_nested(&mut self, name: &[u8], dest: &[u8]) -> Result<(), i64> {
        let (from_parent, from) = project_parts(name).ok_or(-13)?;
        let (to_parent, to) = project_parts(dest).ok_or(-13)?;
        if name == dest || !rescue_backup_name(name) || !rescue_backup_name(dest) { return Err(-13); }
        let home = self.client.home().map_err(error)?;
        let source = self.client.lookup(home, from_parent, 31).map_err(error)?;
        let result = (|| {
            if source.kind != Kind::Directory { return Err(-20); }
            if word(&self.directory_metadata(source.handle)?, 1) != 0o40700 { return Err(-13); }
            let destination = if from_parent == to_parent { source } else {
                self.client.lookup(home, to_parent, 31).map_err(error)?
            };
            let result = (|| {
                if destination.kind != Kind::Directory { return Err(-20); }
                let metadata = self.directory_metadata(destination.handle)?;
                if word(&metadata, 1) != 0o40700 { return Err(-13); }
                if word(&metadata, 0) >= 6 { return Err(-28); }
                let child = self.client.lookup(source.handle, from, 18).map_err(error)?;
                let result = (|| {
                    if child.kind != Kind::File { return Err(-13); }
                    match self.client.lookup(destination.handle, to, 18) {
                        Ok(occupied) => {
                            self.client.close(occupied.handle).map_err(error)?;
                            return Err(-17);
                        }
                        Err(Error::Remote(-2)) => (),
                        Err(failure) => return Err(error(failure)),
                    }
                    self.client.import_rename(source.handle, from, destination.handle, to, child.handle)
                        .map(|_| ()).map_err(|failure| error(failure.error))
                })();
                if self.client.cleanup().is_none() { self.client.close(child.handle).map_err(error)?; }
                result
            })();
            if from_parent != to_parent && self.client.cleanup().is_none() {
                self.client.close(destination.handle).map_err(error)?;
            }
            result
        })();
        if self.client.cleanup().is_none() { self.client.close(source.handle).map_err(error)?; }
        result
    }
    #[cfg(fs_development_make)]
    pub fn clear_image(&mut self) {
        self.image.fill(0);
    }
    pub fn release(&mut self) -> Result<(), Error> {
        self.image.fill(0);
        if self.leaves.iter().any(|l| l.opens != 0) {
            return Err(Error::Protocol);
        }
        self.ready = false;
        Ok(())
    }
}
impl<T: Channel> Store for Source<T> {
    type Handle = Open;
    type Error = Error;
    type Cleanup = [i64; 2];
    fn open_read(&mut self, name: &[u8]) -> Result<Open, Error> {
        self.open(PM, name, 1, 0).map_err(Error::Remote)
    }
    fn read(&mut self, h: Open, off: u64, n: usize, out: &mut [u8; 4096]) -> Result<usize, Error> {
        if !self.ready || !h.read || n > out.len() {
            return Err(Error::Remote(-9));
        }
        if let Some(handle) = h.physical {
            return self.client.read(handle, off, n, out);
        }
        if self.is_directory(h.node) {
            return Err(Error::Remote(-21));
        }
        // Never return the success line until the whole staged package was
        // verified, renamed without replacement, and reread from disk.
        if import_node(h.node) && n > 0 && !self.install_published {
            let package = import_package(h.node);
            self.install_published = self.install_progress(package, off)?;
            if !self.install_published {
                out[0] = contents(h.node)[off as usize];
                return Ok(1);
            }
        }
        let bytes = if h.node == ALL_LIST {
            &self.listing[..self.listing_len]
        } else {
            self.file_bytes(h.node)
        };
        let at = (off as usize).min(bytes.len());
        let len = n.min(bytes.len() - at);
        out[..len].copy_from_slice(&bytes[at..at + len]);
        Ok(len)
    }
    fn size(&mut self, h: Open) -> Result<u64, Error> {
        Ok(word(&self.metadata(h.node), 0))
    }
    fn close(&mut self, h: Open) -> Result<(), Error> {
        if import_node(h.node) {
            self.install_next = None;
        }
        if let Some(handle) = h.physical {
            self.client.close(handle)?;
            let l = self.info(h.node);
            l.opens = l.opens.checked_sub(1).ok_or(Error::Protocol)?;
        }
        Ok(())
    }
    fn failure_is_fatal(&self, _: Error) -> bool {
        self.client.cleanup().is_some()
    }
    fn retire(&mut self) {
        self.image.fill(0);
        self.ready = false;
        self.client.abort();
    }
    fn disconnect(&mut self) -> Result<[i64; 2], Error> {
        self.client.disconnect_checked(|_| Ok(()))
    }
}

#[cfg(test)]
mod development_directory_tests {
    use super::*;

    #[test]
    fn wc_labels_follow_the_image_source_selection() {
        let version = if cfg!(fs_candidate_wc) {
            b"0.8.15"
        } else {
            b"0.8.14"
        };
        for node in [WC_IMPORT, WC_LIST, WC_VERIFY] {
            assert!(
                contents(node)
                    .windows(version.len())
                    .any(|bytes| bytes == version)
            );
        }
        assert_eq!(contents(TOOLS_LIST), b"toybox-dev 0.8.14\n");
    }

    #[test]
    fn only_the_home_directory_can_be_listed() {
        assert_eq!(readable_directory(PM), Ok(()));
        for node in [ROOT, PKG, TERM_DIR] {
            assert_eq!(readable_directory(node), Err(-13));
        }
        for node in [BASE, COMMAND, IMPORT, TERM] {
            assert_eq!(readable_directory(node), Err(-20));
        }
    }

    #[test]
    fn short_reads_resume_at_record_boundaries_and_end_at_eof() {
        let raw = b"\x02\0\0\0\0\0\0\0\x03\0\x08\0a.c\x06\0\x08\0test.c";
        let mut out = [0xff; 96];
        assert_eq!(home_entries(raw, 0, &mut out[..23]), Err(-22));
        assert_eq!(out, [0xff; 96]);
        assert_eq!(home_entries(raw, 0, &mut out), Ok((72, 3)));
        for (i, name) in [b".".as_slice(), b"..", b"a.c"].iter().enumerate() {
            let entry = &out[i * 24..][..24];
            assert_ne!(word(entry, 0), 0);
            assert_eq!(word(entry, 1), i as u64 + 1);
            assert_eq!(&entry[16..19], &[24, 0, if i < 2 { 4 } else { 8 }]);
            assert_eq!(&entry[19..19 + name.len()], *name);
            assert!(entry[19 + name.len()..].iter().all(|b| *b == 0));
        }
        assert_eq!(&out[72..], &[0xff; 24]);
        assert_eq!(home_entries(raw, 3, &mut out[..31]), Err(-22));
        assert_eq!(home_entries(raw, 3, &mut out[..32]), Ok((32, 4)));
        assert_eq!(&out[16..26], b"\x20\0\x08test.c\0");
        assert_eq!(home_entries(raw, 4, &mut out), Ok((0, 4)));
        assert_eq!(home_entries(raw, u64::MAX, &mut out), Ok((0, u64::MAX)));
        assert_eq!(home_entries(&[0; 8], 0, &mut out), Ok((48, 2)));
    }

    #[test]
    fn project_names_and_directory_types_are_profile_scoped() {
        let mut out = [0; 64];
        let dirs = b"\x01\0\0\0\0\0\0\0\x03\0\x04\0src";
        assert_eq!(home_name(PM, b"src/file").is_ok(), cfg!(any(fs_development_cc,native_rescue_backup)));
        assert_eq!(directory_entries(dirs, 2, &mut out, true).is_ok(), cfg!(fs_development_cc));
        if cfg!(fs_development_cc) {
            assert_eq!(out[18], 4);
        }
        assert_eq!(directory_entries(dirs, 2, &mut out, false), Err(-13));
        for path in [b"src//x".as_slice(), b"src/a/b", b"../x", b"src/..", b"src/.", b".terminfo/x", b"/pkg/x"] {
            assert_eq!(home_name(PM, path), Err(-13));
        }
    }

    #[cfg(not(native_rescue_dirs))]
    #[test]
    fn personal_config_is_one_exact_visible_home_path() {
        let selected = cfg!(all(fs_visible_roles, any(not(fs_development_cc), native_desktop_personal)));
        assert_eq!(personal_config(b"fvwm/config"), selected);
        for path in [b"fvwm/config".as_slice(), b"./fvwm/config", b"/home/fvwm/config"] {
            assert_eq!(home_name(PM, path).is_ok(), selected || cfg!(fs_development_cc));
        }
        assert_eq!(home_name(ROOT, b"fvwm/config"), Err(-13));
        for path in [b"fvwm//config".as_slice(), b"fvwm/../config", b"fvwm/config/x", b"fvwm/.", b"fvwm/.."] {
            assert_eq!(home_name(PM, path), Err(-13));
        }
        if !cfg!(fs_development_cc) {
            for path in [b"fvwm/other".as_slice(), b"other/config", b"fvwm/Config"] {
                assert_eq!(home_name(PM, path), Err(-13));
                assert_eq!(project_parts(path), None);
            }
        }
        let raw = b"\x01\0\0\0\0\0\0\0\x04\0\x04\0fvwm";
        let mut out = [0; 64];
        assert_eq!(directory_entries(raw, 2, &mut out, true).is_ok(), selected || cfg!(fs_development_cc));
        assert_eq!(directory_entries(raw, 2, &mut out, false), Err(-13));
    }

    #[test]
    fn reject_ineligible_leaves_before_returning_any_names() {
        let mut out = [0xff; 88];
        for raw in [
            b"\x01\0\0\0\0\0\0\0\x01\0\x04\0d".as_slice(),
            b"\x02\0\0\0\0\0\0\0\x01\0\x08\0a\x09\0\x08\0.terminfo",
        ] {
            assert_eq!(home_entries(raw, 0, &mut out[..24]), Err(-13));
        }
        let mut raw = [b'x'; 12 + 65];
        raw[..12].copy_from_slice(b"\x01\0\0\0\0\0\0\0\x41\0\x08\0");
        assert_eq!(home_entries(&raw, 0, &mut out), Err(-13));
        assert_eq!(out, [0xff; 88]);
        raw[8] = 64;
        assert_eq!(home_entries(&raw[..76], 2, &mut out), Ok((88, 3)));
        assert_eq!(&out[19..83], &[b'x'; 64]);
    }
}

#[cfg(all(test, fs_development_make, not(fs_development_disk)))]
mod development_metadata_tests {
    extern crate std;
    use super::*;
    use filesystem_service::{Message, MAGIC};
    use std::{cell::RefCell, collections::VecDeque, rc::Rc, vec, vec::Vec};

    #[cfg(fs_development_cc)]
    struct Packages {
        // Separate namespace entries survive replacement of the Owner fixture.
        records: [Option<Vec<u8>>; 3],
        held: Vec<(u64, usize)>,
        lookup: bool,
        create: bool,
        writing: Option<(u64, usize, usize, usize)>,
        reads: Vec<(usize, usize)>,
        fail: Option<(u64, i64)>,
        short: bool,
    }
    #[cfg(fs_development_cc)]
    impl Packages {
        fn send(
            &mut self,
            request: &Message,
            replies: &mut VecDeque<Message>,
            next: &mut u64,
        ) -> bool {
            const NAMES: [&[u8]; 3] = [b"wc-candidate", b"wc", b"bytecount"];
            let mut raw = reply();
            if self.lookup || self.create {
                let index = NAMES
                    .iter()
                    .position(|name| request[..name.len()] == **name && request[name.len()] == 0)
                    .expect("unexpected package name");
                if self.create {
                    assert!(self.records[index].is_none());
                    self.records[index] = Some(vec![]);
                    put(&mut raw, 4, 1);
                    put(&mut raw, 6, 2);
                } else if let Some(bytes) = &self.records[index] {
                    raw = entry(*next, 2, bytes.len() as u64);
                    self.held.push((*next, index));
                    *next += 1;
                } else {
                    put(&mut raw, 1, (-2i64) as u64);
                }
                self.lookup = false;
                self.create = false;
            } else if let Some((handle, offset, count, received)) = self.writing.take() {
                let index = self.held.iter().find(|(h, _)| *h == handle).unwrap().1;
                let bytes = self.records[index].as_mut().unwrap();
                assert_eq!(offset + received, bytes.len());
                let n = (count - received).min(64);
                bytes.extend_from_slice(&request[..n]);
                if received + n < count {
                    self.writing = Some((handle, offset, count, received + n));
                    return true;
                }
                put(&mut raw, 4, 1);
                put(&mut raw, 5, count as u64);
                put(&mut raw, 6, 2);
            } else {
                let op = word(request, 1);
                let handle = word(request, 3);
                if op == 1 && handle == 1 {
                    assert!(matches!(word(request, 4), 18 | 22));
                    self.lookup = true;
                    return true;
                }
                if op == 7 && handle == 1 {
                    self.create = true;
                    return true;
                }
                let Some(at) = self.held.iter().position(|(h, _)| *h == handle) else {
                    return false;
                };
                let index = self.held[at].1;
                match op {
                    2 => {
                        let bytes = self.records[index].as_ref().unwrap();
                        let offset = word(request, 4) as usize;
                        self.reads.push((index, offset));
                        if let Some((2, code)) = self.fail {
                            put(&mut raw, 1, code as u64);
                            replies.push_back(raw);
                            return true;
                        }
                        let mut count =
                            (word(request, 5) as usize).min(bytes.len().saturating_sub(offset));
                        if self.short && count != 0 {
                            count -= 1;
                        }
                        put(&mut raw, 5, count as u64);
                        replies.push_back(raw);
                        for chunk in bytes[offset..offset + count].chunks(64) {
                            let mut body = [0; 64];
                            body[..chunk.len()].copy_from_slice(chunk);
                            replies.push_back(body);
                        }
                        return true;
                    }
                    3 => {
                        self.held.remove(at);
                        if let Some((3, code)) = self.fail {
                            put(&mut raw, 1, code as u64);
                        }
                    }
                    5 => {
                        let count = word(request, 5) as usize;
                        assert!((1..=4096).contains(&count));
                        self.writing = Some((handle, word(request, 4) as usize, count, 0));
                        return true;
                    }
                    _ => panic!("unexpected package operation {op}"),
                }
            }
            replies.push_back(raw);
            true
        }
    }
    struct Disk {
        raw: [u8; 112],
        replies: VecDeque<Message>,
        operations: Vec<(u64, u64)>,
        lookup: bool,
        expected_name: &'static [u8],
        exists: bool,
        mutation: u64,
        kind: u64,
        size: u64,
        metadata_error: i64,
        close_error: i64,
        closed: usize,
        next: u64,
        #[cfg(fs_development_cc)]
        code: Vec<u8>,
        #[cfg(fs_development_cc)]
        read_error: i64,
        #[cfg(fs_development_cc)]
        short: bool,
        #[cfg(fs_development_cc)]
        offsets: Vec<u64>,
        #[cfg(fs_development_cc)]
        writing: Option<(usize, usize)>,
        #[cfg(fs_development_cc)]
        packages: Option<Packages>,
    }
    #[derive(Clone)]
    struct Wire(Rc<RefCell<Disk>>);
    fn reply() -> Message {
        let mut raw = [0; 64];
        raw[..8].copy_from_slice(filesystem_service::MAGIC);
        put(&mut raw, 2, 1);
        raw
    }
    fn entry(token: u64, kind: u64, size: u64) -> Message {
        let mut raw = reply();
        put(&mut raw, 3, token);
        put(&mut raw, 4, kind);
        put(&mut raw, 5, size);
        raw
    }
    impl Channel for Wire {
        fn send(&mut self, request: &Message) -> Result<(), i64> {
            let mut disk = self.0.borrow_mut();
            #[cfg(fs_development_cc)]
            {
                let Disk {
                    packages,
                    replies,
                    next,
                    ..
                } = &mut *disk;
                if let Some(packages) = packages {
                    if packages.send(request, replies, next) {
                        return Ok(());
                    }
                }
            }
            #[cfg(fs_development_cc)]
            if let Some((offset, count)) = disk.writing.take() {
                disk.code.resize(offset + count, 0);
                disk.code[offset..offset + count].copy_from_slice(&request[..count]);
                disk.size = disk.code.len() as u64;
                let mut raw = reply();
                put(&mut raw, 4, 1);
                put(&mut raw, 5, count as u64);
                put(&mut raw, 6, 2);
                disk.replies.push_back(raw);
                return Ok(());
            }
            if disk.lookup {
                assert_eq!(&request[..disk.expected_name.len()], disk.expected_name);
                assert_eq!(request[disk.expected_name.len()], 0);
                let mut raw = entry(disk.next, disk.kind, disk.size);
                if !disk.exists {
                    put(&mut raw, 1, (-2i64) as u64);
                    raw[24..].fill(0);
                } else {
                    disk.next += 1;
                }
                disk.replies.push_back(raw);
                disk.lookup = false;
                return Ok(());
            }
            if disk.mutation != 0 {
                assert_eq!(&request[..disk.expected_name.len()], disk.expected_name);
                let mut raw = reply();
                disk.exists = disk.mutation == 7;
                disk.size = 0;
                #[cfg(fs_development_cc)]
                disk.code.clear();
                disk.mutation = 0;
                put(&mut raw, 4, 1);
                put(&mut raw, 6, 2);
                disk.replies.push_back(raw);
                return Ok(());
            }
            let op = word(request, 1);
            disk.operations.push((op, word(request, 3)));
            let mut raw = reply();
            match op {
                1 => {
                    if matches!(disk.expected_name, b"wc" | b"bytecount") {
                        assert_eq!((word(request, 3), word(request, 4)), (1, 18));
                    } else if disk.expected_name == b"src" {
                        assert_eq!(word(request, 3), 2);
                        assert_eq!(word(request, 4), 3);
                    } else {
                        assert_eq!(word(request, 3), 2);
                        assert!(matches!(word(request, 4), 18 | 22));
                    }
                    disk.lookup = true;
                    return Ok(());
                }
                #[cfg(fs_development_cc)]
                2 => {
                    disk.offsets.push(word(request, 4));
                    put(&mut raw, 1, disk.read_error as u64);
                    if disk.read_error == 0 {
                        let offset = word(request, 4) as usize;
                        let n = (word(request, 5) as usize)
                            .min(disk.code.len().saturating_sub(offset))
                            - usize::from(disk.short);
                        put(&mut raw, 5, n as u64);
                        disk.replies.push_back(raw);
                        for chunk in disk.code[offset..offset + n].to_vec().chunks(64) {
                            let mut body = [0; 64];
                            body[..chunk.len()].copy_from_slice(chunk);
                            disk.replies.push_back(body);
                        }
                        return Ok(());
                    }
                }
                #[cfg(fs_development_cc)]
                15 => {
                    let listing = b"\x01\0\0\0\0\0\0\0\x06\0\x08\0main.c";
                    put(&mut raw, 5, listing.len() as u64);
                    disk.replies.push_back(raw);
                    let mut frame = [0; 64];
                    frame[..listing.len()].copy_from_slice(listing);
                    disk.replies.push_back(frame);
                    return Ok(());
                }
                #[cfg(fs_development_cc)]
                5 => {
                    let count = word(request, 5) as usize;
                    assert!(count <= 64);
                    disk.writing = Some((word(request, 4) as usize, count));
                    return Ok(());
                }
                3 => put(&mut raw, 1, disk.close_error as u64),
                #[cfg(fs_development_cc)]
                4 if disk.packages.is_some() => {
                    let packages = disk.packages.as_ref().unwrap();
                    assert!(packages.held.is_empty());
                    assert!(!packages.lookup && !packages.create && packages.writing.is_none());
                    assert!(!disk.lookup && disk.mutation == 0 && disk.writing.is_none());
                    assert!(disk.replies.is_empty());
                }
                19 => {
                    assert!(disk.exists && disk.size != 0);
                    assert_eq!(word(request, 3), disk.next - 1);
                    assert_eq!(request[32..], [0; 32]);
                    disk.size = 0;
                    #[cfg(fs_development_cc)]
                    disk.code.clear();
                    put(&mut raw, 4, 1);
                    put(&mut raw, 6, 2);
                }
                7 | 9 => {
                    assert_eq!(word(request, 3), 2);
                    disk.mutation = op;
                    return Ok(());
                }
                12 => {
                    put(&mut raw, 1, disk.metadata_error as u64);
                    if disk.metadata_error == 0 {
                        put(&mut raw, 5, 112);
                        put(&mut raw, 6, 700);
                        put(&mut raw, 7, 5);
                        disk.replies.push_back(raw);
                        for chunk in disk.raw.chunks(64).map(|c| c.to_vec()).collect::<Vec<_>>() {
                            let mut frame = [0; 64];
                            frame[..chunk.len()].copy_from_slice(&chunk);
                            disk.replies.push_back(frame);
                        }
                        return Ok(());
                    }
                }
                _ => panic!("unexpected metadata operation {op}"),
            }
            disk.replies.push_back(raw);
            Ok(())
        }
        fn receive(&mut self, raw: &mut Message) -> Result<(), i64> {
            *raw = self.0.borrow_mut().replies.pop_front().unwrap();
            Ok(())
        }
        fn close(&mut self) -> [i64; 2] {
            self.0.borrow_mut().closed += 1;
            [0; 2]
        }
    }
    fn source() -> (Source<Wire>, Rc<RefCell<Disk>>) {
        let mut raw = [0; 112];
        for (index, value) in [
            3, 0o100600, 1, 1000, 1000, 0, 100, 1, 200, 2, 300, 3, 400, 4,
        ]
        .into_iter()
        .enumerate()
        {
            put(&mut raw, index, value);
        }
        let disk = Rc::new(RefCell::new(Disk {
            raw,
            replies: [entry(1, 1, 0), entry(2, 1, 0)].into(),
            operations: vec![],
            lookup: false,
            expected_name: b"a.c",
            exists: true,
            mutation: 0,
            kind: 2,
            size: 3,
            metadata_error: 0,
            close_error: 0,
            closed: 0,
            next: 3,
            #[cfg(fs_development_cc)]
            code: vec![],
            #[cfg(fs_development_cc)]
            read_error: 0,
            #[cfg(fs_development_cc)]
            short: false,
            #[cfg(fs_development_cc)]
            offsets: vec![],
            #[cfg(fs_development_cc)]
            writing: None,
            #[cfg(fs_development_cc)]
            packages: None,
        }));
        (source_on(disk.clone()), disk)
    }
    fn source_on(disk: Rc<RefCell<Disk>>) -> Source<Wire> {
        let mut source = Source {
            client: Client::connect_home(Wire(disk.clone()), 1).ok().unwrap(),
            ready: true,
            payload: Payload {
                image: &[],
                installed: &[],
                wc_image: &[],
                tools_image: &[],
                tools_installed: &[],
                #[cfg(fs_development_cc)]
                runner_image: &[],
                #[cfg(fs_development_cc)]
                runner_slot: 0,
                #[cfg(fs_development_cc)]
                runner_delta: 65536,
                #[cfg(fs_development_cc)]
                puff_sources: &[],
                #[cfg(fs_development_cc)]
                zlib_sources: &[],
                make_image: &[],
                make_installed: &[],
                wc_installed: &[],
                #[cfg(fs_development_choices)]
                make_choice: None,
            },
            image: &mut [],
            workspace: [0; 4096],
            leaves: [Leaf::EMPTY; 16],
            projects: [[0; 64]; PROJECTS],
            listing: [0; LISTING_BYTES],
            listing_len: 0,
            install_next: None,
            install_published: false,
            #[cfg(fs_installed_identity)]
            identities: [InstalledIdentity::EMPTY; 2],
            #[cfg(fs_development_choices)]
            make_verified: None,
        };
        source.leaves[0].set(b"a.c");
        source.leaves[0].size = 3;
        source
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn project_listing_borrows_lookup_and_read_then_closes_the_directory() {
        let (mut source, disk) = source();
        {
            let mut disk = disk.borrow_mut();
            disk.expected_name = b"src";
            disk.kind = 1;
            disk.size = 0;
        }
        let node = source.bind_directory(b"src").unwrap();
        let mut out = [0; 32];
        assert_eq!(source.getdents(node, 2, &mut out), Ok((32, 3)));
        assert_eq!(&out[19..25], b"main.c");
        assert!(disk.borrow().operations.ends_with(&[(1, 2), (15, 3), (3, 3)]));
    }
    #[cfg(fs_development_cc)]
    fn runner_source() -> (Source<Wire>, Rc<RefCell<Disk>>, Open) {
        use std::boxed::Box;
        let (mut source, disk) = source();
        let mut bytes = vec![0; 17];
        bytes[..8].copy_from_slice(b"AETC0001");
        bytes[8] = 1;
        bytes[16] = 0xc3;
        let hash = bytes[8..12]
            .iter()
            .chain(&bytes[16..])
            .fold(2166136261u32, |h, b| {
                (h ^ u32::from(*b)).wrapping_mul(16777619)
            });
        bytes[12..16].copy_from_slice(&hash.to_le_bytes());
        source.leaves[0].size = bytes.len() as u64;
        disk.borrow_mut().size = bytes.len() as u64;
        disk.borrow_mut().code = bytes;
        let mut runner = vec![0; 65600];
        runner[..64].fill(0xa5);
        source.payload.runner_image = Box::leak(runner.into_boxed_slice());
        source.payload.runner_slot = 64;
        source.image = Box::leak(vec![0xfe; 131072].into_boxed_slice());
        let entry = source
            .client
            .lookup(source.client.home().unwrap(), b"a.c", 18)
            .unwrap();
        let input = Open {
            node: BASE,
            physical: Some(entry.handle),
            read: true,
            write: false,
            append: false,
        };
        (source, disk, input)
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_snapshots_one_held_input_without_changing_its_position() {
        let (mut source, disk, input) = runner_source();
        let code = disk.borrow().code.clone();
        let image = source.runner_for(input).unwrap();
        assert_eq!(&image[..64], &[0xa5; 64]);
        assert!(image[64..61504].iter().all(|b| *b == 0));
        assert_eq!(&image[61504..61521], code);
        assert!(image[61521..].iter().all(|b| *b == 0));
        disk.borrow_mut().code.fill(0);
        assert_eq!(&source.image[61504..61521], code);
        assert_eq!(disk.borrow().offsets, [0]);
        assert!(source.workspace.iter().all(|b| *b == 0));
        assert!(source.image[65600..].iter().all(|b| *b == 0));
        source.client.close(input.physical.unwrap()).unwrap();
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_streams_the_complete_large_record_and_clears_previous_snapshot() {
        let (mut source, disk, input) = runner_source();
        let mut code = vec![0; 65536];
        code[..8].copy_from_slice(b"AETC0003");
        code[8..10].copy_from_slice(&65520u16.to_le_bytes());
        code[16..18].copy_from_slice(&12000u16.to_le_bytes());
        code[18..20].copy_from_slice(&53512u16.to_le_bytes());
        code[20..22].copy_from_slice(&12024u16.to_le_bytes());
        code[22..24].copy_from_slice(&4096u16.to_le_bytes());
        code[12024..].fill(0x71);
        let hash = code[8..12]
            .iter()
            .chain(&code[16..])
            .fold(2166136261u32, |sum, b| {
                (sum ^ u32::from(*b)).wrapping_mul(16777619)
            });
        code[12..16].copy_from_slice(&hash.to_le_bytes());
        disk.borrow_mut().code = code.clone();
        disk.borrow_mut().size = code.len() as u64;
        source.leaves[0].size = code.len() as u64;
        assert_eq!(&source.runner_for(input).unwrap()[64..65600], &code);
        assert_eq!(disk.borrow().offsets, (0..65536).step_by(4096).collect::<Vec<_>>());
        assert!(source.workspace.iter().all(|b| *b == 0));
        disk.borrow_mut().code[65000] ^= 1;
        assert!(source.runner_for(input).is_err());
        assert!(source.image.iter().all(|b| *b == 0));
        assert!(source.workspace.iter().all(|b| *b == 0));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn runner_rejections_erase_all_staging_and_keep_the_input_lease() {
        for mode in 0..8 {
            let (mut source, disk, mut input) = runner_source();
            match mode {
                0 => input.read = false,
                1 => input.write = true,
                2 => input.node = TERM,
                3 => input.physical = None,
                4 => source.leaves[0].size = 16,
                5 => disk.borrow_mut().code[16] ^= 1,
                6 => disk.borrow_mut().short = true,
                7 => disk.borrow_mut().read_error = -13,
                _ => unreachable!(),
            }
            assert!(source.runner_for(input).is_err());
            assert!(source.image.iter().all(|b| *b == 0));
            assert!(source.workspace.iter().all(|b| *b == 0));
            assert!(!disk.borrow().operations.iter().any(|(op, _)| *op == 3));
            assert_eq!(Source::<Wire>::ordinary_home_input(input), mode >= 4);
        }
    }
    #[cfg(fs_development_cc)]
    fn command(path: &[u8]) -> [u8; ARG_BYTES] {
        command_arguments(&[path])
    }
    #[cfg(fs_development_cc)]
    fn command_arguments(arguments: &[&[u8]]) -> [u8; ARG_BYTES] {
        let mut raw = [0; ARG_BYTES];
        raw[0..2].copy_from_slice(&(arguments.len() as u16).to_le_bytes());
        raw[2..4].copy_from_slice(&6u16.to_le_bytes());
        raw[6..8].copy_from_slice(&1u16.to_le_bytes());
        let mut used = 0;
        for (i, value) in arguments
            .iter()
            .copied()
            .chain([
                b"PATH=/pkg".as_slice(),
                b"LC_ALL=C",
                b"HOME=/home",
                b"PWD=/home",
                b"ROOT=/pkg",
                b"TMPDIR=/home",
            ])
            .enumerate()
        {
            let at = if i < arguments.len() {
                16 + i * 2
            } else {
                56 + (i - arguments.len()) * 2
            };
            raw[at..at + 2].copy_from_slice(&(used as u16).to_le_bytes());
            raw[128 + used..128 + used + value.len()].copy_from_slice(value);
            used += value.len() + 1;
        }
        raw[4..6].copy_from_slice(&(used as u16).to_le_bytes());
        raw
    }
    #[cfg(fs_development_cc)]
    impl Files<Wire> {
        // The file fixtures have neither a foreground grant nor a pipe.
        fn validate_file_exec(
            &mut self,
            b: Binding,
            path: &[u8],
            args: &[u8; ARG_BYTES],
            stdin: Option<u8>,
        ) -> Result<Exec, Error> {
            self.validate_exec(
                b,
                path,
                args,
                stdin,
                #[cfg(fs_development_terminal)]
                false,
                #[cfg(fs_development_terminal)]
                false,
            )
        }
    }

    #[cfg(fs_development_cc)]
    fn runner_files() -> (Files<Wire>, Rc<RefCell<Disk>>, Binding, u8) {
        let (source, disk, input) = runner_source();
        let (files, b, fd) = files_with_input(source, input);
        (files, disk, b, fd)
    }
    #[cfg(fs_development_cc)]
    fn files_with_input(mut source: Source<Wire>, input: Open) -> (Files<Wire>, Binding, u8) {
        source.payload.tools_image = &[0xaa, 0xbb];
        // The fixture installs this held lease as an actual open description.
        source.leaves[0].opens = 1;
        let b = Binding {
            slot: 2,
            process_generation: 1,
            handle: 0xb0000103,
            map_generation: 1,
        };
        let mut files = Files {
            descriptions: Descriptions::from_source(source),
            views: [None; VIEWS],
            cwd: [PM; VIEWS],
            shell: [false; VIEWS],
            #[cfg(fs_development_desktop)]
            graphical: [false; VIEWS],
            sequence: [1; VIEWS],
            pending: [false; VIEWS],
            ticket: None,
            maker: None,
            recipe_copy: None,
            compiler: None,
            retired: false,
        };
        files.views[1] = Some(b);
        files.shell[1] = true;
        let fd = files
            .descriptions
            .open_read_using(1, false, |_| Ok(input))
            .unwrap();
        files.descriptions.seek_in(1, fd, Seek::Set(9)).unwrap();
        (files, b, fd as u8)
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn wc_denials_never_issue_a_ticket_or_access_the_package() {
        let (mut files, disk, b, fd) = runner_files();
        let before = disk.borrow().operations.clone();
        for (path, args) in [
            (b"/pkg/wc".as_slice(), &[b"wc".as_slice()][..]),
            (b"/pkg/wc", &[b"wc", b"-w"]),
            (b"/pkg/wc", &[b"wc", b"-l", b"/home/input"]),
            (b"/home/wc", &[b"wc", b"-l"]),
            (b"/pkg/../pkg/wc", &[b"wc", b"-l"]),
            (b"/pkg/toybox", &[b"wc", b"-l"]),
        ] {
            let raw = command_arguments(args);
            assert_eq!(
                files.validate_file_exec(b, path, &raw, Some(fd)),
                Err(Error::Remote(-13))
            );
            assert!(files.ticket.is_none());
            assert_eq!(disk.borrow().operations, before);
        }
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn interrupted_wc_batch_stays_unpublished_for_a_fresh_owner() {
        use std::boxed::Box;
        static WC: [u8; 6 * 4096 + 1] = [0x57; 6 * 4096 + 1];
        fn owner(mut source: Source<Wire>) -> (Files<Wire>, Binding, u8) {
            source.payload.wc_image = &WC[..WC.len() - 1];
            source.payload.wc_installed = &WC;
            source.payload.image = b"bc";
            source.payload.installed = b"bc-record";
            source.image = Box::leak(vec![0; 65536].into_boxed_slice());
            let input = source.open(PM, b"a.c", 1, 0).unwrap();
            files_with_input(source, input)
        }
        let (source, disk) = source();
        disk.borrow_mut().packages = Some(Packages {
            records: [None, None, Some(b"bc-record".to_vec())],
            held: vec![],
            lookup: false,
            create: false,
            writing: None,
            reads: vec![],
            fail: None,
            short: false,
        });
        let bc_args = command_arguments(&[b"bytecount", b"--decimal"]);
        let (mut files, b, fd) = owner(source);
        let root = files.descriptions.source.client.root().unwrap();
        let exec = files
            .validate_file_exec(b, b"/pkg/bytecount", &bc_args, Some(fd))
            .unwrap();
        assert!(matches!(exec, Exec::Tool { length: 2, .. }));
        assert_eq!(&files.descriptions.source.image[..2], b"bc");
        files.exec_refused(b).unwrap();

        let import = files
            .descriptions
            .source
            .open(PM, b"/dev/pkg/wc/import", 1, 0)
            .unwrap();
        let mut progress = [0; 4096];
        assert_eq!(
            files
                .descriptions
                .source
                .read(import, 0, 4096, &mut progress),
            Ok(1)
        );
        assert_eq!(progress[0], contents(WC_IMPORT)[0]);
        assert!(matches!(
            files.descriptions.source.install_next,
            Some((Package::Wc, 1))
        ));
        assert!(!files.descriptions.source.install_published);
        {
            let disk = disk.borrow();
            let packages = disk.packages.as_ref().unwrap();
            assert_eq!(packages.records[0].as_deref(), Some(&WC[..5 * 4096]));
            assert!(packages.records[1].is_none());
            assert_eq!(
                packages.records[2].as_deref(),
                Some(b"bc-record".as_slice())
            );
            assert!(packages.held.is_empty());
        }
        // Interrupt after a real bounded write batch, before the publish read.
        files.descriptions.source.close(import).unwrap();
        assert!(files.descriptions.source.install_next.is_none());
        assert!(files.ticket.is_none());
        assert_eq!(files.descriptions.source.client.root().unwrap(), root);
        files.descriptions.settle_view(1).unwrap();
        assert_eq!(files.descriptions.source.leaves[0].opens, 0);
        assert_eq!(files.descriptions.disconnect_source(), Ok([0; 2]));
        drop(files);
        {
            let mut disk = disk.borrow_mut();
            assert_eq!(disk.closed, 1);
            assert!(disk.replies.is_empty());
            // New connection greetings and handle sequence; stored bytes stay put.
            disk.replies.extend([entry(1, 1, 0), entry(2, 1, 0)]);
            disk.next = 3;
        }

        let (mut files, b, fd) = owner(source_on(disk.clone()));
        assert!(files.descriptions.source.install_next.is_none());
        assert!(!files.descriptions.source.install_published);
        let root = files.descriptions.source.client.root().unwrap();
        let wc_args = command_arguments(&[b"wc", b"-l"]);
        assert_eq!(
            files.validate_file_exec(b, b"/pkg/wc", &wc_args, Some(fd)),
            Err(Error::Remote(-2))
        );
        assert!(files.ticket.is_none());
        assert!(
            files
                .descriptions
                .source
                .image
                .iter()
                .all(|&byte| byte == 0)
        );
        let exec = files
            .validate_file_exec(b, b"/pkg/bytecount", &bc_args, Some(fd))
            .unwrap();
        assert!(matches!(exec, Exec::Tool { length: 2, .. }));
        assert_eq!(&files.descriptions.source.image[..2], b"bc");
        assert_eq!(files.ticket, Some((b, exec)));
        files.exec_refused(b).unwrap();
        assert!(files.ticket.is_none());
        assert!(
            files
                .descriptions
                .source
                .image
                .iter()
                .all(|&byte| byte == 0)
        );
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
        assert_eq!(files.descriptions.source.client.root().unwrap(), root);
        files.descriptions.settle_view(1).unwrap();
        assert_eq!(files.descriptions.source.leaves[0].opens, 0);
        assert_eq!(files.descriptions.disconnect_source(), Ok([0; 2]));
        drop(files);
        let disk = disk.borrow();
        assert_eq!(disk.closed, 2);
        assert!(disk.replies.is_empty());
        let packages = disk.packages.as_ref().unwrap();
        assert!(packages.held.is_empty());
        assert_eq!(packages.records[0].as_deref(), Some(&WC[..5 * 4096]));
        assert!(packages.records[1].is_none());
        assert_eq!(
            packages.records[2].as_deref(),
            Some(b"bc-record".as_slice())
        );
    }

    #[cfg(fs_development_cc)]
    fn identity_source() -> (Source<Wire>, Rc<RefCell<Disk>>) {
        static WC: [u8; 4097] = [0x57; 4097];
        static BC: [u8; 8193] = [0x42; 8193];
        let (mut source, disk) = source();
        // Both final pages contain only installed metadata and notices.
        source.payload.image = &BC[..8192];
        source.payload.installed = &BC;
        source.payload.wc_image = &WC[..4096];
        source.payload.wc_installed = &WC;
        disk.borrow_mut().packages = Some(Packages {
            records: [None, Some(WC.to_vec()), Some(BC.to_vec())],
            held: vec![],
            lookup: false,
            create: false,
            writing: None,
            reads: vec![],
            fail: None,
            short: false,
        });
        (source, disk)
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn explicit_verification_reads_both_full_records_and_reports_exact_identity() {
        let (mut source, disk) = identity_source();
        let bc = source.open(PM, b"/dev/pkg/verify", 1, 0).unwrap();
        let wc = source.open(PM, b"/dev/pkg/wc/verify", 1, 0).unwrap();
        let expected: [&[u8]; 2] = if cfg!(fs_installed_identity) {
            [
                b"verified bytecount 0.1 bytes=8193 sha256=ce2e42a898f25bb0513d442e2ce23b262d6dec6485d4091694ffbaa5d77c78a5\n",
                b"verified wc 0.8.14 bytes=4097 sha256=265d0d8149b511d084f3b510bf6e4b48e3c838cc93b669d2c55add5d96d56f1d\n",
            ]
        } else {
            [b"verified bytecount 0.1\n", b"verified wc 0.8.14\n"]
        };
        let mut out = [0; 4096];
        for (handle, expected) in [(bc, expected[0]), (wc, expected[1])] {
            assert_eq!(source.size(handle), Ok(expected.len() as u64));
            assert_eq!(
                word(&source.raw_metadata(handle.node, None).unwrap(), 0),
                expected.len() as u64
            );
            // Read each virtual result in pieces, after both verification opens.
            assert_eq!(source.read(handle, 0, 13, &mut out), Ok(13));
            assert_eq!(&out[..13], &expected[..13]);
            assert_eq!(
                source.read(handle, 13, 4096, &mut out),
                Ok(expected.len() - 13)
            );
            assert_eq!(&out[..expected.len() - 13], &expected[13..]);
            assert_eq!(
                source.read(handle, expected.len() as u64, 4096, &mut out),
                Ok(0)
            );
            source.close(handle).unwrap();
        }
        let disk = disk.borrow();
        let packages = disk.packages.as_ref().unwrap();
        assert_eq!(
            packages.reads,
            [(2, 0), (2, 4096), (2, 8192), (1, 0), (1, 4096)]
        );
        assert!(packages.held.is_empty());
        assert!(packages.records[0].is_none());
        assert!(disk.operations.is_empty());
    }

    #[cfg(all(fs_development_cc, fs_installed_identity))]
    #[test]
    fn failed_verification_clears_only_its_result_and_never_reports_partial_identity() {
        #[derive(Clone, Copy, Debug)]
        enum Fault {
            Payload,
            Metadata,
            Read,
            Short,
            Close,
            Size,
            Missing,
        }
        use Fault::*;
        let bc = b"/dev/pkg/verify".as_slice();
        let wc = b"/dev/pkg/wc/verify".as_slice();
        for (node, index, path, other_path) in [(VERIFY, 2, bc, wc), (WC_VERIFY, 1, wc, bc)] {
            for failure in [Payload, Metadata, Read, Short, Close, Size, Missing] {
                let (mut source, disk) = identity_source();
                let previous = source.open(PM, path, 1, 0).unwrap();
                let other = source.open(PM, other_path, 1, 0).unwrap();
                let other_result = source.file_bytes(other.node).to_vec();
                {
                    let mut disk = disk.borrow_mut();
                    let packages = disk.packages.as_mut().unwrap();
                    let record = &mut packages.records[index];
                    match failure {
                        Payload => record.as_mut().unwrap()[0] ^= 1,
                        Metadata => *record.as_mut().unwrap().last_mut().unwrap() ^= 1,
                        Read => packages.fail = Some((2, -5)),
                        Short => packages.short = true,
                        Close => packages.fail = Some((3, -13)),
                        Size => {
                            record.as_mut().unwrap().pop();
                        }
                        Missing => *record = None,
                    }
                }
                let expected = match failure {
                    Read | Short => -5,
                    Close => -13,
                    Missing => -2,
                    Payload | Metadata | Size => -8,
                };
                assert!(
                    matches!(source.open(PM, path, 1, 0), Err(code) if code == expected),
                    "{failure:?}"
                );
                assert!(source.file_bytes(node).is_empty());
                assert_eq!(source.size(previous), Ok(0));
                assert_eq!(source.file_bytes(other.node), other_result);
                let mut out = [0; 4096];
                assert_eq!(source.read(previous, 0, 4096, &mut out), Ok(0));
                let disk = disk.borrow();
                let held = &disk.packages.as_ref().unwrap().held;
                // A remote EIO retires the channel before a close can be sent.
                // Local cleanup alone cannot establish server-side reclamation.
                let fatal = matches!(failure, Read | Close);
                assert_eq!(source.client.cleanup(), fatal.then_some([0; 2]));
                assert_eq!(disk.closed, usize::from(fatal));
                if matches!(failure, Read) {
                    assert_eq!(held.as_slice(), &[(disk.next - 1, index)]);
                } else {
                    assert!(held.is_empty(), "{failure:?}");
                }
            }
        }
    }

    #[cfg(all(fs_development_cc, fs_installed_identity))]
    #[test]
    fn listings_and_package_loads_do_not_publish_or_replace_verification_identity() {
        let (mut source, disk) = identity_source();
        assert!(source.file_bytes(VERIFY).is_empty());
        assert!(source.file_bytes(WC_VERIFY).is_empty());
        source.open(PM, b"/dev/pkg/bytecount/list", 1, 0).unwrap();
        source.open(PM, b"/dev/pkg/wc/list", 1, 0).unwrap();
        assert!(source.file_bytes(VERIFY).is_empty());
        assert!(source.file_bytes(WC_VERIFY).is_empty());
        source.open(PM, b"/dev/pkg/verify", 1, 0).unwrap();
        let result = source.file_bytes(VERIFY).to_vec();
        source.verify(Package::Wc).unwrap();
        assert_eq!(source.file_bytes(VERIFY), result);
        assert!(source.file_bytes(WC_VERIFY).is_empty());
        assert!(disk.borrow().packages.as_ref().unwrap().held.is_empty());
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn wc_ticket_requires_the_complete_installed_record() {
        // The second read covers only the metadata after the executable.
        static WC: [u8; 4097] = [0x57; 4097];
        let (mut files, disk, b, fd) = runner_files();
        let payload = &mut files.descriptions.source.payload;
        payload.wc_image = &WC[..4096];
        payload.wc_installed = &WC;
        payload.image = b"bc";
        payload.installed = b"bc-record";
        let raw = command_arguments(&[b"wc", b"-l"]);
        for change in [None, Some(0), Some(4096)] {
            {
                let mut disk = disk.borrow_mut();
                disk.expected_name = b"wc";
                disk.code = WC.to_vec();
                disk.size = WC.len() as u64;
                disk.offsets.clear();
                disk.operations.clear();
                if let Some(index) = change {
                    disk.code[index] ^= 1;
                }
            }
            let result = files.validate_file_exec(b, b"/pkg/wc", &raw, Some(fd));
            if change.is_none() {
                let exec = result.unwrap();
                assert!(matches!(exec, Exec::Tool { length: 4096, .. }));
                assert_eq!(files.ticket, Some((b, exec)));
                assert_eq!(&files.descriptions.source.image[..4096], &WC[..4096]);
                files.exec_refused(b).unwrap();
            } else {
                assert_eq!(result, Err(Error::Remote(-8)));
            }
            assert!(files.ticket.is_none());
            assert!(
                files
                    .descriptions
                    .source
                    .image
                    .iter()
                    .all(|&byte| byte == 0)
            );
            let disk = disk.borrow();
            let expected: &[u64] = if change == Some(0) { &[0] } else { &[0, 4096] };
            assert_eq!(disk.offsets, expected);
            assert_eq!(disk.operations.last(), Some(&(3, disk.next - 1)));
            assert!(disk.operations.iter().all(|(op, _)| matches!(op, 1..=3)));
        }
        {
            let mut disk = disk.borrow_mut();
            disk.expected_name = b"bytecount";
            disk.code = b"bc-record".to_vec();
            disk.size = disk.code.len() as u64;
        }
        let args = command_arguments(&[b"bytecount", b"--decimal"]);
        let exec = files
            .validate_file_exec(b, b"/pkg/bytecount", &args, Some(fd))
            .unwrap();
        assert!(matches!(exec, Exec::Tool { length: 2, .. }));
        assert_eq!(&files.descriptions.source.image[..2], b"bc");
        files.exec_refused(b).unwrap();
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn file_admission_keeps_runner_snapshot_and_inherited_offset_separate() {
        let (mut files, disk, b, fd) = runner_files();
        let code = disk.borrow().code.clone();
        let exec = files
            .validate_file_exec(b, b"/bin/run", &command(b"/bin/run"), Some(fd))
            .unwrap();
        assert!(matches!(exec, Exec::Tool { length: 65600, .. }));
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
        assert_eq!(&files.descriptions.source.image[61504..61521], code);
        assert_eq!(disk.borrow().offsets, [0]);
        files.exec_refused(b).unwrap();
        assert!(files.descriptions.source.image.iter().all(|b| *b == 0));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn file_admission_denies_runner_callbacks_missing_and_cloexec_input() {
        let (mut files, disk, b, fd) = runner_files();
        files.shell[1] = false;
        files.recipe_copy = Some(b);
        assert_eq!(
            files.validate_file_exec(b, b"/bin/run", &command(b"/bin/run"), Some(fd)),
            Err(Error::Remote(-13))
        );
        assert!(disk.borrow().offsets.is_empty());
        assert!(matches!(
            files.validate_file_exec(b, b"/bin/cc", &command(b"/bin/cc"), Some(fd)),
            Ok(Exec::Tool { length: 2, .. })
        ));
        files.exec_refused(b).unwrap();
        files.shell[1] = true;
        files.recipe_copy = None;
        assert_eq!(
            files.validate_file_exec(b, b"/bin/run", &command(b"/bin/run"), None),
            Err(Error::Remote(-13))
        );
        files
            .descriptions
            .set_close_on_exec_in(1, i32::from(fd), true)
            .unwrap();
        assert_eq!(
            files.validate_file_exec(b, b"/bin/run", &command(b"/bin/run"), Some(fd)),
            Err(Error::Remote(-13))
        );
        assert!(disk.borrow().offsets.is_empty());
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn named_runner_uses_a_closed_transient_lease_independent_of_stdin() {
        let (mut files, disk, b, fd) = runner_files();
        let code = disk.borrow().code.clone();
        let exec = files
            .validate_file_exec(
                b,
                b"/bin/run",
                &command_arguments(&[b"/bin/run", b"a.c", b"--decimal"]),
                None,
            )
            .unwrap();
        assert!(matches!(exec, Exec::Tool { length: 65600, .. }));
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
        assert_eq!(&files.descriptions.source.image[61504..61521], code);
        assert_eq!(disk.borrow().offsets, [0]);
        assert_eq!(disk.borrow().operations.last(), Some(&(3, 4)));
        assert!(files.descriptions.source.workspace.iter().all(|b| *b == 0));
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn named_runner_rejected_commit_preserves_the_pending_snapshot_and_description() {
        let (mut files, disk, b, fd) = runner_files();
        let args = command_arguments(&[b"/bin/run", b"a.c"]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let snapshot = files.descriptions.source.image.to_vec();
        let operations = disk.borrow().operations.clone();
        let handle = files
            .descriptions
            .binding_in(1, i32::from(fd))
            .map(|(at, d)| (at, d.description))
            .unwrap();
        assert_eq!(files.exec_committed(b, 3, exec), Err(Error::Invalid));
        assert_eq!(files.ticket, Some((b, exec)));
        assert_eq!(files.views[1], Some(b));
        assert_eq!(files.descriptions.source.image, snapshot.as_slice());
        assert_eq!(
            files
                .descriptions
                .binding_in(1, i32::from(fd))
                .map(|(at, d)| (at, d.description))
                .unwrap(),
            handle
        );
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
        assert_eq!(disk.borrow().operations, operations);
        files.exec_refused(b).unwrap();
        assert!(files.ticket.is_none());
        assert!(
            files
                .descriptions
                .source
                .image
                .iter()
                .all(|byte| *byte == 0)
        );
        assert_eq!(
            files
                .descriptions
                .binding_in(1, i32::from(fd))
                .map(|(at, d)| (at, d.description))
                .unwrap(),
            handle
        );
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn named_runner_ticket_uses_owned_bytes_and_only_one_matching_commit() {
        let (mut files, disk, b, fd) = runner_files();
        let args = command_arguments(&[b"/bin/run", b"a.c"]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let snapshot = files.descriptions.source.image.to_vec();
        let operations = disk.borrow().operations.clone();
        disk.borrow_mut().code.fill(0);
        assert_eq!(
            files.validate_file_exec(b, b"/bin/run", &args, None),
            Err(Error::Remote(-13))
        );
        assert_eq!(files.descriptions.source.image, snapshot.as_slice());
        assert_eq!(disk.borrow().operations, operations);
        let foreign = Binding {
            process_generation: 2,
            handle: 0xb0000203,
            ..b
        };
        assert_eq!(files.exec_refused(foreign), Err(Error::Invalid));
        assert_eq!(files.exec_committed(foreign, 2, exec), Err(Error::Invalid));
        assert_eq!(files.ticket, Some((b, exec)));
        assert_eq!(files.descriptions.source.image, snapshot.as_slice());
        let next = files.exec_committed(b, 2, exec).unwrap();
        assert_eq!(
            next,
            Binding {
                map_generation: 2,
                ..b
            }
        );
        assert!(files.ticket.is_none());
        assert!(
            files
                .descriptions
                .source
                .image
                .iter()
                .all(|byte| *byte == 0)
        );
        assert_eq!(files.exec_committed(b, 2, exec), Err(Error::Invalid));
        assert_eq!(files.exec_committed(next, 3, exec), Err(Error::Invalid));
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
        assert_eq!(disk.borrow().operations, operations);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn named_runner_refusal_rereads_changed_storage_without_stale_authorization() {
        let (mut files, disk, b, fd) = runner_files();
        let args = command_arguments(&[b"/bin/run", b"a.c"]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let original = disk.borrow().code.clone();
        let snapshot = files.descriptions.source.image.to_vec();
        disk.borrow_mut().code[16] ^= 1;
        assert_eq!(files.ticket, Some((b, exec)));
        assert_eq!(files.descriptions.source.image, snapshot.as_slice());
        files.exec_refused(b).unwrap();
        assert!(
            files
                .validate_file_exec(b, b"/bin/run", &args, None)
                .is_err()
        );
        assert!(files.ticket.is_none());
        assert!(
            files
                .descriptions
                .source
                .image
                .iter()
                .all(|byte| *byte == 0)
        );
        assert!(
            files
                .descriptions
                .source
                .workspace
                .iter()
                .all(|byte| *byte == 0)
        );
        assert_eq!(disk.borrow().offsets, [0, 0]);
        assert_eq!(disk.borrow().operations.last(), Some(&(3, 5)));
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
        let changed = {
            let mut disk = disk.borrow_mut();
            let hash = disk.code[8..12]
                .iter()
                .chain(&disk.code[16..])
                .fold(2166136261u32, |h, byte| {
                    (h ^ u32::from(*byte)).wrapping_mul(16777619)
                });
            disk.code[12..16].copy_from_slice(&hash.to_le_bytes());
            disk.code.clone()
        };
        assert_ne!(changed, original);
        let current = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        assert_eq!(&files.descriptions.source.image[61504..61521], changed);
        assert_ne!(files.descriptions.source.image, snapshot.as_slice());
        assert_eq!(files.ticket, Some((b, current)));
        assert_eq!(disk.borrow().offsets, [0, 0, 0]);
        assert_eq!(disk.borrow().operations.last(), Some(&(3, 6)));
        files.exec_refused(b).unwrap();
        assert!(files.ticket.is_none());
        assert_eq!(files.descriptions.position_in(1, i32::from(fd)).unwrap(), 9);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn named_runner_closes_after_rejection_and_erases_snapshot_on_close_error() {
        for mode in 0..5 {
            let (mut source, disk, _) = runner_source();
            match mode {
                0 => disk.borrow_mut().kind = 1,
                1 => disk.borrow_mut().size = 65537,
                2 => disk.borrow_mut().code[16] ^= 1,
                3 => disk.borrow_mut().short = true,
                4 => disk.borrow_mut().close_error = -5,
                _ => unreachable!(),
            }
            assert!(source.runner_named(b"a.c").is_err());
            assert_eq!(disk.borrow().operations.last(), Some(&(3, 4)));
            assert!(source.image.iter().all(|b| *b == 0));
            assert!(source.workspace.iter().all(|b| *b == 0));
        }
    }
    #[cfg(fs_development_cc)]
    fn file_request(
        files: &mut Files<Wire>,
        b: Binding,
        op: u64,
        dir: u64,
        flags: u64,
        path: &[u8],
    ) -> i64 {
        let mut request = [0; 64];
        request[..8].copy_from_slice(MAGIC);
        put(&mut request, 1, op);
        put(&mut request, 2, b.map_generation);
        put(&mut request, 3, files.sequence[b.index().unwrap()]);
        put(&mut request, 4, dir);
        put(&mut request, 5, path.len() as u64);
        put(&mut request, 6, flags);
        let mut workspace = [0; 4096];
        workspace[..path.len()].copy_from_slice(path);
        let (reply, _) = files.prepare(b, &request, &mut workspace).unwrap();
        files.delivered(b).unwrap();
        let status = word(&reply, 1) as i64;
        if status == 0 { word(&reply, 4) as i64 } else { status }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn pinned_sources_are_virtual_read_only_and_have_separate_extents() {
        use std::boxed::Box;
        let (mut src, disk) = source();
        assert_eq!(src.resolve(PM, b"/src/puff.c"), Err(-2));
        let mut bytes = vec![0; 44300];
        bytes[..37891].fill(1);
        bytes[37891..39306].fill(2);
        bytes[39306..].fill(3);
        src.payload.puff_sources = Box::leak(bytes.into_boxed_slice());
        for (path, length, marker) in [
            (b"/src/puff.c".as_slice(), 37891, 1),
            (b"/src/puff.h", 1415, 2),
            (b"/src/pufftest.c", 4994, 3),
        ] {
            let opened = src.open(PM, path, 1, 0).unwrap();
            assert!(!Source::<Wire>::ordinary_home_input(opened));
            assert_eq!(src.size(opened), Ok(length));
            let mut buf = [0; 4096];
            assert_eq!(src.read(opened, 0, 1, &mut buf), Ok(1));
            assert_eq!(buf[0], marker);
            assert_eq!(src.read(opened, length - 1, 4, &mut buf), Ok(1));
            assert_eq!(buf[0], marker);
            assert_eq!(src.read(opened, length, 4, &mut buf), Ok(0));
            assert_eq!(src.write(opened, 0, b"x"), Err(-9));
            src.close(opened).unwrap();
            assert!(matches!(src.open(PM, path, 22, 0o600), Err(-13)));
            assert_eq!(src.unlink(PM, path, false), Err(-13));
        }
        for name in [b"/src".as_slice(), b"/src/../puff.c", b"/src/puff", b"/src/puff.c/"] {
            assert_eq!(src.resolve(PM, name), Err(-2));
        }
        assert!(disk.borrow().operations.is_empty());
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn zlib_sources_use_exact_read_only_names_and_disjoint_extents() {
        use std::boxed::Box;
        let (mut src, disk) = source();
        for name in package::ZLIB_SOURCE_PATHS {
            assert_eq!(src.resolve(PM, name), Err(-2));
        }
        let mut bytes = vec![0; package::ZLIB_SOURCE_BYTES];
        for (i, extent) in package::ZLIB_SOURCE_OFFSETS.windows(2).enumerate() {
            bytes[extent[0]..extent[1]].fill(i as u8 + 1);
        }
        src.payload.zlib_sources = Box::leak(bytes.into_boxed_slice());
        for (i, path) in package::ZLIB_SOURCE_PATHS.into_iter().enumerate() {
            let length = (package::ZLIB_SOURCE_OFFSETS[i + 1] - package::ZLIB_SOURCE_OFFSETS[i]) as u64;
            let opened = src.open(PM, path, 1, 0).unwrap();
            assert_eq!(opened.node, ZLIB + i as u8);
            assert!(!Source::<Wire>::ordinary_home_input(opened));
            assert_eq!(src.size(opened), Ok(length));
            assert_eq!(word(&src.metadata(opened.node), 1), 0o100400);
            let mut buf = [0; 4096];
            assert_eq!(src.read(opened, 0, 1, &mut buf), Ok(1));
            assert_eq!(buf[0], i as u8 + 1);
            assert_eq!(src.read(opened, length - 1, 4, &mut buf), Ok(1));
            assert_eq!(buf[0], i as u8 + 1);
            assert_eq!(src.read(opened, length, 4, &mut buf), Ok(0));
            assert_eq!(src.write(opened, 0, b"x"), Err(-9));
            src.close(opened).unwrap();
            assert!(matches!(src.open(PM, path, 22, 0o600), Err(-13)));
            assert_eq!(src.unlink(PM, path, false), Err(-13));
        }
        for name in [b"/src".as_slice(), b"/src/../inflate.c", b"/src/inflate", b"/src/inflate.c/",
                     b"/src/INFLATE.c", b"/src/puff.c"] {
            assert_eq!(src.resolve(PM, name), Err(-2));
        }
        assert!(disk.borrow().operations.is_empty());
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn runner_named_read_requires_an_explicit_committed_grant() {
        let args = command_arguments(&[b"/bin/run", b"--read", b"input", b"a.c", b"-w", b"input"]);
        let (mut files, disk, b, _) = runner_files();
        files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let pending = files.compiler.as_ref().unwrap();
        assert!(!pending.permits(b, PM, 16, 16, 1, b"input"));
        files.exec_refused(b).unwrap();
        assert!(files.compiler.is_none());

        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        let grant = files.compiler.as_ref().unwrap();
        assert!(!grant.permits(b, PM, 16, 16, 1, b"input"));
        assert!(!grant.permits(next, PKG, 16, 16, 1, b"input"));
        assert_eq!(grant.lengths, [5, 0, 0, 0, 0, 0, 0, 0]);
        assert_eq!(grant.output_length, 0);
        let before = disk.borrow().operations.len();
        for (op, dir, flags, name) in [
            (16, 16, 1, b"other".as_slice()),
            (16, 16, 1, b"a.c"),
            (16, 16, 1, b"/src/puff.c"),
            (16, 16, 1, b"/home/input"),
            (16, 16, 1, b"./input"),
            (16, 16, 22 | (0o600 << 16), b"input"),
            (16, 16, 3, b"input"),
            (16, 0, 1, b"input"),
            (10, 0, 0, b"input"),
        ] {
            assert_eq!(file_request(&mut files, next, op, dir, flags, name), -13);
        }
        assert_eq!(disk.borrow().operations.len(), before);
        disk.borrow_mut().expected_name = b"input";
        disk.borrow_mut().kind = 1;
        assert_eq!(file_request(&mut files, next, 16, 16, 1, b"input"), -5);
        disk.borrow_mut().kind = 2;
        assert!(file_request(&mut files, next, 16, 16, 65, b"input") >= 0);
        files.settle(next).unwrap();
        assert!(files.compiler.is_none());

        let (mut files, _, b, _) = runner_files();
        let plain = command_arguments(&[b"/bin/run", b"a.c", b"input"]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &plain, None)
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        assert!(files.compiler.is_none());
        assert_eq!(file_request(&mut files, next, 16, 16, 1, b"input"), -13);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn runner_lists_grant_two_reads_and_three_exclusive_outputs_through_file_requests() {
        let (mut files, disk, b, _) = runner_files();
        let args = command_arguments(&[
            b"/bin/run",
            b"--read=left,right",
            b"--create=x,y,z",
            b"a.c",
            b"left",
            b"right",
        ]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        assert!(
            !files
                .compiler
                .as_ref()
                .unwrap()
                .permits(b, PM, 16, 16, 1, b"left")
        );
        let next = files.exec_committed(b, 2, exec).unwrap();
        let grant = files.compiler.as_ref().unwrap();
        assert!(grant.runner);
        assert!(!grant.permits(b, PM, 16, 16, 1, b"left"));
        assert!(!grant.permits(next, PKG, 16, 16, 1, b"left"));
        for name in [b"left".as_slice(), b"right"] {
            disk.borrow_mut().expected_name = name;
            let fd = file_request(&mut files, next, 16, 16, 65, name);
            assert!(fd >= 0, "{fd}");
            assert_eq!(file_request(&mut files, next, 2, fd as u64, 0, b"123"), 3);
            assert_eq!(file_request(&mut files, next, 5, fd as u64, 0, b""), 0);
        }
        for (i, name) in [b"x".as_slice(), b"y", b"z"].into_iter().enumerate() {
            {
                let mut disk = disk.borrow_mut();
                disk.expected_name = name;
                disk.exists = false;
            }
            let fd = file_request(&mut files, next, 16, 16, 30 | 64 | (0o600 << 16), name);
            assert!(fd >= 0, "{fd}");
            let (_, opened, _) = files.handle(1, fd as u64).unwrap();
            assert!(!opened.read && opened.write && !opened.append && opened.physical.is_some());
            assert_eq!(file_request(&mut files, next, 17, fd as u64, 0, b"ok\n"), 3);
            assert_eq!(disk.borrow().code, b"ok\n");
            assert_eq!(file_request(&mut files, next, 5, fd as u64, 0, b""), 0);
            let before = disk.borrow().operations.len();
            assert_eq!(file_request(&mut files, next, 16, 16, 30 | (0o600 << 16), name), -13);
            assert_eq!(disk.borrow().operations.len(), before);
            assert_eq!(files.compiler.as_ref().unwrap().created, (1 << (i + 1)) - 1);
        }
        assert_eq!(disk.borrow().operations.iter().filter(|&&(op, _)| op == 7).count(), 3);
        assert!(!disk.borrow().operations.iter().any(|&(op, _)| op == 9));
        files.settle(next).unwrap();
        assert!(files.compiler.is_none());
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn runner_output_denials_precede_storage_and_failed_creates_cannot_replay() {
        let (mut files, disk, b, _) = runner_files();
        let args = command_arguments(&[
            b"/bin/run",
            b"--read=input",
            b"--create=output,other",
            b"a.c",
        ]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        let flags = 30 | (0o600 << 16);
        let before = disk.borrow().operations.len();
        for (op, dir, flags, name) in [
            (16, 16, 1, b"output".as_slice()),
            (16, 16, 2, b"output"), (16, 16, 22 | (0o600 << 16), b"output"),
            (16, 16, 14 | (0o600 << 16), b"output"), (16, 16, flags | 1, b"output"),
            (16, 16, flags | 32, b"output"), (16, 16, flags | 128, b"output"),
            (16, 16, 30 | (0o644 << 16), b"output"), (16, 16, flags, b"input"),
            (16, 16, flags, b"missing"), (16, 16, flags, b"/home/output"),
            (16, 16, flags, b"./output"), (16, 0, flags, b"output"),
            (19, 16, 0o600, b"output"), (20, 16, 0, b"output"),
            (10, 0, 0, b"output"),
        ] {
            assert_eq!(file_request(&mut files, next, op, dir, flags, name), -13);
        }
        assert_eq!(disk.borrow().operations.len(), before);
        assert_eq!(files.compiler.as_ref().unwrap().created, 0);
        disk.borrow_mut().expected_name = b"output";
        let original = disk.borrow().code.clone();
        assert_eq!(file_request(&mut files, next, 16, 16, flags, b"output"), -17);
        assert_eq!(disk.borrow().code, original);
        assert!(!disk.borrow().operations.iter().any(|&(op, _)| matches!(op, 7 | 9)));
        let before = disk.borrow().operations.len();
        disk.borrow_mut().exists = false;
        assert_eq!(file_request(&mut files, next, 16, 16, flags, b"output"), -13);
        assert_eq!(disk.borrow().operations.len(), before);
        disk.borrow_mut().expected_name = b"input";
        assert_eq!(file_request(&mut files, next, 16, 16, 1, b"input"), -2);
        disk.borrow_mut().expected_name = b"other";
        disk.borrow_mut().exists = true;
        disk.borrow_mut().kind = 1;
        assert_eq!(file_request(&mut files, next, 16, 16, flags, b"other"), -17);
        assert_eq!(files.compiler.as_ref().unwrap().created, 3);
        let before = disk.borrow().operations.len();
        assert_eq!(file_request(&mut files, next, 16, 16, flags, b"other"), -13);
        assert_eq!(disk.borrow().operations.len(), before);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn runner_malformed_lists_never_observe_storage_and_uncertain_create_is_consumed() {
        let (mut files, disk, b, _) = runner_files();
        let before = disk.borrow().operations.len();
        for options in [
            vec![b"--read=a,a".as_slice()], vec![b"--create=x,x".as_slice()],
            vec![b"--read=input".as_slice(), b"--create=input"],
            vec![b"--create=x".as_slice(), b"--read=input"],
            vec![b"--read=".as_slice()], vec![b"--create=/home/x".as_slice()],
        ] {
            let mut args = vec![b"/bin/run".as_slice()];
            args.extend(options);
            args.push(b"a.c");
            assert!(
                files
                    .validate_file_exec(b, b"/bin/run", &command_arguments(&args), None)
                    .is_err()
            );
            assert!(files.compiler.is_none() && files.ticket.is_none());
        }
        assert_eq!(disk.borrow().operations.len(), before);
        let args = command_arguments(&[b"/bin/run", b"--create=output", b"a.c"]);
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        disk.borrow_mut().expected_name = b"output";
        disk.borrow_mut().close_error = -5;
        let mut request = [0; 64];
        request[..8].copy_from_slice(MAGIC);
        for (index, value) in [(1, 16), (2, next.map_generation), (3, 1), (4, 16), (5, 6), (6, 30 | (0o600 << 16))] {
            put(&mut request, index, value);
        }
        let mut workspace = [0; 4096];
        workspace[..6].copy_from_slice(b"output");
        // An uncertain physical close retires the connection before a FILE
        // reply can be delivered; it is not an ordinary errno reply.
        assert_eq!(files.prepare(next, &request, &mut workspace), Err(Error::Closed));
        assert!(files.cleanup().is_some());
        assert_eq!(files.compiler.as_ref().unwrap().created, 1);
        let before = disk.borrow().operations.len();
        assert_eq!(files.prepare(next, &request, &mut workspace), Err(Error::Closed));
        assert_eq!(disk.borrow().operations.len(), before);
        assert!(!disk.borrow().operations.iter().any(|&(op, _)| matches!(op, 7 | 9)));
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn runner_lists_retire_on_refusal_abort_and_uncertain_settlement_before_slot_reuse() {
        let args = command_arguments(&[b"/bin/run", b"--read=input", b"--create=output", b"a.c"]);
        for outcome in 0..3 {
            let (mut files, disk, b, _) = runner_files();
            let exec = files
                .validate_file_exec(b, b"/bin/run", &args, None)
                .unwrap();
            if outcome == 0 {
                files.exec_refused(b).unwrap();
            } else {
                let next = files.exec_committed(b, 2, exec).unwrap();
                assert!(files.fork_allowed(next).is_err());
                if outcome == 1 {
                    files.abort();
                } else {
                    disk.borrow_mut().close_error = -5;
                    assert!(files.settle(next).is_err());
                }
            }
            assert!(files.compiler.is_none());
        }
        let (mut files, disk, b, _) = runner_files();
        let exec = files
            .validate_file_exec(b, b"/bin/run", &args, None)
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        files.settle(next).unwrap();
        let reused = Binding { process_generation: 2, handle: 0xb0000203, map_generation: 3, ..b };
        files.views[1] = Some(reused);
        let before = disk.borrow().operations.len();
        assert_eq!(file_request(&mut files, reused, 16, 16, 1, b"input"), -13);
        assert_eq!(file_request(&mut files, reused, 16, 16, 30 | (0o600 << 16), b"output"), -13);
        assert_eq!(disk.borrow().operations.len(), before);
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn invalid_open_flags_are_rejected_before_any_storage_lookup() {
        let (mut source, disk) = source();
        for (flags, mode) in [(16, 0), (8, 0), (1 | 8, 0), (1 | 256, 0), (1, 0o1000)] {
            assert!(matches!(source.open(PM, b"a.c", flags, mode), Err(-22)));
        }
        assert!(disk.borrow().operations.is_empty());
    }

    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_file_grant_requires_committed_identity_and_exact_read_only_names() {
        let (mut files, disk, b, _) = runner_files();
        let exec = files
            .validate_file_exec(
                b,
                b"/bin/cc",
                &command_arguments(&[b"/bin/cc", b"a.c", b"defs.h"]),
                None,
            )
            .unwrap();
        assert!(!files.compiler.as_ref().unwrap().committed);
        assert!(
            !files
                .compiler
                .as_ref()
                .unwrap()
                .permits(b, PM, 16, 16, 1, b"a.c")
        );
        let next = files.exec_committed(b, 2, exec).unwrap();
        assert!(files.compiler.as_ref().unwrap().committed);
        assert_eq!(files.compiler.as_ref().unwrap().binding, next);
        let before = disk.borrow().operations.len();
        for (op, dir, flags, path) in [
            (16, 16, 1, b"other.c".as_slice()),
            (16, 16, 2, b"a.c"),
            (16, 16, 3, b"a.c"),
            (16, 16, 5, b"a.c"),
            (16, 16, 1, b"/home/a.c"),
            (16, 16, 1, b"./a.c"),
            (16, 0, 1, b"a.c"),
            (1, 0, 0, b"a.c"),
            (10, 0, 0, b"a.c"),
        ] {
            assert_eq!(file_request(&mut files, next, op, dir, flags, path), -13);
        }
        assert_eq!(disk.borrow().operations.len(), before);
        assert!(file_request(&mut files, next, 16, 16, 65, b"a.c") >= 0);
        assert_eq!(files.compiler.as_ref().unwrap().lengths[..2], [3, 6]);
        files.settle(next).unwrap();
        assert!(files.compiler.is_none());
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compile_only_grants_inputs_without_granting_the_flag_or_output_name() {
        let (mut files, disk, b, _) = runner_files();
        let exec = files
            .validate_file_exec(
                b,
                b"/bin/cc",
                &command_arguments(&[b"/bin/cc", b"-c", b"a.c", b"defs.h"]),
                None,
            )
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        let grant = files.compiler.as_ref().unwrap();
        assert_eq!(grant.lengths[..3], [3, 6, 0]);
        let before = disk.borrow().operations.len();
        for name in [b"-c".as_slice(), b"a.o", b"other.h"] {
            assert_eq!(file_request(&mut files, next, 16, 16, 1, name), -13);
        }
        assert_eq!(disk.borrow().operations.len(), before);
        assert!(file_request(&mut files, next, 16, 16, 1, b"a.c") >= 0);
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_output_grant_is_exact_and_consumed_before_replacement_validation() {
        let (mut files, disk, b, _) = runner_files();
        let exec = files
            .validate_file_exec(
                b,
                b"/bin/cc",
                &command_arguments(&[b"/bin/cc", b"one.c", b"-o", b"app"]),
                None,
            )
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        let grant = files.compiler.as_ref().unwrap();
        let flags = 22 | (0o600 << 16);
        assert!(grant.permits(next, PM, 16, 16, flags, b"app"));
        for (binding, cwd, op, dir, flags, name) in [
            (b, PM, 16, 16, flags, b"app".as_slice()),
            (next, PKG, 16, 16, flags, b"app"),
            (next, PM, 1, 16, flags, b"app"),
            (next, PM, 16, 0, flags, b"app"),
            (next, PM, 16, 16, 22, b"app"),
            (next, PM, 16, 16, flags | 1, b"app"),
            (next, PM, 16, 16, flags, b"/home/app"),
            (next, PM, 16, 16, flags, b"./app"),
            (next, PM, 16, 16, flags, b"other"),
            (next, PM, 16, 16, 1, b"app"),
        ] {
            assert!(!grant.permits(binding, cwd, op, dir, flags, name));
        }
        // This fixture's existing bytes are a legacy executable, so a named
        // output cannot replace them. Consumption precedes the storage read.
        disk.borrow_mut().expected_name = b"app";
        assert_eq!(file_request(&mut files, next, 16, 16, flags, b"app"), -13);
        assert!(files.compiler.as_ref().unwrap().output_opened);
        let before = disk.borrow().operations.len();
        assert_eq!(file_request(&mut files, next, 16, 16, flags, b"app"), -13);
        assert_eq!(disk.borrow().operations.len(), before);
        assert!(
            !disk
                .borrow()
                .operations
                .iter()
                .any(|&(op, _)| matches!(op, 7 | 9))
        );
    }
    #[cfg(fs_development_cc)]
    fn object_bytes() -> Vec<u8> {
        let mut bytes = vec![0; 33];
        bytes[..8].copy_from_slice(b"AETO0001");
        bytes[8] = 1;
        bytes[20] = 1;
        bytes[22] = 1;
        bytes[24] = 1;
        bytes[32] = 0xc3;
        let hash = bytes[8..28]
            .iter()
            .chain(&bytes[32..])
            .fold(2166136261u32, |h, b| {
                (h ^ u32::from(*b)).wrapping_mul(16777619)
            });
        bytes[28..32].copy_from_slice(&hash.to_le_bytes());
        bytes
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_creates_and_replaces_only_its_explicit_build_output() {
        for existing in [false, true] {
            let (mut files, disk, b, fd) = runner_files();
            files.descriptions.close_in(1, i32::from(fd)).unwrap();
            let code = object_bytes();
            {
                let mut disk = disk.borrow_mut();
                disk.expected_name = b"one.o";
                disk.exists = existing;
                disk.code = code.clone();
                disk.size = code.len() as u64;
            }
            let exec = files
                .validate_file_exec(
                    b,
                    b"/bin/cc",
                    &command_arguments(&[b"/bin/cc", b"-c", b"a.c", b"-o", b"one.o"]),
                    None,
                )
                .unwrap();
            let next = files.exec_committed(b, 2, exec).unwrap();
            let flags = 22 | (0o600 << 16);
            let fd = file_request(&mut files, next, 16, 16, flags, b"one.o");
            assert!(fd >= 0, "{fd}");
            let (_, output, _) = files.handle(1, fd as u64).unwrap();
            assert!(!output.read && output.write && output.physical.is_some());
            assert_eq!(files.descriptions.source.info(output.node).size, 0);
            assert_eq!(
                disk.borrow()
                    .operations
                    .iter()
                    .filter(|&&(op, _)| op == 7)
                    .count(),
                usize::from(!existing)
            );
            assert_eq!(
                disk.borrow()
                    .operations
                    .iter()
                    .filter(|&&(op, _)| op == 19)
                    .count(),
                usize::from(existing)
            );
            assert!(!disk.borrow().operations.iter().any(|&(op, _)| op == 9));
            let before = disk.borrow().operations.len();
            assert_eq!(file_request(&mut files, next, 16, 16, flags, b"one.o"), -13);
            assert_eq!(disk.borrow().operations.len(), before);
            files.settle(next).unwrap();
            assert!(files.compiler.is_none());
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_replacement_refuses_live_aliases_read_failures_and_uncertain_close() {
        for failure in 0..3 {
            let (mut source, disk, _) = runner_source();
            let code = object_bytes();
            {
                let mut disk = disk.borrow_mut();
                disk.expected_name = b"one.o";
                disk.code = code.clone();
                disk.size = code.len() as u64;
                if failure == 1 {
                    disk.read_error = -5;
                }
                if failure == 2 {
                    disk.close_error = -5;
                }
            }
            source.leaves[0].set(b"one.o");
            source.leaves[0].size = code.len() as u64;
            source.leaves[0].opens = u8::from(failure == 0);
            assert_eq!(
                source.compiler_output(PM, b"one.o"),
                Err(if failure == 0 { -16 } else { -5 })
            );
            assert!(
                !disk
                    .borrow()
                    .operations
                    .iter()
                    .any(|&(op, _)| matches!(op, 7 | 9))
            );
            assert!(source.image[..LIMIT].iter().all(|&byte| byte == 0));
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn replacement_requires_complete_matching_build_artifacts() {
        let object = object_bytes();
        assert!(build_artifact(b"one.o", &object));
        assert!(!build_artifact(b"app", &object));
        assert!(!build_artifact(b"lib.a", &object));
        let mut bad = object.clone();
        bad[32] ^= 1;
        assert!(!build_artifact(b"one.o", &bad));
        assert!(!build_artifact(b"one.o", &object[..32]));
        let mut archive =
            b"!<arch>\none.o/          0           0     0     100644  33        `\n".to_vec();
        archive.extend_from_slice(&object);
        archive.push(b'\n');
        assert!(build_artifact(b"lib.a", &archive));
        assert!(!build_artifact(b"one.o", &archive));
        archive.pop();
        assert!(!build_artifact(b"lib.a", &archive));
        archive.push(b'\n');
        archive[8] = b'/';
        assert!(!build_artifact(b"lib.a", &archive));
        for bytes in [
            b"".as_slice(),
            b"text data",
            b"AETO0001",
            b"AETC0003",
            b"!<arch>\n",
        ] {
            for name in [b"one.o".as_slice(), b"lib.a", b"app"] {
                assert!(!build_artifact(name, bytes));
            }
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_grant_is_erased_after_refused_exec_and_never_shared_by_slot_reuse() {
        let (mut files, _, b, _) = runner_files();
        files
            .validate_file_exec(
                b,
                b"/bin/cc",
                &command_arguments(&[b"/bin/cc", b"a.c"]),
                None,
            )
            .unwrap();
        files.exec_refused(b).unwrap();
        assert!(files.compiler.is_none());
        let exec = files
            .validate_file_exec(
                b,
                b"/bin/cc",
                &command_arguments(&[b"/bin/cc", b"a.c"]),
                None,
            )
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        let grant = files.compiler.as_ref().unwrap();
        assert!(!grant.permits(b, PM, 16, 16, 1, b"a.c"));
        assert!(!grant.permits(next, PKG, 16, 16, 1, b"a.c"));
        files.abort();
        assert!(files.compiler.is_none());
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_grant_cannot_open_directories_and_retires_before_uncertain_settlement() {
        let (mut files, disk, b, _) = runner_files();
        let exec = files
            .validate_file_exec(
                b,
                b"/bin/cc",
                &command_arguments(&[b"/bin/cc", b"a.c"]),
                None,
            )
            .unwrap();
        let next = files.exec_committed(b, 2, exec).unwrap();
        disk.borrow_mut().kind = 1;
        assert_eq!(file_request(&mut files, next, 16, 16, 1, b"a.c"), -5);
        assert_eq!(disk.borrow().operations.last(), Some(&(3, 4)));
        disk.borrow_mut().close_error = -5;
        assert!(files.settle(next).is_err());
        assert!(files.compiler.is_none());
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn removal_controls_are_unavailable_to_children() {
        let (mut files, disk, child, _) = runner_files();
        let before = disk.borrow().operations.len();
        for path in [b"/dev/pkg/remove/freq".as_slice(), b"/dev/pkg/recover/freq"] {
            assert_eq!(file_request(&mut files, child, 1, 0, 0, path), -13);
            assert_eq!(file_request(&mut files, child, 16, 16, 1, path), -13);
        }
        assert_eq!(disk.borrow().operations.len(), before);
    }
    #[cfg(fs_development_cc)]
    #[test]
    fn compiler_tools_are_virtual_and_toybox_controls_are_hidden() {
        let (mut source, disk) = source();
        assert_eq!(source.resolve(PM, b"/bin/cc"), Ok(CC_COMMAND));
        assert_eq!(source.resolve(PM, b"/bin/run"), Ok(RUN_COMMAND));
        for (path, node) in [
            (b"/dev/pkg/remove/freq".as_slice(), LOCAL_WITHDRAW),
            (b"/dev/pkg/recover/freq", LOCAL_RECOVER),
        ] {
            assert_eq!(source.resolve(PM, path), Ok(node));
            assert!(matches!(source.open(PM, path, 2, 0), Err(-13)));
            assert!(matches!(source.open(PM, path, 129, 0), Err(-20)));
        }
        for path in [
            b"/dev/pkg/toybox-dev/import".as_slice(),
            b"/dev/pkg/toybox-dev/list",
            b"/dev/pkg/toybox-dev/verify",
            b"/dev/pkg/remove/bytecount",
            b"/dev/pkg/recover/make",
            b"/dev/pkg/remove/../name",
            b"/dev/pkg/recover/",
            b"/pkg/grep",
            b"/pkg/cut",
        ] {
            assert_eq!(source.resolve(PM, path), Err(-2));
        }
        for package in [Package::Cc, Package::Runner, Package::ToyboxDev] {
            assert_eq!(source.begin_install(package), Err(Error::Remote(-13)));
        }
        assert!(disk.borrow().operations.is_empty());
    }
    #[test]
    fn home_metadata_observes_real_times_and_closes_only_temporary_leases() {
        let (mut source, disk) = source();
        let expected = source.metadata(BASE);
        let raw = source.raw_metadata(BASE, None).unwrap();
        assert_eq!(&raw[..48], &expected[..48]);
        assert_eq!(&raw[48..], &disk.borrow().raw[48..]);
        assert_eq!(disk.borrow().operations, [(1, 2), (12, 3), (3, 3)]);

        let held = source
            .client
            .lookup(source.client.home().unwrap(), b"a.c", 18)
            .unwrap();
        disk.borrow_mut().operations.clear();
        put(&mut disk.borrow_mut().raw, 8, 201);
        assert_eq!(
            word(&source.raw_metadata(BASE, Some(held.handle)).unwrap(), 8),
            201
        );
        assert_eq!(disk.borrow().operations, [(12, 4)]);
        disk.borrow_mut().operations.clear();
        disk.borrow_mut().metadata_error = -13;
        assert_eq!(source.raw_metadata(BASE, Some(held.handle)), Err(-13));
        assert_eq!(disk.borrow().operations, [(12, 4)]);
        source.client.close(held.handle).unwrap();
    }
    #[test]
    fn home_metadata_rejects_invalid_observations_and_retains_close_failures() {
        for (index, value) in [
            (0, 4),
            (1, 0o40700),
            (2, 0),
            (3, 0),
            (4, 0),
            (5, 1),
            (7, 1_000_000_000),
            (9, 1_000_000_000),
            (11, 1_000_000_000),
            (13, 1_000_000_000),
        ] {
            let (mut source, disk) = source();
            put(&mut disk.borrow_mut().raw, index, value);
            assert_eq!(source.raw_metadata(BASE, None), Err(-5));
            assert_eq!(disk.borrow().operations.last(), Some(&(3, 3)));
        }
        for code in [-13, -5] {
            let (mut source, disk) = source();
            disk.borrow_mut().metadata_error = code;
            assert_eq!(source.raw_metadata(BASE, None), Err(code));
            assert!(disk.borrow().operations.last() == Some(&(3, 3)) || disk.borrow().closed == 1);
        }
        for (kind, size) in [(1, 3), (2, 4)] {
            let (mut source, disk) = source();
            disk.borrow_mut().kind = kind;
            disk.borrow_mut().size = size;
            assert_eq!(source.raw_metadata(BASE, None), Err(-5));
            assert_eq!(disk.borrow().operations.last(), Some(&(3, 3)));
        }
        let (mut source, disk) = source();
        disk.borrow_mut().close_error = -13;
        assert_eq!(source.raw_metadata(BASE, None), Err(-13));
        assert_eq!(disk.borrow().closed, 1);
    }
    #[test]
    fn virtual_metadata_never_opens_a_physical_lease() {
        let (mut source, disk) = source();
        for node in [ROOT, PM, PKG, TERM, RC, WC_COMMAND, MAKE_COMMAND] {
            assert_eq!(source.raw_metadata(node, None), Ok(source.metadata(node)));
        }
        assert!(disk.borrow().operations.is_empty());
    }
}

#[cfg(all(test, fs_development_desktop))]
mod desktop_controls {
    use super::*;
    #[test]
    fn result_files_have_only_status_bytes_and_do_not_overlap_home_nodes() {
        assert_eq!(BASE, if cfg!(fs_development_cc) { 66 } else { 24 });
        for (i, value) in [b"0\n".as_slice(), b"130\n", b"1\n", b"2\n"].iter().enumerate() {
            let node = BASE - 4 + i as u8;
            assert!(!project(node) && !import_node(node));
            assert_eq!(contents(node), *value);
        }
        assert!(contents(RC).windows(b"desktop()".len()).any(|p| p == b"desktop()"));
    }
}

#[cfg(all(test, native_rescue_dirs))]
mod rescue_directory_tests {
    extern crate std;
    use super::*;
    use std::{boxed::Box, cell::RefCell, collections::VecDeque, rc::Rc};
    #[cfg(native_rescue_select)]
    use std::vec::Vec;
    use filesystem_service::{Message, MAGIC};
    struct Disk {
        #[cfg(native_rescue_select)]
        listing: Vec<Vec<u8>>,
        #[cfg(native_rescue_select)]
        entry_kind: u8,
        exists: bool, size: u64, lookup_parent: u64, mode: u64, uid: u64, kind: u64, next: u64, body: u64, queue: VecDeque<Message>, modes: usize, mutations: usize, closes: usize }
    struct Wire(Rc<RefCell<Disk>>);
    fn reply() -> Message { let mut r = [0;64]; r[..8].copy_from_slice(MAGIC); put(&mut r,2,1); r }
    fn completed() -> Message { let mut r=reply(); put(&mut r,4,1); put(&mut r,6,2); r }
    impl Channel for Wire {
        fn send(&mut self, request: &Message) -> Result<(), i64> {
            let mut d=self.0.borrow_mut();
            if d.body != 0 {
                let child=&request[..4]==b"file";
                if child { assert!(cfg!(native_rescue_backup));assert!(d.lookup_parent>=3);assert!(request[4..].iter().all(|b|*b==0)); }
                else { assert_eq!(&request[..3],b"dir"); assert!(request[3..].iter().all(|b| *b==0)); }
                let op=d.body; d.body=0;
                if op==1 {
                    let mut r=reply(); if d.exists { put(&mut r,3,d.next); put(&mut r,4,if child {2}else{d.kind}); put(&mut r,5,if child {4}else{d.size}); d.next+=1; }
                    else { put(&mut r,1,(-2i64) as u64); }
                    d.queue.push_back(r);
                } else {
                    assert!(op==10 || op==11); d.exists=op==10; if op==10 {d.mode=0o700;}
                    d.mutations+=1; d.queue.push_back(completed());
                }
                return Ok(());
            }
            match word(request,1) {
                1 => { assert!(matches!(word(request,4),18|19|20) || cfg!(native_rescue_backup) && word(request,4)==31);d.lookup_parent=word(request,3); d.body=1; }
                3 => { d.closes+=1; d.queue.push_back(reply()); }
                10 | 11 => { assert_eq!(word(request,3),2); d.body=word(request,1); }
                12 => {
                    let mut r=reply(); put(&mut r,5,112);put(&mut r,6,100);put(&mut r,7,1);d.queue.push_back(r);
                    let mut raw=[0;112];for (i,v) in [d.size,if d.kind==1 {0o40000|d.mode}else{0o100000|d.mode},2,d.uid,1000,0].into_iter().enumerate(){put(&mut raw,i,v);}
                    for at in [0,64] {let mut chunk=[0;64];let n=(112-at).min(64);chunk[..n].copy_from_slice(&raw[at..at+n]);d.queue.push_back(chunk);}
                }
                #[cfg(native_rescue_select)]
                15 => {
                    let mut listing=Vec::from((d.listing.len() as u64).to_le_bytes());
                    for name in &d.listing {
                        listing.extend_from_slice(&(name.len() as u16).to_le_bytes());
                        listing.extend_from_slice(&[d.entry_kind,0]); listing.extend_from_slice(name);
                    }
                    let mut r=reply();put(&mut r,5,listing.len() as u64);d.queue.push_back(r);
                    for part in listing.chunks(64) {let mut frame=[0;64];frame[..part.len()].copy_from_slice(part);d.queue.push_back(frame);}
                }
                16 => { assert!(matches!(word(request,4),0o700|0o755)); d.mode=word(request,4);d.modes+=1;d.queue.push_back(completed()); }
                op => panic!("unexpected directory opcode {op}"),
            }
            Ok(())
        }
        fn receive(&mut self, out:&mut Message)->Result<(),i64>{*out=self.0.borrow_mut().queue.pop_front().ok_or(-5i64)?;Ok(())}
        fn close(&mut self)->[i64;2]{[0;2]}
    }
    fn fixture(mode:u64)->(Box<Files<Wire>>,Rc<RefCell<Disk>>){
        let mut d=Disk{
            #[cfg(native_rescue_select)]
            listing:Vec::new(),
            #[cfg(native_rescue_select)]
            entry_kind:8,
            exists:true,size:2,lookup_parent:2,mode,uid:1000,kind:1,next:3,body:0,queue:VecDeque::new(),modes:0,mutations:0,closes:0};
        for token in [1,2]{let mut r=reply();put(&mut r,3,token);put(&mut r,4,1);put(&mut r,5,2);d.queue.push_back(r);}
        let state=Rc::new(RefCell::new(d));let mut reference=Box::new([0;1024]);reference[..8].copy_from_slice(b"AERSET01");
        let payload=rescue_set_payload(Box::leak(reference),8).unwrap();let mut slot=Box::new(MaybeUninit::<Files<Wire>>::uninit());
        Files::connect_in_place(&mut slot,Wire(state.clone()),1,payload).unwrap();
        // SAFETY: the two genuine Client greetings initialized all fields.
        let mut files=unsafe{slot.assume_init()};files.cold(&mut[0;4096],rescue_set_caches()).unwrap();(files,state)
    }
    #[test]
    fn directory_modes_are_actual_owned_metadata_and_mutate_only_the_directory(){
        let(mut f,d)=fixture(0o755);let s=&mut f.descriptions.source;
        let node=s.resolve(PM,b"/home/dir").unwrap();assert!(s.is_directory(node));
        assert_eq!(word(&s.raw_metadata(node,None).unwrap(),1),0o40755);
        assert!(matches!(s.open(PM,b"/home/dir",1,0),Err(-21)));
        s.chmod_directory(PM,b"/home/dir",0o700).unwrap();assert_eq!(d.borrow().mode,0o700);
        assert_eq!(word(&s.raw_metadata(node,None).unwrap(),1),0o40700);
        s.chmod_directory(PM,b"/home/dir",0o755).unwrap();assert_eq!(d.borrow().modes,2);
        assert!(s.chmod_directory(PM,b"/home/dir",0o777).is_err());
        assert!(s.chmod_directory(PM,b"/home/other/sub",0o700).is_err());
        assert!(s.unlink(PM,b"/home/dir",false).is_err());
        s.unlink(PM,b"/home/dir",true).unwrap();assert!(!d.borrow().exists);
        s.mkdir(PM,b"/home/dir").unwrap();assert_eq!(d.borrow().mode,0o700);assert!(d.borrow().exists);
        assert_eq!(d.borrow().mutations,2);assert!(d.borrow().queue.is_empty());
        let mut cached=Leaf::EMPTY;cached.dir_mode=0o700;cached.set(b"regular");assert_eq!(cached.dir_mode,0);
    }
    #[cfg(native_rescue_backup)]
    #[test]
    fn backup_parent_is_held_private_and_closed_after_child_lookup(){
        let(mut f,d)=fixture(0o700);d.borrow_mut().size=3;
        let node=f.descriptions.source.resolve(PM,b"/home/dir/file").unwrap();assert!(!f.descriptions.source.is_directory(node));
        assert_eq!(d.borrow().closes,2);assert_eq!(d.borrow().mutations,0);assert!(d.borrow().queue.is_empty());
        for mode in [0o700,0o755]{let(mut f,d)=fixture(mode);d.borrow_mut().size=3;
            if mode==0o700 {
                let node=f.descriptions.source.resolve(PM,b"/home/dir").unwrap();assert_eq!(word(&f.descriptions.source.raw_metadata(node,None).unwrap(),0),3);
                assert_eq!(f.descriptions.source.chmod_directory(PM,b"/home/dir",0o755),Err(-39));
                assert_eq!(f.descriptions.source.unlink(PM,b"/home/dir",true),Err(-39));assert_eq!(d.borrow().modes,0);assert_eq!(d.borrow().mutations,0);
            }else{assert!(f.descriptions.source.resolve(PM,b"/home/dir/file").is_err());assert_eq!(d.borrow().closes,1);}
        }
        for unowned in [false,true]{let(mut f,d)=fixture(0o700);if unowned{d.borrow_mut().uid=2000;}else{d.borrow_mut().kind=2;}
            assert!(f.descriptions.source.resolve(PM,b"/home/dir/file").is_err());assert_eq!(d.borrow().closes,1);assert_eq!(d.borrow().mutations,0);
        }
    }

    #[cfg(native_rescue_select)]
    #[test]
    fn selected_directory_is_held_private_and_validated_before_short_reads() {
        let (mut f, d) = fixture(0o700);
        { let mut disk = d.borrow_mut(); disk.size = 4; disk.listing = [b"alpha".to_vec(), b"beta".to_vec()].to_vec(); }
        let s = &mut f.descriptions.source;
        let opened = s.open(PM, b"/home/dir", 193, 0).unwrap();
        assert!(s.is_directory(opened.node));
        assert!(matches!(s.open(PM, b"/home/dir", 193, 0), Err(-16)));
        let mut out = [0; 24];
        assert_eq!(s.getdents_held(opened.node, opened.physical.unwrap(), 0, &mut out), Ok((24, 1)));
        assert_eq!(&out[19..21], b".\0");
        let mut rest = [0; 128];
        let (n, next) = s.getdents_held(opened.node, opened.physical.unwrap(), 1, &mut rest).unwrap();
        assert_eq!(next, 4);
        assert!(rest[..n].windows(5).any(|w| w == b"alpha"));
        assert!(rest[..n].windows(4).any(|w| w == b"beta"));
        assert_eq!(s.getdents_held(opened.node, opened.physical.unwrap(), next, &mut rest), Ok((0, next)));
        d.borrow_mut().listing[0] = b".hidden".to_vec();
        out.fill(0xa5);
        assert!(s.getdents_held(opened.node, opened.physical.unwrap(), 0, &mut out).is_err());
        assert_eq!(out, [0xa5; 24]);
        Store::close(s, opened).unwrap(); assert_eq!(s.info(opened.node).opens, 0);
        let (mut f, _) = fixture(0o755);
        assert!(matches!(f.descriptions.source.open(PM, b"/home/dir", 193, 0), Err(-13)));
    }
    #[cfg(native_rescue_select)]
    #[test]
    fn full_parent_refuses_fifth_create_without_namespace_mutation() {
        let (mut f, d) = fixture(0o700); d.borrow_mut().size = 6;
        assert_eq!(f.descriptions.source.mutate_home(b"dir/file", true), Err(-28));
        assert_eq!(d.borrow().mutations, 0); assert_eq!(d.borrow().closes, 1);
        assert!(d.borrow().queue.is_empty());
    }

    #[test]
    fn directory_changes_refuse_files_and_unowned_objects_with_known_close(){
        for file in [false,true]{let(mut f,d)=fixture(0o700);if file{d.borrow_mut().kind=2;}else{d.borrow_mut().uid=2000;}
            assert!(f.descriptions.source.chmod_directory(PM,b"/home/dir",0o755).is_err());
            assert_eq!(d.borrow().modes,0);assert_eq!(d.borrow().mutations,0);assert_eq!(d.borrow().closes,1);
        }
    }
}

#[cfg(all(test, native_rescue_move))]
mod rescue_move_source_tests {
    extern crate std;
    use super::*;
    use filesystem_service::{Message, MAGIC};
    use std::{boxed::Box, cell::RefCell, collections::{BTreeMap, VecDeque}, rc::Rc, vec::Vec};

    struct Disk {
        files: BTreeMap<Vec<u8>, u64>,
        directories: BTreeMap<Vec<u8>, u64>,
        handles: BTreeMap<u64, Vec<u8>>,
        queue: VecDeque<Message>,
        pending: Option<Message>,
        next: u64,
        renames: usize,
        rename_error: i64,
    }
    struct Wire(Rc<RefCell<Disk>>);
    fn reply() -> Message {
        let mut raw = [0; 64]; raw[..8].copy_from_slice(MAGIC); put(&mut raw, 2, 1); raw
    }
    fn child(parent: &[u8], name: &[u8]) -> Vec<u8> {
        let mut path = parent.to_vec();
        if !path.is_empty() { path.push(b'/'); }
        path.extend_from_slice(name); path
    }
    impl Channel for Wire {
        fn send(&mut self, raw: &Message) -> Result<(), i64> {
            let mut disk = self.0.borrow_mut();
            if let Some(header) = disk.pending.take() {
                let mut response = reply();
                let source = disk.handles[&word(&header, 3)].clone();
                match word(&header, 1) {
                    1 => {
                        let name = &raw[..word(&header, 5) as usize];
                        let path = child(&source, name);
                        let kind = if disk.directories.contains_key(&path) { 1 } else { 2 };
                        let size = if kind == 1 {
                            2 + disk.files.keys().filter(|p| p.starts_with(&[path.as_slice(), b"/"].concat())).count() as u64
                        } else { disk.files.get(&path).copied().unwrap_or(0) };
                        if !disk.directories.contains_key(&path) && !disk.files.contains_key(&path) {
                            put(&mut response, 1, (-2i64) as u64);
                        } else {
                            let token = disk.next; disk.next += 1;
                            disk.handles.insert(token, path);
                            put(&mut response, 3, token); put(&mut response, 4, kind); put(&mut response, 5, size);
                        }
                    }
                    17 => {
                        let n = word(&header, 5) as u32 as usize;
                        let m = (word(&header, 5) >> 32) as usize;
                        let token = u64::from_le_bytes(raw[..8].try_into().unwrap());
                        let from = child(&source, &raw[8..8+n]);
                        let to = child(&disk.handles[&word(&header, 4)], &raw[8+n..8+n+m]);
                        assert_eq!(disk.handles[&token], from);
                        assert!(!disk.files.contains_key(&to));
                        disk.renames += 1;
                        if disk.rename_error == 0 {
                            let size = disk.files.remove(&from).unwrap(); disk.files.insert(to.clone(), size);
                            disk.handles.insert(token, to);
                            put(&mut response, 4, 1); put(&mut response, 6, 2);
                        } else { put(&mut response, 1, disk.rename_error as u64); }
                    }
                    op => panic!("unexpected move body {op}"),
                }
                disk.queue.push_back(response); return Ok(());
            }
            match word(raw, 1) {
                1 => {
                    assert!(matches!(word(raw, 4), 18 | 31)); disk.pending = Some(*raw);
                }
                3 => {
                    assert!(disk.handles.remove(&word(raw, 3)).is_some()); disk.queue.push_back(reply());
                }
                12 => {
                    let path = disk.handles[&word(raw, 3)].clone();
                    let mode = disk.directories[&path];
                    let size = 2 + disk.files.keys().filter(|p| p.starts_with(&[path.as_slice(), b"/"].concat())).count() as u64;
                    let mut data = [0; 112];
                    for (i, value) in [size, 0o40000 | mode, 2, 1000, 1000, 0].into_iter().enumerate() { put(&mut data, i, value); }
                    let mut response = reply(); put(&mut response, 5, 112); put(&mut response, 6, 100); put(&mut response, 7, 1);
                    disk.queue.push_back(response);
                    for part in data.chunks(64) { let mut frame = [0; 64]; frame[..part.len()].copy_from_slice(part); disk.queue.push_back(frame); }
                }
                17 => disk.pending = Some(*raw),
                op => panic!("move attempted an ungranted or fallback operation {op}"),
            }
            Ok(())
        }
        fn receive(&mut self, raw: &mut Message) -> Result<(), i64> {
            *raw = self.0.borrow_mut().queue.pop_front().ok_or(-5i64)?; Ok(())
        }
        fn close(&mut self) -> [i64; 2] { [0; 2] }
    }
    fn fixture() -> (Box<Files<Wire>>, Rc<RefCell<Disk>>) {
        let mut disk = Disk {
            files: BTreeMap::from([(b"a/one".to_vec(), 17)]),
            directories: BTreeMap::from([(b"a".to_vec(), 0o700), (b"b".to_vec(), 0o700)]),
            handles: BTreeMap::from([(1, Vec::new()), (2, Vec::new())]),
            queue: VecDeque::new(), pending: None, next: 3, renames: 0, rename_error: 0,
        };
        for token in [1, 2] {
            let mut raw = reply(); put(&mut raw, 3, token); put(&mut raw, 4, 1); put(&mut raw, 5, 2); disk.queue.push_back(raw);
        }
        let state = Rc::new(RefCell::new(disk));
        let mut reference = Box::new([0; 1024]); reference[..8].copy_from_slice(b"AERSET01");
        let payload = rescue_set_payload(Box::leak(reference), 8).unwrap();
        let mut slot = Box::new(MaybeUninit::<Files<Wire>>::uninit());
        Files::connect_in_place(&mut slot, Wire(state.clone()), 1, payload).unwrap();
        // SAFETY: successful genuine Client greetings initialized all fields.
        let mut files = unsafe { slot.assume_init() };
        files.cold(&mut [0; 4096], rescue_set_caches()).unwrap(); (files, state)
    }
    #[test]
    fn held_rename_moves_once_within_and_across_parents_including_equal_basename() {
        for to in [b"/home/a/two".as_slice(), b"/home/b/two", b"/home/b/one"] {
            let (mut files, disk) = fixture();
            files.descriptions.source.rename(PM, b"/home/a/one", PM, to).unwrap();
            let disk = disk.borrow();
            assert_eq!(disk.files.get(&to[6..]), Some(&17)); assert!(!disk.files.contains_key(b"a/one".as_slice()));
            assert_eq!(disk.renames, 1); assert_eq!(disk.handles.len(), 2); assert!(disk.queue.is_empty());
        }
    }
    #[test]
    fn occupied_full_missing_mixed_and_nonprivate_moves_have_no_mutation_or_lease_leak() {
        for refusal in 0..6 {
            let (mut files, disk) = fixture();
            {
                let mut disk = disk.borrow_mut();
                match refusal {
                    0 => { disk.files.insert(b"b/one".to_vec(), 99); }
                    1 => { for name in [b"b/two", b"b/tri", b"b/fou", b"b/fiv"] { disk.files.insert(name.to_vec(), 99); } }
                    2 => { disk.files.clear(); }
                    3 => { disk.directories.insert(b"b".to_vec(), 0o755); }
                    4 => { disk.directories.remove(b"b".as_slice()); }
                    _ => (),
                }
            }
            let before = disk.borrow().files.clone();
            let to = if refusal == 5 { b"/home/flat".as_slice() } else { b"/home/b/one".as_slice() };
            let result = files.descriptions.source.rename(PM, b"/home/a/one", PM, to);
            assert_eq!(result, Err(match refusal { 0 => -17, 1 => -28, 2 | 4 => -2, _ => -13 }));
            let disk = disk.borrow(); assert_eq!(disk.files, before); assert_eq!(disk.renames, 0);
            assert_eq!(disk.handles.len(), 2); assert!(disk.queue.is_empty());
        }
    }
    #[test]
    fn reported_rename_failure_retires_without_fallback_or_speculative_close() {
        let (mut files, disk) = fixture(); disk.borrow_mut().rename_error = -13;
        let before = disk.borrow().files.clone();
        assert_eq!(files.descriptions.source.rename(PM, b"/home/a/one", PM, b"/home/b/one"), Err(-13));
        assert!(files.descriptions.source.client.cleanup().is_some());
        let disk = disk.borrow(); assert_eq!(disk.files, before); assert_eq!(disk.renames, 1);
        assert_eq!(disk.handles.len(), 5); assert!(disk.queue.is_empty());
    }
}
