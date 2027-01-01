# Change review outline

[Rescue shell and recovery](../../../sys-init/docs/DEVELOPMENT-IMAGE.md#rescue-console-smoke)
use an explicit development profile. Review the Owner argument record,
restricted command vectors and kernel archive selection together. Check
that diskless commands cannot acquire storage, that the storage profile
confines changes to its granted namespace, and that the recovery engine
can open only the reviewed interrupted pool on an exclusive copy.
Cold verification uses the ordinary exported-pool checks. Preserve the
original disk, keep receipts private and stop on any failed check.
The adapters use BSD-2-Clause. Upstream tools retain their own terms.
Building a development image does not authorize redistribution.

[#417](https://github.com/gonz0w/Aether/issues/417) selects a diskless
manager linked to the pinned command and XCB objects. Verify static call
paths and geometry before packaging. Keep the SDK, allocator bound,
server-only grants and installed-session gates intact. The handoff at
display open deliberately excludes normal Xlib policy and filesystem setup.
Independent review and a one-shot development guest are separate steps.

2026-12-18 [#247](https://github.com/gonz0w/Aether/issues/247) adds the
opt-in devices DDX. It copies the real checked screen pixmap into a bounded
boot framebuffer and translates a read-only PS/2 byte stream into DIX
keyboard/pointer events. Use explicit grants and a captured caller token.
The existing off-screen witness cannot prove visible output or input.
Check raw-byte framing, signed motion, key transitions, malformed input,
projection bounds, pixel format and the known application rectangle.
The [procedure](../../experiments/x11/README.md#checked-framebuffer-and-ps2-development-profile)
keeps host substitutions separate from actual QMP and screenshot evidence.
Use a bounded block-handler batch and 10 ms idle delay without allocation.
Preserve the earlier runtime selection and all release qualification inputs.
Private Experience/standards conformance remains unavailable in the public
checkout. No new general input authority or XTEST path is introduced.

2026-12-18 [#247](https://github.com/gonz0w/Aether/issues/247) pairs an
opt-in native Xvfb runtime with the private Xtrans adapter and libxcb
drawing client in [#415](https://github.com/gonz0w/Aether/issues/415).
Keep the ordinary link witness. Run one virtual screen on explicit grants
with a digest-pinned embedded map, a fixed 1 MiB heap and a monotonic clock.
No ambient listener, external keymap compiler, device or filesystem access.
The allocator handles alignment, exhaustion, splitting, coalescing and copy
bounds in user space. Check the allocator, real ELF admission and refusal,
then use the separately reviewed guest to compare all 256 pixels and require
both processes reclaimed. A host link cannot establish rendering. Keep
visible desktop and existing qualification evidence separate.

2026-12-18 [#247](https://github.com/gonz0w/Aether/issues/247) builds the full
software server and selects the approved precompiled-keymap path. Reuse
upstream source lists, parsers, SHA-1 and DDX stubs. The previous object-only
checkpoint cannot show real link closure or image fit. The [recipe](../../experiments/x11/README.md#full-xvfb-static-link-experiment)
keeps actual compile/link failures, verifies target inputs and archive hashes,
and checks source refusal, actual linked symbols and loader limits. The
fixed US selection refuses runtime compilation requests and missing required
map sections. The [host keymap recipe](../../experiments/x11/KEYMAP.md)
keeps compiler tools off the target. Verify upstream pins, deterministic
output, malformed sections, decoded keys and retained notices. The decoder
checks host artifacts only. A guest still needs a read-only file grant. The development device
array override and size flags require review against runtime device bounds.
Guest keymap behavior, descriptor ownership and release qualification remain
separate. No quota or kernel grant changes.

2026-12-18 [#247](https://github.com/gonz0w/Aether/issues/247) builds native
pixman, zlib, fontenc and bitmap/built-in Xfont2 dependencies. The existing
[recipe](../../experiments/x11/README.md#software-rendering-and-bitmap-font-dependencies)
verifies source and SDK pins before extraction, preserves notices and uses
upstream source lists. Generic pixman and bitmap fonts meet the first
software framebuffer requirement. FreeType and optimized rendering can wait
for a demonstrated need. A real static consumer exposes archive closure
and loader fit while explicit ENOSYS prevents fabricated I/O success.
Check target members, exported/imported symbols, no Linux syscall, bad input,
corrupt ELF and unchanged image admission. No new runtime authority, profile
or qualification input is selected. Separate review and native behavior
remain with the integrating lead.

2026-12-18 [#247](https://github.com/gonz0w/Aether/issues/247) starts the native
Xvfb server with nine original source units and verified external headers.
The [recipe](../../experiments/x11/README.md#xvfb-server-compilation) uses the
existing SDK verifier and clean target compiler environment. The prior XCB
link does not exercise server headers or configuration. Compile this bounded
subset before assembling the remaining libraries and build generators.
Check source refusal, target machine, expected exports/imports and preserved
notices. No runtime boundary, authority, unsafe adapter or default build changes.
Keep unresolved symbols visible and do not substitute successful stubs.
The full server build and guest behavior remain open. Private quality inputs
and separate integration review remain required at their applicable boundary.

2026-12-18 [#247](https://github.com/gonz0w/Aether/issues/247) extends the existing
[offline X11 recipe](../../experiments/x11/README.md) with the XCB bindings
needed for core requests, Render, RandR and XKB. Generate from verified XML
with isolated Python and compile against the development SDK. This reuses
upstream transport code without adding a configure environment or granting
any connection. Check missing and changed archives, static closure, core
transport imports, loader admission and corrupt ELF refusal. The link-only
descriptor hook always refuses requests. Peer source review distinguished
libXau's single-threaded build from XCB's pthread dependencies. Native
descriptor dispatch, server interaction and private checks remain open.



## Full FVWM development event loop (#247, #417)

The owner selected the upstream FVWM event loop, two managed windows and the
standalone FvwmMFL module. This lane owns the native manager build and X.Org
dependencies. The lead owns package assembly, execution and interface integration.
Use the actual XOpenDisplay, AddWindow, HandleEvents and module queues. Preserve
the earlier XCB handoff as a separate experiment. Forbidden outcomes include a
fake Display, no-op event dispatch, ambient device access and R1 claims.

Focused checks inspect linked native calls, TLS and measured ELF footprint, plus
real allocator and build controls. Host builds have 180-second subprocess limits
and the assigned 300-second build bound. Keep short failure receipts. No guest
execution is assigned here. Minimal startup configuration uses built-in bitmap
fonts and explicitly supplied commands. One bounded transport adapter composes
with existing stream primitives, avoiding a second window manager implementation.
2026-12-18 [#414](https://github.com/gonz0w/Aether/issues/414) connects
a native Go client to pinned actual FvwmMFL parser, local-dispatch and
reply code. Select only read-only admission and connection queries, with
actual action refusal and malformed-request controls. Keep the two programs
in independent ABI17 domains with explicit endpoint transfers. Avoid a
mixed Go/C ABI and keep the existing Go runtime regression profile intact.
The C side uses a 32 KiB arena and checks complete release per request.
Source refusals, exact selected spans, actual host dispatch, Go response
matching, native ELF fit and full-envelope controls precede the independently
reviewed diskless boot. No X11, core command or R1 authority follows. The
[recipe](../../experiments/go-runtime/README.md#actual-fvwmmfl-command-dispatcher)
records resource and replay limits.

2026-12-18 [#414](https://github.com/gonz0w/Aether/issues/414) connects
the closed Go helper to an independent sys-init peer through AENFD001
streams. Require read-only admission and exact version/ID/status replies.
Allow only the selected appearance queries, reject action input before IO
and reject a wrong-ID response in the actual exchange. The peer compares
every request byte before responding and implements no effects. Preserve
the 256-byte stream bound, one-page peer, two lifetimes and existing grants.
Check short IO, EAGAIN, malformed replies, EOF and failures on the host, then
prepare one separately reviewed diskless native candidate. Unsafe assembly
uses the existing pointer-validated read ABI. No kernel change is needed.
General JSON/networking and desktop server integration remain open.

2026-12-18 [#414](https://github.com/gonz0w/Aether/issues/414) expands
the fixed heap into bounded contiguous objects and adds compiler byte-slice
allocation, growth and concatenation. The requirement comes from Aether
Desktop FvwmCommand transport sendLine. Keep its adapted framing under
GPL-2.0-or-later with source identity and license text. Check 1000/4096-byte
limits, forbidden line bytes, partial-write accounting, zero progress and
failure after partial progress. The unsafe allocation and copying paths
need bounds, interior-root retention, tail tracing, cleared reuse and ELF
fit checks. No endpoint lookup or command authority follows. The existing
cooperative scheduler and monotonic grant suffice. Host controls and the
separately reviewed diskless witness cover the expansion. Full standard
libraries, JSON and real helper transport remain open.

2026-12-18 [#414](https://github.com/gonz0w/Aether/issues/414) extends
the [freestanding runtime](../../experiments/go-runtime/README.md) within
the 2.5 MiB cap. Keep GC, four fixed stacks and deadline selection in
userland. Limit the kernel change to an opt-in per-generation monotonic
grant and bounded waits. Forbid thread creation, RTC access, stale grants
and ordinary boot changes. Review the assembly switch, conservative roots,
slot reuse, checked stack use and deadline completion. Host checks cover
the heap, loader, clock denials and disabled build. One separately reviewed
diskless boot exercised two launches, each with allocation pressure, a
suspended root, a cycle, ordered yields and a 20 ms sleep. The loader
charged 49 pages including startup. Keep the persistent runner, general
Go libraries, actual desktop helpers and release qualification separate.

2026-12-18 [#414](https://github.com/gonz0w/Aether/issues/414) selects one
diskless development boot for the closed Go image. The earlier host tests
cannot verify set-FS, native output or reclamation. Reuse the inspected
worker, AENFD001, existing smoke runner and a one-page sys-init observer
to avoid new kernel state or a data disk. Its unsafe interrupt boundary
passes scalars only. Verify ISO readback, digest mismatch, one-attempt
guard, ordered serial verdict and the two-launch in-guest oracle. Separate
peer review checked the boot candidate before execution. Record exact hashes
and outcome in the issue. The [recipe](../../experiments/go-runtime/README.md)
keeps the release image, persistent runner and general Go port separate.

2026-12-18 [#414](https://github.com/gonz0w/Aether/issues/414) limits the first Go
image to a single nosplit write/exit path and fixed process-lifetime storage.
The stock allocator index exceeds the entire application quota. Use the
pinned compiler, a closed import table and a checked TLS header adjustment
instead of changing loader or thread authority. Review pointer lifetimes,
set-FS, ABI0 registers, mapped BSS and failure on short writes. The
[runtime recipe](../../experiments/go-runtime/README.md) covers malformed
headers, loader admission, code inspection and host exhaustion. Peer source
review and the host checks cover this subset only. Keep GC, desktop helper,
native launch, restart, cleanup and full private checks open.


## Standalone FvwmMFL and Go development continuation

Issues #414, #416 and #417 require the actual module process and two live window
observations. The affected owner remains userland for module/Go adaptation and
sys-init for process admission. The new adapter exposes only its two pipe ends,
one private listener/client and a monotonic clock. Unknown descriptors fail.
The full upstream request, packet and libevent callbacks remain selected.
Forbidden outcomes include synthetic window packets, action authority for Go,
ambient filesystem/listener access and R1 qualification changes. Bounded partial
I/O, module heap and cooperative waits require final native resource review.
The standalone recipe checks native closure/admission and host framing, isolation,
timeouts and two-window parsing. Build4 passes these checks. The lead owns the
joined QEMU evidence, package admission and separate implementation review.
2026-12-18 [#415](https://github.com/gonz0w/Aether/issues/415) adapts real
upstream Xtrans to the private listener and adds a real libxcb drawing client.
Use exact pathname translation and authoritative buffered-byte queries instead
of a second transport implementation. The owner selects exactly one server
and one client, validates explicit completion and normal client exit before
stopping/reclaiming the server. Check all 256 returned pixels against a known
pattern, endpoint and role denial, elapsed startup limits, loader admission,
Xtrans pathname refusal and existing stream regressions. Keep target build,
combined native evidence and R1 qualification distinct. Server memory and
nontransport OS adaptation remain with #247. Separate review is required.

2026-12-18 [#415](https://github.com/gonz0w/Aether/issues/415) adds
bounded polling and a real libxcb exchange. Use the existing per-lifetime
monotonic token with a default-off ABI17 read selector. Reject missing
authority, sleep, clock regression and excessive waits. Keep queue state
and deadline policy with their existing owners. Review R12 startup,
arena bounds and alignment, short transfers, close and stale references.
Check host controls, stage pins, the actual target ELF, full bundle and
one independently reviewed diskless boot with three client lifetimes.
The [recipe](../../experiments/socket-libc/README.md#real-libxcb-transport)
uses a strict wire peer. General X.Org behavior and mixed shell descriptors
remain open. No R1 input or quota changes.

2026-12-18 [#415](https://github.com/gonz0w/Aether/issues/415) adds bounded
writev, advisory zero-timeout poll and a private listener. Existing native
channels authenticate two selected process generations. The owner receives
an explicit server/client grant outside the wire, reserves one private name
and one pending connection, and retains one authoritative Pair. A global
namespace is unnecessary for this experiment. This introduces no kernel
operation or shell descriptor integration. The listener owner exceeded ABI9's
8 KiB code bound, so the lead selected existing AENMX002/ABI17 and its
unchanged 16 KiB code cap. Check root/grant absence, wrong roles and names,
backlog, readiness, vectors, stop/reuse, full bundle and client ELF fit.
The native fixture exchanges bytes between independent server/client
processes. Nonzero poll timeouts remain explicitly unsupported without an
admitted clock. Runtime evidence and separate review belong to the lead.

2026-12-18 [#415](https://github.com/gonz0w/Aether/issues/415) adds the opt-in
serialized native socket dispatcher and client. The existing connection
supervisor derives caller identity from its launched child and private
channels. Validate complete 32-byte frames before mutation, retain replies
through partial delivery, poison ambiguous client completion and release all
references after confirmed termination. The direct callback alone cannot
qualify a separate userland owner, so reuse the existing channel transport
and remove the host-only resource owner from the fixture. Check malformed
requests/replies, stale identities, cleanup, target linkage, real ELF and
full envelope admission. New C uses pinned clang-format 21.1.8 and the
private reviewed configuration read-only. No kernel interface or resource
limit changes. Independent pre-run review covered the diskless candidate.
The native supervisor checked six normal client lifetimes and teardown of
deliberately retained pairs. Shared shell FD integration and readiness
remain open.

2026-12-18 [#415](https://github.com/gonz0w/Aether/issues/415) adds the isolated
[connected-pair libc experiment](../../experiments/socket-libc/README.md).
Userland owns descriptor translation and the existing Rust Pair owns resource
state. Use an external authenticated callback with no caller field, explicit
FD reservations, bounded I/O and definite outcomes. Preserve owner reference
checks below the mutable C table. Reject blocking operations until waiting is
implemented. The simpler direct Rust-core test cannot exercise libc error and
alias behavior, so this increment adds a C/Rust host fixture and one target
object check. Unsafe fixture code copies only bounded raw C bytes through
initialized staging. Require const/uninitialized-buffer, denial, exhaustion,
closure and reuse controls. No new native operation, startup wire, launch
profile or kernel capacity is selected. Native dispatch, combined shell FD
admission, lifecycle cleanup and guest qualification remain open. Compact
results and separate review belong to the issue and integrating lead.

2026-12-18 [#25](https://github.com/gonz0w/Aether/issues/25) covers the
compiler image's Zsh runner and package commands and the host quality
manual. Keep each command's mdoc authoritative for lookup. Distinguish a
home program from an installed copy, a pending removal from an absent
name, and unavailable private inputs from a failed inventory. Check CLI
results, source identity, examples, rendering and section lookup. Separate
uncoached peer walkthroughs from technical review. Record observations
in the issue. Human and installed-target review remain with #29. No
change to implementation, authority, unsafe code, resources or pins.

2026-12-16 [#22](https://github.com/gonz0w/Aether/issues/22), delivered with
[#353](https://github.com/gonz0w/Aether/issues/353). The
[SDK plan consumer](../../experiments/sdk-consumer/REBUILD-PLAN.md) verifies
the existing package owner's complete report before exposing decisions. Calling
the producer alone leaves its consumer exit-status, framing and binding checks
unexercised. A small wrapper reuses that producer's state and graph policy and
retains failures without duplicating a scheduler, package schema or update path.
Require unchanged, direct, transitive and unrelated outcomes on actual SDK and
consumer records and precise stale or missing binding failures. Check input
hashes and modes remain equal. Evidence uses a fresh private directory outside
both roots, a 180-second child deadline and a 4 MiB read limit per stream. No
new dependency, runtime authority, unsafe code, native execution or resource
limit follows. Focused controls and actual-root results belong to the owning
issue's compact receipts. Private standards and full aggregate coverage remain
unavailable under #141. Separate final review remains with the integrating lead.

2026-12-13 [#253](https://github.com/gonz0w/Aether/issues/253)
[development package](../../../sys-init/docs/DEVELOPMENT-IMAGE.md).
Two separate copies exceed the mutation ledger and duplicate the
program. One physical object keeps both command bindings consistent
and reuses the existing bounded publication path, removing the need
for aliases, new grants to the package root or another execution cache.
The Owner pins all bytes, reads back the installed object and selects
only the matched ELF length. The development-only limits are 196 KiB
for the third record, 344 KiB total and 176 KiB shared execution buffer.
Keep nondevelopment limits and the 64 MiB pool. Reject wrong tags,
selectors, stale evidence, direct writes and oversized inputs before
effects. Require separate review before serial installation and restart.
The two-package parser and old command and storage policies rejected
the new tests first. Expanded host, parser and target fit controls passed.
No installer or general package removal changes.

2026-12-13 [#250 comparison](../../experiments/package-hash-fit/README.md#opt-in-line-read-comparison).
A status-only check missed real partial publication. Reuse the existing
private host fit and manifest helper, with a model of the header branch.
Keep the original build path and require exact inputs for a comparison,
avoiding a general patch engine or a second builder. The missing patch
check failed first. After a results-path shadowing fix and added empty
file controls, both host runs completed. The correction passed the
command and manifest cases. The unchanged conditional remains unsafe.
Static capacity estimates require owner review. No runtime change.

2026-12-13 [#250](https://github.com/gonz0w/Aether/issues/250)
[grep and cut](../../experiments/package-hash-fit/README.md#development-grep-and-cut).
Reusing the 19-command import selection would pull unrelated commands
and patches into this measurement. A fixed profile reuses the existing
SDK, providers, table and ELF checks without another builder or new
runtime mechanism. No existing command can be removed. Require rejection
of selection drift, preserved wc fit and truthful read errors. The
selection tests first failed on missing checks, then passed. The target
pair linked and wc retained its previous size. The host fault cases
failed their status oracles. Keep both applications out of runtime use.
No installer, budget, authority, unsafe runtime or release change.

2026-12-13 [#230](https://github.com/gonz0w/Aether/issues/230) package storage.
Check the [removal contract](../../../pkg-mgr/docs/REMOVAL.md) against both
existing storage policies. Extend the two host publication fixtures with the
actual held handles. Require denied transaction paths and installed mutations
without consuming another mutation attempt or reaching the provider. Reuse
the existing test modules to keep the runtime, grants, budgets, dependencies
and unsafe boundaries unchanged. No live root, activation or native run.
Four phase 4 import and five development controls passed. The
[storage assessment](../../experiments/filesystem-service/DEVELOPMENT-ENGINE.md#package-removal-support)
records which operations are unavailable. The issue retains the command
setup corrections, review evidence and limits.

2026-12-13 [#222](https://github.com/gonz0w/Aether/issues/222) development image.
The existing package command selects bytecount or standalone Toybox wc. Only
`wc -l` with an open home file on stdin is admitted. Keep the existing records
and one execution buffer. Two fixed names need no general catalog. Bounded writes
fit the existing deadline and a single non-replacing rename publishes the checked
file. The approved limits are 48 KiB for bytecount, 100 KiB for wc and 148 KiB
combined, within the existing 64 MiB pool. The first guest exposed an import
failure and the next exposed a closed stdin. Both traces are retained alongside
the passing first and cold boots in local wc222 evidence. Duplicate imports,
invalid flags and missing input were denied. Both packages verified on the same
disk after reboot and bytecount returned 6 before and after wc returned 2 and 0.
Separate agent review covered the runtime corrections. Source authentication
and full release acceptance remain open.


2026-10-23 UL-007/081/082 canonical root paths: requirement, authority/resource/
cleanup/simplicity review and test selection precede code in
[FS-ROOT-PATHS](../proposals/FS-ROOT-PATHS.md). Actual Client/Remote consume the
operation only under fs_paths; default APIs/wire and fields remain exact.52 host
tests, five compiling controls and native libraries pass; two harness failures
remain retained. No new unsafe boundary/dependency/permission or quota. Technical
review by implementation agent; independent/native/whole-owner review pending.
Current Python passes; unavailable minimum runner remains explicit missing coverage.
Maintainer writable-home policy does not grant system-root writes.

2026-10-22 UL-007/081/082 checked-disconnect integration: scoped pre-code review
and unsafe/resource/simplicity obligations are in sys-init decision0212 in this
system repository. The existing client closes immediately after ack; the new
exclusive callback permits real native export/channel verification first. It
keeps one source, all live-view guards, once-only raw closes and old APIs; no new
authority, wire, allocation, concurrency or limit. Test valid/malformed ack,
callback error/order/no replay, unsettled views and failed close receipts, with
a compiling callback-error omission. Native owner/stack/exec/readiness and actual
export acceptance remain open; source review is by the implementation agent,
independent reader/owner review pending. Root STATE/evidence own current results.

For contributors preparing experimental changes after UL-060. Copy into the UL
record before behavior work; replace prompts with actual facts, not approvals.

- Requirement/UL ID, exact source/plan identity, purpose and supported scope:
- Applicable standards clauses and affected owner/consumer contracts:
- Ownership, lifetime, authority, bounds, concurrency and failure/cleanup review:
- Language/compiler/flags, dependencies/provenance/licenses and resource budget:
- Test IDs, family/layer/stage, commands, tools/platform, deadlines and isolation:
- Independent success/denial oracles, fault controls and expected cleanup:
- Documentation surfaces changed, canonical references and inventory updates:
- Evidence for every attempt, expected/observed results, hashes and retention:
- Reused evidence identity/impact review; freshness and invalidation triggers:
- Missing coverage, defects, suppressions, risk, compensation and expiry:
- Actual technical reviewer and separate reader walkthrough evidence, or pending:
- Final scope, unresolved follow-on UL IDs and completion decision:


For substantial design changes, include the adopted simplicity questions here
(SE-01–05; local snapshot linked from PROCESS.md):

1. What is the simpler alternative?
2. Why is it insufficient for this requirement, or why are we choosing it?
3. What complexity can this change remove? "None now" is valid with a reason.

Name the current requirement and, when borrowing, the specific idea, needed
mechanisms and deferred scope. Assess responsibility, control flow, state,
failure/cleanup and whole-system cost, including protocols, dependencies and
operator steps. Reuse this record; routine small fixes need no separate document.
Do not trade away correctness, authority or bounds to reduce code or meet a metric.


## UL-082 namespace implementation review — 2026-10-19

Requirement and pre-code authority/resource/FFI/simplicity review are in
`docs/proposals/FS-SERVICE-TRANSPORT.md`, “Namespace service implementation contract”.
The new private variant composes existing policy/provider/transport; a generic VFS
or expanded replay API is unnecessary for the one-attempt requirement. It removes
no qualified compatibility profile. Explicit bootstrap identity/MUTATE_DIR,
all-connection remove-alias rejection and consuming retirement before response
keep mutable authority scoped. Old exported wire/entry remain separate variants.
No dependency/pin, memory, worker, I/O, transaction or watchdog increase.

Review performed by implementation agent, not independent owner/reader sign-off.
Actual-entry tests and five compiling semantic omissions pass; exact target object,
original C partial definitions and all18 controller variants pass. Original9
controller binaries are exact; new namespace controllers3020/3036/3020 bytes fit
4096 without writable statics. Original default/lifetimes regressions pass.
Clippy's internal nine-field FFI-entry arity exception is local and documented in
the proposal; unsafe policy/service code remains forbidden. Initial failures,
commands/hashes/short logs are retained by Aether, owned outputs disposed. Native
execution, independent consumer/reader, complete stack/peak memory, operational
mixed lifetimes/idle/executable/provisioning/readiness/shutdown and R1 remain open.
The old native-consumption checker is intentionally tied to its prior25-member
receipt; the new namespace candidate cannot inherit its native acceptance.


## UL-082 approved mixed lifetime implementation — 2026-10-19

Maintainer approved exactly8 total attempts (4 namespace/4 writes16), AFSRPC03,
rights15/trusted UID/GID1000 and success-only typed namespace0/service16 retirement.
The pre-code sequence/security/FFI/simplicity contract remains in the transport
proposal and Aether OPENZFS-FEASIBILITY. Implementation reuses the consumed-context
bridge and counter; it never resets failed history, replays an unknown result or
adds a generic VFS/journal. No qualified legacy path is removed. Root-only policy
refreshes all directory aliases after mutation; rename retains valid file handles;
remove rejects every live alias; write updates sizes and preserves original
state/errno/TXG even when0. This adds no kernel authority, clock policy or dependency.

New unsafe boundaries retain exclusive SPA/provider borrow, typed live context,
serialized access, consuming/null close and no unwinding; typed0/16 retirement
checks original sync/pin/graph/epoch history before reopen. Failure remains consumed.
Checker `python3 -B experiments/filesystem-service/check-namespace.py --mixed`
passes10 actual-entry tests/7 compiling semantic omissions, Clippy/rustfmt and
target72-byte ABI/import/export/object checks. Default namespace8/5 and old
default/eight-write service regressions pass unchanged. Every frame prefix, reply
loss prefix, close errors, cached-root/file aliases, aggregate exhaustion and
original failed progress are covered. Failures and command/tool/source hashes
are retained in Aether docs/evidence/fs-service-mixed-2026-10-19.json.

Exact41-member candidate seal e07aeeff522094d4994c90ec63ea68c6fb2ca2f6163d994c6e8a54a3f43181a9
is immutable. Object37c280c2f2d4dcb1f58990743d260c9f61426e795992bf5a9b35ea3832b3cb1d.
No released standards/SDK pin changes. Implementation-agent review only; independent
owner/reader acceptance, original-engine native matrix, operational idle/executable/
provisioning/readiness/shutdown and persistent Zsh/packages/ISO remain pending.
Static resource fitting is not full-stack/peak-memory evidence. Aether owns the
matched engine/retirement/block harness; sys-init retains activation policy.


## Fixed mixed producer consumption result — 2026-10-19

The sealed41-member candidate now passes matching Aether original-engine native
qualification on7 images admitted before12 fresh guests. Normal/partial/close
complete8 total attempts,795/805; lost-first-create788/798, empty p. Independent
original/new file/namespace/allocation/metadata/ACL/EOF/recovery/media/export/
drains/all cleanup pass. Writer31.15–48.21s<=60s6000/readers30s3000; controller<=4096,
observer7596/8192 and other limits fixed. Frozen inputs/old seals/baseline bytes
pass, all VMs join/owned outputs removed, no native failure/retry. Aether final
broad720-method checkpoint and pins/workflow pass. Receipt
`../Aether/docs/evidence/fs-service-mixed-native-2026-10-19.json`, SHA256
`8e925cb74fc6c1a7289006374a3afbb89e095019b874c17d430ccea90b5d5991`.
Producer evidence is separate from independent userland acceptance; no old sealed
OWNER/member bytes or checker pins were rewritten. Current finite8/16-byte/
64-request candidate has no operational executable/ABI/provisioning/idle/larger-
transfer/readiness/shutdown delivery. See Aether OPENZFS-FEASIBILITY's remaining
operational handoff. Those contracts, matching engine/profile composition and
init/runner/packages/Zsh/ISO remain UL-082/M3/R1 gates, not another write-count
matrix. Existing authorization allows scoped implementation here; new explicit
resource-ceiling changes still need their own maintainer decision. No change to
sys-init/pkg-mgr/standards, SDK/released pins or independent owner/reader sign-off.


## UL-082 mixed-wait transport implementation — 2026-10-20

Requirement and pre-code review are in FS-SERVICE-TRANSPORT, “ABI26 writable
primary-wait adoption”. Reuse existing service/frame/typed retirement logic with
one cfg-selected result-bearing direction-aware readiness hook. Void yield
cannot retain wait errors or endpoint direction. No new allocation, service
boundary, queue, dependency, grant, pointer ABI or limit. Old profiles and sealed
objects remain available for their known consumers; no broad refactor or pin
change. Wait0x24004 has scalar retained-holder input and no kernel buffer borrow;
existing transfer pointer/serialization/consume-close obligations remain.

Host13 actual-entry tests/11 compiling controls, both-direction short progress/
backpressure/spurious/error and committed-outcome/cleanup checks, strict Clippy/
rustfmt/native symbols/typed ABI pass. Existing mixed, namespace and default/
eight-write service selections pass. New43-member seal/object are in experiment
README. First header-format failure is retained in Aether's compact implementation
receipt; no native guest launched for that failure. Actual four waiting Aether
controllers4059/3020/4091/4059 fit4096, with all old23 bytes unchanged.

Implementation-agent review only; independent owner/reader acceptance and actual
native writable waits/recovery are pending. Operational executable/provisioning/
readiness/shutdown/larger transport/lifetime and persistent Zsh/packages/ISO are
UL-082 follow-ons. Static fitting is not peak-memory/full-stack assurance.


## ABI26 writable-wait producer result — 2026-10-20

Separate43-member candidate now passes Aether7-image/12-guest native matrix,
567 balanced primary wait/wake pairs (182/30/174/181), full original/final file,
namespace/allocation/metadata/ACL/time/EOF/media/guards/export/drains/all21 cleanup
and three terminal0/live0/reclaims3 per guest. Complete795/fresh805; lost-first-
create788/798/empty p. Controllers4059/3020/4091/4059<=4096, observer7596/8192;
all other limits fixed. Writers31.01–42.49s including post-run checks<=60s6000;
readers30s3000. Old candidates and baseline engine/controller exact, new writer
unchanged across isolated legacy metadata-position repair. SDK/Rust/service
inputs audited, joined generated outputs disposed. Host728 checkpoint plus final
six wait/three namespace bridge repair checks pass; unchanged results reused.

Producer receipt: ../Aether/docs/evidence/fs-service-mixed-wait-native-2026-10-20.json
SHA256 1f4625bbd014775f06dab230ea08f34ba15592a6f920bcf10a9bd3161ad181cf.
It is producer evidence, not independent userland/reader acceptance. Temporary
helper retained the wrong VM command filename; source-derived argv templates are
explicitly not captured commands, boot/tool observation has noted post-run limits.
The next data gate must capture native-qemu-command.json and emulator/boot hashes
before disposal. Independent/full E-01/release acceptance stays open. Old sealed
OWNER/member bytes remain capture-stage statements and are not rewritten.

Maintainer approved the separate4KiB data profile in Aether OPENZFS-FEASIBILITY.
Next implement AF04 header/body framing and length-checked success-only retirement
under unchanged other bounds; keep all qualified old profiles. Operational
executable/provisioning/readiness/shutdown/lifetime, directory/layout and POSIX/
runner/packages/Zsh ISO/R1 remain open. No new sibling edit/message authorization.


## UL-082 checked lifetime producer qualification — 2026-10-20

The separate55-member AF04/ABI26 aether_fs_runtime_run candidate now passes
Aether's7-image/12-guest native9-mutation/96-request matrix. Complete796/806 recovers
p8192 in two independent blocks; lost/partial788/798 recovers empty p. Full original/
new file/metadata/namespace/media/export/drain/cleanup and5294 balanced primary
waits pass. All engine/controller pairs and six older seals stay exact. The only
subsequent code change is Aether's narrow page-fragment channel-copy fix, qualified
by actual-body/four compiling omission checks, full757 host checkpoint and four
legacy native channel guests. Writer60s6000/readers30s3000, authority/memory and
all other limits unchanged. Initial timeouts, monitor launch/retention errors and
host implementation failures remain; generated outputs are disposed.

Producer receipt: [Aether native result](../../../docs/evidence/fs-service-runtime-channel-fixed-native-2026-10-20.json)
SHA256 695b1ee0a7bf537a6d42a976507dccce4b74ddd7fa83f7f799af4f5828c671a7.
This is finite producer evidence, not independent owner/reader acceptance or an
operational service. Keep UL-082/M3/R1 open. Next deliver the exact operational
executable/entry/resources/dependency/notice closure, authenticated block/dataset/
endpoint provisioning, generation-bound usable-namespace readiness and explicit
admission-close/drain/export/quiescence/reclaim contract. Sys-init's existing
persistent-boot intake requires those inputs before direct lifecycle wiring.
Preserve failed/uncertain outcomes; no reset/replay, new production service ABI
or shared PS adoption is inferred. Directories/layout/metadata/persistent loading,
runner/packages/Zsh/TTY and wider serial-session composition remain. No sys-init,
pkg-mgr or standards edit/message or SDK/released-pin change.


Review scope: implementation-agent producer review only, with no independent
sign-off. Checked counters preserve old profiles and permanent failure/epoch
semantics; no new Rust/C/unsafe change after sealing the runtime candidate.
The later kernel fix stays in Aether. Reuse unchanged actual-entry18/16 omission,
MAX/258-mutation/object/typed ABI/Clippy/format/legacy results; matching native
execution now supplies producer target evidence. Final local documentation/process
gate is selected for this handoff update; no unrelated host/native rerun.
The earlier pre-code simplicity/ownership/FFI review remains in the service
proposal and Aether OPENZFS-FEASIBILITY. No blanket standards/release conformance.


## UL-082 private activation preparation — 2026-10-20

Pre-code authority, ordering, failure/resource/FFI and simplicity review is in
FS-SERVICE-TRANSPORT and Aether OPENZFS-FEASIBILITY. Reuse the existing retained
ready bit rather than a control channel or supervisor framework. The wrapper
publishes after validated root and a checked userland UTC read, before the
64-byte greeting can block on a 32-byte queue. Failed publication never dispatches;
output failure latches, consuming teardown preserves both endpoint outcomes.
Exact live-instance observation is required even when a terminal bit stays set.
No new authority or time policy, heap/static, dependency, public ABI or PS adoption.

Selected focused checks pass: actual entry21/wrapper3, 21 compiling omissions,
strict host/native Rust and Clippy, C ABI/packed rejection/counters, existing
runtime18, three scalar consumer tests and three compiling consumer omissions.
Legacy non-bitcode bytes match; embedded LLVM bitcode differs, so no complete
object/LTO reproduction claim. The old sealed objects remain immutable inputs.
Initial missing-module/header-format/test/UTC-precondition issues and the
Rust-only legacy comparison are retained, not relabeled passes.

The actual 4,181-byte controller fails the unchanged 4 KiB linker ceiling.
A separate 8 KiB proposal is pending maintainer approval before any native
activation profile/admission. No native activation, operational executable,
shutdown, independent reviewer/reader, peak-memory or R1 acceptance is claimed.
The implementation agent performed this scoped review. Full native/host checkpoint
is deferred to the separately approved integration gate; no broad kernel changes.


## UL-082 activation qualification and package-name capacity stop — 2026-10-20

Exact58-member activation producer passes7-image/12-fresh-guest recovery matrix;
[qualified final-byte/host review](../../../docs/evidence/fs-activation-qualified-2026-10-20.json)
records the original EAGAIN assertion, bounded activation-only fixture repair,
semantic controls, unchanged old controllers and all output disposal. Owner source,
seals, released pins and current limits remain fixed. This is not independent
acceptance, operational executable or R1 completion.

Next package-path review identifies64-hex blob names versus the current16-byte
wire/mutation limit. The actual parser/policy rejects before effects. The separate
255/component510/rename proposal requires a maintainer decision; it reuses4096
scratch/framing, keeps all other workload/authority/memory/time/cleanup limits,
and changes no package format or sibling policy. Scope/tests/forbidden outcomes
are recorded in FS-SERVICE-TRANSPORT and Aether OPENZFS-FEASIBILITY. No code is
implemented without the decision. Operational entry/provisioning/shutdown,
directories/layout/metadata/loading/runner/packages/Zsh/sys-init remain.


## UL-082 approved separate name profile — implementation scope, 2026-10-20

Maintainer approved255-byte components/510 combined rename bytes. Requirement:
pkg-mgr needs64-hex blob names; the actual selected AF04 rejects them. Implement
separate fs_names/AFSRPC05/aether_fs_names_run with existing activation and9/96
native workload. Old code/seals/pins stay fixed; same4096 scratch reused, no new
memory/static/channel/authority/ABI26 operation or timeout. Complete padded name
body before effects; malformed framing consumes/stops, no reset/replay after
partial input, uncertain result or lost reply. Current owner/rights/epoch/token
and success-only retirement stay authoritative. Scope/schema/unsafe and test
selection are in Aether OPENZFS-FEASIBILITY approved section and transport proposal.
Actual entry/parser/policy/typed C mock, strict Rust/Clippy/format/ABI/object and
compiling omissions precede matched native fit/recovery. Missing target/independent
review stays missing; this does not close executable/provisioning/shutdown or R1.
Simplicity: reuse framed bodies instead of changing pkg format or building a name
broker. None of the old compatibility paths can be removed yet.


## UL-082 AF05 package-length producer qualified — 2026-10-20

Exact61-member AF05 now passes Aether's7-image/12-fresh-guest matrix on64-byte
names differing at the last byte. Full796/806 recover8192 bytes; lost/partial
788/798 empty, no replay. Original/new file/metadata/namespace/EOF/media/export/
drain/all cleanup and5473 balanced waits pass. Old seals/pins and baseline/
independent controllers stay exact; frozen inputs pass and owned trees disposed.
[Native receipt](../../../docs/evidence/fs-service-names-native-2026-10-20.json),
SHA25644125fdce33a0b06638e2a94e9ef281cfae768c0a3ab0c0ca48a83570353880d.
Entry29/wrapper3/26 omissions/legacy21/18/strict ABI and772 integration checks pass.
Every other resource/authority/workload/time/cleanup limit stays fixed. This is
producer evidence, not independent acceptance, operational executable or ISO.
Maximum255 is host/engine-contract coverage. The FFI still creates regular files
only and mutation policy is scoped to the provisioned root. Next operational
entry/resources/provisioning/shutdown and directory/hierarchy/layout/metadata/
loader/runner/package/Zsh/sys-init/TTY work remains; UL-082/M3/R1 stays open.
Do not reinterpret prior pending-native paragraphs as current STATE or lift any
bound from this result. No package-format workaround or RAM-only ISO.


## UL-082 delegated directories — 2026-10-20, implementation review

Requirement: package installation needs real directory hierarchies and mutations
relative to delegated parent handles. Aether's OPENZFS-FEASIBILITY operational
review defines the matching mkdir0700/empty-rmdir/directory-refresh C extension.
Implement separate fs_directories selection, retaining immutable AF05 and older
seals/pins. LOOKUP|MUTATE_DIR, trusted uid/gid and UTC remain mandatory. No raw
client object IDs, ambient path, widened rights, recursive deletion, symlink,
cross-directory rename, reset/replay or invented success. Refreshed parent
identity/type and every alias must agree; a mismatch permanently retires. Only
successful synced zero-staged namespace results may retire/reopen; context close
precedes reuse and original observer checks remain authoritative. Live directory
aliases prevent rmdir. Directory entry counts belong to the mutated parent,
never a refreshed unrelated root. Same name255/rename510/data4096, handles16,
sessions4, worker/channel/memory/time and9/96 native limits remain fixed.

Tests: actual policy+typed bridge nested create/write/rename/remove, mkdir/rmdir,
attenuation/peer/stale/alias/clock denial, corrupt refresh/result and failure/no
replay, strict no_std/unsafe/ABI/import/format checks. Native qualification must
separately prove real hierarchy, link/entry counts, ACL/metadata, complete file/
media, ordered export/drain and reclaim within fixed budgets. Host results are
not operational executable/sys-init or ISO acceptance. No published API or new
shared standard. Preserve failed receipts, remove owned generated outputs.

Simplicity: precreated directories cannot implement package mkdir/state/stage.
Reuse existing Owner tables and serialized bridge; add identity-checked refresh
and two typed mutations. No new service/allocator/path framework. Nothing removed
now because old consumers are still pinned. Real operational entry must propagate
service failures rather than fixture expected-error conversion. Admission close,
context/endpoints, ordered drain/export/block quiescence and native reclaim remain
separate obligations; an entry return does not discharge engine lifetime.


UL-082 directory implementation result:15 entry/3 wrapper/27 compiling omissions,
strict typed C/ABI/object/Clippy/format and18 legacy behavior tests pass. Scope is
AF06 plus exact67-member candidate, without old seal/pin changes. Active legacy
object bytes differ after source/panic-site changes; no byte-equality claim.
Aether785 checkpoint passes. First native preparation stopped before guests on
reader misclassification; actual requirements/map control and49 focused final
checks repair it. A fresh source-frozen complete native matrix remains required.
All finished host/first-preparation outputs disposed, compact failures retained.
The new namespace method shares the existing policy rather than duplicating it;
no new service/allocator/state table. Runtime/independent/R1 claims remain open.

### UL-082 kernel idle handoff status — 2026-10-20

Documentation-only reconciliation of Aether's exact native lifetime result and
remaining producer obligations. Sources/seals, authority and runtime unchanged;
no copied SDK, binary or evidence archive. STATE remains progress authority,
README/transport proposal route to it. Root794 host/159 Zig plus one approved
three-guest qualification are producer evidence; they are not independent
userland acceptance or an operational executable. Local quality/pin check selected
for these status edits; no repeated unchanged native suite.

### UL-082 launch owner before implementation — 2026-10-20

Requirement/authority/unsafe/cleanup/resource/test review is in Aether's
OPENZFS-FEASIBILITY, Launchable filesystem owner implementation review. One Rust
main consumes the existing AF06 producer and exact kernel-provisioned endpoints;
Aether owns engine/block calls. All limits/seals/pins stay fixed. A real failure
never becomes terminal0; startup closes unconsumed endpoints once, service owns
them after entry. Native stop/reclaim and independent disk recovery remain
separate from engine/export/provider/runtime flags. No sys-init/package policy
or generic framework. Simpler reuse of the test owner is unsafe because of its
expected-error normalization and fixed layout assertions. Reuse original calls
and typed ABI instead; retain old paths for existing consumers. Focused actual
Rust entry/FFI failures and semantic omissions, native object/typed header/strict
format/Clippy, actual C lifecycle/import stages, then resource-aware ELF link/intake.
No further120s attempt is authorized by the consumed one-off qualification.


### UL-082 launch owner implementation result — 2026-10-20

Implemented original BSD-2-Clause `launch-owner.rs` and typed host fault tests;
exact existing AF06 seal remains unchanged. Main imports the fixed trusted
provision, delegates native engine lifecycle to Aether and calls the actual sealed
entry. It preserves service failure/progress and separate cleanup stages; it does
not normalize negative fixture outcomes, infer readiness from entry or require a
fixed workload. Private borrow layout136/service72 is checked across C/Rust.
Read-only and many-request host cases, failed startup/endpoint ownership, invalid
bootstrap/context, false-zero/partial-cleanup/service errors and five compiling
omissions pass; the writer-close omission initially survived and exposed missing
test coverage, then failed after that case was added. Strict Rust1.98 native object,
Clippy, unsafe-operation lint and format pass. Aether links and checks the actual
ELF against its kernel parser, including the required TLS guard; its initial
embed-path and missing-TLS failures are retained. Native owner/sys-init and broad
uptime remain unrun coverage, not waived acceptance. Source remains in userland;
Aether's current sealed ELF is a dependency, not a per-run binary evidence bundle.

No shared/released pin, old library member, kernel grant or runtime quota changes.
The CLI/build and full bootstrap/partial-shutdown contract are maintained in Aether
NATIVE-C; userland README documents the owner and focused commands. No sys-init,
pkg-mgr or canonical standards modifications. Existing storage/SESSION composition
is explicitly rejected; a matched separate profile/resource budget and consuming
owner review are required. Metadata/promotion and persistent runner/packages/Zsh
remain active. The previous794-host/159-Zig kernel checkpoint is reused for unchanged
kernel/shared mechanism inputs after scoped review; affected owner/build/intake and
existing runtime/pair checks are selected here. Documentation adoption check remains
required; sandboxed first attempt could not create its owned build temp directory,
so the already-authorized sibling check is retried with the required sandbox access.


Final documentation adoption check passes: the authorized quality checker removes
its owned temporary process-test directory, then verifies Foundations25, Distribution30
and Experience14 pinned files/cases plus review snapshots/inventory. Runtime/source
reader/publication gates remain explicitly unrun. The linked ELF retains only the
original static-link LOCAL HIDDEN _DYNAMIC sentinel, not a dynamic loader/import.
No full archives or duplicate ELF directories remain. Further combined-profile
implementation waits for the explicit domain/channel/backing decision documented
in Aether; no existing runtime limit or released pin has changed.

## UL-082 private metadata binding review — 2026-10-21

Requirement: preserve the original engine's136-byte metadata record in Rust for
package inspection. The Aether-side plan is docs/OPENZFS-FEASIBILITY.md, section
“Metadata Rust binding and disk qualification plan”. This separate module does
not change AF06, existing sealed inputs, service rights, wire formats or defaults.

Apply O-01–05, I-01–06, E-01–07, CE/CR/TE and SE-01–05 through the existing local
process. Only an unsafe trusted engine owner can call read on a borrowed view and
resolved object/generation. No safe raw-object frontend, fabricated credentials,
partial error output, integer truncation, retained pointer/state or automatic
retry. Preserve high owner labels, special mode bits and signed seconds. Caller
retains/excludes conflicting SPA/view/dataset/property/export/teardown access.
The136-byte copied snapshot is not cross-call atomic or a POSIX stat contract.

No dependency or allocation is added. BSD-2-Clause original Rust, pinned1.98.0,
edition2024, warnings/unsafe-op warnings denied, no_std native panic=abort; host
Clippy/rustfmt plus actual C layout/error/edge-value and semantic omission tests.
Aether's separate read-only qualification retains30s/3000ticks,32MiB engine,
4KiB controller,3 generations/full file/media guards/21 cleanup boundaries.
Existing9-mutation/96-request service and all writer/authority limits stay fixed.

Simpler alternative: defer all metadata until a new wire variant. Insufficient
for qualifying this already-prepared engine prerequisite. Choose a small borrowed
module; no new protocol/owner/service/lifetime wrapper. None of the old sealed
paths can yet be removed. Client metadata adaptation, policy translation, chmod,
promotion, actual filesystem runner/Zsh/sys-init assembly remain separate work.

Run Aether tests/test_fs_metadata.py plus existing engine tests as relevant and
python3 -B docs/quality/check.py here. Freeze qualified inputs, retain all attempt
results/commands/tool hashes/short logs, remove owned generated output after joins.
Independent technical/reader acceptance remains pending; this record is a change
review, not owner sign-off, native acceptance or completion of UL-082/R1.

UL-082 metadata result2026-10-21: eight focused Aether host methods pass with
nine named compiling semantic omissions and two compiler negatives. Original
C/Rust layout/field/error controls, pinned Clippy/rustfmt and native object pass.
The separate Aether READ-only disk gate passes two metadata nodes/stale denial,
full file/hash/EOF, unchanged media and3 generations/21 cleanup boundaries;
generated outputs removed after VM join. Independent technical/reader acceptance
and metadata-capable operational service/backend/reply integration remain pending.
Aether STATE owns exact native/broad receipts; no duplicate binary/source archive.

## UL-007/081/082 ABI29 client candidate — 2026-10-21

Scoped pre-code review, exact contract and results are retained in
[the change evidence](../evidence/session-abi29-candidate-2026-10-21/review.md).
Explicit profile/framing and native identity observations avoid a numeric role
shift. Versioned startup symbols separate mixed application/runtime inputs.
New pure C17 decoder is strict/UBSan-tested with nine compiling semantic omissions;
retained inline-assembly runtime boundary receives native-object builds only.
Eight unchanged legacy object comparisons pass after retaining/fixing preparation
feature/header-order failures and an actual code-scheduling difference. Existing
legacy Boolean expressions remain intact. No new native link/fit/execution or
independent review is asserted; matched dispatcher, actual filesystem execution,
resource/lifetime and persistent shell/package/TTY acceptance remain open.

## UL-007/081/082 complete ABI29 client link — 2026-10-21

[Pre-code scope and assessment](../evidence/session-abi29-link-2026-10-21/review.md)
reuse the existing builder/runner/recipe, adding explicit four-compile selection
and actual45/8 link inventories. No kernel/supervisor policy or new builder stack.
Pinned runtime/musl fork/wait/rebind/helper builds and prebuilt CRT/libc/dash inputs
produce equal minimum/current ELFs; old ABI23/24 whole ELF identities remain.
Actual mixed links fail, resealed malformed recipes reject before effects, and
an omitted-memory link demonstrates why component admission remains mandatory.
Frozen kernel parser tests qualify initial73/24-page fit, not runtime/peak use.
The zero LOCAL HIDDEN _DYNAMIC sentinel is explicitly distinguished from a global
import/dynamic loader; an initial overly strict inspection and empty-directory
continuation failure remain preserved. Actual independent review remains pending.
Next filesystem FD/path/immutable loader and matched dispatcher/native witness
remain incomplete; no authority, lifetime, old seal or standards pin changes.

## UL-007/081/082 actual boot-parent correction — 2026-10-21

The [scoped pre-code review](../evidence/session-abi29-boot-parent-2026-10-21/review.md)
fixes a real consumer-discovered assumption: owner6 is generation0/PID7, rather
than14/21/28. Require7 and preserve supplied/native PPID equality, memory/PID,
roles/generations and copied-child parent validation. The actual old decoder
fails the positive regression; correction, denial/forgery controls and eleven
compiling guard omissions pass. Exact minimum/current linked clients and eight
legacy object pairs match; host parser/initial fit remains separate from native
execution/peak fit. New v2 seals preserve old incompatible inputs and evidence.
No kernel workaround, sibling code, new authority or lifecycle widening. Actual
independent consumer/native/reader review and full filesystem shell remain open.

## UL-007/081/082 read-only descriptions — 2026-10-21

[Scoped pre-code review](../evidence/filesystem-descriptors-2026-10-21/review.md)
implements a local descriptor/description split directly over the pinned actual
Owner rather than creating a backend/proxy framework. It requires one dedicated
context; it is not a live multi-client server wrapper. Independent/shared offsets,
capacity before effects, rights attenuation, error clearing, checked seek/read,
final alias close, per-FD cloexec and fail-stop cleanup have host controls. Native
generic-library type preparation is explicitly separate from executed/linked
runtime or peak-resource fit. First Clippy failure corrected without suppression;
all failures and subsequent semantic omissions retained. Actual AF07 transport,
fork/exec staging and native/independent acceptance remain incomplete. No old
source/seal, wire, supervisor, authority, lifetime or standards pin changes.

## UL-007/081/082 read-only AF07 client — 2026-10-21

Pre-code requirements, ownership/bounds/error/cleanup, test plan and simplicity
answers: [review](../evidence/filesystem-af07-client-2026-10-21/review.md). Reuse
existing sealed Channel/Framed/service; no alternate live Owner/SPA or changed
wire/authority/default/pin. Eleven host tests/eight compiling omissions pass
under actual minimum/current Python, strict Rust/Clippy/format and identical
native generic-library builds. No native execution/fit/security conformance.
Implementation-agent technical review only; independent reader/affected-owner
integration acceptance remains pending. Source-only delivery and retained failures
are in [evidence](../evidence/filesystem-af07-client-2026-10-21/README.md).
Next transport-backed shared FDs, process/path/binding/immutable exec contract and
matching sys-init/Aether native lifecycle. UL-007/081/082/M3/R1 remain incomplete.

## UL-007/081/082 shared transport-backed descriptions — 2026-10-21

[Pre-code review](../evidence/filesystem-remote-fds-2026-10-21/review.md) records
bounds/authority/error/cleanup and simplicity: one common algorithm for two actual
adapters, rather than two offset/lifetime implementations. Remote owns a fresh
client, creates no Owner/SPA and preserves both local close outcomes. Client abort
sends nothing; immutable old candidates/wires/pins stay fixed. Internal maintained
Failure::Policy becomes Source; original error identities remain exact.

Actual minimum/current Python client/local/remote12/12/8 tests and8/8/11 controls,
strict Rust/default Clippy/format and identical generic native libraries pass.
[Evidence](../evidence/filesystem-remote-fds-2026-10-21/README.md) retains initial
migration/unused-import failures and surviving zeroing omission before stronger
dirty-buffer assertions. No native execution/fit or invented review sign-off.
Implementation-agent technical review only. Authenticated process/path/binding,
fork/failed-exec/immutable image and full dispatcher/native acceptance remain
open in UL-007/081/082/M3/R1; independent owner/reader review still pending.

## UL-007/081/082 process descriptor views — 2026-10-21

[Pre-code review](../evidence/filesystem-process-fds-2026-10-21/review.md) covers
trusted after-admission/copy/settlement hooks,13 shared descriptions/four views,
exact keys/generation history, shared offsets/independent flags and all-view
last-close. Reuse pinned sys-init canonical identity code, existing AF07 client
and one descriptor algorithm. Canonical labels are not native authority; no
native admission/copy/reclaim or false failed-exec success. No old wire/pin/owner
or quota change. Source-only/native generic preparation needs concrete native fit.

18 process-profile/eight controls, local12/eight and remote8/eleven pass under
actual minimum/current Python; strict Rust/default Clippy/format and identical
per-suite native libraries pass. Initial extraction/test lint issues and strict
mutation-oracle attempts retained. Redundant epoch comparison removed in favor
of full stored-key equality; controls now test that real membership boundary.
Implementation-agent technical assessment only; independent owner/reader and
exact process/path/immutable exec/dispatcher/native acceptance remain pending.

## UL-007/081/082 AEFD0001 file RPC — 2026-10-21

[Pre-code review](../evidence/filesystem-fd-wire-2026-10-21/review.md) records distinct
file-only wire, trusted key binding, generation/sequence/header/body validation,
caller-owned workspace and pending reply/Drop/no-replay ownership. All opcodes
validate current process before effects/replies; persistent pending state covers
forgotten guards. No old bootstrap/console/pipe/exec frames or native profile changed.
The actual C codec is pure encoding/validation, not authority or native transport.

9 host/eight semantic omissions, C/Rust exchanges10, C header corruptions80/body
boundaries and borrow controls pass on actual minimum/current Python. Current
process18/eight rerun; strict Rust/Clippy/format/C17/UBSan and identical generic
native/wire bytes pass. Source v1 stale-unsupported defect remains superseded;
v2 corrected runtime and v3 expanded qualification remain separately sealed.
All setup/mutation-target failures and preceding guard versions retained. Review
by implementing agent only; affected-owner/reader, facade/native fit/authentication/
copy/immutable exec and full UL-007/081/082/M3/R1 remain incomplete.


## UL-007/081/082 C file-client transport — 2026-10-21

[Plan/review](../evidence/filesystem-fd-client-2026-10-21/review.md) covers trusted
C callback authority/lifetimes, short transfers/waits, bounded whole exchange,
exact shapes, sequence, complete output publication and once-only raw retirement.
Abort clears/releases borrowed storage before calling external cleanup. No libc
interposition, shell wire selection, native generation/quota or sibling change.

Minimum/current Python each pass1631 schedules/seven assertion-specific omissions,
strict C17/format/UBSan; exact prior wire exchanges and pinned host inputs retained.
Initial mutation-target mismatch and minimum missing-lzma setup preserved; plain
fixture copies retain original hashes. Implementing-agent technical review only;
independent owner/reader, actual facade/dispatcher selection, native fit/execution
and immutable exec/failed-exec remain open. Full UL/M3/R1 not complete.


## UL-007/081/082 typed file facade/live host exchange — 2026-10-21

[Plan/review](../evidence/filesystem-fd-facade-2026-10-21/review.md) records typed
private-errno C operations, unchanged caller output on failed/short read, trusted
C lifetimes and explicit file-only context. Actual host pipes connect the selected
C transport to the real unchanged Rust handler/process/AF07 policy with synthetic
storage; observed C child exit and source/request/cleanup counters are independent
oracles. No libc interposition, native engine/endpoint or shell route selection.

Minimum/current each pass74 live cases/six compiling semantic omissions, strict
Rust/Clippy/format/unsafe denial and C17 diagnostics/format/UBSan. Module-path
preparation error and explicit EOF backend-count oracle correction retained.
Source/runtime dependencies unchanged; independent owner/reader, matched shell
FD routing/dispatcher/native copy/immutable exec and full fit/runtime acceptance
remain open. Implementing-agent technical review only; UL/M3/R1 not complete.


## UL-007/081/082 tagged startup FD proposal — 2026-10-21

[Plan/review](../evidence/filesystem-fd-bindings-2026-10-21/review.md) covers the
file3/pipe3 collision, proposed fixed tagged snapshot, output publication, shape/
generation/uniqueness rules and pure class-preserving immutable lookup. Reuse
existing word codec/table geometry; no native authority, I/O/lifecycle, extra live
ledger, selected shell profile or sys-init implementation/API acceptance.

Minimum/current each pass65951 host cases/five compiling assertion-specific
omissions, C17 strict warnings/format/UBSan; all exact inputs/attempts retained.
Existing facade/live-service evidence reused only for unchanged original scope.
Implementing-agent technical review only; consuming-owner/reader reconciliation,
actual shell table/routing/mutations, native copy/failed-exec/immutable exec and
complete fit/dispatcher/runtime acceptance remain open. Full UL/M3/R1 incomplete.


## UL-007/081/082 tagged read dispatcher — 2026-10-21

[Plan/review](../evidence/filesystem-fd-routing-2026-10-21/review.md) covers borrowed
immutable table, source-class dispatch/no fallback, private workspace publication,
known semantic versus unknown stream results and file-only local retirement.
Actual stream/native settlement and authority remain trusted owner obligations.
No new live FD ledger, selected shell/mutations or native API change.

Minimum/current pass74 live host file-path cases/13 synthetic stream modes per
child/six assertion-specific compiling omissions; strict C17/UBSan/format and
unchanged Rust/Clippy/unsafe checks. Initial fixture strict assertion diagnostics
retained/corrected without suppressions or runtime-policy changes. Independent
owner/reader, selected startup/table/actual streams/mutations, native copy/failed
exec/immutable admission and full fit/dispatcher/runtime remain open.

Final routing receipt review corrected a checker flag initialized before live
launch; failed compile actually executed no live server. Preserved original record
and explicit disposition, reran both interpreters, kept production/candidate bytes
unchanged. Evidence summary selects final corrected-checker runs.


## UL-007/081/082 tagged table file operations — 2026-10-21

[Plan/review](../evidence/filesystem-fd-table-2026-10-21/review.md) covers one-map
logical/source allocation, true duplicate/final-close semantics, confirmed flag/
close commits, unknown-result preservation and conflicting-selector retirement
without unsafe rollback. No extra ledger/native authority or successful stream
no-op. Logical seek and local dup-full boundary added before final qualification.

Minimum/current pass269 live C/Rust host cases/six assertion-specific omissions;
strict C17/UBSan/format and Rust/Clippy/unsafe checks. All six passing runs across three scope stages
and intentional failures retained. Implementing-agent review only; independent
owner/reader, selected startup/shell, actual streams/mutations, native copy/failed
exec/immutable image authority and full fit/dispatcher/runtime acceptance open.


## UL-007/081/082 mixed stream aliases and observed close — 2026-10-21

[Plan/review](../evidence/filesystem-fd-streams-2026-10-21/review.md) covers one-map
stream aliases, independent C cloexec flags, class-aware final-close scan and
explicit complete/consumed/status outcomes. Known consumed error clears metadata;
unknown retires file admission with no inferred stream cleanup or replay. File
entries delegate to the unchanged source policy. No native grant duplication,
pipe creation/write, destructive exec, source/profile/SDK or sibling change.

Minimum/current each pass269 live C/Rust file cases/fourteen host pipe/completion
scenarios per child/six compiling omissions; strict C17/format/UBSan and unchanged
Rust/Clippy/format/unsafe checks. Initial control diagnostic mismatch retained;
checker-only correction followed by both interpreter reruns. Implementing-agent
technical review only. Owner/reader, actual native adapters and selected startup/
shell, native copy/failed exec/immutable image authority and whole fit/dispatcher/
runtime acceptance remain open; full UL/M3/R1 incomplete.


## UL-007/081/082 tagged stream output — 2026-10-21

[Plan/review](../evidence/filesystem-fd-write-2026-10-21/review.md) covers explicit
class dispatch, read-only file rejection, staged const input, known short/zero/
error progress and unknown physical output without replay. Same map/workspace;
no new table, runtime dependency, native grant, retry loop, pipe creation, wire
opcode or selected shell. Actual stream deadlines/cleanup stay owner-managed.

Minimum/current each pass18 output+unchanged14 stream scenarios per child,
269 live C/Rust file cases/six assertion-specific compiling omissions; strict
C17/format/UBSan and unchanged Rust/Clippy/format/unsafe checks. Earlier successful
scope retained; final fixture adds healthy-error continuation and precise stale
retirement control. Implementing-agent technical review only; owner/reader, actual
native adapters/selected shell, copy/failed exec/immutable image authority and
complete dispatcher/fit/runtime remain open. Full UL/M3/R1 incomplete.


## UL-007/081/082 paired pipe publication — 2026-10-21

[Plan/review](../evidence/filesystem-fd-pipe-2026-10-21/review.md) covers two-slot
preflight, actual source observation, ordered unused pair validation, class-aware
collision checks and paired map/output publication. Known errors preserve live
admission; unknown/collision preserves state and retires without retry/unsafe
rollback. No new ledger, source authority, wire opcode or native generation reset.

Minimum/current each pass22 creation+unchanged18 output/14 lifetime scenarios per
child,269 live C/Rust file cases/six compiling omissions; strict C17/format/UBSan
and Rust/Clippy/format/unsafe checks. Three prior passing19-case attempts and one
preparation-script failure disposition retained. Implementing-agent review only;
actual native adapters, coherent shell/startup/table/redirection, owner/reader,
copy/failed exec/immutable image authority and complete fit/dispatcher/runtime
remain open; full UL/M3/R1 incomplete. No sibling change or native readiness claim.


## UL-007/081/082 chosen-target stream replacement — 2026-10-21

[Plan/review](../evidence/filesystem-fd-replace-2026-10-21/review.md) covers stream
redirection, self/distinct flags, full-table aliasing and close outcome publication.
FILE crossings reject before effects; known consumed error leaves a hole, unknown
preserves map/retired admission. This is an explicit subset, not atomic POSIX dup2.
No extra ledger, native grant, temporary remote FD or new runtime dependency.

Minimum/current each pass19 replacement+unchanged22 creation/18 output/14 lifetime
scenarios per child,269 live file cases/six compiling omissions; strict C17/format/
UBSan and Rust/Clippy/format/unsafe checks. Initial18-case passing scope retained;
non-mutating patch-context failure recorded, final reruns select strengthened tests.
Implementing-agent review only; FILE/full replacement, actual native adapters,
selected shell/startup, owner/reader, copy/failed exec/immutable image authority and
full fit/dispatcher/runtime remain open. Full UL/M3/R1 incomplete.


## UL-007/081/082 descriptor integration batch — 2026-10-21

[Plan/review](../evidence/filesystem-fd-session-2026-10-21/review.md) groups startup,
one-context operations/flags/seek, inert full/cloexec projection and terminal cached
finish reporting. Borrow one map/client; no second ledger or native settlement
claim. Invalid startup publishes nothing; unknown stops close replay, both raw
transport errors and known leftovers remain visible. FILE replacement still -38.

Minimum/current each pass15 integrated+73 predecessor host scenarios per child,
269 live file cases/eight assertion-specific controls. Strict C17/format/UBSan and
Rust/Clippy/format/unsafe checks. Eight freestanding ELF x86-64 objects/relocatable
link,217 pinned header inputs, four explicit memory imports/41 static frames/max264
qualify build only. Two failures (mutation match/import expectation) plus earlier
six-control passes retained. Saved receipt/cache/seek controls strengthened before
final reruns. Consolidated repetitive README/architecture intros; module/evidence
contracts remain. Implementing-agent review only; owner/reader/full FILE/native
adapter/selected shell/copy/immutable/whole-fit/dispatcher/runtime gates stay open.


## UL-007/081/082 source-backed file/stream redirection batch — 2026-10-21

[Plan/review](../evidence/filesystem-fd-redirect-2026-10-21/review.md) groups actual
remote prepare, all-class target close/publication, rollback, unresolved receipts
and session entry. No new wire/Rust source policy/ledger; known failures clean only
confirmed fresh descriptors while live, unknown/collision never replay/rollback.
Remote capacity and consumed-target-hole limits are explicit; not atomic dup2.

Minimum/current pass482 live C/Rust cases+88 prior host scenarios per child/eight
compiling omissions;192 lost reply headers span all phases. Strict C17/UBSan/format
and Rust/Clippy/unsafe checks. Nine x86-64 objects/relocatable link,43 static frames/
max264 and exact217-header prior pin are build evidence only. Three passing attempts
retained; final checker strengthens header-set equality, production unchanged.
Implementing-agent review only; owner/reader, native adapters/linked shell/startup,
immutable copy/exec/failed-exec/full fit/dispatcher/runtime remain open, UL/M3/R1
incomplete. Prior stream-only replace API remains backward-compatible.

## UL-007/081/082 native descriptor adapter batch — 2026-10-22

[Pre-code plan and technical review](../evidence/filesystem-fd-native-2026-10-22/review.md)
groups native channel/stream/pipe adapters, generation history, once-only transport
close and whole-operation signal mask. No startup wire, greeting consumer, runtime
dependency or second logical ledger. Unknown source effects remain explicit; native
wait duration/settlement and coherent shell/owner composition remain unqualified.

Actual minimum/current Python qualification and preserved attempts are linked from
[the evidence](../evidence/filesystem-fd-native-2026-10-22/README.md). Implementing-
agent review only; independent owner/reader and full UL/M3/R1 gates remain open.

## UL-007/081/082 placed descriptor context batch — 2026-10-22

[Pre-code plan/review](../evidence/filesystem-fd-context-2026-10-22/review.md) groups
startup table/source cross-validation, context/workspace borrows, every-operation
masking and cached terminal reporting. Reuse exact native48/session/redirection
algorithms; no new wire, greeting, libc interposition or second logical ledger.
Negative controls drove removal of a redundant source check; missing/orphan cases
now test both directions of the single presence comparison. Full native startup/
shell/copy/immutable/failed-exec/placement/dispatcher integration remains open.

Actual qualification and retained failed/passing attempts are in
[the evidence](../evidence/filesystem-fd-context-2026-10-22/README.md). Implementing-
agent technical review only, independent owner/reader pending. Full UL/M3/R1 open.

## UL-007/081/082 single-consumer startup batch — 2026-10-22

[Pre-code plan/review](../evidence/filesystem-fd-startup-2026-10-22/review.md) groups
explicit304-byte owner proposal, native identity observations, sole consumer,
context admission/publication and terminal raw channel cleanup. Reuses pinned
identity/context/native implementations; no fallback/greeting competitor, shell
selection, allocation, new source authority or second logical table. Early16-byte
header rejection avoids waiting for an incompatible producer's nonexistent body.

[Evidence](../evidence/filesystem-fd-startup-2026-10-22/README.md) retains actual
minimum/current qualification and all attempts. Implementing-agent technical review
only; owner proposal acceptance/reader/full linked shell/copy/immutable/fit/native
integration remain open. Full UL/M3/R1 not complete; no sibling implementation.

## UL-007/081/082 libc FD / complete-shell link boundary — 2026-10-22

[Plan/review](../evidence/filesystem-fd-libc-2026-10-22/review.md) groups actual FD
symbols/hook, errno/variadic/bounds behavior, BSS startup context, old32-byte wait
and terminal exit/application entry. Public dup2 remains explicitly unsupported;
structured receipt redirect does not imply atomic POSIX replacement. Complete
pinned dash/public-fork link isolates only __aether_fork_stage. A matching128-map
native descriptor-copy/child-rebind transaction is absent; no fallback or stub.

[Evidence](../evidence/filesystem-fd-libc-2026-10-22/README.md) retains all attempts,
actual current/minimum qualification and concrete linker block. Implementing-agent
review only; owner/reader/native/full fit/UL/M3/R1 remain incomplete. Expected link
failure is a scoped boundary observation, not a passing complete-shell build.

## UL-007/081/082 tagged fork owner-status recheck — 2026-10-22

Documentation-only refinement after sys-init Decision0201. Read-only source hashes
and actual implementing-agent review are in docs/evidence/tagged-fork-owner-status-2026-10-22/.
Current kernel copy clears parent frozen before the library's required frozen
local-clone window completes. BG-069 agreement/BG-070 implementation are still
needed; no wire/precondition/child transition is selected here. No runtime or
source pins change; prior evidence is preserved. Risk is overstating readiness:
STATE explicitly retains exact fork-stage/full-native block. Applicable I-01/I-03,
E-04/E-05/E-08 and documentation/testing evidence clauses. Quality and diff checks
recorded with this review; affected runtime tests unnecessary for prose-only work.
Owner agreement and independent reader review remain pending; no UL completion.

## UL-007/081/082 serialized file inheritance v1 — 2026-10-22 plan

Requirement: resolve userland's local frozen-parent composition obstacle identified
by sys-init0201/BG-069 without selecting sys-init's wire or native dispatcher.
Add a separate versioned synchronous copy callback API to ProcessFiles: exclusive
mutable ownership spans preflight, callback and local clone. Existing frozen
inherited_child contract remains unchanged. Native authority/token/channel/stream
exclusion and matching child transition remain dispatcher obligations; labels do
not authorize copy. Source remains one AF07 ledger; no new fields/heap/handles.
Before callback validate parent/target/generation/capacity. Confirmed observation
must match reserved target and actual parent. Known refusal preserves file state;
unknown, unexpected confirmed child or callback unwind retires admission without
claiming native settlement. Guard Drop closes the uncertainty gap on host unwind.

Simpler alternative: relax the existing method's frozen precondition in prose.
Insufficient: callers could interleave FD mutations between copy and local clone.
Borrow Rust's existing exclusive ownership for this bounded local sequence; shared
validation avoids duplicate clone policy. No generic transaction framework, kernel
change, extra ledger or accepted path removal. Independent owner agreement pending.

Tests planned: actual Rust service/ProcessFiles fixture schedules queued parent
close/open/flags/read after copy; shared offsets/last close, all child slots/full
FD capacity, preflight no callback, refusal preserves parent/generation, unknown
and mismatched confirmation retire without replay, panic guard. Compile-fail
callback reentry proves borrow exclusion (not native synchronization). Retain old
18 tests/eight controls; add semantic omissions for retirement/target validation.
Strict Rust2021, rustfmt/default Clippy/-Funsafe-code, host tests and generic
x86_64-unknown-none rlib. No native/link claim. Actual minimum/current Python on
checker, local quality and whitespace. Preserve every attempt and pin sources,
tools and dependencies before execution; no sibling edits/messages. Evidence and
follow-ons recorded before any completion claim. Owner/reader review pending.

Actual review/results:26 process-profile host tests/ten compiling semantic omissions
and actual borrow-reentry compile rejection pass on Python3.14.7/3.10.21. Initial
passing internal-only qualifications omitted visibility of callback/result types;
review found the private-module export gap. Added explicit re-exports and external
no_std host/target consumers; both final qualifications pass matching sources.
Strict Rust2021/rustfmt/default Clippy/unsafe denial and generic native rlib pass.
Queued parent close/reopen applies after publication, shares retained descriptions
without retargeting child bindings. Refusal consumes no generation; unknown,
unexpected confirmation and unwind close admission with no fake native settlement.
No native synchronization, target monomorphized size/stack/fit or complete link
claim. Old process/libc evidence and source candidates verify unchanged. Evidence:
docs/evidence/filesystem-serialized-copy-2026-10-22/. Owner agreement/full staging/
child transition and independent reader remain pending; UL/M3/R1 remain open.

## UL-007/081/082 AEFORK01 frame qualification — 2026-10-22 plan

Aether now selects unchanged native copy plus serialized owner admission and
proposes exact304/32-byte frames. Implement only pure userland encode/validate,
sequence exhaustion and parent/ready correlation, with no new opcode, native call,
context reset or selected dispatcher. Pin exact Aether contract excerpt before
implementation. Existing startup identity/map/native-source validators provide
body checks; no duplicate file/source policy or ledger. Caller owns immutable
capture under the whole guard, authenticated endpoints, sequence lifetime and
unknown no-replay. Syntax/labels do not grant authority or prove child readiness.

Tests: all prefixes/extra sizes, each header/reserved byte, identity/native
observation mismatch, map/source/history correspondence, cloexec preservation,
sequence0/stale/wrap/exhaustion, parent native-return/owner disposition agreement,
private errno and canonical child PID boundaries, ready magic/sequence/PID/tail,
output preservation/clearing and deterministic byte fixtures. Strict C17/format/
UBSan, target freestanding object/import/stack-frame inspection; no native or
complete-shell execution. Actual minimum/current Python and pinned tool/dependency/
header closure, bounded owned execution and retained failed/passing attempts.

Simplicity: a successful fork stub is insufficient; a generic framing/transport
framework is unnecessary. Reuse existing validators and small plain C functions,
with caller-supplied304/32 buffers and a single monotonic counter. No allocation,
second context/ledger or old API removal. Native grant/auxv repair, armed child
constructor/stage, stream gate and matching sys-init wire/transaction remain open.
No sibling edit/message or affected-owner acceptance is authorized or inferred.

Actual implementation review/results:5847 pure C boundary cases/eight compiling
omissions pass on final minimum/current interpreters. Two earlier5099/six passes
predate child correspondence; one expanded attempt failed when an omission
survived malformed-only coverage. Added valid changed-cloexec/file-selector/extra-
FD cases, preserving production checks. Exact source-label equality is a proposed
owner relationship, not authority. Pure frame checks do not construct a context,
repair TLS/auxv, allocate grants or prove native readiness. All attempts/checker/
source/tool/process logs retained. C17/format/UBSan and target two-object ELF64
relocatable link/imports/static frames pass. Independent owner/reader, armed stage/
constructor, matching sys-init selection/composition/full native/UL gates pending.

## UL-007/081/082 armed fork stage/child constructor — 2026-10-22 plan

User explicitly requests armed stage/constructor through next concrete block.
Read current Aether ordering/rebind contract and pinned copy_rebind source. Add
one opt-in aggregate containing the existing single boot object plus compact arm
metadata. Reuse boot scratch304 for parent request/child greeting and child's own
workspace prefix for inert retained request after quarantine; no second ledger,
allocator or automatic4096/304-byte frame. Keep old startup API/bytes and default
bindings; conditional fork bindings use the new aggregate. One arm/sequence per
parent channel generation; only shell1 can originate. Whole context guard covers
live snapshot/send/park/correlated parent disposition. Known refusal preserves
parent state; unknown no replay/fail-stop. Child quarantines inherited context
before callbacks, validates actual grants/PID/PPID and pinned TLS/auxv rebind, then
reads one fresh greeting, validates exact fork correspondence and reconstructs
private pointers only after native ownership validation. No inherited leave/close.
Ready send precedes child return through upstream __post_Fork; no duplicate TID
repair. New-channel failure closes once with raw receipts and requires fail-stop.

Simplicity: reuse native adapters, frame validators, context initializer and pinned
musl rebind, not a process framework/second startup ledger. Explicit state guards
are necessary for one-shot quarantine and unknown outcomes; remove no old path.
Tests include real helper logic with host-injected native calls/rebind observations,
all child greeting/ready prefixes, guard/reentry/identity/grant/TLS mismatch,
known refusal/parent preservation, unknown/no replay, child pointer reconstruction,
read/FD continuation and real exit fail-stop witnesses where relevant. Preserve
prior5847/eight frame controls and78 libc scenarios; add semantic omissions at arm/
child boundary. Strict C17/format/UBSan, target objects/static frames/BSS, actual
complete pinned dash/CRT/libc/public-fork/copy_rebind link without stubs. Host and
link evidence do not prove native scheduler/owner gate or full resource fit.
Pin all inputs/tools/SDK before consumption, run minimum/current Python and local
quality, preserve every attempt and archive/readback exact owned roots before
removal. No sibling edit/message, guest, default/profile/quota/release-pin change.
Owner matching wire/source/gate/readiness and native acceptance remain separate.

Actual results/review: final1008 stage cases/seven semantic omissions plus5847
frame/78 default libc cases pass on minimum/current Python. Real native-entry C
body host tests inject hardware/auxv/rebind boundaries, preserve errno and observe
actual exit114/116/125; private host fork preserves parent aggregate byte state.
No int81, native TLS layout or owner gate execution is inferred.20 target units,
119 static frames/max664 and5040/4952 optional/default BSS; actual native park and
pinned rebind/no double TID repair verified. Full pinned shell links; static ELF
has63 PT_LOAD pages/NX/no WX/no dynamic binding or relocations. Exact inherited
zero LOCAL HIDDEN UND _DYNAMIC is checked against baseline, not ignored imports.
Initial setup/fixture/control-preparation/static-symbol-check failures retained.
Final review explicitly invalidates transferred temporary guard metadata and adds
that omission. No production warning suppression or success stub. Native transaction
selection, full fit and matching BG-069/BG-070 owner implementation/readiness/
settlement/native witnesses remain open. Scope/reviews/evidence in the dated
fork-stage packet; independent owner/reader and all full UL/M3/R1 gates pending.

## UL-007/081/082 authoritative file view v1 — 2026-10-22

Pre-code scope/authority/error/bounds/simplicity and validation review:
[review](../evidence/filesystem-file-view-2026-10-22/review.md).
Two pure u16 masks come from the sole private descriptor array; bit n=remote FD n.
No mirror/source/native effects or parent repair. Exact active opaque key required;
owner compares both complete masks while gate remains exclusive through copy.
31 actual process tests/13 controls, reentry compile denial, public host/native
library consumers and default remote regression pass. Initial process pass retained;
private helper then gated to process profile before final min/current/default runs,
preventing unused private code in baseline builds. No new suppressions.
Review by implementation agent; independent owner/reader pending. Full UL/M3/R1,
consuming pre-copy enforcement, actual streams/native transaction and fit remain.

## UL-007/081/082 real TLS relink — 2026-10-22

[Pre-code review](../evidence/filesystem-fork-tls-2026-10-22/review.md) records actual
Aether no-TLS denial, scope, lifetime/error/resource/simplicity and test selection.
Restore a live checked initialized four-byte C17 TLS canary in the opt-in module;
no production reset, fake header, old runtime or loader weakening. Initial greeting
and native fork/rebind paths validate without changing grants/error contracts.
1010 stage/nine compiling controls, frame5847, default78/opt-in78 libc scenarios
pass on actual minimum/current Python; C17/format/UBSan and complete link match.
Actual pinned unchanged Aether ELF parser accepts corrected shell under default
limits; old image and malformed TLS/WX remain denied, seven Zig tests total.
One test harness primitive-name compile failure is retained, corrected in our
helper only; initial successful C/link checks were not native acceptance.
Source review by implementation agent; affected-owner/reader acceptance pending.
Generic parser79-page accounting is not whole peak fit or native execution. Full
UL-007/082/M3/R1 and matching actual owner/native witnesses remain open.

## UL-007/081/082 file-view consumer status intake — 2026-10-22

[Scoped review](../evidence/filesystem-file-view-consumer-2026-10-22/review.md)
verifies every declared sys-init0203 evidence hash/size and exact file-view18 seal.
Update STATE because BG-071 is locally complete; full BG-069/070/native acceptance
is not. Documentation/evidence only; no source or test behavior changes, so no
unchanged experiment replay. Local quality required. Implementation-agent review;
owner/reader and full UL/M3/R1 remain open.

## UL-007/081/082 mapped FILE initialization — 2026-10-22

Pre-code requirement, unsafe/partial-failure and simplicity review is in
[FS-BROKER-INIT](../proposals/FS-BROKER-INIT.md). The existing by-value constructor
was measured beyond the one-page stack. Field projection initializes the same
private ledger/source in final storage, removing aggregate copies without a new
allocator, ledger, service or stack. One common greeting/cleanup path preserves
old APIs and once-only actual endpoint results. Default still denies unsafe code;
only the explicit initialization candidate admits documented projection blocks.

35 producer tests/15 compiling semantic controls and26 consuming owner tests pass;
default client/process regressions remain. Nonzero backing, all empty view records,
malformed/lost/wrong-epoch greeting, epoch0, once-only close/drop, mapped workspace
separation and stream drop on nested failure are covered. Strict tool/source hashes
and attempted alternatives are in the root system evidence. The selected source
is restored exactly to passing qualification hashes after the larger typed-array
comparison. Native code16544/16384 still fails fit, so no VM or full peak-stack
claim. Unsafe review is by the implementing agent; independent review is pending.

2026-10-23 explicit path-wire continuation: FS-ROOT-PATHS pre-code scope defines
AEFP0001, matching compile-time dependency selection and no fallback.11/10 actual
selected/default handler tests/eight compiling controls per selection pass; C17/
UBSan exact codec/C-Rust-C checks and native libraries pass. Existing component
wire/default/runtime grants unchanged. Implementation-agent technical review;
independent/native owner fit and minimum-Python execution pending. No new unsafe
boundary; caller-valid C ranges retain the existing borrowed codec obligations.

2026-10-23 path-owner/read-probe continuation: sys-init0221 records pre-code
requirements, unchanged authority/resource/unsafe/cleanup contracts and explicit
version propagation. Actual complete owner40640 code/7504 resident/8000 conservative
stack fits unchanged49152/8192/8184 limits. Two initial C mock failures remain
failed and retained; corrected bindings and ten actual fixed-helper outcomes pass.
Only current Python executed; source-matched native sequence/independent review
pending. Kernel/runtime ABI unchanged; path strings never mint home/system rights.

2026-10-23 exact-target FILE alias foundation: FS-FILE-REPLACE records pre-code
requirement, security/cleanup/capacity/simplicity/test selection.41/42 selected/path
cases and19 compiling semantic controls each pass with real sealed AF07 service
and strict host/target Rust checks. No unsafe, fields, quota/wire/C/libc/kernel
change. Initial fixture unused-field/duplicate-module failures remain failed;
reuse the existing fixture and inspect real storage. Technical review by the
implementation agent; independent/native whole-fit/public dup2 acceptance pending.
A separate16-alias proposal measures only actual type geometry (delta24 bytes),
retains13 descriptions/16 handles and is not implemented pending disposition.


## UL-007/081/082 approved16-slot FILE ledger —2026-10-23

Maintainer approval, pre-code contract, O/I/E and SE-01–05/security/resource/test
review are recorded in FS-FILE-REPLACE. Split alias geometry from the13-description
pool, reusing the actual reference scan/offset/retirement ledger. A spare-alias
workaround cannot support full mixed C16/FILE13 tables; no reference counters,
second source, handles, generic VFS or new authority are needed. No existing
qualified compatibility path is removed yet. Audit in-place initialization against
each actual array, not their formerly shared length. New view selectors0–2 do not
grant console rights; old protocol consumers are compile-time fenced before effects.

15 actual-entry cases/21 compiling controls each with/without paths pass, plus
old41/42 and19, old FILE protocol10/11 andeight, strict Rustfmt/Clippy/host/native
libraries and target layout assertions. Concrete test-Channel ProcessFiles adds24
bytes; complete selected owner code/data/stack fit still pending within existing
budgets. Four harness failures retained;11 owned trees removed. No new unsafe
boundary, fields, heap, dependency, pin, quota (except the explicitly approved
alias count), wire/native/C map/public dup2 selection. Current Python3.14.7 only;
minimum runner missing. Technical review by implementation agent; independent/
native consumer/owner acceptance remains open. Root STATE records next integration.


## UL-007/081/082 matched FILE/startup/public dup2 —2026-10-23

Pre-code O/I/E, bounds/authority/ownership/concurrency/error/unsafe/resource/test
contract and SE-01–05 review are in FS-FILE-REPLACE. Reuse one bounded ledger,
exact-target opcode and existing local mask/guard; spare-only replacement fails
at full capacity, while a second transaction service/cap pool is unnecessary.
No qualified compatibility path is removed yet. New explicit versions fence old
selectors/consumers; low FILE selectors never imply console rights. Known failure
preserves victim; unknown reply/close/cleanup actually exits public process141.
No new fields, unsafe/FFI boundary, allocator, authority, dependency or other limit.

Actual C/Rust/C, mixed/private/public errno/fail-stop, inherited full16 views,
startup/fork/exec/readiness/export and complete shell/helper/owner checks pass;
old regressions remain. Full owner41360/7528/7992 fits existing limits. Six harness
failures remain retained without suppressed warnings or weakened semantic gates.
Private inputs refreshed after source-hash drift; engine/activation executable
bytes exact. Bounded native probe has19 host outcomes; images/receipt prepared,
no VM. Generated host trees are disposed after compact readback; only pending
images/current dependencies remain. Current Python only; minimum/independent/native
coverage remains open. Implementation-agent technical review; no release sign-off.

## UL-007/081/082 directory-anchored path foundation —2026-10-23

FS-ROOT-PATHS records the pre-code requirement, forbidden root fallback/escape/
borrowed-base close/rights inflation, lifetime/cleanup/resource/simplicity review
and focused test selection. Reuse the existing rolling client walk for retained
service directories as the next real-CWD foundation; no new protocol, policy,
Client field, unsafe boundary, dependency, authority or native profile selection.
Current complete native dup2 witness remains frozen-source scoped. Root STATE
owns integration; whole-owner fit and process CWD/home/Zsh acceptance are separate.

Focused directory client30/13 and descriptor9/8 tests, eight compiling omissions,
actual selected FILE protocol15/ten controls and strict host/target checks pass.
Layouts unchanged; no new VM or complete-owner claim. Two harness attempts remain
failed in the linked compact evidence, corrected without runtime check changes.
Technical review by implementation agent only; independent/minimum runner remain
open. Current native pins/witness keep their exact frozen bytes. Public CWD/home
and persistent Zsh qualification remain integration work.

## UL-007/081/082 retained per-process directory candidate —2026-10-23

Pre-code scope and O/I/E/security/unsafe/resource/test/simplicity review are in
FS-CWD. Retain an actual directory handle per admitted record, share by the existing
four-record scan across fork, preserve through exec and release only after final
settlement. Reuse one checked FD publication path. No string-CWD cache, new source,
reference ledger, write authority or native profile. Existing public wires reject
selected CWD libraries before effects. Measure actual type size and keep complete
owner fit/public POSIX directory semantics/native/independent acceptance separate.

Retained-CWD results:27/50 tests and29/25 compiling controls for selected16/13
aliases pass; non-CWD16 regression15/21 and old public FILE consumers10/15 with8/10
controls pass. Host/target libraries reject CWD-selected old wires; strict format/
Clippy/unsafe policy, explicit new Option initialization and bounded layout96-byte
growth pass. Twelve CWD cases include shared-binding exhaustion and uncertain
lookup retiring every view. One semantic-control harness failure is retained;
asserting close order earlier fixes its oracle without production changes. No VM
or complete-owner claim. Technical review by implementation agent; minimum runner
and independent review remain open. FS-CWD links exact compact evidence.


## UL-007/081/082 public physical directories and owner —2026-10-23

FS-CWD records pre-code requirement, forbidden outcomes, authority/ownership,
compatibility, bounds/cleanup, unsafe/FFI and test/simplicity review. One original
SA/ZAP getter and one existing source/FILE extension satisfy current shell needs;
no path cache, VFS framework, kernel CWD syscall or second reference ledger.
C allocates one upstream-owned flexible ZAP attribute record per nonrecursive
step inside the existing engine backing and frees it on every exit. Rust retains
exclusive SPA/view borrows. Parent/path use existing rights3; public CWD context
changes do not grant filesystem mutation rights. Same runtime limits and release
pins, new explicit AF08/FILE03 candidate and opaque process-key binding only.

Focused host/target C/Rust/C, actual libc, entry, policy/transport/fork/exec/settlement
and original-getter checks pass, with9 compiling omissions/3 selection denials,
old FILE/metadata regressions and complete owner fit44968/7624/7992. The initial
undersized flexible-array assumption was rejected by the real-header build before
VM execution; corrected upstream allocation and faithful test double now pass.
Other runner/fixture/control-anchor failures are retained, not acceptance. Matching
engine/guarded inputs and exact images are prepared; no native run or independent
review/sign-off. Minimum-runner, symlink/non-root-native coverage, writable home,
persistent executable/package/Zsh/TTY/ISO and release gates stay open. Compact
[results](../evidence/filesystem-public-cwd-2026-10-23/README.md) describe commands,
hashes, failed attempts and pending exact receipt. Generated trees are disposed
after readback; no archives/copied SDKs. Implementation-agent technical review only.

## Issue #88 private created-identity core — 2026-10-28

The [pre-code contract](https://github.com/gonz0w/Aether/issues/88#issuecomment-6468880060)
and [accepted design](https://github.com/gonz0w/Aether/issues/87#issuecomment-6448937637)
preceded the additive API. Retain the identity already returned by the provider
rather than add a storage primitive or rely on an unenforced create/lookup
single-mutator interval. One synchronous Owner borrow reserves unpublished local
capacity, preserves raw mutation progress and publishes an attenuated handle only
after exact identity validation across reopen. Existing Backend/Completion/wire
APIs, fixed file mode 0600/directory mode 0700, profiles, resource limits, shared
standards and dependencies stay unchanged. Requested modes, umask and a public
mktemp/libc consumer are outside this private core. Existing retirement/no-retry
and alias/session teardown govern acquisition failure; no namespace rollback is
inferred.

Tests were defined before implementation. Missing-method compilation was not
counted as behavioral RED. The actual typed C fixtures and narrow Backend cases
cover success, collision, identity substitution/malformed output, pre-effect
rights/stale/quota/capacity/serial denial, truthful completed/committed/unknown
progress and descriptor admission/alias cleanup. Current mixed, directories and
default runs passed 17, 23 and 8 entry tests and rejected 11, 31 and 5 compiling
semantic omissions, respectively. All 78, 242 and 48 selected commands met their
expected outcomes, including strict format/Clippy/target/ABI checks and 18 legacy
runtime host tests in the directory selection. A host-only import of the complete
maintained descriptor ledger permits dead code only within that test module,
because unrelated ledger APIs are outside this composition. Production warning
policy is unchanged; fixtures retain explicit edition 2021 and Rust 1.98.0.

The selected actual Owner/Zpl no_std caller and minimal external non-LTO typed C
boundary passed both positive and no-create fit controls. Positive graphs retain
creation/reopen/validation edges; no-create graphs exclude reachable create/mkdir
edges. Mixed measures 10,576 code bytes, 3,096 conservative stack bytes and a
5,352-byte component envelope (1,112 Owner + 144 caller-owned context + 4,096
workspace). Directories measures 11,008 code, 3,128 stack and a 5,368-byte envelope
(1,128 + 144 + 4,096). Caps remain 49,152 code, 8,184 stack and 8,192 state plus
workspace. The Owner is stack-local; the external typed context's size is included
explicitly. Fresh construction and one create may fold known preconditions, so
these are selected-caller measurements. The workspace is budgeted, not actual
provider storage. This is no all-state worst-case, actual mapped-state,
full-provider/system/native or release qualification. The unchanged stack
inspector checks the actual entry-reachable graph and readonly load permissions.

The separate legacy bridge checker remains unavailable: exact historical input
and producer/baseline prerequisites are missing and may not be substituted or
resealed. Its unchanged default bridge algorithm is cfg-excluded from this change.
The available directory regression's 18 host tests passed, while both
`exact_object` and `non_bitcode_object_exact` were false. This provides no legacy
byte equivalence, bitcode/LTO reproduction or fresh legacy native evidence; old
sealed artifacts remain immutable.

Every failed attempt remains retained. Directory attempt 07 failed its native
Clippy stage on the new comparison against the runtime maximum counter. The
small equality-guard correction preserved checked-increment exhaustion, no-effect
and no-wrap invariants and passed separate source review before fresh runs.
Its failed compact outer receipt and complete failed inner receipt remain
separate; the later compact frontend did not relabel that failure as a pass.
The first three mixed fit attempts remain failed: a Rust library path sent to
Clang caused a pre-compilation loader abort; the next attempt rejected the ELF
without section facts; the diagnostic attempt proved one exact RX load with
SHF_WRITE in its .text section metadata. The corrected private oracle follows
actual load permissions, requires one exact .text extent and retains the section
flags, without weakening native mapping authority or increasing any cap.

Focused checks used pinned inputs and separately reviewed owned-child aggregate
runners. Final freezes, known child stops and owned generated-output disposal
passed for the successful selections; compact commands, hashes and short failure
logs remain. This three-document result reconciliation changes no compiled input,
helper, policy, dependency pin, profile or resource limit. No new maintained
checker, compiler or guest run was selected for this documentation-only patch.
[Issue #88](https://github.com/gonz0w/Aether/issues/88) is the sole live owner for
exact receipts, quality validation, separate final review and protected
integration; this note does not claim an unrun quality pass or a merged PR.

## Issue #97 directory-only mktemp — host candidate, 2026-10-28

The accepted [issue #97](https://github.com/gonz0w/Aether/issues/97) pre-code
handoff selected only `mktemp -d TEMPLATE` with the existing 31-byte active-string
bound, a provisioned home parent, mode 0700/mask 0077, checked monotonic/TLS name
input and one MakeDirectory. It introduced no FD acquisition, kernel or wire
operation, reconnect/retry or pathname rollback. Typed progress is retained
through output and finalization failures. C/Rust callbacks borrow stable,
disjoint storage synchronously; they do not unwind across the boundary.

The 2026-10-28 HOST07 entry exited zero in 14.126 seconds. It exercised eight
scripted C cases, a positive repeated-finish case, nine compiling C omissions,
twelve isolated Rust tests, three compiling Rust omissions, three Clippy checks,
and five actual Toybox terminal cases through the Client/service and a typed C
provider fixture. Its 105 child groups reached known cleanup; owned output was
removed. Preparation separately generated a mktemp-only effective applet table
and recorded the consumed host inputs. The result identity is
`c4514399054b3478e4f8755187d1b1010ce52dc44f0bffc766f24766e1a9b834`.
A separate result review accepted the host result. The process/docs quality gate
is a separate integration prerequisite; issue #97 and the PR retain its exact
current receipt. The host fixture is not an OpenZFS disk, a native application
or an assembled-system test.

Earlier attempts remain failed and their compact records are retained. The
corrective work addressed a linker option, an incomplete finish-order oracle, a
Rust/Clang loader conflict and two Clippy diagnostics. The public producer
library remains unselected; the private qualification inputs and entry are not
available for public replay. No SDK or provider rebuild, SDK copy or per-run
source archive was used.

The matched native clock, parent bootstrap, transport and finalizer remain open.
[Issue #98](https://github.com/gonz0w/Aether/issues/98) holds the owner-approved
contract. Its implementation and matched fit remain pending; an injected fixture
cannot establish the positive whole-application fit. Issue #97 remains the live work authority. Coverage stays
draft and no release or guest qualification follows from this host result.

## Issue #431 native desktop runtime candidate

Scope covers the opt-in native SDK musl pthread workload, real AF07 client and
read-only USTAR AFSRPC07 fixture. Risks include grant handling, thread lifecycle,
resource-pressure recovery and accidental claims beyond the fixture. The desktop
and probe documentation describe candidate preparation, digest review and scope.
Host controls passed, including omitted-guard checks for the file loader. Both
reviewed QEMU guests refused replacement under pressure, resumed the original
process and ran the static musl ELF after recovery. Each checked thread creation
failure, synchronization, joins, slot reuse and full reclamation. The inventory
structure check passed in an isolated copy supplied with pinned local inputs
and historical references omitted from the public checkout. OpenZFS, general
POSIX support and release conformance remain outside this workload.


## Issue #433 persistent desktop candidate

The candidate combines the sys-init Owner with a size and SHA-256 pinned AF07
executable and exercises expanded musl worker lifecycles. The separate seed
uses the pinned OpenZFS engine and a disposable guarded pool. The cold guest
requires the stopped pool from a clean export. Both reviewed 512 MiB guests
passed. The cold Owner verified and launched the file, collected both processes
and halted after clean export. Pressure guests at 256 and 512 MiB returned all
16,866 and 44,927 frames and checked six thread-specific-data destructors.
Graphical desktop, general loader, deployment and release qualification remain
open.

## Issue #435 installed desktop candidate

The Owner selects the manager and module by fixed AF07 roles, size and digest.
The module request retains the authenticated fork and exec path and selected
pipes. Real installed binaries passed cached and staged host loader checks.
The desktop runtime uses the current auxv grant for map, protect and unmap
before pthread startup and after child rebind. The historical runtime
retains its initialized grant. The private OpenZFS writer and both cold
sys-init guests exported and halted successfully. The manager exited 0
with `-V` and the standalone module exited 1. This covers separate entry
through the installed files. Live module IPC and release remain open.

## Issue #437 joint desktop check

The matched manager and module use a private stream and two inherited
nonblocking pipes. The client checks canonical replies before copying bytes,
retires on ambiguity and keeps stream handles separate from descriptor
operations. The Owner binds service access to the original manager and the
first confirmed module replacement. Host checks cover request framing,
short transfers, drain and EOF, refused exec, stale context, all four child
grants and the ordinary profile. The first cold run stopped at child exit
114. The previous fork adapter could not reach the terminator after the
desktop thread grant. The desktop adapter verifies all four grants before
changing the copied auxiliary vector. See the
[joint guest procedure](../../../docs/NATIVE-DESKTOP.md#manager-and-module-together)
and [guest record](https://github.com/gonz0w/Aether/issues/437).
The corrected seed and cold guest passed. Both installed applications
exited zero, the manager confirmed child status and the engine exported
cleanly. This does not qualify a graphical session or release.

## Issue #439 local stream descriptors and readiness

The single-threaded process client maps socket FDs separately from the
inherited descriptor table. The session Owner verifies each peer and
pipe generation. Pending peers stay inaccessible before accept. Both
directions drain before EOF and uncertain transport failures retire the
client. Host checks covered descriptor reuse, multiple names and clients,
short transfers, stale handles, socketpair, pipe readiness and both Owner
profiles. The first cold guest completed the protocol but failed before
export. The independently reviewed fresh pair passed normal module frames,
poll-driven callbacks, exit status and export. See the
[native result](../../../docs/NATIVE-DESKTOP.md#manager-and-module-together)
for shutdown timing and uncertainty. Socket inheritance, filesystem nodes,
a general POSIX claim and graphical use remain open.

## Issue #444 socket nodes, descriptor lifetime and command dispatch

The installed manager and module need one pathname and an inherited stream.
The session Owner controls a volatile /tmp directory for sockets and admits
the same two processes. Separate directory entries and per-process FD slots
let the client unlink a name without disconnecting streams and close one
copy without losing the other. The native copy and replacement receipts
control inheritance. The C adapter restores confirmed slots before the new
image uses libevent. The ordinary pipe table and OpenZFS reader stay intact.

Check stale names, permissions, independent close, failed descriptor flag
changes and malformed replies. Verify startup through the production
command engine, the resulting environment and final ENOENT using the
[installed guest check](../../../docs/NATIVE-DESKTOP.md#manager-and-module-together).
Keep generic filesystem support and graphical qualification separate.

## Small-file host measurements

For [#327](https://github.com/gonz0w/Aether/issues/327), the
[host procedure](../../../docs/DEVELOPMENT.md#small-files-and-application-memory-on-the-host)
reuses the home delegation test provider. The opt-in measurement keeps
the existing 16-byte fixture and checks both reads after a fresh lookup.
Short completions must clear invalid output or retire the owner without
replay. The extra counters and fault selection live only in test code.
No production storage, unsafe code, grants or limits change.

The optimized host suite passed 17 tests including the measurement and
the separate short-completion test. Peer-agent source review found no
issues in the test and procedure. The provider has no disk or export
operation. Service timing and durability still need native evidence.

### Successful read cleanup experiment

The owner-approved host follow-up to [#327](https://github.com/gonz0w/Aether/issues/327)
keeps the initial 4 KiB clear and clears the complete reply on provider
failure or malformed completion. On success the checked count cannot exceed
the requested length. Only that slice was borrowed, so the owner clears
the remaining bytes within it. No change to rights, quotas, FFI or wire data.

Run `rustc --edition=2021 -Dwarnings -Funsafe-code -O -C overflow-checks=yes --test owner.rs -o "$work/legacy"`
and `"$work/legacy" --test-threads=1` from `experiments/filesystem-service`
with a private absolute work directory. The test provider dirties the full
slice, including bytes beyond EOF. Check failures, stale handles, denied
reads, arithmetic limits, both zero and full requests and clean reply tails.

The [home benchmark](../../../docs/DEVELOPMENT.md#small-files-and-application-memory-on-the-host)
ran against base `ce0476a` and the changed owner on arm64 macOS with Rust
1.98.0. Ten sequential pairs alternated which executable ran first. Compare
each pair's medians over 31 batches of 128 calls for each size and stage.
The median paired reduction was 36–38% for first and repeat reads of 1, 6
and 16 bytes. Reopening measured 7–14% slower. Summing the nine timed stages
in each batch before comparing medians gave 18–20% lower totals. These sums
exclude setup and validation. Both variants passed 15 legacy and 16 home
checks. Omitting any one of the three clears failed its targeted control.
These are isolated host results with a synthetic backend. Full-size requests
still require the same clearing. Native execution, desktop behavior and
storage qualification remain unverified.

## Stock panel launch adapter

[Issue #411](https://github.com/gonz0w/Aether/issues/411) selects one
alternative module at compile time in the development exec adapter.
Verify exact path and compact name, rejection of the other profile,
unchanged argument checks and fail-stop behavior. The [client guide](../../experiments/filesystem-service/fd-desktop.md#stock-launch-selection)
records the flags. The issue retains the separate review and test results.
This does not select a new installed manager or grant filesystem access.
