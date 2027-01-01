# Native package hash provider fit

Issue [17](https://github.com/gonz0w/Aether/issues/17#issuecomment-7102531685)
selects the first leaf of unchanged `pkg-mgr/mk/verify-metadata.sh`:
`hash-file /pkg/input`. This experiment measures standalone `dirname` and
`sha256sum` from the existing pinned Toybox 0.8.14 source against the guarded
native musl 1.2.6 SDK. These are the default standalone selections. The
optional state-query fit profile measures the package query tool set below.

Before implementation, the expected consumed behavior is `dirname PATH` producing
its parent directory plus newline, and `sha256sum /pkg/input` producing the
64 lowercase hexadecimal digest followed by Toybox's normal filename record.
The unchanged consumer extracts the initial digest. Missing/unreadable input and
output errors must fail truthfully. Target linking, source review and any host
semantic controls will be reported separately from native execution.

Use the existing source route in `sys-init/docs/R1-ZSH-SOURCE.md` to rebuild one
SDK, then generate the two closed standalone configurations and link their actual
target objects. Preserve the upstream algorithm and native syscall transport.
Record source/tool/ELF identities, unresolved symbols, actual parser geometry and
available stack analysis. An unresolved or unsupported runtime dependency is a
result to report, not a reason to add successful stubs.

Forbidden outcomes: guest execution, kernel/Owner/ABI changes, increased caps,
Linux runtime substitution, arbitrary utility expansion, fake syscall providers,
full native package import claims or silently ignored build failures. Generated
source, SDK and objects stay under `userland/build/package-hash-provider` and are
owned temporary outputs. Retain compact commands, hashes and failure summaries;
remove owned generated outputs after the lead has reviewed the measurements.

Run from the repository root after the documented native SDK source build:

```sh
python3 -B userland/experiments/package-hash-fit/build.py \
  --sdk userland/build/package-hash-provider/sdk \
  --archive .deps/source-inputs/toybox-0.8.14.tar.gz \
  --tools-lock .deps/source-tools.json \
  --work userland/build/package-hash-provider/final
```

The archive is the existing Toybox source lock's HTTPS input with SHA-256
`827e4cdfd69f5da973e00e2a59b30b3c9857fb7fae74c362fd0b4f96be7929b0`.
It may be acquired from `https://landley.net/toybox/downloads/toybox-0.8.14.tar.gz`.
The script verifies the archive, supplied tool lock, existing generator sed pin,
and fresh SDK receipt before consumption. It calls the unchanged
`filesystem-service/r1-zsh-source.py` helper builder for the exact package
provider set, then replaces only the application objects at link time.
The measured baseline reproduces the existing 42,904-byte bytecount helper.

Toybox uses the native SDK's `x86_64-linux-musl` compiler/source convention with
only the guarded Aether libc and current helper providers at link time. This
selects the musl header definitions needed by unchanged upstream Toybox. It does
not supply a Linux runtime. The script rejects linked `syscall` instructions.
Provider compilation keeps the existing helper flags; Toybox objects use `-Oz`,
function/data sections and the upstream unsigned-char/no-strict-aliasing settings.
Only one effective standalone applet may remain after preprocessing.

The actual kernel `native_elf.parseApplication`, `native_launch.layout` and
`native_launch.backingPages` inspect both normal and stripped ELFs. Their generic
application geometry acceptance does not approve FILE intake or execution.
Stripping must preserve program headers and TLS bytes. The only allowed loaded
byte differences are ELF section metadata fields in the ELF header, which the
receipt reports explicitly. Local stack frames are filtered to functions that
remain in the linked ELF; they do not prove a complete libc call graph, peak
stack usage, allocator demand or workload fit.

Measured results and the unrun runtime checks are in [receipt.json](receipt.json).
The owning GitHub issue remains the live work record.

The measured candidates are **not selected-ready**:

| Candidate | Linked ELF bytes | Stripped bytes | Kernel backing pages |
| --- | ---: | ---: | ---: |
| dirname | 103144 | 78584 | 42 |
| sha256sum (read-error patch) | 119288 | 92408 | 46 |

Both pass the actual generic application parser/layout checks; both exceed the
current 49152-byte executable FILE intake. Each page count includes the existing
65536-byte loader stack. The largest measured linked C source local frame is
600 bytes for dirname's provider startup and 760 bytes for sha256sum's generic
hash transform. These are local frames, not maximum call-chain or heap usage.

Current helper semantics independently deny the required runtime: pathname open
rejects `/pkg/input`, the stdout FILE policy accepts only the prior `6\n` bytecount
result, and the current executable selection is `/pkg/bytecount`. A future
Owner-managed pipe/descendant/FILE design remains separate work.

Source review also found a correctness blocker in pinned Toybox's builtin hash
path before the local correction: `lib/hash.c` lines359–360 use `i = read(...)` followed by `if (i<1) break`.
A negative read therefore enters digest finalization, and `do_hash` in
`toys/lsb/md5sum.c` prints the digest without an error check. Failed opens and
stdout flush failures do have failure paths. The actual-function witness and scoped correction below address this source
defect. Current native pathname/pipe/intake acceptance remains open. The initial
fit performed no host or guest applet execution.

## Standalone wc for the development image

For [#222](https://github.com/gonz0w/Aether/issues/222), run the following
from the system root after the guarded SDK step in
[the source guide](../../../sys-init/docs/R1-ZSH-SOURCE.md).
Use a fresh output path under userland/build.

```sh
python3 -B userland/experiments/package-hash-fit/build.py \
  --profile development-wc --sdk "$work/sdk" --tools-lock "$work/tools.json" \
  --archive "$sources/toybox-0.8.14.tar.gz" --work "$work/wc-fit"
```

The target uses the development providers and the pinned standalone
configuration. It requires exactly APPLET(wc), leaves the upstream sources
unchanged and checks the original and stripped images with the kernel
loader. Inspect `wc/wc.stripped.elf`, `wc/package.tsv` and `receipt.json` in the
fit directory. The receipt's `wc_package.envelope_bytes` includes the header,
the pinned Toybox license and all package metadata. The local comparison
against the fit catches mismatched inputs. Source authenticity remains open
under UL-016.
No guest or installation is performed by this command.

## Development grep and cut

[Issue 250](https://github.com/gonz0w/Aether/issues/250) measures a fixed
development pair with the same providers as wc. This is an offline target
build experiment. It creates no guest bundle or installer input. From the
repository root use a fresh, private work directory and the same guarded
SDK, tool lock and source directory as the wc command above.

```sh
d=userland/experiments/package-hash-fit
python3 -B "$d/check-grep-cut.py" -v
python3 -B "$d/build.py" --profile development-grep-cut \
  --sdk "$work/sdk" --tools-lock "$work/tools.json" \
  --archive "$sources/toybox-0.8.14.tar.gz" --work "$work/pair"
python3 -B "$d/check-grep-cut-host.py" --fit "$work/pair"
```

The last command compiles and executes a macOS reference using the local
fit's trusted tool paths and source tree. Use only a fresh fit you just
produced. Do not supply another party's output. It deliberately exits
nonzero while late read errors can pass as successful queries. Inspect
host-reference/results.json separately from the target receipt.json.
Keep compact measurements and failures before cleaning the owned run.

The [miniconfig](miniconfig-grep-cut) enables the dispatcher, grep, cut
and uncompressed help. Explicit =n disables both hidden aliases. Require
the exact enabled settings and UID defaults, then check the preprocessed
table in order (toybox, cut, grep). No hash or numeric-id patch applies.
As in the other fits, source approval remains pending under
[issue 28](https://github.com/gonz0w/Aether/issues/28).

On 2026-12-13 the 209,784-byte ELF and 176,896-byte stripped ELF passed
the kernel parser and layout checks with four segments and 67 backing
pages including the 64 KiB stack. There were no unresolved symbols or
syscall instructions. This does not prove runtime resource fit. Two
stripped regular copies need 353,792 bytes before any metadata or notices.
Even one is larger than the current combined 148 KiB development intake.
The standalone wc control measured 97,472 bytes stripped and 100,178
bytes framed. Existing caps and admitted commands remain unchanged.

The reference checks argv[0] dispatch, header conditions and tab-separated
paths with spaces. Match, no-match, both missing files and complete
projection behaved as expected. The original [host fault control](line-fault.c)
returns -1 with errno EIO on the second getdelim call. It tests the
return and errno path only. It does not set the stream error indicator
or emulate the native filesystem. Grep diagnosed EIO but returned 0 or 1
instead of 2. Cut emitted just the first path and returned 0. Do not use
these results to generate headers or publish a manifest. Require truthful
status and caller rejection of partial results, native denial and output
failure tests, reviewed package layout and command grants before use.

### Opt-in line-read comparison

For [#250](https://github.com/gonz0w/Aether/issues/250), keep the preceding
vanilla fit. For a second fresh fit use the same inputs with a distinct
work directory and add `--line-read-patch "$candidate"` to the builder.
This requires a separately supplied, reviewed test input with SHA-256
`15a45881354a030f3a9b5b7fe9c28f5a6a54ce20453cc9b51e0bdc2971db2462`.
For [#253](https://github.com/gonz0w/Aether/issues/253) the development
image selects [this correction](line-read.patch). Only the pair accepts it. Before generators
run, check the tool, exact patch and both source hashes, apply with zero
fuzz and check both results. Record the patch separately from the source
archive. Regenerate globals and run the same host checks on each fit.
Neither profile enables an exception by default.

| Same guarded SDK | ELF | Stripped | Backing pages |
| --- | ---: | ---: | ---: |
| Vanilla pair | 209,784 | 176,896 | 67 |
| Comparison pair | 210,152 | 177,152 | 67 |
| Standalone wc | 124,232 | 97,472 | 47 |

Only the generated config timestamp differed. The effective settings,
dispatch and four segments agreed.
The vanilla target hashes repeated. The wc binary repeated and its
envelope remained 100,178 bytes. The record digest changed because
it includes the builder hash. Never reuse a prior distribution pin.

The current host check adds a second fault that puts a write-only pipe
under an unbuffered stream and requires libc to report a stream error.
It also checks empty and unterminated files, multiple operands, quiet
match and broken output pipes. Both references terminated on SIGPIPE.
In both read modes the patched grep returned 2 after a match, after a
miss and across operands. Cut returned 1. The actual
[manifest helper](../../../pkg-mgr/mk/phase.sh) published both paths on
success. With either error it preserved the previous manifest only with
the correction. Vanilla published a truncated file and failed twelve
command and caller expectations across both modes.

The shell model records the original header conditional separately.
It still reaches generation on a grep error even with the correction.
Only a decision that accepts 0 and 1 and propagates other statuses
stopped safely with the corrected tool. No Make bootstrap, native FILE
behavior, other do_lines users or general error handling is qualified.

### Development package

The [development build](../../../sys-init/docs/DEVELOPMENT-IMAGE.md)
uses the approved correction explicitly. The default fit stays vanilla.
The correction is original BSD-2-Clause work against the pinned 0BSD
Toybox sources. Keep upstream notices and the separate kconfig terms.
Retire the patch when an approved vanilla source passes both read-error
controls. The new package has two logical mode 0555 files backed by one
ELF. The third frame holds that ELF, the concatenated 666-byte license
and 17,986-byte GPL text, descriptor, record, target bindings and modes.
The immutable reference covers the complete ordered frames. Metadata
cannot grant execution. Only the matched Owner selects the two paths,
checks argv and stdin and compares installed bytes before execution.

### Development capacity proposal

The following estimates describe the earlier #250 decision input.
The #253 development-only limits and serial procedure are documented
in the image guide above.

Keep the [two existing records](../../../pkg-mgr/development_bundle.py)
and their order. A single new package would store one immutable stripped
ELF and both notices. Bind two exact command names to this object, with
the Owner choosing argv[0] and validating arguments and input for each.
No exposed dispatcher, links, arbitrary selectors or shared trust between
packages. Install, verify, recover and remove the pair as one unit.
Version the layout separately. The current six-member parser, two
installed selectors and boolean command choice cannot represent it.

A planning allowance of 4,096 bytes for all framing, records and command
bindings is larger than wc's measured 2,040 bytes excluding notice and
ELF. Reserve 18,652 bytes for notices. The corrected shared case then
needs 199,900 bytes, against 377,052 for two copies with the same allowance.
These are estimates, not serialized records. At proposed ceilings of
196 KiB for the third record, 344 KiB combined and a single 176 KiB
execution buffer, the Owner model is 33 code + 4 stack + 9 fixed +
86 reference + 44 buffer = 176 of 208 pages. The app's 67 pages are
separate. See [import roles](../../../kernel/arch/x86_64/native_import_roles.zig)
and [mapping](../../../kernel/arch/x86_64/native_c.zig). Recheck actual
code size, guards, pool, transfer and deadline limits before admission.

The current 148 KiB pair and even the [outer 72-page limit](../../../kernel/native_fs_package_import.zig)
fail. A future development-only change would need matched composition,
kernel, Owner, filesystem and shell checks. Do not relax other profiles.
With 4 KiB writes plus create and rename, the third install alone costs
up to 51 mutations. Separate it from initial imports on a later clean
boot under the [80-attempt budget](../filesystem-service/DEVELOPMENT-ENGINE.md).
Preflight the remaining ledger and preserve interrupted candidates for
explicit recovery. No additional capacity, grants or installation
behavior was active at the comparison checkpoint. Require exact serialization, malformed and stale
input tests, full caller checks, first and cold boots before use.

## Scoped hash read-error correction

Before changing upstream source, reproduce the negative-read case with the actual
pinned `hash.c`, `xwrap.c` and standalone SHA applet. The host harness replaces
only `read` calls in `hash.c` and `xwrap.c` with a controlled read-fault provider;
positive reads use the real host file. It retains upstream `xread`, diagnostics,
`xexit` and digest formatting. No hash algorithm or native syscall is mirrored.

The reproduction command is:

```sh
python3 -B userland/experiments/package-hash-fit/check-read-error.py \
  --archive .deps/source-inputs/toybox-0.8.14.tar.gz \
  --generated userland/build/package-hash-provider/final/sha256sum/toybox-0.8.14/generated \
  --tools-lock .deps/source-tools.json \
  --work userland/build/package-hash-provider/read-error-pristine --pristine-only
```

Expected controls: `abcdef` and true EOF retain correct digest/status; pristine
initial EIO and partial data followed by EIO incorrectly complete a digest with
status0. After the single selected builtin read-to-`xread` patch, both faults
must exit nonzero without a completed digest. A scoped fresh SHA target link,
actual parser and stripped-byte comparison must follow. Reuse the existing SDK.

Forbidden outcomes include changing the SHA algorithm, applying the patch to
other applets or the disabled LIBCRYPTO branch, changing archive pins, fabricating
native providers, adding an error framework, broad utility/host-port work, guest
execution or treating the host fault double as native POSIX evidence.

The pristine reproduction passed before the patch was authored: initial EIO
returned status0 with the empty-file digest; three real bytes (`abc`) followed
by EIO returned status0 with the digest for that truncated input. The local
[patch](sha256-read-error.patch) changes only the builtin loop's `read` call to
upstream `xread`. The builder checks archive, before-source, patch and after-source
hashes, applies it only for the selected SHA source tree, and rejects LIBCRYPTO.
The original archive, dirname and other experiments remain unchanged.

The final focused commands are:

```sh
python3 -B userland/experiments/package-hash-fit/check-read-error.py \
  --archive .deps/source-inputs/toybox-0.8.14.tar.gz \
  --generated userland/build/package-hash-provider/final/sha256sum/toybox-0.8.14/generated \
  --tools-lock .deps/source-tools.json \
  --work userland/build/package-hash-provider/read-error-checked

python3 -B userland/experiments/package-hash-fit/build.py \
  --sdk userland/build/package-hash-provider/sdk \
  --archive .deps/source-inputs/toybox-0.8.14.tar.gz \
  --tools-lock .deps/source-tools.json \
  --work userland/build/package-hash-provider/sha-patched --applet sha256sum
```

All eight final host cases pass. Both variants preserve exact `abcdef` and
empty-file digests with status0. Both patched error cases return status1 with
empty stdout and `sha256sum: xread: Input/output error` on stderr. The check
compiles the actual standalone applet, hash, xread and diagnostic/finalization
sources; only the host read-fault provider is substituted. This establishes
source error-path behavior, not native transport/diagnostic acceptance.

The affected SHA target was rebuilt against the same SDK and unchanged helper
providers. Normal and stripped candidates pass the actual kernel parser and
layout checks, without undefined symbols or `syscall` instructions. The stripped
SHA grows32 bytes and one backing page at a segment boundary. No cap was raised.
The earlier dirname measurements are retained without repeating that build.

## Package state query tool fit

The `state-query-fit` profile measures one Toybox multicall for the
`state.sh list` and `state.sh files` consumers. It selects exactly cat,
dirname, find, id, ls, mktemp, rm, sha256sum and sort beside the multicall
dispatcher. The existing builtin SHA read-error correction applies. The
producer checks the effective applet table, ELF shape, production loader
geometry, unresolved symbols, instruction set and stripped load equivalence.

Run from the system repository root with the existing guarded Aether SDK,
pinned offline Toybox archive and current tool lock.

```sh
python3 -B userland/experiments/package-hash-fit/build.py \
  --profile state-query-fit --sdk "$sdk" --archive "$toybox_archive" \
  --tools-lock "$tools" --work "$work"
```

The work directory must be fresh and under `userland/build`. This profile
always measures the full fixed command set. Its output is
`state-query/state-query.stripped.elf` and `receipt.json`. It uses the
current hash-tool startup, stdio, identity and file adapters for the target
link. The measured candidate with the numeric uid correction is 208,088 bytes
and 74 backing pages.

Native execution of these package queries needs the selected Owner command
and argument integration, real directory traversal, private scratch creation
and removal, and matching file metadata. The selected
numeric `id -u` correction prints the actual effective uid through Toybox's
normal output/exit path. It applies only to that form with no user operand.
Other identity forms retain their account lookup behavior. The directory
and scratch operations need the matching Aether providers. The fit
receipt establishes executable size and static loader acceptance. Heap peaks,
complete stack use, actual command behavior and cleanup require the matched
native workload.


### Numeric uid control

Only `state-query-fit` applies `id-numeric-uid.patch` to the pinned id
source. The producer checks the before, patch and after hashes. Numeric uid
queries use the actual effective identity returned by the current native
adapter. Real-id, named-id and explicit-user options keep their original
source path.

Use the final target build's generated configuration for the actual-source
host control.

```sh
python3 -B userland/experiments/package-hash-fit/check-numeric-id.py \
  --archive "$toybox_archive" --generated "$work/state-query/toybox-0.8.14/generated" \
  --tools-lock "$tools" --work "$control_work"
```

The control compiles the real Toybox dispatcher, option parser, id source,
output/exit helpers and support library for the development host. Controlled
leaf functions return real uid 1000, effective uid 2000 and either absent,
failed or present account lookups. Pristine numeric `id -u` fails when its
lookup is unavailable. The selected correction prints `2000` followed by LF
and returns zero without a lookup in all three modes. The neighboring
`-ru`, `-un` and explicit-user forms preserve their bytes, statuses and
lookup requests. These host doubles establish the source correction's
behavior. Actual native startup, identity and command cleanup remain part
of the assembled query trial.

### Matched query bindings

The state-query profile links the same fixed multicall and source corrections
with the query FILE, directory and scratch adapters. Select it with
--profile state-query. The state-query-fit profile retains the earlier sizing
bindings. The matched candidate measured 211,520 stripped bytes and 75 application
backing pages. Its complete script behavior is qualified by the combined cold
query trial.

Run query-file-controls.py from the filesystem-service directory through Python,
supplying --tools-lock and a fresh --evidence directory. It exercises the actual
FILE framing, local descriptor installation, writable file dispatch and
F_GETFL/F_SETFL source paths with controlled host observations.

## Restricted rescue tools

For [#479](https://github.com/gonz0w/Aether/issues/479), select the fixed
rescue applets in the existing development pair slot. After the ordinary
SDK and tool setup, use a fresh private work directory.

```sh
python3 -B userland/experiments/package-hash-fit/build.py \
  --sdk "$SDK" --archive "$TOYBOX_ARCHIVE" --tools-lock "$TOOLS_LOCK" \
  --work "$WORK" --profile development-grep-cut --rescue-tools
python3 -B userland/experiments/package-hash-fit/check-rescue-tools.py
```

The source selection has 16 names. The generated table also contains the
internal Toybox dispatcher and colon alias. The native helper entry
accepts only the exact bare names in rescue-names.h. Paths, dispatcher
invocation, colon, double bracket and unselected applets exit 126 before
startup. Authenticated process startup, role checks and readiness retain
the helper contract. The receipt marks rescue_tools explicitly, while the
candidate remains grep-cut/grep-cut.stripped.elf for the existing image slot.
The builder rejects an executable larger than 176 KiB and rejects Linux
syscall instructions or unresolved symbols. The same slot cannot provide
both rescue tools and the ordinary grep/cut pair at once.

Compile rescue-entry-tests.c against the host C runtime to exercise the
actual helper entry with controlled startup and exit leaves. These checks
cover name admission and denied startup. Target linking and host controls
do not establish native command semantics, persistent file access or
package ownership. The enclosing diskless image must separately validate
the immutable executable, child streams and retirement.

## Fixed GNU tr rescue module

For [#490](https://github.com/gonz0w/Aether/issues/490), link the reviewed
GNU coreutils 9.12 tr objects against the real rescue providers. The
private DIST cross-build reference must contain the pinned original
archive, sizes.json, tr.o, libver.a and libcoreutils.a. Their hashes are
fixed in build-rescue-tr.py. Those objects were built from the reviewed
source with the Aether musl SDK. GNU source retains its own GPL terms.
The resulting module uses the actual process entry, native streams,
stdio and memory adapters. The sizing adapter is excluded.

```sh
python3 -B userland/experiments/package-hash-fit/build-rescue-tr.py \
  --reference "$COREUTILS_REFERENCE" --sdk "$SDK" \
  --tools-lock "$TOOLS_LOCK" --work "$WORK"
python3 -B userland/experiments/filesystem-service/r1-zsh-source.py \
  --sdk "$SDK" --sources "$SOURCES" --tools-lock "$TOOLS_LOCK" \
  --out-dir "$SHELL_WORK" --rescue-tr
```

Both outputs require fresh private directories under userland/build.
Inspect receipt.json and the command logs before using tr.stripped.elf.
The builder rejects changed reference objects, source archive, SDK or
tools, unresolved symbols, Linux syscall instructions and an executable
above 176 KiB. The actual application loader checks its layout and backing.
Use the surrounding 600-second build limit and retain compact results
through integration review.

AEFD_RESCUE_TR selects a helper entry that accepts exactly bare tr, -d
and [:space:] as its three arguments with an empty environment. Other
arguments exit 126 before startup. rescue-tr-entry-tests.c exercises the
actual entry with controlled process and exit leaves. The --rescue-tr
shell selection also enables the existing Toybox shell routing, with the
separate GNU tr path selected by AEFD_RESCUE_TR. Native module identity,
argument authorization, stream behavior and retirement need their own
integration checks. A successful target link establishes no guest result.

## Immutable rescue set links

For [#496](https://github.com/gonz0w/Aether/issues/496), build the fourteen
additional command modules from the six reviewed DIST cross references.
The fixed rescue-set-inputs.json records archive, object, library and
cross-layout identities. Reuse the qualified standalone tr ELF unchanged.
Original provider licenses remain attached to their source distributions.

```sh
python3 -B userland/experiments/package-hash-fit/build-rescue-set.py \
  --references "$DIST_REFERENCES" --tr "$QUALIFIED_TR" --sdk "$SDK" \
  --tools-lock "$TOOLS_LOCK" --work "$WORK"
python3 -B userland/experiments/filesystem-service/r1-zsh-source.py \
  --sdk "$SDK" --sources "$SOURCES" --tools-lock "$TOOLS_LOCK" \
  --out-dir "$SHELL_WORK" --rescue-set
```

Use a fresh private userland/build directory and the existing stable SDK.
Allow 2 GiB and 600 seconds for this link build. Each bounded command keeps
its diagnostic log. Inspect receipt.json for all fifteen candidates and
the individual name.stripped.elf outputs. Every new link uses the actual
Aether process, stream, stdio and memory providers. The helper entry is
compiled separately for each name and rejects arguments for other tools,
extra arguments and any environment. It runs registered finalizers on a
normal return. The shared rescue-set.h owns the fixed argument forms.
rescue-set-entry-tests.c exercises each helper with controlled process
leaves, including canonical invocations for every other selected name.

The builder checks the actual application parser, layout and backing-page
calculation, undefined symbols and absence of Linux syscall instructions.
The largest current result, find, needs 129 backing pages including its
stack. The selected application slot has 640 pages. Target linking and
host controls do not establish guest command behavior or filesystem
availability.

For [#498](https://github.com/gonz0w/Aether/issues/498), the helper
providers use the rescue set selection during compilation. The shell
keeps its exclusive mode grant. A valid child terminal without that
grant reports EACCES on a mode query. GNU ls uses statx, so the helper
routes its path lookup through Aether fstatat and propagates the
diskless refusal. It cannot return extended metadata on success.
The diskless Owner accepts restoring the current directory to exactly
`/` without changing state. Other directory changes remain denied.
