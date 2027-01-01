# Inspect package flags and patch overlays

SPDX-License-Identifier: BSD-2-Clause.

Use the host inspector to compare a proposed package with a local
selection before considering any build. Run from pkg-mgr with Python
3.10 or later. The example tests create their own synthetic files.

```sh
python3 -B tests/origins-choice-cases.py
python3 -B tests/origins_choices.py --help
```

## Inspect a selection

Supply an absolute package tree, an absolute preview file and three
independent SHA-256 pins. Obtain them from a separately reviewed choice
and transport receipt. Never derive your expected values from the proposed
input at inspection time.

```sh
python3 -B tests/origins_choices.py base/make "$packages" "$preview" \
    "$preview_sha256" "$base_sha256" "$selection_sha256"
```

For a user overlay, append the absolute series manifest path as the
last argument. Its hash already belongs to the local selection. Changing
the patch order requires a fresh selection. No overlay is discovered by
searching directories, repository priority or environment variables.

| Draft | Supported choices |
| --- | --- |
| desktop/xorg-server 21.1.26 | Source record only, fixed Xvfb, optional overlay |
| desktop/xtrans 1.6.0 | Source record only, fixed UNIXCONN, optional overlay |
| base/dash 0.5.13.5 | Optional manuals |
| base/make 4.4.1 | Optional manuals and an explicit grep-status correction |
| base/toybox-dev 0.8.14 | Explicit line-read correction |
| base/toybox and base/wc 0.8.14 | Fixed settings |

The default profile keeps manuals. Lean omits them. An explicit docs
choice overrides either and must agree with ORIGINS_DOCS. Corrections
default off and need an explicit yes to select one package-local patch.
A named correction and an overlay cannot be combined. An empty patch
list means vanilla for this inspection. This does not change the
development image's required corrections or grant build eligibility.

For the [installed X11 display](../../userland/experiments/x11/patches/README.md),
inspect the server and transport separately. A source-only preview binds
source.kv and the fixed setting. It does not describe a complete recipe.
The X11 build selects pinned overlays directly. The package inspector
does not run the build or select hardware.

## Input checks

The host fixture reads one `origins-choices-v1` JSON preview with status
`preview-only`. It uses the [source inspector](ORIGINS-SOURCE-INSPECTION.md)
for file types, ASCII, depth, duplicate keys and canonical hash encoding.
Unlike a complete source record, preview and overlay JSON may contain
whitespace. Pin the exact original bytes including that whitespace.
Use stable caller-controlled absolute paths up to 4,096 filesystem bytes
and 64 components including the root. Reject symbolic links, parent
traversal, nonregular files and multiple hard links. There is no protection
against concurrent changes to caller-owned directories.

- The base digest covers package, version, fixed settings and input
  digests. Verify source.kv, package.mk.in, phases.sh.in and the applicable
  miniconfig and notice bytes under PACKAGE/VERSION. The standalone wc
  notice comes from the corresponding Toybox directory. Source fields
  must match the deferred release record exactly.
- The selection digest covers those base fields plus the effective
  options, environment, ordered patches and optional overlay identity.
  Both digests use compact ASCII JSON with sorted keys and one final LF.
  Check each flag's default, decision origin and effective value.
- For an overlay, require a matching `origins-overlay-v1` series with
  the same owner, name, package, version, base digest and ordered list.
  Require distinct patch basenames ending in .patch, distinct SHA-256
  values and license labels. Read each patch alongside the manifest.
  Named corrections instead use the exact files/ path under the draft.
  Names and licenses are descriptive. Review the independent pins and
  patch contents before any later use.

The shared reader bounds each file at 1 MiB. The preview accepts up to
eight JSON container levels, 64 fixed settings and 16 patches. Package
inputs must fit 64 KiB each. Source records and overlay manifests must
fit 8 KiB each. The inspector hashes the recipe as data. It never runs
Make, patch, a shell or a network client.

## Output and limits

On success, stdout contains one canonical `pkg-origins-choices-v1`
JSON object. It reports the package, version, profile, fixed settings,
sorted option pairs, stage environment, modification label, ordered
patch references, optional overlay identity, preview, base and selection
digests and declared upstream archive digest. It always reports
`inspection-only`, unresolved closure and eligibility `not-evaluated`.
No archive, SDK, signer, license, effective build configuration or
replacement authority is verified. Never evaluate the report as code
or use it to authorize installation. The [closure check](ORIGINS-CLOSURE.md)
and vanilla Make intake retain their existing contracts.

Exit 0 means inspection, help or version succeeded. Exit 64 means
incorrect usage, 2 indicates a rejected input or selection, and 1
indicates I/O failure. Inspect stderr, verify the local inputs against
the reviewed choices and discard any partial output on failure.
Signals follow host Python behavior. No package state is written.

## Extract standalone wc offline

Use the host fixture from pkg-mgr with Python 3.10+, POSIX sh and a
SHA-256 utility. It accepts only the [reviewed Origins inputs](https://github.com/gonz0w/Aether-origins/tree/f1c7d867e056ac93489bd36849e618c0864bee7a)
and the matching 3,618,474-byte Toybox 0.8.14 archive. Supply physical
absolute paths without links, printable ASCII names and stable ancestors.
Use a fresh private parent on a filesystem that supports Unix modes and
symlinks. Allow 32 MiB per attempt. Exclude concurrent writers.

```sh
python3 -B tests/origins_wc_test.py
origins=/absolute/path/to/Aether-origins
archive=/absolute/path/to/toybox-0.8.14.tar.gz
parent=$(mktemp -d) || exit 1
parent=$(cd "$parent" && pwd -P) || exit 1
python3 -I -B tests/origins_wc.py "$origins" "$archive" "$parent/run"
```

The command copies just the pinned tools, recipe inputs and archive.
The pkg-mgr metadata verifier checks the copied archive. The isolated
Origins helpers preflight the recipe and materialize a fresh work directory.
The ordinary [Make fixture](BUILD-FIXTURE.md) rejects all symlinks, so
keep this output outside its root. Only the six fixed sibling links are
allowed. The helper creates them last. No recipe, Makefile or upstream
code runs.

Require exit 0 and the same JSON on stdout and in run/wc.json. The wrkdir
field points to the directory containing source/ and the intake receipt.
Check run/preflight.json and the intake receipt against the reported hashes.
The tree digest covers the 638 rows below the private root sorted by path,
encoded as compact ASCII JSON with sorted keys and a final LF. It binds
regular file bytes and modes, directories and literal link targets.
The fixture checks the root mode and reads the tree back before committing
wc.json. The intake digest varies with the work path.

Usage errors exit 2. On failure or interruption inspect stderr and retain
the entire attempt. Intermediate receipts alone do not indicate success.
Start again with an absent destination. This is an offline host check
under a trusted caller. It grants no source admission, sandbox guarantee,
SDK binding, generator execution, link, stage or installation authority.

## Verify the standalone wc generators

This opt-in fixture executes held upstream code. Obtain approval for
each isolated development trial. Run the synthetic controls without
source archives, SDK or execution approval.

```sh
python3 -B tests/origins_wc_headers_test.py
```

Use the [extraction inputs](#extract-standalone-wc-offline) above, a new
private parent and the guarded Aether SDK directory containing sdk.json
and stage/usr. Use short physical paths with letters, digits, dots,
hyphens and underscores. Reserve 128 MiB. The reviewed Apple Silicon host
needs the pinned system shells and sandbox-exec, Xcode host SDK, LLVM and
LLD 21.1.8, and GNU sed 4.10. The command checks selected tool bytes and
the complete target stage. It relies on trusted host utilities, system
libraries, host SDK and stable paths. No host dependency closure is claimed.

```sh
sdk=/absolute/path/to/guarded-sdk
python3 -E -B -S tests/origins_wc_headers.py --approved-host-trial \
    "$origins" "$archive" "$sdk" "$parent/generation"
```

The flag acknowledges prior authorization. It grants none. A fresh
extraction precedes the unpatched configure and build phases. The
[sandbox profile](../tests/wc-headers.sb) denies network access and
limits file writes to the extracted source, private temporary directory
and device streams. It is specific to this host trial. A missing sandbox
stops the command. Each subprocess group for generation and dispatch has
a 180-second deadline and a 4 MiB per-file limit.

HOSTCC builds kconfig and mkflags for the host. CC uses the guarded
target headers and startup objects for preprocessing and optional library
probes. NOBUILD stops Toybox before applet compilation. Expect the pinned
recipe to exit 2 at its blocked native link message. A separate target
preprocessor pass must emit only APPLET(wc). The fixture checks config.h,
newtoys.h, flags.h, globals.h, tags.h and help.h against the
[#586 development reference](https://github.com/gonz0w/Aether/issues/586).
Only the first timestamp comment is omitted from the configuration
comparison. The receipt retains the full configuration hash.

Require exit 0 and stdout matching generation/headers.json. Inspect
configure, build and table process records and diagnostics in generation/.
The reference run retained host linker cache write denials. It selected
no optional probe libraries. Do not infer target library availability.
Retain failures and partial files without resuming them. Never run the
generated build.sh. This evidence covers header generation only. It does
not authorize source admission, wc linking, installation or execution.

## Link standalone wc offline

Run `python3 -B tests/origins_wc_link_test.py` for synthetic checks.
Each real link needs separate authorization. Use the same reviewed host,
stable physical inputs and private scratch rules as the generator trial.
Reserve 512 MiB for a fresh trial including Zig caches. Supply the pinned
development tools lock (including Zig), guarded SDK with its musl source
tree, retained generation directory and independently recorded SHA-256
of its headers.json. Keep the checkout outside /Users for sandbox reads.
Unset AETHER_DEVELOPMENT_CC and AETHER_MAKE_RECIPES.

```sh
python3 -E -B -S tests/origins_wc_link.py --approved-link-trial \
    "$origins" "$archive" "$sdk" "$lock" "$generation" "$parent/trial" \
    --pin "$headers_sha256"
```

The fixture repeats verified extraction and copies only the six pinned
headers. It reuses the [provider builder](../../userland/experiments/filesystem-service/r1-zsh-source.py)
and guarded Make tool checks. No generator or target runs. Compiler,
linker and inspection tools use the generator sandbox with writes confined
to link scratch and device exceptions. Each has 180 seconds and 4 MiB
combined diagnostics. Scratch size is checked between calls, not a disk quota.
Trusted local orchestration and extraction run outside that sandbox.

Require exit 0 and stdout matching trial/link.json. Keep it private with
link/commands.jsonl, logs, target.map, objects and both ELFs. Check the
ordered CRT, application, provider, libc and final CRT hashes and wraps.
The host checker embeds both files as data for the kernel parser and
layout checks. Disassembly screening does not prove runtime behavior.
The size projection uses the existing reference builder's record lengths
only. Never publish that record for this build. No package is staged or
registered. Stop and retain partial evidence on failure.

## Register standalone wc in a disposable root

Use `python3 -B tests/origins_wc_stage_test.py` for synthetic controls.
For an approved rehearsal, supply the retained link trial and the digest
of link.json recorded independently at review. Use an absent child of a
separate owned 0700 directory. Keep paths physical and stable, use only
letters, digits, dots, hyphens and underscores in path components, and
allow one writer. Reserve 16 MiB. Each host command has 60 seconds.

```sh
python3 -E -B -S tests/origins_wc_stage.py "$trial" "$parent/root" --pin "$link_sha256"
```

The pin identifies an already reviewed link, including its header receipt,
ordered inputs and command log hashes. Never take it from untrusted media.
This step checks the builder and provider against this checkout and reads
only link/wc.stripped.elf from the fixed payload location. It does not
repeat the compiler or loader checks. The v2 record names the actual link
fixture and binds the link and header receipt digests. Evidence stays
advisory. The draft phase still stops before linking.

The recipe declares /usr. This development selection explicitly maps
it to /usr/local under ROOT/stage/wc to match the existing development
bundle. The only files are usr/local/bin/wc (0755) and
usr/local/share/licenses/wc/LICENSE (0644). No alias under usr/bin is
allowed. The [development reader](../development.rs) requires a 666-byte
notice and at most 102400 bytes including the 64-byte header and all six
members. The fixture calculates this size with its own record without
emitting media.

Require exit 0 and inspect the reported record digest, frame size and
sorted owners. The fixture checks registration, compares state/packages/wc.tsv
byte for byte, verifies the stage and requires exactly the two wc ownership
rows. On failure retain the private root as incomplete and never reuse it.
No real prefix, existing package database or guest is changed.

## Rehearse the complete standalone wc handoff

Run `python3 -B tests/origins_wc_handoff_test.py` for synthetic controls.
For one separately approved offline trial use the [extraction inputs](#extract-standalone-wc-offline),
[generator host](#verify-the-standalone-wc-generators), [guarded SDK and tools lock](#link-standalone-wc-offline)
and [private root rules](#register-standalone-wc-in-a-disposable-root).
Use short, physical paths and an absent destination. Reserve 656 MiB for
generation (128), linking (512) and the remaining inputs and state (16).
The checks measure logical bytes between steps and do not enforce a disk quota.

```sh
python3 -E -B -S tests/origins_wc_handoff.py --approved-handoff-trial \
    "$origins" "$archive" "$sdk" "$lock" "$parent/trial"
```

The command freezes just the pinned inputs. Make loads the reviewed
package.mk.in through mk/pkg.mk with explicit ORIGINS_PACKAGE_DIR and
LOCAL_SOURCE. A 60-second query checks package identity, /usr prefix,
archive, source metadata and phase paths. Trusted Make runs outside the
tool sandbox. Never substitute an unreviewed recipe.

The owner fixture invokes the recipe's configure and build phases.
Only the documented pre-link stop with validated headers and exactly
APPLET(wc) permits continuation. pkg-mgr supplies verified extraction,
a clean second source tree for linking, host ELF checks and private
registration. The draft's generic make package path stays blocked.
Fresh in-process receipt digests connect the stages. They establish
continuity within this trial and confer no independent trust.

Require exit 0 and stdout matching trial/handoff.json. Inspect make.json, make.stdout and make.stderr for the query, status
and observed bindings, including on failure. Check
generation/headers.json, native/link.json and root/state/packages/wc.tsv
against the report and inspect diagnostics. Preserve any partial output
privately. Never resume a failed directory. This rehearsal neither runs
the target nor authorizes a guest, installation or publication.

## Build a private Toybox grep and cut stage

Use a reviewed base/toybox-dev 0.8.14 preview. Default, lean and explicit
`-line-read` keep the upstream source unchanged. Only `+line-read` selects
the pinned read-error patch. Choose this in the preview. Environment
variables cannot enable it. User overlay series remain inspection-only.

Follow the [guarded SDK](BINARY-PACKAGE.md), single-writer, path and external
offline sandbox requirements in the GNU Make section below. Use the three
independent preview, base and selection pins and a separate source.kv pin.
Run from pkg-mgr with a fresh output path under a private 0700 directory
in userland/build. The recipe runs trusted build code. It never evaluates
package templates or fetches inputs.

```sh
python3 -B origins_toybox_build.py \
    --packages "$packages" --preview "$preview" \
    --preview-sha256 "$preview_sha256" --base-sha256 "$base_sha256" \
    --selection-sha256 "$selection_sha256" --record-sha256 "$record_sha256" \
    --archive "$archive" --sdk "$sdk" --tools-lock "$tools_lock" \
    --work "$private_parent/out"
```

The development-grep-cut builder checks the selected applets and the
x86-64 Aether ELF. The private stage holds separate copies of the same
stripped executable at usr/bin/grep and usr/bin/cut (0555), plus
gpl-2.0.txt and license.txt under usr/share/licenses/toybox-dev (0600).
Read stage/receipt.json for the selection, correction, SDK, tool and file
digests. Its fit_sha256 covers the canonical JSON encoding of the fit
receipt. Source authenticity remains deferred. On failure keep diagnostics,
ignore pending files and retry in fresh scratch.

A late read error can leave vanilla cut reporting success on partial
input. A host manifest test published incomplete output in that case.
With the correction selected, cut failed and the caller kept the old
manifest. The development image still requires the correction. Staging
does not register, install or run either command in a guest.

## Build a private GNU Make stage

From pkg-mgr, run `python3 -B origins_make_build.py --help` for the separate
host build command. It repeats inspection for base/make 4.4.1. Supply the
same three independent pins and a separate reviewed SHA-256 for source.kv.
A previous inspection report cannot replace the preview or any pin.

| Selected preview | Bootstrap script | Staged manual |
| --- | --- | --- |
| Default | Upstream | Yes |
| Lean or explicit `-docs` | Upstream | No |
| Lean with `+docs` | Upstream | Yes |
| Default with `+grep-status` | Corrected | Yes |

The two options are independent. Only an explicit grep-status selection
allows a change. The command verifies the selected patch digest and
license label, the upstream script, one exact hunk and the complete result.
It edits the extracted copy without running a patch utility. A grep miss
still creates a needed header. Other grep errors stop that bootstrap
before header generation. User overlay series remain inspection-only.
Package templates are data. The pinned upstream configure and bootstrap
scripts execute as trusted code.

Use the [guarded development SDK and tools](BINARY-PACKAGE.md) on the
reviewed Apple Silicon host. Keep the full musl 1.2.6 provider tree with
the installed SDK. Supply stable physical absolute paths. Use a fresh
mode 0700 parent under this checkout's ignored userland/build directory,
one writer and an absent output directory. Use simple SDK and work paths
with letters, digits, dots, underscores, hyphens and slashes only.
Run the entire command in an external offline sandbox that denies writes
outside the private parent. Bound elapsed time and logs there too. The
command does not establish isolation, enroll signers or fetch inputs.

```sh
python3 -B origins_make_build.py \
    --packages "$packages" --preview "$preview" \
    --preview-sha256 "$preview_sha256" --base-sha256 "$base_sha256" \
    --selection-sha256 "$selection_sha256" --record-sha256 "$record_sha256" \
    --archive "$archive" --sdk "$sdk" --tools-lock "$tools_lock" \
    --work "$private_parent/out"
```

The build uses the existing [development recipe provider](../../sys-init/docs/DEVELOPMENT-IMAGE.md)
and checks the generated fork selection. NLS, Guile, dynamic loading and
dependency tracking stay disabled. Ambient compiler and option variables
do not select features. The command checks the stripped x86-64 ELF within
320 KiB and stages usr/bin/make (0755), usr/share/licenses/make/copying.txt
(0644) and, when selected, usr/share/man/man1/make.1 (0644).

Exit zero reports a completed private stage, help or version. Inspect
`$private_parent/out/stage/receipt.json` for the selection, provider,
generated configuration and payload hashes, sizes and modes. Keep the
receipt separate from the payload under stage/usr. A nonzero exit means
stop. Retain the diagnostics, recheck inputs and retry in fresh scratch.
Never adopt pending output. This command does not register a package,
change a disk or image, or establish guest execution or release approval.

## Install the selected Make stage

From pkg-mgr, keep the build's package tree, preview and three choice
pins. Obtain `receipt_sha256` from a separately retained, reviewed
build result. A hash computed from the offered stage alone cannot
establish which build you approved. Keep the original receipt for later
comparison. The installation command executes no package code.

Use an initialized [private root](PACKAGE-STATE.md) with one writer.
The example creates a fresh root in a caller-owned sandbox directory
outside the build stage. Supply absolute physical paths. Keep the
inputs stable, use a trusted host and confine writes to disposable
scratch. The command does not establish a sandbox.

```sh
set -eu
umask 077
root=$(mktemp -d "$scratch/pkg-root.XXXXXXXX")
make -s -f mk/pkg.mk ROOT="$root" init-root
sh mk/state.sh init "$root"
python3 -B origins_make_install.py \
    --root "$root" --stage "$private_parent/out/stage" \
    --packages "$packages" --preview "$preview" \
    --preview-sha256 "$preview_sha256" --base-sha256 "$base_sha256" \
    --selection-sha256 "$selection_sha256" --receipt-sha256 "$receipt_sha256"
sh bin/pkg-mgr --root "$root" --format tsv list
sh bin/pkg-mgr --root "$root" --format tsv owners
sh bin/pkg-mgr --root "$root" --format tsv files make
sh bin/pkg-mgr --root "$root" --format tsv verify
```

The helper repeats inspection and checks the pinned `make-choice-stage-v1`
receipt (up to 16 KiB) against the selection, source record, checked-out
builder and provider, SDK and tool pins, fixed configure arguments and
expected bootstrap hash. Generated-file hashes are evidence from that
build. The helper does not rerun configure. It reads only the exact
payload layout above and checks regular files, modes, lengths and
digests. The COPYING and manual limits are 35,151 and 65,536 bytes.
Unlisted entries, links, changed inputs, user series and unsupported
receipts fail. A fresh root is required for another Make selection.

The command publishes the files under `stage/make/usr` and verifies
the v2 record at `state/packages/make.tsv`. The advisory `materials_ref`
is `sha256:` followed by the receipt hash. The `command_label` is
`selection-sha256:` followed by the effective selection hash. This
distinguishes builds even when the executables match. No dependency rows
are added for this static development package. General dependency closure
remains unresolved. Registration leaves `state/world` untouched, so a new
root lists Make as a dependency. The receipt itself stays outside the
installed payload. Keep the record digest printed on success.

Use `--help` or `--version` without a root. Exit zero means success.
On failure or interruption inspect both paths and run `verify` before
retrying. An interruption between the stage and record renames can
leave an unregistered stage. Verification alone cannot detect that case.
An interruption after the second rename can leave a complete installation.
Preserve the affected root for diagnosis and use fresh scratch if unsure.
The command refuses to overwrite or adopt either path. This is single-writer
host registration, with no power-loss guarantee, live prefix, service,
guest activation or change to the [pinned disk intake](BINARY-PACKAGE.md).

## Prepare four read-only Make disks

Run `development_choices.py` from pkg-mgr after registering each
selection in a separate private root. Use the same reviewed base and
package tree throughout. Keep upstream defaults for ordinary builds.
This opt-in experiment requires all four inputs to prepare one ISO.

| Input | Profile | Explicit option | Manual |
| --- | --- | --- | --- |
| vanilla | default | none | yes |
| lean | lean | none | no |
| docs | lean | +docs | yes |
| corrected | default | +grep-status | yes |

Supply seven values per row in this order. Use the absolute registration
root, original absolute stage, absolute preview, then the independent
SHA-256 pins for preview, effective selection, build receipt and installed
v2 record. Keep those inputs stable and private. Use a fresh output name
under a private directory outside all inputs. The example uses shell
variables named after the four rows.

```sh
python3 -B development_choices.py --packages "$packages" \
  --base-sha256 "$base_sha256" --output "$media" \
  --vanilla "$v_root" "$v_stage" "$v_preview" "$v_preview_sha" \
    "$v_selection_sha" "$v_receipt_sha" "$v_record_sha" \
  --lean "$l_root" "$l_stage" "$l_preview" "$l_preview_sha" \
    "$l_selection_sha" "$l_receipt_sha" "$l_record_sha" \
  --docs "$d_root" "$d_stage" "$d_preview" "$d_preview_sha" \
    "$d_selection_sha" "$d_receipt_sha" "$d_record_sha" \
  --corrected "$c_root" "$c_stage" "$c_preview" "$c_preview_sha" \
    "$c_selection_sha" "$c_receipt_sha" "$c_record_sha"
```

The packer repeats the build and receipt checks without executing Make.
It verifies each registered file and mode against the selected stage.
Success writes four mode 0400 files named after the rows with a `.raw`
suffix and a separate `pins.bin`. Check the exit status. Reject the
whole output on interruption or failure and use fresh scratch next time.
Use `--help` or `--version` without inputs.

Review each [frame and stored object](DEVELOPMENT-CAPACITY.md#four-make-selections)
against the independent registrations. Verify both hashes per row and
retain the approved table digest outside the media directory. The printed
digest alone cannot authorize an input. Rebuilding in a different path
can change a receipt even when all executable bytes match. Use fresh pins
and a fresh [development image](../../sys-init/docs/DEVELOPMENT-IMAGE.md#four-configurable-make-packages)
for changed selections. Keep the stages, receipts and original GPL sources
for inspection. This test makes no distribution or signer trust decision.
