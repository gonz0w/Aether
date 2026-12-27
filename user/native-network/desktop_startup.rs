// SPDX-License-Identifier: BSD-2-Clause
//! Fixed launch records for the three installed network roles.
pub const STACK: u64 = 0x0800c000;
pub const STRINGS: u64 = 0x0800e240;
pub const RANDOM: u64 = 0x0800e080;

#[derive(Debug, PartialEq, Eq)]
pub struct Decoded {
    pub mode: u8,
    pub reader: u64,
    pub writer: u64,
}

pub const fn channel(index: u64, endpoint: u64) -> u64 {
    0xd1000100 | (index << 16) | endpoint
}

pub fn decode(words: &[u64; 64], strings: &[u8; 4], mode: u8) -> Result<Decoded, ()> {
    let (reader, writer) = match mode {
        b's' => (channel(12, 1), channel(13, 2)),
        b'c' => (channel(13, 1), channel(12, 2)),
        b'u' => (channel(15, 1), channel(14, 2)),
        _ => return Err(()),
    };
    if words[..5] != [2, STRINGS, STRINGS + 2, 0, 0] || *strings != [b'n', 0, mode, 0] {
        return Err(());
    }
    let (mut input, mut output, mut random, mut executable) = (false, false, false, false);
    for pair in words[5..].chunks_exact(2) {
        match pair[0] {
            0 => {
                return if pair[1] == 0 && input && output && random && executable {
                    Ok(Decoded {
                        mode,
                        reader,
                        writer,
                    })
                } else {
                    Err(())
                };
            }
            25 => {
                if random || pair[1] != RANDOM {
                    return Err(());
                }
                random = true;
            }
            31 => {
                if executable || pair[1] != STRINGS {
                    return Err(());
                }
                executable = true;
            }
            0xa001 => {
                if input || pair[1] != reader {
                    return Err(());
                }
                input = true;
            }
            0xa002 => {
                if output || pair[1] != writer {
                    return Err(());
                }
                output = true;
            }
            _ => (),
        }
    }
    Err(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn record(mode: u8) -> [u64; 64] {
        let mut words = [0; 64];
        words[..5].copy_from_slice(&[2, STRINGS, STRINGS + 2, 0, 0]);
        let (r, w) = match mode {
            b's' => (12, 13),
            b'c' => (13, 12),
            _ => (15, 14),
        };
        words[5..15].copy_from_slice(&[
            25,
            RANDOM,
            31,
            STRINGS,
            0xa001,
            channel(r, 1),
            0xa002,
            channel(w, 2),
            0,
            0,
        ]);
        words
    }
    #[test]
    fn roles_require_exact_channels_and_arguments() {
        for mode in [b's', b'c', b'u'] {
            let words = record(mode);
            assert_eq!(
                decode(&words, &[b'n', 0, mode, 0], mode).unwrap().mode,
                mode
            );
            for index in [0, 1, 2, 3, 4, 6, 8, 10, 12, 14] {
                let mut bad = words;
                bad[index] ^= 1;
                assert!(
                    decode(&bad, &[b'n', 0, mode, 0], mode).is_err(),
                    "word {index}"
                );
            }
            for wrong in [b'p', b'x', b'n', 0] {
                assert!(decode(&words, &[b'n', 0, wrong, 0], wrong).is_err());
            }
        }
    }
    #[test]
    fn duplicate_or_missing_authority_is_denied() {
        let original = record(b's');
        for tag in [25, 31, 0xa001, 0xa002] {
            let mut words = original;
            words[13] = tag;
            words[14] = words[6];
            assert!(decode(&words, &[b'n', 0, b's', 0], b's').is_err());
        }
        for tag_at in [5, 7, 9, 11] {
            let mut words = original;
            words[tag_at] = 0;
            assert!(decode(&words, &[b'n', 0, b's', 0], b's').is_err());
        }
        let mut words = original;
        words[13..].fill(1);
        assert!(decode(&words, &[b'n', 0, b's', 0], b's').is_err());
    }
}
