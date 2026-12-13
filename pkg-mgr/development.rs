// SPDX-License-Identifier: BSD-2-Clause
//! The immutable Owner pins the entire local distribution including the notice.
use super::*;
#[derive(Clone, Copy)]
pub struct Payload<'a> {
    pub image: &'a [u8],
    pub installed: &'a [u8],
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
        if phase != 8 || raw.len() < 64 || &raw[..8] != b"AEDEV001" {
            return Err(Error::Invalid);
        }
        let n = u32::from_le_bytes(raw[8..12].try_into().unwrap()) as usize;
        if !(1..=49152).contains(&n)
            || raw.len() > 49152
            || raw.len() < 64 + n + 1286
            || raw[32..64].iter().any(|&v| v != 0)
            || raw[12..32].chunks_exact(4).try_fold(64 + n, |size, b| {
                size.checked_add(u32::from_le_bytes(b.try_into().unwrap()) as usize)
            }) != Some(raw.len())
        {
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
            installed: &raw[64..],
        })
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
            core::slice::from_raw_parts_mut(0x9c0000 as *mut u8, payload.image.len())
        }))
    }
}
const NAME: &[u8] = b"bytecount";
const STAGE: &[u8] = b"candidate";
impl<T: Channel> Source<T> {
    fn load_package(&mut self, name: &[u8]) -> Result<(), Error> {
        let root = self.client.root()?;
        let entry = self.client.lookup(root, name, 18)?;
        let result = (|| {
            if entry.kind != Kind::File || entry.size != self.payload.installed.len() as u64 {
                return Err(Error::Remote(-8));
            }
            for (i, chunk) in self.payload.installed.chunks(4096).enumerate() {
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
                // Copy only the installed ELF prefix into the NX exec cache.
                let start = i * 4096;
                let n = self.image.len().saturating_sub(start).min(count);
                if n > 0 {
                    self.image[start..start + n].copy_from_slice(&self.workspace[..n]);
                }
            }
            Ok(())
        })();
        self.client.close(entry.handle)?;
        result
    }
    pub fn executable(&mut self) -> Result<&[u8], Error> {
        self.load_package(NAME)?;
        Ok(self.image)
    }
    pub(super) fn install(&mut self) -> Result<(), Error> {
        match self.load_package(NAME) {
            Ok(()) => return Err(Error::Remote(-17)),
            Err(Error::Remote(-2)) => (),
            Err(e) => return Err(e),
        }
        let root = self.client.root()?;
        self.client
            .namespace(root, NamespaceMutation::Create(STAGE))
            .map_err(|f| f.error)?;
        let out = self.client.lookup(root, STAGE, 22)?;
        let write = (|| {
            if out.kind != Kind::File || out.size != 0 {
                return Err(Error::Protocol);
            }
            for (i, chunk) in self.payload.installed.chunks(4096).enumerate() {
                let done = self
                    .client
                    .write(out.handle, (i * 4096) as u64, chunk)
                    .map_err(|f| f.error)?;
                if done.bytes != chunk.len() {
                    return Err(Error::Protocol);
                }
            }
            Ok(())
        })();
        self.client.close(out.handle)?;
        write?;
        self.load_package(STAGE)?;
        let source = self.client.lookup(root, STAGE, 18)?;
        let result = self
            .client
            .import_rename(root, STAGE, root, NAME, source.handle)
            .map_err(|f| f.error);
        self.client.close(source.handle)?;
        result?;
        self.load_package(NAME)
    }
}
