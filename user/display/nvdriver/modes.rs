use super::EINVAL;

/// Maximum pixel dimensions matching NVKMS / NvDisplay hardware limits.
pub const MAX_DISPLAY_WIDTH: u32 = 16384;
pub const MAX_DISPLAY_HEIGHT: u32 = 16384;
/// Maximum pixel clock in kHz (2.4 GHz covers 8K@60 / 4K@240 DSC).
pub const MAX_PIXEL_CLOCK_KHZ: u32 = 2_400_000;

/// Sync polarity / scan mode flags matching Linux DRM / NVKMS conventions.
pub const MODE_FLAG_PHSYNC: u32 = 1 << 0;
pub const MODE_FLAG_NHSYNC: u32 = 1 << 1;
pub const MODE_FLAG_PVSYNC: u32 = 1 << 2;
pub const MODE_FLAG_NVSYNC: u32 = 1 << 3;
pub const MODE_FLAG_INTERLACE: u32 = 1 << 4;

/// C-ABI mode timing descriptor shared with `nvidia_rs_modeset.c`.
#[repr(C)]
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct NvkmsModeTiming {
    pub pixel_clock_khz: u32,
    pub hdisplay: u32,
    pub hsync_start: u32,
    pub hsync_end: u32,
    pub htotal: u32,
    pub vdisplay: u32,
    pub vsync_start: u32,
    pub vsync_end: u32,
    pub vtotal: u32,
    pub flags: u32,
    pub width_mm: u32,
    pub height_mm: u32,
    /// Per-timing EDID image dimensions for NvModeTimings, in millimeters.
    pub image_size_mm: [u16; 2],
    pub refresh_mhz: u32,
    pub preferred: u8,
    pub source: u8,
    pub pad: [u8; 2],
}

// NvKmsValidateModeIndexReply::NvKmsModeSource in the public 580 NVKMS ABI.
const MODE_SOURCE_EDID: u8 = 1;

const fn edid_raster(
    pixel_clock_khz: u32,
    [hdisplay, hsync_start, hsync_end, htotal]: [u32; 4],
    [vdisplay, vsync_start, vsync_end, vtotal]: [u32; 4],
    flags: u32,
) -> NvkmsModeTiming {
    let fields = if flags & MODE_FLAG_INTERLACE != 0 {
        2
    } else {
        1
    };
    NvkmsModeTiming {
        pixel_clock_khz,
        hdisplay,
        hsync_start,
        hsync_end,
        htotal,
        vdisplay,
        vsync_start,
        vsync_end,
        vtotal,
        flags,
        width_mm: 0,
        height_mm: 0,
        image_size_mm: [0; 2],
        refresh_mhz: compute_refresh_mhz(pixel_clock_khz * fields, htotal, vtotal),
        preferred: 0,
        source: MODE_SOURCE_EDID,
        pad: [0; 2],
    }
}

/// Validates a 128-byte EDID base block header and checksum.
pub fn edid_base_block_valid(edid: &[u8]) -> bool {
    if edid.len() < 128 {
        return false;
    }
    const HEADER: [u8; 8] = [0x00, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x00];
    let mut i = 0;
    while i < 8 {
        if edid[i] != HEADER[i] {
            return false;
        }
        i += 1;
    }
    let mut sum: u8 = 0;
    i = 0;
    while i < 128 {
        sum = sum.wrapping_add(edid[i]);
        i += 1;
    }
    sum == 0
}

/// Rounds the refresh rate to the nearest milli-Hz from the pixel clock (kHz) and raster totals.
pub const fn compute_refresh_mhz(pclk_khz: u32, htotal: u32, vtotal: u32) -> u32 {
    if pclk_khz == 0 || htotal == 0 || vtotal == 0 {
        return 0;
    }
    let denom = (htotal as u64) * (vtotal as u64);
    let num = (pclk_khz as u64) * 1_000_000u64;
    ((num + denom / 2) / denom) as u32
}

/// Validates mode timings against hardware resolution and pixel-clock limits.
pub const fn validate_mode_timing(
    m: &NvkmsModeTiming,
    max_w: u32,
    max_h: u32,
    max_pclk_khz: u32,
) -> Result<(), i32> {
    if m.pixel_clock_khz == 0 || m.pixel_clock_khz > max_pclk_khz {
        return Err(EINVAL);
    }
    if m.hdisplay == 0 || m.hdisplay > max_w || m.vdisplay == 0 || m.vdisplay > max_h {
        return Err(EINVAL);
    }
    if m.hsync_start <= m.hdisplay || m.hsync_end <= m.hsync_start || m.htotal <= m.hsync_end {
        return Err(EINVAL);
    }
    if m.htotal > 0x7fff || m.vtotal > 0x7fff {
        return Err(EINVAL);
    }
    // Interlaced DMT 0Fh starts vertical sync at the end of the active image.
    if m.vsync_start < m.vdisplay
        || (m.vsync_start == m.vdisplay && m.flags & MODE_FLAG_INTERLACE == 0)
        || m.vsync_end <= m.vsync_start
        || m.vtotal <= m.vsync_end
    {
        return Err(EINVAL);
    }
    Ok(())
}

// A base DTD and DisplayID Type I/VII both describe vertical timing in
// field lines. Keep the odd total for the half-line in each interlaced
// field. edid_raster counts both fields when deriving the refresh.
fn detailed_raster(
    clock: u32,
    horizontal: [u32; 4],
    [active, start, end, total]: [u32; 4],
    flags: u32,
) -> NvkmsModeTiming {
    let vertical = if flags & MODE_FLAG_INTERLACE != 0 {
        [2 * active, 2 * start, 2 * end, 2 * total + 1]
    } else {
        [active, start, end, total]
    };
    edid_raster(clock, horizontal, vertical, flags)
}

/// Decodes an 18-byte EDID Detailed Timing Descriptor (DTD) into `NvkmsModeTiming`.
pub fn parse_dtd(
    dtd: &[u8],
    fallback_w_mm: u32,
    fallback_h_mm: u32,
    preferred: bool,
) -> Option<NvkmsModeTiming> {
    if dtd.len() < 18 {
        return None;
    }
    let pclk_10khz = crate::le::idx::u16(dtd, 0) as u32;
    if pclk_10khz == 0 {
        return None;
    }
    let pixel_clock_khz = pclk_10khz * 10;
    let hactive = (dtd[2] as u32) | (((dtd[4] as u32) & 0xf0) << 4);
    let hblank = (dtd[3] as u32) | (((dtd[4] as u32) & 0x0f) << 8);
    let vactive = (dtd[5] as u32) | (((dtd[7] as u32) & 0xf0) << 4);
    let vblank = (dtd[6] as u32) | (((dtd[7] as u32) & 0x0f) << 8);
    let hsync_off = (dtd[8] as u32) | (((dtd[11] as u32) & 0xc0) << 2);
    let hsync_width = (dtd[9] as u32) | (((dtd[11] as u32) & 0x30) << 4);
    let vsync_off = (((dtd[10] as u32) & 0xf0) >> 4) | (((dtd[11] as u32) & 0x0c) << 2);
    let vsync_width = ((dtd[10] as u32) & 0x0f) | (((dtd[11] as u32) & 0x03) << 4);
    let w_mm = (dtd[12] as u32) | (((dtd[14] as u32) & 0xf0) << 4);
    let h_mm = (dtd[13] as u32) | (((dtd[14] as u32) & 0x0f) << 8);

    let mut flags = 0u32;
    if (dtd[17] & 0x80) != 0 {
        flags |= MODE_FLAG_INTERLACE;
    }
    // E-EDID Table 3.22. Only digital sync uses the horizontal polarity bit.
    // In the 580 NVKMS raster representation, composite sync uses positive V.
    flags |= if dtd[17] & 0x10 != 0 && dtd[17] & 0x02 != 0 {
        MODE_FLAG_PHSYNC
    } else {
        MODE_FLAG_NHSYNC
    };
    flags |= if dtd[17] & 0x18 == 0x18 && dtd[17] & 0x04 == 0 {
        MODE_FLAG_NVSYNC
    } else {
        MODE_FLAG_PVSYNC
    };

    let hsync_start = hactive + hsync_off;
    let vsync_start = vactive + vsync_off;
    let timing = NvkmsModeTiming {
        preferred: u8::from(preferred),
        width_mm: if w_mm != 0 { w_mm } else { fallback_w_mm },
        height_mm: if h_mm != 0 { h_mm } else { fallback_h_mm },
        // 580.178.04 _nv003335kms packs both 12-bit DTD dimensions. Its
        // converter _nv000614kms suppresses these exact pairs. A raw width
        // of 1..=4 with a zero height passes through as (width, 0).
        image_size_mm: match (w_mm, h_mm) {
            (1, 1) | (5, 4) | (4, 3) | (15, 9) | (16, 9) | (16, 10) | (64, 27) | (256, 135) => {
                [0, 0]
            }
            (w, h) => [w as u16, h as u16],
        },
        ..detailed_raster(
            pixel_clock_khz,
            [
                hactive,
                hsync_start,
                hsync_start + hsync_width,
                hactive + hblank,
            ],
            [
                vactive,
                vsync_start,
                vsync_start + vsync_width,
                vactive + vblank,
            ],
            flags,
        )
    };
    if validate_mode_timing(
        &timing,
        MAX_DISPLAY_WIDTH,
        MAX_DISPLAY_HEIGHT,
        MAX_PIXEL_CLOCK_KHZ,
    )
    .is_ok()
    {
        Some(timing)
    } else {
        None
    }
}
