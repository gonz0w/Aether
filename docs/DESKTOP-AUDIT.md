# Personal Slate host audit

This check compares the two [#603 selections](https://github.com/gonz0w/Aether/pull/603)
and writes a companion directory for distribution review. It never starts a
guest. It keeps the reviewed packages and their disk receipts unchanged.

## Reproduce from offline inputs

Use Python 3.14, the project Zig and Rust 1.98.0 with x86_64-unknown-none,
the matching Rust documentation and the frozen Cargo cache. Set
`CARGO_HOME` to that cache and `CRATES` to the directory under
`$CARGO_HOME/registry/cache` containing the eight locked .crate files.
Use a fresh directory under userland/build. Start with the
[fixed personal bundle](NATIVE-DESKTOP.md#one-personal-startup-plan-for-offline-and-opt-in-networking).
BASE must contain manifest.json (Origins 04eb0766), payloads.json
(the [defaults receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-personal-r1-defaults.json))
and visible-bundle from the [collector](../pkg-mgr/fixtures/desktop-development/bundle.py).
Keep the original Origins bytes. The stager adds the plan itself.
These external inputs are required. Nothing here downloads them.

Run from the repository root.

```sh
set -eu
work="$PWD/userland/build/slate-audit"
mkdir "$work"
python3 -B scripts/build_desktop_network.py --work "$work/workers"
python3 -B scripts/stage_desktop_network.py "$BASE" "$work/workers/roles" \
  "$work/network" --network-slate --offline-root "$work/offline" --sha256 \
  7841d1a75076e6ab5699da014e425cb4cfc31f304c0627d07ed497d3d7f0840c \
  96e9d1c3bbc239f3a0a39f9b9f033f5e145552d3c9f3db84a0d6dfcbdb3ef45e \
  0e2842aa9f4b62cc64425d3fd6ca940f507532d69a8d8d6cb7ba8ae13241152b
python3 -B scripts/audit_desktop.py --offline "$work/offline" \
  --network "$work/network" --cargo-target "$work/workers/cargo" \
  --crates "$CRATES" --rust-docs "$(rustc +1.98.0 --print sysroot)/share/doc/rust" \
  --output "$work/companion"
python3 -B -m unittest discover -s tests -p test_desktop_audit.py
```

Use the companion only after successful exit. Compare audit.json and its
companion SHA-256 entries across fresh output directories. The report uses
the network inventory as the union. Exclude the three network/ inputs for
offline. Each row includes package owner, version, dependencies, input,
mode, size and digest. Snapshot identities also cover private package state.
The checker verifies executable headers, static loading, actual staged
modes, embedded US keymap and original 95-glyph terminal font. It checks
the local source pins separately from installed binary identity. Source
hashes alone cannot prove a reproducible link.

## Verify a saved notice companion

The audit reads back its output before returning success. To check a
retained copy later, set `COMPANION` to its directory and use the report
SHA-256 recorded separately for that build. Run from the repository root
with a direct path and no linked files. This example uses the
[original #626 report](https://github.com/gonz0w/Aether/issues/29#issuecomment-8172458867).

```sh
pin=ce8cf2d2a52bfe624dc3132e1960502c93bad047e12de7959e994f292114123c
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; a.verify_companion(a.Path(sys.argv[1]), sys.argv[2])' \
  "$COMPANION" "$pin"
```

Expect silent exit 0. The checker verifies `audit.json` against the
supplied digest before reading its inventory. It requires exactly that
report and the twelve listed notice files, each with its recorded digest.
Keep the digest outside the copy being checked. Later boot evidence
changed the report, so a new audit needs its own reviewed digest.

This check covers the saved notice directory. It cannot establish that
an ISO ships with those notices or that corresponding source is available.

### Match the companion to both ISO receipt sets

Use the same `COMPANION` and `pin` as above. Set `HISTORY` to the private
directory containing `iso29` and `netiso246`. Each must contain the original
`engine.log`, `receipt.json`, `seed-inputs.json`, `cold-inputs.json` and
`state.json`. Keep these records private.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; a.verify_iso_receipts(a.Path(sys.argv[1]), sys.argv[2], a.Path(sys.argv[3]))' \
  "$COMPANION" "$pin" "$HISTORY"
```

Silent exit 0 means both package selections and snapshots match the
verified report and pinned boot ledger. The check recomputes each kit
digest, compares the installer and cold payload identities, checks the
four ISO digests in the tables below and verifies the final boot files,
generation and exported disk digest. The private peer belongs only to
the network kit.

These are retained summaries. They omit the full candidate source maps.
The check cannot rehash the original images, establish the contents of
a new build or confirm that a recipient received the companion.

## Source and notice boundaries

The [ledger](../pkg-mgr/fixtures/desktop-development/personal-slate-audit.json)
records the selected build inputs and compact boot observations. Preserve
both versioned archive families even where their license bytes coincide.
The installed paths contain 123 notices with 74 distinct hashes. The
report maps source archives to notice inputs and executables to conservative
sets of installed notice paths. Some notices are owned by a different package.

| Consumer | Inputs, terms and exclusions |
| --- | --- |
| Xvfb | Origins pins 15 archives including libX11 1.8.12 and zlib 1.4. libXfont2 supplies built-ins. [keymap.py](../userland/experiments/x11/keymap.py) pins xkbcomp, libxkbfile and xkeyboard-config. The host compiler produces the embedded XKM. |
| FVWM and FvwmMFL | [Desktop f1e6b5b](https://github.com/gonz0w/aether-desktop/tree/f1e6b5b1bd719be3b79728f9e711139c8c7cc616) with embedded defaults and the personal plan. The client and C overlay inputs include libX11 1.8.14, zlib 1.3.2, Xt, ICE, Xft, XRandR, libevent, fontconfig, PNG and FreeType. Preserve Desktop COPYING, third-party notices, queue.h, cJSON, musl and LLVM compiler-rt terms. Use the GPLv2 option offered by FreeType 2.14.3 for the GPL manager. Retain both license files and font credits. |
| FvwmCommand | The sole selected Go client uses the bounded Aether adapter and read-only patch. The ledger pins the Desktop module tree, adapter sources and Go 1.27.2 host compiler archive. Keep COPYING.desktop and LICENSE.go. The full Go toolchain, stock FvwmDesktop/worker, optional menu programs, test Lua and optional art are outside this plan. Reassess vendor texts if that selection changes. |
| Terminal and display | Aether BSD-2-Clause, XCB terminal with [original glyphs](../userland/experiments/x11/terminal-font.h), Rust display with interactive recovery. The Zsh PTYs, display grants and private transport are system services. Installation does not grant authority. |
| netdrv, netstack, netcheck | The [network lock](../userland/experiments/network/Cargo.lock) fixes eight archives. The companion carries MIT for six and 0BSD for managed and smoltcp. It also includes Rust library copyright data, MIT, Apache and LLVM exception texts. Retain the installed Aether and compiler notices. |

The worker check emits optimized LLVM IR and a linked ELF together using
the builder's flags plus debug locations. Each stripped ELF must match the
installed hash. Rust core locations appear in all three. Only netstack
also shows byteorder, heapless, managed and smoltcp. Optimization can
eliminate locations. Keep bitflags, cfg-if, hash32 and stable_deref_trait
covered too. Neither archive membership nor a missing location establishes
the exact surviving code of every static library.

## Provider checks for the registered offline stage

The separate [#632 offline stage](https://github.com/gonz0w/Aether/pull/632)
contains the Desktop manager with the opening-order fix. It does not replace
either #603 selection. With `ORDER_ROOT` set to the retained staged package,
run the following from the repository root to check its pinned plan, package
inventory and provider sources. The comparison against the #602 fixed receipt
allows only the `installed/fvwm3` payload to differ.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.order_providers(a.Path(sys.argv[1])))' \
  "$ORDER_ROOT"
python3 -B -m unittest discover -s tests -p test_desktop_audit.py
python3 -B -m unittest discover -s tests -p test_native_seat.py
(cd userland/experiments/go-runtime/fileio && \
  GO111MODULE=off GOWORK=off GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off \
  CGO_ENABLED=0 go test .)
```

The seat test exercises kernel seat paths with substituted hardware and host
state. After a simulated input error the fixture explicitly retires either
peer and supplies the next session. It reuses the same pages and tables,
checks that only the new epoch remains in the cleared pixels, and verifies
that an old token cannot read input intended for the replacement. This
does not exercise fault detection by the supervisor or real PS/2 draining.

The Go test exercises the inherited-file protocol client on the host.
That protocol uses one volatile 64-byte record with bounded transfers. It does
not provide persistent storage or a general filesystem interface. These checks
do not establish native Go file I/O, live display and input isolation, or a new
boot result for the #632 stage. The remaining native work belongs to
[#411](https://github.com/gonz0w/Aether/issues/411),
[#249](https://github.com/gonz0w/Aether/issues/249) and
[#246](https://github.com/gonz0w/Aether/issues/246).

## Cold evidence and limits

The default check compares the pinned compact record, package digests,
snapshot and stopped-disk chains. On the evidence host add `--history zig-out`
to recheck the original seed summaries, kit identities, generation numbers,
attempts, serial hashes and final exports under 246awake, 29offline,
defaults246, plan246, iso29 and netiso246. This replay checks the retained
records. It does not reconstruct media or claim a new boot.

| Selection | What the retained run covers |
| --- | --- |
| [#597](https://github.com/gonz0w/Aether/pull/597) network 595d2fd5 | Two cold sessions on one disk with persistence. Earlier manager pair. |
| [#600](https://github.com/gonz0w/Aether/pull/600) offline de4926e0 | Two cold sessions. Local package removed and absent after reboot. Earlier manager pair. |
| [#602](https://github.com/gonz0w/Aether/pull/602) offline a9e282a4 | One cold session with fixed defaults. All 131 file inputs match the planned offline profile. |
| #603 offline 8a5bf3e3 | 159 snapshot entries. The plan changes package metadata. The iso29 run below covers the exact snapshot. |
| [#29](https://github.com/gonz0w/Aether/issues/29) offline iso29 | Snapshot 539f8ade with all 131 files and plan metadata. Installation and two cold sessions on one disk, including package removal and refusal after reboot. |
| #603 network 6a6768bc | 166 entries. Snapshot 4d42cab7 matches the installation and one cold session. The later netiso246 run covers both cold sessions. |
| [#246](https://github.com/gonz0w/Aether/issues/246) network netiso246 | Exact snapshot 4d42cab7. Offline installation followed by two private network sessions on one disk. |

### Audited offline ISO

The single reviewed run used Aether `78acb510` and the unchanged #600
driver on 2026-12-29. The host audit from #626 preceded this run.
The ledger entry `iso29` adds its retained observations. No guest or
package bytes changed to add the evidence.

| SHA-256 input | Digest |
| --- | --- |
| Reviewed kit | `270c1a1686511702f7dc5fe1a23c2aec4a3b98bbbfd7f7c3d522a1d37164eab6` |
| Installer ISO | `750115395922e3db361ecb1a6e2c2d76cc06b3f8c7786ed523995564dcc96782` |
| Cold ISO | `a8f33f4d2ea602bb5553e40c1d27a35d7c88710849870dd15aedd9cdabe50386` |

QEMU used optical boot, one TCG CPU, 512 MiB and no NIC in all three
phases. Create took 704.538 seconds including setup. The installer took
700.143 seconds wall time. The cold sessions took 135.483 and 105.208
seconds, within 1500/180/180. Earlier scheduling checks stopped before
guest launch. All 96 exclusive host samples were clear and all 84 AC
and caffeinate checks passed through teardown.

Both sessions rendered the working-directory prompts and personal Slate
background. The driver matched the two terminal titles to slots 5 and 7.
The lower terminal displayed the saved m.c, compiled it with /bin/cc
and ran the result with /bin/run. Both builds returned zero and both
programs printed COK and returned six. The upper terminal printed blue.
Ctrl+] returned to the same serial Zsh within each boot, retaining its
shell variable. The home note, source, preference and configuration
survived the reboot.

The first session imported the local catalog, installed, listed, verified
and ran new, then removed it and confirmed absence. The second confirmed
absence again and refused execution with status 126. Both verified the
remaining package state. All three clean exports form one stopped-disk
chain. The host replay checks the serial digests and package results.
Graphical observations come from the original driver.

### Audited private network ISO

The reviewed 2026-12-29 run used Aether `04cff183`, the #603 network
package selection and the unchanged #597 two-session driver. The 131
shared files matched the offline profile. Only netdrv, netstack and
netcheck were added. The guest used one TCG CPU and 512 MiB.

| SHA-256 input | Digest |
| --- | --- |
| Reviewed kit | `a170a3f88d40db5286aa37403834abc33aa4f49b3fc6785db8ba4509c44ce8ef` |
| Installer ISO | `2877fc4bbd8e86b29201d8948766c18a95f2387b7d52f27e706edd51cd1d8f3f` |
| Cold ISO | `b6be7d65fd335298c83d2b5c0d2b6c78f9f49057e1451664d2749e7d003e8927` |

Create took 698.646 seconds including setup, with 694.459 seconds of
installer wall time. The two cold sessions took 148.043 and 102.266
seconds. All phases met the 1500/180/180 limits. The run recorded 84
successful AC and caffeinate checks and 96 conflict-free host samples.

Installation used no NIC. Each strict optical reboot used one private
socket peer. Both verified UDP during TCP, TCP loss recovery and FIN.
Each session showed both working-directory prompts and the personal
Slate color. The lower terminal edited m.c on the first boot only.
Both boots displayed the source, compiled it successfully, ran a fresh
binary and displayed COK and exit status 6. The upper terminal printed
blue. Ctrl+] recovered the original serial Zsh within each session.
The second boot verified bytecount 0.1, the home note and saved settings
without reimporting or rewriting them. Each clean export supplied the
next disk digest, ending at generation two.

The private replay checks the two distinct QEMU log hashes, dialogue
markers, export digests and serial evidence. The original driver checked
the rendered frames. This covers only the controlled peer. Internet
access, DNS and remote package sources remain outside this result.

### Verify the offline baseline source

The [#583 offline kit](PERSONAL-VM.md#frozen-iso-baseline) matches
[`ee97b178`](https://github.com/gonz0w/Aether/commit/ee97b178958ba0fdebbfacf064c4676ab4d83000),
the first commit of [PR #589](https://github.com/gonz0w/Aether/pull/589).
Its parent `da64b077` lacks seven files and differs at another 31 paths.
The final squash includes later edits.

Use a public Git checkout with that commit available locally. If needed,
fetch the PR history once with `git fetch origin refs/pull/589/head`.
Set `KIT` to the direct path of the retained private kit with SHA-256
`b2edd27cb9b370e478f0a370dbc05a2d680c2798908c0a5bf293a1a2ea1222d6`.
Run from the repository root.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; a.verify_offline_baseline(a.Path(sys.argv[1]))' "$KIT"
```

The retained kit passed with silent exit 0. The check follows the
pinned kit to both candidate records and verifies the two ISOs, kernels,
native payloads, firmware pairs and graphical owner. Both source maps
matched all 5,161 paths and SHA-256 hashes in the public commit. Git
reads the blobs offline without switching branches or writing a source
copy. The maps record file contents, not executable bits. This comparison
does not rebuild external dependencies, reproduce the binaries or
qualify a guest boot.

### Repeat the offline ISO assembly

Use the same frozen `KIT` and Git history as above. The checkout also
needs the [boot dependencies](../boot/DEPENDENCIES.md) and pinned
xorriso. Allow 128 MiB of temporary disk space. From the checkout root run

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.repack_offline_baseline(a.Path(sys.argv[1])))' "$KIT"
```

The check verifies the kit and source first. It compares the four loose
boot modules against each original ISO, then runs the existing
[image builder](../scripts/image.py) twice per role in fresh temporary
directories with `AETHER_R1_SOURCE_IMAGE=1`. Each build must preserve the
exact paths and bytes of all eleven files from its original ISO. The
generated boot catalog is excluded from this file comparison. The two
new images for each role must match byte for byte, including the catalog.

The command prints both SHA-256 values and removes temporary outputs.
It now sets the builder process mask to `077` to match the personal VM
launcher. The earlier [#650 run](https://github.com/gonz0w/Aether/pull/650)
inherited `022` and produced the historical values below. Both pairs
were repeatable, but file permissions in the images differed.

| Role | Historical fixed-date ISO SHA-256 with mask 022 |
| --- | --- |
| seed | `f295662e2026e85b75cbe0b884db09203debfce4e8a2b91f4aed78a11f30e6bb` |
| cold | `322ead0a4de37674faf362e90dc2b80726360b0ae251f16333c06c54f252bbdd` |

The originals used different image metadata. Keep their recorded digests
for kit verification. This check reuses the #583 binaries. It does not
compile them from source, establish independent reproduction or boot a VM.

### Recompile the offline kernels and boot modules

Use the verified #583 kit above and a clean public checkout at
`ee97b178` with the pinned tools and boot dependencies. Keep the current
audit code available for the comparison. Set `KIT` to the absolute path
of the original kit and `REBUILT` to a fresh absolute path outside the
checkout. Allow 4 GiB for the new kit and compiler caches.

Run the historical preparation from the root of `ee97b178`.

```sh
AETHER_R1_SOURCE_IMAGE=1 python3 -B scripts/personal_vm.py prepare "$REBUILT" \
  --seed "$KIT/seed/native-c.bin" --system "$KIT/cold/native-c.bin" \
  --peer "$KIT/cold/owner.bin" --fixture "$KIT/fixture.tar.gz" \
  --sha256 32c37593b38fdcb6bcd0c7be4c997ac617e55ae4bdfd4355f8ff8a47275c3aff
```

After successful preparation, run from the current audit checkout with
the historical commit available in Git.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_kernel_rebuild(*map(a.Path, sys.argv[1:])))' \
  "$KIT" "$REBUILT"
```

The check compares both candidate records and the kit manifest byte for
byte after substituting only the ISO digests from the fixed-date repacks
and their resulting candidate hashes. It also checks the files on disk.
Keep compact results and remove the generated kit and caches after review.
Preserve the original kit.

On one host with Zig 0.16.0, Rust 1.98.0 and xorriso 1.5.8.pl02, both
kernels and all four boot modules per role matched the retained binaries.
The first comparison against the #650 hashes differed. Matching the
launcher mask in the repack reproduced both newly compiled images exactly.

| Output | SHA-256 with mask 077 |
| --- | --- |
| Installer ISO | `7cec8ad7c2bf4aed425bc9ebc05ec0203e5bbbe810988db41774749b77884fc0` |
| Cold ISO | `f90caf5ef524b1cf2a4d30d1a9319d2eb3abe2c2c97f52c6d9f2678610081fd3` |
| Kit manifest | `40e5737c63d2da9220577ec01ce9be874a3c727ed058d7d944d9c277a4f41a6d` |

The preparation reuses the native payloads, graphical owner and firmware.
It does not establish a full independent source build or guest acceptance.

### Rebuild the offline graphical supervisor

The #583 offline kit reused the interactive supervisor from
[PR #574](https://github.com/gonz0w/Aether/pull/574). Use a clean public
checkout at `4c0771e168b7b50bfb24ab4e8b5434a0bcc59edf` for the build.
Set `BASE` to the private directory containing the original `manifest.json`,
`payloads.json` and `visible-bundle`. Set `KIT` to the retained #583 kit.
Use absolute paths. Keep the package inputs and kit unchanged.

The first attempt rejected the retained stage before compilation because
its package state recorded the later #580 recipe. Stage the same 130
payloads afresh with the #574 recipe. Run from the historical checkout
with Rust 1.98.0, Zig 0.16.0 and LLVM 21.1.8.

```sh
set -eu
work="$PWD/userland/build/owner-rebuild-29"
mkdir -m 700 "$work"
origins=d4a2835b2d0eae06dbe3dbb9d98ba472b7bf7102400db21203a26c5bea9c6778
payloads=277af1a1eae3b1e091db4187fc6672118d63e89fa677525a30851e27a66c03e1
timeout 180 python3 -B pkg-mgr/tools/desktop-development.py \
  --manifest "$BASE/manifest.json" --manifest-sha256 "$origins" \
  --payload-receipt "$BASE/payloads.json" --payload-sha256 "$payloads" \
  --bundle "$BASE/visible-bundle" --root "$work/stage"
for run in a b; do
  python3 -B sys-init/scripts/measure-desktop-owner.py --interactive \
    --visible-root "$work/stage" --package-pins "$origins" "$payloads" \
    --output "$work/$run.bin" > "$work/$run.json"
  cmp "$work/$run.bin" "$KIT/cold/owner.bin"
done
```

From the current audit checkout, keep `work` pointing to that directory.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_owner_rebuild(*map(a.Path, sys.argv[1:])))' \
  "$KIT" "$work"
```

Both builds produced identical reports and matched the
[frozen supervisor digest](PERSONAL-VM.md#frozen-iso-baseline). All six
program names, sizes and digests matched the staged selection. The owner
used 46,224 of 65,536 code bytes and 2,408 of 4,096 resident bytes. The
static stack estimate was 16,120 of 65,528 usable bytes. This estimate
does not measure interrupt-time peak use. Remove the generated stage,
reports and binaries after review. The six packaged programs remain
prebuilt inputs. No guest ran.

### Rebuild the interactive display and terminal

Use the same #574 checkout and absolute `BASE` as in the supervisor rebuild.
Set `SDK` to the absolute path of the locked native SDK (seal SHA-256
`f6bc6d6da3b051e1e4617e60ae256cbd35d193b608631ac29f7c42dbe73b13dc`).
Provide the retained X11 headers and libraries at `userland/build/x11`.
The historical terminal recipe checks the XCB, Xau and descriptor archive
digests and builds the service runtime during each link.

```sh
set -eu
work="$PWD/userland/build/programs-29"
mkdir -m 700 "$work"
for run in a b; do
  (
    d="$work/$run"
    mkdir -m 700 "$d"
    export TMPDIR="$d"
    timeout 120 rustup run 1.98.0 rustc --target=x86_64-unknown-none \
      --edition=2024 --cfg native_interactive -Dwarnings -C opt-level=z \
      -C panic=abort -C relocation-model=static -C lto=fat -C codegen-units=1 \
      -C link-arg=-Tuser/native-init/sustained-worker.ld -C strip=symbols \
      user/display/desktop.rs -o "$d/aether-display"
    cmp "$d/aether-display" "$BASE/visible-bundle/installed/aether-display"
    timeout 120 python3 -B userland/experiments/filesystem-service/desktop-service.py \
      --sdk "$SDK" --terminal --output "$d/terminal.a"
    timeout 180 python3 -B userland/experiments/x11/terminal.py \
      --sdk "$SDK" --descriptor "$d/terminal.a" --output "$d/aether-terminal"
    cmp "$d/aether-terminal" "$BASE/visible-bundle/installed/aether-terminal"
  )
done
```

Return to the current audit checkout with `work` still set.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_program_rebuild(*map(a.Path, sys.argv[1:])))' \
  "$BASE" "$work"
```

Both runs matched the original package bytes, pinned receipt and
[#603 plan](../pkg-mgr/fixtures/desktop-development/personal-slate-plan.json)
for the 6,544-byte display and 156,176-byte terminal. Both passed the
static x86_64 ELF checks. The terminal contained all 95 glyphs.
Each descriptor archive matched the recipe pin. Remove the generated
work directory and any temporary X11 link after review. Preserve its target.
This check reused the SDK and X11 libraries. It excludes Xvfb, the window
manager, its module and FvwmCommand. No guest ran.

### Rebuild the installed FvwmCommand client

Use the #574 checkout and absolute `BASE` from the supervisor rebuild.
Set `DESKTOP` to a local [Desktop repository](https://github.com/gonz0w/aether-desktop)
containing commit `1713b24d9823d2b412b92d6dcb8b96f3977ed19c`. Set
`GO_ARCHIVE` to the pinned `go1.27.2.darwin-arm64.tar.gz` described in the
[Go recipe](../userland/experiments/go-runtime/README.md#installed-fvwmcommand-for-the-visible-session).
Use Zig 0.16.0 and a fresh output directory. The recipe checks the module
tree and archive, applies the read-only patch and runs host controls before
building the freestanding client.

```sh
set -eu
work="$PWD/userland/build/command-29"
mkdir -m 700 "$work"
tool=userland/experiments/go-runtime/fvwmcommand/check.py
for run in a b; do
  timeout 300 python3 -Bu "$tool" "$DESKTOP" "$GO_ARCHIVE" --output "$work/$run/FvwmCommand"
  cmp "$work/$run/FvwmCommand" "$BASE/visible-bundle/installed/FvwmCommand"
done
```

Return to the current audit checkout with `work` still set.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_command_rebuild(*map(a.Path, sys.argv[1:])))' \
  "$BASE" "$work"
```

Both 45,555-byte clients matched the original package, audit ledger and
Slate plan. The Zig loader test admitted each image at 58 pages including
startup, entry `0x201a60`. It rejected the raw image and the displaced TLS
template. All six installed host cases passed in each run.

A direct comparison of the JSON receipts failed because the compiler paths
and trim arguments contained different temporary directories. The audit
pins the complete report after replacing only the Go executable, trim
mapping and two Zig source arguments with checkout-relative or scratch-relative
forms. This retains all 14 command results, source hashes, loader output
and profile selection. Remove both output directories and their parent after
review. No guest ran. Xvfb, FVWM and FvwmMFL remain separate rebuilds.

### Rebuild the installed Xvfb display service

Use the same #574 checkout, absolute `BASE` and locked `SDK` as the display
and terminal rebuild. Set `INPUTS` to the directory of pinned X.Org archives
for the [server recipe](../userland/experiments/x11/README.md#full-xvfb-static-link-experiment).
Provide the retained `x11`, `xvfb-deps-size` and `keymap` directories
under `userland/build`. This reuses Xau, the rendering libraries and the
precompiled US keymap. Start with no `server-*.json` receipts or
`xvfb-installed-display` output there. Run sequentially in a dedicated
checkout so each invocation produces exactly one new receipt.

```sh
set -eu
build="$PWD/userland/build"
work="$build/xvfb-29"
mkdir -m 700 "$work"
X=userland/experiments/x11
for run in a b; do
  d="$work/$run"
  mkdir -m 700 "$d"
  timeout 120 python3 -B userland/experiments/filesystem-service/desktop-service.py \
    --sdk "$SDK" --output "$d/descriptor.a" > "$d/descriptor.json"
  sha=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["sha256"])' < "$d/descriptor.json")
  pin=$(python3 -B "$X/installed.py" --descriptor "$d/descriptor.a" \
    --descriptor-sha256 "$sha" --output "$d/installed.json")
  timeout 300 python3 -Bu "$X/server.py" --inputs "$INPUTS" --sdk "$SDK" \
    --installed-manifest "$d/installed.json" --installed-sha256 "$pin" \
    --display-service > "$d/build.log"
  cat "$d/build.log"
  mv "$build/xvfb-installed-display" "$d/server"
  mv "$build"/server-*.json "$d/server.json"
  cmp "$d/server/Xvfb.elf" "$BASE/visible-bundle/installed/Xvfb"
done
cmp "$work/a/server/libxvfb-server.a" "$work/b/server/libxvfb-server.a"
```

Return to the current audit checkout with `work` still set.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_xvfb_rebuild(*map(a.Path, sys.argv[1:])))' \
  "$BASE" "$work"
```

Each build compiled 244 units and recorded 568 successful commands.
Both 1,361,552-byte static executables matched the original installed
file, pinned receipt and Slate plan. The embedded US map passed its
format and digest checks. The 2,715,020-byte server archives matched.

The audit checks the descriptor digest, installed display profile, command
statuses and every output against its run receipt. It pins the names, sizes
and digests of 258 outputs together. The remaining file, `Xvfb.map`,
differed only in scratch and run paths between these builds. Its bytes are
checked against its own receipt. The audit does not pin the command lines
or compare map contents across runs. Remove the work directory and any
temporary dependency links after review. Preserve the linked inputs.
No guest ran.

### Rebuild the personal Slate manager and command module

For [#29](https://github.com/gonz0w/Aether/issues/29), start with a clean
source archive of [Desktop f1e6b5b](https://github.com/gonz0w/aether-desktop/tree/f1e6b5b1bd719be3b79728f9e711139c8c7cc616)
in `DESKTOP`. Use the [Desktop build instructions](https://github.com/gonz0w/aether-desktop/blob/f1e6b5b1bd719be3b79728f9e711139c8c7cc616/tools/maintenance/AETHER-PACKAGING.md)
for the locked SDK, compiler-rt 21.1.8 source archive and client overlay.
Set `CLIENTS` to the directory containing the verified 648-file sysroot
and `OS_SRC` to [Aether 8e58516](https://github.com/gonz0w/Aether/commit/8e58516fdcd9838de9cbf69e17e6cc6e1fc81ced)
for the process client. The builder checks its source digest before compilation.
Use absolute paths. Keep the two outputs at the same depth because the build
can embed relative source paths.

Run from Aether with Meson 1.9.1, Ninja 1.13.0 and Go 1.27.2 on PATH.
Go 1.27.0 failed the configure check. Selecting the supported local toolchain
resolved that failure. Use fresh output directories.

```sh
set -eu
rt="$PWD/userland/build/slate-runtime"
mkdir -p userland/build
timeout 120 python3 -B userland/experiments/native-service-runtime/build.py \
  --sdk "$SDK" --desktop --output "$rt"
pair="$DESKTOP/builddir/port52-installed"
for run in candidate alternate; do
  (cd "$DESKTOP" && timeout 240 python3 -B tools/maintenance/aether_wm.py \
    --sdk "$SDK" --runtime "$rt/libaether_runtime.a" --clients "$CLIENTS" \
    --compiler-rt "$COMPILER_RT" --process-sources "$OS_SRC" \
    --slate --personal-config --output "$pair/$run")
done
diff -qr "$pair/candidate" "$pair/alternate"
for run in candidate alternate; do
  python3 -B - "$pair/$run" <<'PY'
import hashlib, json, pathlib, stat, sys
root = pathlib.Path(sys.argv[1])
plan = json.loads(pathlib.Path("pkg-mgr/fixtures/desktop-development/personal-slate-plan.json").read_bytes())
for name in ("/usr/local/bin/fvwm3", "/usr/local/libexec/fvwm3/1.1.6/FvwmMFL"):
    entry = plan["files"][name]
    file = root / "stage" / name.lstrip("/")
    if (file.is_symlink() or not file.is_file() or
            stat.S_IMODE(file.stat().st_mode) != int(entry["mode"], 8) or
            hashlib.sha256(file.read_bytes()).hexdigest() != entry["sha256"]):
        raise SystemExit("Slate mismatch " + name)
    print(name, file.stat().st_size, entry["sha256"])
PY
done
```

Both builds completed 208 Ninja steps. The 3,770,880-byte manager and
328,656-byte FvwmMFL matched the [personal plan](../pkg-mgr/fixtures/desktop-development/personal-slate-plan.json).
The receipts and staged file contents matched across the two builds.
Both used the same rebuilt desktop runtime, SDK and verified client overlay.
This check covers the two packaged programs only. Independent reproduction
of the complete ISO and distribution review remain open. Retire disposable
outputs after review and keep the input archives separate.

### Trace the installed notices to source files

Use the original #574 `BASE` described in the [supervisor rebuild](#rebuild-the-offline-graphical-supervisor).
Only its original manifest and shared notice files are used. The comparison
uses the [personal defaults inventory](../pkg-mgr/fixtures/desktop-development/installed-visible-personal-r1-defaults.json)
for the expected paths and hashes. It makes no comparison of manager binaries
between these profiles.

Set `DESKTOP` to the local Desktop Git repository containing both the
manager and Go client revisions. Set `INPUTS` to the 15 Xvfb source
archives' directory. Use `CLIENT_SOURCES` for the X11 client archives
and `C_SOURCES` for the six supporting libraries listed in the
[ledger](../pkg-mgr/fixtures/desktop-development/personal-slate-audit.json).
Use the locked `SDK`, compiler-rt 21.1.8 archive in `COMPILER_RT` and
Go 1.27.2 Darwin arm64 archive in `GO_ARCHIVE`. Use absolute paths to
regular files with no symlinks. Keep the two X11 source sets separate.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_notice_sources(*map(a.Path, sys.argv[1:])))' \
  "$BASE" "$DESKTOP" "$INPUTS" "$CLIENT_SOURCES" "$C_SOURCES" \
  "$COMPILER_RT" "$SDK/musl-1.2.6.tar.gz" "$GO_ARCHIVE"
python3 -B -m unittest discover -s tests -p test_desktop_audit.py
```

All 123 notice paths matched, representing 74 distinct file hashes.
The checker reads pinned archives in memory, takes the cJSON header from
the selected manager source and checks the two Desktop revisions separately.
It compares each notice to both the fixed digest and the retained bundle.
This establishes byte identity only. Source delivery, distribution review
and the separate networking companion remain outside this check.

### Check the graphical Zsh source notice

The [internal compiler and terminal candidate](../sys-init/docs/R1-CANDIDATE.md#frozen-outputs)
has a separate notice companion. A host replay of the
[collector](../sys-init/scripts/r1_notices.py) with the ten
[locked archives](../sys-init/scripts/r1-combined-lock.json), frozen local
inputs and installed runtime notices reproduced 1,306 records containing
3,185,927 bytes. The directory digest matched both the input lock and the
[output record](../sys-init/docs/r1-combined-outputs.json). This replay
covered the companion alone. It did not rebuild the ISO.

The offline and network desktop trials used the same
[Zsh recipe at `78acb510`](https://github.com/gonz0w/Aether/blob/78acb5107bfecb6ce8faff05a64ea3478724a4ee/userland/experiments/filesystem-service/r1-zsh-source.py)
and [graphical sizing patch at `04cff183`](https://github.com/gonz0w/Aether/blob/04cff1839c5f6d706f5022c4f58a8954001d2392/userland/experiments/filesystem-service/zsh-graphical-size.patch).
Use those revisions for this comparison. The later recipe includes rescue
options. Apply the patch to the locked Zsh 5.9.2 `Src/init.c` with
`/usr/bin/patch --batch --fuzz=0` and a separate output file as in the
recipe. The original, patch and output matched all three recipe digests.

Calling the collector's `notice_bytes` with the name `Src/init.c` on
each version returned identical license comments, 1,262 bytes with SHA-256
`58f8e7db6d2d112c23f4a211ecb34a6c3f060f5b5461c3afb9141a9078a46009`.
Keep the patch and build instructions with the modified source. This
comparison covers one file and does not establish complete desktop notice
coverage or source delivery.

### Verify the shell and terminal patches

The host's `/usr/bin/patch` SHA-256 started with `8ccba037f794`.
The historical recipe and combined lock require `66cbc7f30b7b`.
The graphical comparison above matched the output bytes, but this host
does not meet the frozen build prerequisite. Keep the original tool pin.

A separate source check used the two desktop revisions above and the
locked Zsh 5.9.2 and ncurses 6.6 archives. The recipe and all nine patch
files matched between revisions. For each hunk, compare the context and
removed lines at the exact original line number, then check the new line
number and both line counts. Accept no offsets or fuzzy matches. Check
the original, patch and each intermediate result against the recipe's
SHA-256 values. For `exec.c`, apply the five `zsh-execute-` patches in
the order shown below.

| Archive member | Patch names without `.patch` | License comment bytes |
| --- | --- | ---: |
| Zsh `Src/exec.c` | `stack`, `external`, `hash-stack`, `hash-wait`, `hash-command` | 1,520 |
| Zsh `Src/jobs.c` | `zsh-jobs-hash-wait` | 1,236 |
| Zsh `Src/builtin.c` | `zsh-public-runner` | 1,299 |
| Zsh `Src/init.c` | `zsh-graphical-size` | 1,262 |
| ncurses `ncurses/tinfo/db_iterator.c` | `fd-tinfo-directory` | 2,184 |

All nine patch results matched. For each member, the collector returned
the same nonempty license comments before and after every patch. This
checks the selected comments only. The source changes and build scripts
still need to accompany the corresponding release sources.

### Read boot notices and UEFI files from an ISO

Use a frozen local ISO and its independently recorded SHA-256. Set
`IMAGE` to the direct path of one regular file and `ISO_SHA256` to the
matching installer or cold digest. For the two Slate profiles use the
tables above. Run from the checkout root with the
[pinned xorriso](../boot/dependencies.json).

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, desktop_notices as n; n.verify_boot_assets(n.Path(sys.argv[1]), sys.argv[2])' \
  "$IMAGE" "$ISO_SHA256"
```

Silent exit 0 means the image matched before and after readback.
The checker extracts only four named files into a temporary directory.
It compares `boot/LICENSE-Aether.txt` to the [project license](../LICENSE)
and checks `boot/LICENSE-Limine.txt`, `boot/limine-uefi-cd.bin` and
`EFI/BOOT/BOOTX64.EFI` against the [combined input lock](../sys-init/scripts/r1-combined-lock.json).
Keep the image unchanged throughout the check.

Both images from the [earlier offline #583 baseline](PERSONAL-VM.md#frozen-iso-baseline)
passed with the installer and cold digests recorded in
[#29](https://github.com/gonz0w/Aether/issues/29). The original #629 and
#631 images were unavailable for this check. Their receipt comparisons
remain separate. This readback covers four files only. It does not boot
the image or establish full source and notice delivery.

### Remaining release work

Preserve the separate F9 diagnostic. Under
[#29](https://github.com/gonz0w/Aether/issues/29), review the complete
ISO including boot assets, Zsh, OpenZFS and the compiler. Arrange and
verify corresponding source delivery including modifications, dates,
generated inputs, build scripts and installation instructions. Confirm
the companion accompanies the selected artifact and review compiler
contributions and attribution. This host check cannot grant distribution
approval or establish source delivery.

## Offline desktop compiler and shell comparison

For [#29](https://github.com/gonz0w/Aether/issues/29) and
[#244](https://github.com/gonz0w/Aether/issues/244), compare the offline
#629 selection with the [#700 terminal outputs](../sys-init/docs/r1-host-29/outputs.json).
The #642 replay recorded the same system envelope as #629
(`f18829ab` in [capacity evidence](capacity-evidence.json)). Its
`development-cc-desktop` owner report recorded 913,618 bytes of boot data
with SHA-256 `cca42bf00343a7836ae08621254bcb0d92d805f0b6f4801726bde4b0e2003ce6`.

Run from a full public checkout with local commit
`78acb5107bfecb6ce8faff05a64ea3478724a4ee`. Set `BUILD` to the retained
`userland/build` containing `cc453shell`, `cc453/cc-fit` and the corrected
`wc-fit-corrected` and `make-fit-corrected` directories under `cc453/combined`.
Keep both COPYING files and the three original fit receipts. Set `TOOLS`
to the original `development-image-189-receipts/tools.json`. Use absolute,
symlink-free paths. The check reads the pinned package encoder and seven
recipe inputs from local Git into temporary storage. It runs the encoder
only and packs the reference in memory. No retained executable is launched.

```sh
PYTHONPATH=scripts python3 -B -c \
  'import sys, audit_desktop as a; print(a.verify_desktop_tools(*map(a.Path, sys.argv[1:])))' \
  "$BUILD" "$TOOLS"
python3 -B -m unittest discover -s tests -p test_desktop_audit.py
```

The original receipts and notices reproduced the reference digest.
Zsh was checked separately against the offline shell record. The result
prints complete SHA-256 values. Prefixes from the retained comparison follow.

| Input | Offline desktop | #700 terminal |
| --- | --- | --- |
| bytecount | `2ebcdd42` | `2ebcdd42` |
| runner | `0e792618` | `0e792618` |
| wc | `79c07c00` | `472e9812` |
| compiler | `6231c16f` | `055603cb` |
| Make | `268b7d1f` | `746239c4` |
| Zsh | `5641b6e4` | `671f0aaa` |
| Boot data | `cca42bf0` | `24aa98cf` |

The current wc builder rejected the historical fit because its source
digest changed. Keep that guard. Repacking with the recorded recipe
does not rebuild the tools, read back either ISO or qualify current
sources. Select one desktop build with matching tool receipts before
running the combined graphical, serial, persistence and recovery checks.
Keep the separate capacity source comparison below.

## Capacity evidence for the two desktop ISOs

The current package and filesystem sources changed after the recorded
desktop trials. On `824e56d` the source check stops at
`pkg-mgr/development.rs`. The store and engine policy also differ.
Keep that refusal when evaluating new builds. The historical comparison
does not qualify current package or storage behavior.

Run these host checks from a public Git checkout with the three source
commits below available locally. No guest, disk image, SDK or download
is required. A shallow checkout missing a commit cannot complete the audit.

```sh
python3 -B scripts/audit_capacity.py
python3 -B -m unittest discover -s tests -p test_capacity_audit.py
```

The [compact observations](capacity-evidence.json) record SHA-256
identities, reported limits and complete package listings from the
retained trials. The check pins those observations, the
[compiler outputs](../sys-init/docs/r1-combined-outputs.json) and the
[Slate ledger](../pkg-mgr/fixtures/desktop-development/personal-slate-audit.json).
It compares selected sources at the three revisions and checks the
current package and storage files against the desktop revisions.
After validating the compact records and historical comparisons, the
check lists all selected source files that differ from the desktop builds
and exits unsuccessfully on any difference. A historical match alone
does not qualify the current checkout.
For a private replay, append `--replay "$QUAL410" "$DESKTOP_RUNS"` to
the first command. Supply the retained capacity result and UART directory
and the parent of iso29 and netiso246. This compares the projection again
from receipts, engine reports, pack recipes and serial logs. The public
check cannot authenticate retired binaries or replay missing raw logs.

| Trial | System source | ISO digest prefix | Observed local packages |
| --- | --- | --- | --- |
| [#410](https://github.com/gonz0w/Aether/issues/410#issuecomment-8204084023), 256 MiB | `970cf280` | `4d2ac507` | Five exports with 0, 4, 8, 8 and 8 locals. The last eight were slots 2 through 9. |
| #629 offline, 512 MiB | `78acb510` | `a8f33f4d` cold | Listed new alongside bytecount, then bytecount alone after removal and again after reboot. |
| #631 private network, 512 MiB | `04cff183` | `b6be7d65` cold | Verified bytecount on both boots. No local listing was captured. |

### What transfers

The [ALP1 implementation](../pkg-mgr/development_local.rs), local name
rules and [OpenZFS fixture intake](../scripts/openzfs_namespace.py) match
byte for byte. Each trial started from the same disk digest
`51d81033` before guest writes. All use the development-cc AENFS018
boot envelope format. ALP1 stores a 64-byte header and up to 65,536
program bytes. Eight local or pending removal records fill the local
allowance. A separate guard can refuse installation at 16 directory
entries. A no-space error alone cannot identify the cause.

Both desktop engine reports confirm 65,600 bytes per local record,
65,536 bytes per ordinary home file, 192 mutations, 16,384 requests
and 40 observed objects. The desktop store separately caps
`fvwm/config` at 4,095 bytes. Reuse the [ordinary-file probe](../sys-init/tests/capacity-files.c)
and [ordered expectations](../sys-init/docs/DEVELOPMENT-IMAGE.md#check-the-file-and-local-package-limits)
as test inputs. Preserve the desktop session's own launch and export rules.

### Limits of the original comparison

The package integration, filesystem policy and store changed since
#410. Each engine, envelope and ISO has a distinct digest. The desktop
Zsh recipe also pins a different executable. The shared initial disk
precedes desktop installation. Neither desktop run listed packages
before its first change. The 131 and 134 payload counts do not measure
ALP1 occupancy. Bytecount is a catalog package outside those eight slots.

The host audit compares the original three records only. The separate
installed run below covers the offline profile.

### Offline installed capacity result

On 2026-12-30 the [installed capacity check](PERSONAL-VM.md#installed-capacity-check)
passed on the 512 MiB offline profile from `78acb510`. Both rebuilt UEFI
images matched their expected 11 files. The ISO timestamps and digests
differ from #629. The 131 payloads, 159-entry snapshot, kernels and
source maps matched. The kit SHA-256 was
`421fb639e8a55d5fa55543f3b912758275021f4f0dc507af0f28d27e05a36eab`.

The first [attempt](https://github.com/gonz0w/Aether/issues/29#issuecomment-8212737874)
stopped before any package command because the controller expected host
UTC. The corrected controller checked the fixed virtual clock on each
open. One fresh installation and five serial sessions took 907 seconds
under the 2,220-second aggregate limit. The installer took 644 seconds
of its 1,500-second allowance. Each session had 180 seconds.

| Export | Seconds including launcher | Local packages | Disk SHA-256 prefix | Serial SHA-256 prefix |
| --- | ---: | --- | --- | --- |
| Install | 647.78 | Unmeasured | `72a5173ffed5` | `7588f88fa96e` |
| Seed | 106.03 | 1 | `93e19615704b` | `f265f428545e` |
| Half | 40.66 | 1–4 | `79a2d1b44f44` | `50b571048676` |
| Full | 46.84 | 1–8 | `ab7a3018021a` | `c5d92158eb24` |
| Reuse | 33.16 | 2–9 | `57cca9f281c7` | `a3bc643f5a1c` |
| Cold | 29.51 | 2–9 | `2616cd5e9430` | `54632f1af3a6` |

The initial listing was empty. With bytecount and eight locals installed,
slot9 failed with status 1 and a no-space diagnostic. All eight survived
reboot. Removing slot1 allowed the unchanged slot9 to install. It ran
again after a cold reopen. Each session verified bytecount, the note,
the workdir preference and every byte of the 65,536-byte file through
EOF. The initial writer also verified refusal of byte 65,537.

All six exports used the same disk identity and chained hashes. The
five sessions reclaimed 17 processes through 119 cleanup phases. The
network profile, graphical startup, whole-pool exhaustion and interrupted
writes remain outside this capacity result.
