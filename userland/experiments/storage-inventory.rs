// SPDX-License-Identifier: BSD-2-Clause
//! AEINV001 copied observations. Decoding supplies no access or target claim.

pub const BYTES: usize = 112;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Row {
    pub id: u64,
    pub bytes: u64,
    pub logical: u32,
    pub physical: u32,
    pub slot: u8,
    pub flags: u8,
    pub partitions: u8,
    pub pool: u8,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Snapshot<'a> {
    raw: &'a [u8; BYTES],
}

impl<'a> Snapshot<'a> {
    pub fn decode(raw: &'a [u8; BYTES]) -> Result<Self, ()> {
        if &raw[..8] != b"AEINV001" || u64::from_le_bytes(raw[8..16].try_into().unwrap()) == 0 {
            return Err(());
        }
        let snapshot = Self { raw };
        for i in 0..3 {
            let row = snapshot.row(i);
            let at = 16 + i * 32;
            if row.id == 0
                || row.bytes == 0
                || raw[at + 28..at + 32] != [0; 4]
                || row.flags & !31 != 0
                || row.flags & 8 == 0
                || row.slot != [0, 5, 6][i]
            {
                return Err(());
            }
            if i == 0 {
                if row.flags != 15
                    || row.bytes % 2048 != 0
                    || row.logical != 2048
                    || row.physical != 0
                    || row.partitions != 255
                    || row.pool != 255
                {
                    return Err(());
                }
            } else if row.logical != 512
                || row.physical != 512
                || row.bytes % 512 != 0
                || row.flags & 2 != 0
                || (row.partitions != 0 && !snapshot.read_only_gpt(i))
                || row.pool > 1
                || (row.pool == 1 && (row.flags & 4 == 0 || row.flags & 16 != 0))
                || (row.flags & 16 != 0 && row.pool != 0)
            {
                return Err(());
            }
            for previous in 0..i {
                if snapshot.row(previous).id == row.id {
                    return Err(());
                }
            }
        }
        Ok(snapshot)
    }

    // Only the GPT worker accepts the partitioned inspection profile.
    fn read_only_gpt(self, index: usize) -> bool {
        let seed = self.row(1);
        let disk = self.row(2);
        cfg!(storage_gpt)
            && index == 2
            && seed.flags == 13
            && seed.bytes == 1 << 30
            && seed.pool == 1
            && disk.flags == 9
            && disk.bytes == 1 << 29
            && disk.partitions == 2
            && disk.pool == 0
    }

    pub fn generation(self) -> u64 {
        u64::from_le_bytes(self.raw[8..16].try_into().unwrap())
    }

    pub fn row(self, index: usize) -> Row {
        let raw = &self.raw[16 + index * 32..16 + (index + 1) * 32];
        Row {
            id: u64::from_le_bytes(raw[..8].try_into().unwrap()),
            bytes: u64::from_le_bytes(raw[8..16].try_into().unwrap()),
            logical: u32::from_le_bytes(raw[16..20].try_into().unwrap()),
            physical: u32::from_le_bytes(raw[20..24].try_into().unwrap()),
            slot: raw[24],
            flags: raw[25],
            partitions: raw[26],
            pool: raw[27],
        }
    }
}

#[cfg(test)]
pub fn fixture() -> [u8; BYTES] {
    let mut raw = [0; BYTES];
    raw[..8].copy_from_slice(b"AEINV001");
    raw[8] = 1;
    for (i, (size, logical, physical, slot, flags, partitions, pool)) in [
        (8_718_336u64, 2048u32, 0u32, 0, 15, 255, 255),
        (1_073_741_824, 512, 512, 5, 13, 0, 1),
        (67_108_864, 512, 512, 6, 24, 0, 0),
    ]
    .into_iter()
    .enumerate()
    {
        let at = 16 + i * 32;
        raw[at..at + 8].copy_from_slice(&(i as u64 + 1).to_le_bytes());
        raw[at + 8..at + 16].copy_from_slice(&size.to_le_bytes());
        raw[at + 16..at + 20].copy_from_slice(&logical.to_le_bytes());
        raw[at + 20..at + 24].copy_from_slice(&physical.to_le_bytes());
        raw[at + 24..at + 28].copy_from_slice(&[slot, flags, partitions, pool]);
    }
    raw
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn known_observations_preserve_identity_when_disks_move() {
        let raw = fixture();
        let first = Snapshot::decode(&raw).unwrap();
        assert_eq!(first.generation(), 1);
        assert_eq!(first.row(1).bytes, 1 << 30);
        let mut moved = raw;
        moved[48..80].copy_from_slice(&raw[80..112]);
        moved[80..112].copy_from_slice(&raw[48..80]);
        moved[72] = 5;
        moved[104] = 6;
        let next = Snapshot::decode(&moved).unwrap();
        assert_eq!(first.row(1).id, next.row(2).id);
        assert_eq!(first.row(2).id, next.row(1).id);
    }

    #[test]
    fn aliases_unknown_ancestry_and_malformed_facts_reject() {
        let original = fixture();
        for at in [0, 32, 36, 40, 41, 44, 72, 74, 75, 76, 100, 105, 108] {
            let mut raw = original;
            raw[at] ^= 255;
            assert!(Snapshot::decode(&raw).is_err(), "offset {at}");
        }
        let mut zero_generation = original;
        zero_generation[8..16].fill(0);
        assert!(Snapshot::decode(&zero_generation).is_err());
        let mut raw = original;
        raw[80..88].copy_from_slice(&original[48..56]);
        assert!(Snapshot::decode(&raw).is_err());
        let mut raw = original;
        raw[105] &= !8;
        assert!(Snapshot::decode(&raw).is_err());
    }

    #[test]
    fn partitioned_target_requires_gpt_worker_and_exact_protected_roles() {
        let mut raw = fixture();
        raw[88..96].copy_from_slice(&(1u64 << 29).to_le_bytes());
        raw[105..107].copy_from_slice(&[9, 2]);
        assert_eq!(Snapshot::decode(&raw).is_ok(), cfg!(storage_gpt));
        for at in [56, 73, 74, 75, 90, 104, 105, 106, 107] {
            let mut changed = raw;
            changed[at] ^= 1;
            assert!(Snapshot::decode(&changed).is_err(), "offset {at}");
        }
    }

    #[test]
    fn read_only_observation_is_retained_without_eligibility() {
        let mut raw = fixture();
        raw[105] |= 1;
        let snapshot = Snapshot::decode(&raw).unwrap();
        assert_eq!(snapshot.row(2).flags & 1, 1);
        // A protected collection can be represented without suggesting a target.
        raw[105] = 13;
        raw[107] = 1;
        assert!(Snapshot::decode(&raw).is_ok());
    }
}
