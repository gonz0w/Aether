# Native serial installer client

For a complete disposable QEMU installation, use the
[staged offline procedure](NATIVE-OFFLINE-INSTALL.md). This page describes
the standalone menu and its read-only checkpoint.

The [#231](https://github.com/gonz0w/Aether/issues/231) live image boots
directly into a native Rust menu. Press **1** to check disk inventory or
**2** to cancel and halt. Ctrl-C also cancels at the prompt. Inventory requires
the separate [read-only profile](NATIVE-STORAGE-INVENTORY.md).
This image cannot inspect, partition or install to a disk. The
[Zsh development image](../sys-init/docs/DEVELOPMENT-IMAGE.md) is unchanged.

```text
Aether installer
1. Disk inventory
2. Cancel
Choice> 1
[BLOCKED] No disk inventory
Choice> 2
```

The example shows keys beside the prompts for clarity. Input is single-key,
without echo or Enter. The client uses append-only ASCII with CRLF on a
32-column or wider serial terminal. No escape sequences, screen clearing,
color, line editor or guest terminal-mode changes. The launcher accepts one
key per prompt, ignores CR and LF, and never echoes unknown input. Use a
local terminal without paste or job control. Kernel diagnostics may wrap.

## Build and launch

From the repository root, use the [pinned boot setup](../README.md)
and Rust 1.98.0 with the `x86_64-unknown-none` target. The host recipe uses
Python 3.14, Zig 0.16.0, xorriso 1.5.8.pl02 and QEMU 11.1.1. The
[boot lock](../boot/dependencies.json) selects Limine and OVMF. No SDK
archive, guest Python, libc, package bundle, shell or data disk is required.

```sh
python3 -B scripts/native_installer.py check
python3 -B scripts/native_installer.py prepare
```

`check` runs the Rust client and sys-init host controls plus a 32-column
pseudo-terminal restoration check. `prepare` requires a fresh
`userland/build/installer231` directory name. It stages the existing
command adapter and paired owners together for compilation, links the
supervisor and client, checks the bundle with the kernel ELF loader, then
builds an x86_64 UEFI ISO with `-Dsmp=false -Dnative-init-sustained=true`
and the explicit native image. Fresh entropy and ISO metadata can change
digests. Review the printed `aether.iso` SHA-256 and inputs before running.

With execution approval, select **one** launch per prepared image. Set
`ISO_SHA256` to the independently reviewed digest. For keyboard use run

```sh
python3 -B scripts/native_installer.py live "$ISO_SHA256"
```

For the prompt-driven QEMU check instead run

```sh
python3 -B scripts/native_installer.py boot "$ISO_SHA256"
```

Both launch the same Q35 TCG VM with one CPU, 256 MiB RAM, no NIC, a
private disposable OVMF variables copy and serial stdio. The host deadline
is 30 seconds. In live mode the launcher temporarily disables canonical
input, echo and signal processing so Ctrl-C reaches the client. It restores
the saved terminal settings on return, exception or handled interruption.
Forced termination cannot guarantee restoration. Scripted mode needs no
terminal and sends 1 then 2 only after the matching prompts.

The launcher retains the command in `qemu.json`, the raw transcript in
`serial.log`, QEMU diagnostics in `qemu.log`, and prompt offsets, actions,
image and emulator digests and stop status in `stop.json` under the output
directory. A success requires exact client output, normal exit 0 in slot 0
generation 1, a cancellation message, and the kernel halt record with one
reclaim. The host then terminates and reaps the halted VM. Exit 0 means
success, 1 an operational failure, 2 a blocked precondition, 64 invalid usage
and 130 a host keyboard interruption. A failed attempt consumes the image.
Preserve compact evidence, diagnose and review a correction before any
further authorized run. Remove only owned outputs after review.

## Boot the installer as removable UEFI media

Use the same prerequisites and a fresh standalone preparation above.
This is an alternative to the optical launch. It consumes the same
single attempt. The command accepts a digest only. It never opens a
physical USB device or an installation target.

```sh
PYTHONPATH=tests python3 -B -m unittest test_installer_usb
iso=userland/build/installer231/image/aether.iso
shasum -a 256 "$iso"
xorriso -indev "$iso" -report_system_area plain -report_el_torito plain
```

Review the protective MBR and GPT. The EFI system partition must point
to the pinned Limine UEFI image at `/boot/limine-uefi-cd.bin`. Compare
the partition bytes with the pinned file using the reported start and
length in 512-byte sectors. Substitute those counts for START and COUNT.

```sh
dd if="$iso" bs=512 skip=START count=COUNT | cmp - .deps/limine/limine-uefi-cd.bin
```

After review and approval, set ISO_SHA256 to the reviewed digest and run

```sh
python3 -B scripts/native_installer.py usb "$ISO_SHA256"
```

The launcher holds one read-only raw image descriptor. OVMF boots it
through emulated xHCI and USB mass storage with no optical fallback.
Require the 800×600 framebuffer marker with pitch 3200 and RGB shifts
16, 8, 0, the serial menu, blocked inventory, cancellation, halt and
one reclaim within the same limits. Check qemu.json and stop.json as
above. In usb.json require passed true and identical before and after
arrays of backing ID, size, modification and change times in nanoseconds
and SHA-256. A missing or incomplete receipt leaves the run unverified.
Stop and preserve diagnostics on failure.

This checks firmware loading of the hybrid image. Native USB input,
disk discovery, physical display and NVIDIA drivers remain separate.

## Discover PCI storage controllers on USB boot

Use the standalone prerequisites and a fresh `userland/build/installer231`.
This profile reports controller locations on the serial console before the
framebuffer marker. It does not identify disks or give the client disk access.

```sh
zig test kernel/arch/x86_64/storage_inventory.zig
PYTHONPATH=tests python3 -B -m unittest test_installer_usb
python3 -B scripts/native_installer.py controllers prepare
```

Follow the [USB media review](#boot-the-installer-as-removable-uefi-media)
on this image. After approval, set ISO_SHA256 to its reviewed digest.
Run once with no target disk or network.

```sh
python3 -B scripts/native_installer.py controllers boot "$ISO_SHA256"
```

Q35 supplies the chipset SATA controller. The launcher adds a PCIe root
port and one NVMe controller without a namespace. Expect these rows in
serial.log, followed by the usual framebuffer and installer checks.

```text
STORAGE PCI 00:1f.2 ahci 8086:2922
STORAGE PCI 01:00.0 nvme 1b36:0010
STORAGE controllers=2 truncated=false
```

The first field after PCI gives bus, slot and function in hexadecimal.
The final pair identifies vendor and device. Require the same cancellation,
reclaim, stop and unchanged USB receipts as above. Preserve a failed
attempt and stop on unexpected output. No retry on the same image.

The opt-in `-Dnative-storage-controllers=true` build requires private
single-core sustained init and excludes the virtual disk inventory.
The kernel uses PCI configuration mechanism 1 on segment zero, starting
at bus zero. It follows increasing secondary bus numbers within configured
bridge windows and checks additional functions on multifunction devices.
It reports at most 16 AHCI or NVMe endpoints and marks overflow. It writes
only the configuration address selector for those reads. It never sizes
BARs, enables bus mastering or submits commands. Other roots, hotplug,
controller initialization and physical machine qualification remain open.

## Check for an active SATA link

Use the [USB prerequisites](#boot-the-installer-as-removable-uefi-media)
and a fresh private `userland/build/installer231` with no outside writers.
The SATA profile adds one disposable 64 MiB raw disk to the controller
fixture. QEMU probes the disk read-only before opening it for writing.
Both descriptors in fdset 2 must refer to the same locked file. Never substitute existing
media. The USB drive remains read-only.

```sh
zig test kernel/arch/x86_64/ahci_probe.zig
zig test kernel/arch/x86_64/storage_inventory.zig
PYTHONPATH=tests python3 -B -m unittest test_installer_usb
python3 -B scripts/native_installer.py sata prepare
dir=userland/build/installer231
shasum -a 256 "$dir/image/aether.iso" "$dir/sata.raw" "$dir/sata-review.json"
```

Review the USB image and EFI partition as above. Check sata-review.json
for the ISO and raw file in that order, using the USB identity fields.
The blank file must hash to
`3b6a07d0d404fab4e23b6d34bc6696a6a312dd92821332385e5af7c01c421351`.
Set ISO_SHA256 and REVIEW_SHA256 to the reviewed ISO and JSON hashes.
With separate approval, run once.

```sh
python3 -B scripts/native_installer.py sata boot "$ISO_SHA256" "$REVIEW_SHA256"
```

Require both controller records and exactly these two AHCI records in order.

```text
AHCI 00:1f.2 active-ports=0x04
AHCI 00:1f.2 ata-signatures=0x04
```

Only port 2 has an active link and an ATA signature. Check usb.json for matching sata_before and sata_after
as well as the normal USB, framebuffer, blocked inventory, cancel,
halt, reclaim and stop results. On failure stop and reconcile both
files before cleanup. Do not retry the directory.

The private `-Dnative-sata-link=true` profile requires controller
discovery. Before launching user space it checks the fixed Q35 chipset,
memory decoding and BAR5 in the low PCI window outside the boot map.
It temporarily maps one supervisor-only read-only, uncached, non-executable
page, reads the six-port implementation mask and samples each port's
SATA status twice. For active links, two matching PxSIG reads between
status samples must equal `0x00000101` to set the corresponding ATA bit.
Other stable signatures retain only the link bit. A changed signature
invalidates the whole sample. It restores the original page table before reporting.
Unexpected hardware or uncertain readings produce an unavailable result.
No controller programming, command submission or DMA setup occurs in
the probe. A link gives no disk identity, capacity or write authority.
Physical controllers and hotplug remain outside the experiment.

## Read the disposable ATA identity

Use only the isolated Q35 fixture. The separate `-Dnative-ata-identify=true`
build requires the SATA profile. The ordinary `sata` procedure above stays
read-only at the register level. Never boot this experiment on hardware.

```sh
zig test kernel/arch/x86_64/ahci_probe.zig
zig test kernel/arch/x86_64/storage_inventory.zig
PYTHONPATH=tests python3 -B -m unittest test_installer_usb
python3 -B scripts/native_installer.py identify prepare
```

Review the new image, EFI partition and both file identities using the
[SATA procedure](#check-for-an-active-sata-link). Require the same blank
64 MiB disk digest. Set ISO_SHA256 and REVIEW_SHA256 from this preparation.
After separate approval, run once.

```sh
python3 -B scripts/native_installer.py identify boot "$ISO_SHA256" "$REVIEW_SHA256"
```

Require the same controller, link and signature rows followed by exactly

```text
AHCI port=2 serial=AETHER664 sectors=131072 logical=512 stopped=1
```

Require the same framebuffer, blocked inventory, cancellation, reclaim,
halt, stop and unchanged-media receipts. Stop on failure, retain diagnostics
and reconcile both files. Never retry the directory.

The launcher adds the eight-byte `Q35PORT2` fw_cfg marker for this experiment.
It prevents accidental use of the ordinary launcher and provides no hardware
isolation. The boot probe requires the fixed AHCI function with memory and
bus mastering already enabled, and only port 2 active with an ATA signature.
Only this profile maps the supervisor UC/NX register page writable. It masks
port interrupts, stops both engines and programs one kernel-owned 4 KiB page
below 4 GiB. The command list, received FIS, command table and 512-byte
response start at offsets 0, 1024, 1280 and 2048. Slot zero issues one
IDENTIFY DEVICE (0xec). No sector command or PCI reconfiguration is allowed.

Each poll is bounded to 100000 reads. Require completion, stopped command
and FIS engines, no transfer errors and exactly 512 bytes before consuming
the response. The kernel checks the word-swapped serial, LBA support,
logical sector geometry and matching 28-bit and 48-bit capacities against
the fixture. It restores the original page table before reporting. Failure
halts before user launch, including an uncertain stop. The dedicated page
stays reserved until VM exit even on success. This relies on the emulated
controller honoring its descriptors. It provides no IOMMU guarantee, disk
grant, general drive selection, hotplug or recovery.

## Verify one SATA sector

Use only a fresh disposable Q35 disk. This separate experiment adds
`-Dnative-ata-sector=true` to the [IDENTIFY profile](#read-the-disposable-ata-identity).
The ordinary IDENTIFY build still issues no sector command.

```sh
zig test kernel/arch/x86_64/ahci_probe.zig
zig test kernel/arch/x86_64/storage_inventory.zig
PYTHONPATH=tests python3 -B -m unittest test_installer_usb
python3 -B scripts/native_installer.py sector prepare
```

Preparation writes a pattern to the new host file at LBA 2048 (1 MiB).
Byte `i` of the 512-byte sector is `1 + (i % 251)` for zero-based `i`.
All other bytes are zero. Review the USB and EFI payloads and both
identities as in the [SATA procedure](#check-for-an-active-sata-link).
For this profile the 64 MiB disk SHA-256 must be
`326443b8a23a561d868e719983d1d06cf68574d17c3ffd86467ffccd65a5bce2`.
The launcher rejects blank media and the older profiles reject seeded media.
Use the reviewed ISO and JSON digests. After separate approval run once.

```sh
python3 -B scripts/native_installer.py sector boot "$ISO_SHA256" "$REVIEW_SHA256"
```

Require all IDENTIFY results followed by this additional row.

```text
AHCI port=2 lba=2048 bytes=512 match=1 stopped=1
```

The launcher supplies `opt/org.aether/ata-sector` with value `READ2048`.
After the exact identity, DMA support, capacity and stopped engines
are verified, the kernel clears the retained page and prepares a fresh
single-slot READ DMA EXT (0x25) for that one sector. The same polling,
transfer length, error and shutdown checks apply to each command. Require
every byte to match before continuing. Failure halts without replay and
the page remains reserved until VM exit. No disk grant or guest write
command exists in this profile. Keep the usual blocked inventory, cancel,
halt, reclaim, stop and full unchanged-media checks. Stop on any failure
and reconcile both files. No hardware, general disk access or installation
is qualified.

## Check SATA partition metadata on the host

Run from the repository root. These tests start no guest.

```sh
zig test kernel/arch/x86_64/ahci_probe.zig
PYTHONPATH=tests python3 -B -m unittest test_installer_usb
```

The simulated AHCI controller returns the existing [512 MiB GPT layout](NATIVE-STORAGE-GPT.md).
The private inspection routine requires the expected identity, both capacity
fields and DMA support. It uses the same one-sector transfer path as the SATA
probe and checks the stopped engines before reusing the page. It compares
LBAs 1048543–1048575, 2–33, 1 and 0, in that order. No address comes from
disk contents. A missing transfer into an empty array sector must fail,
so the test starts each metadata receive buffer with nonzero bytes.

The trusted reference in `kernel/arch/x86_64/sata_gpt.hex` stores the five
nonempty sectors in `storage_gpt.WRITE_LBAS` order, one hex line per sector,
with trailing zero bytes omitted. The Python test reconstructs them with
the fixed test GUIDs and checks the encoder, both header and full array CRCs,
and EFI and ZFS extents. The Zig test checks those bytes and all 62 zero
sectors and injects corruption at each location. Partition interpretation
stays outside the kernel. The boot profiles do not call this inspection.
Guest execution, installation and physical controller support remain unverified.

## Ownership and failure behavior

The [sys-init entry](../sys-init/prototypes/native-installer/init.rs)
uses the existing [ABI22 supervisor](NATIVE-INIT-COMMAND.md) and
[paired owner](../sys-init/prototypes/native-supervisor/connection_owner.rs).
The AENSI001 envelope requires three image entries. All contain the same
[client ELF](../userland/experiments/installer/client.rs). The supervisor
selects only the first, once, with `argv[0]` set to `installer` and an empty
environment. No path search, command parser, retry or other worker runs.
The existing limits are 16 KiB supervisor code, one 4 KiB supervisor stack,
and 128 worker pages including a 16-page stack.

Sys-init retains the UART, factories, event clock and halt grant. It lends
no device access. Launch moves only the input reader and output writer.
Each channel holds 32 bytes and each transfer copies at most 16. The client
requires kernel denial of direct launch and UART reads before showing the
menu. It yields on backpressure. Sys-init observes the event sequence before
draining output or forwarding a byte, then parks against that sequence.
It retains at most one pending input byte and stops forwarding on cancel.

Missing input at tick 2000, transport failure or early exit fails the session.
Sys-init requests stop if needed, observes termination, closes retained
ends, reclaims the worker and checks its stale handle. Denied admission
leaves all untransferred ends with the owner. Uncertain cleanup prevents
a success report or retry. A clean cancellation requires output EOF and
confirmed normal exit after the cancel key. Only then does sys-init report
cancellation, close the UART and request halt. The kernel refuses halt with
a live worker, open endpoint, queued bytes, active wait or open console.
