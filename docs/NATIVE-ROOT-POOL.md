# Create and verify an offline OpenZFS root pool

The installer can use this bounded storage operation to create a private
root on a disposable QEMU target. The installer repository owns selection,
confirmation and presentation. No filesystems enter the live namespace.
The verification guest boots its own ISO. Booting the installed system,
formatting the ESP and installing optional applications remain separate work.
The default proof below writes one file. The separately selected
[offline base installation](../pkg-mgr/docs/BASE-INSTALL.md) replaces that
file with a private development runtime and installation record. See that
guide for the extra pins, deadlines and failure handling.

## Disk and dataset contract

Use the [fixed GPT geometry](NATIVE-STORAGE-GPT.md) on one 512 MiB
image. The trusted launcher prepares that metadata and requires all
other bytes to be zero. It binds the disk and partition GUIDs, reviewed
file identities, hashes and generation to the [partition grant](NATIVE-STORAGE-PARTITION.md).
Only LBAs 526336–1046527 are writable on creation. That is 254 MiB before
OpenZFS metadata and reservations. The other 256 MiB partition is the ESP.
There is no swap partition. Keep the live pool and boot media read-only.

The Rust supervisor transfers one grant to the native OpenZFS engine.
Create one file vdev with 512-byte sectors, format 5000 and no optional
features. Use the [ZPL initializer](NATIVE-OPENZFS-ROOTS.md) and verify
the child properties and bootfs before export.

| Dataset | mountpoint | canmount | Purpose |
| --- | --- | --- | --- |
| `rpool` | `none` | `off` | Pool root |
| `rpool/ROOT` | `none` | `off` | Unmounted container |
| `rpool/ROOT/default` | `/` | `noauto` | Selected bootfs and private staging root |
| `rpool/ROOT/home` | `/home` | `noauto` | Empty home filesystem |

The proof writes only `aether-install-proof` in the selected root with
mode 0600 and contents `Aether root pool persists` followed by LF.
Close the private views, drain evictions and export. The cold engine
requires the same stopped backing, four agreeing label identities and
the recorded pool and leaf GUIDs. It imports read-only, verifies the
selected root, child properties, directories and exact file, then evicts
the pool. The device and kernel also enforce read-only access.

## Focused checks

From the repository root, exercise the operation, kernel and launch
checks with host substitutes. These include full storage, failed creation,
export failure, stale grants, read-only denial and uncertain completion.

```sh
PYTHONPATH=tests python3 -B -m unittest -v test_root_pool test_native_partition test_storage_partition
```

## Two separately reviewed boots

Prepare the pinned dependencies, toolchain file, SDK, runtime and support
tree through the support build in the [R1 source guide](../sys-init/docs/R1-ZSH-SOURCE.md).
Use its `work` and `sources` variables. Use new output directories.
The commands below describe the approved experiment. Each launch needs
its own approval and independent review of the exact image and plan.

```sh
media="$work/root-media"
python3 -B scripts/r1_openzfs_engine.py root-create --work "$work/root-create" \
  --support "$work/support" --sdk "$work/sdk/stage/usr" \
  --runtime "$work/runtime" --toolchain "$work/tools.json"
python3 -B scripts/storage_roots.py prepare --media "$media" \
  --iso "$work/root-create/aether.iso" --seed-archive "$sources/testpool_zstd.tar.gz"
python3 -B scripts/storage_roots.py plan create --media "$media"
```

Review `image/root.json`, `review.json`, `plan.bin`, the protected fixtures
and the blank extent. Set the three variables to the SHA-256 digests
approved for this run. Each launch allows one offline QEMU process
under a 60-second deadline.

```sh
python3 -B scripts/storage_roots.py launch create --media "$media" \
  --iso-sha256 "$create_iso" --plan-sha256 "$create_plan" --review-sha256 "$create_review"
```

Require a successful `run/result.json`, confirmed stop in `run/stop.json`
and unchanged protected media in `run/reconcile.json`. Review the receipt
and set `receipt` to its SHA-256 and `pool` and `leaf` to the exact decimal
`pool_guid` and `leaf_guid` values. Preserve all 64 bits. Keep the original
disk in place. Do not prepare or seed it again.

```sh
python3 -B scripts/r1_openzfs_engine.py root-read --work "$work/root-read" \
  --support "$work/support" --sdk "$work/sdk/stage/usr" \
  --runtime "$work/runtime" --toolchain "$work/tools.json" \
  --pool-guid "$pool" --leaf-guid "$leaf"
python3 -B scripts/storage_roots.py plan cold --media "$media" \
  --iso "$work/root-read/aether.iso" --creation-receipt-sha256 "$receipt"
```

Review the cold build, stopped disk, receipt, `cold-plan.bin` and
`cold-review.json` independently. Pin the new digests for the second boot.

```sh
python3 -B scripts/storage_roots.py launch cold --media "$media" \
  --iso-sha256 "$cold_iso" --plan-sha256 "$cold_plan" --review-sha256 "$cold_review"
```

Both runs require the ordered engine observations, clean exit, all seven
cleanup phases, one reclaim and `AETHER NATIVE BLOCK PASS`. Check the
second receipt and stop in `cold-run/`. Its reconciliation must show the
entire target and protected inputs unchanged. Retain compact receipts,
hashes and any short failure logs, then remove owned generated outputs.

Stop at the first failure. A partial write, failed export, missing receipt,
unexpected trace or uncertain stop requires inspection. Confirm process
exit and compare the protected ranges before deciding how to dispose of
the disk. Never assume rollback, replay creation or use an uncertain disk
as the source of a cold import.
