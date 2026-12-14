// SPDX-License-Identifier: BSD-2-Clause
//! The immutable Owner pins the entire local distribution including the notice.
use super::*;
#[derive(Clone, Copy)]
pub struct Payload<'a> {
    pub image: &'a [u8],
    pub installed: &'a [u8],
    pub wc_image: &'a [u8],
    pub tools_image: &'a [u8],
    pub tools_installed: &'a [u8],
    pub wc_installed: &'a [u8],
}
#[derive(Clone, Copy, PartialEq, Eq)]
pub enum Package {
    Bytecount,
    Wc,
    ToyboxDev,
}
impl Package {
    fn names(self) -> (&'static [u8], &'static [u8]) {
        match self {
            Self::Bytecount => (b"bytecount", b"candidate"),
            Self::Wc => (b"wc", b"wc-candidate"),
            Self::ToyboxDev => (b"toybox-dev", b"toybox-dev-candidate"),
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
impl<'a> Payload<'a> {
    pub fn parse(raw: &'a [u8], phase: u8) -> Result<Self, Error> {
        if phase != 8 || raw.len() > 344 * 1024 {
            return Err(Error::Invalid);
        }
        let (first, n) = envelope(raw, b"AEDEV001", 48 * 1024, 1286)?;
        let (second, wc_n) = envelope(&raw[first..], b"AEDEVWC1", 100 * 1024, 666)?;
        let at = first + second;
        let (third, tools_n) = envelope(&raw[at..], b"AEDEVGC1", 196 * 1024, 18652)?;
        if tools_n > 176 * 1024 || at + third != raw.len() {
            return Err(Error::Invalid);
        }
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
        Ok(Self {
            image: &raw[64..64 + n],
            installed: &raw[64..first],
            wc_image: &raw[first + 64..first + 64 + wc_n],
            wc_installed: &raw[first + 64..at],
            tools_image: &raw[at + 64..at + 64 + tools_n],
            tools_installed: &raw[at + 64..],
        })
    }
    pub fn cache_len(self) -> usize {
        self.image
            .len()
            .max(self.wc_image.len())
            .max(self.tools_image.len())
    }
    pub fn selected(self, package: Package) -> (&'a [u8], &'a [u8]) {
        match package {
            Package::Bytecount => (self.image, self.installed),
            Package::Wc => (self.wc_image, self.wc_installed),
            Package::ToyboxDev => (self.tools_image, self.tools_installed),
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
            core::slice::from_raw_parts_mut(0x9c0000 as *mut u8, payload.cache_len())
        }))
    }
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
        let (image, installed) = self.payload.selected(package);
        let root = self.client.root()?;
        let entry = self.client.lookup(root, name, 18)?;
        let result = (|| {
            if entry.kind != Kind::File || entry.size != installed.len() as u64 {
                return Err(Error::Remote(-8));
            }
            for (i, chunk) in installed.chunks(4096).enumerate() {
                let count = self.client.read(
                    entry.handle,
                    (i * 4096) as u64,
                    chunk.len(),
                    &mut self.workspace,
                )?;
                if count != chunk.len() {
                    return Err(Error::Remote(-5));
                }
                if chunk != &self.workspace[..count] {
                    return Err(Error::Remote(-8));
                }
                let start = i * 4096;
                let n = image.len().saturating_sub(start).min(count);
                if copy_image && n > 0 {
                    self.image[start..start + n].copy_from_slice(&self.workspace[..n]);
                }
            }
            Ok(())
        })();
        let result = self.client.close(entry.handle).and(result);
        if result.is_err() && copy_image {
            self.image.fill(0);
        }
        result
    }
    pub fn executable_for(&mut self, package: Package) -> Result<&[u8], Error> {
        self.image.fill(0);
        self.load_package(package.names().0, package, true)?;
        Ok(&self.image[..self.payload.selected(package).0.len()])
    }
    pub(super) fn verify(&mut self, package: Package) -> Result<(), Error> {
        self.load_package(package.names().0, package, false)
    }
    pub(super) fn begin_install(&mut self, package: Package) -> Result<(), Error> {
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

const WC_BATCH: usize = 5 * 4096;
const _: () = assert!((100usize * 1024).div_ceil(WC_BATCH) < b"installed wc 0.8.14\n".len());
const _: () =
    assert!((196usize * 1024).div_ceil(WC_BATCH) < b"installed toybox-dev 0.8.14\n".len());

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn development_shared_package_selection() {
        let payload = Payload {
            image: &[1],
            installed: &[1, 2],
            wc_image: &[3, 4],
            wc_installed: &[3, 4, 5],
            tools_image: &[6, 7, 8],
            tools_installed: &[6, 7, 8, 9],
        };
        assert_eq!(payload.cache_len(), 3);
        assert_eq!(
            payload.selected(Package::ToyboxDev),
            (&[6, 7, 8][..], &[6, 7, 8, 9][..])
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
