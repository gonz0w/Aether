// SPDX-License-Identifier: BSD-2-Clause
//! Offline, memory-only RTX 3060 display checks. Never access an aperture.
use super::{boot::BootId, candidate, window};

/// All inputs are observations, never authority to drive a device.
pub struct Snapshot<'a> {
    /// First 64 bytes of PCI configuration space for the display function.
    pub pci: &'a [u8],
    pub boot0: u32,
    pub boot42: u32,
    pub vram_bytes: u64,
    pub window_class: u32,
}

/// Selected C67E field values for comparison, not a command buffer.
#[derive(Debug, PartialEq, Eq)]
pub struct LinearFrame {
    pub chip_id: u32,
    pub pitch_units: u32,
    pub format: u8,
    pub size: u32,
}

fn pitch_field(pitch: usize) -> Option<u32> {
    // The upstream encoder masks its input. Require a lossless round trip.
    let field = window::pack_win_planar_storage(false, u32::try_from(pitch).ok()?);
    (field != 0 && (field as usize) << 6 == pitch).then_some(field)
}

impl Snapshot<'_> {
    fn chip(&self) -> Option<u32> {
        if self.pci.len() != 64
            || self.pci[..2] != [0xde, 0x10]
            || self.pci[9..12] != [0, 0, 3]
            || self.pci[14] & 0x7f != 0
            || self.vram_bytes != 12 << 30
            || self.window_class != 0xc67e
        {
            return None;
        }
        // Keep the 8 GiB, Ti and mobile variants out of this experiment.
        let expected = match u16::from_le_bytes([self.pci[2], self.pci[3]]) {
            0x2487 => 0x174,
            0x2503 | 0x2504 | 0x2544 => 0x176,
            _ => return None,
        };
        let id = BootId::decode(self.boot0, self.boot42);
        (id.chip_id == expected && (id.boot0_arch | id.boot0_impl) == expected).then_some(expected)
    }

    /// Stage the same fixed 320x240 XR24 frame used by desktop.rs in ordinary RAM.
    /// Check every fallible input before writing. Leave row padding untouched.
    pub fn stage(
        &self,
        edid: &[u8],
        pitch: usize,
        layout: [u32; 5],
        source: &[u32],
        output: &mut [u32],
    ) -> Option<LinearFrame> {
        let chip_id = self.chip()?;
        let mode = candidate(edid, pitch, core::mem::size_of_val(output))?;
        if layout != [320, 240, 1280, window::DRM_FORMAT_XRGB8888, 307200]
            || source.len() != 320 * 240
        {
            return None;
        }
        let format = window::drm_fourcc_to_nvdisp_format(layout[3], true)?;
        let pitch_units = pitch_field(pitch)?;
        let stride = pitch / 4;
        for (y, row) in output.chunks_exact_mut(stride).take(1080).enumerate() {
            let visible = &mut row[..1920];
            visible.fill(0x211e19);
            if (60..1020).contains(&y) {
                let start = (y - 60) / 4 * 320;
                for (pixel, block) in source[start..start + 320]
                    .iter()
                    .zip(visible[320..1600].chunks_exact_mut(4))
                {
                    block.fill(pixel & 0x00ff_ffff);
                }
            }
        }
        Some(LinearFrame {
            chip_id,
            pitch_units,
            format,
            size: (mode.vdisplay << 16) | mode.hdisplay,
        })
    }
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use crate::tests::monitor;
    use std::{vec, vec::Vec};

    const LAYOUT: [u32; 5] = [320, 240, 1280, 0x34325258, 307200];

    fn pci(device: u16) -> [u8; 64] {
        let mut config = [0; 64];
        config[..2].copy_from_slice(&0x10de_u16.to_le_bytes());
        config[2..4].copy_from_slice(&device.to_le_bytes());
        config[11] = 3;
        config[14] = 0x80;
        config
    }

    fn ga106(pci: &[u8]) -> Snapshot<'_> {
        Snapshot {
            pci,
            boot0: 0x1760_00a1,
            boot42: 0x1760_00a1,
            vram_bytes: 12 << 30,
            window_class: 0xc67e,
        }
    }

    #[test]
    fn pitch_must_fit_without_truncation() {
        assert_eq!(pitch_field(7680), Some(120));
        assert_eq!(pitch_field(0x1fff * 64), Some(0x1fff));
        for pitch in [0, 7684, 0x2000 * 64, 0x2000 * 64 + 7680, usize::MAX] {
            assert_eq!(pitch_field(pitch), None);
        }
    }

    #[test]
    fn require_consistent_identity() {
        for id in [0x2503, 0x2504, 0x2544] {
            assert_eq!(ga106(&pci(id)).chip(), Some(0x176));
        }
        let board = pci(0x2487);
        let mut other = ga106(&board);
        assert_eq!(other.chip(), None);
        other.boot42 = 0x1740_00a1;
        assert_eq!(other.chip(), None);
        other.boot0 = 0x1740_00a1;
        assert_eq!(other.chip(), Some(0x174));
        for id in [0xffff, 0x2486, 0x24c7, 0x2520, 0x2507] {
            assert_eq!(ga106(&pci(id)).chip(), None);
        }
        for i in [0, 9, 10, 11, 14] {
            let mut bad = pci(0x2504);
            bad[i] ^= 1;
            assert_eq!(ga106(&bad).chip(), None);
        }
        let header = pci(0x2504);
        assert_eq!(ga106(&header[..63]).chip(), None);
        for bad in [
            Snapshot {
                boot0: u32::MAX,
                ..ga106(&header)
            },
            Snapshot {
                boot42: 0,
                ..ga106(&header)
            },
            Snapshot {
                window_class: 0xc57e,
                ..ga106(&header)
            },
            Snapshot {
                vram_bytes: 8 << 30,
                ..ga106(&header)
            },
        ] {
            assert_eq!(bad.chip(), None);
        }
    }

    #[test]
    fn compare_entire_padded_frame() {
        let source: Vec<_> = (0..320 * 240).map(|i| 0xff00_0000 | i).collect();
        let mut out = vec![u32::MAX; 2048 * 1080 + 2];
        let frame = ga106(&pci(0x2504))
            .stage(&monitor(), 8192, LAYOUT, &source, &mut out[1..])
            .unwrap();
        assert_eq!(
            frame,
            LinearFrame {
                chip_id: 0x176,
                pitch_units: 128,
                format: 0xe6,
                size: 0x0438_0780
            }
        );
        assert_eq!(out[0], u32::MAX);
        for (i, &pixel) in out[1..].iter().enumerate() {
            let (x, y) = (i % 2048, i / 2048);
            let expected = if x >= 1920 || y >= 1080 {
                u32::MAX
            } else if (320..1600).contains(&x) && (60..1020).contains(&y) {
                ((y - 60) / 4 * 320 + (x - 320) / 4) as u32
            } else {
                0x211e19
            };
            assert_eq!(pixel, expected, "pixel {x},{y}");
        }
    }

    #[test]
    fn refusal_preserves_destination() {
        let board = pci(0x2503);
        let dev = ga106(&board);
        let source = vec![1; 320 * 240];
        let mut out = vec![7; 2048 * 1080];
        let mut bad = LAYOUT;
        bad[3] ^= 1;
        let edid = monitor();
        assert!(dev.stage(&edid, 7684, LAYOUT, &source, &mut out).is_none());
        assert!(dev.stage(&edid, 8192, bad, &source, &mut out).is_none());
        assert!(
            dev.stage(&edid, 8192, LAYOUT, &source[1..], &mut out)
                .is_none()
        );
        assert!(
            dev.stage(&edid, 8192, LAYOUT, &source, &mut out[1..])
                .is_none()
        );
        assert!(
            dev.stage(&edid[..127], 8192, LAYOUT, &source, &mut out)
                .is_none()
        );
        assert!(
            ga106(&pci(0x2487))
                .stage(&edid, 8192, LAYOUT, &source, &mut out)
                .is_none()
        );
        assert!(out.iter().all(|&pixel| pixel == 7));
    }
}
