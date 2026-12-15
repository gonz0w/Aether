# Build the installed OpenZFS service

The opt-in `installed` role builds an early x86_64 filesystem service for
[#238](https://github.com/gonz0w/Aether/issues/238). It also builds the matching
sys-init supervisor. This command never opens the target, publishes an
EFI bundle or starts a guest. The separate [EFI preview](NATIVE-UEFI-BUNDLE.md)
can consume the installed kernel and matching session.

## Inputs and build

Use the trusted private workspace, pinned tools and support tree from the
[development build](../sys-init/docs/DEVELOPMENT-IMAGE.md). Exclude concurrent
writers. Set `base` to that build's source prerequisites, `tools` to the tool
lock, `image` to its development output and `work` to a fresh output path.
Use the exact [settings](../sys-init/docs/FIRST-BOOT.md), reviewed artifact
lock SHA-256 (`pin`) and v2 `installed.json` SHA-256 (`record`) from the
[offline installation](../pkg-mgr/docs/BASE-INSTALL.md). Use the distinct
decimal pool and leaf GUIDs from the [export receipt](NATIVE-ROOT-POOL.md).
Keep the GUIDs as exact integers. An example selection with those values
can establish build fit only.

From the repository root, use the pinned Zig on PATH.

```sh
python3 -B scripts/r1_openzfs_engine.py installed --work "$work" \
  --support "$base/support" --sdk "$base/sdk/stage/usr" --runtime "$base/runtime" \
  --toolchain "$tools" --install-base "$image" --install-lock-sha256 "$pin" \
  --install-record-sha256 "$record" --first-boot-settings "$settings" \
  --pool-guid "$pool_guid" --leaf-guid "$leaf_guid"
zig test --test-filter 'root engine admission' --dep engine \
  -Mroot=kernel/native_root_fit.zig -Mengine="$work/filesystem.elf" \
  --cache-dir .zig-cache --global-cache-dir .zig-cache/global
```

Check `engine.json` against the reviewed identities and the digests of
`filesystem.elf`, `owner/owner.bin`, Zsh, its helper and the package
bundle. Require a successful build and the installed session entry.
The builder reconstructs the canonical v2 record with pkg-mgr.
Only the expected lengths and SHA-256 digests go into the verification
table. The service verifies the original development engine on the root.
The early engine and sys-init executables are separate from the development
copies on the root. The builder uses the pinned terminal data and original
package bundle for sys-init. It checks the combined layout with the installed
kernel parser. Without a target selection it discards the temporary envelope.
Never boot these binaries under the live disk grant. The pins establish
consistency with trusted inputs. Release authentication remains open.

## Installed partition profile

To build the paired kernel as well, append both options to the installed
build command above. Use a fresh work directory.

```sh
--installed-backing "$backing" --installed-gpt "$gpt_guids"
```

Use the nonzero decimal backing identity from the stopped direct file's
[storage observation](../scripts/storage_inventory.py) and the 96 lowercase
hex digits of the disk, EFI and ZFS GUIDs in GPT byte order. Example
identities are suitable for a build check only. Neither option opens media.
The builder selects the existing interactive geometry and invokes
`zig build installed-kernel` with `-Dnative-installed` and two SHA-256
pins. Check `session.kernel` in `engine.json` against the reviewed selection,
`bin/aether` and `envelope.bin`. Use the same directory and reviewed receipt
for the [installed preview](NATIVE-UEFI-BUNDLE.md#inspect-prepare-and-verify).
The live profile cannot admit the installed envelope.

The first pin covers the exact `AENFS015` envelope including the selected
engine and supervisor. The kernel verifies it before launching sys-init.
The second covers the backing identity, capacity, pool and leaf GUIDs,
GPT GUIDs and canonical GPT metadata, in that order. All integer fields
are unsigned little-endian 64-bit values. The target pin remains stable
across an export on that backing. Copying to another backing requires a
new selection.

### Required launch contract

The [trusted QEMU launcher](../scripts/installed_boot.py) must verify the last
successful export and the staged payload, lock and reobserve the stopped
direct file, and hold the verified descriptor until confirmed shutdown.
Exclude hotplug, alternate disks and outside writers. Supply one legacy
VirtIO block device at PCI slot 6 on bus 0 with 1,048,576 sectors of 512
bytes. Use a fresh nonzero generation on each boot.

Use [launch_plan](../scripts/installed_partition.py) with that observation,
generation and selected identities, envelope and pins. Provide its 2,728
bytes as `opt/org.aether/installed-plan` in fw_cfg and the observed 112-byte
snapshot as `opt/org.aether/installed-snapshot`. The plan contains
`AEZFI001`, the snapshot, GPT GUIDs and the five canonical GPT sectors.
The snapshot at plan bytes 8 through 119 contains `AEINS001`, generation,
backing identity, byte capacity, stopped disk SHA-256, pool and leaf GUIDs
and the envelope SHA-256. The kernel checks agreement and stability.
Only the launcher can establish descriptor identity, the stopped disk
digest and freshness across boots. Replaying both records together cannot
be detected by a stateless guest.

Sys-init in slot 10 can transfer the partition once to the live slot 0
engine of generation one. The kernel starts the reserved queue on that
transfer, compares all 67 GPT sectors with the approved layout and checks
the device binding again. Only the engine can use relative sectors 0
through 520,191, mapped to 526,336 through 1,046,527, and flush. No raw
disk handle or whole-device fallback exists. Close, termination and fault
retire access. Clean halt requires confirmed close, normal engine exit
with zero status, reclamation and the existing console and channel cleanup.
Uncertain binding, I/O or shutdown requires a stop and reconciliation.
Never reuse the queue or automatically retry the import.

## Boot the staged disk once

This internal check drives the interactive shell over serial. It writes
to the OpenZFS partition during normal import, provisioning and export.
Use the same trusted private workspace as for
[EFI staging](NATIVE-UEFI-BUNDLE.md#stage-once-on-a-stopped-disposable-disk).
Keep the original `$media/inspection.json` from
[preview inspection](NATIVE-UEFI-BUNDLE.md#inspect-prepare-and-verify).
If staging stopped before publishing the result, follow the
[read-only inspection procedure](NATIVE-UEFI-BUNDLE.md#inspect-interrupted-staging)
and leave the target detached.

Finish staging, confirm the independent readback and review the inputs.
Set `stage_pin` to the independently approved SHA-256 of
`esp-stage/result.json`. Keep the creation, cold and staging records, the
installed build and the original stopped disk. The launcher needs no ISO,
seed, preview file or mounted filesystem. Exclude other users of the backing.
The byte-zero lock coordinates cooperating launchers while leaving QEMU's
own file locks available. Do not rename or replace files during the run.

After separate review and authorization for one installed boot, run from
the repository root with the pinned QEMU on PATH.

```sh
python3 -B scripts/installed_boot.py --media "$media" \
  --stage-receipt-sha256 "$stage_pin" --selection "$media/inspection.json" \
  --installed-build "$installed"
```

Before opening the disk, the launcher checks the installed build's
`owner/first-boot.bin` against the selected installation digest and
[sys-init's exact 80-byte encoding](../sys-init/docs/FIRST-BOOT.md#staging-and-readback).
This applies to the single boot and both persistence commands. If stderr
reports a first-boot settings error and says QEMU did not start, this
invocation exited 1 with no JSON output or new attempt. Keep the disk
detached. Check the original build and selection against the reviewed
installation. Never supply defaults, replace a digest or clear an earlier
attempt. A local build check cannot establish the state of the disk.

The host checks the selection and receipt chain, hashes the locked disk,
checks both GPTs and the full EFI partition and supplies the bound records
above. QEMU inherits read-only probe and writable descriptors for the same
file. It uses one CPU, 256 MiB of RAM, fresh temporary firmware variables,
no network and no optical drive. No serial input is accepted from the host
operator. The check waits up to 60 seconds for the first prompt, prints
the hostname, terminal, locale, timezone and home directory, then sends
`exit 0` at the next prompt. The serial runner keeps its 64 KiB UART,
330-second session and 360-second total limits.

Require exit 0 and JSON schema `aether-installed-boot-v1` with
`result_sha256` matching `installed-run/result.json`. Success requires
the selected settings, both normal exits and reclaims, the sys-init cleanup
and kernel halt records, confirmed emulator shutdown and unchanged bytes
outside the OpenZFS partition. The result records the generation, plan
digest and before and after disk observations. It grants no further launch.
Keep the receipts private. Invalid usage exits 64. On failure or interruption
inspect the attempt, serial capture and transport record if available.
Confirm the emulator has stopped before inspecting media. Treat a missing
or uncertain export as a recovery case. Never remove the attempt directory
to retry. For local access, use a
[separate live shell](NATIVE-UEFI-BUNDLE.md#get-an-independent-live-shell)
with the installed disk detached.

### If the installed filesystem fails to start

The launcher reports the engine exit code on stderr when it observes a
single engine start, a nonzero exit and the supervisor panic before any
shell admission or input. It requires a complete capture and confirmed
QEMU stop before it checks the locked disk again. The command exits 1
with no success JSON. This applies to all three boot commands.

1. Keep the disk detached. Preserve the attempt directory, `installed-run`
   for the first boot or `installed-reboot` for readback. Never clear it
   to retry. For local access, start a separately reviewed
   [live shell](NATIVE-UEFI-BUNDLE.md#get-an-independent-live-shell)
   with its own fixture. It cannot repair the installed disk.
2. Review `transport.json` and `uart.bin`. If the stop or capture is
   uncertain, the launcher skips the post-failure disk check. Confirm
   shutdown before any media inspection. A generic incomplete boot or a
   missing report leaves the cause unresolved.
3. Check `failure.json` (schema `aether-installed-startup-failure-v1`)
   against `attempt.json`. Require the same `plan_sha256`. Compare the
   stopped disk observation `after` with `before` and
   `protected_after_sha256` with `protected_sha256`. A protected digest
   mismatch means bytes outside OpenZFS changed. Stop and investigate.

The numeric `engine_exit` alone cannot distinguish a root import error
from failed installation or settings verification. Writable import may
already have changed the pool. Even with matching digests, `export`
remains `unknown`. The report cannot authorize a reboot.

### Test an unavailable root device during import

Use a fresh disposable QEMU disk. Create and cold-check the installation
normally. Append `--root-import-fixture` to the bound installed engine
build, the installed EFI inspect, prepare, verify and stage commands, and
the [single boot command](#boot-the-staged-disk-once). Check that
`root_import_fixture` is `unavailable` in both the pinned engine receipt
and the selection's `installed` object. Do not combine this case with a
settings fixture, save or reboot.

The test engine reads the real exported labels and builds the normal
pool configuration. Only the OpenZFS file vdev gets a replacement open
function. It returns `ENODEV` for the selected root device. Exit 204
requires both the observed denial and a failed `spa_import`. A failure
before the open, an unexpected successful import or a generic panic
cannot qualify. This tests device loss during import on an intact disk.

Require launcher exit 1, an unavailable root device diagnostic, zero
input, no shell, confirmed stop and no success record. Follow the
[failed startup procedure](#if-the-installed-filesystem-fails-to-start).
Require `expected_refusal` true, `engine_exit` 204 and an unchanged
whole disk observation, including the protected digest. Keep the target
detached and check the separate live shell on its own fresh fixture.
Never retry the failed boot or assume that the pool was exported.

### Test missing and corrupt settings on disposable disks

These two destructive test builds are for isolated QEMU qualification.
Each requires a new, separately reviewed installation. Never attach an
operator disk, reuse a failed target or select a test build for normal boot.

1. Create the [offline base](../pkg-mgr/docs/BASE-INSTALL.md) with the
   reviewed settings and complete the standard read-only cold check.
   Leave the creation and cold profiles unchanged.
2. Choose `case_name=missing` or `case_name=corrupt`. Append
   `--settings-fixture "$case_name"` to the bound installed kernel build,
   then to each installed EFI inspect, prepare, verify and stage command.
   Check `settings_fixture` in the reviewed engine receipt and the
   `installed` section of the selection. Verify all staged bytes.
3. After launch review, append that same option to the
   [single boot command](#boot-the-staged-disk-once). The case is compiled
   into the engine. The launcher checks the pinned selection and sends
   no input. A prompt, timeout, different failure or uncertain stop fails
   the experiment. Never use save or readback with this option.

The engine first verifies the original installation. It then renames
`first-boot.bin` to `first-boot.hidden` or flips one bit in byte 16 of
the file through OpenZFS. It closes the view, retires the transaction,
checks the result in a fresh view and repeats installed verification
before service startup. This exercises the changed filesystem in the same
boot. It does not demonstrate persistence of the fault after power loss.

The command must exit 1 with no success JSON. Follow the
[failed startup procedure](#if-the-installed-filesystem-fails-to-start).
Require `failure.json` with the chosen `settings_fixture`,
`expected_refusal` true, a changed disk digest and unchanged protected
bytes. Engine exit 201 requires the missing settings lookup. Exit 202
requires the changed settings digest. Neither code alone qualifies the
test. Keep both targets detached for the independent live shell check.

## Verify persistence on a second boot

For a separately approved pair, use a freshly staged disk. Skip the single
boot above. Keep the same stage pin, inspection and installed build for
both launches. Each invocation starts one VM and has the same resource,
shutdown and recovery requirements as the single boot.

```sh
python3 -B scripts/installed_boot.py --media "$media" \
  --stage-receipt-sha256 "$stage_pin" --selection "$media/inspection.json" \
  --installed-build "$installed" --save
```

After the settings query, Zsh writes the six bytes `abcdef` to
`/home/saved` and runs `pkg import` for bytecount. Require `WRITE 0`,
`installed bytecount 0.1` and `IMPORT 0` at the corresponding prompts.
Check the clean export, changed disk digest and unchanged protected
ranges. Review `installed-run/result.json` with mode `save` and state
`exported and stopped` against the plan, serial capture, transport and
stopped disk. Set `save_pin` to its independently verified SHA-256.
Only after the second launch review, run the following command.

```sh
python3 -B scripts/installed_boot.py --media "$media" \
  --stage-receipt-sha256 "$stage_pin" --selection "$media/inspection.json" \
  --installed-build "$installed" --reboot-from-sha256 "$save_pin"
```

The launcher reconstructs the original plan and checks the saved export
against the locked backing and protected ranges. It uses a distinct
generation, the post-export disk digest and fresh firmware variables.
Zsh reads the file, verifies bytecount and executes `/pkg/bytecount --decimal`
with the file as input. Expect `abcdef SAVED 0`, `verified bytecount 0.1`,
`VERIFY 0`, a count of `6` and `RUN 0`. The second boot never installs a
package. Require one collected child, both original workers reclaimed,
clean export and confirmed stop. Check the returned digest against
`installed-reboot/result.json` with mode `readback` and the original
save receipt digest. Keep both attempt directories intact. An interrupted
or failed operation stops the sequence. Neither result permits a third
boot or establishes recovery after power loss.

## Service boundary

- Require an exclusive 520,192-sector grant with read, write and flush.
  The engine checks all four exported labels before writable import.
  Opening a pool writable can change it even when later checks fail.
  The installed profile requires the launch bindings above before transfer.
  The existing creation and read-only grants cannot start this service.
- Validate the pool, single leaf, features, dataset properties and selected
  `rpool/ROOT/default` bootfs. Check the private directory, ownership,
  modes, links, parents and exact contents of all six files including
  `first-boot.bin` and `installed.json`. Hash in 4 KiB reads and release
  eligible cache blocks after each 128 KiB chunk or final remainder.
- Admit a pristine `rpool/ROOT/home` or both existing private directories.
  Reject partial provisioning. Only this dataset enters the Rust service.
  Its existing bootstrap creates or reopens `pkg` and `home` as separate
  private roots for UID and GID 1000. Clients cannot reach `/aether-base`.
  The normal 4 KiB write limit and service budgets still apply.
- Once both private grants are attached, the engine signals readiness and
  sends [verified settings to sys-init](../sys-init/docs/FIRST-BOOT.md#installed-session).
  The installed supervisor requires those bytes and both grant greetings
  before it can request a shell. The live supervisor keeps its old startup.
- On service or protocol failure, retain the pool borrow for failed-engine
  shutdown. Successful completion requires closing the borrow, draining
  evictions, exporting once, checking the empty namespace and any required
  write ordering, then finishing the existing runtime cleanup. Treat any
  uncertainty as a stop for reconciliation. Never retry automatically.

## Focused host checks

For the partition and its shared shutdown path, use the pinned Zig and
Python from the repository root.

```sh
PYTHONPATH=tests python3 -B -m unittest -v test_installed_boot test_native_partition test_installed_engine
zig test kernel/arch/x86_64/storage_inventory.zig --cache-dir .zig-cache --global-cache-dir .zig-cache/global
PYTHONPATH=tests python3 -B -m unittest -v test_storage_lifetime.StorageLifetime.test_actual_kernel_bodies_and_compiling_failure_controls test_native_af09_drain.NativeAf09Drain.test_pending_counter_arrival_orders
```

For the wider engine checks, use the following group.

```sh
PYTHONPATH=tests python3 -B -m unittest -v test_installed_engine test_root_pool test_root_install test_storage_install
```

These checks use synthetic inputs and host substitutes. They cover selection,
admission, short reads, changed bytes, private directory reopening, service
failure and export. The native build checks image fit and individual C frames.
See the [sys-init checks](../sys-init/docs/FIRST-BOOT.md#focused-checks)
for the launch record. Startup, persistence and independent live access
require separate guest evidence. None of these checks establishes recovery
of data after a failed installation.
