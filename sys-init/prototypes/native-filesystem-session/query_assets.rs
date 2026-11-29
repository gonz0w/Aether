// SPDX-License-Identifier: BSD-2-Clause
//! Checked package query reference shared by cold readers and both seed stages.
use core::convert::TryInto;

pub const HEADER: usize = 1024;
pub const TOOL_CAP: usize = 272 * 1024;
pub const COUNT: usize = 10;
const LENGTHS: [usize; COUNT] = [0, 19, 0, 1208, 0, 9717, 4422, 41089, 3101, 1757];

#[derive(Clone, Copy)]
pub struct Payload<'a>(&'a [u8]);

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Invalid;

fn word(bytes: &[u8], at: usize) -> usize {
    u32::from_le_bytes(bytes[at..at + 4].try_into().unwrap()) as usize
}

#[derive(Clone, Copy)]
pub struct Member<'a> {
    pub length: usize,
    pub digest: &'a [u8; 32],
    pub seed_bytes: Option<&'a [u8]>,
}

impl<'a> Payload<'a> {
    pub fn parse(raw: &'a [u8], expected_phase: u8) -> Result<Self, Invalid> {
        if !(1..=4).contains(&expected_phase)
            || !(HEADER..=72 * 4096).contains(&raw.len())
            || &raw[..8] != b"AEPQ0001"
            || word(raw, 8) != 1
            || word(raw, 12) != expected_phase as usize
            || word(raw, 16) != COUNT
            || word(raw, 20) != raw.len()
            || raw[24..64].iter().any(|b| *b != 0)
            || raw[64 + COUNT * 64..HEADER].iter().any(|b| *b != 0)
        {
            return Err(Invalid);
        }
        let mut end = HEADER;
        for (index, expected) in LENGTHS.iter().enumerate() {
            let row = &raw[64 + index * 64..128 + index * 64];
            let bytes = word(row, 8);
            let tool = matches!(index, 0 | 4);
            if word(row, 0) != index + 1
                || word(row, 4) != if tool { 0o700 } else { 0o600 }
                || (tool && !(1..=TOOL_CAP).contains(&bytes))
                || (!tool && bytes != *expected)
                || row[48..].iter().any(|b| *b != 0)
            {
                return Err(Invalid);
            }
            let selected = expected_phase == if index < 4 { 1 } else { 2 };
            let offset = word(row, 12);
            if selected && bytes > 0 {
                if offset != end || bytes > raw.len() - end {
                    return Err(Invalid);
                }
                end += bytes;
            } else if offset != 0 {
                return Err(Invalid);
            }
        }
        let result = Self(raw);
        if end != raw.len() || result.seed_mutations() > 80 {
            return Err(Invalid);
        }
        Ok(result)
    }

    pub fn phase(self) -> u8 {
        self.0[12]
    }

    pub fn member(self, id: usize) -> Result<Member<'a>, Invalid> {
        if !(1..=COUNT).contains(&id) {
            return Err(Invalid);
        }
        let row = &self.0[id * 64..id * 64 + 64];
        let length = word(row, 8);
        let offset = word(row, 12);
        let selected = self.phase() == if id <= 4 { 1 } else { 2 };
        Ok(Member {
            length,
            digest: row[16..48].try_into().unwrap(),
            seed_bytes: selected.then(|| &self.0[offset..offset + length]),
        })
    }

    pub fn seed_mutations(self) -> usize {
        let (ids, creates) = match self.phase() {
            1 => (1..=4, 10), // six directories and four files
            2 => (5..=10, 6),
            _ => return 0,
        };
        creates
            + ids
                .map(|id| word(self.0, id * 64 + 8).div_ceil(4096))
                .sum::<usize>()
    }
}
