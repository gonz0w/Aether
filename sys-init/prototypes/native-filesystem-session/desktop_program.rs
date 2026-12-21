// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
//! Checked executable custody for the persistent desktop Owner bootstrap.
use desktop_file::Staging;
use filesystem_client::Client;
use filesystem_service::Channel;
use owner_control::Control;
#[repr(C, align(16))]
struct Hash([u64; 16]);
unsafe extern "C" {
    fn aether_query_sha256_init(state: *mut Hash);
    fn aether_query_sha256_update(state: *mut Hash, bytes: *const u8, length: usize);
    fn aether_query_sha256_final(state: *mut Hash, output: *mut [u8; 32]);
}
const PIN: &[u8; 40] = include_bytes!(env!("AETHER_DESKTOP_PROGRAM_PIN"));
struct Native<'a, K>(&'a mut K);
impl<K: Control> Staging for Native<'_, K> {
    fn begin(&mut self, size: u64) -> i64 {
        self.0.desktop_image(0x2300c, 0, &[], size)
    }
    fn append(&mut self, grant: u64, offset: u64, bytes: &[u8]) -> i64 {
        self.0.desktop_image(0x2300d, grant, bytes, offset)
    }
    fn seal(&mut self, grant: u64) -> i64 {
        self.0.desktop_image(0x2300e, grant, &[], 0)
    }
    fn revoke(&mut self, grant: u64) -> i64 {
        self.0.desktop_image(0x2300f, grant, &[], 0)
    }
}
struct Image<K> {
    kernel: K,
    hash: Hash,
}
impl<K: Staging> Staging for Image<K> {
    fn begin(&mut self, size: u64) -> i64 {
        if size != u64::from_le_bytes(PIN[..8].try_into().unwrap()) {
            return -8;
        }
        // SAFETY: exclusive aligned opaque hash storage, initialized before use.
        unsafe { aether_query_sha256_init(&mut self.hash) };
        self.kernel.begin(size)
    }
    fn append(&mut self, grant: u64, offset: u64, bytes: &[u8]) -> i64 {
        let result = self.kernel.append(grant, offset, bytes);
        if result == 0 {
            // SAFETY: borrowed chunk remains live through the synchronous hash.
            unsafe { aether_query_sha256_update(&mut self.hash, bytes.as_ptr(), bytes.len()) };
        }
        result
    }
    fn seal(&mut self, grant: u64) -> i64 {
        let mut actual = [0; 32];
        // SAFETY: initialized exclusive hash and correctly sized output.
        unsafe { aether_query_sha256_final(&mut self.hash, &mut actual) };
        if actual != PIN[8..] {
            return -8;
        }
        self.kernel.seal(grant)
    }
    fn revoke(&mut self, grant: u64) -> i64 {
        self.kernel.revoke(grant)
    }
}
pub fn stage<T: Channel, K: Control>(client: &mut Client<T>, kernel: &mut K) -> Result<u64, i64> {
    desktop_file::stage_connected(
        client,
        &mut Image {
            kernel: Native(kernel),
            hash: Hash([0; 16]),
        },
        b"thread",
    )
}

#[cfg(test)]
extern crate std;
#[cfg(test)]
#[path = "desktop_program_tests.rs"]
mod tests;
