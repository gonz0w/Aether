# Native GPT command

The [#234](https://github.com/gonz0w/Aether/issues/234) development profile
partitions one fresh 512 MiB QEMU disk. The [Rust command](../userland/experiments/gpt.rs)
inspects the disk, previews the exact changes and applies the approved
layout. A serial operator and a TUI can use the same byte commands and
versioned records. Selection, operator confirmation and workflow belong
to the installer. Neither partition is formatted. Pool creation, boot files,
swap, resizing, repair and physical disks are outside this profile.
The separate [OpenZFS root initializer](NATIVE-OPENZFS-ROOTS.md) has no
access to the disk from this command. The [UEFI boot bundle](NATIVE-UEFI-BUNDLE.md)
can be prepared and checked separately as a private preview of the EFI partition.

## Layout and destructive scope

All LBAs are absolute, inclusive and in 512-byte logical and physical sectors.
Both partitions are aligned to 1 MiB. Reserve 1 MiB at either end for
metadata and unused space. The GPT header's usable bounds are 34–1048542.

| Partition | First LBA | Last LBA | Size | Type GUID |
| --- | ---: | ---: | ---: | --- |
| EFI | 2048 | 526335 | 256 MiB | `c12a7328-f81f-11d2-ba4b-00a0c93ec93b` |
| ZFS | 526336 | 1046527 | 254 MiB | `6a898cc3-1dd2-11b2-99a6-080020736631` |

The [UEFI GPT format](https://uefi.org/specs/UEFI/2.11/05_GUID_Partition_Table_Format.html)
defines the protective MBR, headers and entries. This profile uses the
[OpenZFS EFI_USR type](https://github.com/openzfs/zfs/blob/master/include/sys/efi_partition.h).
Each entry array contains 128 entries of 128 bytes. Names are UTF-16LE
and attributes are zero. The protective entry uses type 0xEE, LBA 1 and
1,048,575 sectors, with CHS computed using 255 heads and 63 sectors per track.

Only five sectors can change. Write the first backup array sector at
1048543 and backup header at 1048575, then flush. Write the first primary
array sector at 2, primary header at 1 and protective MBR at 0, then flush.
The other 31 sectors of each array must already be zero and remain untouched.
The client rereads both copies and compares against its canonical encoding,
including CRC32 over each 92-byte header and full 16 KiB array. The host
independently parses and verifies both copies and compares every disk byte.

## Build and run

Use the [inventory prerequisites](NATIVE-STORAGE-INVENTORY.md#reproduce-the-experiment).
Start with no `userland/build/gpt234` directory. Use these commands at
the repository root.

```sh
python3 -B scripts/native_installer.py gpt check
python3 -B scripts/native_installer.py gpt prepare
```

Preparation prints the fresh identities, ranges and reviewed input hashes.
After separate build and plan review and explicit execution approval, choose
one launch for this directory. Supply the printed ISO and plan SHA-256 values.
For a preview without write approval, run

```sh
python3 -B scripts/native_installer.py gpt preview "$ISO_SHA256" "$PLAN_SHA256"
```

For an authorized write, the following single session inspects, previews,
applies, inspects again and closes.

```sh
python3 -B scripts/native_installer.py gpt boot "$ISO_SHA256" "$PLAN_SHA256"
```

Both launchers use a 30-second offline deadline. Each consumes the attempt
before preflight. They use the same private file, descriptor, advisory lock
and host trust assumptions as the [single-sector claim](NATIVE-STORAGE-CLAIM.md).
The ISO and 1 GiB pool remain read-only. The operator must control the
launcher and exclude outside writers and hotplug.

## Serial and machine interface

The opt-in ABI22 image launches the command through the existing sys-init
client envelope. It is not installed into Zsh. The worker receives the
112-byte inventory first. It emits `AEGPT1 ready` and accepts one ASCII
byte per prompt, without Enter. Records end with CRLF. Wait for
`Choice> ` between requests. A consumer can read the two client streams
directly. Dispatch on the exact `AEGPT1` record type, ignoring prompts
and keeping kernel diagnostics separate. Each response has at most five
records, each under 128 bytes.

| Byte | Operation | Result |
| --- | --- | --- |
| `i` | Inspect | Current metadata state and references if valid. Invalidates any preview. |
| `p` | Preview | Inspect and, only when blank, emit proposed references and write LBAs. No write claim. |
| `a` | Apply | Require a current blank preview, consume one authorization and reread. |
| `2` | Close | Retire access, detach the queue, exit and let sys-init reclaim the client. |

The status record is `AEGPT1 inspect id ID generation GEN state STATE`
or the corresponding `AEGPT1 apply` record. ID and GEN are 16 lowercase
hex digits. States are `blank`, `valid`, `denied`, `partial` or `unknown`.
Invalid input produces `AEGPT1 invalid`. The reference records have these
forms, with decimal sector counts and 32 lowercase hex digits per GUID
in GPT on-disk byte order.

```text
AEGPT1 disk-guid GUID
AEGPT1 partition EFI guid GUID start 2048 sectors 524288
AEGPT1 partition ZFS guid GUID start 526336 sectors 520192
AEGPT1 preview writes 1048543,1048575,2,1,0 sectors 1 each
```

Use the disk and partition GUID pair from a verified result for later
lookup. The final line appears only on preview. The preview references
are proposals. No path, reference, confirmation string or digest grants
access. Client exit 0 means the session closed cleanly, including after
a reported denial. Check the operation's state independently. Exit 74
means command, transport or closure failure. Existing startup denials
retain their exit codes. Host exits are 0 for success, 1 for failure or
incomplete inspection, 2 for blocked prerequisites, 64 for usage and
130 for host interruption.

## Inspect a partitioned target without write access

For [#530](https://github.com/gonz0w/Aether/issues/530), the ABI22 GPT
worker and kernel accept a second, inspection-only inventory. Keep the
live ISO and protected 1 GiB seed in their original roles. Slot 6 must
be a distinct 512 MiB direct device with 512-byte sectors. Its final
eight inventory bytes are `06 09 02 00 00 00 00 00` for read-only,
direct, two partitions, no pool and no verified-zero flag. The VirtIO
device must also advertise read-only mode. Ordinary inventory and claim
workers retain their existing input restrictions.

The worker uses the existing inspection and close operations. Inspection
reads both GPT copies and checks the array tails. The worker compares the
five returned sectors with the layout built from the supplied GUIDs.
A blank or damaged layout cannot enable preview or apply. The kernel
denies both claim and apply with -13 regardless of the observed bytes.
The blank-target workflow above is unchanged.

### Prepare and inspect the disposable fixture

Use the same prerequisites as the blank profile and a fresh private
`userland/build/partition530` directory created by the launcher. Keep
outside writers and hotplug excluded. Run from the repository root.

```sh
python3 -B scripts/native_installer.py gpt check
PYTHONPATH=tests python3 -B -m unittest test_storage_partition test_root_pool test_offline_install
python3 -B scripts/native_installer.py partition prepare
```

Preparation builds the GPT image, unpacks the pinned seed and writes both
GPT copies to a new sparse 512 MiB file. The historical name `blank.raw`
identifies slot 6. This file now contains the layout above. The launcher
verifies every other byte is zero. Review the ISO SHA-256 and the printed
SHA-256 of `review.json`. This binds the three media identities, timestamps,
sizes and hashes, the inspection inventory and a separate 2,728-byte
[creation record](NATIVE-STORAGE-PARTITION.md) in `creation.bin`.
The two generations must be distinct and nonzero.

After independent review, supply those two digests from the same preparation.

```sh
python3 -B scripts/native_installer.py partition inspect "$ISO_SHA256" "$REVIEW_SHA256"
```

The launcher locks slot 6 and rechecks the exact media, records and whole
target. It passes only read-only media descriptors to QEMU. Firmware
receives the inspection inventory, three GUIDs and the reviewed creation
record through `opt/org.aether/gpt-observation`. This separate file conveys
no claim or engine grant. The launcher supplies neither `opt/org.aether/roots`
nor `opt/org.aether/claim`.

Expect one `inspect` reporting `state valid`, matching disk and partition
GUIDs, EFI at 2048 and ZFS at 526336. The launcher then sends uppercase
`Z` to compare the record and requires this response before sending `2`
to close.

```text
AEGPT1 Z match ZFS #2 start 526336 sectors 520192 EFI excluded read-only
```

Require `[OK] GPT session closed`, halt with `reclaimed=1`, confirmed QEMU
stop and identical before/after bindings. Check `inspection/serial.log`,
`stop.json`, `reconcile.json` and the final `passed` marker under
`inspection/`. The 30-second offline run is single-use. Stop and inspect
any failure. After confirmed stop and review retain compact receipts and
remove generated media and caches. The existing blank preview is separate.

### Compare the creation observation

The Aether ABI22 serial installer requests the record only after a valid
`i` inspection. A new inspection or preview invalidates the previous
result. For the read-only profile, length 2728 on the existing inspection
selector requests the complete `AEZFS001` observation. The kernel requires
a completed nonblank metadata scan, checks the output mapping and current
device binding, and reuses its private buffer. Missing or incorrectly sized
firmware data returns -5 without publishing any bytes. No completed scan
returns -9. The ordinary 2608-byte inspection remains unchanged.

The Rust worker compares the version, all three backing identities,
geometry and protected roles against its inventory. Only the nonzero
generation and slot 6 read-only flag may differ, and both must differ.
The record must describe the direct two-partition target with flags 8.
Its remaining 2608 bytes must exactly equal the GUIDs and canonical
metadata from the validated disk read. A missing, short, cold-import or
mismatched record yields `AEGPT1 Z rejected`. The match covers ZFS #2
only and never permits writes or pool creation. The separate installer
project can use this same interface without importing an engine grant.

## Exercise rejection in QEMU

Use the inspection prerequisites above and a fresh private
`userland/build/partition530-rejections` directory created by the launcher.
The set shares one read-only ISO. Each case gets a separate seed, target,
inventory, creation record and independent generations.

```sh
python3 -B scripts/native_installer.py partition prepare-rejections
cd userland/build/partition530-rejections
shasum -a 256 image/aether.iso cases.json */review.json
cd ../../..
```

Review the actual ISO, worker and all eleven entries in cases.json.
Each entry pins the case name, complete media bindings, snapshot,
canonical creation and the exact firmware observation through review.json.
Missing means no observation file. Check the intended differences against
creation.bin. Only the blank and damaged-header fixtures use noncanonical
disks. The launcher verifies every sector against the specified fixture.
The normal inspect command still requires both valid copies.

After separate review and approval of the entire set, substitute the
reviewed ISO and cases.json hashes. Run once, offline, in order.

```sh
python3 -B scripts/native_installer.py partition reject "$ISO_SHA256" "$CASES_SHA256"
```

Expect the first case to match ZFS #2. For missing, stale generation,
changed backing ID, changed ZFS GUID, exchanged protected IDs, cold
import and wrong extent, require valid disk inspection followed by
`AEGPT1 Z rejected`. Request preview on a blank target under the
read-only profile and require blank without a proposal. Each damaged
GPT header must report partial. All three must also reject Z.

Each case must close, halt, reclaim one worker and stop with unchanged
media. Check the same inspection receipts as above for each case and
the final top-level passed marker. Each guest has 30 seconds plus
bounded stop. The first error ends the set. Preserve diagnostics,
reconcile any incomplete stop and never resume a started directory.
Retire the disposable media after review. No write or engine grant is
part of the set.

## Enforcement and recovery

The default-off `-Dnative-storage-gpt=true` profile requires inventory
and excludes the #233 grant. The GPT worker has an 8 KiB code ceiling
within 128 pages. Other serial workers retain 4 KiB code limits. The
[owner](../kernel/native_metadata_claim.zig) admits only the live first
generation of worker 0 after sys-init closes inventory. It retains one
2,728-byte non-DMA buffer and reuses the reserved VirtIO queue. All
operations are synchronous on one BSP. R10, R8 and R9 must be zero.

| RAX | RDI | RSI and RDX | Success |
| --- | --- | --- | --- |
| 0x27020 | 0xf105 | writable address, 2608 | 48 GUID bytes and five sectors, 2608 bytes total |
| 0x27020 | 0xf105 | writable address, 2728 | read-only profile only, 2728 observation bytes |
| 0x27021 | 0xf106 | backing ID, generation | 0xf107 after exclusive revalidation |
| 0x27022 | 0xf107 | readable address, 2560 | 2560 after both flushes |
| 0x27023 | 0xf105 | zero, zero | 0 after retirement |

The launcher supplies three fresh UUID4 values in disk, EFI and ZFS
order through `opt/org.aether/gpt`. Only the apply launch publishes
`opt/org.aether/claim` with ASCII `AEGPT001`, the exact inventory,
48 GUID bytes and five full sectors in write order. The kernel checks
caller, grant, device binding, geometry, generation, all 67 blank metadata
sectors and byte equality with the approved payload before writing.
User addresses never reach DMA. Exit, fault and forced stop revoke the
session. The driver verifies reset, disabled bus mastering and queue
detachment. Uncertain completion retains backing and stops the guest.

Errors include -13 for denied authority or edited bytes, -9 for stale
state, -16 for a busy claim, -22 for invalid arguments, -14 for inaccessible
output, -116 for changed binding, -74 for nonzero array tails and -5 for
unknown I/O. A failed apply cannot be replayed. Publication is not atomic.
After interruption stop QEMU, preserve the directory and run the read-only
host inspection before deciding recovery.

```sh
python3 -B scripts/native_installer.py gpt inspect
```

The [independent checker](../scripts/storage_gpt.py) opens the fixed files
read-only and checks identity under a shared lock. It reports JSON for
unchanged blank media, the exact approved GPT, or partial or unknown state.
Compare `run/reconcile.json`, the serial and stop receipts and the reviewed
plan. Missing proof requires reconciliation. Never automatically choose a
surviving header, retry the write or rearm the run directory. Keep compact
receipts and remove owned images after verified completion.
