// SPDX-License-Identifier: BSD-2-Clause
//! Development Make disk preflight. No storage or grant operations.
#![no_std]

#[derive(Clone, Copy)]
pub struct Volume {
    pub free: u64,
    pub floor: u64,
    pub other: u64,
    /// Provider bound on all additional physical costs beyond logical bytes.
    pub overhead: u64,
}

#[derive(Clone, Copy)]
pub enum Profile {
    Fixed,
    Choices,
}

pub struct Plan {
    pub bytes: u64,
    pub mutations: u64,
    pub reserve: u64,
}

/// Model only. The service checks its maximum stage before creating a file.
pub fn preflight(profile: Profile, used: u64, volume: Option<Volume>) -> Option<Plan> {
    let required = 2 + (352u64 * 1024 - 64).div_ceil(4096);
    if 96u64.checked_sub(used)? < required {
        return None;
    }
    let bytes: u64 = match profile {
        Profile::Fixed => 333141,
        Profile::Choices => 352192,
    };
    let v = volume?;
    let reserve = bytes.checked_add(v.overhead)?;
    let available = v.free.checked_sub(v.other)?.checked_sub(v.floor)?;
    (available >= reserve).then_some(Plan {
        bytes,
        mutations: 2 + bytes.div_ceil(4096),
        reserve,
    })
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn both_disk_profiles() {
        for (profile, bytes, writes) in
            [(Profile::Fixed, 333141, 82), (Profile::Choices, 352192, 86)]
        {
            let budget = Volume {
                free: bytes + 6000,
                floor: 1000,
                other: 2000,
                overhead: 3000,
            };
            let fit = preflight(profile, 6, Some(budget)).unwrap();
            assert_eq!(fit.bytes, bytes);
            assert_eq!(fit.mutations, writes + 2);
            assert_eq!(fit.reserve, bytes + 3000);
            assert!(preflight(profile, 7, Some(budget)).is_none());
            assert!(preflight(
                profile,
                0,
                Some(Volume {
                    free: budget.free - 1,
                    ..budget
                })
            )
            .is_none());
        }
    }

    #[test]
    fn unknown_or_overflow() {
        assert!(preflight(Profile::Fixed, 0, None).is_none());
        let budget = Volume {
            free: u64::MAX,
            floor: 0,
            other: 0,
            overhead: u64::MAX,
        };
        assert!(preflight(Profile::Fixed, 0, Some(budget)).is_none());
        assert!(preflight(
            Profile::Fixed,
            0,
            Some(Volume {
                overhead: 0,
                other: u64::MAX,
                ..budget
            })
        )
        .is_none());
        assert!(preflight(
            Profile::Fixed,
            97,
            Some(Volume {
                overhead: 0,
                ..budget
            })
        )
        .is_none());
    }
}
