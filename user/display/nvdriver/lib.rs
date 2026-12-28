// SPDX-License-Identifier: BSD-2-Clause
//! Offline display feasibility for #607. No device access or mode programming.
#![no_std]
#![forbid(unsafe_code)]

pub mod ampere;
mod boot;
mod gsp;
pub use gsp::{FirmwareSizes, inspect_ga10x};
mod modes;
mod window;
pub use modes::NvkmsModeTiming;

// Helpers used by the unchanged MIT-licensed monitor and firmware excerpts.
const EINVAL: i32 = -22;
mod le {
    pub mod idx {
        pub fn u32(bytes: &[u8], start: usize) -> u32 {
            u32::from_le_bytes(bytes[start..start + 4].try_into().unwrap())
        }

        pub fn u64(bytes: &[u8], start: usize) -> u64 {
            u64::from_le_bytes(bytes[start..start + 8].try_into().unwrap())
        }

        pub fn u16(bytes: &[u8], start: usize) -> u16 {
            u16::from_le_bytes([bytes[start], bytes[start + 1]])
        }
    }
}

/// Check the first detailed timing in exactly one EDID base block.
/// Accept only progressive digital separate-sync 1080p60 for this experiment.
/// The caller supplies the byte pitch and extent of a candidate XRGB8888 surface.
pub fn candidate(base: &[u8], pitch: usize, extent: usize) -> Option<NvkmsModeTiming> {
    if base.len() != 128
        || !modes::edid_base_block_valid(base)
        || base[18] != 1
        || !matches!(base[19], 3 | 4)
        || base[20] & 0x80 == 0
        || base[24] & 2 == 0
    {
        return None;
    }
    let dtd = &base[54..72];
    // Progressive, no stereo, digital separate sync, positive H and V.
    if dtd[15..18] != [0, 0, 0x1e] {
        return None;
    }
    let m = modes::parse_dtd(
        dtd,
        u32::from(base[21]) * 10,
        u32::from(base[22]) * 10,
        true,
    )?;
    if m.pixel_clock_khz != 148_500
        || [m.hdisplay, m.hsync_start, m.hsync_end, m.htotal] != [1920, 2008, 2052, 2200]
        || [m.vdisplay, m.vsync_start, m.vsync_end, m.vtotal] != [1080, 1084, 1089, 1125]
        || !pitch.is_multiple_of(4)
        || pitch < m.hdisplay as usize * 4
        || pitch.checked_mul(m.vdisplay as usize)? > extent
    {
        return None;
    }
    Some(m)
}

#[cfg(test)]
mod tests {
    use super::*;

    fn checksum(edid: &mut [u8; 128]) {
        edid[127] = edid[..127].iter().fold(0u8, |sum, b| sum.wrapping_sub(*b));
    }

    pub(super) fn monitor() -> [u8; 128] {
        let mut base = [0; 128];
        base[..8].copy_from_slice(&[0, 255, 255, 255, 255, 255, 255, 0]);
        base[18..21].copy_from_slice(&[1, 4, 0x80]);
        base[24] = 2;
        // 148.5 MHz, 1920 + 280 by 1080 + 45, sync offsets 88 and 4.
        base[54..72].copy_from_slice(&[
            0x02, 0x3a, 0x80, 0x18, 0x71, 0x38, 0x2d, 0x40, 88, 44, 0x45, 0, 0, 0, 0, 0, 0, 0x1e,
        ]);
        checksum(&mut base);
        base
    }

    #[test]
    fn exact_and_padded_surfaces() {
        let base = monitor();
        let mode = candidate(&base, 7680, 8_294_400).unwrap();
        assert_eq!(mode.refresh_mhz, 60_000);
        assert_eq!((mode.htotal, mode.vtotal), (2200, 1125));
        assert_eq!(candidate(&base, 8192, 8192 * 1080), Some(mode));
        for (pitch, size) in [
            (7676, usize::MAX),
            (7681, usize::MAX),
            (8192, 8192 * 1080 - 1),
            (usize::MAX - 3, usize::MAX),
        ] {
            assert!(candidate(&base, pitch, size).is_none());
        }
    }

    #[test]
    fn reject_bad_blocks_and_unsupported_timings() {
        let mut base = monitor();
        for len in 0..128 {
            assert!(candidate(&base[..len], 7680, 8_294_400).is_none());
        }
        base[127] ^= 1;
        assert!(candidate(&base, 7680, 8_294_400).is_none());
        for (i, value) in [
            (1, 0),
            (18, 2),
            (19, 1),
            (20, 0),
            (24, 0),
            (54, 1),
            (62, 0),
            (63, 0),
            (64, 0x40),
            (69, 1),
            (70, 1),
            (71, 0x9e),
            (71, 0x18),
        ] {
            let mut bad = monitor();
            bad[i] = value;
            checksum(&mut bad);
            assert!(candidate(&bad, 7680, 8_294_400).is_none(), "byte {i}");
        }
    }
}
