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
const MANIFEST: &[u8] = include_bytes!(env!("AETHER_DESKTOP_MANIFEST"));
/// Roles select fixed installed names. The manifest cannot grant path lookup.
#[derive(Clone, Copy)]
pub enum Role {
    Manager,
    Module,
    #[cfg(native_desktop_services)]
    XServer,
    #[cfg(native_desktop_services)]
    GoClient,
}
#[cfg(native_desktop_installed)]
fn selected(role: Role) -> Result<(&'static [u8], &'static [u8]), i64> {
    // The manifest is compiled into this Owner. Validate every entry at
    // build time and retain only the immutable size/hash pairs at runtime.
    const TAGS: &[[u8; 8]] = &[
        *b"manager\0",
        *b"module\0\0",
        #[cfg(native_desktop_services)]
        *b"xserver\0",
        #[cfg(native_desktop_services)]
        *b"goclient",
    ];
    const PINS: [[u8; 40]; TAGS.len()] = {
        let mut pins = [[0; 40]; TAGS.len()];
        let magic = if cfg!(native_desktop_services) {
            b"AEDSK002"
        } else {
            b"AEDSK001"
        };
        assert!(MANIFEST.len() == 16 + 56 * TAGS.len());
        let mut i = 0;
        while i < TAGS.len() {
            let at = 16 + i * 56;
            let mut j = 0;
            while j < 8 {
                assert!(MANIFEST[j] == magic[j] && MANIFEST[8 + j] == 0);
                assert!(MANIFEST[at + j] == TAGS[i][j] && MANIFEST[at + 48 + j] == 0);
                j += 1;
            }
            j = 0;
            while j < 40 {
                pins[i][j] = MANIFEST[at + 8 + j];
                j += 1;
            }
            let (length, _) = pins[i].split_first_chunk::<8>().unwrap();
            let size = u64::from_le_bytes(*length);
            assert!(size != 0 && size <= desktop_file::IMAGE_LIMIT);
            i += 1;
        }
        pins
    };
    let name: &[u8] = match role {
        Role::Manager => b"fvwm3",
        Role::Module => b"FvwmMFL",
        #[cfg(native_desktop_services)]
        Role::XServer => b"Xvfb",
        #[cfg(native_desktop_services)]
        Role::GoClient => b"go-command-client",
    };
    Ok((name, &PINS[role as usize]))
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
    if cfg!(native_desktop_services)
        || !cfg!(native_desktop_manager_probe)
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
