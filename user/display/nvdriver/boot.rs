/// Decoded `PMC_BOOT_0` + `PMC_BOOT_42` fields matching `_nv030823rm` (`GPU+0xd00..0xd34`).
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BootId {
    /// `GPU+0xd00` / `GPU+0xd28`: `(boot42 >> 20) & 0x3f0` (e.g. `0x140` for GV100).
    pub architecture: u32,
    /// `GPU+0xd04` / `GPU+0xd24`: `(boot42 >> 20) & 0xf` (e.g. `0x0` for GV100).
    pub implementation: u32,
    /// `GPU+0xd0c`: `(boot42 >> 20) & 0x3ff`.
    pub chip_id: u32,
    /// `GPU+0xd2c`: `(boot42 >> 16) & 0xf` (major revision).
    pub major_rev: u32,
    /// `GPU+0xd30`: `(boot42 >> 12) & 0xf` (minor revision).
    pub minor_rev: u32,
    /// `GPU+0xd34`: `(boot42 >> 8) & 0xf` (minor extended revision).
    pub minor_ext_rev: u32,
    /// `GPU+0xd14`: legacy `PMC_BOOT_0` architecture (`((boot0 >> 3 & 0x20) | (boot0 >> 24 & 0x1f)) << 4`).
    pub boot0_arch: u32,
    /// `GPU+0xd10`: legacy `PMC_BOOT_0` implementation (`(boot0 >> 20) & 0xf`).
    pub boot0_impl: u32,
    /// `GPU+0xd18`: legacy `PMC_BOOT_0` major revision (`(boot0 >> 4) & 0xf`).
    pub boot0_major: u32,
    /// `GPU+0xd1c`: legacy `PMC_BOOT_0` minor revision (`boot0 & 0xf`).
    pub boot0_minor: u32,
}

impl BootId {
    /// Exact `_nv030823rm` decode of `(PMC_BOOT_0, PMC_BOOT_42)`.
    pub const fn decode(boot0: u32, boot42: u32) -> Self {
        let arch_impl_42 = boot42 >> 20;
        Self {
            architecture: arch_impl_42 & 0x3f0,
            implementation: arch_impl_42 & 0xf,
            chip_id: arch_impl_42 & 0x3ff,
            major_rev: (boot42 >> 16) & 0xf,
            minor_rev: (boot42 >> 12) & 0xf,
            minor_ext_rev: (boot42 >> 8) & 0xf,
            boot0_arch: (((boot0 >> 3) & 0x20) | ((boot0 >> 24) & 0x1f)) << 4,
            boot0_impl: (boot0 >> 20) & 0xf,
            boot0_major: (boot0 >> 4) & 0xf,
            boot0_minor: boot0 & 0xf,
        }
    }
}
