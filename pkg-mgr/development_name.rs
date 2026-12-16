// SPDX-License-Identifier: BSD-2-Clause
//! The package installer and storage guard must accept the same flat names.
pub fn local_name(name: &[u8]) -> bool {
    (1..=24).contains(&name.len())
        && name[0].is_ascii_lowercase()
        && name
            .iter()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || *b == b'-')
        && !matches!(
            name,
            b"bytecount" | b"wc" | b"make" | b"toybox-dev" | b"cc" | b"run" | b"cut" | b"grep"
        )
}
