# Closed hash leaf consumer

After a cold boot, source-built Zsh ran the unchanged
`sh mk/verify-metadata.sh hash-file /pkg/input` command. Both persisted tools
ran, the script produced the exact digest and all four descendants were
reaped. [Native trial and reproduction](../../../sys-init/docs/HASH-LEAF-TRIAL.md).

Before implementation, the selected outcome was four live app slots1–4, exact
native parent/generation checks, the existing two256-byte pipes and four peers,
readonly fixed namespace, real persisted byte/metadata checks, and fresh one-use
executable snapshots. Forbidden outcomes are ambient filesystem access, a tool
retaining Shell copy/exec/factory rights, fabricated status/metadata, successful
partial hash reads, snapshot reuse, ignored unknown effects, extra quotas, or
native qualification inferred from host checks. Kernel geometry and launch
contract remain in `docs/native-fs-package-hash-v1.json`; engine policy owns the
actual protected ACL and persisted object identity checks.

## Producer commands

From the repository root, using the existing freshly built guarded SDK and
hash-pinned offline sources/tools:

```sh
python3 userland/experiments/filesystem-service/r1-zsh-source.py \
  --hash-leaf-only --sdk userland/build/hash-leaf/sdk \
  --sources .deps/source-inputs --tools-lock .deps/source-tools.json \
  --out-dir userland/build/hash-leaf/shell
```

This yields `hash-zsh.elf` and `apps.json`. The existing static Zsh modules remain;
the hash entry calls the real `main` with the admitted four arguments. It does not
force interactive/login mode, inject startup commands or set TERMINFO. The held
stdin null binding makes `isatty(0)` false. Source Zsh's `sh` emulation therefore
skips interactive/login startup files; actual credentials1000 prevent privileged
startup. Linking the existing tinfo module closure is not a terminfo-file grant.

The tool producer calls
`build_hash_providers(label, musl, work, sdk_lib, sdk_inc, tool=True)`.
Its return value contains `objects` as the complete ordered `Path` list, including
one real staged `_Fork.o`, and `wraps` as complete `--wrap=name` linker arguments.
The caller must use that list rather than globbing the directory. No bytecount
stdio rebinding or application payload is included. Source changes invalidate
matching tool/provider fit evidence; SDK rebuilding is unnecessary unless its own
inputs change.

## Runtime consumer interfaces

`hash-readonly.rs` is the closed `filesystem_readonly` crate. Its `Binding` keeps
`process_generation` (native handle codec) separate from `map_generation` (FILE
channel epoch). Slots2–4 can each be native generation1 while their map epochs
differ. A contradictory handle/generation is rejected before state access.

`Files::connect_in_place` initializes the final fixed storage without constructing
a large `Self` on the12KiB stack. `seed(workspace)` performs the exact admitted
creation/write order and returns the expected mutation count
`19 + ceil(dirname_bytes/4096) + ceil(sha256sum_bytes/4096)`, including the engine's
first `/pkg` creation. It admits no application. `cold(workspace)` retains the
actual references, checks every node's metadata, each physical directory path,
all payload bytes and EOF, and only then enables `admit_root`.

`admit_root`, `inherit` and `settle` manage four FILE views. Fork aliases share
actual description offsets and inherit the held CWD. The validated script is
served from immutable boot reference bytes with those offsets; input reads still
perform real engine RPCs. A description's final close consumes its local lease;
the six nonpermanent backend reference closes happen once in `shutdown`, followed
by disconnect/export verification and both transport closes. Runtime must fund
all seven namespace shutdown requests before ordinary operations.

For an authenticated FILE request, `body_length(binding, raw64)` returns the
padded incoming pathname body length. Read exactly that body into the separate
4KiB workspace, with zero padding checked by the dispatcher. `prepare` returns
one64-byte reply header and the exact workspace body length. Send the header and
padded body completely before `delivered` increments that view's sequence. No
unknown or partially delivered operation may be replayed.

Before executable effects, call `validate_exec(binding, path, args272)`. It checks
exact canonical tool path, two arguments, four canonical environment fields,
zero padding and PWD equal to the authoritative held CWD. Then
`snapshot_tool(binding, path, snapshot98304, workspace, namespace_remaining)`
performs fresh lookup/stat/metadata/full persisted comparison/EOF/restat/close.
It refuses insufficient complete-operation plus shutdown credits before RPCs.
A successful call creates one ticket. `exec_refused` cancels it after an actual
known refusal; `exec_committed` consumes it, applies FILE CLOEXEC, removes
non-input selectors, starts the new FILE map epoch and retires Shell file rights.
The dispatcher must clear all98304 snapshot bytes after every result, including
actual kernel rejection or unknown result. No retry is implied by these APIs.

The app's `stat` view uses namespace device1 and stable local inode1–8 associated
with retained validated Root/Pkg/Mk/Bin/Script/Dirname/Sha256/Input. They are not raw
ZFS object IDs and confer no rights. `.` and `..` aliases resolve to the same
inode; directories and files remain distinct. The engine must reject duplicate
actual backend identities before the Owner publishes these separate inode labels.
All size/type/mode/UID/GID/link/timestamp fields come from consumed actual metadata.
Null, serial and pipe local devices have distinct device identities.

The hash source port routes the two synchronous substitution waits through an
internal waiter using the caller's exact positive fork PID and existing
`cmdoutpid`/`cmdoutval` context. The matching `wait_for_processes` receipt clears
that PID and stores the collected status, including collection before the wait.
A different outstanding PID sets the existing error flag. Signal blocking,
suspension and trap queueing follow the upstream wait body. The public wait entry
continues to use the upstream PID probe.

Only this hash shell selects upstream `USE_LSEEK` for script input. Its named
script uses Zsh's existing 8 KiB SHIN buffer; the existing C adapter caps each
requested read to 4 KiB. The bytes still come through the Owner's held script
description and shared offset. No additional buffer, read authority or operation
budget is added. Other shell profiles retain their original configure value.
The closed hash profile has null stdin; upstream's nonseekable-stdin fallback
and seekable-stdin rewind remain source behavior rather than an interactive
stdin qualification.

The hash-only command port keeps `hashcmd`, `findcmd` and `execute_path`
pathname scratch in the existing process-local allocator. Each invocation owns
its scratch. Lookup wrappers release it after the original routine has copied
the result or selected the caller's argument, preserving errno across allocation
and cleanup. Execution releases scratch on explicit failure exits; a successful
exec replaces the old address space. The default-path and cached-name buffers
share storage only in their mutually exclusive branches. `MAXCMDLEN`, actual
array `sizeof` bounds, pathname checks and search order remain unchanged. Other
profiles do not apply this patch. Actual hash frame records include both lookup
wrappers and their scratch-borrowing helpers.

`hash_process.rs::Tree` tracks exact direct parents and native generations.
Stage before effects, `copied` only after exact native copy, `ready` only after
child context readiness and delivered parent receipt. `exec_begin` requires a
ready descendant Shell with no outstanding children. Known refusals need exact
cancel/rollback; unknowns poison. Actual normal terminal observation precedes
Streams/Files/Endpoints/NativeReclaim settlement. Only the direct parent can wait,
and a slot remains reserved until the fully delivered wait receipt and `reaped`.
Cumulative admitted/reclaimed counts are observations, not a hardcoded peak count.

`hash_frames.rs` serializes336-byte `AEFDB010` snapshots and validates368-byte
fork /672-byte exec requests against authenticated identities, roles and parents.
Receipts preserve the existing32-byte C codec: magic@0, sequence@8, signed result
@16, zero@24. Use its `encode`, `snapshot`, `request`, `receipt` and
`decode_receipt`; the generic legacy startup encoder selects old protocols.

`fork_streams::State` under `native_package_hash` accepts actual parent callers
for `stage_from` and grants pipe factory82 to ready Shell peers. After actual
C004 commit call `commit_exec`, then `retire_factory`. Terminal cleanup retains
the peer reservation until `release_reclaimed(pid)`. Default selections retain
old root-only factory and terminal predicates. CLOEXEC source retirement preserves
other live aliases and parent holders.

## Closed exec environment

The C encoder scans at most eight bounded unique entries. It forwards only
PATH=/pkg/bin, LC_ALL=C, HOME=/pkg and the checked PWD. It may discard source Zsh's
LOGNAME (bounded printable label), SHLVL (nonempty decimal), OLDPWD (one held
closed path) and `_` (the selected actual tool pathname). Unknown names, duplicates,
overlong strings, invalid shapes and extra entries fail before effects. The
Owner independently checks PWD against its held CWD. This does not synthesize a
username, passwd entry or additional environmental authority.

The hash profile routes both libc `open` and `open64` through its existing
Zsh/hash path binding. This includes Zsh's script `O_RDONLY | O_NOCTTY` open;
write flags and paths outside the admitted read-only view remain denied.

## Focused controls

```sh
python3 userland/experiments/filesystem-service/hash-leaf-controls.py \
  --rustc /path/to/pinned/rustc --tools-lock .deps/source-tools.json \
  --evidence userland/build/hash-leaf/consumer-evidence
```

This builds actual consumer functions for the development host with controlled
AF09/native observations. It checks nested depth/parent/wait/role/cleanup,
contradictory process/map generations, wire receipts, nested pipe creation,
backpressure/EOF/CLOEXEC, terminal lease preservation, fixed paths and inode
aliases, corrupted data/extra EOF/read EIO/mode rejection before root admission,
shared script offsets, real input RPC selection, exec credit refusal before RPC,
Tool file denials, environment normalization and local null operations. The
open/open64 group exercises actual bound script opens, descriptor duplication,
CLOEXEC, reads/EOF/close and refusal propagation, with controlled native transport
and the production Rust path resolver. Its exported `dup2` control creates a pipe,
replaces stdout in the hash shell, closes the original writer and writes through
stdout before checking final endpoint closure. Hash-tool and generic selectors
check the existing unsupported result and unchanged descriptor map. Host mode_t differs from target musl:
create-flag denial calls the actual hash opener directly; target syntax checks
cover the unchanged variadic binding with the real target type.

The pipe-read controls send the actual C encoder's frames through the unchanged
Rust `State` and `SessionPipe` receiver. They cover both pipe selectors, masked
and unmasked SIGINT, short data, EOF, fragmented transport and rejection of
nonzero reserved payload. Each receiver call owns fresh fixture state. Terminal
reads retain their mask-derived signal flag, and the legacy sender behavior is
checked separately.

The pipe-create receipt control exercises the actual C adapter with complete
controlled Owner replies. The hash receiver accepts only a strictly newer
generation1–9 for the named pipe while holding neither endpoint; other admitted
participants may have used intervening generations. Exact references, selectors,
capacity and bounds remain required. Replays, backward/out-of-range generations,
held endpoints, malformed or incomplete replies retire the receiver. The legacy
profile retains its next-generation-only check, and no factory remains an
unsupported operation without transport effects.

The substitution-wait control reads the pinned Zsh archive from
`.deps/source-inputs`. It runs the derived wait function and the unchanged
receipt-matching branch with directed host observations for early and delayed
status0/1, spurious wakes, wrong-child delivery, aborts and the public wait paths.

The script-input control runs unchanged upstream `shingetchar` and the actual
capped `aefd_libc_io` against a controlled FILE store. It checks every byte of
the unchanged 41,089-byte script, EOF, at most 12 reads, EINTR retry, EIO, short
prefixes, and both upstream stdin branches. The test selects `USE_LSEEK` from
the real builder's configure expression and checks legacy false/missing-key
profiles retain their original value. It does not run the native FILE service.

The command-scratch control compares the actual old and patched functions with
controlled allocation, filesystem and exec observations. It checks borrowed and
copied lookup results, missing and invalid names, PATH_MAX and oversized paths,
cached commands, nested lookup/hash calls, reentrant allocation, external search
fallbacks, errno and exit statuses. Freed scratch is poisoned; copied results
must remain valid, and every returning or failure path leaves no live scratch.
The exec-success fixture models disposal of the old address space separately.
Host frame measurements check that no pathname array moved into a new helper;
they do not replace fresh target frames, backing fits or native execution.

Host fault fixtures do not prove native POSIX errors, ZFS behavior, stack peaks, guest
execution or release readiness. Generated binaries are removed after checks;
compact logs and the result receipt remain under the requested evidence directory.

Failed attempts retained during iteration include: the initial descendant factory
control returning EACCES under root-only state; the kind4 terminal commit control
losing a live source before its scoped predicate fix; missing host SDK includes
before explicit host SDK selection; a codec fixture using `generation` instead of
the vendor field `epoch`; a test link omitting the real FILE facade object;
a script-denial test declaring22 bytes for a24-byte path; and a missing fs_in_place
selection in the first host FILE test command; and the maintained entry's first
C build lacking a writable TMPDIR in its sanitized environment (Rust controls had
passed, no C binary ran). The corrected entry uses its owned temporary directory.
These were diagnosed and corrected
without extra guest attempts or authority/resource changes. The focused results cover the host controls. The native trial above exercised
the script and both tools on the persisted filesystem.

Separate review found a generic legacy exec slot regression. Restoring the outer
slot2–4 predicate preserves the existing inner Zsh slot2 gate. Actual generic
slot3/4 known-ENOENT controls failed before that correction, then all82 existing
and added exec/readiness checks passed. The final HASH `fd-exec.o` was compared
with the matching tool build's cached object using its exact recorded flags:
the whole object bytes matched (SHA256
`5f789095039fa88beba94abf5ea52c565828658496aabc93ee373a19f86451a8`).
Compiler-minimized preprocessor output also matched exactly; normal `-E -P`
output changed only formatted predicate whitespace. This supports reusing those
already built HASH artifacts; it is not a new native execution result.

## Flat mawk record and view profile

Issue17's approved record/view experiment composes `fs_package_mawk` with
`fs_package_hash` and, for the reader, `fs_package_hash_cold`. Existing hash
profiles keep their namespace, executable snapshots, arguments and seed plan.
The mawk namespace is exactly Root/Pkg plus six files in `/pkg`:

| Asset | File | Size bound | Mode |
| --- | --- | --- | --- |
| 1 | `check.sh` | 1–512 bytes | 0600 |
| 2 | `awk` | 1–272 KiB | 0700 |
| 3 | `state-schema.awk` | 3101 bytes | 0600 |
| 4 | `state-views.awk` | 1757 bytes | 0600 |
| 5 | `package.tsv` | 1–4096 bytes | 0600 |
| 6 | `database` | 1–4096 bytes | 0600 |

`hash_assets::Payload::parse(raw, lengths6)` checks AEPA0001's 192-byte header,
six canonical 24-byte rows and exact frozen lengths, with at most72 input pages.
`ARGUMENT_BYTES` is400 and `SNAPSHOT_BYTES` is272KiB only in this profile.
`validate_exec(binding, /pkg/awk, args400)` accepts exactly the approved record
or list command, eight arguments and PATH=/pkg, LC_ALL=C, HOME=/pkg, PWD=/pkg.
`mawk_command(args400)` returns0 or1 only for those complete checked commands.
The Runtime must still authenticate the caller and invoke `validate_exec`.
After actual kernel commit, `exec_committed(binding, next_epoch, args400)` selects
that command's two input files and retires shell rights. Validation or snapshot
alone never gives a tool role. Terminal settlement removes the role.

Cold authentication retains all eight actual nodes and checks lookup kind,
full metadata, both physical directory paths, all six file byte sequences and
EOF before admission. Its comparison omits only the extra stat already proved
by lookup and full held metadata. Each execution still does a fresh complete
lookup/stat/metadata/read/EOF/restat/close snapshot of the on-disk ELF.
Only the three authenticated scripts replay from the immutable reference.
Record/database reads and their EOF remain real filesystem operations.

Let `Q` be the sum of the six 4KiB chunk counts and `A` the ELF chunk count.
There are `7+Q` seed mutations and `19+Q` Owner namespace calls including shutdown.
Cold consumes `Q+22` authentication calls, `2*(A+6)` snapshot calls, seven shutdown
calls and the actual data-read count `R`: `Q+2*A+41+R`. With the matched270264-byte
ELF, `Q=71`, `A=66`, seed is78 effects/90 calls, and cold is244 fixed calls plus
four expected data calls,248 total. Twelve data calls fit within256; each extra
fragment consumes that allowance without resetting counters. Runtime funds
seven shutdown credits before effects. Client custody holds eight handles and
peaks at nine; the engine's retained administrative Root/Pkg pair brings its
peak to11 within the existing16. Existing tick and host deadlines apply.

The engine producer accepts `mawk-seed` or `mawk-cold` and `--mawk-inputs DIR`.
That directory contains only `check.sh`, `mawk.elf`, `state-schema.awk`,
`state-views.awk`, `package.tsv`, `database`; the host `mawk.elf` is persisted as
`/pkg/awk`. Build receipts bind every file hash, size and derived ledger.
The Rust policy admits only the ordered seven creations and exact per-file
chunks. The existing C/ZFS executable helper admits only phase3/name `awk`,
creates0700 with the existing protected ACL, and refuses all cold effects.

Focused host controls, from the repository root:

```sh
python3 userland/experiments/filesystem-service/mawk-controls.py \
  --tools-lock .deps/source-tools.json \
  --evidence userland/build/mawk-controls
```

Optional repeated `--group` selectors choose custody, policy, bootstrap, c,
builder or the unchanged hash custody regression. The default runs this bounded
set. The controls use actual Rust custody/policy/bootstrap and C create admission
with directed storage/transport observations; they do not qualify ZFS persistence,
ELF loading, guest execution, stack peaks or native command output.
