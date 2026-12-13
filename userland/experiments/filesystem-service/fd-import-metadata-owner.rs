// SPDX-License-Identifier: BSD-2-Clause
//! Actual import namespace and metadata encoder for the host C codec control.
#[allow(dead_code)]
#[path = "import-namespace.rs"]
mod import_namespace;
use import_namespace::{Metadata, Namespace};
struct Source {
    namespace: Namespace,
}
fn put(raw: &mut [u8], word: usize, value: u64) {
    raw[word * 8..word * 8 + 8].copy_from_slice(&value.to_le_bytes());
}
include!(env!("AEFD_METADATA_FUNCTION"));

/// # Safety
/// `out` is an exclusive writable112-byte body for this synchronous host call.
#[unsafe(no_mangle)]
pub unsafe extern "C" fn aefd_import_metadata(node: u8, out: *mut u8) -> u64 {
    assert!(!out.is_null());
    let mut source = Source {
        namespace: Namespace::new(),
    };
    let meta = Metadata {
        object: 0,
        generation: 0,
        size: 19,
        mode: 0o600,
        directory: false,
        volatile: true,
    };
    // Use the authoritative ledger until it refuses another observed node.
    let mut count = 1u8;
    loop {
        let name = format!("n{count:03}");
        match source.namespace.observe(0, name.as_bytes(), meta) {
            Ok(id) => {
                assert_eq!(id, count);
                count += 1;
            }
            Err(-28) => break,
            result => panic!("unexpected namespace observation: {result:?}"),
        }
    }
    assert_eq!(count, 108);
    let name = format!("n{node:03}");
    assert_eq!(source.namespace.resolve(0, name.as_bytes()), Ok(node));
    let raw = source.import_meta(node);
    // SAFETY: the C fixture supplies the disjoint complete body described above.
    unsafe {
        out.copy_from_nonoverlapping(raw.as_ptr(), raw.len());
    }
    u64::from(node) + 1
}
