# Read-only storage observations

The [#232](https://github.com/gonz0w/Aether/issues/232) QEMU profile gives
a native application one snapshot. A CLI or TUI can use the same
[Rust decoder](../userland/experiments/storage-inventory.rs). The
[serial client](NATIVE-INSTALLER.md) prints the facts on key 1. The
installer project owns target selection, confirmation and installation.
There is no claim, write, partition, pool import or mount operation here.
The [exclusive claim experiment](NATIVE-STORAGE-CLAIM.md) needs a separate
profile and explicit approval for one disposable extent.

## Reproduce the experiment

Use the [serial build prerequisites](NATIVE-INSTALLER.md#build-and-launch)
and the pinned OpenZFS archive at `.deps/source-inputs/testpool_zstd.tar.gz`.
The [existing fixture reader](../scripts/openzfs_namespace.py) checks the
archive and whole-vdev hashes. Start with no `userland/build/inventory232`.

```sh
python3 -B scripts/native_installer.py inventory check
zig test kernel/arch/x86_64/storage_inventory.zig --cache-dir .zig-cache --global-cache-dir .zig-cache/global
python3 -B scripts/native_installer.py inventory prepare
```

Preparation opts into `-Dnative-storage-inventory=true` on the private
single-core ABI22 image. The ordinary serial image and Zsh stay unchanged.
Review the printed ISO digest, bindings and each launch before execution.
With approval, set `ISO_SHA256` to that digest and run in order.

```sh
python3 -B scripts/native_installer.py inventory boot "$ISO_SHA256" forward
python3 -B scripts/native_installer.py inventory boot "$ISO_SHA256" reverse
```

Each direction has one attempt and a 30-second offline guest deadline.
Stop on failure. Reverse requires forward success. Expect the same IDs
and hashes across both boots, a fresh generation and exchanged PCI slots.
Only the disposable blank has verified zeros and neither read-only nor
in-use set. The launcher matches all serial facts, sends cancel, checks
one reclaim and halt, reaps QEMU, checks the open files again and closes
them. Keep compact bindings, per-direction snapshots, hashes, commands,
serial and stop receipts. Remove generated images and caches after review.

## Sources and limits

The [trusted launcher](../scripts/storage_inventory.py) opens three fixed
regular files, refuses links or duplicate identities, checks sizes and
SHA-256 and pins the open files through QEMU
[descriptor sets](https://www.qemu.org/docs/master/system/invocation.html).
The blank disk's set includes both a read-only probe and a read-write
descriptor checked against the same backing. The ISO and 1 GiB whole-vdev
seed are read-only. The 64 MiB raw blank
is attached writable to represent a separate disk. No Aether domain
gets a block grant or programs a DMA queue in this profile.

The launcher supplies the direct backing relationships, geometry, roles
and known contents through [fw_cfg](https://www.qemu.org/docs/master/specs/fw_cfg.html).
The [kernel](../kernel/arch/x86_64/storage_inventory.zig) checks two reads of
the bounded file against each other and checks bus zero for legacy VirtIO
block functions at 05.0 and 06.0 with distinct assigned I/O BARs and
unchanged configuration. PCI establishes topology. The trusted launcher
establishes which file occupies each slot. This assumes private media,
fixed QEMU configuration and no hotplug, concurrent writers or untrusted
hypervisor. There is no general disk scanner or hardware identity guarantee.
The pool is reserved as in use by the launch profile even though this
experiment never imports it. Unsupported ancestry blocks publication.

## ABI22 profile

Only the supervisor can use grant `0xf102` in RDI. Operation `0x27010`
copies exactly 112 bytes to writable RSI with RDX 112. Operation `0x27011`
closes the grant with RSI and RDX zero. R10, R8 and R9 must be zero.
Success returns 112 or 0 respectively. Errors are -13 for lack of authority,
-9 after close, -22 for invalid arguments, -14 for inaccessible output
and -5 for unavailable or inconsistent discovery. The kernel validates
the entire destination before copying. An open grant prevents clean halt.

Sys-init closes and checks stale denial before launching the client. It
sends the entire record before keyboard input on the existing input stream
in chunks of at most 16 bytes. A failed read or uncertain close prevents
launch. A failed transfer uses the usual stop and reclaim path. Truncation,
malformed facts or aliasing prevent the menu. The worker checks that even
the known inspection selector is denied. No handles cross this interface.

All integers are unsigned little endian. The header is eight ASCII bytes
`AEINV001` and a nonzero random 64-bit observation generation. Three
32-byte rows follow in ISO, slot 5, slot 6 order.

| Row offset | Size | Meaning |
| --- | --- | --- |
| 0 | 8 | Direct backing ID, first 8 SHA-256 bytes of decimal host device/inode joined by a slash |
| 8 | 8 | Capacity in bytes |
| 16, 20 | 4 each | Logical and physical sector bytes, zero for unknown physical size |
| 24 | 1 | PCI slot, 0 denotes the live ISO |
| 25 | 1 | Bits 0–4 mean read-only, live, in use, known direct ancestry, verified all zero |
| 26 | 1 | Partition count, 0 for these whole disks or 255 for unknown |
| 27 | 1 | Pool membership, 0 none, 1 pinned testpool_zstd, 255 unknown |
| 28 | 1 | Health, 0 unknown |
| 29 | 3 | Reserved zero |

IDs are opaque and stable only for the lifetime of these backing files.
A slot, generation or observed ID cannot confer authority. An unsupported
disk or changed binding fails the experiment. A protected collection can
be displayed with no available disk.
