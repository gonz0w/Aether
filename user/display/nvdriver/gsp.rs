// SPDX-License-Identifier: BSD-2-Clause
//! Metadata inventory only. Never authenticate, expose or execute the contents.
use core::ops::Range;

include!("gsp_elf.rs");

#[derive(Debug, PartialEq, Eq)]
pub struct FirmwareSizes {
    pub image_bytes: usize,
    pub signature_bytes: usize,
}

const VERSION: &[u8] = b"580.178.04";
const NAMES: [&[u8]; 3] = [b".fwversion", b".fwimage", b".fwsignature_ga10x"];

fn overlaps(a: &Range<usize>, b: &Range<usize>) -> bool {
    a.start < b.end && b.start < a.end
}

/// Report the sizes of the GA10x sections in a supplied R580 container.
/// Presence of a signature section carries no assurance about its contents.
pub fn inspect_ga10x(bytes: &[u8]) -> Option<FirmwareSizes> {
    let elf = GspFirmware::parse(bytes).ok()?;
    let headers = elf.shoff..elf.shoff + elf.section_count() * ELF64_SHDR_BYTES;
    let names = elf.shstr_off..elf.shstr_off + elf.shstr_size;
    if bytes[6] != 1
        || headers.start < ELF64_EHDR_BYTES
        || names.start < ELF64_EHDR_BYTES
        || overlaps(&headers, &names)
    {
        return None;
    }
    let mut sections = [None, None, None];
    for i in 0..elf.section_count() {
        let h = elf.shoff + i * ELF64_SHDR_BYTES;
        let name = idx::u32(bytes, h);
        let Some(slot) = NAMES.iter().position(|n| elf.section_name_matches(name, n)) else {
            continue;
        };
        // Accept only one nonempty file-backed PROGBITS section per role.
        if idx::u32(bytes, h + 4) != 1 || sections[slot].is_some() {
            return None;
        }
        // The pinned reader checked every file-backed offset and length.
        let start = idx::u64(bytes, h + 24) as usize;
        let len = idx::u64(bytes, h + 32) as usize;
        let range = start..start + len;
        if len == 0
            || start < ELF64_EHDR_BYTES
            || overlaps(&range, &headers)
            || overlaps(&range, &names)
            || sections.iter().flatten().any(|r| overlaps(&range, r))
        {
            return None;
        }
        sections[slot] = Some(range);
    }
    let [Some(version), Some(image), Some(signature)] = sections else {
        return None;
    };
    let version = &bytes[version];
    if version.len() > 128
        || !version.starts_with(VERSION)
        || !version[VERSION.len()..].iter().all(|&c| c == 0)
    {
        return None;
    }
    Some(FirmwareSizes {
        image_bytes: image.len(),
        signature_bytes: signature.len(),
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn header(data: &mut [u8], index: usize, name: u32, kind: u32, offset: u64, length: u64) {
        let h = 64 + index * 64;
        data[h..h + 4].copy_from_slice(&name.to_le_bytes());
        data[h + 4..h + 8].copy_from_slice(&kind.to_le_bytes());
        data[h + 24..h + 32].copy_from_slice(&offset.to_le_bytes());
        data[h + 32..h + 40].copy_from_slice(&length.to_le_bytes());
    }

    fn fixture() -> [u8; 560] {
        let mut data = [0; 560];
        data[..7].copy_from_slice(b"\x7fELF\x02\x01\x01");
        data[40] = 64;
        data[58] = 64;
        data[60] = 6;
        data[62] = 1;
        let names = b"\0.fwversion\0.fwimage\0.fwsignature_ga10x\0";
        data[448..448 + names.len()].copy_from_slice(names);
        header(&mut data, 1, 0, 3, 448, names.len() as u64);
        header(&mut data, 2, 1, 1, 496, 12);
        header(&mut data, 3, 12, 1, 512, 32);
        header(&mut data, 4, 21, 1, 544, 16);
        data[496..506].copy_from_slice(b"580.178.04");
        data
    }

    #[test]
    fn inventory_requires_complete_container() {
        let data = fixture();
        assert_eq!(
            inspect_ga10x(&data),
            Some(FirmwareSizes {
                image_bytes: 32,
                signature_bytes: 16
            })
        );
        for end in 0..data.len() {
            assert_eq!(inspect_ga10x(&data[..end]), None);
        }
    }

    #[test]
    fn reject_wrong_profile_and_ambiguous_sections() {
        for index in [0, 4, 5, 6, 58, 60, 62, 449, 460, 469, 486, 496, 507] {
            let mut data = fixture();
            data[index] ^= 1;
            assert_eq!(inspect_ga10x(&data), None, "byte {index}");
        }
        for (index, name, kind, offset, len) in [
            (5, 12, 1, 508, 4),
            (3, 12, 8, 512, 32),
            (4, 21, 1, 544, 0),
            (4, 21, 1, 543, 16),
            (3, 12, 1, 0, 32),
            (3, 12, 1, 64, 32),
            (3, 12, 1, 448, 32),
            (4, 21, 1, u64::MAX, 16),
            (1, 0, 3, 64, 40),
        ] {
            let mut data = fixture();
            header(&mut data, index, name, kind, offset, len);
            assert_eq!(inspect_ga10x(&data), None);
        }
    }
}
