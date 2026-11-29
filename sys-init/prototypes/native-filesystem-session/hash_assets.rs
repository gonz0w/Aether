// SPDX-License-Identifier: BSD-2-Clause
//! AEPH0001/AEPA0001 immutable boot reference; provenance belongs to the selected mapping.
#[cfg(not(any(fs_package_mawk, native_package_mawk)))]
pub const DESCRIPTOR_BYTES: usize = 128;
#[cfg(any(fs_package_mawk, native_package_mawk))]
pub const DESCRIPTOR_BYTES: usize = 192;
#[cfg(not(any(fs_package_mawk, native_package_mawk)))]
pub const ASSET_COUNT: usize = 4;
#[cfg(any(fs_package_mawk, native_package_mawk))]
pub const ASSET_COUNT: usize = 6;
pub const SCRIPT_BYTES: usize = 41089;
#[cfg(not(any(fs_package_mawk, native_package_mawk)))]
pub const TOOL_BYTES: usize = 96 * 1024;
#[cfg(any(fs_package_mawk, native_package_mawk))]
pub const TOOL_BYTES: usize = 272 * 1024;
#[cfg(not(any(fs_package_mawk, native_package_mawk)))]
pub const MAX_BYTES: usize = 237831;
#[cfg(any(fs_package_mawk, native_package_mawk))]
pub const MAX_BYTES: usize = 72 * 4096;
#[derive(Clone, Copy)]
pub struct Payload<'a> {
    objects: [&'a [u8]; ASSET_COUNT],
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Shape,
    Length,
    Identity,
    Reserved,
    Layout,
    Input,
}
fn word(raw: &[u8], at: usize) -> usize {
    u32::from_le_bytes(raw[at..at + 4].try_into().unwrap()) as usize
}
impl<'a> Payload<'a> {
    /// Expected lengths come from the frozen build, not the boot descriptor.
    #[cfg(not(any(fs_package_mawk, native_package_mawk)))]
    pub fn parse(raw: &'a [u8], tools: [usize; 2]) -> Result<Self, Error> {
        if raw.len() < 128
            || raw.len() > MAX_BYTES
            || &raw[..8] != b"AEPH0001"
            || word(raw, 8) != 1
            || word(raw, 12) != 4
        {
            return Err(Error::Shape);
        }
        if word(raw, 16) != raw.len() || tools.iter().any(|n| *n == 0 || *n > TOOL_BYTES) {
            return Err(Error::Length);
        }
        if raw[20..32].iter().any(|b| *b != 0) {
            return Err(Error::Reserved);
        }
        let expected = [SCRIPT_BYTES, tools[0], tools[1], 6];
        let mut end = 128usize;
        let mut objects = [&raw[..0]; 4];
        for i in 0..4 {
            let at = 32 + 24 * i;
            if word(raw, at) != i + 1 {
                return Err(Error::Identity);
            }
            if raw[at + 12..at + 24].iter().any(|b| *b != 0) {
                return Err(Error::Reserved);
            }
            if word(raw, at + 4) != end || word(raw, at + 8) != expected[i] {
                return Err(Error::Layout);
            }
            let next = end
                .checked_add(expected[i])
                .filter(|n| *n <= raw.len())
                .ok_or(Error::Length)?;
            objects[i] = &raw[end..next];
            end = next;
        }
        if end != raw.len() {
            return Err(Error::Layout);
        }
        if objects[3] != b"abcdef" {
            return Err(Error::Input);
        }
        Ok(Self { objects })
    }
    #[cfg(any(fs_package_mawk, native_package_mawk))]
    pub fn parse(raw: &'a [u8], expected: [usize; 6]) -> Result<Self, Error> {
        if raw.len() < DESCRIPTOR_BYTES
            || raw.len() > MAX_BYTES
            || &raw[..8] != b"AEPA0001"
            || word(raw, 8) != 1
            || word(raw, 12) != 6
        {
            return Err(Error::Shape);
        }
        if word(raw, 16) != raw.len()
            || !(1..=512).contains(&expected[0])
            || !(1..=TOOL_BYTES).contains(&expected[1])
            || expected[2] != 3101
            || expected[3] != 1757
            || expected[4..].iter().any(|n| !(1..=4096).contains(n))
        {
            return Err(Error::Length);
        }
        if raw[20..32]
            .iter()
            .chain(raw[176..192].iter())
            .any(|b| *b != 0)
        {
            return Err(Error::Reserved);
        }
        let mut end = DESCRIPTOR_BYTES;
        let mut objects = [&raw[..0]; 6];
        for i in 0..6 {
            let at = 32 + 24 * i;
            if word(raw, at) != i + 1 {
                return Err(Error::Identity);
            }
            if raw[at + 12..at + 24].iter().any(|b| *b != 0) {
                return Err(Error::Reserved);
            }
            if word(raw, at + 4) != end || word(raw, at + 8) != expected[i] {
                return Err(Error::Layout);
            }
            let next = end
                .checked_add(expected[i])
                .filter(|n| *n <= raw.len())
                .ok_or(Error::Length)?;
            objects[i] = &raw[end..next];
            end = next;
        }
        if end != raw.len() {
            return Err(Error::Layout);
        }
        Ok(Self { objects })
    }
    pub fn bytes(&self, id: usize) -> Result<&'a [u8], Error> {
        self.objects
            .get(id.checked_sub(1).ok_or(Error::Identity)?)
            .copied()
            .ok_or(Error::Identity)
    }
    pub fn seed_mutations(&self) -> usize {
        #[cfg(not(any(fs_package_mawk, native_package_mawk)))]
        {
            19 + self.objects[1].len().div_ceil(4096) + self.objects[2].len().div_ceil(4096)
        }
        #[cfg(any(fs_package_mawk, native_package_mawk))]
        {
            7 + self
                .objects
                .iter()
                .map(|bytes| bytes.len().div_ceil(4096))
                .sum::<usize>()
        }
    }
}
#[cfg(all(test, not(any(fs_package_mawk, native_package_mawk))))]
mod tests {
    extern crate std;
    use super::*;
    fn fixture() -> std::vec::Vec<u8> {
        let sizes = [SCRIPT_BYTES, 23, 27, 6];
        let mut raw = std::vec![0;128+sizes.iter().sum::<usize>()];
        raw[..8].copy_from_slice(b"AEPH0001");
        for (at, value) in [(8, 1), (12, 4), (16, raw.len())] {
            raw[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
        }
        let mut end = 128;
        for (i, size) in sizes.into_iter().enumerate() {
            for (at, value) in [
                (32 + 24 * i, i + 1),
                (36 + 24 * i, end),
                (40 + 24 * i, size),
            ] {
                raw[at..at + 4].copy_from_slice(&(value as u32).to_le_bytes());
            }
            end += size;
        }
        raw[end - 6..].copy_from_slice(b"abcdef");
        raw
    }
    #[test]
    fn exact_layout_has_checked_borrowed_slices_and_derived_mutations() {
        let raw = fixture();
        let p = Payload::parse(&raw, [23, 27]).unwrap();
        assert_eq!(p.bytes(1).unwrap().len(), SCRIPT_BYTES);
        assert_eq!(p.bytes(4).unwrap(), b"abcdef");
        assert_eq!(p.seed_mutations(), 21);
        assert_eq!(p.bytes(0), Err(Error::Identity));
    }
    #[test]
    fn malformed_descriptors_and_unmatched_build_lengths_never_publish() {
        let raw = fixture();
        for (at, value) in [
            (8, 2),
            (12, 5),
            (16, 1),
            (20, 1),
            (32, 2),
            (36, 129),
            (40, 1),
            (44, 1),
            (56, 1),
            (60, 1),
            (raw.len() - 1, 0),
        ] {
            let mut bad = raw.clone();
            bad[at] = if bad[at] == value {
                value ^ 0xff
            } else {
                value
            };
            assert!(Payload::parse(&bad, [23, 27]).is_err(), "offset {at}");
        }
        assert!(Payload::parse(&raw[..raw.len() - 1], [23, 27]).is_err());
        assert!(Payload::parse(&raw, [24, 27]).is_err());
        assert!(Payload::parse(&raw, [0, 27]).is_err());
    }
}
