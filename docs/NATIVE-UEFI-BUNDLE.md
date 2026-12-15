# Prepare and verify a UEFI boot bundle

This [#238](https://github.com/gonz0w/Aether/issues/238) tool builds a
256 MiB FAT32 **preview file** for the [fixed EFI partition](NATIVE-STORAGE-GPT.md).
Only the explicit `stage` action can write the EFI partition on a stopped,
disposable QEMU disk. No action mounts a filesystem, starts QEMU or installs
a boot entry. Keep the installer’s selection and confirmation in the
installer project. Do not attach the preview as a boot disk.

Choose the **installed** preview for a system built for one selected disk.
It carries the matching kernel, OpenZFS engine, sys-init supervisor, Zsh
and offline package bundle. The default **development** preview still
expects the live fixture and cannot be staged. Disk-only startup, shell
persistence and recovery from the live ISO remain in #238.

## Prepare the inputs

Use the [development build](../sys-init/docs/DEVELOPMENT-IMAGE.md) from
the same checkout and its pinned tools, including xorriso on PATH. Run
from the repository root. Use a trusted private workspace with no other
writers. The build, its receipts, toolchain and local checkout are trusted.
These checks establish consistency with an independently reviewed selection.
They do not establish release authenticity or freshness.

- Set `image` to the development build directory and `settings` to the
  private [first-boot JSON](../sys-init/docs/FIRST-BOOT.md).
- Set `pin` to the independently reviewed SHA-256 of `inputs/artifacts.json`
  and `record` to the matching [v2 installation](../pkg-mgr/docs/BASE-INSTALL.md)
  record digest. Use the same build and settings. Never reuse a previous
  build's digest or derive approval solely from the preview.
- Use the selected target's `gpt_guids` (disk, EFI and ZFS UUIDs in GPT
  byte order, 96 lowercase hex digits), `pool_guid` and `leaf_guid` from the
  [root receipt](NATIVE-ROOT-POOL.md). Preserve the latter as exact decimal
  integers. Never round them through floating point. A laboratory preview
  can use example identities with a proposed installation. It has no
  authority over media with those identities.

## Inspect, prepare and verify

The following commands use a Bash or Zsh array to keep one input set.

```sh
inputs=(--build "$image" --settings "$settings" --install-lock-sha256 "$pin"
        --gpt-guids "$gpt_guids" --pool-guid "$pool_guid" --leaf-guid "$leaf_guid")
```

For the installed preview, build the
[installed partition profile](NATIVE-INSTALLED-ENGINE.md#installed-partition-profile)
from the same base, settings, pool, leaf and GPT identities. Use the
same decimal backing identity. Set `installed` to its output directory.
Check `engine.json` against the build record, its `session.kernel`
hashes and the selected target. Set `receipt` to the independently
reviewed SHA-256 of that file. Append these options as a group before
inspection. For a development preview omit all three.

```sh
inputs+=(--installed-build "$installed" --installed-receipt-sha256 "$receipt"
         --installed-backing "$backing")
```

Inspect the selected inputs.

```sh
python3 -B scripts/uefi_bundle.py inspect "${inputs[@]}"
```

Review every path, length and digest, both installation pins, the settings
digest, build report and device identities against independent inputs.
For an installed preview require `runtime` equal to `installed`, schema
`aether-esp-installed-v1` and the expected backing, target and receipt
digests under `installed`. A development preview keeps the original
`aether-esp-preview-v1` schema and `development` runtime. Keep the same
inputs for all three actions. A partial installed selection is an error.
Only after review set `selection` to the approved `selection_sha256`.
Choose a fresh directory directly under `userland/build`.

```sh
approved=("${inputs[@]}" --install-record-sha256 "$record"
          --selection-sha256 "$selection" --work userland/build/esp-preview)
python3 -B scripts/uefi_bundle.py prepare "${approved[@]}"
python3 -B scripts/uefi_bundle.py verify "${approved[@]}"
```

Require exit 0 and matching JSON `preview_sha256` values. Preparation
compiles a temporary [host adapter](../scripts/uefi_preview.rs), streams
the sectors into a private temporary file, reads every byte back and
publishes `esp.fat` without replacement. Verification rebuilds the expected
sectors from the independently pinned inputs and only reads the preview.
Each invocation compiles its own adapter. Allow space for one full image.
A failed or interrupted operation can leave an incomplete work directory.
Keep it out of use, check the source and receipts, then prepare in a fresh
directory. Never apply, repair or replay a partial result.

## Layout and verification

The [Rust core](../userland/experiments/uefi-bundle.rs) borrows eleven
immutable byte slices and produces or compares one partition-relative
512-byte sector at a time. It uses no allocator, filesystem API or device
handle. Its caller owns input validation and the complete ordered pass.
This is a fixed-layout producer, with no support for general FAT editing.
The [host tool](../scripts/uefi_bundle.py) reuses pkg-mgr preflight and
sys-init's envelope builder, checks the Limine pins and compares the kernel
and all five modules to the selected optical build. The installed path
retains the four shared modules. It replaces the kernel and fifth module
only after verifying the installed build receipt, reconstructing the
`AENFS015` envelope from the early binaries and original base, and
recomputing both pins for that envelope and target. The trusted build
receipt binds the kernel hash to those pins. Inspect, prepare and verify
leave the backing unopened. The future launcher must provide fresh observations
under the [launch contract](NATIVE-INSTALLED-ENGINE.md#required-launch-contract).

| Path | Contents |
| --- | --- |
| `EFI/BOOT/BOOTX64.EFI` | Pinned x64 Limine loader at the [UEFI default path](https://uefi.org/sites/default/files/resources/UEFI_Spec_Final_2.11.pdf#page=169) |
| `limine.conf`, `BOOT/AETHER` | Serial Limine configuration and matching kernel |
| `BOOT/PROTECT.BIN`, `DISPLAY.BIN`, `LIFE.BIN`, `SMP.BIN`, `NATIVE.BIN` | Five modules under `BOOT` in launch order. The last carries the early OpenZFS engine, sys-init Owner, Zsh and local bundle. |
| `BOOT/AETHER.TXT`, `BOOT/LIMINE.TXT` | Original notices |
| `BOOT/TARGET.BIN` | Exact selection as sorted, compact ASCII JSON plus LF. Its digest is pinned outside the preview. |

The [FAT32 layout](https://www.cs.fsu.edu/~cop4610t/assignments/project3/spec/fatspec.pdf)
has 524,288 sectors starting at disk LBA 2048, 32 reserved sectors,
two 4,033-sector FATs and 512-byte clusters. Boot and FSInfo sectors
0 and 1 have backups at 6 and 7. Directory clusters 2–5 precede the
contiguous files. File slack and unused space are zero. The first four
selection digest bytes provide a stable volume serial. The target record
contains hashes for the other ten files. It grants no access and cannot
approve itself.

## Stage once on a stopped disposable disk

Use only the 512 MiB raw disk from the [root creation and read-only cold
verification](NATIVE-ROOT-POOL.md) with the same installed base and settings.
Require successful export, both confirmed stops and unchanged cold media.
Keep the private media directory intact. Stop all other users of the backing.
The lock is advisory and requires cooperating users on a trusted host.

Review the installed selection against the cold result, including the
backing, GPT, pool, leaf and installation. Set `media` to that private
directory directly under `userland/build`, `cold` to the reviewed SHA-256
of its `cold-run/result.json` and `preview` to the approved digest of
`esp.fat`. With separate write approval, use the installed array above once.

```sh
python3 -B scripts/uefi_bundle.py stage "${approved[@]}" --media "$media" \
  --cold-receipt-sha256 "$cold" --preview-sha256 "$preview"
```

Stage verifies the complete preview again, checks the receipt chain and
takes an exclusive lock on the same direct file through readback. It
rechecks the backing and both GPTs, records the attempt in `esp-stage/`
and requires an all-zero EFI partition. Only LBAs 2048–526335 may change.
It flushes the partition body before writing and flushing the primary boot
sector. This ordering cannot make a partial write safe to boot.

Require exit 0, a matching `stage_receipt_sha256` for `esp-stage/result.json`
and independent verification of the FAT tree and all bytes outside the
partition. The receipt binds both disk observations, the protected digest
and the three reviewed pins. It grants no boot authority. On interruption,
a missing receipt or a mismatch, isolate the disk. Preserve the attempt and
reconcile the stopped backing against the approved inputs read-only. Never
clear the marker, replay a write or boot an uncertain image.

## Focused checks

Use a new temporary output directory for the two Rust commands and remove
the generated outputs when done. The host test also uses an independent
[FAT reader](../tests/fixtures/uefi_reader.py) to check the directory tree,
both FATs, chains, file bytes and free space.

```sh
tmp=$(mktemp -d)
rustc +1.98.0 --edition=2024 --test userland/experiments/uefi-bundle.rs -o "$tmp/esp-tests"
"$tmp/esp-tests"
rustc +1.98.0 --edition=2024 --target=x86_64-unknown-none --crate-type=rlib \
  --crate-name=uefi_bundle -C panic=abort -O userland/experiments/uefi-bundle.rs -o "$tmp/libuefi_bundle.rlib"
PYTHONPATH=tests python3 -B -m unittest -v test_uefi_stage test_uefi_bundle
```
