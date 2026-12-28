# Build the display service or the optional nvdriver experiment

The [display package choice](https://github.com/gonz0w/Aether/issues/606)
belongs to aether-display. X.Org and Xtrans stay unchanged. This local
development recipe requires Python 3.10+, rustup and the installed 1.98.0
toolchain with x86_64-unknown-none. Run from pkg-mgr with fresh output
directories under a private build directory on a stable checkout.

```sh
python3 -B recipes/aether-display/build.py work/display
python3 -B recipes/aether-display/build.py work/display-off --use=-nvdriver
python3 -B recipes/aether-display/build.py work/display-port --use=+nvdriver
```

Default and explicit off build the same boot framebuffer executable and
BSD notice. The executable must match the existing installed-visible.json
pin. This covers the standard visible fixture only. The interactive Slate
profile has its own build and receipt. Omitted options ignore ambient USE.

**+nvdriver builds an offline Rust display library only.** The output contains
libnvdriver_modes.rlib, LICENSE and LICENSE.nvdriver. There is no service
ELF in this directory. Do not pass this selection to desktop staging.
No option changes boot settings, activates services, installs packages,
fetches firmware or grants hardware access. This is a recipe argument,
not a global pkg-mgr or Origins switch. Keep the default boot and serial
recovery path until [native display](https://github.com/gonz0w/Aether/issues/50)
is qualified separately.

The builder prints the artifact name on success. Invalid usage exits 64,
input and output precondition errors exit 2, build failures exit 1 and
interruption exits 130. Check installed tools, review source changes against
the pins and retry with a fresh directory. Never replace a failed native
selection with a framebuffer package under the same identity.

## Monitor code and updates

[The first port](https://github.com/gonz0w/Aether/issues/607) targets one
RTX 3060 12 GB. The [adapter](../../../user/display/nvdriver/lib.rs) takes
one 128-byte EDID base block and checks the first preferred timing against
a single progressive digital 1920x1080 at 60 Hz raster and a candidate
XRGB8888 surface. It ignores extension contents and never synthesizes modes.
The synthetic test is independent of the board. This code cannot read EDID
from a monitor, load GSP firmware or change scanout.

The [MIT source](../../../user/display/nvdriver/modes.rs) contains exact
excerpts of [nvdriver modes.rs](https://github.com/nvdriver/nvdriver/blob/383db52dbce973d5ac275fbdbfae0114d01b38b0/src/nvidia/src/nvkms/modes.rs)
at Git blob 3e67c0fab2faa80b754bf4d7051e6470f4b0484b. Retain the
[upstream notice](../../../user/display/nvdriver/LICENSE). To reproduce
the subset from that reviewed file, run the following in a scratch directory
and compare the result with the checked-in modes.rs.

```sh
{ sed -n '8,48p' upstream.rs
  echo
  sed -n '150,180p' upstream.rs
  echo
  sed -n '211,377p' upstream.rs
} > modes.rs
```

On upgrades, review the named timing types, raster helpers, checksum,
decoder and validator again before choosing new ranges. Keep Aether policy
outside the excerpts. Recheck the little-endian read and EINVAL adapter,
upstream license, exact source hashes in build.py and both build products.
No Linux kernel module, NVIDIA binary or proprietary user library is included.

## Offline RTX 3060 frame

[The staging check](https://github.com/gonz0w/Aether/issues/610) uses
[Snapshot::stage](../../../user/display/nvdriver/ampere.rs). Supply a copy of
the first 64 PCI configuration bytes, the two PMC boot words, total physical
VRAM bytes and the window class. Do not infer capacity from available memory
or a BAR size. The inputs are observations for comparison only. Nothing in
the library reads the device or authorizes any device operation.

For NVIDIA VGA function type 0, compare the [desktop PCI IDs](https://download.nvidia.com/XFree86/Linux-x86_64/580.95.05/README/supportedchips.html)
with the [PCI device list](https://github.com/pciutils/pciids/blob/2005988e3594662d73650891bc671209b7798558/pci.ids)
and [chip table](https://github.com/torvalds/linux/blob/v6.17/drivers/gpu/drm/nouveau/nvkm/engine/device/base.c).
Require the separately supplied 12 GiB and both decoded chip IDs to agree.

| Device ID | Chip | Expected ID |
| --- | --- | --- |
| 2487 | GA104 | 174 |
| 2503, 2504, 2544 | GA106 | 176 |

All table values except chip names are hexadecimal. Reject 24c7 (8 GB),
mobile and Ti IDs. The actual board, connector and firmware are unverified.
Only evaluate a supplied [C67E window](https://github.com/NVIDIA/open-gpu-kernel-modules/blob/580.95.05/src/common/sdk/nvidia/inc/class/clc67e.h).
Check the 13-bit pitch in 64-byte units without truncation. Compare XR24
format 0xe6 and the packed dimensions. Stage a stable copy of the existing
320x240 desktop frame in ordinary memory at 4x integer scale with centered
borders. The returned values have no address or command stream. Do not pass
a live mapping to this function.

Use the same upstream revision and MIT notice as modes.rs. To reproduce
[boot.rs](../../../user/display/nvdriver/boot.rs) take lines 9–50 of
[chip_arch.rs](https://github.com/nvdriver/nvdriver/blob/383db52dbce973d5ac275fbdbfae0114d01b38b0/src/nvidia/src/gpu/chip_arch.rs)
and append the closing brace of the impl on its own line. For
[window.rs](../../../user/display/nvdriver/window.rs) join lines 897–934
and 953–962 of [nvdisp_pushbuf.rs](https://github.com/nvdriver/nvdriver/blob/383db52dbce973d5ac275fbdbfae0114d01b38b0/src/nvidia/src/gpu/nvdisp_pushbuf.rs)
with one blank line. Both files end in LF.

## GA10x firmware inventory

[The offline reader](../../../user/display/nvdriver/gsp.rs) takes supplied
bytes only. It reports the sizes of .fwimage and .fwsignature_ga10x for
the explicit 580.178.04 profile. Require a bounded ELF64 little-endian
section table, three unique nonempty PROGBITS sections, no overlap between
those sections or with the ELF header, section table or names, and at most
128 bytes of .fwversion with only optional trailing zeros after the release.
Unknown sections are outside the inventory. No authentication, installation,
firmware loading or GPU operation follows this check. Tests use synthetic
metadata and zero payloads. Real firmware compatibility remains unverified.

Reproduce [gsp_elf.rs](../../../user/display/nvdriver/gsp_elf.rs) from
[the pinned upstream reader](https://github.com/nvdriver/nvdriver/blob/383db52dbce973d5ac275fbdbfae0114d01b38b0/src/nvidia/src/gpu/gsp_image.rs)
by concatenating line 9, lines 391–407 and 410–516 in order with their
line endings. Append the closing impl brace and LF. Retain the same MIT
notice. The Aether wrapper keeps stricter selection rules separate.

The default upstream path names nvidia/580.178.04/gsp_ga10x.bin. Its
[boot helpers](https://github.com/nvdriver/nvdriver/blob/383db52dbce973d5ac275fbdbfae0114d01b38b0/src/nvidia/src/gpu/gsp_ucode.rs)
use the GA102 family RISC-V bootloader and SEC2 load/unload images.
[Board-specific FWSEC](https://github.com/nvdriver/nvdriver/blob/383db52dbce973d5ac275fbdbfae0114d01b38b0/src/nvidia/src/gpu/ga10x_gsp.rs)
comes from the VBIOS. Those are separate inputs. Do not infer their
availability from the ELF or apply the Rust license to the GSP package.
Record exact provenance, applicable notices and redistribution terms,
board identity, isolated DMA and reset evidence before any live experiment.

## Checks

Run the recipe tests from pkg-mgr. Run the monitor tests from the system root
with a fresh temporary output. The tests cover off/default identity, an
explicit library build, tamper and argument refusals, known timings, bad
checksums, truncated inputs, sync order, unsupported timings and surface bounds.
The frame checks compare all visible pixels, padding and guards, and verify
that rejected inputs leave the entire destination unchanged.

```sh
python3 -B tests/display_recipe_test.py
cd ..
rustc +1.98.0 --edition=2024 --test -Dwarnings user/display/nvdriver/lib.rs -o pkg-mgr/work/display-test
pkg-mgr/work/display-test
```
