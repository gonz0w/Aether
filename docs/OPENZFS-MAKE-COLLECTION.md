# Collecting independent Make pool measurements

**Design only. Keep both profiles on hold.** [Issue #562](https://github.com/gonz0w/Aether/issues/562)
proposes one host observer inside a separately reviewed development build
of QEMU and one fixed result per boot. No such build, channel or guest
report exists here. The [offline tests](OPENZFS-MAKE-TRIAL.md#offline-host-queue-tests)
supply observations that a real collector must earn.

Apply this to the [two four-boot sessions](OPENZFS-MAKE-TRIAL.md#two-independent-sessions)
at Aether f35050f. Keep fixed AENFS016 and configurable AENFS019 vanilla
separate. Observe every writable pool request during the kernel interval,
including setup and export. Keep the [guest counts](OPENZFS-MAKE-TRIAL.md#whole-boot-report)
out of the host observer. Only the parent compares the two after stop.

## What the host must see

Use the [QEMU 11.1.1 source review](OPENZFS-MAKE-TRIAL.md#qemu-1111-source-review)
for the device path. Collect synchronously at the sources. An event log
can lose a matched pair before the reader numbers it. Polling can miss
an entire ring wrap. Neither method can repair that gap after the fact.

1. **Bind before launch.** The parent freezes the tool, observer, firmware,
   kernel ELF and load map, ISO, profile, media and prior export chain.
   Allocate one fresh session per profile. Keep its session and operation
   IDs constant across all four boots. Bind each boot to its expected
   writer generation, a distinct attempt number and a new pipe.
   Supply labels through fixed launch arguments. Ignore guest labels
   when establishing identity. Refuse extra drives, a different backend
   or an unexpected accelerator.
2. **Separate firmware.** Arm before the first CPU instruction. Require
   the [single TCG CPU](../sys-init/scripts/run-persistent-zsh.py) to enter
   the pinned [kernel entry](../kernel/main.zig) at the verified mapping.
   Derive instruction sites per image from the linked disassembly and
   verify the executing bytes and address translations. Track slot 5
   from device creation. Reject firmware work still outstanding at entry
   or any further pool request before the kernel queue is ready.
3. **Establish zero.** Correlate the [development path](../kernel/arch/x86_64/native_c.zig)
   and [driver](../kernel/arch/x86_64/block.zig) with the observed reset,
   flush-only negotiation, queue zero page frame and ready transition.
   Require the pinned slot 05.0 child and raw `work` file, no queued
   retry and zero indices. Start the interval clock at this point.
   Check the base against the relocated driver queue. For power-of-two
   depth D from 4 through 256, the available
   index is at byte 16D + 2 and the used index at
   align-up(16D + 6 + 2D, 4096) + 2 within the 12288-byte queue.
   Reject any later reset, remap or rebind. Slot 06.0 is separate
   read-only package traffic on boot 3 only, 651 or 688 sectors.
4. **Close the interval.** Require the pinned successful halt path after
   the last completion. Record the end tick there. Freeze the counts
   and keep all guards armed through shutdown. Late traffic invalidates the result. The parent
   separately requires the [runner's](../sys-init/scripts/run-development.py)
   clean export and halt evidence, complete capture, expected disk
   identity and post-stop hash. No halt string alone starts or ends a
   trusted interval.

### Two paths for one request

Use a single pending identity (boot key, queue, wide ordinal). Assign
ordinals starting at one. Require every transition in order. The first
failure permanently invalidates the boot, even if later counts agree.

| Point | Required observation |
| --- | --- |
| Available store | On the CPU path, observe a committed 16-bit store to the bound available index. Verify old and new values and head zero in the selected ring slot. Increment the wide available count here, independently of device pops. |
| Fresh pop and decode | On the device path, require one matching split pop. Check original opcode, sector range, direction and exact descriptor chain before merging. Count one read (0), write (1) or flush (4) with 512, 512 or zero payload bytes. Reject overlap, batching, retry, detachment or another kind. |
| Backend result | Require raw success before error policy, including for flush. Reject a failed operation even if the guest subsequently receives OK. Never add a merge statistic or count a teardown flush. |
| Entry and publication | Require successful status, the actual used entry store for this ordinal and then the index store after the barrier. Check the mapped destination, head zero and length 513, 1 or 1. Verify each store took effect before crediting the completion by kind. Trace entry or a local index increment is insufficient. |
| Guest-visible advance | On the CPU path observe the first successful changed-index load in the driver's polling loop. Check the actual value loaded and the consumed entry and status through successful `finishRequest`. Count this advance separately from the device callback. Unchanged polls earn nothing. Require consumption before the next submission. |

Both indices must advance by one modulo 65536. At drain, independently
read the two ring indices and compare each with its wide count modulo
65536. Require equal positive wide counts, matching per-kind decoded and
published triples, matching sums and no pending request. If a pair
disappears from device accounting, CPU advances still expose the loss.
For example, 65537 advances and one recorded pair both end at index 1
but disagree by 65536. Never derive either wide count from the other.

A CPU observation must cover committed accesses across translation cache
hits, invalidation, aliases and faults. Do not infer completion from an
instruction about to run. One vCPU does not serialize backend callbacks.
Require a reviewed ordering between the memory operation and observation
on both paths, including a CPU load racing the device store. Reject an
unresolved race, reentry, missing mapping or unobserved write path.
A candidate would instrument only the pinned store and changed-load
sites in translated code, plus the actual device writes. Before relying
on that filter, prove all access paths to those ring fields are covered,
including DMA. A cached translation or an alternate writer that bypasses
observation blocks the trial. Cover the halt path even if the runner
signals the process immediately after reading the serial marker.
No spin, blocking callback or forced device sync is permitted. Proving
these conditions for a specific instrumented build remains open.

## Transfer and acceptance

Propose one private, nonblocking, one-way pipe per boot. The parent owns
both ends initially. Pass only the write end to the direct emulator child
using a narrowly reviewed extension of [capture](../sys-init/scripts/persistent_zsh_serial.py).
Close the parent's writer immediately after spawn. Prevent duplication
and inheritance by other processes. No guest mapping, monitor, network,
new file path or serial multiplexing. Close owned descriptors on every exit.

On orderly shutdown require the actual `vm_shutdown` result to be zero,
vCPU and callbacks quiescent, and the final ring state checked while
the mappings are valid. Preserve the verified snapshot through teardown.
Write once only after ruling out further device activity. Require the
child to fail if a later cleanup error invalidates a sent result. Reject partial
writes, interruption or backpressure without retry. A failed boot may
produce no bytes. A missing report is never a zero-work success.

### Proposed host record

Use exactly 160 bytes, unsigned little-endian integers, no implicit
padding. The following offsets are decimal. This is a private candidate
layout for offline testing. Keep the separate 80-byte guest record unchanged.

| Offset | Bytes | Required content |
| --- | --- | --- |
| 0 | 4 | Literal ASCII `HIO1` |
| 4 | 4 | One byte each for profile 16 or 19, boot 1 through 4, slot 5 and queue 0 |
| 8, 16, 24, 32 | 8 each | Session, writer generation, operation and attempt from the parent |
| 40, 48, 56 | 8 each | Decoded reads, writes and flushes |
| 64, 72, 80 | 8 each | Published reads, writes and flushes |
| 88, 96 | 8 each | Wide available stores and guest-visible used advances |
| 104, 106 | 2 each | Final available and used indices |
| 108 | 4 | Error bits, all zero required |
| 112, 120 | 8 each | Host monotonic start and end ticks for the whole kernel interval |
| 128, 136 | 8 each | Ticks per second and clock resolution in ticks |
| 144 | 8 | Observer transitions charged against the work limit |
| 152 | 8 | Reserved zero |

Require exact expected identities and clock parameters. Reject zero or
maximum identifiers, nonpositive resolution or frequency, reversed or
out-of-window times, arithmetic overflow and every unknown field value.
Use the parent's same monotonic clock and launch-to-stop window. The
parent records the expected whole-boot phase in the attempt manifest.
No pointers, guest payloads or credentials enter the record.

The parent drains the pipe alongside the existing serial streams
through the stop deadline. Accumulate short reads up to 160 bytes plus
one excess-byte probe. On excess, stop accepting data and fail the boot.
Require EOF, a successful child exit, no forced kill, no surviving
process group and all existing runner checks. Reject a second record,
stale attempt, missing EOF or any discrepancy. Bind each accepted
record to the frozen attempt and retain the exact bytes and digest.
Recheck all count, index and budget equations in the parent. Check
512 times the sum of reads and writes for overflow. Compare with the
expected guest row before allowing another boot. Only then construct
`BootEvidence` with zero start and the checked wide end. Require all four
ordered records and compare both guest triples
using [whole_boot](../tests/make_measurement.rs). No partial session
result. Stop both sessions on the first failure and follow the
[cleanup gates](OPENZFS-MAKE-TRIAL.md#decision-gates).

## Proposed ceilings

These proposed prototype limits still require fit checks and approval.
Keep the existing 60, 330 and 360 second deadlines,
including at most 9 seconds for stop. Never extend a deadline for evidence.

| Resource | Per boot |
| --- | --- |
| Observer memory | 4096 bytes preallocated mutable state including encoding, 4096 additional stack bytes per participating thread, at most two participating emulator threads and no new worker. Parent adds at most 4096 bytes of logical collection buffers. |
| Work | At most 65537 pairs and one pending request. Charge five successful transitions per pair and 6 to 64 lifecycle transitions, at most 327749 total. Require the recorded total to be five times the pair count plus 6 to 64. |
| CPU | At most one additional CPU second for collection per boot across child and parent, including filtering, unchanged polls, setup and finalization. Require conservative cost bounds and measured overhead before acceptance. |
| Output | One pipe, two endpoints, one 160-byte write. At most 640 host bytes per session or 1280 for both. With guest records this is 1920 raw bytes across eight boots. No per-request log or added pool I/O. |

Charge one transition per row in the request table. Count each
lifecycle change once. Require at least arm, kernel entry, queue ready,
halt, drain and successful shutdown, in order. Count extra setup changes
against the same limit. Freeze the total before encoding. Reserve 900 ms
of CPU for the child and 100 ms for the parent without borrowing.
Measure host CPU separately from elapsed time. Precharge a conservative
worst-case cost per bounded block of work against the CPU budget and
include the cost of checking the budget. Reject an unpriced path.
Check the limit before each increment. On breach latch failure and
disable further collection. Keep the original stop deadline. Count
all work even if a filter discards it. Transition counts alone do not
bound instruction instrumentation. Before any trial, bound the filter
cost, executable growth, translations, pipe capacity and runtime
overheads separately. Include existing media, manifest, diagnostic and
failure storage in preflight. The raw byte limits exclude these costs.
If the proposed limits cannot be enforced, leave collection disabled.

## Offline acceptance before implementation

First test the parent with fixed byte fixtures and simulated outcomes.
Accept both four-boot profiles, all read fragment boundaries and an exact
wrap. Reject each truncation, trailing byte, replay, swapped profile,
invalid clock or budget, mismatched triple and missing stop evidence.
Inject a failure at each observation point, including a lost full wrap,
an ignored error, skipped stores, a late completion and a failed shutdown
flush. Exercise exact limits and one over. Check cleanup on spawn failure,
full pipe, interrupted write and a writer that never closes.

This proposal trusts the reviewed host, observer and launch manifest.
It cannot detect a compromised emulator or omissions shared by both
observation paths. It does not establish physical durability, identify
writers or price a reservation. The release archive alone does not
qualify a modified emulator. Require separate approval for implementation,
host and guest channels, fresh linked fits and any guest execution.
