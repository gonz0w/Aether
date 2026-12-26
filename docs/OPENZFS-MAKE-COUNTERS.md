# Native observation points for Make

**Keep guest measurement blocked.** Both profiles have enough mutation
attempts for the planned clean stage. Neither exposes a complete measurement
record. The host test now separates package and home transactions
using synthetic caller identities. Leave native holds off.

This [#494 assessment](https://github.com/gonz0w/Aether/issues/494) maps the
[offline observer](../tests/make_measurement.rs) to public Aether 5347309
for the [disposable trial](OPENZFS-MAKE-TRIAL.md). All limits below come
from source or declaration layout. No image was linked or run.

## One engine, two package inputs

The [image builder](../sys-init/scripts/build-development.py) passes
`development-disk` to the [engine build](../scripts/r1_openzfs_engine.py)
even for `development-choices`. Both use the
[mixed bulk service](../userland/experiments/filesystem-service/home_engine_build.py)
with import phase 4. The [kernel reference parser](../kernel/native_fs_package_import.zig)
uses phase 8 for the three embedded packages in both images. These phase
numbers belong to different components. Neither identifies a trial boot.

The [overlays](../scripts/r1_openzfs_overlays.py) generate the selected
file-vdev hooks, transaction group (TXG) lifetime record, ARC source and
home launch bodies. Follow the [compile list](../scripts/r1-openzfs-compile.json)
and the [bulk transformation](../scripts/openzfs_fs_bulk.py) through
[mixed retirement](../scripts/openzfs_fs_mixed.py) and
[pool hooks](../scripts/openzfs_pool.py). Reading the original hook file
alone misses the replacement of the single-write observer.

## What each sample would need

| Offline fields | Native source and missing evidence |
| --- | --- |
| Session, boot, writer generation, operation, ordinal | The [runner](../sys-init/scripts/run-development.py) binds the ISO, previous export, medium and choice. The [kernel](../kernel/arch/x86_64/native_c.zig) tracks the block recipient's slot and generation. The pool epoch protects callbacks during record reuse. None alone identifies a Make operation. Bind each boot to its own expected writer, selection and ordered phase sequence. A reused slot or matching TXG number cannot establish continuity. |
| Baseline, create, write, rename, attempts | Bracket `begin_install`, `stage_batch` and `publish` in the [package Owner](../pkg-mgr/development.rs). Read [mutation_attempts](../userland/experiments/filesystem-service/namespace-policy.rs) before create and after each charged operation, including [writes](../userland/experiments/filesystem-service/owner.rs) and [publication](../userland/experiments/filesystem-service/development-engine-policy.rs). Include home traffic. Preserve the prior boot's final count as evidence separately from the new boot's ledger. |
| Sync and elapsed time | Bracket assignment, commit and wait in the [write](../user/storage/openzfs-volume/zpl-write.c) and [namespace](../user/storage/openzfs-volume/zpl-mutate.c) paths, including [import rename](../user/storage/openzfs-volume/zpl-import.inc). Capture the assigned target before commit. Correlate it with synced TXG and checked retirement. A commit can follow an error. Keep failure sticky. A single mutation-to-sync duration hides wait and reopen costs. |
| Candidate, published and cold reads, launch | In `load_package` count actual lookup, offsets, returned bytes, verified digest and close outcome per call. Separate `verify` from `executable_for` and check the runner's version and exit markers. Distinguish the [bridge's internal verification](../userland/experiments/filesystem-service/mixed-bridge.rs) from both client and physical reads. Reopen starts at pool import. Cold verification ends at successful verified close, beyond the fixture's last read. |
| Allocated, available, peak growth | The [allocator assessment](OPENZFS-PACKAGE-SPACE.md#what-the-pinned-allocator-provides) identifies directory accounting, adjusted pool space and internal reserves. Trace actual allocation and reusable free events in the selected `metaslab.c` path, including deferred frees and sync work. Pair pool and dataset observations with TXG, distinguish metadata and overlapping blocks, and record the pre-create baseline. No complete peak or adjusted minimum is exported. |
| Submitted, completed, reads, writes, bytes and flushes | The [vdev hooks](../user/storage/openzfs-volume/pool-vdev-hooks.inc) observe writes and flushes. The [witness](../user/storage/openzfs-volume/pool-witness.c) counts operations. Neither supplies all sector traffic. At [block request](../kernel/arch/x86_64/block.zig), distinguish queue submission from validated completion for 512-byte reads and writes and zero-payload flushes. Track slot 5 before, during and after publication through export. Exclude [slot 6 intake](../kernel/arch/x86_64/package_block.zig). A timeout or failed completion invalidates the run. |
| Owner, service, shared backing | Use allocator and mapping lifetime changes to measure simultaneous live bytes by backing identity. Count shared pages once. Track worker stack peaks, heap, dirty data and cache separately. The [phase 4 denial path](../user/storage/openzfs-volume/pool-failure.c) calls the [ARC sampler](../user/storage/openzfs-volume/import-memory.inc) on a specific map failure. Its first-denial page estimates cannot establish successful-run peaks. |
| Fence, outstanding work, drain, export and invalid state | Correlate [service shutdown](../userland/experiments/filesystem-service/service.rs), both endpoint closes, outstanding provider work and the export sequence below. Missing generation coverage, late acceptance, failed cleanup, counter saturation, gaps or an incomplete final report invalidate the entire comparison. |

### Two shutdown boundaries

The [home transformation](../userland/experiments/filesystem-service/home_native_source.py)
makes a failed package service return before closing the SPA in the
[import body](../user/storage/openzfs-volume/filesystem-import.c). On success
the service returns before SPA close, eviction wait, export and the check
for remaining pools and required ordering. Only **after export** does the
[engine](../user/storage/service-runtime/filesystem-engine.c) finish the
kernel runtime, wait for helpers and close the volume grant.

Treat the fixture's pre-export drain as a proposed **writer** barrier.
Require evidence that admissions closed and every accepted writer finished.
Allow for export I/O separately. Confirm helper exit and grant closure
afterwards. The helper wait has its own two-second deadline. Neither it
nor an empty TXG record proves the earlier barrier. The current
[launch checks](../userland/experiments/filesystem-service/launch-home-owner.rs)
validate terminal state but supply no complete drain interval.

## Budget by profile

Use 4096-byte pages. Compare fixed Make with configurable vanilla only.
All four configurable disks have the same geometry. Their physical cost
can vary. Use the [package layout](../pkg-mgr/docs/DEVELOPMENT-CAPACITY.md)
and [source fit check](../sys-init/scripts/build-persistent-zsh.py).

| Bound or clean workload | AENFS016 fixed | AENFS019 vanilla |
| --- | ---: | ---: |
| Package input bytes and mapped pages | 333312 / 82 | 352256 / 86 |
| Installed bytes and writes | 333141 / 82 | 352192 / 86 |
| Executable bytes within 320 KiB | 296016 | 302960 |
| Owner pages at stated component ceilings | 294 / 320 | 298 / 320 |
| Stage mutations and sync waits | 84 | 88 |
| Attempts remaining after six prior and the stage | 6 | 2 |
| Import and cold fixture samples | 336 + 87 | 352 + 91 |
| Import sample budget at 256 bytes each | 86016 | 90112 |

- **Mapping.** The [Owner limits](../kernel/arch/x86_64/native_import_roles.zig)
  allow 33 code pages and four stack pages. Add eight runtime pages, one
  workspace, at most 86 reference pages, the disk pages and 80 cache
  pages. The phase 8 disk path in `mapQueryOwner` excludes separate query
  files. Preserve guard gaps and the four kernel DMA pages. The generic
  318-page Make calculation assumes the full 192-page reference allowance.
  Neither calculation grants a new mapping. Check the actual linked sizes.
- **Engine.** The [ELF parser](../kernel/native_elf.zig) caps the file at
  8 MiB and counts up to 2048 pages including its initial 16. The launcher
  checks backing separately against 8192 pages. The 64 MiB writable pool
  is storage, independent of memory backing. Free capacity, fragmentation,
  stack margin and CPU cost remain unknown.
- **Attempts.** Require 90 of 96 before creation even for fixed Make.
  Seven prior attempts leave 89 and must refuse. The separate 8192 service
  request limit includes other activity. Internal 16-byte checks do not
  consume one client request each. Add no measurement mutations or requests.
- **Output and time.** For W writes, the fixture uses 4W + 8 import records
  and W + 5 cold records. Budgeting the host maximum for import alone
  exceeds the [serial capture](../sys-init/scripts/persistent_zsh_serial.py)
  limit of 65536 stdout bytes per boot before normal output. The
  [32-byte failure diagnostic](../userland/experiments/filesystem-service/import-diagnostic.rs)
  has no success channel. Keep the kernel operator limit of 30000 delivered
  ticks and the independent 60-second prompt, 330-second session, 9-second
  stop and 360-second total deadlines. Record monotonic clock resolution
  and cost before interpreting intervals. Do not equate ticks to wall time.

## First bounded implementation

The [witness declarations](../user/storage/openzfs-volume/pool-witness.h)
and [lifetime record](../user/storage/openzfs-volume/pool-lifetime.inc)
permit a narrower check than a full build. Render the two bulk transforms
above. For x86-64, evaluate the existing hook assertion using its selected
declarations and opaque pointers for the three OpenZFS types. A freestanding
Clang 21 syntax check gave this sum in bytes.

| Term in the assertion | Bytes |
| --- | ---: |
| 128 request slots | 2048 |
| Witness including 128 operations | 4152 |
| 64 graph nodes | 1024 |
| One reusable TXG record | 304 |
| Remaining pointers, gates, state and totals | 68 |
| Total against 8192 | 7596 |

The difference is **596 bytes** in the assertion. It excludes section
padding and says nothing about stack or linked fit. Even the offline
report ceiling of 512 bytes would leave only 84 bytes there. Do not copy
the host representation, allocate a trace buffer or alter the failure path.

### Offline retirement totals

In the original [#497](https://github.com/gonz0w/Aether/issues/497) test, the
[bulk host test](../tests/test_openzfs_fs_bulk.py) inserts a call only
in its temporary rendering of the generated retirement body. The
[fixture](../tests/fixtures/openzfs_pool_lifetime.c) kept eight 64-bit
totals under the existing exclusive gate. One counts staged bytes.
Each of the seven roots counts provided write bytes or flush operations
according to its type. Keep the existing completion count. The phase
totals describe synthetic provider work, independent of package length.

After all existing checks, compute a successor before clearing the TXG
record. Overflow marks the observer failed and leaves the previous
totals and current record intact. The original 64 added bytes brought the assertion
to 7660 of 8192 bytes in the host fixture and x86-64 declaration check.
The 532-byte difference excludes the temporary successor on the stack,
code and alignment. The native build still selects the original observer.

### Offline operation binding

For [#500](https://github.com/gonz0w/Aether/issues/500), select one Make
installation per process. The synthetic caller supplies a generation and
profile in one 64-bit tag. The temporary host code copies the tag under
the exclusive gate at successful transaction bind. At retirement, require
the caller to match that copy. Only the selected installation contributes
to the package count, staged bytes and seven phase totals. A separate
home tag advances global completion alone. A missing tag, another profile,
an earlier generation or a changed caller invalidates the run and leaves
the record and prior totals intact.

The package count adds eight bytes. The selected, caller and bound tags
add 24 more. The host and x86-64 declaration checks now total 7692 of
8192 bytes, leaving 500 before accounting for stack or linked costs.

Use Python 3.14.7, Clang 21.1.8 and the host SDK from the
[development prerequisites](DEVELOPMENT.md#source-conventions).
The existing harness reads `zio.c`, `vdev_file.c`, `dmu_tx.c` and
`spa_misc.c` from the [pinned OpenZFS source](OPENZFS-PACKAGE-SPACE.md#what-the-pinned-allocator-provides)
under `.deps/native-current/baseline/source/zfs-<revision>/module/zfs`.
Run from the repository root.

```sh
python3 -B -m unittest discover -s tests -p test_openzfs_fs_bulk.py -v
```

Expect 84 successful retirements and 333141 staged bytes for fixed Make,
88 and 352192 for configurable Make. Each package sequence includes zero-byte
create and rename. Two additional 4096-byte home writes retire after create
and immediately before rename, bringing global completions to 86 and 90. The final writes are 1365 and 4032 bytes respectively.
Each synthetic transaction supplies one 512-byte write per write root and
one flush per flush root. The test checks totals after every retirement.
Failed sync, stale or repeated targets, partial writes, busy state and
overflow in each new counter must yield no successful summary.

This tests provider accounting with synthetic assignment and waits.
It interleaves transactions serially. It cannot authenticate a caller or
separate multiple writers inside one TXG. Require native identity binding,
separate review of any output path and fresh fits before a guest trial.

## Native writer identity and shared transaction groups

For [#504](https://github.com/gonz0w/Aether/issues/504) on b814c2e, keep
three questions separate. Which logical changes did Make request? What
did the pool spend during the observation window? Can any physical cost
be assigned exclusively to Make? The current native path cannot answer
the third question. Keep native holds disabled. The rules below describe
evidence for a future observer. They add no runtime checks.

### Where identity survives

1. The [builder](../sys-init/scripts/build-development.py) uses the
   development-disk engine for both profiles. The
   [store](../userland/experiments/filesystem-service/development-store.rs)
   maps `/dev/pkg/make/import` to Make. The
   [package Owner](../pkg-mgr/development.rs) knows the selected bytes.
   The store saves progress in `install_next` after candidate creation.
   Each progress read checks package and step, then writes a batch or
   verifies and publishes the held candidate. Bind the boot, writer
   generation, fresh operation, profile and exact artifact digest **before
   create**. A batch number or a progress byte cannot identify an install.
2. The [bootstrap](../userland/experiments/filesystem-service/native-development.rs)
   selects the package root. The [native entry](../userland/experiments/filesystem-service/native-home.rs)
   passes the reader value as peer and epoch through
   [activation](../userland/experiments/filesystem-service/home-activation.rs).
   The [service](../userland/experiments/filesystem-service/home-service.rs)
   puts package token 1 and home token 2 in one delegated session.
   The [request loop](../userland/experiments/filesystem-service/names-service.rs)
   serializes requests. The peer and epoch cover both grants. Neither
   identifies the initiating process or a unique installation across boots.
3. The [development policy](../userland/experiments/filesystem-service/development-engine-policy.rs)
   can distinguish a held file by its lease, parent and name. Publication
   checks both directories and the held child for `make-candidate` to
   `make`. At [write dispatch](../userland/experiments/filesystem-service/owner.rs),
   the backend gets a node, offset, bytes and time. The package selection
   and progress step do not travel with them. Correlate the validated
   request with the Owner operation here, including the ordered mutation,
   object and generation once known, offset and exact length. Check create
   against its held parent and verify the resulting child before crediting it.
   A filename or a client-supplied tag alone cannot authorize attribution.
4. [Writes](../user/storage/openzfs-volume/zpl-write.c),
   [create](../user/storage/openzfs-volume/zpl-mutate.c) and
   [publication](../user/storage/openzfs-volume/zpl-import.inc) assign a
   transaction and retain its target. An assigned transaction commits even
   after a later error. On success the provider waits for sync. The
   [generated hook](../scripts/openzfs_pool.py) passes pool and target to
   [pool_repeat_bind](../user/storage/openzfs-volume/pool-lifetime.inc).
   Its one live record and increasing targets prevent reuse. Its epoch
   protects callbacks. Neither proves that all contributors were observed.
   The [mixed bridge](../userland/experiments/filesystem-service/mixed-bridge.rs)
   checks written data, consumes the context and retires the record before
   reopening. Reopen or reply delivery can still fail after retirement.
5. The [kernel grant check](../kernel/arch/x86_64/native_c.zig) compares
   the delegated block recipient's slot and generation. This identifies
   the storage worker. The [queue](../kernel/arch/x86_64/block.zig) checks
   used-ring progress, descriptor and status. A completed sector or flush
   carries no package identity. Keep package disk input separate from pool
   traffic and count each physical completion once.

### Why a successful wait cannot assign cost

In the [pinned source](OPENZFS-PACKAGE-SPACE.md#what-the-pinned-allocator-provides),
[dmu_tx.c](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dmu_tx.c#L1085)
takes a hold on the [open group](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/txg.c#L319-L340).
Multiple transactions can hold that number. Sync drains
[dirty datasets](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dsl_pool.c#L710-L720)
and can process [deferred frees](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/spa.c#L10764).
Even a single observed package bind cannot exclude internal work.
A second service bind on a live or retired target violates the observer
contract. Do not bypass that guard to simulate sharing. A contributor
outside the hook can go unseen. Serial interleaving in #500 exercises
distinct groups and cannot prove that a shared group occurred.

### Decisions for an offline trace

Require a complete ordered chain from the trusted selection through
dispatch, assignment, sync, retirement, reopen and acknowledged result.
Check logical counts separately from pool activity. Use these cases to
review a proposed trace before using it for a comparison.

| Evidence | Allowed conclusion |
| --- | --- |
| One confirmed create, all contiguous writes and a confirmed rename for the same selection | Expect 82 writes and 333141 staged bytes for fixed Make or 86 writes and 352192 bytes for choices. Count both zero-byte mutations. No exclusive physical cost follows. |
| Two confirmed home writes in distinct intervening groups | Global completions rise to 86 or 90. Package counts stay 84 or 88. Include home use in capacity pressure. Reject the clean trial if its expected attempt sequence changes. |
| One target includes Make and home, two installs, internal work or unknown contributors | Keep complete device totals once at pool scope only. Withhold the package cost even for equal byte counts. Never prorate, subtract an idle estimate or assign the group to its last writer. |
| Duplicate bind, stale generation, missing event, counter overflow or incomplete device drain | Invalidate the comparison. Preserve failure evidence. Do not report a partial total as complete. |
| Dirty write followed by error, lost rename reply or restart before reconciliation | Retain the uncertain charge. Fence old writers and inspect candidate and published state under fresh authority before settlement. Never infer rollback from missing acknowledgement or retry blindly. |

Sharing a group does not undo a confirmed logical write. Reject the
unsupported accounting claim without changing filesystem behavior. Even
a clean window measures the whole workload through drain and export.
Do not use it to release a reservation or promise a worst-case bound.
Follow the [restart decisions](PACKAGE-SPACE.md#restart-decisions).

The [twelve host tests](OPENZFS-PACKAGE-SPACE.md#offline-reservation-tests)
exercise synthetic admission, competing writers, recovery and missing or
replayed observations. The [bulk fixture](../tests/test_openzfs_fs_bulk.py)
checks serial separation. The [shared group tests](OPENZFS-MAKE-TRIAL.md#shared-group-evidence)
supply synthetic contributors. Neither fixture enumerates native contributors.
