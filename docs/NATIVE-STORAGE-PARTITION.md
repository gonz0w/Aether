# OpenZFS creation partition

The private `native-storage-root` kernel profile gives the first OpenZFS
engine a 254 MiB block device inside the [fixed GPT layout](NATIVE-STORAGE-GPT.md).
It defaults off. The [root-pool command](NATIVE-ROOT-POOL.md) uses this
grant for creation and a separate read-only grant for cold verification.
The installer owns selection and confirmation.

## Launch binding

The [host handoff](../scripts/storage_partition.py) assumes a trusted
offline launcher, private directories, immutable firmware inputs, no hotplug
and no outside writers. The launcher supplies fresh nonzero generation,
three distinct GPT GUIDs from the reviewed disk, reviewed media records
and separate SHA-256 pins for the ISO and plan. Retain the exact media
records with the plan. The plan alone omits timestamps and file hashes.

Use one new run directory per prepared target. The helper opens the
media, locks the target and checks direct descriptor identities, sizes,
timestamps and hashes. It verifies both GPTs, including types, checksums and placement,
and requires all bytes outside the approved metadata to be zero. The ISO
and slot 5 seed stay read-only. Only slot 6 can accept writes. The caller
must pass the supplied descriptors and arguments together, keep the context
open and reap the child before calling `confirm_stopped()`. This is a trusted
assertion. The helper starts no process.

The `opt/org.aether/roots` firmware record contains 2,728 bytes in order.

| Offset | Bytes | Content |
| ---: | ---: | --- |
| 0 | 8 | `AEZFS001` |
| 8 | 112 | Exact [inventory](NATIVE-STORAGE-INVENTORY.md) including generation, backing IDs and geometry. Target row ends in `06 08 02 00 00 00 00 00` |
| 120 | 48 | Disk, EFI and ZFS GUIDs in GPT byte order |
| 168 | 2560 | Approved sectors 1048543, 1048575, 2, 1 and 0 |

The [kernel owner](../kernel/native_partition.zig) matches the separate
inventory, GUIDs and extents. It checks PCI and geometry, compares all 67
metadata sectors against the plan and zero array tails, then checks the
binding again. Only the kernel reads metadata. The host supplies the
whole-disk blank check and the file-to-device binding.

## Transfer and lifetime

Use the private ABI26 storage writer with the distinct `AENRT001` envelope.
The supervisor in slot 2 has no disk I/O. It can launch only slot 0 once
and use selector `0xf101` for region transfer `0x27005` to that live
generation-1 handle. The three little-endian u64 fields must equal
`[0, 520192, 7]`. A valid request consumes the transfer even on acquisition
failure. Ordinary whole-disk attachment and delegation are disabled.

The engine domain alone can query `0x27006` for `[512, 520192, 7, 0]`,
read or write exactly one sector per call at relative LBAs 0–520191
(`0x27000`, `0x27001`), flush (`0x27002`) and close (`0x27004`).
Bounds and user mappings are checked before the data request. The kernel
adds 526336 only after validation. Flush applies to the underlying device,
which has no other writer. The existing queue, service limits and cleanup
checks apply. The plan lives in BSP-owned memory outside the kernel stack.

Close, exit, fault, forced stop or supervisor loss retires access. Shutdown
requires verified reset, disabled bus mastering and an inactive queue.
An uncertain binding or completion halts with DMA memory reserved. The
success path requires explicit close, normal engine exit, one reclaim
and closed channels. Close does not flush or export the pool.

On context exit the host checks both protected media, target identity
and all bytes outside LBAs 526336–1046527. A missing or uncertain stop,
failed launch, changed protected bytes or incomplete receipt requires
inspection. Never replay creation. A clean protection record proves
nothing about data inside the partition. This creation profile rejects a
populated target. The cold profile additionally requires
`native-storage-root-readonly`, envelope `AENRT002`, plan `AEZFR001`,
the exact stopped backing and a read-only VirtIO device. The transfer
record is `[0, 520192, 1]`. Query reports rights 1. Both writes and
flushes return access denied before device I/O. Each boot has its own
approval, ISO, launch generation, queue and one-shot ownership.

## Focused checks

Run from the repository root with Python 3.14 and Zig 0.16. The host tests
exercise the register adapter, handle lookup, user copies and owner against
an in-memory device, plus the handoff with synthetic streams. The build
checks the freestanding kernel. The source path selects native dispatch
for `kernel-check` only. It is never a boot image.

```sh
PYTHONPATH=tests python3 -B -m unittest -v test_native_partition test_storage_partition
zig test kernel/native_metadata_claim.zig
zig build kernel-check -Dsmp=false -Dnative-c-image=kernel/native_partition.zig \
  -Dnative-memory=true -Dnative-memory-large=true -Dnative-image-large=true \
  -Dnative-backing=true -Dnative-service-memory=true -Dnative-threads=true \
  -Dnative-thread-pair=true -Dnative-thread-reuse=true -Dnative-thread-origin=true \
  -Dnative-service-workers=true -Dnative-clock=true -Dnative-entropy=true \
  -Dnative-rtc=true -Dnative-service-block=true -Dnative-service-cleanup-trace=true \
  -Dnative-service-channel=true -Dnative-service-channel-wait=true -Dnative-service-activation=true \
  -Dnative-service-zpl-budget=true -Dnative-storage-root=true
```

These checks do not exercise hardware, write disk images or launch QEMU.
