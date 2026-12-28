use crate::le::idx;
const ELF_MAGIC: [u8; 4] = *b"\x7fELF";
const ELFCLASS64: u8 = 2;
const ELFDATA2LSB: u8 = 1;
const ELF64_EHDR_BYTES: usize = 64;
const ELF64_SHDR_BYTES: usize = 64;
const MAX_SECTIONS: usize = 128;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    TooShort,
    BadMagic,
    UnsupportedElf,
    BadSectionTable,
    BadSectionBounds,
    MissingShstrtab,
}

/// Bounds-checked borrowed view over an ELF64 GSP-RM firmware image.
#[derive(Clone, Copy, Debug)]
pub struct GspFirmware<'a> {
    bytes: &'a [u8],
    shoff: usize,
    shnum: usize,
    shstr_off: usize,
    shstr_size: usize,
}

impl<'a> GspFirmware<'a> {
    /// Validates the ELF64 header, section header table, `.shstrtab`, and every section's bounds.
    pub fn parse(bytes: &'a [u8]) -> Result<Self, Error> {
        if bytes.len() < ELF64_EHDR_BYTES {
            return Err(Error::TooShort);
        }
        if bytes[0..4] != ELF_MAGIC {
            return Err(Error::BadMagic);
        }
        if bytes[4] != ELFCLASS64 || bytes[5] != ELFDATA2LSB {
            return Err(Error::UnsupportedElf);
        }
        let shoff = usize::try_from(idx::u64(bytes, 40)).map_err(|_| Error::BadSectionTable)?;
        let shentsize = usize::from(idx::u16(bytes, 58));
        let shnum = usize::from(idx::u16(bytes, 60));
        let shstrndx = usize::from(idx::u16(bytes, 62));
        if shentsize != ELF64_SHDR_BYTES || shnum == 0 || shnum > MAX_SECTIONS || shstrndx >= shnum
        {
            return Err(Error::BadSectionTable);
        }
        let table_bytes = shnum
            .checked_mul(ELF64_SHDR_BYTES)
            .ok_or(Error::BadSectionTable)?;
        let table_end = shoff
            .checked_add(table_bytes)
            .ok_or(Error::BadSectionTable)?;
        if table_end > bytes.len() {
            return Err(Error::BadSectionTable);
        }
        for i in 0..shnum {
            let hdr = shoff + i * ELF64_SHDR_BYTES;
            let sh_type = idx::u32(bytes, hdr + 4);
            // SHT_NULL (0) and SHT_NOBITS (8) have no file payload.
            if sh_type == 0 || sh_type == 8 {
                continue;
            }
            let off =
                usize::try_from(idx::u64(bytes, hdr + 24)).map_err(|_| Error::BadSectionBounds)?;
            let sz =
                usize::try_from(idx::u64(bytes, hdr + 32)).map_err(|_| Error::BadSectionBounds)?;
            let end = off.checked_add(sz).ok_or(Error::BadSectionBounds)?;
            if end > bytes.len() {
                return Err(Error::BadSectionBounds);
            }
        }
        let str_hdr = shoff + shstrndx * ELF64_SHDR_BYTES;
        let shstr_type = idx::u32(bytes, str_hdr + 4);
        if shstr_type != 3 {
            // Must be SHT_STRTAB (3); reject SHT_NULL / SHT_NOBITS / other sections.
            return Err(Error::MissingShstrtab);
        }
        let shstr_off =
            usize::try_from(idx::u64(bytes, str_hdr + 24)).map_err(|_| Error::MissingShstrtab)?;
        let shstr_size =
            usize::try_from(idx::u64(bytes, str_hdr + 32)).map_err(|_| Error::MissingShstrtab)?;
        if shstr_size == 0
            || shstr_off
                .checked_add(shstr_size)
                .is_none_or(|end| end > bytes.len())
        {
            return Err(Error::MissingShstrtab);
        }
        Ok(Self {
            bytes,
            shoff,
            shnum,
            shstr_off,
            shstr_size,
        })
    }

    /// Number of ELF sections.
    pub const fn section_count(&self) -> usize {
        self.shnum
    }

    fn section_name_matches(&self, sh_name: u32, target: &[u8]) -> bool {
        let start = sh_name as usize;
        if start >= self.shstr_size {
            return false;
        }
        let tail = &self.bytes[self.shstr_off + start..self.shstr_off + self.shstr_size];
        // An exact name must have a NUL immediately after the target, with no
        // earlier NUL. Never scan an arbitrarily long unrelated name.
        if tail.get(target.len()) != Some(&0) {
            return false;
        }
        let mut i = 0;
        while i < target.len() {
            let byte = core::hint::black_box(tail[i]);
            if byte == 0 || byte != target[i] {
                return false;
            }
            i += 1;
        }
        true
    }
}
