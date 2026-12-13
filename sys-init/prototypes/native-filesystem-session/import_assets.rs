// SPDX-License-Identifier: BSD-2-Clause
//! Pinned inputs and launch arguments for the selected bytecount import roles.
use core::convert::TryInto;

pub const HEADER: usize = 2048;
pub const COUNT: usize = 19;
pub const TOOL_CAP: usize = 272 * 1024;
const ARG_BYTES: usize = 1152;
const FIXED_LENGTHS: [Option<usize>; COUNT] = [
    None,
    Some(19),
    Some(0),
    Some(18531),
    None,
    Some(9717),
    Some(4422),
    Some(41089),
    Some(3101),
    Some(1757),
    Some(519),
    None,
    None,
    None,
    None,
    Some(0),
    None,
    Some(1286),
    Some(6),
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Invalid;

#[derive(Clone, Copy)]
pub struct Payload<'a>(&'a [u8]);

#[derive(Clone, Copy)]
pub struct Member<'a> {
    pub length: usize,
    pub digest: &'a [u8; 32],
    pub seed_bytes: Option<&'a [u8]>,
}

fn word(raw: &[u8], at: usize) -> usize {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap()) as usize
}

fn selected(phase: u8, id: usize) -> bool {
    match phase {
        1 => id <= 3,
        2 => id == 5,
        3 => id == 4 || id >= 6,
        _ => false,
    }
}

impl<'a> Payload<'a> {
    pub fn parse(raw: &'a [u8], phase: u8) -> Result<Self, Invalid> {
        if !(1..=8).contains(&phase)
            || !(HEADER..=72 * 4096).contains(&raw.len())
            || &raw[..8] != b"AEPQ0002"
            || word(raw, 8) != 2
            || word(raw, 12) != usize::from(phase)
            || word(raw, 16) != COUNT
            || word(raw, 20) != raw.len()
            || raw[24..64]
                .iter()
                .chain(&raw[(COUNT + 1) * 64..HEADER])
                .any(|v| *v != 0)
        {
            return Err(Invalid);
        }
        let mut offset = HEADER;
        let result = Self(raw);
        for (n, fixed) in FIXED_LENGTHS.into_iter().enumerate() {
            let id = n + 1;
            let row = result.row(id);
            let bytes = word(row, 8);
            let tool = matches!(id, 1 | 5);
            let limit = if tool {
                TOOL_CAP
            } else if id == 17 {
                48 * 1024
            } else {
                65536
            };
            if word(row, 0) != id
                || word(row, 4) != if tool { 0o700 } else { 0o600 }
                || bytes > limit
                || fixed.map_or(bytes == 0, |expected| bytes != expected)
                || row[48..].iter().any(|v| *v != 0)
            {
                return Err(Invalid);
            }
            if selected(phase, id) && bytes != 0 {
                if word(row, 12) != offset || bytes > raw.len() - offset {
                    return Err(Invalid);
                }
                offset += bytes;
            } else if word(row, 12) != 0 {
                return Err(Invalid);
            }
        }
        if offset != raw.len() || result.seed_mutations() > 80 {
            return Err(Invalid);
        }
        Ok(result)
    }

    fn row(self, id: usize) -> &'a [u8] {
        &self.0[id * 64..(id + 1) * 64]
    }

    pub fn phase(self) -> u8 {
        self.0[12]
    }

    pub fn member(self, id: usize) -> Result<Member<'a>, Invalid> {
        if !(1..=COUNT).contains(&id) {
            return Err(Invalid);
        }
        let row = self.row(id);
        let length = word(row, 8);
        let offset = word(row, 12);
        Ok(Member {
            length,
            digest: row[16..48].try_into().unwrap(),
            seed_bytes: selected(self.phase(), id).then(|| &self.0[offset..offset + length]),
        })
    }

    pub fn seed_mutations(self) -> usize {
        let directories = if self.phase() == 1 { 8 } else { 0 };
        directories
            + (1..=COUNT)
                .filter(|id| selected(self.phase(), *id))
                .map(|id| 1 + word(self.row(id), 8).div_ceil(4096))
                .sum::<usize>()
    }

    /// Full stdout for the selected command. Run writes its checked result
    /// through a FILE descriptor, so that phase has no console stdout.
    pub fn expected_output(self, out: &mut [u8; 512]) -> Result<usize, Invalid> {
        out.fill(0);
        let mut used = 0;
        let mut append = |value: &[u8]| {
            let end = used + value.len();
            out[used..end].copy_from_slice(value);
            used = end;
        };
        match self.phase() {
            4 => {
                append(b"native-imported\tbytecount\t");
                append(&hex(self.member(12)?.digest));
                append(b"\n");
            }
            5 => append(b"bytecount\t0.1\tdependency\n"),
            6 => {
                for (id, path, mode) in [
                    (17, b"usr/local/bin/bytecount".as_slice(), b"\t0755\n"),
                    (
                        18,
                        b"usr/local/share/licenses/bytecount/LICENSE".as_slice(),
                        b"\t0644\n",
                    ),
                ] {
                    let member = self.member(id)?;
                    append(path);
                    append(b"\t");
                    append(&hex(member.digest));
                    append(b"\t");
                    let mut digits = [0; 5];
                    let mut at = digits.len();
                    let mut n = member.length;
                    loop {
                        at -= 1;
                        digits[at] = b'0' + (n % 10) as u8;
                        n /= 10;
                        if n == 0 {
                            break;
                        }
                    }
                    append(&digits[at..]);
                    append(mode);
                }
            }
            7 => append(b"verified\tstaged-regular-files\n"),
            8 => (),
            _ => return Err(Invalid),
        }
        Ok(used)
    }

    /// Called only after the matched Owner verifies the trusted manifest and
    /// the persisted inputs. Descriptor and target pins come from distinct rows.
    pub fn launch_arguments(self, out: &mut [u8; ARG_BYTES]) -> Result<(), Invalid> {
        let pins = [hex(self.member(12)?.digest), hex(self.member(14)?.digest)];
        let import: &[&[u8]] = &[
            b"sh",
            b"/pm/mk/binary.sh",
            b"native-import",
            b"/pkg",
            b"/bundle",
            &pins[0],
            &pins[1],
        ];
        let argv: &[&[u8]] = match self.phase() {
            4 => import,
            5 => &[b"sh", b"/pm/mk/state.sh", b"list", b"/pkg"],
            6 => &[b"sh", b"/pm/mk/state.sh", b"files", b"/pkg", b"bytecount"],
            7 => &[b"sh", b"/pm/mk/state.sh", b"verify", b"/pkg"],
            // Keep the final external command in a child. Slot 1 cannot exec.
            8 => &[
                b"sh",
                b"-c",
                b"/pkg/stage/bytecount/usr/local/bin/bytecount --decimal < /pkg/input > /pkg/output; exit $?",
            ],
            _ => return Err(Invalid),
        };
        let env: &[&[u8]] = &[
            b"PATH=/pm/bin",
            b"LC_ALL=C",
            b"HOME=/pm",
            b"PWD=/pm",
            b"ROOT=/pkg",
            b"TMPDIR=/tmp",
        ];
        let mut record = [0; ARG_BYTES];
        let mut used = 0;
        for (entries, base) in [(argv, 16), (env, 56)] {
            for (i, value) in entries.iter().enumerate() {
                record[base + i * 2..base + i * 2 + 2]
                    .copy_from_slice(&(used as u16).to_le_bytes());
                record[128 + used..128 + used + value.len()].copy_from_slice(value);
                used += value.len() + 1;
            }
        }
        record[0] = argv.len() as u8;
        record[2] = env.len() as u8;
        record[4..6].copy_from_slice(&(used as u16).to_le_bytes());
        record[6] = 1;
        *out = record;
        Ok(())
    }
}

pub fn hex(bytes: &[u8; 32]) -> [u8; 64] {
    let mut result = [0; 64];
    let digits = b"0123456789abcdef";
    for (i, byte) in bytes.iter().copied().enumerate() {
        result[2 * i] = digits[(byte >> 4) as usize];
        result[2 * i + 1] = digits[(byte & 15) as usize];
    }
    result
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture(phase: u8) -> [u8; HEADER] {
        let mut data = [0; HEADER];
        data[..8].copy_from_slice(b"AEPQ0002");
        for (at, n) in [
            (8, 2),
            (12, phase as u32),
            (16, COUNT as u32),
            (20, HEADER as u32),
        ] {
            data[at..at + 4].copy_from_slice(&n.to_le_bytes());
        }
        for (n, fixed) in FIXED_LENGTHS.iter().enumerate() {
            let id = n + 1;
            let row = &mut data[id * 64..(id + 1) * 64];
            for (at, v) in [
                (0, id as u32),
                (
                    4,
                    if matches!(id, 1 | 5) {
                        0o700_u32
                    } else {
                        0o600
                    },
                ),
                (8, fixed.unwrap_or(1) as u32),
            ] {
                row[at..at + 4].copy_from_slice(&v.to_le_bytes());
            }
            row[16..48].fill(id as u8);
        }
        data
    }

    #[test]
    fn import_arguments_use_independent_manifest_pins() {
        let data = fixture(4);
        let p = Payload::parse(&data, 4).unwrap();
        let mut launch = [0xa5; ARG_BYTES];
        p.launch_arguments(&mut launch).unwrap();
        assert_eq!(&launch[..4], &[7, 0, 6, 0]);
        assert_eq!(&launch[8..16], &[0; 8]);
        for (slot, byte) in [(5, b'c'), (6, b'e')] {
            let offset =
                u16::from_le_bytes(launch[16 + slot * 2..18 + slot * 2].try_into().unwrap())
                    as usize;
            assert_eq!(
                &launch[128 + offset..192 + offset],
                &[b'0', byte].repeat(32)
            );
        }
        let mut output = [0; 512];
        let n = p.expected_output(&mut output).unwrap();
        assert_eq!(n, b"native-imported\tbytecount\t".len() + 65);
        assert_eq!(output[n - 1], b'\n');
    }

    #[test]
    fn mismatched_role_and_reserved_bytes_refuse() {
        let mut data = fixture(7);
        assert!(Payload::parse(&data, 7).is_ok());
        assert!(Payload::parse(&data, 6).is_err());
        data[24] = 1;
        assert!(Payload::parse(&data, 7).is_err());
    }
}
