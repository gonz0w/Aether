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
