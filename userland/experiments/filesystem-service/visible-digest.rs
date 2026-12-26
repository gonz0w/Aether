// SPDX-License-Identifier: BSD-2-Clause
//! Streaming digest adapter shared by the native ZPL view and its host fixture.
use super::{Backend, Error, Kind, Node, MAX_READ};

#[repr(C, align(16))]
struct Digest([u64; 16]);
unsafe extern "C" {
    fn aether_query_sha256_init(state: *mut Digest);
    fn aether_query_sha256_update(state: *mut Digest, bytes: *const u8, length: usize);
    fn aether_query_sha256_final(state: *mut Digest, output: *mut [u8; 32]);
}

pub fn hash_visible_file<B: Backend>(
    backend: &mut B,
    file: Node,
    size: u64,
) -> Result<[u8; 32], Error> {
    if file.kind() != Kind::File || !(1..=5 * 1024 * 1024).contains(&size) {
        return Err(Error::InvalidMetadata);
    }
    let mut bytes = [0; MAX_READ];
    let mut digest = Digest([0; 16]);
    // SAFETY: query_digest.zig checks the size and alignment of this exclusive state.
    unsafe { aether_query_sha256_init(&mut digest) };
    let mut offset = 0;
    while offset < size {
        let n = (size - offset).min(MAX_READ as u64) as usize;
        if backend.read(file, offset, &mut bytes[..n])? != n {
            return Err(Error::InvalidCompletion);
        }
        // SAFETY: the complete initialized prefix is live for this synchronous call.
        unsafe { aether_query_sha256_update(&mut digest, bytes.as_ptr(), n) };
        offset += n as u64;
    }
    let mut actual = [0; 32];
    // SAFETY: initialized state, separate exact output, no retained pointers.
    unsafe { aether_query_sha256_final(&mut digest, &mut actual) };
    if backend.read(file, offset, &mut bytes[..1])? != 0 {
        return Err(Error::InvalidMetadata);
    }
    Ok(actual)
}
