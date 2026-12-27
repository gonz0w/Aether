# Measuring OpenZFS costs for Make

**Offline tests only. Do not start a guest.** [Issue #488](https://github.com/gonz0w/Aether/issues/488)
asks how much storage, memory, I/O and time the existing package path
uses before adding a reservation. Keep native holds disabled. The
[assessment](OPENZFS-PACKAGE-SPACE.md) predicts logical work. The current
runner can check publication and persistence but cannot attribute peak
space or prove writer drain. Instrumentation and execution need separate
review and owner approval.

## Two independent sessions

Use public Aether 3378a60 as the design reference. Propose one sequential
pass through each row, fixed first. Follow the [disk procedure](../sys-init/docs/DEVELOPMENT-IMAGE.md#read-only-make-disk)
and [choice procedure](../sys-init/docs/DEVELOPMENT-IMAGE.md#four-configurable-make-packages).
Use a new private session and a fresh 64 MiB writable pool from the same
pinned fixture for each row. Never attach an operator disk, installer
image, network or another session's pool.

| Profile and runner flag | Import medium | Installed bytes | Executable bytes |
| --- | ---: | ---: | ---: |
| AENFS016 `--with-package-disk` | 651 × 512 | 333141 | 296016 |
| AENFS019 `--with-make-choices` | 688 × 512 | 352192 | 302960 |

Check the [fixed disk](../kernel/native_fs_package_import.zig),
[choice table](../kernel/native_make_choices.zig) and
[client lengths](../pkg-mgr/development.rs) independently. Exclude the
64-byte header in both rows. Exclude 107 trailing bytes on the fixed
disk. Include the configurable padding. Require the independently reviewed
256-byte table and matching disk and installed digests for `vanilla`.
The other three choices share the size but can compress differently.
Leave lean, docs and corrected for separately approved fresh sessions.

For each profile freeze one ISO. Run these four automated
[checks](../sys-init/scripts/run-development.py) in order. Require the
same pool identity and previous successful export hash at each handoff.
Keep the writable fixture at slot 5. Slot 6 must be absent except in step 3.

1. `first` creates saved data and imports bytecount and wc on the fresh pool.
2. `install` checks saved data and imports toybox-dev. Keep
   this export as the pre-Make reference. Do not restore it for a retry.
3. `make-install` attaches only the matching read-only package disk via
   `--package-disk`. Add `--make-choice vanilla` only in the second row.
   Require initial absence, one publication and duplicate refusal. Confirm
   unchanged medium identity and digest through shutdown.
4. `make-cold` omits both import arguments. Require no installation,
   matching Make identity including the selected choice where applicable,
   saved `abcdef`, prior package verification and bytecount output `6`.

Both Make checks must list and verify the package, refuse `-f bad` and
run only the pinned `--version` invocation successfully. Require complete
capture, clean export, halt and confirmed process group exit every time.
Stop the entire trial at the first discrepancy. No retries.

## Measurement plan

Before boot approval, require a reviewed observer and a host check of its
records. Use fixed counters and high-water marks in preallocated memory.
Bound record count and bytes before linking. Account for the observer's
own pages, stack, CPU and output in the fit. No extra pool writes, forced
syncs, grants or per-request console logging. Reject lost, saturated,
reordered or uncorrelated samples. The [file-vdev observer](../user/storage/openzfs-volume/pool-vdev-hooks.inc)
and [phase-specific memory counters](../user/storage/openzfs-volume/import-memory.inc)
are investigation leads. Require evidence of coverage in the actual linked
images before using either.

Key each record by session, boot, writer generation, operation and phase.
Record monotonic start and end ticks with frequency and resolution. Keep
host deadlines separate. Sample after import of the pool, before package
create, across every write and sync, at rename, after destination check,
at admission close, after drain and through export. On cold boot isolate
pool reopen, lookup, verification, launch and export. Keep whole-boot
totals alongside those intervals so background work stays visible.

| Question | Required observation |
| --- | --- |
| How much space was at risk? | At allocator charge and release, track pool allocated bytes, dataset usage, adjusted available bytes and minimum headroom. Capture peak live allocation above the pre-create baseline through sync and export. Break out data, metadata, overlapping old and new blocks and pending frees by transaction group. Count a free only when reusable. |
| How much work reached storage? | Count submitted and completed reads, writes, errors, bytes and flushes at the writable device. Separate package input traffic. Report pool bytes written divided by installed bytes for the stage, plus late writes through export. Keep unrelated or unattributed traffic visible. |
| What was resident? | Track peak live heap, cache, dirty data, stack per worker, mapped pages and simultaneous backing bytes for Owner and filesystem service. Identify shared backing. Report observer overhead separately. Never sum independent peaks as a simultaneous peak. |
| When did writes stop? | Timestamp admission closure, last accepted request, last completion, final sync and export. Count queued, active and outstanding device work per generation. Measure closure to confirmed drain in milliseconds. Require all writer paths fenced, no late acceptance and zero outstanding work before reuse. |
| What did recovery read? | Count name lookups, client calls and bytes per full pass separately from physical pool I/O and cache hits. Time cold reopen through verified close and report launch separately. A clean cold read cannot price an interrupted repair. |

For the shared dataset include home and bootstrap work in the totals.
Do not infer allocator peaks from device traffic or subtract final free
space from initial free space to size a hold. If the service cannot
identify every writer or distinguish drain from a successful reply, report
that gap and stop. A stopped VM alone cannot supply the missing interval.

## Check the counts

Compare one successful stage against the [logical counts](OPENZFS-PACKAGE-SPACE.md#cost-of-one-successful-stage).
Count attempts at the [policy gate](../userland/experiments/filesystem-service/development-engine-policy.rs)
including refusals that consume budget. Record actual prior usage. Six
prior attempts are a boundary example, never an instruction to add writes.

| Stage or pass | Fixed | Vanilla |
| --- | ---: | ---: |
| 4096-byte writes in batches of at most five | 82 in 17 | 86 in 18 |
| Create, writes and rename with successful sync waits | 84 | 88 |
| Attempts left from 96 given six prior | 6 | 2 |
| Internal checks in pieces of up to 16 bytes | 20822 | 22012 |
| Client reads for candidate and destination together | 164 | 172 |
| One full cold verification pass | 82 calls for 333141 bytes | 86 calls for 352192 bytes |

Separate [internal reads](../userland/experiments/filesystem-service/mixed-bridge.rs)
from client calls. List, duplicate handling, verification and launch can
add work outside the stage. A sync wait need not equal one device flush.
Time assignment, commit, sync wait and context reopen separately. With
seven prior attempts only 89 remain. The 90-attempt preflight must refuse
before create even for fixed Make. Check that case offline only.

## Offline measurements

Run the [reservation tests](OPENZFS-PACKAGE-SPACE.md#offline-reservation-tests)
for [#491](https://github.com/gonz0w/Aether/issues/491). The
[observer](../tests/make_measurement.rs) samples the model's create, write
and rename transitions and checks the retained charge after restart.
It covers the Make stage of boot 3 and one cold pass in boot 4.
This phase model omits the first two boots, package media and OpenZFS code.

Each mutation contributes a progress sample and a sync sample. Three
passes contribute one record per chunk. Nine more cover baseline, reopen,
launch and both shutdown sequences. The host fixture buffers 423 records
for fixed Make or 443 for configurable Make, at most 256 bytes each.
The checker consumes one record at a time and returns a report of at most
512 bytes only after the final export and end of input. These host bounds
exclude container and stack overhead.

The fixture supplies synthetic space and memory snapshots, synchronous
device deltas, read lengths, writer state and millisecond ticks starting
anew on each boot. The stage ledger travels with the charge across restart.
Check shared backing once per sample, peak growth above baseline through
export, minimum adjusted space, mutation-to-sync time, fence-to-drain
time and reopen through the final cold read. Keep stage, late and cold
device totals separate from logical reads. Any provider error or lost
coverage must set the invalid flag. Test missing, repeated and stale
records at every position, including the final export.

A passing report establishes accounting for these inputs only. The model
cannot observe allocator events between samples, separate transaction
groups, measure per-worker stacks or prove that every writer stopped.
The kernel now counts writable queue events separately. The trial still
needs an independently checked record spanning each boot, including
final drain and export, and fresh linked resource fits.
Do not use fixture values to size a reservation.

See the [native counter assessment](OPENZFS-MAKE-COUNTERS.md) for the
selected hooks, resource limits and gaps in both profiles.

### Shared group evidence

The [#507 tests](https://github.com/gonz0w/Aether/issues/507) pair each
Make mutation with a matching sync target. Targets must increase across
mutations. Gaps are allowed. Only sync carries evidence about other
contributors. The fixture adds no records and retains the size limits
above. Run the [host suite](OPENZFS-PACKAGE-SPACE.md#offline-reservation-tests).

For each sync, add eight synthetic sectors to the existing sixteen
pool write sectors. Rotate through home, another install, internal work and an
unknown contributor. Then repeat with every contributor unknown. Both
traces must show the same pool traffic, including one flush per group.
The extra writes model activity outside the selected service ledger.
An extra charged service attempt invalidates the clean trial.

| Profile | Make mutations | Make staged bytes | Pool sectors written during stage | Pool bytes written during stage |
| --- | ---: | ---: | ---: | ---: |
| Fixed | 84 | 333141 | 2016 | 1032192 |
| Configurable | 88 | 352192 | 2112 | 1081344 |

Count known shared groups and groups with unknown contributors separately.
Even when no companion is observed, report physical traffic only at pool
scope. Missing device coverage invalidates the entire report even when
submitted and completed totals agree. The coverage flag is a synthetic
input. It cannot prove native coverage or authorize settlement.

### Writable queue evidence

For [#511](https://github.com/gonz0w/Aether/issues/511), follow the
[development kernel](../kernel/arch/x86_64/native_c.zig) from
`initializeWithPackage` to `blockOperation`. The
[device selection](../kernel/arch/x86_64/package_block.zig) separates
the writable pool in slot 5 from optional package intake in slot 6.
The [pool queue](../kernel/arch/x86_64/block.zig) publishes the available
index before notification. Count submission at publication. Match the
next used index, descriptor head zero and successful status before
counting completion. For [#515](https://github.com/gonz0w/Aether/issues/515),
both Make disk profiles also require the exact number of device-written
bytes. A read returns 512 data bytes plus one status byte. Writes and
flushes return only the status byte. After the DMA barrier, check the
current used entry before advancing the wrapping sequence or copying read
data. A length mismatch stops the kernel with DMA retained. The separate
claim wrapper keeps its existing check. Package intake uses its own queue.

For [#532](https://github.com/gonz0w/Aether/issues/532), the two Make disk
profiles keep six 64-bit counters in kernel memory for one boot. Each
read, write and flush has separate submitted and completed counts.
The serialized driver increments the submitted count just after publishing
the available index, before notifying the device. A range refusal adds
nothing. A timeout or rejected completion leaves a submission outstanding
and stops the kernel. Only a validated completion increments its count.
The counters survive a 16-bit ring wrap. Slot 6 traffic stays separate.

Compare each pair between requests. Reject mismatches, saturation and
totals that cannot represent the request count or payload bytes. Each read
or write transfers 512 payload bytes. Flushes and status bytes add none.
The offline check reserves the maximum 64-bit request count as invalid.
Equal counts alone cannot prove writer fencing, export or attribution.
The counters have no reporting channel. Recheck both linked images before
a trial because alignment can add more than the 48 bytes of counter state.

Run the offline regression from the repository root with Zig 0.16.0.

```sh
zig test kernel/native_block_test.zig
zig test kernel/arch/x86_64/package_block.zig
zig test kernel/native_storage_claim.zig
```

The [pool test root](../kernel/native_block_test.zig) includes the driver
test. Look for `pool completion checks the current used entry before advancing`.
It checks simulated ring entries at depths 4 and 256, including sequence
wrap, wrong head, stale index, device failure and incorrect lengths.
The counter tests also check unmatched submissions, per-operation totals,
saturation and the unmeasured path. These tests use no real DMA.

The host fixture streams one pending request at a time. Bind the request
to the expected key, sample ordinal, operation kind and full sequence.
Only the ring index wraps at 16 bits. Match each interval against supplied
start and end counts and check continuity from zero on each modeled boot.
Missing a whole pair must fail even if the remaining totals agree. The
fixture supplies synthetic boundaries and device roles. It cannot detect
a source that omits traffic from both the trace and its boundaries.

Count 512 payload bytes per read or write and zero per flush. Each cold
chunk models eight reads even for a short logical tail. Each export adds
one separate sector write. Ignore the 651 fixed or 688 configurable
package reads. Limit each synthetic interval to 25 pool requests and
738 input events including package markers. These bounds cover the
largest shared sync and package snapshot without storing an event log.
They do not set native limits.

## Whole-boot report

[Issue #538](https://github.com/gonz0w/Aether/issues/538) tests a host
fixture only. Run the [reservation tests](OPENZFS-PACKAGE-SPACE.md#offline-reservation-tests)
and look for both `whole_boot_` cases. No guest produces this format.
There is no new output channel or native resource allowance.

Take one 80-byte record per boot in the order above. Require exactly
320 bytes per session, 640 for both profiles kept separate. Use byte
offsets from the start of each record and little-endian unsigned integers.

| Offset | Width in bytes | Value |
| --- | --- | --- |
| 0 | 4 | Literal ASCII `AIO1` |
| 4 | 1 | Decimal 16 for fixed or 19 for configurable vanilla |
| 5 | 1 | Boot number from 1 through 4 |
| 6 | 1 | Writable pool slot 5 |
| 7 | 1 | Reserved zero |
| 8, 16, 24 | 8 each | Session, writer generation, operation |
| 32, 40, 48 | 8 each | Submitted reads, writes, flushes |
| 56, 64, 72 | 8 each | Successfully completed reads, writes, flushes |

Before parsing, obtain the expected profile and four keys independently.
Bind a fresh session and planned operation to the pinned inputs above.
Check each generation against the expected writer for that boot. Require
the pool and export chain above. Never infer these bindings from a record.
Reject zero or maximum identifiers and any change of session or operation.

Require independent slot 5 counts by kind from zero before the first
request through the last export, including unrelated traffic. Set
`BootEvidence.complete` only with uninterrupted observation, a drained
queue after export, no later requests and confirmed clean shutdown.
Missing proof invalidates the session. Compare both triples separately
to those counts. Their common sum must equal the independent final
request position and be positive and below the unsigned 64-bit maximum.
Reject overflow in the sum or combined sector bytes. Return four totals
only after all checks pass. The checker retains no request log.

The fixtures script the first two boots. For boots 3 and 4 they add five
background reads per boot to the phase model, including export traffic,
and compare against separate formulas. These examples cannot prove real
coverage, detect loss shared by both sources or prevent replay of a whole
session with stale external evidence. A native observer and independent
capture still need design and review. Whole-boot totals cannot establish
writer drain, attribute costs to Make or price a reservation.

## Independent host observations

**Hold both profiles.** For [#542](https://github.com/gonz0w/Aether/issues/542),
neither the current runner nor the inspected QEMU event fields establish
`BootEvidence.complete`. A matching disk hash can survive any number of
extra reads or flushes. Matching totals can hide a missing request and
completion. Keep the [whole-boot report](#whole-boot-report) synthetic.

### Inspect without booting

From the public source root, use the [pinned version](../boot/dependencies.json)
and the event declarations installed with that executable. These commands
only inspect files and print help. They neither attach media nor open a monitor.

```sh
qemu=$(command -v qemu-system-x86_64) || exit 1
events=/opt/homebrew/share/qemu/trace-events-all
shasum -a 256 "$qemu" "$events"
"$qemu" --version
"$qemu" -device virtio-blk-pci,help 2>&1 | grep -E 'request-merging|account-|[rw]error'
"$qemu" -trace help 2>&1 | grep -E '^(virtio_blk_|virtqueue_|virtio_set_status)'
grep -E '^(virtio_blk_|virtqueue_|virtio_set_status)' "$events"
strings "$qemu" | grep -Ex 'query-blockstats|(rd|wr)_(bytes|merged)|(failed_|invalid_)?(rd|wr|flush)_operations'
```

The inspected QEMU 11.1.1 executable had SHA-256
`25afcb2986e4a0f2c567de17273f55de3c99792b78a07c99e923bb62024c088f`
and the declarations had SHA-256
`b34f506579a9d20b050eb99564e869e17db4f1d73917133c073a456957c3687b`.
Reassess changed inputs. Help and strings identify candidates only.
This inspection used no running machine, live replies or emulator source
to establish event ordering, loss behavior or counter semantics.

### Compare at the writable queue

The [base command](../sys-init/scripts/run-persistent-zsh.py) uses raw
writeback drive `work`, serial stdio, `-monitor none` and no QMP channel.
The [development runner](../sys-init/scripts/run-development.py) assigns
`work` to PCI slot 5 for both disk roles. In boot 3 only, exclude the
read-only `packages` drive in slot 6 for both the 651-sector fixed and
688-sector vanilla choices media. Bind the host device to the pinned
pool file and slot on each boot. Never subtract the package size from
combined traffic or identify the device by request order.

The [driver](../kernel/arch/x86_64/block.zig) resets slot 5 during
`attach`, selects queue zero and sets status 7 before issuing requests.
A host count from emulator launch could include firmware reads. Require
an independently identified handoff to that queue with no pending work
before the first Aether request. Reject ambiguous resets or a later
rebind. Neither the first shell prompt nor a guessed firmware offset
defines a zero baseline.

| Candidate | What prevents acceptance |
| --- | --- |
| Host file bytes or backend calls | Cache activity and merging can change the number of operations. Two adjacent sector writes and one 1024-byte write have the same byte total. Neither proves two successful completions. |
| QMP `query-blockstats` | The binary names read, write, flush, merged, failed and invalid counters. Device help shows merging on and failure and invalid accounting on auto. No verified snapshots bracket the driver lifetime. Do not infer success from absent fields or add merged counts to operations without verifying the accounting layer. |
| Virtio block trace | `virtio_blk_handle_read` and `virtio_blk_handle_write` expose device and request pointers, sector and length. `virtio_blk_req_complete` supplies status without an opcode. No explicit block flush submission appears in the inspected list. An unmatched completion could also follow a lost read event. |
| Generic queue trace | `virtqueue_pop` exposes descriptor counts and `virtqueue_fill` exposes length. Neither names a block opcode or PCI slot. `virtqueue_flush` has a queue and count, insufficient to identify a disk flush. Pointer reuse and a missing pair defeat simple pairing. |

### Acceptance for a future observer

First review the matching emulator source offline for a way to count
decoded requests before merging and final used entries after status and
length are known. Prefer an existing observation point if it meets all
conditions. Do not enable a monitor, change merging or patch QEMU here.

- Start observation before firmware. Keep firmware traffic separate and
  count all slot 5 traffic in the verified Aether interval, including
  setup, background work and export. Reject unclassified activity.
- Exploit the driver's single outstanding request. Keep one pending
  identity, a nonwrapping sequence, six checked counters and a sticky
  failure flag per boot. Require explicit read, write or flush and one
  successful matching completion. Check 512, 512 or zero payload bytes
  respectively and used lengths 513, 1 or 1 including status. Reject
  overlap, retry, failure, overflow, unknown kind or lost coverage.
- Require independent continuity from the source through collection.
  Numbering after receipt cannot expose a dropped pair. Bound output
  and processing before any trial. Never assume a per-request trace
  fits the [serial collector](../sys-init/scripts/persistent_zsh_serial.py)
  limits of 65536 stdout and 4194304 stderr bytes.
- Keep observing through export and clean halt until further queue work
  is impossible. Reject pending or late traffic and require a complete
  final observation before teardown can destroy it. The runner signals
  the process group after the halt marker and checks EOF and group
  absence. Those checks alone cannot establish device drain. Preserve
  the existing stop deadlines and reject any uncertain capture or stop.

Only then compare the independent counts with both triples on all four
boots of each session. Even agreement would measure virtual device work.
It cannot establish physical durability or assign shared costs to Make.

## QEMU 11.1.1 source review

**Keep both profiles on hold.** For [#546](https://github.com/gonz0w/Aether/issues/546),
the best host comparison is one decoded request paired with one published
used entry. QEMU's existing totals can cross-check that comparison.
They cannot independently establish the interval or successful publication.

The [release archive](https://download.qemu.org/qemu-11.1.1.tar.xz)
matched the source digest in the installed 11.1.1 Homebrew formula.
Verify the local archive before reading members. Stop on a mismatch.

```sh
echo '079ffbff8a7111bbc89022107cbabf3bbfd614d5fc9d7cc675991196aca12482  qemu-11.1.1.tar.xz' | shasum -a 256 -c - || exit 1
tar -xOf qemu-11.1.1.tar.xz qemu-11.1.1/VERSION
tar -xOf qemu-11.1.1.tar.xz qemu-11.1.1/hw/block/virtio-blk.c | nl -ba
```

Expect `11.1.1`. Substitute the paths below under the same archive prefix.
This checks release source against a local pin. It does not prove how
the installed binary was built. No guest or monitor was used.

### Identify the interval

For every boot in [both sessions](#two-independent-sessions), follow
`hw/virtio/virtio-blk-pci.c` (`virtio_blk_pci_realize`) to the child block
device. In `hw/block/virtio-blk.c`, `virtio_blk_device_realize` selects
the backend and creates queues. Bind the actual PCI function 05.0, child,
backend named `work`, verified pool file and queue zero together. Exclude
06.0 even when its sector sizes match. Reject a changed binding.

The [legacy driver](../kernel/arch/x86_64/block.zig) negotiates only
the flush feature for this pool. Follow `virtio_ioport_write` in
`hw/virtio/virtio-pci.c` through status reset, queue selection, page
frame and driver-ready status. A reset invokes `virtio_bus_reset`
in `hw/virtio/virtio-bus.c` and `virtio_reset` in `hw/virtio/virtio.c`.
The block reset drains the backend and can discard queued retries.
It provides no fresh backend accounting baseline. Firmware can also
configure the device. Require an independently verified handoff to
the pinned kernel and its queue before the first request. Status 7
alone cannot identify that handoff. Reject any subsequent reset.

### Pair requests and completions

Follow these points in `hw/block/virtio-blk.c` and `hw/virtio/virtio.c`.

1. Track each fresh `virtqueue_split_pop` through `virtio_blk_get_request`.
   Check the original type in `virtio_blk_handle_request` before flag
   masking. Accept only 0, 1 and 4 with the driver's exact descriptor
   layout. Count a valid read or write after range validation and before
   buffering, and a flush at `virtio_blk_handle_flush` before dispatch.
   The existing read/write trace precedes range validation. Invalidate
   malformed pops, detached requests and unknown operations.
2. Capture the raw result in `virtio_blk_rw_complete` or
   `virtio_blk_flush_complete` before error policy. Require zero.
   `virtio_blk_handle_rw_error` can report failure, stop and enqueue,
   or ignore an error and allow OK status. The unchanged drive defaults
   report reads and stop writes on ENOSPC, reporting other write errors.
   Flush uses write policy. See `blockdev.c` (`blockdev_init`),
   `hw/block/block.c` (`blkconf_apply_backend_options`) and
   `block/block-backend.c` (`blk_get_error_action`). Reject retries.
   `virtio_blk_dma_restart_bh` can decode again without a fresh pop.
3. `virtio_blk_req_complete` traces before storing status and calling
   `virtqueue_push`. Require OK status and a matching head zero with
   used length 513 for reads or 1 for writes and flushes. Verify the
   actual split-ring entry write in `vring_used_write` and the subsequent
   index store in `vring_used_idx_set` after the write barrier. The
   `virtqueue_flush` trace precedes that store. Missing caches can skip
   guest writes while the local index advances. Reject skipped writes,
   disabled queues and unexpected index changes. Only the ring index
   may wrap. Publication still needs comparison with guest consumption.

### Check the totals and final boundary

In `submit_requests`, merging N requests adds N minus one to the merged
counter. The completion loop follows `mr_next` and accounts each original
request. Two successful merged sector writes therefore add two write
operations, 1024 bytes and one merge. Adding the merge again gives a
false third write. Any such overlap contradicts this serialized driver.

In `block/accounting.c`, `block_account_one_io` counts completed bytes
and operations separately from failures. Invalid requests have their
own counters. In `block/qapi.c`, inspect the backend branch of
`qmp_query_blockstats` and `bdrv_query_blk_stats` for `work`.
Do not sum backing nodes. A successful flush accounts zero payload
bytes and one operation. In `block/io.c`, `bdrv_co_flush` can skip
a layer's disk flush when the write generation is unchanged.

On orderly teardown, `qemu_cleanup` in `system/runstate.c` calls
`vm_shutdown` without checking its result. In `system/cpus.c`,
`do_vm_stop` drains and flushes backends. This host flush is outside
the guest request count. Require a checked stop result, no pending or
late work, and final evidence before backend closure. A forced kill
cannot supply this evidence. Keep the existing clean halt, capture and
process cleanup checks.

## Offline host queue tests

For [#555](https://github.com/gonz0w/Aether/issues/555), run the
[reservation suite](OPENZFS-PACKAGE-SPACE.md#offline-reservation-tests)
and look for three `host_queue_` tests in the
[host model](../tests/make_measurement.rs). These tests use synthetic
observations only. No QEMU process or monitor is involved.

- `matches_four_boot_reports` scripts setup, import and cold traffic for
  both profiles. Compare the resulting counts with the formulas and the
  four guest-format records. A different operation mix with the same
  request total must fail. The script groups operations by kind for
  counting and makes no claim about native timing or ordering.
- `requires_wide_continuity` accepts 65537 reads and rejects a missing
  middle interval or a whole missing wrap. After one or 65537 requests
  both 16-bit indices read 1. Require separate full-width advance counts
  for the available and used rings at drain. Neither may be inferred from
  the number of pairs received.
- `rejects_bad_transitions_and_shutdown` removes and repeats each step
  for reads, writes and flushes. Reject a wrong key, slot or queue,
  a retry, an ignored backend error, skipped entry or index writes,
  a bad completion, missing export, late traffic or failed stop.

The checker accepts a verified zero handoff, then one decode and one
publication at a time for slot 5 queue zero. It keeps six counters,
one pending request and a wide position. It exits on the first failure
and publishes no partial result. The synthetic limit of 65537 pairs per
boot bounds all counters and allows one wrap. Only the ring indices wrap.
Require drain, successful stop and end of input before returning evidence.

The fixture supplies the handoff, advance counts, ordered store evidence
and clean stop. A real observer still needs independent sources for each.
Loss shared by the stream and its witnesses can escape detection. These
tests grant no runtime access and establish no native coverage.

The [host collection design](OPENZFS-MAKE-COLLECTION.md) maps these
synthetic observations to proposed measurement points, resource ceilings
and rejection checks. Collection remains disabled.

## Decision gates

- **Before scheduling**, bind source and observer revisions, OpenZFS pin,
  tool versions, firmware, QEMU, ISO, fixture, pins and media by digest.
  Require fresh linked and runtime budget reviews under the existing
  [capacity limits](../pkg-mgr/docs/DEVELOPMENT-CAPACITY.md), including
  four device pages, 320 Owner pages and the 320 KiB execution window.
  Require bounded CPU, I/O, memory, shutdown and private evidence storage
  with room for failed runs. Reject missing fits or any need to raise a
  limit. Obtain separate approval for the exact eight boots.
- **During a run**, retain the [serial limits](../sys-init/scripts/persistent_zsh_serial.py)
  of 60 seconds to first prompt, 330 per session including the stop window
  of up to 9 seconds, and 360 total per boot including cleanup. Eight
  boots allow at most 2880 seconds of boot time. Do not borrow unused time.
  On failure use only bounded shutdown. If stop is uncertain, isolate the
  session and escalate. Never reopen, repair or reuse suspect media.
- **After confirmed stop**, follow [compact retention](DEVELOPMENT.md)
  on success and failure. Keep complete results, counters, commands,
  source, tool and media hashes, stop evidence and failure summaries.
  Cap each log at 1 MiB, keeping its tail and original digest if larger.
  Remove generated disks and images from the trial's own scratch after
  final use. Retaining failed media requires an explicit owner exception
  for a specific investigation. Never clean a live or uncertain session.
  Report observed peaks and remaining margins per profile with unknowns
  explicit. A missing sample invalidates the comparison even if Make ran.

A complete pair can guide a pressure experiment. It cannot bound worst
case allocation, establish durability or enable reservations. The current
path has no durable hold record to measure. Before a later fault trial,
specify its placement, independent history and protected recovery space.
Then separately budget competing writers, exact fit and one byte short,
interruptions around dirty writes and publication, lost settlement replies
and stale history under the [restart rules](PACKAGE-SPACE.md#restart-decisions).
Keep uncertain charges and block fresh work until reconciled.
