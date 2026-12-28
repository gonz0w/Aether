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

**+nvdriver builds a Rust library only.** The output contains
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

## Checks

Run the recipe tests from pkg-mgr. Run the monitor tests from the system root
with a fresh temporary output. The tests cover off/default identity, an
explicit library build, tamper and argument refusals, known timings, bad
checksums, truncated inputs, sync order, unsupported timings and surface bounds.

```sh
python3 -B tests/display_recipe_test.py
cd ..
rustc +1.98.0 --edition=2024 --test -Dwarnings user/display/nvdriver/lib.rs -o pkg-mgr/work/display-test
pkg-mgr/work/display-test
```
