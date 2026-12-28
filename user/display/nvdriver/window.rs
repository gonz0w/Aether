/// Helper to construct a little-endian DRM fourcc code (`fourcc_code(a, b, c, d)`).
pub const fn drm_fourcc(a: u8, b: u8, c: u8, d: u8) -> u32 {
    (a as u32) | ((b as u32) << 8) | ((c as u32) << 16) | ((d as u32) << 24)
}

pub const DRM_FORMAT_XRGB8888: u32 = drm_fourcc(b'X', b'R', b'2', b'4');
pub const DRM_FORMAT_ARGB8888: u32 = drm_fourcc(b'A', b'R', b'2', b'4');
pub const DRM_FORMAT_XBGR8888: u32 = drm_fourcc(b'X', b'B', b'2', b'4');
pub const DRM_FORMAT_ABGR8888: u32 = drm_fourcc(b'A', b'B', b'2', b'4');
pub const DRM_FORMAT_ABGR2101010: u32 = drm_fourcc(b'A', b'B', b'3', b'0');
pub const DRM_FORMAT_XBGR2101010: u32 = drm_fourcc(b'X', b'B', b'3', b'0');
pub const DRM_FORMAT_ABGR16161616F: u32 = drm_fourcc(b'A', b'B', b'4', b'H');
pub const DRM_FORMAT_RGB565: u32 = drm_fourcc(b'R', b'G', b'1', b'6');

/// Maps a standard Linux DRM fourcc to the exact NvDisplay `WIN_SET_PARAMS` hardware
/// format byte verified against `.rodata.CSWTCH.165` / `EvoFlipC5Common` in
/// `nv-modeset-kernel.o_binary`:
/// - `XRGB8888` -> `0xe6`
/// - `ARGB8888` -> `0xcf`
/// - `XBGR8888` -> `0xf9`
/// - `ABGR8888` -> `0xd5`
/// - `ABGR2101010` -> `0xd1`
/// - `XBGR2101010` -> `0xd1` on Turing+ (`is_c5_plus == true`), `0x22` on Volta (`C3`)
/// - `ABGR16161616F` -> `0xca`
/// - `RGB565` -> `0xe8`
pub const fn drm_fourcc_to_nvdisp_format(fourcc: u32, is_c5_plus: bool) -> Option<u8> {
    match fourcc {
        DRM_FORMAT_XRGB8888 => Some(0xe6),
        DRM_FORMAT_ARGB8888 => Some(0xcf),
        DRM_FORMAT_XBGR8888 => Some(0xf9),
        DRM_FORMAT_ABGR8888 => Some(0xd5),
        DRM_FORMAT_ABGR2101010 => Some(0xd1),
        DRM_FORMAT_XBGR2101010 => Some(if is_c5_plus { 0xd1 } else { 0x22 }),
        DRM_FORMAT_ABGR16161616F => Some(0xca),
        DRM_FORMAT_RGB565 => Some(0xe8),
        _ => None,
    }
}

/// Encodes `WIN_SET_PLANAR_STORAGE_0` (`0x0230`) matching `EvoFlipC3Common+0x52b..0x541`:
/// - Pitch: `(pitch_bytes >> 6) & 0x1fff` (64-byte units)
/// - Block-linear: `width_in_blocks & 0x1fff`
pub const fn pack_win_planar_storage(block_linear: bool, pitch_bytes_or_blocks: u32) -> u32 {
    if block_linear {
        pitch_bytes_or_blocks & 0x1fff
    } else {
        (pitch_bytes_or_blocks >> 6) & 0x1fff
    }
}
