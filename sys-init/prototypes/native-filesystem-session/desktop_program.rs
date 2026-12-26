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
#[cfg(not(native_desktop_installed))]
const PIN: &[u8; 40] = include_bytes!(env!("AETHER_DESKTOP_PROGRAM_PIN"));
#[cfg(native_desktop_installed)]
const MANIFEST: &[u8; 128] = include_bytes!(env!("AETHER_DESKTOP_MANIFEST"));
/// Roles select fixed installed names. The manifest cannot grant path lookup.
#[derive(Clone, Copy)]
pub enum Role {
    Manager,
    Module,
}
#[cfg(native_desktop_installed)]
fn selected(role: Role) -> Result<(&'static [u8], &'static [u8]), i64> {
    if &MANIFEST[..8] != b"AEDSK001" || MANIFEST[8..16] != [0; 8] {
        return Err(-8);
    }
    let (index, name, tag): (usize, &[u8], &[u8]) = match role {
        Role::Manager => (16, b"fvwm3", b"manager\0"),
        Role::Module => (72, b"FvwmMFL", b"module\0\0"),
    };
    if &MANIFEST[index..index + 8] != tag || MANIFEST[index + 48..index + 56] != [0; 8] {
        return Err(-8);
    }
    let pin = &MANIFEST[index + 8..index + 48];
    let size = u64::from_le_bytes(pin[..8].try_into().unwrap());
    if size == 0 || size > desktop_file::IMAGE_LIMIT {
        return Err(-8);
    }
    Ok((name, pin))
}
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
    pin: &'static [u8],
}
impl<K: Staging> Staging for Image<K> {
    fn begin(&mut self, size: u64) -> i64 {
        if size != u64::from_le_bytes(self.pin[..8].try_into().unwrap()) {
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
        if actual != self.pin[8..] {
            return -8;
        }
        self.kernel.seal(grant)
    }
    fn revoke(&mut self, grant: u64) -> i64 {
        self.kernel.revoke(grant)
    }
}
#[cfg(not(native_desktop_installed))]
pub fn stage<T: Channel, K: Control>(client: &mut Client<T>, kernel: &mut K) -> Result<u64, i64> {
    desktop_file::stage_connected(
        client,
        &mut Image {
            kernel: Native(kernel),
            hash: Hash([0; 16]),
            pin: PIN,
        },
        b"thread",
    )
}

#[cfg(test)]
extern crate std;
#[cfg(all(test, not(native_desktop_installed)))]
#[path = "desktop_program_tests.rs"]
mod tests;

#[cfg(native_desktop_installed)]
pub fn stage_role<T: Channel, K: Control>(
    client: &mut Client<T>,
    kernel: &mut K,
    role: Role,
) -> Result<u64, i64> {
    let (name, pin) = selected(role)?;
    desktop_file::stage_connected(
        client,
        &mut Image {
            kernel: Native(kernel),
            hash: Hash([0; 16]),
            pin,
        },
        name,
    )
}
/// A probe changes only the initial arguments and selected role.
#[cfg(native_desktop_installed)]
pub fn initial() -> Role {
    if cfg!(native_desktop_module_probe) {
        Role::Module
    } else {
        Role::Manager
    }
}
#[cfg(native_desktop_installed)]
pub fn arguments(raw: &mut [u8; 512]) {
    if !cfg!(native_desktop_manager_probe)
        && !cfg!(native_desktop_module_probe)
        && !cfg!(native_desktop_joint_probe)
    {
        desktop_exec::manager_arguments(raw);
        return;
    }
    desktop_exec::entry_arguments(cfg!(native_desktop_module_probe), raw);
}

#[cfg(all(test, native_desktop_installed))]
#[path = "desktop_installed_tests.rs"]
mod installed_tests;
