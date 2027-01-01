// SPDX-License-Identifier: BSD-2-Clause
#![no_std]
#![no_main]
//! ABI31 ordinary-app owner; selected Zsh retains its filesystem greeting custody.
use af07_transport::native::Native;
use native_app_runtime::Runtime;
pub use owner_entry::_start;

#[unsafe(no_mangle)]
pub extern "C" fn owner_main(
    abi: u64,
    factory: u64,
    block: u64,
    image: u64,
    channels: u64,
    cleanup: u64,
    base: u64,
    bytes: u64,
) -> ! {
    let result: Result<(), owner_region::Error> = (|| {
        #[cfg(native_package_query)]
        {
            let binding = owner_region::validate_hash([
                abi, factory, block, image, channels, cleanup, base, bytes,
            ])?;
            let n = number(env!("AETHER_QUERY_REFERENCE_BYTES"));
            let maximum = if cfg!(fs_development_cc) {
                // Payload::parse requires the pinned zlib suffix above 960 KiB.
                1020 * 1024
            } else if cfg!(fs_development_make) {
                768 * 1024
            } else if cfg!(native_development) {
                344 * 1024
            } else {
                72 * 4096
            };
            if !(1024..=maximum).contains(&n) {
                return Err(owner_region::Error::Bytes);
            }
            let phase = number(env!("AETHER_QUERY_PHASE"));
            // SAFETY: the selected kernel validated the envelope and mapped the
            // bound immutable reference at 0xa00000 for the life of this Owner.
            let raw = unsafe { core::slice::from_raw_parts(0xa00000 as *const u8, n) };
            #[cfg(native_rescue_set)]
            let payload = filesystem_readonly::Payload::verify_reference(raw)
                .and_then(|_| filesystem_readonly::rescue_set_payload(raw, phase as u8))
                .map_err(|_| owner_region::Error::Binding)?;
            #[cfg(native_rescue_tr)]
            let payload = filesystem_readonly::Payload::verify_reference(raw)
                .and_then(|_| filesystem_readonly::rescue_tr_payload(raw, phase as u8))
                .map_err(|_| owner_region::Error::Binding)?;
            #[cfg(not(any(native_rescue_tr, native_rescue_set)))]
            let payload = filesystem_readonly::Payload::parse(raw, phase as u8)
                .map_err(|_| owner_region::Error::Binding)?;
            // SAFETY: this is the only entry and the domains are exclusive.
            // Seed phases have no cache mapping. Cold lengths come from the
            // same manifest checked by the kernel before granting these pages.
            let (slot, workspace) =
                unsafe { owner_region::claim_query::<Runtime<Native>>(binding)? };
            #[cfg(native_rescue_set)]
            let caches = filesystem_readonly::rescue_set_caches();
            #[cfg(not(native_rescue_set))]
            let caches = unsafe { filesystem_readonly::Caches::claim(payload) }
                .map_err(|_| owner_region::Error::Bytes)?;
            let runtime = Runtime::initialize_in_place(slot, Native, payload)
                .map_err(|_| owner_region::Error::Binding)?;
            if runtime.run(workspace, caches).is_err() {
                let _ = runtime.contain();
            }
            return Err(owner_region::Error::Binding);
        }
        #[cfg(all(native_package_hash, not(native_package_query)))]
        {
            let binding = owner_region::validate_hash([
                abi, factory, block, image, channels, cleanup, base, bytes,
            ])?;
            // SAFETY: sole actual ABI32 entry; the kernel supplied these guarded
            // unique zeroed spans. No restart, second claim or escaping alias.
            let region = unsafe { owner_region::claim_hash(binding)? };
            let (slot, workspace, snapshot) = region.partition::<Runtime<Native>>()?;
            #[cfg(native_package_mawk)]
            let (tools, length) = {
                let files = [
                    number(env!("AETHER_PACKAGE_MAWK_DRIVER_BYTES")),
                    number(env!("AETHER_PACKAGE_MAWK_TOOL_BYTES")),
                    number(env!("AETHER_PACKAGE_MAWK_SCHEMA_BYTES")),
                    number(env!("AETHER_PACKAGE_MAWK_VIEW_BYTES")),
                    number(env!("AETHER_PACKAGE_MAWK_RECORD_BYTES")),
                    number(env!("AETHER_PACKAGE_MAWK_DATABASE_BYTES")),
                ];
                if files
                    .iter()
                    .zip([512, 272 * 1024, 3101, 1757, 4096, 4096])
                    .any(|(n, cap)| !(1..=cap).contains(n))
                {
                    return Err(owner_region::Error::Bytes);
                }
                (files, 192 + files.iter().sum::<usize>())
            };
            #[cfg(not(native_package_mawk))]
            let (tools, length) = {
                let tools = [
                    number(env!("AETHER_PACKAGE_HASH_DIRNAME_BYTES")),
                    number(env!("AETHER_PACKAGE_HASH_SHA256SUM_BYTES")),
                ];
                let length = 128 + 41089 + tools[0] + tools[1] + 6;
                if tools.iter().any(|n| !(1..=98304).contains(n)) || length > 237831 {
                    return Err(owner_region::Error::Bytes);
                }
                (tools, length)
            };
            // SAFETY: reviewed ABI32 maps the canonical immutable RO/NX payload
            // at0xa00000 for this fixed build length until termination. Runtime
            // cannot select a mapping size or treat descriptor labels as grants.
            let raw = unsafe { core::slice::from_raw_parts(0xa00000 as *const u8, length) };
            let payload = filesystem_readonly::Payload::parse(raw, tools)
                .map_err(|_| owner_region::Error::Binding)?;
            let runtime = Runtime::initialize_in_place(slot, Native, payload)
                .map_err(|_| owner_region::Error::Binding)?;
            if runtime.run(workspace, snapshot).is_err() {
                let _ = runtime.contain();
            }
            return Err(owner_region::Error::Binding);
        }
        #[cfg(not(native_package_hash))]
        {
            let binding = owner_region::validate_stack([
                abi, factory, block, image, channels, cleanup, base, bytes,
            ])?;
            // SAFETY: sole ABI31 entry, actual kernel-owned zeroed mapping, no
            // reentry/unmap or second owner. Runtime owns all scalar close receipts.
            let region = unsafe { owner_region::claim(binding)? };
            let (slot, workspace, _) = region.partition::<Runtime<Native>>()?.into_parts();
            #[cfg(not(native_zsh_filesystem))]
            let runtime = Runtime::new(Native).map_err(|_| owner_region::Error::Binding)?;
            #[cfg(not(native_zsh_filesystem))]
            let runtime = slot.write(runtime);
            #[cfg(native_zsh_filesystem)]
            let runtime = Runtime::initialize_in_place(slot, Native)
                .map_err(|_| owner_region::Error::Binding)?;
            if runtime.run(workspace).is_err() {
                let _ = runtime.contain();
            }
            Err::<(), _>(owner_region::Error::Binding)
        }
    })();
    let _ = result;
    fault()
}
#[cfg(native_package_hash)]
fn number(bytes: &str) -> usize {
    let mut n = 0usize;
    for digit in bytes.bytes() {
        if !digit.is_ascii_digit() {
            fault();
        }
        n = n
            .checked_mul(10)
            .and_then(|n| n.checked_add((digit - b'0') as usize))
            .unwrap_or_else(|| fault());
    }
    n
}
fn fault() -> ! {
    // SAFETY: intentional nonreturning containment fallback; no borrowed frame
    // is unwound and a returned terminal/halt is never retried.
    unsafe {
        core::arch::asm!("ud2", options(noreturn));
    }
}
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    fault()
}
