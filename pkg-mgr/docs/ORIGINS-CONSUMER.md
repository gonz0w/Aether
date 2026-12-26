# Aether-origins consumer boundary

Original review dated 2026-09-06. See the
[resource and recovery proposal](#resource-and-recovery-contract-for-a-future-consumer) for the current contract review.
The OC-H1 host byte fixture below is implemented; no runtime source adapter, fresh
eligibility, base admission or shared-profile acceptance is established. Original work: SPDX-License-Identifier: BSD-2-Clause.
Exact reviewed inputs and validation are retained in
[the review evidence](evidence/origins-consumer-review-2026-09-06/README.md).

## Responsibility and review disposition

Aether-origins supplies source collection, object retention and signed publication.
pkg-mgr owns consumption policy, execution, local state and installation. Userland
owns base membership and provider selection. sys-init owns service activation;
Aether owns native authority and storage mechanisms. This split is suitable for a
bounded local experiment; central ownership/source-profile adoption remains pending
in Aether-standards. Published Foundations/Distribution bytes are unchanged.

The OR-02 proposal is directionally compatible with the shell/make baseline, but
requires changes/clarification before a source package can be admitted. This is an
agent-authored consumer review, not independent reviewer sign-off, origins agreement
or maintainer release approval. The 2026-09-06 review did not send a
message or change to a sibling project.

## Findings requiring disposition

| ID | Observed contract mismatch | Requested resolution / acceptance |
| --- | --- | --- |
| OC-01 | origins-source-v1 uses namespace/name; mk/check-root.sh rejects slash in PKGNAME | Keep repository identity and package ID intact. Define an explicit collision-checked mapping to local package names and bind it to local selection policy. Never silently strip namespaces. Initially test one explicitly mapped package; competing mappings reject. |
| OC-02 | Logical paths use lowercase tokens only; Makefile, LICENSE and uppercase upstream paths cannot be represented directly | Define whether paths are virtual input labels or preserved materialization paths. If labels, provide explicit reviewed mapping; if paths, revise the grammar and collision rules. Do not lowercase signed paths. Test case-distinct names on the selected filesystem; reject unsupported materialization. |
| OC-03 | Source descriptions can exceed the consumer transfer limit | First byte-handoff profile is capped at 16,777,216 bytes per object. Check signed size before transfer. Larger inputs are unsupported, not chunked/truncated or silently fetched elsewhere. Measure actual SDK/source closure before raising limits. |
| OC-04 | Dependencies are unique by package and have one build/target role | Clarify same package needed in both roles, host tools versus code-generation target, and cross-toolchain identity. First fixture has no dependencies; it cannot qualify the general graph. Reject conflicting role/identity descriptions rather than dropping one. |
| OC-05 | Release-map, SDK, target-profile and review/evidence schemas remain opaque | Agree exact versioned inert formats, traversal/bounds, signed target bindings and userland selection evidence. Matching opaque hashes alone cannot establish complete closure or target support. |
| OC-06 | Input records have no materialization-mode or entry-point invocation policy; pkg-mgr recipes/helpers can run arbitrary code | Specify private tree layout, modes and explicit helper invocation before executing recipes. Do not transfer store mode 0400 into installed-file metadata or add executable permissions implicitly. Require pinned shared helpers and separately authorized execution. |
| OC-07 | Optional TUF probe returns a verified path and relies on caller time/cache; pkg-mgr's research snapshot helper can exit 0 when minisign is absent | Neither result is fresh source eligibility. Introduce a separately reviewed structured consumer result with all required predicates and current policy/state binding. Preserve existing helper outputs/exits. Missing verifier must reject the new strict path. |
| OC-08 | OR-02 describes delegated publishers; the restricted TUF profile rejects even empty delegations and bounds root advances from original enrollment | Treat this as a separately named top-level-only experiment, not full OR-02/overlay adoption. Agree lifetime budget/recovery behavior without resetting history. General delegation and overlay eligibility remain unsupported. |

The source JSON parser is also a real implementation dependency: do not translate
JSON with ad hoc shell/awk or execute make to read metadata. Bound bytes and nesting,
reject duplicates/unknown fields and verify original canonical bytes. Evaluate a
narrow host development parser first; no Python package-manager runtime requirement
is selected here. Current source.kv remains a separate descriptive byte-check format.

## Proposed admission sequence

This is a semantic contract for owner review, not a new wire format or command.

1. Obtain explicit local repository enrollment and package selection. Bind initial
   root identity, exact release/map/record references, local package mapping,
   profiles/options and policy generation. A URL/name supplied by a mirror has no
   enrollment authority. Reject unknown required capabilities before execution.
2. Start from the current trusted state and credible UTC uncertainty interval.
   Authenticate publication metadata using a reviewed verifier. Preserve newer
   authenticated metadata floors even if later payload admission fails.
3. Resolve the entire selected source/recipe/helper/dependency/SDK/license/evidence
   closure using the pinned map. Enforce per-object and aggregate budgets, identity,
   path/type and graph rules. No fallback to another release, provider or URL.
4. Transfer verified objects into an owner-controlled private cache, retaining the
   expected digests from authenticated references. Rehash the copied bytes; never
   derive a replacement expected digest from newly downloaded contents. Partial
   output or unsuccessful producer status is not a completed cache object.
5. Revalidate policy, selection, trusted-time interval and state generation. Commit
   required trust-state advances under the separately specified storage contract.
   Only after known completion can the consumer return fresh eligibility.
6. Bind that outcome to the same bytes and execution intent at use time. Only then
   can a separately authorized pinned recipe run. Build, stage, register, install,
   boot selection and service activation remain distinct operations.

Inspection/integrity success, fresh eligibility, execution authorization and
installation completion must be distinguishable outcomes. An outcome record is
an observation, not a bearer permission that arbitrary files can forge. The final
consumer must validate trusted provenance/current state instead of trusting a
caller-provided success flag. Exact field names and exit codes remain unsettled.

## Trust state, time and failure boundary

Trust state is separate from package records, world and origins' byte-store marker.
At minimum it binds repository enrollment/root history, accepted role versions,
selected release identity, policy/state generation and trusted-time floor/provenance.
A lower local package version deliberately selected for historical work must not
lower the accepted security-metadata floor. Re-enrollment is not routine recovery.

Use one owned writer or explicitly reject conflicting updates. Define metadata
cache versus committed authority, pending intent, durable write/flush ordering,
restart reconciliation and storage errors before returning strict success. A
rename or SIGKILL fixture cannot establish power-loss durability. Disk-full,
uncertain commit, stale/corrupt backup and lost history block fresh eligibility;
retain evidence and any known newer floors. Do not repair by trusting mirror state.

The owner must provide an independently authenticated recovery checkpoint or other
reviewed anti-rollback authority after lost state. The exact mechanism is open;
this document does not require a TPM or invent an existing Aether storage service.
The roots/time/version floors cannot be secured against rollback solely by another
file on the same rollback-prone disk. State the operator/hypervisor trust assumptions.

Time inputs need provenance, acquisition age, uncertainty and a retained floor.
An interval supplied by test code is not a trusted clock. Require all relevant
metadata to remain valid throughout the interval and recheck at final admission.
Unknown time, regression and expiry reject. Historical inspection is explicitly
non-fresh, does not mutate trust state and does not authorize installation.

Failure may retain verified metadata/cache and private diagnostic scratch. It must
not publish eligibility, execute recipes, change installed records/world, delete
payload or activate services. Unknown delivery requires reinspection, not assumed
success. Existing pending replacement guards remain unchanged.

## Resource and recovery contract for a future consumer

[Review scope for #458](https://github.com/gonz0w/Aether/issues/458).
These are proposed acceptance conditions for OC-03, OC-07 and OC-08.
The host fixtures grant no fresh eligibility. Keep their limits unchanged.
[Source inspection](ORIGINS-SOURCE-INSPECTION.md) can describe an object
that the [closure fixture](ORIGINS-CLOSURE.md) refuses to transfer. OC-H3
allows at most 16,777,216 bytes per object and 1,048,576 per metadata
record. Its 256 distinct objects share a 32 MiB total. A separate
64 MiB read budget charges the declared size plus one for each object
read, even on repeat. These local inspection limits do not define network
allowances. A larger producer limit cannot raise them. Refuse an
unsupported selection before payload transfer. Never split it to make it fit.

### Account before requesting bytes

Use one writer for the trust store. Bind each attempt to its repository,
enrollment, policy generation and selection. Reject a second writer or
changed generation. Require explicit finite limits from the local owner
before the first request. Missing limits or an unavailable verifier block
fresh use. A mirror cannot supply larger allowances.

1. Bound each metadata role, total metadata bytes, payload bytes, all
   response bodies combined, request count and retries. Include probes,
   rotations, redirects if allowed, and failed transfers. Bound time and
   decoded size separately. Reject unsupported delegation before lookup.
   Count root advances from the enrolled baseline across restarts.
   Refuse fresh use at exhaustion. Increasing the budget or replacing
   the baseline requires explicit owner review with history preserved.
2. Check each signed length against its object limit and every applicable
   remaining allowance **before** the request. For unknown metadata lengths
   use the smallest remaining applicable bound as the stream ceiling.
   Enforce limits while reading, before caching or expanding bytes.
   An oversize response fails even if its prefix is valid. When an
   exact fit requires an extra read to establish end of input, budget
   that probe too or reject if completion cannot be established.
3. Validate the complete selected graph before payload requests. Sum
   missing objects once by digest after checking all referenced lengths
   agree. Keep every consumer and role binding. Omit a cached object from
   the transfer estimate only after rechecking its length and digest.
   Reject arithmetic overflow and any cost greater than the remaining
   budget before subtracting it.
4. Reserve the maximum permitted charge before each request. Count actual
   bytes even on failure. Release unused credit only after accounting is
   certain. A retry must still fit the entire remaining plan. After a crash
   charge outstanding reservations in full or stop if accounting is unknown.
   Restart cannot open a fresh allowance for the same operation.

Reserve disk space separately on each affected filesystem. Include the
peak overlap of temporary downloads, verified copies, store writes, pending
trust records, history and diagnostics. Deduct outstanding reservations and
the owner's free-space reserve from available capacity. Do not subtract
existing files twice. Retained failures occupy space until authorized
cleanup. Stop before the next write on insufficient space, failed allocation
or unknown capacity. Never reclaim trust history to finish a download.
Extraction, building and installation require their own budgets and grants.

### Commit and resume

1. Before effects, reconcile any pending attempt against the last durable
   generation and independent recovery authority. Record and flush intent,
   including the prior generation and outstanding reservations. If writer
   exclusion, durable ordering or the recovery check is unavailable, stop.
2. As authenticated metadata advances, persist each required floor before
   depending on it. Bind root history, role versions and identities,
   repository, policy generation and trusted time to the new generation.
   Reject a different identity at an already accepted role version. Preserve
   advances even if a later role, object or final time check fails.
   A role floor records a minimum acceptable version. It does not
   authorize combining metadata from different snapshots.
3. Flush referenced data before publishing the generation that names it.
   Require atomic publication and durable confirmation of the new reference
   and its containing storage. Reconcile with independent rollback protection
   before clearing intent. A rename alone cannot establish durability.
4. Before returning eligibility, recheck the committed generation, selected
   snapshot, closure, withdrawal status and time evidence. Reject a lower
   bound below the retained time floor or an upper bound at or beyond any
   required expiry. Bind the time floor to the greatest authenticated
   lower bound accepted so far. Preserve advances on refusal. Recheck
   at use and reject stale evidence under the owner's age policy.
   No success marker in the cache can substitute for these checks.

After interruption, resume only from a confirmed generation with intact
references and no missing advances. If publication is uncertain, preserve
both candidates and intent, block fresh use and obtain independent recovery
evidence. Do the same for missing, corrupt or restored history. A backup of
the same disk cannot prove that it is current. Never reset enrollment,
silently select the older generation or infer success from cached bytes.

### Acceptance examples

These small numbers illustrate boundaries only. They set no runtime limits.
Every refusal withholds fresh eligibility and leaves installed state,
execution and activation untouched. Retain any newer authenticated floors.

| Given | Required result |
| --- | --- |
| Two references to the same verified identity need one missing 8-byte object and 8 payload bytes remain | One exactly framed transfer fits. Conflicting lengths reject before transfer. |
| A 12-byte allowance covers 4 metadata bytes and 8 payload bytes | Exact fit with known framing. A further metadata byte leaves only 7 for the payload. Refuse the 8-byte request. |
| A failed attempt consumes 3 of 10 payload bytes | Only 7 remain. Refuse an 8-byte retry, including after restart. |
| Two simultaneous 8-byte copies and a 2-byte reserve share a volume with no other costs | 18 free bytes fit. 17 fail. Spare bytes on another volume cannot cover the deficit. |
| Another writer starts, a flush fails or the process stops on either side of publication | Exclude the competing writer. Reopen and reconcile the durable state before new work. Unknown commit blocks fresh use. |
| A restored backup has role version 6 and the independent checkpoint records 7 | Reject 6, even with a valid signature. Missing independent evidence also blocks recovery. |
| Time regresses or the uncertainty interval reaches expiry during transfer | Refuse use of the downloaded object. Retain the newer authenticated history. |

Before implementation, owners must agree the numeric budgets, trusted clock
and uncertainty policy, verifier and role policy, storage guarantees and
independent checkpoint authority. Require fault and restart evidence on the
chosen storage before claiming native recovery. Host examples do not supply it.

## OC-H4 offline recovery model

[Issue #460](https://github.com/gonz0w/Aether/issues/460) exercises a
subset of the proposed contract with [synthetic host tests](../tests/origins_recovery_test.py).
Run `python3 -B tests/origins_recovery_test.py -v` from pkg-mgr.
The only successful result is `inspection-only`. The model has no network,
package paths, executable inputs, production trust decisions or install API.

The test supplies a single selection in place of authenticated metadata.
One role starts at version 6 with a different identity and time floor 10.
A newer version and a valid interval advance history before payload work.
The clock uses integer test ticks. The final check requires a lower bound
at least as recent as the retained floor and an upper bound below expiry.

| Fixture input | Allowance |
| --- | --- |
| Exactly framed metadata | One request, 1 through 6 bytes |
| Payload | Up to four references, 1 through 8 bytes each, 10 bytes total |
| All frames | 12 bytes and four requests including metadata, at most one payload retry |
| One payload volume | Retained failures and verified bytes plus twice the next size and a two-byte reserve |

OC-H4 uses tiny independent examples. It never changes OC-H3. Every request
has a known frame size. Excess input refuses the frame and keeps the full
charge. Known short reads charge the bytes received. A failed metadata
request ends that operation. The payload estimate counts matching references
once and rejects conflicting lengths. A retry must fit the remaining plan.
The test capacity is the total space available to this operation before
its own retained files. Metadata and history storage are outside this volume.

A restart drops the writer and volatile request handle, copies the simulated
disk and keeps a separate checkpoint. The checkpoint witnesses each new
generation, including counters, before local publication. A stop immediately
before or after publication leaves intent. Resume only when the independent
checkpoint confirms the exact pending generation. Older or missing evidence
blocks progress. The test assumes this witness can remember the full state.
It does not implement authentication, a physical disk, durable flushes,
concurrent processes, transport framing, role rotation or a real clock.
Those decisions and native fault tests remain open.

### Space and restart accounting

[Issue #466](https://github.com/gonz0w/Aether/issues/466) adds a separate
OC-H4 example. Run `python3 -B tests/origins_recovery_test.py Accounting -v`
from pkg-mgr. The example uses a real disposable charge file and synthetic
volume observations. Its space units do not describe the size of that file.

Before dispatch, group simultaneous needs by stable volume identity.
Count a temporary and verified copy on the cache volume, a staging copy
on the store volume, and two history units plus one diagnostic unit on
the history volume. Add this operation's outstanding charges from its
checkpoint. Deduct the owner's floor and promises to other operations once
per volume. Report free space net of existing files, including earlier
retained failures. Do not count those files as outstanding promises too.
Reject unknown capacity. Spare space on another volume cannot help.

For a four-byte request the three needs are 8, 4 and 3 units. On a shared
volume with a floor of one and one promised elsewhere, 17 fits and 16
fails. On split volumes each must fit separately. A retry after interruption
requires another full reservation. Keep earlier promises until confirmed settlement.

Write the operation identity, next generation, selection, counters and
per-volume charges to an exclusive new file. Flush the file and directory
before issuing a request. On failure leave any file for diagnosis. A file
alone cannot prove a commit. A fresh interpreter compares its exact bytes
against the independently supplied confirmed state before using that state.
Unknown confirmation requires reconciliation. Never infer a new allowance
from an absent, partial, changed or older file.

The test loses the request handle after charging four bytes. The reader
retains the four bytes and two requests including metadata. After one retry
it observes eight charged payload bytes and three requests. A further retry
fails. This exercise assumes a stable private directory, an exclusive
writer and an independent test checkpoint. It provides no filesystem quota, trusted witness,
power-loss guarantee, native installation or fresh eligibility.

### Settling interrupted reservations

[Issue #473](https://github.com/gonz0w/Aether/issues/473) exercises one
operation at a time. Fence writers and drain all pending I/O first. The
independent recorder must confirm the exact prior charge and its sole next
generation. Require a fresh accounting for every affected volume, with
retained candidate, published data, evidence and history already deducted
from free space. Every promise must be consumed and accounted for or
confirmed unused. These observations are supplied by the test.

Only then clear this operation's promises together. Preserve its identity,
selection, spent counters and retry limit. Never credit free bytes by adding
back a reservation. A retry still needs a new volume check. A crash before
confirmation leaves the charge in place. After confirmation, verify the
prior record and publish the exact successor exclusively. On replay, compare
existing bytes and repeat both flushes before reporting completion. This
finishes the same transition once. Reject another release from a settled
state. Preserve partial or conflicting evidence and stop for reconciliation.
No automatic deletion, retry or repair follows.

### Native development disk limits

The [standalone preflight](../development_space.rs) mirrors the two Make
disk profiles in [development capacity](DEVELOPMENT-CAPACITY.md).
[Staging](../development.rs) writes the bytes following the read-only disk
header in chunks of up to 4096 bytes, then renames the verified candidate
without replacement and reads it back.

| Profile | Staged bytes | Writes | With create and rename |
| --- | ---: | ---: | ---: |
| Fixed | 333141 | 82 | 84 |
| Configurable | 352192 | 86 | 88 |

The [engine](../../userland/experiments/filesystem-service/development-engine-policy.rs)
requires room for its maximum stage, 88 writes plus two mutations out of
96. Six prior attempts fit and seven fail for either profile. Mutation
headroom cannot establish physical capacity. Deduct the floor and other
promises from net free bytes. Require space for the logical stage plus a
provider upper bound on extra allocation, rounding, copy-on-write, journal,
history and diagnostic costs. Unknown bounds or arithmetic overflow stop
the plan. The read-only source and rename require no second logical copy.

The [client](../../userland/experiments/filesystem-service/client.rs)
cannot atomically reserve pool space. Live use needs provider agreement on
stable volume identity, a fenced durable hold before creation, and a query
by operation and generation to reconcile retained allocations after a
restart. Settlement must be atomic with the provider's accounting and
idempotent across lost replies. Neither this calculation nor a free-space
sample grants a hold. No change to the native path or its limits.

See the [native filesystem proposal](../../docs/PACKAGE-SPACE.md) for
provider obligations and restart decisions at each staging boundary.

### Disconnected recovery rehearsal

[Issue #462](https://github.com/gonz0w/Aether/issues/462) separates the
steps hidden by OC-H4's immediate checkpoint. Run the same command above.
The examples use one enrolled device, one incident and one payload
reservation on the 18-byte test volume. The independent recorder, protected
anchor, trusted boot, authenticated time and writer fencing are supplied
observations. Fencing includes draining outstanding commands. No hardware
or signature is checked.

The writer prepares the full previous and proposed states. Defer without
an independent reservation of that exact pair. The test recomputes the
expected charge on a scratch copy. Recheck the platform and interval at
each step, including after exchanging offline media. For the selected
example the lower bound must reach 11 and the upper bound must stay below
20. Preserve pending state on any refusal.

| Observation with the reservation | Next step |
| --- | --- |
| Prior anchor and prior disk | Request one advance. The test supplies the next anchor reading. |
| Proposed anchor and prior disk | Publish the proposed state, keeping all eight reserved bytes. |
| Proposed anchor and matching disk | Wait for independent confirmation of the same pair. A lost reply leaves it pending. |
| Same result with exact confirmation | Clear intent and finish with inspection only. |
| Missing anchor, conflicting identity, disk ahead or premature confirmation | Stop and retain evidence. |

An intact restore compares the backup with both current independent history
and the live anchor. For replacement, require explicit retirement of the old
device, a qualified replacement platform and two distinct custodians from
the three test identities a, b and c. Publication carries no vote. Missing
hardware alone grants no replacement. An unresolved reservation blocks
repair even with a quorum. An interrupted consumption stays pending.
Neither pending nor spent incidents permit another issuance.

These fixed comparisons assume an already identified operator, device,
successor and incident. They cannot enroll devices, establish the latest
record, verify a checkpoint or recover lost evidence. No installed state
is available to change. Success grants no fresh package eligibility.

## First bounded experiment: OC-H1

Implemented host fixture: offline byte handoff only, with explicit host fixture
pins and a frozen origins exporter snapshot. No origins JSON parser or TUF adapter
is needed for this first seam. It does not admit dash or any other base package.
Use a tiny synthetic checked-in payload, not a new package/provider choice.

Keep three distinct owned locations: origins store (creates nonexistent root),
consumer transfer scratch, and an initialized pkg-mgr private fixture root beneath
its checkout (existing empty 0700 directory). Never reuse markers or point pkg-mgr
at the origins store. Invoke only the frozen, inspected exporter; not a moving
sibling script or a command read from a receipt.

Capture exporter stdout into a newly created private file. Check exporter status,
then use pkg-mgr's existing verify-source operation with externally pinned source.kv
identity. Report integrity-only success. No make invocation, archive extraction,
recipe evaluation, registration, trust-state write or successful fresh-eligibility
result is permitted. A failed export may leave a private partial file for evidence;
it is never published as admitted input. No output modes are used as authority.

| Case | Independent oracle and forbidden outcome |
| --- | --- |
| Exact round trip | Copied bytes equal the checked-in payload and external size/hash; existing source verifier succeeds; installed/trust state unchanged |
| Same-size mutation after export | Existing verifier reports source hash mismatch; no recalculated expected hash and no downstream execution |
| Truncated/wrong-sized bytes | Existing verifier reports size mismatch; no source consumption |
| Producer fails after partial stdout | Export failure recorded separately; partial bytes never qualify even if a verifier could read them |
| Missing exporter or hash provider | Tool/infrastructure failure, not a semantic identity-rejection pass |
| Symlink/special-file or unsafe root | Reject according to frozen producer/consumer contract; never dereference outside owned roots |
| Retry identical identity | Same bytes and explicit outcomes; no overwrite of unrelated cache/state |

Before implementing OC-H1, pin the actual producer files/dependencies and fixture
input, state time/resource budgets, and run the standards gate. Retain positive and
semantic-negative logs plus before/after state identities. The full host suite is
required if runtime or harness behavior changes. A passing OC-H1 closes byte transfer
only; actual OR-04 package admission still needs OC-01–08 disposition, owner-approved
base/source/license/SDK closure and matching strict consumer evidence.

## Compatibility and follow-up

Do not replace mk/pkg.mk, package state v2, existing source/snapshot metadata,
binary transport or recovery contracts. Source distribution is the current origins
scope; existing binary evidence stays intact. No solver, daemon, deletion, native
installation or broad overlay support is opened by this review.

OC-H1 covers byte handoff. OC-H2 and OC-H3 separately cover inert
inspection and synthetic closure review. Strict eligibility still needs
owner agreement and implementation evidence for the contract above.
Native shell, filesystem and target admission remain separate release blockers.

## OC-H1 execution checkpoint

Run `python3 tests/origins-source-handoff.py`; the normal `sh tests/check.sh`
also runs it before the isolated shell fixtures. The exporter, contract, license,
payload and source.kv are retained under fixtures/origins-exporter with pin.json.
The harness verifies those bytes before execution. It initializes a private root
by invoking check-root.sh directly, without make/recipe evaluation.

Thirteen cases pass, including a complete correct payload from a failing producer
that must never reach the verifier. Missing hash tooling is a distinct consumer
error. Symlink and FIFO denial use the real frozen exporter. Evidence and the
initial corrected setup failure are in
[the OC-H1 results](evidence/origins-byte-handoff-2026-09-06/README.md).
This closes the byte-only test seam, not OR-04 package or strict trust acceptance.


## OC-H2 inspection checkpoint

The [host inspector](ORIGINS-SOURCE-INSPECTION.md) now resolves OC-01–06 handling
within a read-only boundary: preserve IDs/paths, validate declared roles, report
transfer-size limits and keep opaque closure/profiles unresolved. It does not
resolve general materialization or admission contracts. Producer changes remain
pending owner agreement. No source-record revision or shared pin changed.


## OC-H3 local handoff proposal

The [declared-closure profile](ORIGINS-CLOSURE.md) supplies concrete synthetic
release-map, selection/mapping, SDK/profile and evidence schemas with an executable
consumer. These are review formats, not accepted origins/userland contracts.
Complete declared input verification remains separate from real SDK completeness,
base selection, publication authenticity and local execution authority.
