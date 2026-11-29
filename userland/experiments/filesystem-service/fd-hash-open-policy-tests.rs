// SPDX-License-Identifier: BSD-2-Clause
//! Host-only FFI to the unchanged production closed-path resolver.
#![no_std]
#[allow(dead_code)]
#[path = "hash-paths.rs"]
mod paths;
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    loop {
        core::hint::spin_loop();
    }
}
/// # Safety
/// The C fixture supplies one live immutable path span for this synchronous call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn hash_open_test_path(path: *const u8, length: usize) -> i64 {
    if path.is_null() {
        return -22;
    }
    // SAFETY: the fixture's synchronous borrowed input obligation above.
    let path = unsafe { core::slice::from_raw_parts(path, length) };
    match paths::resolve(paths::Node::Pkg, path) {
        Ok(node) if node.directory() => -21,
        Ok(node) => node as i64,
        Err(code) => code,
    }
}
