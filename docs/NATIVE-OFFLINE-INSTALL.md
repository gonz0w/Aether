# Install the offline development base on one disposable QEMU disk

Run each step separately from the Aether repository root on the trusted
build host. Stop on any error. Keep the same private directory and disk
throughout. Never use physical devices, operator data or outside writers.

The host changes optical images between boots. Sys-init launches the
serial inventory and GPT clients. A separate live image creates the pool
and installs the base. Another verifies it read-only. The host stages EFI
on the stopped target. The last two boots use only the installed disk.
The separate installer UI and distribution release images are outside
this development procedure.

`scripts/offline_install.py --help` lists the three commands. Exit 0
means that step completed, 64 means invalid usage and 1 reports a failed
operation. Results and serial output go to stdout. Progress and errors
go to stderr. Keep the private JSON receipts and pin their exact file bytes.

- `review-install.json` uses schema `aether-offline-install-review-v1`.
  `root_build` and `plan_sha256` hash the creation build record and GPT
  plan. `installation` is the v2 base identity. `inventory`, `gpt` and
  `root` each list the corresponding ISO, seed and target in that order.
  Each row holds the unsigned backing ID, bytes, modification and change
  times in nanoseconds, and file SHA-256. Preserve all 64 bits of each ID.
- `observed.json` uses schema `aether-offline-install-observed-v1`.
  `review_sha256`, `plan_sha256`, `serial_sha256` and `stop_sha256` bind
  the review, GPT plan, inventory transcript and stop receipt. `target_id`
  and inventory `generation` are 16 lowercase hex digits each.

## Prepare and inspect

Use the [pinned development inputs](../sys-init/docs/R1-ZSH-SOURCE.md),
[serial prerequisites](NATIVE-INSTALLER.md#build-and-launch) and a private
[first-boot JSON file](../sys-init/docs/FIRST-BOOT.md). Select the offline
serial profile, for example with hostname `aether-lab-7`. Use a fresh name
for every output and reserve 8 GiB. The commands below use shell functions
to repeat the same reviewed inputs. Substitute the local input paths.

```sh
work=userland/build
base="$work/hash-leaf"
tools=.deps/source-tools.json
settings=.deps/first-boot.json
media="$work/media239"
image="$work/base239"
installed="$work/installed239"
python3 -B sys-init/scripts/build-development.py "$PWD/$image" \
  --base "$PWD/$base" --tools-lock "$PWD/$tools" --sources "$PWD/.deps/source-inputs"
```

Review the [offline base](../pkg-mgr/docs/BASE-INSTALL.md) and set `lock`
to the reviewed SHA-256 of `$image/inputs/artifacts.json`. Pins below are
lowercase SHA-256 hex from independent review. Do not infer authorization
from a digest. Build the normal creation image.

```sh
build_engine() {
  python3 -B scripts/r1_openzfs_engine.py "$@" --support "$base/support" \
    --sdk "$base/sdk/stage/usr" --runtime "$base/runtime" --toolchain "$tools" \
    --install-base "$image" --install-lock-sha256 "$lock" --first-boot-settings "$settings"
}
build_engine root-create --work "$work/create239"
```

Set `record` to the reviewed v2 `$work/create239/installed.json` digest.
Preparation creates the two ABI22 images, one protected 1 GiB pool seed and
one 512 MiB zero-filled target. It does not launch a guest.

```sh
python3 -B scripts/offline_install.py prepare --media "$media" \
  --iso "$work/create239/aether.iso" --install-record-sha256 "$record"
```

Review `review-install.json` under `$media`. Compare the three image
identities and hashes, seed and target observations, installation and
`gpt/plan.bin` against the [fixed layout](NATIVE-STORAGE-GPT.md). Set
`review` to the reviewed JSON digest. Launch the read-only checkpoint first.

```sh
python3 -B scripts/offline_install.py inventory --media "$media" --review-sha256 "$review"
```

The launcher sends inventory then cancel. Require normal reclaim and halt,
unchanged media and `observed.json`. Neither the live ISO nor the reserved
testpool_zstd disk is eligible. Compare the blank ID and size in the serial
output to the independently checked target. Reject any ambiguity. The guest
gets no write grant. Save the transcript in `inventory/forward/serial.log`.

## Confirm and install

**Destructive.** Obtain explicit operator confirmation of this target,
the GPT layout, the pinned base and settings and the subsequent ZFS and EFI
writes. Set `observed` to the reviewed `observed.json` digest and `target`
to the confirmed 16-digit lowercase hexadecimal blank ID. Never select by
PCI slot. Both serial boots have a 30-second deadline and run without a NIC.

```sh
python3 -B scripts/offline_install.py apply --media "$media" \
  --inventory-sha256 "$observed" --confirm-target "$target"
```

This single-use command rechecks the target under lock. The GPT worker
inspects, previews, applies five sectors, inspects again and closes. Require
`gpt/run/reconcile.json` to show a completed boot and exact approved GPT.
The resulting `review.json` binds the same disk and seed to root creation.
**Skip `storage_roots.py prepare`** since that standalone command creates
different media. Review each plan, image, prior stop and media observations
before its one authorized launch. Use `iso_pin`, `plan_pin` and `review_pin`
for the three digests in each row.

| Role | ISO under media | Plan | Review |
| --- | --- | --- | --- |
| create | image/aether.iso | plan.bin | review.json |
| cold | cold-image/aether.iso | cold-plan.bin | cold-review.json |

```sh
launch_root() {
  python3 -B scripts/storage_roots.py launch "$1" --media "$media" \
    --install-record-sha256 "$record" --iso-sha256 "$iso_pin" \
    --plan-sha256 "$plan_pin" --review-sha256 "$review_pin"
}
launch_root create
```

Require a published installation, staged settings, confirmed export and
stop, and matching protected bytes. From `run/result.json` take `pool` and
`leaf` from the corresponding GUID fields, `backing` from `after[2][0]`
and `guids` from `gpt_guids`. Use exact decimal integers and preserve
the GPT hex string. Set `creation` to the result digest.

```sh
build_engine root-read --work "$work/cold239" --pool-guid "$pool" --leaf-guid "$leaf"
python3 -B scripts/storage_roots.py plan cold --media "$media" \
  --install-record-sha256 "$record" --iso "$work/cold239/aether.iso" \
  --creation-receipt-sha256 "$creation"
```

Replace all three launch pins with the reviewed **cold** row before running
`launch_root cold`. Allow 360 seconds per root guest. Require verified files,
prepared settings, confirmed stop and unchanged media. Set `cold` to the
`cold-run/result.json` digest.

## Stage EFI and prove persistence

```sh
build_engine installed --work "$installed" --pool-guid "$pool" --leaf-guid "$leaf" \
  --install-record-sha256 "$record" --installed-backing "$backing" --installed-gpt "$guids"
zig test --test-filter 'root engine admission' --dep engine \
  -Mroot=kernel/native_root_fit.zig -Mengine="$installed/filesystem.elf" \
  --cache-dir .zig-cache --global-cache-dir .zig-cache/global
```

Review the bound [installed build](NATIVE-INSTALLED-ENGINE.md). Set
`engine` to the `$installed/engine.json` digest.

```sh
efi_bundle() {
  python3 -B scripts/uefi_bundle.py "$@" --build "$image" --settings "$settings" \
    --install-lock-sha256 "$lock" --gpt-guids "$guids" --pool-guid "$pool" \
    --leaf-guid "$leaf" --installed-build "$installed" --installed-receipt-sha256 "$engine" \
    --installed-backing "$backing"
}
efi_bundle inspect > "$media/inspection.json"
```

Review the members and target. Set `selection` to `selection_sha256`.

```sh
efi_bundle prepare --install-record-sha256 "$record" --selection-sha256 "$selection" \
  --work "$work/esp239"
```

Check the [EFI preview](NATIVE-UEFI-BUNDLE.md) independently and set
`preview` to the `esp.fat` digest. Stage once on the stopped disk.

```sh
efi_bundle stage --install-record-sha256 "$record" --selection-sha256 "$selection" \
  --work "$work/esp239" --media "$media" --cold-receipt-sha256 "$cold" --preview-sha256 "$preview"
```

Verify all EFI bytes and unchanged space outside EFI. Set `stage` to the
`esp-stage/result.json` digest. Review each disk-only launch independently.

```sh
boot_installed() {
  python3 -B scripts/installed_boot.py --media "$media" --stage-receipt-sha256 "$stage" \
    --selection "$media/inspection.json" --installed-build "$installed" "$@"
}
boot_installed --save
```

Require serial Zsh with the selected settings, creation of `/home/saved`,
bytecount import and confirmed export and stop. Set `save` to the reviewed
`installed-run/result.json` digest. Run `boot_installed --reboot-from-sha256 "$save"`.
Require a new generation, `abcdef`, package verification and bytecount
output 6 without reinstalling. Check both UART captures, successful cleanup,
`installed-reboot/result.json` and unchanged protected ranges, seed and ISOs.

## Stop and recover

Never clear an attempt, recreate a missing receipt or retry a write.
Confirm QEMU stopped before inspection. Preserve the last confirmed receipt,
commands, digests, serial and stop logs. Quarantine any uncertain medium.
Use [independent live access](NATIVE-UEFI-BUNDLE.md#get-an-independent-live-shell)
with the failed disk detached. It cannot recover installed data.

| Last confirmed phase | Failure and response |
| --- | --- |
| Preparation | No eligible disk, denied inventory or mismatched confirmation means no approved write. Check identity and access. |
| Inventory | A denied claim before guest launch writes nothing. If GPT started, check both tables and the entire disk. Missing completion leaves effects unknown even with correct bytes. |
| GPT | Insufficient space stops publication. Creation can have changed the pool. Require both publication and cold verification before EFI. |
| Cold verification | A failed EFI stage can leave partial boot files. Use [stopped inspection](NATIVE-UEFI-BUNDLE.md#inspect-interrupted-staging). Never boot without a verified stage receipt. |
| EFI verified | Interrupted package publication may leave a candidate or the final name. Treat lost completion as unknown. Do not repeat import, activate anything or authorize readback without the successful save receipt. |
| Exported save | A failed reboot leaves subsequent effects unknown. Keep the disk detached and preserve both attempt directories. |

After review, retire only disposable outputs with known stops and no
outstanding recovery hold. Use fresh media and new approval for a new run.
Focused host checks use doubles for interruption and exhaustion. They do
not establish physical durability or release readiness.

```sh
PYTHONPATH=tests python3 -B -m unittest test_offline_install test_storage_partition \
  test_storage_install test_root_install test_uefi_stage test_installed_boot
python3 -B scripts/native_installer.py inventory check
python3 -B scripts/native_installer.py gpt check
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --work userland/build/pub239 --toolchain .deps/source-tools.json
```
