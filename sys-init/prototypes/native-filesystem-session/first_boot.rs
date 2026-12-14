// SPDX-License-Identifier: BSD-2-Clause
//! Prepare the fixed serial startup from the verified installed settings.
//! This module uses only core and performs no I/O or service activation.

pub const SETTINGS_BYTES: usize = 80;
pub const ARGUMENT_BYTES: usize = 1152;

#[derive(Debug, PartialEq, Eq)]
pub struct Invalid;

fn hostname(input: &[u8]) -> Result<&[u8], Invalid> {
    if input.len() != SETTINGS_BYTES
        || &input[..8] != b"AEBT0001"
        || input[8..16] != [1, 1, 1, 1, 0, 0, 0, 0]
    {
        return Err(Invalid);
    }
    let field = &input[16..];
    let length = field.iter().position(|byte| *byte == 0).ok_or(Invalid)?;
    if length == 0 || field[length..].iter().any(|byte| *byte != 0) {
        return Err(Invalid);
    }
    let label = &field[..length];
    let alphanumeric = |byte: u8| byte.is_ascii_lowercase() || byte.is_ascii_digit();
    if !alphanumeric(label[0])
        || !alphanumeric(label[length - 1])
        || label
            .iter()
            .any(|byte| !alphanumeric(*byte) && *byte != b'-')
    {
        return Err(Invalid);
    }
    Ok(label)
}

/// Return the canonical native import argument record for the serial shell.
/// Invalid settings clear the output and cannot produce a partial launch.
pub fn prepare(input: &[u8], out: &mut [u8; ARGUMENT_BYTES]) -> Result<(), Invalid> {
    out.fill(0);
    let name = hostname(input)?;
    let mut host = [0; 79];
    host[..16].copy_from_slice(b"AETHER_HOSTNAME=");
    host[16..16 + name.len()].copy_from_slice(name);
    let argv: &[&[u8]] = &[b"zsh", b"-d", b"-i", b"+m"];
    let env: &[&[u8]] = &[
        b"HOME=/home",
        b"TERM=vt100",
        b"TERMINFO=/home/.terminfo",
        b"ZDOTDIR=/dev",
        b"PS1=AETHER-ZSH> ",
        b"PATH=/pkg",
        b"LC_ALL=C",
        b"ROOT=/pkg",
        b"TMPDIR=/home",
        &host[..16 + name.len()],
        b"TZ=UTC0",
    ];
    let mut used = 0usize;
    for (entries, base) in [(argv, 16), (env, 56)] {
        for (index, value) in entries.iter().enumerate() {
            // Four fixed arguments and eleven bounded environment strings
            // fit in the 1,024 available string bytes.
            out[base + index * 2..base + index * 2 + 2]
                .copy_from_slice(&(used as u16).to_le_bytes());
            out[128 + used..128 + used + value.len()].copy_from_slice(value);
            used += value.len() + 1;
        }
    }
    out[..2].copy_from_slice(&(argv.len() as u16).to_le_bytes());
    out[2..4].copy_from_slice(&(env.len() as u16).to_le_bytes());
    out[4..6].copy_from_slice(&(used as u16).to_le_bytes());
    out[6] = 1;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn record(name: &[u8]) -> [u8; SETTINGS_BYTES] {
        let mut input = [0; SETTINGS_BYTES];
        input[..8].copy_from_slice(b"AEBT0001");
        input[8..16].copy_from_slice(&[1, 1, 1, 1, 0, 0, 0, 0]);
        input[16..16 + name.len()].copy_from_slice(name);
        input
    }

    fn string(out: &[u8; ARGUMENT_BYTES], slot: usize) -> &[u8] {
        let offset =
            u16::from_le_bytes(out[16 + slot * 2..18 + slot * 2].try_into().unwrap()) as usize;
        let raw = &out[128 + offset..];
        &raw[..raw.iter().position(|byte| *byte == 0).unwrap()]
    }

    #[test]
    fn serial_launch_and_hostname_bounds() {
        for name in [b"a".as_slice(), b"work-42", &[b'a'; 63]] {
            let mut out = [0xff; ARGUMENT_BYTES];
            prepare(&record(name), &mut out).unwrap();
            assert_eq!(&out[..4], &[4, 0, 11, 0]);
            assert_eq!(&out[6..16], &[1, 0, 0, 0, 0, 0, 0, 0, 0, 0]);
            for (index, expected) in [b"zsh".as_slice(), b"-d", b"-i", b"+m"].iter().enumerate() {
                assert_eq!(string(&out, index), *expected);
            }
            for (index, expected) in [
                b"HOME=/home".as_slice(),
                b"TERM=vt100",
                b"TERMINFO=/home/.terminfo",
                b"ZDOTDIR=/dev",
                b"PS1=AETHER-ZSH> ",
                b"PATH=/pkg",
                b"LC_ALL=C",
                b"ROOT=/pkg",
                b"TMPDIR=/home",
            ]
            .iter()
            .enumerate()
            {
                assert_eq!(string(&out, 20 + index), *expected);
            }
            let host = string(&out, 29);
            assert_eq!(&host[..16], b"AETHER_HOSTNAME=");
            assert_eq!(&host[16..], name);
            assert!(host.len() + 1 <= 80);
            assert_eq!(string(&out, 30), b"TZ=UTC0");
            assert!(out[24..56].iter().all(|byte| *byte == 0));
            assert!(out[78..128].iter().all(|byte| *byte == 0));
            let used = u16::from_le_bytes(out[4..6].try_into().unwrap()) as usize;
            assert!(out[128 + used..].iter().all(|byte| *byte == 0));
        }
    }

    #[test]
    fn malformed_settings_clear_every_output_byte() {
        let good = record(b"aether");
        let rejected = |input: &[u8]| {
            let mut out = [0xff; ARGUMENT_BYTES];
            assert_eq!(prepare(input, &mut out), Err(Invalid));
            assert_eq!(out, [0; ARGUMENT_BYTES]);
        };
        for length in 0..SETTINGS_BYTES {
            rejected(&good[..length]);
        }
        rejected(&[0; SETTINGS_BYTES + 1]);
        for index in 0..16 {
            let mut input = good;
            input[index] ^= 0x80;
            rejected(&input);
        }
        for name in [
            b"".as_slice(),
            b"UPPER",
            b"-a",
            b"a-",
            b"a.b",
            b"a/b",
            b"x\ny",
            b"a b",
            b"a\xff",
            &[b'a'; 64],
        ] {
            rejected(&record(name));
        }
        let mut hidden = good;
        hidden[23] = b'x';
        rejected(&hidden);
        let mut hidden = good;
        hidden[79] = b'x';
        rejected(&hidden);
    }
}
