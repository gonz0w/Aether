# Reproduce the internal R1 candidate

**Distribution is blocked.** This [review decision](https://github.com/gonz0w/Aether/issues/386#issuecomment-7840100270)
covers offline engineering work on the combined compiler and terminal image.
It does not approve a release, change trusted signers, select new versions,
or authorize guest execution. Keep [#29](https://github.com/gonz0w/Aether/issues/29)
open for qualification of the complete system.

Check the [compatibility and recovery matrix](R1-COMPATIBILITY.md)
before choosing a machine, reusing a pool or installing a package.

For the later host selection, use [the separate #29 procedure](#reproduce-the-separate-29-host-selection).
The instructions below identify the original #386 build.

## Identify the candidate

Use the [frozen system commit](https://github.com/gonz0w/Aether/tree/970cf280f694574f345a4163ec152c7a6f00346c)
and [input lock](../scripts/r1-combined-lock.json). The system source tree
is `0c517046f49c07f739cb7de50107deca3a32c17f`. The [freeze record](https://github.com/gonz0w/Aether/issues/386#issuecomment-7840171672)
supplies the independent lock digest. Review tools live outside the system
checkout. Building a later main revision with the same flags changes the
source selection.

The lock covers the working files and executable bits, original source
archives, signature material, boot files, installed tool lock and auxiliary
inputs. The tool lock includes absolute paths. Its exact byte hash enters
package records. Use the same installed tools and paths on this host.
The script also checks Rust target libraries, the Zig library tree,
clang resource headers, host generator SDK settings and helper executables.
This does not attest the entire host, operating system or SDK.

## Frozen outputs

The two operators independently reproduced the [output record](r1-combined-outputs.json)
with SHA-256 `2c75752f30058625142fa050b1e6bd08f1841a7be9609750dc2c0d228e7a7620`.
Each ISO has SHA-256
`4d2ac5073fa4b0623e5e21246e2efa386bd644e39b5a7a2104d03071ee6418da`.
That matches [the four-boot image](https://github.com/gonz0w/Aether/issues/384#issuecomment-7839516656).
This is a host reproduction. No new guest runs were performed. Earlier
guest evidence remains subject to the [freshness rule](../../docs/DEVELOPMENT.md)
and applies only to its tested cases.

## Prepare two builds

Use the tools in the [source instructions](R1-ZSH-SOURCE.md). Supply a
trusted offline input directory as `$inputs`. Reuse only original inputs and
the reviewed tools. Preserve the exact relative filenames in the lock.

- Put the ten archives from `archive_origins` in `source-inputs/` and
  `source384/` as listed. Include the [candidate descriptors, keys and
  signatures](R1-SOURCE-REVIEW.md#combined-candidate-inputs). Skip the old
  Toybox 0.8.14 archive and legacy musl signature.
- Provide `source-tools.json` from the selected host. The
  [tool preparation script](../scripts/prepare-r1-zsh-toolchain.py)
  explains its format. A regenerated lock must match the frozen digest.
- Include the [prepared boot files](../../boot/DEPENDENCIES.md) under
  `limine/` and `firmware/` plus their `manifest.json`. The latter
  firmware directory is a host prerequisite and stays outside the ISO.

Each operator uses a **different new directory** as `$checkout`. Use
absolute paths without spaces. Run from the review checkout. Set `$repo`
to a trusted local clone of the public repository with the frozen commit.
Do not copy an existing work tree, build outputs, caches or an SDK.

```sh
pin=6258be1c6e6fa488c645fef2af080ad245ebbce886315bd07f2ee593a11f5c2b
git clone --no-hardlinks --no-checkout "$repo" "$checkout" &&
  git -C "$checkout" switch --detach 970cf280f694574f345a4163ec152c7a6f00346c &&
  python3 -B sys-init/scripts/r1_candidate.py build "$checkout" \
    --inputs "$inputs" --lock-sha256 "$pin"
```

The optional `check` action in place of `build` checks the fresh checkout
and input hashes without compiling. The full build also verifies signatures.
It constructs the SDK, service runtime, OpenZFS support and combined image
in order. Source verification has 90 seconds. Each existing build aggregate
has 300 seconds and 4 MiB of captured output. Each operator keeps the
command and result for each phase. On failure, stop, preserve the first
failure and inspect the phase log under `userland/build/r1/`. Never reuse
an incomplete tree. The review tool cannot run a guest or publish an image.

Only after both operators finish, set `$first` and `$second` to their
checkout paths. Keep the same input directory and reviewed pin.

```sh
python3 -B sys-init/scripts/r1_candidate.py compare "$first" \
  --other "$second" --inputs "$inputs" --lock-sha256 "$pin" &&
  cmp sys-init/docs/r1-combined-outputs.json "$first/userland/build/r1/candidate-record.json"
```

Expect 18 matching products and identical companion notices, followed by
a silent match against the frozen output record. Two matching builds alone
could still differ from the selected candidate. The check
reads both sets of files again, rejects shared product files and compares
the SDK receipt, libc, runtime, support receipt, VT100 data, shell,
bytecount, wc, compiler, runner, Make, filesystem engine, Owner, reference,
artifact lock, envelope, kernel and ISO. A mismatch stops the comparison.
Operator separation and new checkout creation require separate review.
Hashes alone cannot prove independent execution. Logs and command receipts
can contain distinct work paths and are outside the binary comparison.

In each output directory, `candidate-record.json` binds the ISO and other
outputs to the input lock and the entire `notices/` directory. Use
`notices/index.json` to look up original archive and member names, notice
text files and hashes. Files ending in `.txt` preserve the original bytes,
including the Rust library copyright document in HTML. Inspect them as
data. The index identifies 1,306 records and has SHA-256
`cd083f102ae2668d4df4b1b915687b65f6d005c85e1387d82d35cdb3ae803d4d`.
The collector includes license files and selected source comments
from the build areas, including possible discarded code. It cannot decide
which legal terms apply or establish final linked coverage. Retain compact
hashes, commands, results and failure records. Retire owned generated
trees and disposable outputs after verification under the retention policy.

### Diagnose a frozen host mismatch

Run the `check` action above before building on a changed host. It stops
at the first mismatch. In the [#29](https://github.com/gonz0w/Aether/issues/29)
host check on 2027-01-01, a fresh checkout of `970cf280` passed the source
and offline input checks, then stopped at `input changed at /usr/bin/make`.
The [tool pins](../scripts/r1-zsh-tool-pins.json) require a SHA-256 starting
with `19190d277cb1`. Its observed digest started with `fb99a1937cab`.

A separate read-only comparison found the following differences. Use the
[verification code](../scripts/r1_candidate.py) for the exact paths and
directory hashing rules. Compare the installed files as well as the tool
lock itself.

| Input group | Result on this host |
| --- | --- |
| Combined lock inputs | All 25 matched, including `source-tools.json`. |
| Installed tools | 13 of 14 matched. Only `make` differed. |
| Rust native libraries and GNU sed | All three libraries and GNU sed matched. |
| Host helpers | `patch`, `xcrun`, `sh`, `bash` and `dash` differed. Python, GPG, GPGV and SDK settings matched. |
| Directory inventories | Clang headers and the Zig library tree matched. |

Keep the frozen pins unchanged. Use a host that passes the complete
check for this reproduction. A new tool selection needs its own review
and evidence. No compilation or signature verification ran during
this check. The earlier two builds retain their original scope.

### Trace a changed patch tool through the SDK receipt

The [first current-host attempt](https://github.com/gonz0w/Aether/issues/29#issuecomment-8293074200)
passed source verification and built the SDK, runtime and 55 support
objects. Assembly stopped at `reviewed bytes differ: sdk.json` before
the shell build. The SDK receipt includes the digest of the host
`patch` executable under `candidate_musl.patch_tool_sha256`. A change
there can alter the receipt even when every installed SDK file matches.

Check the SDK stage and libc hashes independently. For this attempt all
231 members matched the manifest, the stage digest matched the frozen pin,
and libc, the runtime library and the support receipt matched the frozen
outputs. Replacing only the patch-tool digest in memory reproduced the
original receipt hash. Never use that diagnostic copy as build input.

A separate host selection must bind the actual receipt in
[`candidate-sdk.json`](../../userland/experiments/native-c/candidate-sdk.json)
and the actual patch executable in the Zsh recipe. The
[local source review](../scripts/r1-source-review.json) pins both files.
Review those derived identities together before starting fresh builds.
Keep the original source, tool lock and output record intact.

## Reproduce the separate #29 host selection

This selection keeps the [#386 source and outputs](#identify-the-candidate)
intact. Use the [reviewed source](https://github.com/gonz0w/Aether/commit/336d46f7e8c8e11987e39854ba90d6b13c68fb6b)
and [#29 lock](r1-host-29/r1-combined-lock.json) together. The
[selection record](https://github.com/gonz0w/Aether/issues/29#issuecomment-8293113174)
supplies the independent lock digest. The source changes the `make` and
`patch` tool hashes, the resulting SDK receipt pin and two local review
hashes. The external lock also binds the new identities of `xcrun`, `sh`,
`bash` and `dash`. The other 24 offline inputs stay identical.

Follow [the two-build procedure](#prepare-two-builds) with these changes.
Use a trusted public clone containing the new commit from
`codex/combined-host-source-29`. This branch preserves the standalone
build inputs. Keep it separate from main. From the review
checkout, put the unchanged verification scripts beside the new lock in
a fresh directory named by `$review`. Use absolute, space-free paths.
Do not overwrite the original inputs or the original lock.

```sh
pin=87be2e2316aaa23195b53d6011bed0309aea31003b01ddcb410ebe2e3689a610
revision=336d46f7e8c8e11987e39854ba90d6b13c68fb6b
set -e
mkdir -m 700 "$review"
cp sys-init/scripts/r1_candidate.py sys-init/scripts/r1_notices.py \
   sys-init/scripts/bounded_tools.py sys-init/docs/r1-host-29/r1-combined-lock.json "$review/"
```

Set `$first` and `$second` to different new checkout paths. Each operator
sets `$checkout` to their own path. Use one new `$inputs` directory with
the 24 unchanged files from the lock. Before the first build, generate
`$inputs/source-tools.json` once with the [tool preparation command](R1-ZSH-SOURCE.md)
from the new source checkout. Use the original absolute tool paths and
set `--output` to that new file. Require SHA-256
`045bd0107158dde79f4fbb7690567e6c0ceacb081b8037665009ce759c5563cb`.

```sh
set -eu
git clone --no-hardlinks --no-checkout "$repo" "$checkout"
git -C "$checkout" switch --detach "$revision"
# Only the first operator prepares the shared tool lock.
if test "$checkout" = "$first"; then
  python3 -B "$checkout/sys-init/scripts/prepare-r1-zsh-toolchain.py" \
    --llvm-bin "$llvm_bin" --rust-root "$rust_root" --lld "$lld" \
    --make /usr/bin/make --zig "$zig" --xorriso "$xorriso" --tic "$tic" \
    --output "$inputs/source-tools.json"
fi
python3 -B "$review/r1_candidate.py" build "$checkout" \
  --inputs "$inputs" --lock-sha256 "$pin"
```

Stop at the first failed command. After both builds, compare the two
independent output trees before checking the recorded result.

```sh
python3 -B "$review/r1_candidate.py" compare "$first" --other "$second" \
  --inputs "$inputs" --lock-sha256 "$pin" &&
  cmp sys-init/docs/r1-host-29/outputs.json "$first/userland/build/r1/candidate-record.json"
```

Two separate Codex operators used independent clones and build caches on
the same host. The verifier remeasured all 18 products and the complete
notice inventory. Both builds matched the [output record](r1-host-29/outputs.json)
with SHA-256 `c2b55b6fa6de105564eb3b85780b14a2aaa75f7f1bedff6b755e293787bf4609`.
Both ISOs had SHA-256
`3a6fe2b074958832eb1298a39e33c69644b9440b9801d455a62436255a6b8d62`.

This covers the internal combined compiler and terminal profile only.
Compared with #386, twelve products and the notice inventory matched.
Six products changed.

- The SDK receipt records the changed patch executable.
- The [Owner builder](../scripts/build-r1-zsh-owner.py) supplies the tool
  lock digest to the package builder. The new digest occurs three times
  in `boot-data.bin`. The Owner binary contains the new boot-data digest.
- The artifact manifest, envelope and ISO also changed.

Do not transfer guest results from the old ISO to this selection. This
procedure does not qualify the desktop image or authorize distribution.

## Review the source and notice boundaries

The following review concerns this exact profile. The archive digests and
supplier URLs are in the lock. The [build entry point](../scripts/build-development.py)
selects the compiler and terminal together. Preserve the entire original
archives, complete source checkout and build instructions for any source
delivery. The lock is an inventory. It does not supply source by itself.

| Material | How it reaches the image | Terms and required follow-up |
| --- | --- | --- |
| Aether and Limine 12.7.0 | Kernel, services, boot applications, EFI loader and UEFI CD image | Keep each BSD-2-Clause notice. The ISO carries both in `/boot`. Preserve the 0BSD Limine protocol notice. [Boot pins](../../boot/dependencies.json) identify the binary release and header revision. |
| Zig 0.16.0 and Rust 1.98.0 | Generated code and runtime libraries including Rust core, alloc and compiler builtins | Preserve Zig's MIT text and the full Rust library attribution including third-party exceptions. Check final retained code against these documents. Host executables do not ship. |
| musl 1.2.6 with selected Debian corrections | Guarded static libc, native transport and checked functions | Keep complete COPYRIGHT and component exceptions, the three correction authors, [correction lock](../../userland/experiments/native-c/candidate-musl.lock.json), native changes and build logic. |
| Zsh 5.9.2 and ncurses 6.6 | Patched shell and providers, linked tinfo and compiled VT100 data | Preserve LICENCE, COPYING, per-file notices and the terminfo source header. Keep [the shell recipe](../../userland/experiments/filesystem-service/r1-zsh-source.py) and referenced patches. |
| Toybox 0.8.15+dfsg | Standalone wc, no multiplexer or other applets | Keep the upstream 0BSD LICENSE, [wc configuration](../../userland/experiments/toybox-reference/miniconfig-wc), provider code and candidate recipe. The frame includes the original notice. |
| GNU Make 4.4.1 | Static Make with Aether providers and musl | Retain GPL-3.0-or-later COPYING and file-level terms including LGPL code in fnmatch. Include [generated configuration and link procedure](../scripts/build-development-make.py), providers and library sources. |
| TinyCC 0.9.27 at 62c30a4a | Compiler includes libtcc directly, plus a separate Aether runner | Keep LGPL 2.1 COPYING, LGPL-2.0-or-later libtcc source notices and individual notices. The incomplete relicensing record grants no blanket MIT choice. Provide [adapter and build logic](../scripts/build-development-cc.py), headers, full source and a tested modification and relink route. The build does not ship libtcc1.a. |
| OpenZFS 71a9f9578616a90c3c14bb59629fb4d31bfd68d1 | Private filesystem engine with [Aether overlays](../../user/storage/openzfs-volume/r1-source-overlays/inputs.json) | Keep CDDL, COPYRIGHT, NOTICE, contributor and third-party terms. Identify all modified files and make the exact source, patches, generators and overlay inputs available. |
| zlib 1.3.2 and libtirpc 1.3.6 | [Storage support](../../scripts/r1_openzfs_support.py) compiles eleven zlib units and six XDR units | Retain zlib's license and mark changes. Keep libtirpc COPYING plus the separate Sun BSD notices in XDR source and headers. |

The frozen filesystem link map (`combined/engine/launch/launch.map`) retains
symbols from Lua, LZ4, CityHash, Skein, Edon-R, BLAKE3,
Unicode handling, zstd, zlib, XDR and crypto code. The compiler, runner
and wc maps also show static musl objects. None of these three maps
references libtcc1.a. Inspect the per-file terms alongside
the [OpenZFS license guidance](https://openzfs.github.io/openzfs-docs/License.html).
Preserve the BSD option for zstd 1.4.5, the applicable permissive alternatives
for Fletcher code and the separate Gladman, OpenSSL, BoringSSL and Cryptogams
notices. These are build inputs. Section garbage collection may remove code.
The notice collector reads the [compile list](../../scripts/r1-openzfs-compile.json),
overlay originals, support selections and associated headers. Keep the complete
sources available to resolve attribution questions that comment extraction
cannot answer.

The boot tools, QEMU, the external test pool, OVMF, GnuPG, host SDK,
build-time Python and GNU sed are outside the shipped image. The ISO carries
Aether and Limine licenses. The Make, TinyCC and wc frames carry their own
notices. The companion covers additional static dependencies without
changing the boot filesystem or adding host access to the guest.

### Verify the initial OpenZFS overlays

The [overlay manifest](../../user/storage/openzfs-volume/r1-source-overlays/inputs.json)
and its eight patches were identical at the frozen system revision
`970cf280` and the [offline and network desktop revisions](../../docs/DESKTOP-AUDIT.md#capacity-evidence-for-the-two-desktop-isos)
`78acb510` and `04cff183`. Only `lib/libspl/include/umem.h`
passes through this stage unchanged.

To check the initial adaptations without compiling, verify
`openzfs-71a9f.tar.gz` against the [input lock](../scripts/r1-combined-lock.json).
For each manifest row, locate the unique regular archive member under
`zfs-71a9f9578616a90c3c14bb59629fb4d31bfd68d1/` and check its `sha256`.
Where a patch is listed, check both file names and apply each hunk at
its recorded position with exact context and line counts. Compare the
result with `adapted_sha256` before any further transformations.

All nine original and adapted hashes matched. Use the manifest source
path and both versions of the file as separate inputs to the
[notice collector](../scripts/r1_notices.py). For each pair,
`notice_bytes` returned identical, nonempty license comments.
The originals contributed 9,296 bytes in total. This comparison did
not use the host patch executable or reproduce the complete engine. The
[overlay renderer](../../scripts/r1_openzfs_overlays.py) makes additional
changes, including to `umem.h`.

### Compare generated OpenZFS source notices

A separate host check applied the renderer’s Python transformations to
these nine adapted inputs in memory. It compared each result with its
upstream member using the original source path for `notice_bytes`.
Both settings of `linear_import_buffers` preserved the same 9,296 bytes
of selected comments across the nine files.

Seven files changed after the initial overlay stage with the flag off.
The renderer passed through `abd_os.c` and `backtrace-native.c`. Enabling
the flag also changed `abd_os.c`, which selects linear buffers through
128 KiB. The other eight outputs were identical across settings.

To compare with a retained `engine.json`, use the SHA-256 of each output
under its `base/port/` path in `generated`. The two historical records
below matched all nine output hashes for their respective settings.

| Engine role | Linear import buffers | Recorded engine SHA-256 prefix |
| --- | --- | --- |
| `development-cc` | Off | `5b8a747883ea` |
| `installed` | On | `e6e812138e7a` |

These records identify earlier engines. Neither identifies the frozen
combined engine or either desktop capacity trial. This check did not
rebuild the binaries, inspect other generated files or verify complete
source delivery.

### Supplement the OpenZFS notice index

The frozen companion omits eight upstream files that the overlay renderer
reads directly. The compile list names generated files and the nine-entry
overlay manifest does not list these additional inputs. A replay of the
1,306-record index found no matching member path, source digest or
extracted notice digest for any of the eight.

| Source directory | Files |
| --- | --- |
| `lib/libzpool` | `arc_os.c` |
| `lib/libzutil` | `zutil_import.c` |
| `module/zfs` | `arc.c`, `spa.c`, `txg.c`, `vdev_label.c`, `zio.c`, `zfs_quota.c` |

Keep the [supplement](../scripts/r1_openzfs_notices.py) separate from the
frozen `notices/` directory. Run from the review checkout with Python 3.14,
a direct absolute path to the locked input directory and a new output path
outside the candidate. The command checks the archive before parsing it
and verifies the supplemental JSON digest before creating the file.

```sh
PYTHONPATH=sys-init/scripts python3 -B - "$inputs" "$output" <<'PY'
from pathlib import Path
import hashlib, sys
from r1_openzfs_notices import ARCHIVE, supplement

data = supplement(Path(sys.argv[1]) / 'source-inputs' / ARCHIVE)
if hashlib.sha256(data).hexdigest() != '1f35c888401367e6ddf595a069ee29924e2e8a97d835ecd7ae2922fc4345397d':
    raise SystemExit('unexpected OpenZFS notice supplement')
with Path(sys.argv[2]).open('xb') as stream:
    stream.write(data)
PY
```

The JSON records each member path, source and notice hashes, and the
10,318 bytes of selected comments across all eight files. For both earlier
engine records above, all eight generated hashes matched and the comments
were unchanged. This includes both versions of the label reader derived
from `zutil_import.c`. The supplement does not change the frozen index,
establish complete attribution or deliver the corresponding sources.

### Collect the OpenZFS support header notices

The [support builder](../../scripts/r1_openzfs_support.py) also reads two
headers absent from the frozen notice index. It removes the Linux
filesystem include from `lib/libspl/include/os/linux/sys/vfs.h` to generate
`sys/vfs.h` and forces inclusion of `module/zstd/include/zstd_compat_wrapper.h`
when compiling zstd. Neither header belongs to the eight overlay records.

Use the same locked archive and a separate new path in `$headers` outside
the candidate. This command preserves the upstream comments in a second
JSON file and leaves the overlay supplement unchanged.

```sh
PYTHONPATH=sys-init/scripts python3 -B - "$inputs" "$headers" <<'PY'
from pathlib import Path
import hashlib, sys
from r1_openzfs_notices import ARCHIVE, support_headers

data = support_headers(Path(sys.argv[1]) / 'source-inputs' / ARCHIVE)
if hashlib.sha256(data).hexdigest() != '9c816461ed8bc588d209c6a509afda9fab19c9156be692fa78e305b64db6dac1':
    raise SystemExit('unexpected OpenZFS support header notices')
with Path(sys.argv[2]).open('xb') as stream:
    stream.write(data)
PY
```

The two records contain 949 and 1,677 bytes of selected comments,
respectively. The generated VFS header retained the original comments.
A separate comparison against an earlier support receipt
(SHA-256 prefix `33213650e449`) matched the generated VFS header and all
55 object source hashes. The frozen index covered all 38 OpenZFS, eleven
zlib and six libtirpc source files in that receipt. The frozen combined
receipt starts with `27aa532a94f3`. This source check does not reproduce
that receipt or cover every transitive include.

### Collect the libspl notices for tunables.c

The pinned `lib/libspl/tunables.c` includes `string.h`, `stdlib.h` and
`sys/tunables.h` from `lib/libspl/include/`. The frozen collector selects
the C file but skips these three headers. Their selected comments total
2,900 bytes. This check covers the named source paths only. It does not
establish which code the linker retained.

Use the same locked archive and a new output path in `$tunables` outside
the candidate. Keep this file separate from both supplements above.

```sh
PYTHONPATH=sys-init/scripts python3 -B - "$inputs" "$tunables" <<'PYTHON'
from pathlib import Path
import hashlib, sys
from r1_openzfs_notices import ARCHIVE, tunables_headers

data = tunables_headers(Path(sys.argv[1]) / 'source-inputs' / ARCHIVE)
if hashlib.sha256(data).hexdigest() != '46f7d0f2d9efc0a313dcf566e5f5859bf17ee18d730dc70999eadf3308effa3c':
    raise SystemExit('unexpected libspl tunables notices')
with Path(sys.argv[2]).open('xb') as stream:
    stream.write(data)
PYTHON
```

### Collect the libspl architecture notices

A dependency check for the earlier support receipt `33213650e449` used
Clang 21.1.8 with the [support builder](../../scripts/r1_openzfs_support.py)
flags for each of its 38 OpenZFS inputs. The check replaced the object
compile step with `-M -MT witness` and the source path. It matched the
compiler, resource headers, SDK and generated configuration to that receipt.
All 75 distinct files under the OpenZFS source root matched the locked
archive. This check does not reproduce the frozen combined build or show
which code survived linking.

Under `lib/libspl/include/`, 12 inputs selected
`os/linux/sys/ia32/asm_linkage.h` and one selected `sys/isa_defs.h`.
Each header contributes 966 bytes of comments. To preserve both records,
use a new file outside the candidate and keep the prior outputs intact.

```sh
PYTHONPATH=sys-init/scripts python3 -B - "$inputs" "$architecture" <<'PYTHON'
from pathlib import Path
import hashlib, sys
from r1_openzfs_notices import ARCHIVE, architecture_headers

data = architecture_headers(Path(sys.argv[1]) / 'source-inputs' / ARCHIVE)
if hashlib.sha256(data).hexdigest() != '78e7660c4804cacbb4f10eaf3752249b833088daa1c7e89e9f7ba55d2348d2c7':
    raise SystemExit('unexpected libspl architecture notices')
with Path(sys.argv[2]).open('xb') as stream:
    stream.write(data)
PYTHON
```

## Corresponding source and redistribution

Use the following delivery plan for review before any distribution.

1. Make the complete frozen system source available with its named
   contributors, adapters, generator inputs, patch files and exact build
   and link commands. Include the review helpers separately. Match the
   ten original archives and the descriptor and signature files to the
   lock. An upstream download link alone cannot supply local modifications.
2. Supply the source and build scripts for the exact Make executable
   and linked components. Preserve modification notices and applicable
   installation information. Check [GPLv3 sections 5 and 6](https://gcc.gnu.org/onlinedocs/libstdc++/manual/appendix_gpl.html)
   against the chosen delivery method. The Make source includes library
   components with their own licenses.
3. Identify TinyCC prominently and retain the original LGPL terms and
   disclaimer. Test rebuilding and relinking with a modified library using
   the corresponding application source or suitable linkable objects.
   The [offline modification and relink example](R1-TINYCC-RELINK.md)
   uses a disposable checkout and tests rejection by the normal package
   builder. Supply the actual source and instructions to recipients and
   review the terms for debugging modifications under
   [LGPL section 6](https://opensource.org/license/lgpl-2-1).
4. Identify modified OpenZFS files and contributors. Supply original
   sources, all nine overlay inputs, generated changes and the executable
   source retrieval route under [CDDL sections 3.1–3.3](https://opensource.org/license/cddl-1-0).
   Review component boundaries and any other linked terms with a specialist.
5. Verify the delivered archive, actual retained code, notices, modified
   source and relink procedure before sign-off. No distribution site,
   written offer, installed notice lookup or legal clearance is established
   by the internal build.

## Published advisory review

This is a dated intake review for the frozen selection on 2026-12-18.
The owner accepted these inputs for offline reproduction only. Continue
to use [private reporting](../../SECURITY.md) for new reports. Do not
infer safety from a version string, missing reports or a passing build.

- **musl and wc.** Keep the [reviewed corrections and signed source selection](R1-SOURCE-REVIEW.md#combined-candidate-inputs).
  Recheck signer currency and upstream changes before distribution.
- **Zsh and ncurses.** The [trap discussion](https://www.zsh.org/mla/workers/2026/msg01017.html)
  and [ncurses updates](https://invisible-island.net/ncurses/NEWS.html)
  remain open release decisions. A fixed VT100 entry and tested foreground
  commands cover only part of the shell and terminal behavior.
- **TinyCC and Make.** [Debian tracks open findings in TinyCC](https://security-tracker.debian.org/tracker/source-package/tcc)
  for the selected source family. Restrict evaluation to the reviewed
  offline workload. Decide on remediation before accepting untrusted builds.
  The Make archive is byte-pinned. A separate signature is available from
  [GNU](https://ftp.gnu.org/gnu/make/). This review does not authenticate
  that signature or establish complete Make advisory coverage.
- **Storage.** [OpenZFS's published Linux ioctl issue](https://security-tracker.debian.org/tracker/CVE-2026-79619)
  concerns a Linux authorization path outside this Aether user-space engine.
  [zlib's gzwrite fix](https://www.zlib.net/) concerns a source file absent
  from the selected support list. The [libtirpc tracker](https://security-tracker.debian.org/tracker/source-package/libtirpc)
  lists unresolved issues. The selection compiles XDR without network
  service code. Keep [CVE-2026-141999](https://security-tracker.debian.org/tracker/CVE-2026-141999)
  open for applicability review because the tracker entry alone is insufficient.
- **Toolchain and boot.** [Rust 1.98.1](https://blog.rust-lang.org/releases/1.98.1/)
  corrects a vtable miscompilation after the pinned compiler. Matching builds
  cannot rule out a common compiler defect. Reassess Rust, Zig/LLVM runtime
  terms and the [Limine advisory feed](https://github.com/Limine-Bootloader/Limine/security/advisories)
  at the release decision. No release signer or toolchain upgrade is selected.

## Check the public runner on the frozen image

Use the launcher from the review checkout with the [frozen build](#prepare-two-builds).
The host launcher validates the previous session. It is separate from the
system checkout that supplies the ISO. Keep both revisions in the evidence.

Use absolute paths. Set `$qemu` to the reviewed executable and `$session` to
a new private session path under an existing private directory. Use the
review checkout's pinned firmware. Verify the fixture digest, interpreter,
launcher, image report and ISO against the reviewed plan before boot.
These commands require separate approval and independent review.

```sh
base="$checkout/userland/build/r1"
cmp sys-init/docs/r1-combined-outputs.json "$base/candidate-record.json" || exit 1
python3 -B sys-init/scripts/run-development.py "$base/combined/iso" "$session" \
  --with-cc --with-terminal --check runner-seed --qemu "$qemu" \
  --fixture "$inputs/source-inputs/testpool_zstd.tar.gz"
```

Stop if the writer fails. Verify that the latest result and `export.json`
agree on the runner seed, ISO, disk identity, stopped disk digest and clean
shutdown. Require a complete capture, a confirmed host stop, no remaining
process group and no hangup. The seed must report seven descendants, nine
reclaims, the expected output and final status 126. Only then use the same
session without a fixture.

```sh
python3 -B sys-init/scripts/run-development.py "$base/combined/iso" "$session" \
  --with-cc --with-terminal --check runner-cold --qemu "$qemu"
```

The seed checks help, version, usage and selection errors. It compiles a
program that reads standard input and returns 23, rejects missing and
malformed programs, then replaces the program with one that returns 126.
The cold check must run the saved program twice, with and without `--`.
Both invocations must print `runner arguments and input` through redirected
output and preserve exit status 126. Four processes must be reclaimed.
Check all seven [cleanup phases](../../docs/R1-EXTENDED-CHECKS.md) per
process on both boots. A status alone cannot distinguish a program exit
from a launch failure. Keep the existing per-boot limits of 330 seconds
for work and 360 seconds overall. Stop on any mismatch.

## Check package recovery on the frozen image

Use a fresh build as above. From the review checkout compare the complete
record before preparing any readers. Keep the candidate build intact.
Create a separate private directory `$work` for the five readers and three
disposable sessions. Use absolute paths.

```sh
base="$checkout/userland/build/r1"
image="$base/combined"
operation=4d2ac5073fa4b0623e5e21246e2efa386bd644e39b5a7a2104d03071ee6418da
cmp sys-init/docs/r1-combined-outputs.json "$base/candidate-record.json" || exit 1
mkdir -m 700 "$work" || exit 1
for pair in 0original 0tools 1original 1tools 2original
do
  python3 -B scripts/build-package-removal-observer.py \
    --development --frozen-candidate --operation "$operation" \
    --checkpoint "${pair%%[a-z]*}" --section "${pair#?}" \
    --work "$work/obs$pair" --base-engine "$image/engine" \
    --support "$base/support" --sdk "$base/sdk/stage/usr" \
    --runtime "$base/runtime" --tools-lock "$inputs/source-tools.json" || exit 1
done
```

The opt-in reader checks the pinned output record, common build layout,
18 artifact hashes and operation. The default reader retains its original
SDK and support checks. Verify the tool lock against the frozen inputs.
Check each reader's linked inputs, prepared status, section, checkpoint,
read-only flag and image hashes. Preserve the five report digests before
boot. The observers use their own images. Their operation must match the
parent's ISO hash.

Guest runs require separate approval and independent review. Follow the
[combined image procedure](DEVELOPMENT-IMAGE.md#compiler-and-foreground-tools-on-one-image)
with both launch flags and the [eleven package stages](DEVELOPMENT-IMAGE.md#offline-local-package-check).
Use the five stopped readbacks at the indicated checkpoints. Bind each to
its reviewed report digest and the confirmed parent export. Require identical
disk bytes across each readback. The interruption is a clean exit after
withdrawal and before deletion. This does not test sudden power loss.

Run the pipeline on that pool last. Use fresh separate pools for terminal
input and hangup. Hangup must confirm cleanup without a reusable export.
Stop at the first unexpected result. Record outcomes and review in
[#388](https://github.com/gonz0w/Aether/issues/388). This scope excludes
publication and installed-system qualification.

## Focused controls

Run from the review checkout with Python 3.14.

```sh
python3 -B sys-init/tests/test_r1_candidate.py
python3 -B sys-init/tests/test_r1_notices.py
python3 -B sys-init/tests/test_package_removal_observer.py
```

These checks cover bounded archive and notice handling, changed files,
wrong selection, incomplete evidence, altered products and invalid comparison
requests. They do not run an image. The broader [R1 gates](../../.planning/ROADMAP.md)
still require target workflows, recovery, independent readback, supported
manual lookup, reader and specialist review and operational readiness.
