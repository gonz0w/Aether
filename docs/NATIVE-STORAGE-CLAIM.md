# Exclusive storage claim

The [#233](https://github.com/gonz0w/Aether/issues/233) experiment gives
one native Rust worker authority over one approved extent on a disposable
QEMU disk. The installer owns operator interaction, target selection and
layout. Aether enforces the binding and completion rules. The separate [GPT command](NATIVE-STORAGE-GPT.md) uses a different grant for
five fixed metadata sectors. The ordinary
[read-only inventory](NATIVE-STORAGE-INVENTORY.md) has no claim operations.

## Reviewed plan and trust boundary

This default-off ABI22 profile permits exactly one write of 512 bytes
of `0xA5` at LBA 2048 (byte offset 1,048,576) on a fresh 64 MiB zero
disk in slot 6. It cannot partition or format media. The live ISO and
1 GiB OpenZFS seed in slot 5 remain read-only and reserved. No NIC,
physical devices, arbitrary payload, user DMA mapping or generic disk
interface is present.

The trusted operator authorizes this plan for the newly prepared blank.
The trusted [launcher](../scripts/storage_claim.py) and independent
reviewer check the actual ISO, backing identities and plan before the
single run. Only the launch owner can attach the media and publish
`opt/org.aether/claim`. The worker has no way to supply or change that
record. The host must keep the private output directory and files under
exclusive control. Cooperating launchers use an advisory POSIX lock on
byte 0 of the blank file. This leaves [QEMU's own lock ranges](https://github.com/qemu/qemu/blob/master/block/file-posix.c)
available. Keep all host descriptors open through reconciliation.
This experiment
assumes a trusted host and QEMU, with no hotplug or outside writers.

The 144-byte approval contains ASCII `AECLM001`, the exact 112-byte
[observation](NATIVE-STORAGE-INVENTORY.md#abi22-profile), then the target
ID (u64), absolute LBA (u64), length (u32), fill value (u8) and three zero
bytes. Integers are little endian. SHA-256 pins the reviewed inputs.
A path, digest, confirmation string or numeric selector cannot grant
authority to another domain.

## Native operations

The [storage owner](../kernel/native_storage_claim.zig) is local to the
single BSP. Sys-init supplies the snapshot and closes inspection before
launch as in #232. Only live worker slot 0, generation 1 in the approved
image may invoke these operations via `int 0x81`. R10, R8 and R9 must be
zero. The operations have no user pointers.

| RAX | RDI | RSI | RDX | Success |
| --- | --- | --- | --- | --- |
| 0x27012 acquire | 0xf103 | backing ID | observation generation | 0xf104 |
| 0x27013 apply | 0xf104 | absolute LBA | length in bytes | 512 |
| 0x27014 release | 0xf104 | 0 | 0 | 0 |

Acquisition reserves the device before rechecking the reviewed observation,
PCI configuration, approval, roles, ancestry, IDs, geometry and use flags.
Apply checks them again before submission. A changed binding retires the
claim. Live media, the pool and every alias are excluded. The worker cannot
transfer the claim. A second acquisition fails while held, even by the same
worker. Release consumes the grant permanently, including before apply.
Exit, fault or forced stop revokes the holder before slot reuse.

Errors are -13 for wrong caller, selector or unauthorized target, -16 for
a competing acquisition, -116 for stale generation or failed revalidation,
-22 for invalid extent or reserved fields and -9 for an inactive or spent
operation. A failed preflight never submits a write. A worker may correct
an invalid extent only while its existing claim is still held.

## Completion and recovery

Apply is synchronous with local interrupts disabled. The existing
[legacy VirtIO block transport](../kernel/arch/x86_64/block.zig) uses
its statically reserved queue and buffers. It checks writable status,
capacity, 512-byte logical and physical sectors, and flush support before
enabling DMA. Geometry follows the
[VirtIO block configuration](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html).
The driver reads the sector to confirm zeros, writes it once, waits for
device completion, waits for flush completion, and reads back every byte.
It checks the used entry, returned length and status for each operation.
Success requires a confirmed device reset, disabled PCI bus mastering
and cleared queue address. DMA backing stays reserved until VM teardown.
Flush covers the virtual device cache. Physical power-loss durability
is outside this experiment.

The owner marks the operation pending before submitting work. Holder
termination cannot race this synchronous call. Pending revocation or lost
completion poisons the claim (-5 in the host control). In the guest a
timeout, invalid completion, I/O error, mismatch or uncertain shutdown
halts the experiment. No cleanup path retries the write. On any failure
stop the VM, preserve receipts and reconcile the entire media set before
considering a new authorized attempt. Missing evidence leaves the outcome
unknown. Never rearm the run directory or reuse an uncertain target.

## Focused check and launch

Use the [inventory prerequisites](NATIVE-STORAGE-INVENTORY.md#reproduce-the-experiment).
Preparation requires a fresh `userland/build/claim233` and opts into
`-Dnative-storage-claim=true` alongside the private inventory profile.

```sh
python3 -B scripts/native_installer.py claim check
python3 -B scripts/native_installer.py claim prepare
```

Check the printed target ID, generation, extent, payload and full media
bindings against the authorized plan. After independent review and explicit
execution approval, supply the reviewed ISO and plan digests once.

```sh
python3 -B scripts/native_installer.py claim boot "$ISO_SHA256" "$PLAN_SHA256"
```

The attempt is consumed before preflight. The 30-second offline guest
check expects the [client](../userland/experiments/installer/client.rs)
to reject protected media, stale generation, duplicate acquisition,
bad selectors, invalid extents and replay. Only after verification and
release does it emit `Claim verified and retired`. The launcher sends 2
to close the session, checks normal exit, one reclaim and halt, and reaps
QEMU. It compares the ISO and seed hashes and checks every target byte
against the expected result. Inspect `run/reconcile.json` together with
the serial transcript, launch command and stop receipt. Keep compact
receipts and remove disposable media after successful review.
