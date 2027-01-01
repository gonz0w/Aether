// SPDX-License-Identifier: BSD-2-Clause
//! The immutable Owner pins the entire local distribution including the notice.
use super::*;
#[cfg(all(fs_development_disk, not(fs_development_make)))]
compile_error!("development disk requires the closed Make profile");
#[cfg(all(fs_development_choices, not(fs_development_disk)))]
compile_error!("development choices require the read-only Make disk profile");
#[cfg(all(fs_development_cc, any(not(fs_development_make), fs_development_disk)))]
compile_error!("development cc requires the embedded Make profile");

#[cfg(fs_development_disk)]
pub const MAKE_IMAGE_BYTES: usize = if cfg!(fs_development_choices) { 302960 } else { 296016 };
#[cfg(fs_development_disk)]
pub const MAKE_INSTALLED_BYTES: usize = if cfg!(fs_development_choices) { 352192 } else { 333141 };
#[cfg(fs_development_disk)]
pub const MAKE_DISK_BYTES: usize = if cfg!(fs_development_choices) { 688 * 512 } else { 333312 };
#[cfg(all(fs_development_disk, not(fs_development_choices)))]
const MAKE_DISK_DIGEST: [u8; 32] = [
    0x58, 0x66, 0xd4, 0x5b, 0x24, 0xed, 0x2f, 0x49, 0xf2, 0x5a, 0x19, 0x91, 0xeb, 0x0b, 0xfc, 0xb3,
    0x26, 0x79, 0xee, 0x6a, 0xcf, 0x5c, 0xd9, 0x5a, 0x23, 0xed, 0xdd, 0xf7, 0x16, 0x58, 0x5e, 0xd5,
];
#[cfg(all(fs_development_disk, not(fs_development_choices)))]
const MAKE_INSTALLED_DIGEST: [u8; 32] = [
    0x36, 0x2e, 0xbe, 0xa6, 0x74, 0x93, 0x09, 0xd0, 0x2b, 0xbb, 0x6f, 0x9a, 0x5e, 0x4d, 0xf9, 0x67,
    0xbb, 0x2a, 0x0c, 0x14, 0x11, 0xcf, 0xbd, 0xf2, 0xf7, 0x75, 0x4e, 0x16, 0x86, 0x70, 0xa4, 0x5e,
];
#[cfg(fs_development_choices)]
const MAKE_CHOICE_PINS: &[u8; 256] = include_bytes!(env!("AETHER_MAKE_CHOICES"));
#[cfg(fs_development_choices)]
const fn choice_pins_valid(pins: &[u8; 256]) -> bool {
    let mut i = 0;
    while i < 8 {
        let mut nonzero = false;
        let mut at = 0;
        while at < 32 {
            nonzero |= pins[i * 32 + at] != 0;
            at += 1;
        }
        if !nonzero { return false; }
        let mut j = 0;
        while j < i {
            let mut equal = true;
            let mut at = 0;
            while at < 32 {
                equal &= pins[i * 32 + at] == pins[j * 32 + at];
                at += 1;
            }
            if equal { return false; }
            j += 1;
        }
        i += 1;
    }
    true
}
#[cfg(fs_development_choices)]
const _: () = assert!(choice_pins_valid(MAKE_CHOICE_PINS));
#[cfg(fs_development_choices)]
fn choice_for_digest(digest: &[u8; 32], installed: bool) -> Option<u8> {
    MAKE_CHOICE_PINS.chunks_exact(64).position(|pins| {
        let offset = if installed { 32 } else { 0 };
        pins[offset..offset + 32] == digest[..]
    }).map(|index| index as u8)
}
#[derive(Clone, Copy)]
pub struct Payload<'a> {
    pub image: &'a [u8],
    pub installed: &'a [u8],
    pub wc_image: &'a [u8],
    pub tools_image: &'a [u8],
    pub tools_installed: &'a [u8],
    #[cfg(fs_development_cc)]
    pub runner_image: &'a [u8],
    #[cfg(fs_development_cc)]
    pub puff_sources: &'a [u8],
    #[cfg(fs_development_cc)]
    pub zlib_sources: &'a [u8],
    #[cfg(fs_development_cc)]
    pub runner_slot: usize,
    #[cfg(fs_development_cc)]
    pub runner_delta: usize,
    #[cfg(fs_development_make)]
    pub make_image: &'a [u8],
    #[cfg(fs_development_make)]
    pub make_installed: &'a [u8],
    pub wc_installed: &'a [u8],
    #[cfg(fs_development_choices)]
    pub make_choice: Option<u8>,
}
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Package {
    Bytecount,
    Wc,
    ToyboxDev,
    #[cfg(fs_development_cc)]
    Cc,
    #[cfg(fs_development_cc)]
    Runner,
    #[cfg(fs_development_make)]
    Make,
}
impl Package {
    fn names(self) -> (&'static [u8], &'static [u8]) {
        match self {
            Self::Bytecount => (b"bytecount", b"candidate"),
            Self::Wc => (b"wc", b"wc-candidate"),
            Self::ToyboxDev => (b"toybox-dev", b"toybox-dev-candidate"),
            #[cfg(fs_development_cc)]
            Self::Cc => (b"cc", b""),
            #[cfg(fs_development_cc)]
            Self::Runner => (b"run", b""),
            #[cfg(fs_development_make)]
            Self::Make => (b"make", b"make-candidate"),
        }
    }
}
#[repr(C, align(16))]
struct DigestState([u64; 16]);
unsafe extern "C" {
    fn aether_query_sha256_init(state: *mut DigestState);
    fn aether_query_sha256_update(state: *mut DigestState, input: *const u8, n: usize);
    fn aether_query_sha256_final(state: *mut DigestState, out: *mut [u8; 32]);
}
#[cfg(any(fs_development_disk, fs_development_cc, fs_installed_identity))]
struct Sha256(DigestState);
#[cfg(any(fs_development_disk, fs_development_cc, fs_installed_identity))]
impl Sha256 {
    fn new() -> Self {
        let mut state = DigestState([0; 16]);
        // SAFETY: unique aligned opaque state with the ABI's 128-byte capacity.
        unsafe { aether_query_sha256_init(&mut state) };
        Self(state)
    }
    fn update(&mut self, bytes: &[u8]) {
        // SAFETY: initialized state and immutable, disjoint readable bytes.
        unsafe { aether_query_sha256_update(&mut self.0, bytes.as_ptr(), bytes.len()) };
    }
    fn finish(mut self) -> [u8; 32] {
        let mut digest = [0; 32];
        // SAFETY: initialized exclusive state, consumed into disjoint output.
        unsafe { aether_query_sha256_final(&mut self.0, &mut digest) };
        digest
    }
}
#[cfg(fs_development_cc)]
pub(super) const ZLIB_SOURCE_PATHS: [&[u8]; 13] = [
    b"/src/inflate.c",
    b"/src/inftrees.c",
    b"/src/inffast.c",
    b"/src/adler32.c",
    b"/src/inftrees.h",
    b"/src/inflate.h",
    b"/src/inffast.h",
    b"/src/inffixed.h",
    b"/src/zutil.h",
    b"/src/config.h",
    b"/src/zpipe.c",
    b"/src/Makefile",
    b"/src/LICENSE",
];
#[cfg(fs_development_cc)]
pub(super) const ZLIB_SOURCE_OFFSETS: [usize; 14] = [
    0, 52247, 68919, 81901, 86940, 89943, 96626, 97048, 103016, 108553, 108675, 111451, 111965, 113296,
];
#[cfg(fs_development_cc)]
pub(super) const ZLIB_SOURCE_BYTES: usize = 113296;
#[cfg(fs_development_cc)]
fn source_suffix(raw: &[u8]) -> Result<(&[u8], &[u8]), Error> {
    if raw.is_empty() {
        return Ok((&[], &[]));
    }
    const PUFF_DIGEST: [u8; 32] = [
        0xc8, 0x8e, 0xbc, 0x77, 0xd6, 0x00, 0x94, 0xf6, 0xa1, 0xbf, 0x0f, 0x2a, 0x80, 0xdf,
        0xb4, 0xe8, 0x7c, 0xc1, 0x2a, 0xfa, 0x86, 0xa3, 0xb0, 0x82, 0x23, 0x31, 0x52, 0x4e,
        0x6c, 0x92, 0xa5, 0x50,
    ];
    const ZLIB_DIGEST: [u8; 32] = [
        0x52, 0xc3, 0x55, 0xf6, 0xe9, 0xbc, 0xc2, 0x50, 0xf5, 0x6b, 0x51, 0xd7, 0x23, 0x3b, 0xd1, 0x40,
        0x04, 0xd0, 0x93, 0x2b, 0x4c, 0x75, 0x75, 0xb0, 0x18, 0xfa, 0x11, 0x2c, 0x1a, 0x34, 0xab, 0x8e,
    ];
    let zlib = raw.len() == ZLIB_SOURCE_BYTES;
    let expected = if zlib { ZLIB_DIGEST } else if raw.len() == 44300 { PUFF_DIGEST } else {
        return Err(Error::Invalid);
    };
    let mut hash = Sha256::new();
    hash.update(raw);
    if hash.finish() != expected {
        return Err(Error::Invalid);
    }
    Ok(if zlib { (&[], raw) } else { (raw, &[]) })
}
impl<'a> Payload<'a> {
    pub fn verify_reference(raw: &[u8]) -> Result<(), Error> {
        let mut state = DigestState([0; 16]);
        let mut digest = [0; 32];
        // SAFETY: scalar SHA-256 ABI, unique aligned state and output,
        // immutable reference mapped for the complete checked length.
        unsafe {
            aether_query_sha256_init(&mut state);
            aether_query_sha256_update(&mut state, raw.as_ptr(), raw.len());
            aether_query_sha256_final(&mut state, &mut digest);
        }
        if &digest != include_bytes!(env!("AETHER_DEVELOPMENT_PIN")) {
            return Err(Error::Invalid);
        }
        Ok(())
    }

    pub fn parse(raw: &'a [u8], phase: u8) -> Result<Self, Error> {
        #[cfg(fs_development_disk)]
        {
            // SAFETY: this closed profile supplies its fixed immutable NX pages at this
            // fixed address, zero-filled when the optional media is absent.
            let disk =
                unsafe { core::slice::from_raw_parts(0xa58000 as *const u8, MAKE_DISK_BYTES) };
            Self::parse_with_disk(raw, phase, disk)
        }
        #[cfg(not(fs_development_disk))]
        Self::parse_reference(raw, phase)
    }
    fn parse_reference(raw: &'a [u8], phase: u8) -> Result<Self, Error> {
        if phase != 8
            || raw.len()
                > if cfg!(fs_development_cc) {
                    1020 * 1024
                } else if cfg!(all(fs_development_make, not(fs_development_disk))) {
                    768 * 1024
                } else {
                    344 * 1024
                }
        {
            return Err(Error::Invalid);
        }
        let (first, n) = envelope(raw, b"AEDEV001", 48 * 1024, 1286)?;
        let (second, wc_n) = envelope(&raw[first..], b"AEDEVWC1", 100 * 1024, 666)?;
        let at = first + second;
        #[cfg(not(fs_development_cc))]
        let (third, tools_n) = envelope(&raw[at..], b"AEDEVGC1", 196 * 1024, 18652)?;
        #[cfg(fs_development_cc)]
        let (third, tools_n, runner_image, runner_slot, runner_delta) = cc_envelope(&raw[at..])?;
        if tools_n
            > if cfg!(fs_development_cc) {
                320 * 1024
            } else {
                176 * 1024
            }
        {
            return Err(Error::Invalid);
        }
        let tools_end = at + third;
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        let (fourth, make_n) = make_envelope(&raw[tools_end..])?;
        #[cfg(all(fs_development_make, not(fs_development_disk)))]
        if !cfg!(fs_development_cc) && tools_end + fourth != raw.len() {
            return Err(Error::Invalid);
        }
        #[cfg(any(not(fs_development_make), fs_development_disk))]
        if tools_end != raw.len() {
            return Err(Error::Invalid);
        }
        #[cfg(fs_development_cc)]
        let (puff_sources, zlib_sources) = source_suffix(&raw[tools_end + fourth..])?;
        #[cfg(fs_development_cc)]
        if zlib_sources.is_empty() && raw.len() > 960 * 1024 {
            return Err(Error::Invalid);
        }
        Self::verify_reference(raw)?;
        Ok(Self {
            image: &raw[64..64 + n],
            installed: &raw[64..first],
            wc_image: &raw[first + 64..first + 64 + wc_n],
            wc_installed: &raw[first + 64..at],
            tools_image: &raw[at + 64..at + 64 + tools_n],
            tools_installed: if cfg!(fs_development_cc) {
                &[]
            } else {
                &raw[at + 64..tools_end]
            },
            #[cfg(fs_development_cc)]
            runner_image,
            #[cfg(fs_development_cc)]
            puff_sources,
            #[cfg(fs_development_cc)]
            zlib_sources,
            #[cfg(fs_development_cc)]
            runner_slot,
            #[cfg(fs_development_cc)]
            runner_delta,
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            make_image: &raw[tools_end + 64..tools_end + 64 + make_n],
            #[cfg(all(fs_development_make, not(fs_development_disk)))]
            make_installed: &raw[tools_end + 64..tools_end + fourth],
            #[cfg(fs_development_disk)]
            make_image: &[],
            #[cfg(fs_development_disk)]
            make_installed: &[],
            #[cfg(fs_development_choices)]
            make_choice: None,
        })
    }
    #[cfg(fs_development_disk)]
    pub fn parse_with_disk(raw: &'a [u8], phase: u8, disk: &'a [u8]) -> Result<Self, Error> {
        let mut payload = Self::parse_reference(raw, phase)?;
        if disk.len() != MAKE_DISK_BYTES {
            return Err(Error::Invalid);
        }
        if disk.iter().all(|&v| v == 0) {
            return Ok(payload);
        }
        #[cfg(not(fs_development_choices))]
        {
            let (end, n) = make_envelope(disk)?;
            if end != 64 + MAKE_INSTALLED_BYTES || n != MAKE_IMAGE_BYTES {
                return Err(Error::Invalid);
            }
            let mut hash = Sha256::new();
            hash.update(disk);
            if hash.finish() != MAKE_DISK_DIGEST {
                return Err(Error::Invalid);
            }
            payload.make_image = &disk[64..64 + n];
            payload.make_installed = &disk[64..end];
        }
        #[cfg(fs_development_choices)]
        {
            // Exact independent pins select the complete fixed medium. No length
            // or digest supplied by that medium grants admission.
            if &disk[..8] != b"AEDEVMC1" {
                return Err(Error::Invalid);
            }
            let mut hash = Sha256::new();
            hash.update(disk);
            let choice = choice_for_digest(&hash.finish(), false).ok_or(Error::Invalid)?;
            let mut hash = Sha256::new();
            hash.update(&disk[64..]);
            if choice_for_digest(&hash.finish(), true) != Some(choice) {
                return Err(Error::Invalid);
            }
            payload.make_image = &disk[64..64 + MAKE_IMAGE_BYTES];
            payload.make_installed = &disk[64..];
            payload.make_choice = Some(choice);
        }
        Ok(payload)
    }
    pub fn image_len(self, package: Package) -> usize {
        #[cfg(fs_development_disk)]
        if package == Package::Make {
            return MAKE_IMAGE_BYTES;
        }
        self.selected(package).0.len()
    }
    pub fn installed_len(self, package: Package) -> usize {
        #[cfg(fs_development_disk)]
        if package == Package::Make {
            return MAKE_INSTALLED_BYTES;
        }
        self.selected(package).1.len()
    }
    pub fn cache_len(self) -> usize {
        let size = self
            .image
            .len()
            .max(self.wc_image.len())
            .max(self.tools_image.len());
        #[cfg(fs_development_make)]
        let size = size.max(self.image_len(Package::Make));
        #[cfg(fs_development_cc)]
        let size = size.max(self.runner_image.len());
        size
    }
    pub fn selected(self, package: Package) -> (&'a [u8], &'a [u8]) {
        match package {
            Package::Bytecount => (self.image, self.installed),
            Package::Wc => (self.wc_image, self.wc_installed),
            Package::ToyboxDev => (
                if cfg!(fs_development_cc) {
                    &[]
                } else {
                    self.tools_image
                },
                self.tools_installed,
            ),
            #[cfg(fs_development_cc)]
            Package::Cc => (self.tools_image, &[]),
            #[cfg(fs_development_cc)]
            Package::Runner => (self.runner_image, &[]),
            #[cfg(fs_development_make)]
            Package::Make => (self.make_image, self.make_installed),
        }
    }
    pub fn phase(self) -> u8 {
        8
    }
}
pub struct Caches<'a>(pub &'a mut [u8]);
impl Caches<'static> {
    /// # Safety
    /// The selected kernel supplies this exclusive, zeroed NX mapping once.
    pub unsafe fn claim(payload: Payload<'_>) -> Result<Self, Error> {
        // SAFETY: the kernel sized this grant from the same checked descriptor.
        Ok(Self(unsafe {
            core::slice::from_raw_parts_mut(
                if cfg!(fs_development_make) {
                    0xb00000
                } else {
                    0x9c0000
                } as *mut u8,
                payload.cache_len(),
            )
        }))
    }
}
#[cfg(all(fs_development_make, any(not(fs_development_choices), test)))]
fn make_envelope(raw: &[u8]) -> Result<(usize, usize), Error> {
    let result = envelope(raw, b"AEDEVMA1", 352 * 1024, 35151)?;
    if !(64..=320 * 1024).contains(&result.1) {
        return Err(Error::Invalid);
    }
    Ok(result)
}
#[cfg(fs_development_cc)]
fn cc_envelope(raw: &[u8]) -> Result<(usize, usize, &[u8], usize, usize), Error> {
    let (end, compiler) = envelope(raw, b"AEDEVCC4", 480 * 1024, 26428)?;
    let field =
        |i: usize| u32::from_le_bytes(raw[8 + i * 4..12 + i * 4].try_into().unwrap()) as usize;
    let runner_len = field(2);
    if !(64..=320 * 1024).contains(&compiler)
        || !(65536..=160 * 1024).contains(&runner_len)
        || field(3) != 8
        || field(4) != 32
        || field(5) != 32
    {
        return Err(Error::Invalid);
    }
    let start = 64 + compiler + 26428;
    let runner = &raw[start..start + runner_len];
    let slot = u32::from_le_bytes(
        raw[start + runner_len..start + runner_len + 4]
            .try_into()
            .unwrap(),
    ) as usize;
    let delta = u32::from_le_bytes(
        raw[start + runner_len + 4..start + runner_len + 8]
            .try_into()
            .unwrap(),
    ) as usize;
    if slot < 64
        || slot.checked_add(65536).is_none_or(|n| n > runner.len())
        || runner[slot..slot + 65536].iter().any(|b| *b != 0)
        || !(65536..=65535 * 16).contains(&delta)
        || delta % 16 != 0
    {
        return Err(Error::Invalid);
    }
    Ok((end, compiler, runner, slot, delta))
}

#[cfg(fs_development_cc)]
pub(super) fn valid_native_code(raw: &[u8]) -> bool {
    if !(17..=65536).contains(&raw.len()) {
        return false;
    }
    let legacy = matches!(&raw[..8], b"AETC0001" | b"AETC0002");
    if !legacy && &raw[..8] != b"AETC0003" {
        return false;
    }
    let length = u16::from_le_bytes([raw[8], raw[9]]) as usize;
    let main = u16::from_le_bytes([raw[10], raw[11]]) as usize;
    if raw.len() != 16 + length {
        return false;
    }
    if legacy {
        if length == 0 || length > 4080 || main >= length {
            return false;
        }
    } else {
        if length < 9 {
            return false;
        }
        let field = |at| u16::from_le_bytes([raw[at], raw[at + 1]]) as usize;
        let text = field(16);
        let data = field(18);
        let bss = field(20);
        if text == 0
            || main >= text
            || length != 8 + text + data
            || data + bss > 65536
            || field(22) == 0
        {
            return false;
        }
    }
    let expected = u32::from_le_bytes(raw[12..16].try_into().unwrap());
    let checksum = raw[8..12]
        .iter()
        .chain(&raw[16..])
        .fold(2166136261u32, |hash, byte| {
            (hash ^ u32::from(*byte)).wrapping_mul(16777619)
        });
    checksum == expected
}

fn envelope(
    raw: &[u8],
    magic: &[u8; 8],
    limit: usize,
    notice: usize,
) -> Result<(usize, usize), Error> {
    if raw.len() < 64 || &raw[..8] != magic || raw[32..64].iter().any(|&v| v != 0) {
        return Err(Error::Invalid);
    }
    let lengths: [usize; 6] = core::array::from_fn(|i| {
        u32::from_le_bytes(raw[8 + i * 4..12 + i * 4].try_into().unwrap()) as usize
    });
    let size = lengths
        .iter()
        .try_fold(
            64usize,
            |n, &v| if v == 0 { None } else { n.checked_add(v) },
        )
        .ok_or(Error::Invalid)?;
    if size > limit || size > raw.len() || lengths[1] != notice {
        return Err(Error::Invalid);
    }
    Ok((size, lengths[0]))
}
impl<T: Channel> Source<T> {
    pub(super) fn load_package(
        &mut self,
        name: &[u8],
        package: Package,
        copy_image: bool,
    ) -> Result<(), Error> {
        self.read_package(
            name,
            package,
            copy_image,
            #[cfg(fs_installed_identity)]
            None,
        )
    }
    fn read_package(
        &mut self,
        name: &[u8],
        package: Package,
        copy_image: bool,
        #[cfg(fs_installed_identity)] mut identity: Option<&mut Sha256>,
    ) -> Result<(), Error> {
        #[cfg(fs_development_choices)]
        if package == Package::Make {
            self.make_verified = None;
        }
        #[cfg(fs_development_choices)]
        let mut verified = None;
        #[cfg(fs_development_cc)]
        if matches!(package, Package::ToyboxDev | Package::Cc | Package::Runner) {
            return Err(Error::Remote(-13));
        }
        let (_, installed) = self.payload.selected(package);
        let image_len = self.payload.image_len(package);
        let installed_len = self.payload.installed_len(package);
        #[cfg(fs_development_disk)]
        let mut hash = Sha256::new();
        let root = self.client.root()?;
        let entry = self.client.lookup(root, name, 18)?;
        let result = (|| {
            if entry.kind != Kind::File || entry.size != installed_len as u64 {
                return Err(Error::Remote(-8));
            }
            let mut start = 0;
            while start < installed_len {
                let wanted = (installed_len - start).min(self.workspace.len());
                let count =
                    self.client
                        .read(entry.handle, start as u64, wanted, &mut self.workspace)?;
                if count != wanted {
                    return Err(Error::Remote(-5));
                }
                #[cfg(fs_development_disk)]
                if package == Package::Make {
                    hash.update(&self.workspace[..count]);
                } else if installed[start..start + count] != self.workspace[..count] {
                    return Err(Error::Remote(-8));
                }
                #[cfg(not(fs_development_disk))]
                if installed[start..start + count] != self.workspace[..count] {
                    return Err(Error::Remote(-8));
                }
                #[cfg(fs_installed_identity)]
                if let Some(hash) = identity.as_mut() {
                    hash.update(&self.workspace[..count]);
                }
                let n = image_len.saturating_sub(start).min(count);
                if copy_image && n > 0 {
                    self.image[start..start + n].copy_from_slice(&self.workspace[..n]);
                }
                start += count;
            }
            #[cfg(all(fs_development_disk, not(fs_development_choices)))]
            if package == Package::Make && hash.finish() != MAKE_INSTALLED_DIGEST {
                return Err(Error::Remote(-8));
            }
            #[cfg(fs_development_choices)]
            if package == Package::Make {
                let choice = choice_for_digest(&hash.finish(), true).ok_or(Error::Remote(-8))?;
                if self.payload.make_choice.is_some() && self.payload.make_choice != Some(choice) {
                    return Err(Error::Remote(-8));
                }
                verified = Some(choice);
            }
            Ok(())
        })();
        let result = self.client.close(entry.handle).and(result);
        #[cfg(fs_development_choices)]
        if package == Package::Make && name == package.names().0 && result.is_ok() {
            self.make_verified = verified;
        }
        if result.is_err() && copy_image {
            self.image.fill(0);
        }
        result
    }
    #[cfg(fs_development_choices)]
    pub(super) fn make_verification(&self) -> &'static [u8] {
        match self.make_verified {
            Some(0) => b"verified make 4.4.1 vanilla\n",
            Some(1) => b"verified make 4.4.1 lean\n",
            Some(2) => b"verified make 4.4.1 docs\n",
            Some(3) => b"verified make 4.4.1 corrected\n",
            _ => b"",
        }
    }
    pub fn executable_for(&mut self, package: Package) -> Result<&[u8], Error> {
        self.image.fill(0);
        #[cfg(fs_development_cc)]
        if package == Package::Cc {
            let bytes = self.payload.tools_image;
            self.image[..bytes.len()].copy_from_slice(bytes);
            return Ok(&self.image[..bytes.len()]);
        }
        self.load_package(package.names().0, package, true)?;
        Ok(&self.image[..self.payload.image_len(package)])
    }
    #[cfg(fs_development_cc)]
    pub fn runner_for(&mut self, input: Open) -> Result<&[u8], Error> {
        self.image.fill(0);
        let result = (|| {
            if !input.read || input.write || input.node < BASE {
                return Err(Error::Remote(-13));
            }
            let handle = input.physical.ok_or(Error::Remote(-13))?;
            let size = self.info(input.node).size as usize;
            self.runner_snapshot(handle, size)
        })();
        self.runner_result(result)
    }
    #[cfg(fs_development_cc)]
    pub fn runner_named(&mut self, name: &[u8]) -> Result<&[u8], Error> {
        self.image.fill(0);
        let result = (|| {
            if !cc_path(name, false) {
                return Err(Error::Remote(-13));
            }
            let entry = self.lookup_home(name, 18)?;
            let result = if entry.kind != Kind::File || entry.size > 65536 {
                Err(Error::Remote(-8))
            } else {
                self.runner_snapshot(entry.handle, entry.size as usize)
            };
            self.client.close(entry.handle).and(result)
        })();
        self.runner_result(result)
    }
    #[cfg(fs_development_cc)]
    fn runner_snapshot(&mut self, handle: Handle, size: usize) -> Result<usize, Error> {
        if !(17..=65536).contains(&size) {
            return Err(Error::Remote(-8));
        }
        let bytes = self.payload.runner_image;
        let at = self.payload.runner_slot;
        self.image[..bytes.len()].copy_from_slice(bytes);
        for offset in (0..size).step_by(4096) {
            let count = (size - offset).min(4096);
            let n = self
                .client
                .read(handle, offset as u64, count, &mut self.workspace)?;
            if n != count {
                return Err(Error::Remote(-8));
            }
            self.image[at + offset..at + offset + count].copy_from_slice(&self.workspace[..count]);
        }
        if !valid_native_code(&self.image[at..at + size])
            || self.image[at + 7] == b'3'
                && u16::from_le_bytes([self.image[at + 22], self.image[at + 23]]) as usize * 16
                    != self.payload.runner_delta
        {
            return Err(Error::Remote(-8));
        }
        if self.image[at + 7] != b'3' {
            let legacy_offset = 65536 - 4096;
            self.image.copy_within(at..at + size, at + legacy_offset);
            self.image[at..at + legacy_offset].fill(0);
        }
        Ok(bytes.len())
    }
    #[cfg(fs_development_cc)]
    fn runner_result(&mut self, result: Result<usize, Error>) -> Result<&[u8], Error> {
        self.workspace.fill(0);
        match result {
            Ok(n) => Ok(&self.image[..n]),
            Err(e) => {
                self.image.fill(0);
                Err(e)
            }
        }
    }
    pub(super) fn verify(&mut self, package: Package) -> Result<(), Error> {
        self.load_package(package.names().0, package, false)
    }
    #[cfg(fs_installed_identity)]
    pub(super) fn installed_identity(
        &mut self,
        package: Package,
    ) -> Result<(usize, [u8; 32]), Error> {
        let mut hash = Sha256::new();
        // read_package requires the complete comparison and successful close.
        self.read_package(package.names().0, package, false, Some(&mut hash))?;
        Ok((self.payload.installed_len(package), hash.finish()))
    }
    pub(super) fn begin_install(&mut self, package: Package) -> Result<(), Error> {
        #[cfg(fs_development_disk)]
        if package == Package::Make && self.payload.make_installed.is_empty() {
            return Err(Error::Remote(-2));
        }
        if self.install_next.is_some() {
            return Err(Error::Remote(-16));
        }
        let (name, stage) = package.names();
        match self.load_package(name, package, false) {
            Ok(()) => return Err(Error::Remote(-17)),
            Err(Error::Remote(-2)) => (),
            Err(e) => return Err(e),
        }
        let root = self.client.root()?;
        self.client
            .namespace(root, NamespaceMutation::Create(stage))
            .map_err(|f| f.error)?;
        Ok(())
    }
    fn stage_batch(&mut self, package: Package, start: usize, end: usize) -> Result<(), Error> {
        let stage = package.names().1;
        let root = self.client.root()?;
        let bytes = self
            .payload
            .selected(package)
            .1
            .get(start..end)
            .ok_or(Error::Invalid)?;
        let out = self.client.lookup(root, stage, 22)?;
        let write = (|| {
            if out.kind != Kind::File || out.size != start as u64 {
                return Err(Error::Protocol);
            }
            for (i, chunk) in bytes.chunks(4096).enumerate() {
                let done = self
                    .client
                    .write(out.handle, (start + i * 4096) as u64, chunk)
                    .map_err(|f| f.error)?;
                if done.bytes != chunk.len() {
                    return Err(Error::Protocol);
                }
            }
            Ok(())
        })();
        self.client.close(out.handle)?;
        write
    }
    fn publish(&mut self, package: Package) -> Result<(), Error> {
        let (name, stage) = package.names();
        let root = self.client.root()?;
        self.load_package(stage, package, false)?;
        let source = self.client.lookup(root, stage, 18)?;
        let result = self
            .client
            .import_rename(root, stage, root, name, source.handle)
            .map_err(|f| f.error);
        self.client.close(source.handle)?;
        result?;
        self.load_package(name, package, false)
    }
    pub(super) fn install_bytecount(&mut self) -> Result<(), Error> {
        self.begin_install(Package::Bytecount)?;
        self.stage_batch(Package::Bytecount, 0, self.payload.installed.len())?;
        self.publish(Package::Bytecount)
    }

    // Each read advances one bounded group of synchronized writes. The
    // progress byte is not a success record. Only publish returns a full line.
    pub(super) fn install_progress(
        &mut self,
        package: Package,
        offset: u64,
    ) -> Result<bool, Error> {
        let (selected, step) = self.install_next.take().ok_or(Error::Invalid)?;
        if selected != package || offset != step as u64 {
            return Err(Error::Invalid);
        }
        let size = self.payload.selected(package).1.len();
        let start = step * WC_BATCH;
        if start >= size {
            self.publish(package)?;
            return Ok(true);
        }
        self.stage_batch(package, start, (start + WC_BATCH).min(size))?;
        self.install_next = Some((package, step + 1));
        Ok(false)
    }
}

#[cfg(fs_development_make)]
const _: () = assert!((352usize * 1024).div_ceil(WC_BATCH) < b"installed make 4.4.1\n".len());

const WC_BATCH: usize = 5 * 4096;
const _: () = assert!((100usize * 1024).div_ceil(WC_BATCH) < b"installed wc 0.8.14\n".len());
const _: () =
    assert!((196usize * 1024).div_ceil(WC_BATCH) < b"installed toybox-dev 0.8.14\n".len());

#[cfg(test)]
mod tests {
    #[cfg(fs_development_cc)]
    extern crate std;
    use super::*;
    #[cfg(fs_development_cc)]
    #[test]
    fn source_suffix_rejects_unknown_lengths_and_wrong_digests() {
        assert!(matches!(source_suffix(&[]), Ok(([], []))));
        for size in [1, 44300, ZLIB_SOURCE_BYTES - 1, ZLIB_SOURCE_BYTES,
                     ZLIB_SOURCE_BYTES + 1, ZLIB_SOURCE_BYTES + 44300] {
            let bytes = std::vec![0; size];
            assert!(source_suffix(&bytes).is_err(), "size {size}");
        }
    }
    #[cfg(fs_development_cc)]
    #[test]
    #[ignore = "requires a separately selected pinned zlib source suffix"]
    fn source_suffix_accepts_pinned_zlib_and_refuses_drift() {
        let path = std::env::var("AETHER_ZLIB_SOURCE_FILE").unwrap();
        let mut bytes = std::fs::read(path).unwrap();
        let (puff, zlib) = source_suffix(&bytes).unwrap();
        assert!(puff.is_empty());
        assert_eq!(zlib, bytes);
        assert_eq!(ZLIB_SOURCE_OFFSETS[13], bytes.len());
        bytes[ZLIB_SOURCE_OFFSETS[9]] ^= 1;
        assert!(source_suffix(&bytes).is_err());
        bytes[ZLIB_SOURCE_OFFSETS[9]] ^= 1;
        bytes.push(0);
        assert!(source_suffix(&bytes).is_err());
        bytes.resize(ZLIB_SOURCE_BYTES + 44300, 0);
        assert!(source_suffix(&bytes).is_err());
    }
    #[test]
    fn development_shared_package_selection() {
        let payload = Payload {
            image: &[1],
            installed: &[1, 2],
            wc_image: &[3, 4],
            wc_installed: &[3, 4, 5],
            #[cfg(fs_development_choices)]
            make_choice: None,
            tools_image: &[6, 7, 8],
            tools_installed: &[6, 7, 8, 9],
            #[cfg(fs_development_cc)]
            runner_image: &[],
            #[cfg(fs_development_cc)]
            puff_sources: &[],
            #[cfg(fs_development_cc)]
            zlib_sources: &[],
            #[cfg(fs_development_cc)]
            runner_slot: 0,
            #[cfg(fs_development_cc)]
            runner_delta: 65536,
            #[cfg(fs_development_make)]
            make_image: &[10, 11, 12],
            #[cfg(fs_development_make)]
            make_installed: &[10, 11, 12, 13],
        };
        assert_eq!(
            payload.cache_len(),
            if cfg!(fs_development_choices) { 302960 } else if cfg!(fs_development_disk) { 296016 } else { 3 }
        );
        assert_eq!(
            payload.selected(Package::ToyboxDev),
            (
                if cfg!(fs_development_cc) {
                    &[][..]
                } else {
                    &[6, 7, 8][..]
                },
                &[6, 7, 8, 9][..]
            )
        );
        assert_eq!(payload.selected(Package::Wc), (&[3, 4][..], &[3, 4, 5][..]));
        assert_eq!(
            payload.selected(Package::Bytecount),
            (&[1][..], &[1, 2][..])
        );
        assert_eq!(
            Package::ToyboxDev.names(),
            (&b"toybox-dev"[..], &b"toybox-dev-candidate"[..])
        );
    }
    #[cfg(fs_development_make)]
    #[test]
    fn development_make_frame_bounds_and_identity() {
        let mut raw = [0u8; 352 * 1024 + 1];
        raw[..8].copy_from_slice(b"AEDEVMA1");
        let lengths = [352 * 1024 - 64 - 35151 - 4, 35151, 1, 1, 1, 1];
        for (i, length) in lengths.into_iter().enumerate() {
            raw[8 + i * 4..12 + i * 4].copy_from_slice(&(length as u32).to_le_bytes());
        }
        assert_eq!(make_envelope(&raw).unwrap(), (352 * 1024, lengths[0]));
        assert!(make_envelope(&raw[..352 * 1024 - 1]).is_err());
        raw[8..12].copy_from_slice(&((lengths[0] + 1) as u32).to_le_bytes());
        assert!(make_envelope(&raw).is_err());
        raw[8..12].copy_from_slice(&63u32.to_le_bytes());
        assert!(make_envelope(&raw).is_err());
        raw[8..12].copy_from_slice(&64u32.to_le_bytes());
        assert!(make_envelope(&raw).is_ok());
        raw[12..16].copy_from_slice(&35150u32.to_le_bytes());
        assert!(make_envelope(&raw).is_err());
        raw[12..16].copy_from_slice(&35151u32.to_le_bytes());
        raw[32] = 1;
        assert!(make_envelope(&raw).is_err());
        raw[32] = 0;
        raw[..8].copy_from_slice(b"AEDEVGC1");
        assert!(make_envelope(&raw).is_err());
        assert_eq!(
            Package::Make.names(),
            (&b"make"[..], &b"make-candidate"[..])
        );
    }
    #[test]
    fn development_tools_envelope_bounds_and_identity() {
        let mut raw = [0u8; 196 * 1024 + 1];
        raw[..8].copy_from_slice(b"AEDEVGC1");
        let lengths = [196 * 1024 - 64 - 18652 - 4, 18652, 1, 1, 1, 1];
        for (i, length) in lengths.into_iter().enumerate() {
            raw[8 + i * 4..12 + i * 4].copy_from_slice(&(length as u32).to_le_bytes());
        }
        assert!(envelope(&raw, b"AEDEVGC1", 196 * 1024, 18652).is_ok());
        assert!(envelope(&raw, b"AEDEVWC1", 196 * 1024, 18652).is_err());
        assert!(envelope(&raw, b"AEDEVGC1", 196 * 1024, 666).is_err());
        assert!(envelope(&raw[..196 * 1024 - 1], b"AEDEVGC1", 196 * 1024, 18652).is_err());
        raw[8..12].copy_from_slice(&((lengths[0] + 1) as u32).to_le_bytes());
        assert!(envelope(&raw, b"AEDEVGC1", 196 * 1024, 18652).is_err());
        raw[8..12].fill(0);
        assert!(envelope(&raw, b"AEDEVGC1", 196 * 1024, 18652).is_err());
    }
    #[test]
    fn development_envelope_bounds_and_identity() {
        let mut raw = [0u8; 740];
        raw[..8].copy_from_slice(b"AEDEVWC1");
        for (i, length) in [1u32, 666, 1, 1, 1, 1].into_iter().enumerate() {
            raw[8 + i * 4..12 + i * 4].copy_from_slice(&length.to_le_bytes());
        }
        assert!(envelope(&raw, b"AEDEVWC1", 100 * 1024, 666).is_ok());
        assert!(envelope(&raw, b"AEDEV001", 100 * 1024, 666).is_err());
        assert!(envelope(&raw[..734], b"AEDEVWC1", 100 * 1024, 666).is_err());
        assert!(envelope(&raw, b"AEDEVWC1", 100, 666).is_err());
        raw[32] = 1;
        assert!(envelope(&raw, b"AEDEVWC1", 100 * 1024, 666).is_err());
    }
}

#[cfg(all(test, fs_development_cc))]
mod cc_tests {
    use super::*;
    extern crate std;
    use std::{vec, vec::Vec};
    fn code() -> [u8; 17] {
        let mut bytes = [0u8; 17];
        bytes[..8].copy_from_slice(b"AETC0001");
        bytes[8] = 1;
        bytes[16] = 0xc3;
        let checksum = bytes[8..12]
            .iter()
            .chain(&bytes[16..])
            .fold(2166136261u32, |h, b| {
                (h ^ u32::from(*b)).wrapping_mul(16777619)
            });
        bytes[12..16].copy_from_slice(&checksum.to_le_bytes());
        bytes
    }
    #[test]
    fn native_code_requires_exact_length_main_and_checksum() {
        let bytes = code();
        assert!(valid_native_code(&bytes));
        let mut linked = bytes;
        linked[7] = b'2';
        assert!(valid_native_code(&linked));
        linked[7] = b'3';
        assert!(!valid_native_code(&linked));
        for at in 0..bytes.len() {
            let mut changed = bytes;
            changed[at] ^= 1;
            assert!(!valid_native_code(&changed));
        }
        assert!(!valid_native_code(&bytes[..16]));
        let mut trailing = [0; 18];
        trailing[..17].copy_from_slice(&bytes);
        assert!(!valid_native_code(&trailing));
        let mut full = vec![0; 4096];
        full[..8].copy_from_slice(b"AETC0001");
        full[8..10].copy_from_slice(&4080u16.to_le_bytes());
        let checksum = full[8..12]
            .iter()
            .chain(&full[16..])
            .fold(2166136261u32, |h, b| {
                (h ^ u32::from(*b)).wrapping_mul(16777619)
            });
        full[12..16].copy_from_slice(&checksum.to_le_bytes());
        assert!(valid_native_code(&full));
        full.push(0);
        assert!(!valid_native_code(&full));
    }
    fn checksum(bytes: &mut [u8]) {
        let value = bytes[8..12]
            .iter()
            .chain(&bytes[16..])
            .fold(2166136261u32, |sum, b| {
                (sum ^ u32::from(*b)).wrapping_mul(16777619)
            });
        bytes[12..16].copy_from_slice(&value.to_le_bytes());
    }
    #[test]
    fn linked_data_record_checks_all_extents_and_full_payload() {
        let mut bytes = vec![0; 65536];
        bytes[..8].copy_from_slice(b"AETC0003");
        bytes[8..10].copy_from_slice(&65520u16.to_le_bytes());
        bytes[16..18].copy_from_slice(&60000u16.to_le_bytes());
        bytes[18..20].copy_from_slice(&5512u16.to_le_bytes());
        bytes[20..22].copy_from_slice(&60024u16.to_le_bytes());
        bytes[22..24].copy_from_slice(&4096u16.to_le_bytes());
        checksum(&mut bytes);
        assert!(valid_native_code(&bytes));
        for (at, value) in [
            (8, 65519u16),
            (10, 60000),
            (16, 0),
            (18, 5513),
            (20, 60025),
            (22, 0),
        ] {
            let mut bad = bytes.clone();
            bad[at..at + 2].copy_from_slice(&value.to_le_bytes());
            checksum(&mut bad);
            assert!(!valid_native_code(&bad), "field {at}");
        }
        bytes[16000] ^= 1;
        assert!(!valid_native_code(&bytes));
        bytes[16000] ^= 1;
        bytes.push(0);
        assert!(!valid_native_code(&bytes));
    }
    fn envelope_bytes() -> Vec<u8> {
        let lengths = [64, 26428, 65600, 8, 32, 32];
        let mut bytes = vec![0; 64 + lengths.iter().sum::<usize>()];
        bytes[..8].copy_from_slice(b"AEDEVCC4");
        for (i, length) in lengths.into_iter().enumerate() {
            bytes[8 + i * 4..12 + i * 4].copy_from_slice(&(length as u32).to_le_bytes());
        }
        let at = 64 + 64 + 26428 + 65600;
        bytes[at..at + 4].copy_from_slice(&64u32.to_le_bytes());
        bytes[at + 4..at + 8].copy_from_slice(&65536u32.to_le_bytes());
        bytes
    }
    #[test]
    fn compiler_frame_validates_slot_and_complete_member_shapes() {
        let bytes = envelope_bytes();
        let (end, compiler, runner, slot, delta) = cc_envelope(&bytes).unwrap();
        assert_eq!(
            (end, compiler, runner.len(), slot, delta),
            (bytes.len(), 64, 65600, 64, 65536)
        );
        for at in [0, 12, 20, 24, 28, 32, 64 + 64 + 26428 + 64] {
            let mut changed = bytes.clone();
            changed[at] ^= 1;
            assert!(cc_envelope(&changed).is_err());
        }
        for length in [0, 63, bytes.len() - 1] {
            assert!(cc_envelope(&bytes[..length]).is_err());
        }
        let mut changed = bytes;
        let at = 64 + 64 + 26428 + 65600;
        changed[at..at + 4].copy_from_slice(&65u32.to_le_bytes());
        assert!(cc_envelope(&changed).is_err());
    }
}

#[cfg(fs_development_cc)]
#[path = "development_local.rs"]
mod local;
