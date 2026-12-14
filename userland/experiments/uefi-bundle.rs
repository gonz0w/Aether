// SPDX-License-Identifier: BSD-2-Clause
//! Fixed FAT32 sector preparation and readback for the installer ESP preview.
//! The caller supplies reviewed immutable files. This module performs no I/O.
#![no_std]

pub const SECTORS: u32 = 524_288;
pub const FILES: usize = 11;
pub const RESERVED: u32 = 32;
pub const FAT_SECTORS: u32 = 4_033;
pub const DATA_START: u32 = RESERVED + 2 * FAT_SECTORS;
pub const CLUSTERS: u32 = SECTORS - DATA_START;
const FIRST_FILE: u32 = 6;
const END: u32 = 0x0fff_ffff;
const LABEL: &[u8; 11] = b"AETHER ESP ";
const CONFIG_ALIAS: &[u8; 11] = b"LIMINE  CON";
const LIMITS: [usize; FILES] = [
    1 << 20,
    4096,
    16 << 20,
    4096,
    4096,
    4128,
    4096,
    16 << 20,
    16 << 10,
    16 << 10,
    4096,
];
const BOOT_NAMES: [[u8; 11]; 9] = [
    *b"AETHER     ",
    *b"PROTECT BIN",
    *b"DISPLAY BIN",
    *b"LIFE    BIN",
    *b"SMP     BIN",
    *b"NATIVE  BIN",
    *b"AETHER  TXT",
    *b"LIMINE  TXT",
    *b"TARGET  BIN",
];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Files,
    Range,
    Mismatch,
}

/// The file order is BOOTX64.EFI, limine.conf, kernel, protection, display,
/// lifecycle, SMP supervisor, native payload, both notices and target record.
pub struct Bundle<'a> {
    files: [&'a [u8]; FILES],
    starts: [u32; FILES],
    next: u32,
    serial: u32,
}

fn put16(out: &mut [u8], at: usize, value: u16) {
    out[at..at + 2].copy_from_slice(&value.to_le_bytes());
}

fn put32(out: &mut [u8], at: usize, value: u32) {
    out[at..at + 4].copy_from_slice(&value.to_le_bytes());
}

fn directory(out: &mut [u8; 512], slot: usize, name: &[u8; 11], cluster: u32) {
    entry(out, slot, name, 0x10, cluster, 0);
}

fn entry(
    out: &mut [u8; 512],
    slot: usize,
    name: &[u8; 11],
    attributes: u8,
    cluster: u32,
    size: u32,
) {
    let row = &mut out[slot * 32..slot * 32 + 32];
    row[..11].copy_from_slice(name);
    row[11] = attributes;
    // The FAT write date is mandatory. Use the start of its epoch (1980-01-01).
    put16(row, 24, 0x0021);
    put16(row, 20, (cluster >> 16) as u16);
    put16(row, 26, cluster as u16);
    put32(row, 28, size);
}

impl<'a> Bundle<'a> {
    pub fn new(files: [&'a [u8]; FILES], serial: u32) -> Result<Self, Error> {
        let mut starts = [0; FILES];
        let mut next = FIRST_FILE;
        for (index, file) in files.iter().enumerate() {
            if file.is_empty() || file.len() > LIMITS[index] {
                return Err(Error::Files);
            }
            starts[index] = next;
            next = next
                .checked_add(file.len().div_ceil(512) as u32)
                .ok_or(Error::Files)?;
        }
        if next > CLUSTERS + 2 {
            return Err(Error::Files);
        }
        Ok(Self {
            files,
            starts,
            next,
            serial,
        })
    }

    fn boot(&self, out: &mut [u8; 512]) {
        out[..3].copy_from_slice(&[0xeb, 0x58, 0x90]);
        out[3..11].copy_from_slice(b"AETHER  ");
        put16(out, 11, 512);
        out[13] = 1;
        put16(out, 14, RESERVED as u16);
        out[16] = 2;
        out[21] = 0xf8;
        put16(out, 24, 63);
        put16(out, 26, 255);
        put32(out, 28, 2048);
        put32(out, 32, SECTORS);
        put32(out, 36, FAT_SECTORS);
        put32(out, 44, 2);
        put16(out, 48, 1);
        put16(out, 50, 6);
        out[64] = 0x80;
        out[66] = 0x29;
        put32(out, 67, self.serial);
        out[71..82].copy_from_slice(LABEL);
        out[82..90].copy_from_slice(b"FAT32   ");
        // This UEFI volume contains no BIOS loader. Keep its boot-code jump local.
        out[90..93].copy_from_slice(&[0xf4, 0xeb, 0xfd]);
        out[510..].copy_from_slice(&[0x55, 0xaa]);
    }

    fn info(&self, out: &mut [u8; 512]) {
        put32(out, 0, 0x4161_5252);
        put32(out, 484, 0x6141_7272);
        put32(out, 488, CLUSTERS - (self.next - 2));
        put32(out, 492, self.next);
        put32(out, 508, 0xaa55_0000);
    }

    fn fat(&self, cluster: u32) -> u32 {
        match cluster {
            0 => 0x0fff_fff8,
            1 => END,
            2..FIRST_FILE => END,
            _ if cluster >= self.next => 0,
            _ => {
                if cluster + 1 == self.next || self.starts[1..].contains(&(cluster + 1)) {
                    END
                } else {
                    cluster + 1
                }
            }
        }
    }

    fn file_entry(&self, out: &mut [u8; 512], slot: usize, name: &[u8; 11], file: usize) {
        entry(
            out,
            slot,
            name,
            0x20,
            self.starts[file],
            self.files[file].len() as u32,
        );
    }

    fn root(&self, out: &mut [u8; 512]) {
        entry(out, 0, LABEL, 0x08, 0, 0);
        directory(out, 1, b"EFI        ", 3);
        let row = &mut out[64..96];
        row[0] = 0x41; // The only long-name entry, last and first in its sequence.
        row[11] = 0x0f;
        row[13] = CONFIG_ALIAS
            .iter()
            .fold(0u8, |sum, byte| sum.rotate_right(1).wrapping_add(*byte));
        let name = b"limine.conf";
        for (index, offset) in [1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30]
            .iter()
            .enumerate()
        {
            let value = if index < name.len() {
                u16::from(name[index])
            } else if index == name.len() {
                0
            } else {
                0xffff
            };
            put16(row, *offset, value);
        }
        self.file_entry(out, 3, CONFIG_ALIAS, 1);
        directory(out, 4, b"BOOT       ", 5);
    }

    /// Generate one volume-relative sector. Every unallocated byte is zero.
    pub fn sector(&self, lba: u32, out: &mut [u8; 512]) -> Result<(), Error> {
        out.fill(0);
        if lba >= SECTORS {
            return Err(Error::Range);
        }
        if lba < RESERVED {
            match lba {
                0 | 6 => self.boot(out),
                1 | 7 => self.info(out),
                _ => {}
            }
        } else if lba < DATA_START {
            let first = ((lba - RESERVED) % FAT_SECTORS) * 128;
            for offset in 0..128 {
                put32(out, offset * 4, self.fat(first + offset as u32));
            }
        } else {
            let cluster = lba - DATA_START + 2;
            match cluster {
                2 => self.root(out),
                3..=5 => {
                    directory(out, 0, b".          ", cluster);
                    directory(out, 1, b"..         ", if cluster == 4 { 3 } else { 0 });
                    if cluster == 3 {
                        directory(out, 2, b"BOOT       ", 4);
                    } else if cluster == 4 {
                        self.file_entry(out, 2, b"BOOTX64 EFI", 0);
                    } else {
                        for (index, name) in BOOT_NAMES.iter().enumerate() {
                            self.file_entry(out, index + 2, name, index + 2);
                        }
                    }
                }
                _ if cluster >= self.next => {}
                _ => {
                    for (index, first) in self.starts.iter().enumerate() {
                        let file = self.files[index];
                        let count = file.len().div_ceil(512) as u32;
                        if cluster >= *first && cluster - first < count {
                            let start = (cluster - first) as usize * 512;
                            let bytes = core::cmp::min(512, file.len() - start);
                            out[..bytes].copy_from_slice(&file[start..start + bytes]);
                            break;
                        }
                    }
                }
            }
        }
        Ok(())
    }

    /// Compare all sector bytes, including unused space, with the reviewed image.
    pub fn verify(&self, lba: u32, actual: &[u8; 512]) -> Result<(), Error> {
        let mut expected = [0; 512];
        self.sector(lba, &mut expected)?;
        if expected != *actual {
            return Err(Error::Mismatch);
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn reject_empty_oversized_and_outside_volume() {
        let mut files = [b"x".as_slice(); FILES];
        for index in 0..FILES {
            files[index] = b"";
            assert!(matches!(Bundle::new(files, 7), Err(Error::Files)));
            files[index] = b"x";
        }
        let big = [0; 4129];
        files[5] = &big;
        assert!(matches!(Bundle::new(files, 7), Err(Error::Files)));
        files[5] = &big[..4128];
        let image = Bundle::new(files, 7).unwrap();
        let mut sector = [0xff; 512];
        assert_eq!(image.sector(SECTORS, &mut sector), Err(Error::Range));
        assert_eq!(sector, [0; 512]);
        assert_eq!(image.verify(u32::MAX, &sector), Err(Error::Range));
    }

    #[test]
    fn copies_chains_padding_and_corruption() {
        let tail = [0x5a; 513];
        let mut files = [b"x".as_slice(); FILES];
        files[0] = &tail;
        let image = Bundle::new(files, 0x1234_5678).unwrap();
        let mut a = [0; 512];
        let mut b = [0; 512];
        for (first, second) in [(0, 6), (1, 7), (RESERVED, RESERVED + FAT_SECTORS)] {
            image.sector(first, &mut a).unwrap();
            image.sector(second, &mut b).unwrap();
            assert_eq!(a, b);
            image.verify(first, &a).unwrap();
            b[511] ^= 1;
            assert_eq!(image.verify(first, &b), Err(Error::Mismatch));
        }
        assert_eq!(image.fat(6), 7);
        assert_eq!(image.fat(7), END);
        assert_eq!(image.fat(8), END);
        image.sector(DATA_START + 5, &mut a).unwrap();
        assert_eq!(a[0], 0x5a);
        assert!(a[1..].iter().all(|byte| *byte == 0));
        image.sector(SECTORS - 1, &mut a).unwrap();
        assert_eq!(a, [0; 512]);
        a[0] = 1;
        assert_eq!(image.verify(SECTORS - 1, &a), Err(Error::Mismatch));
    }
}
