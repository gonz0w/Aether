# Interactive serial development image

The default x86_64 UEFI ISO uses one disposable OpenZFS disk.
[Diskless rescue](#diskless-rescue) is a separate profile. The prompt runs
inside Aether. A fresh session creates private home and package roots. Later
boots reopen those roots on the same stopped disk. This is a development
checkpoint under [#189](https://github.com/gonz0w/Aether/issues/189) and
[#222](https://github.com/gonz0w/Aether/issues/222) and [#253](https://github.com/gonz0w/Aether/issues/253).
Full integration qualification remains under [#141](https://github.com/gonz0w/Aether/issues/141).

For offline command lookup, see [the system manual index](../../docs/MANUALS.md).
Use the [compiler image](#build-and-run-native-c) for `aether-run` and
local `pkg install`, `pkg remove` and `pkg recover`. The default image
uses embedded imports.

For installer media, [first-boot settings](FIRST-BOOT.md) describe the
offline target handoff. This interactive live image keeps its own defaults.

## Inspect installed package identities

Cam approved [issue 558](https://github.com/gonz0w/Aether/issues/558)
for opt-in development builds and host checks. Pass
`--installed-identity` to the base development builder or the standalone
`development` Owner builder. The `development-cc` Owner host fixture
also supports this switch with `--runtime-host-tests`. Check that the
instrumented build records `installed_identity` as true in
`owner/owner.json`. Leave it off for normal workloads and
existing capture readers. Their exact verification lines stay unchanged.

In this build, `pkg verify` and `pkg verify wc` append
` bytes=N sha256=H` to the usual verification line before its LF.
N is the decimal installed record length. H is the 64-character
lowercase SHA-256 of the bytes reread from storage, including metadata
and notices. Require successful comparison and handle close before
reporting either value. Reject a failed command even if an earlier
verification printed an identity.

For a separately approved campaign, verify bytecount before importing
wc. Verify both packages after import and after a clean export and
cold reopen without reimport. Compare each result with its own
independently recorded package identity. The switch grants no new
access or execution permission. Host tests cannot qualify guest storage.

### Select the host reader

For a separately authorized run, add
`--installed-identity ISO ENVELOPE OWNER REFERENCE` to the launcher
for each of `first`, `install` and `cold`. Supply four lowercase
SHA-256 digests in that order from one independently reviewed build
of the unconfigured base image. Use the ISO, envelope.bin, instrumented
owner.bin and boot-data.bin. Keep the pins outside the capture directory.
The reader trusts that build association. It checks the ISO and envelope
separately and reads the Owner and package reference from the envelope.
It does not extract the envelope from the ISO. Leave the option off for
the separate blank check and all ordinary sessions.

The first script adds `pkg verify` with status label PREVERIFY just
after bytecount import. Each session checks VERIFY and WCVERIFY in
their own prompt intervals against the concatenated six members of
each reference frame, excluding its header. The launcher records the
four pins in installed_identity and requires the same selection on
reopen. Read package_prompt_seconds for the extra first-boot interval
and both later checks. Retain the UART and transport records with the
export. These checks leave admission, fault and recovery evidence
separate.

### Pair counts and check refusals

For a separately approved workload, add `--paired-counts` alongside
the four installed identity pins throughout first, install and cold.
The selection must match on reopen. First creates two additional
home files using Zsh builtins. Cold reuses all four without rewriting
them. Install retains its existing commands. The
[paired reader](../scripts/paired_counts.py) expects decimal output
followed by LF and status zero for each count.

| File | Input | wc -l | bytecount --decimal |
| --- | --- | ---: | ---: |
| empty | Zero bytes | 0 | 0 |
| lines | one, LF, two, LF, tail | 2 | 12 |
| tail | tail without LF | 0 | 4 |
| lf | 4096 LF bytes | 4096 | 4096 |

First and cold also try wc without a flag, with `-w`, with an operand,
and via `/home/wc` and `/pkg/../pkg/wc`. Require a shell diagnostic,
status 126 or 127, no memory admission in that interval and all seven
cleanup phases for the same child. These UART checks cannot observe
ticket issuance directly. Keep the separate
[Owner controls](../../userland/experiments/filesystem-service/development-store.rs).

Compare package_prompt_seconds for each case, including first-boot
file creation. The fixed inputs total 1885, 1220 and 1535 bytes
respectively. Each command fits 71 bytes. These sizes establish no
elapsed-time or guest resource margin. Preserve all existing limits
and stop on a failed check.

### Locate time spent in a paired capture

For a paired session, inspect `paired_timing` in the boot directory's
`result.json`. Capture records these host monotonic durations before
checking command results. The same observations appear in a successful
`export.json`. Match the mode and source revision to
[the fixed schedules](../scripts/run-development.py). The following
intervals partition `transport.elapsed_seconds` without overlap.

- `startup_seconds` ends at the first scheduled prompt. With no scheduled
  prompt it runs through the start of host cleanup.
- `command_seconds` follows `transport.input_stages` in order. Each entry
  begins at the prompt that triggered that input and ends at the next
  scheduled prompt or the start of host cleanup. For example, entry
  three (index 2) in install covers the toybox-dev import.
- `cleanup_seconds` covers host stop and stream teardown through the
  transport measurement. It excludes subsequent disk hashing and receipt
  writes. Use the outer launcher measurement for the full phase cost.

If `last_boundary` is `interrupted`, treat the last command interval
as incomplete even when all its bytes were accepted. Check accepted
bytes, the transport error and cleanup fields before attributing a
timeout. A `halt` boundary alone cannot confirm cleanup or export.
Failures before process creation or an external kill may leave no
timing record. Never add the overlapping package and bytecount
measurements to these durations or resume from a failed capture.

## Build

Start at the public repository root. Follow [the offline input recipe](R1-ZSH-SOURCE.md)
through the `r1_openzfs_support.py` step, including firmware, tool checks,
source archives, SDK and runtime. Keep its `work` and `sources` variables.
Use new paths under `userland/build` for the image and session. If you
already have the SDK, runtime and OpenZFS support, set `work` to their
parent, `sources` to the offline archive directory and `tools_lock` to
the matching tool lock. The recipe puts the lock at `$work/tools.json`.

```sh
tools_lock="${tools_lock:-$work/tools.json}"
image="$PWD/userland/build/development"
session="$PWD/userland/build/my-session"
python3 -B sys-init/scripts/build-development.py "$image" \
  --base "$work" --tools-lock "$tools_lock" --sources "$sources"
```

Include `toybox-0.8.14.tar.gz` in `$sources` using the
[existing source pin](../../userland/experiments/toybox-reference/source.lock.json).
The builder compiles VT100 data, Zsh, bytecount, standalone Toybox wc, the corrected grep/cut package, the filesystem engine,
the sys-init Owner and kernel. It checks the linked sizes, stack use and
envelope geometry and writes `iso/image.json` and `iso/image/aether.iso`.
The build machine and pinned tools are trusted. No signing or source authenticity
claim follows from the local hashes.

## Rescue console smoke

For [#472](https://github.com/gonz0w/Aether/issues/472), use the offline inputs
above and a new private directory. This dedicated build uses the base filesystem
engine and grants. It still needs a working disposable pool. It provides a
scripted shell check only, without a standalone rescue filesystem or utilities.

```sh
image="$PWD/userland/build/rescue"
python3 -B sys-init/scripts/build-development.py "$image" --rescue \
  --base "$work" --tools-lock "$tools_lock" --sources "$sources"
python3 -B sys-init/tests/test_engine_loss_image.py
python3 -B sys-init/tests/test_development_sessions.py
python3 -B sys-init/scripts/build-r1-zsh-owner.py development --runtime-host-tests \
  --work "$image/host" --rustc "$rustc" --terminfo "$image/assets/vt100" \
  --probe "$image/owner/development.sha256" --rescue
```

Use the locked Rust compiler for `rustc`. Check the ordinary entry too by
omitting `--rescue` on the host test and choosing a fresh work directory.
Review the paired Owner and Zsh executable, fit and image receipt before
one offline boot with a fresh fixture. Keep the 360 second session limit.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue \
  --fixture "$sources/testpool_zstd.tar.gz"
```

The Owner selects `sh -i +m +o zle` at entry. The wrapper checks the complete
argument and environment record before passing it to Zsh. Only the prompt,
`PATH=/nonexistent` and `LC_ALL=C` are supplied. This limits command lookup
without changing filesystem authority. Expect `AETHER-RESCUE>`, sh expansion
and variable behavior, clean exit, shell and engine reclaim and a confirmed
host stop. Look in `session/boot-1` for `uart.bin` and a passing `result.json`.
Keep each probe within 63 bytes plus the line ending for the canonical TTY.
Stop on failure and preserve the session. Never reuse this disk.
Use the separate lifecycle check below for Ctrl-C and EOF.

### Cut power during a rescue append

[Issue 527](https://github.com/gonz0w/Aether/issues/527) uses the
[move image](#move-files-and-roll-back-a-replacement) and the same
guarded offline settings, firmware and per-boot limits. Use a fresh
private session after review. Stop on the first unexpected result.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
runner=sys-init/scripts/run-development.py
python3 -B "$runner" "$image/iso" "$session" --qemu "$qemu" \
  --names safe copy live --check rescue-power-seed \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B "$runner" "$image/iso" "$session" --qemu "$qemu" \
  --names safe copy live --check rescue-power-cut
~~~

1. Store stable followed by a newline in live and safe/copy. Require both
   digests, a byte comparison, the single-name listing and eight reclaims.
2. After a clean stop, reopen that disk. Append pending and a newline.
   Kill the dedicated QEMU process group on a fresh virtio write trace
   after command echo and before completion. Require signal 9, complete
   capture, confirmed process teardown and intact disk guards. Preserve
   the original and both receipts. There is no guest cleanup or export.
   Never retry the write or boot the original. Review the stopped disk
   and recovery proposal separately before booting an exclusive copy.

This simulates sudden VM loss. Host writeback remains in effect. A
device request shows activity during the command and cannot establish
physical persistence, sector tearing or the precise commit boundary.

### Recover a verified copy of the interrupted pool

The [#527 recovery decision](https://github.com/gonz0w/Aether/issues/527)
covers only the pinned interruption. Require all four labels to match
the expected pool and leaf, ACTIVE state and transaction group 810.
Ordinary images still require EXPORTED. The recovery engine checks ACTIVE
and exactly 810, retains the existing identity and geometry checks, and
imports with flags zero and rewind disabled. The controller binds the
complete stopped bytes and both prior boots before creating a separate
writable file. Never boot the original or change its labels.

After a host restart, the runner accepts only the pinned device-number
transition for the stopped original. It checks the path, inode and file
change and modification times, ownership, exclusive link, locked
descriptor, original receipt and full guarded digest. It preserves both identities in the copy receipt.
A further identity change requires review. The copy never changes identity.

From the repository root, use the verified offline base, the original
#525 move build and a new private output directory. The following builds
only the recovery engine and image. The existing shell, Owner, boot data
and rescue archive must match the pinned recovery artifact lock.

~~~sh
set -eu
umask 077
base="$PWD/userland/build/base"
move="$PWD/userland/build/issue525"
work="$PWD/userland/build/issue527"
python3 -B scripts/r1_openzfs_engine.py development-rescue-move \
  --rescue-power-recovery --work "$work/engine-work" \
  --support "$base/support" --sdk "$base/sdk/stage/usr" \
  --runtime "$base/runtime" --toolchain .deps/source-tools.json
PYTHONPATH=sys-init/scripts python3 -B - "$move" "$work" <<'PYTHON'
import importlib, json, sys
from pathlib import Path
import rescue_set
builder = importlib.import_module('build-development')
move, work = map(Path, sys.argv[1:])
tools = json.loads(Path('.deps/source-tools.json').read_text())['tools']
builder.assemble(work, {name: tool['path'] for name, tool in tools.items()},
                 work / 'engine-work', move / 'shell', move / 'owner',
                 rescue_set=move / 'archive.bin', rescue_storage=True,
                 rescue_paths=rescue_set.MOVE_MODE)
PYTHON
python3 -B -m unittest discover -s tests -p test_rescue_recovery_engine.py
(cd sys-init/tests && python3 -B -m unittest test_rescue_set test_rescue_power test_rescue_power_serial)
~~~

Review the exact ISO, tool and firmware identities, label and stack checks,
controller, retained captures and copy inputs separately before execution.
The commands below describe a single authorized pair. Rebuilding, reading
this record or making another copy does not renew the attempt. Keep the
same 60/330/9/360 second limits, one CPU, 256 MiB, fresh firmware, no NIC,
8 GiB of private output and 100 GiB free. Stop on the first unexpected
result. Preserve the stopped original and the evidence for review.

~~~sh
set -eu
umask 077
runner=sys-init/scripts/run-development.py
qemu="$(command -v qemu-system-x86_64)"
pin=dd9a26fdb40547031d3cdebac11aadd83cdca6be541f4fef8788e2fd4c253fa0
python3 -B "$runner" "$work/iso" "$work/recovery" --qemu "$qemu" \
  --names safe copy live --check rescue-power-recover --checkpoint "$work/session" "$pin"
python3 -B "$runner" "$move/iso" "$work/recovery" --qemu "$qemu" \
  --names safe copy live --check rescue-power-verify
~~~

The recovery session must find only `copy` in `/home/safe`, verify
`stable` followed by a newline in both files, then exercise damage and
restoration of `/home/live` from the backup. Require clean export before
checking both files and the listing again on the same copy with the
ordinary move image. A different append outcome needs separate analysis.
This check does not establish physical write ordering or general repair.

### Interrupt recovery and check damaged storage

For [#525](https://github.com/gonz0w/Aether/issues/525), use the
[reviewed move image](#move-files-and-roll-back-a-replacement) and its
name rules, media safeguards and per-boot limits. Use two fresh private
sibling session directories. Stop the sequence at any unexpected result.
Never boot the damaged copy again or continue from an uncertain stop.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
runner=sys-init/scripts/run-development.py
python3 -B "$runner" "$image/iso" "$session" --qemu "$qemu" \
  --names one two live --check rescue-interrupt \
  --fixture "$sources/testpool_zstd.tar.gz"
pin="$(shasum -a 256 "$session/boot-1/result.json" | cut -d' ' -f1)"
python3 -B "$runner" "$image/iso" "$session-damaged" --qemu "$qemu" \
  --names one two live --check rescue-damage --checkpoint "$session" "$pin"
python3 -B "$runner" "$image/iso" "$session" --qemu "$qemu" \
  --names one two live --check rescue-interrupt-rollback
python3 -B "$runner" "$image/iso" "$session" --qemu "$qemu" \
  --names one two live --check rescue-interrupt-verify
~~~

1. Save the original and install the update. Send Ctrl-C when the shell
   prints WAIT before reading its answer. Require status 130, no BAD
   output, both hashes and a clean halt with 13 reclaims.
2. Lock and replay the stopped seed. Zero the configuration areas in all
   four pool labels on an exclusive copy. Expect failed import, engine
   reclamation, no shell or export, and no change to either disk during boot.
3. Reopen only the healthy seed. Require occupied rollback and missing
   source failures, verify both versions again, then move the update aside
   and restore the original. Require 21 reclaims.
4. Check rollback cold, recover the flat file and remove the test directories.
   Require 18 reclaims. This exercises operator cancellation between completed
   writes and clean shutdowns. Power loss and in-place repair remain untested.

### Move files and roll back a replacement

For [#523](https://github.com/gonz0w/Aether/issues/523), follow the
[filename rules and build steps](#choose-rescue-filenames-across-cold-boots)
using fresh private outputs and `--rescue-move` on all three builders.
Keep the qualified Toybox and tr. The 3,421,888-byte archive has SHA-256
`b0fc37a7d04db1f41e991e76a9a1e488decc0543f42d996ad6af557822448ad2`.
The development-rescue-move ISO has SHA-256
`1c457a794b2f3625a12011a57ab653750b7437e36ecb4595f9b98f158eb596c5`.

Use `/bin/mv /home/one/live /home/one/old` to save the original.
Then use `/bin/mv /home/two/live /home/one/live` to install the update.
Each rename requires a vacant destination in a private 0700 directory
with fewer than four children. Only regular 0600 files qualify.
Replacement takes two separate operations. Between them the live name
is absent. To abort at that point, move old back to live. After install,
move the update aside first. There is no force flag or recursive move.

Supply two directory names and a filename, all distinct. The runner
reserves old and new as child names. Each directory/child pair must fit
16 bytes including the slash. Review the exact inputs first.
Use one guarded disposable pool, no network or host devices and fresh
firmware per boot. Allow 60 seconds to prompt, 330 for work, 9 for stop
and 360 total per boot. Stop on the first failure and retain evidence.
Verify the preceding capture, names, emulator, ISO, disk identity and
stopped digest before each continuation.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names one two live --check rescue-move \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names one two live --check rescue-move-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names one two live --check rescue-move-verify
~~~

1. Create two versions. Require an occupied move to fail and check
   both hashes. Save the original under old, list both directories,
   verify both versions and reject five invalid moves. Halt in the gap.
2. Check both directories cold. Install the update across directories.
   Require the old source name to fail, check both listings and hashes
   and compare the installed file. Move it back under new, restore old
   to live and verify both versions.
3. Confirm rollback and the retained update cold. Remove the update,
   restore the original to the flat source, compare bytes and require
   both directories absent after cleanup. Require 19/20/18 reclaims,
   clean stops and intact guards.

### List backups and recover one file

For [#522](https://github.com/gonz0w/Aether/issues/522), follow the
[filename rules and build steps](#choose-rescue-filenames-across-cold-boots)
using fresh private outputs and `--rescue-select` on all three builders.
Keep the qualified Toybox and tr. The 3,421,216-byte archive has SHA-256
`6dfb07dffa87612ccf5b9a41907497a6ab27145b1247b11dfe6775f5c06fadf9`.
The development-rescue-select ISO has SHA-256
`403887b98fe0acbfaf56af5eb638badabc8364bfb9b78a1d78b41c36b692e9c1`.

Use `/bin/ls -1 /home/safe` to list the names in an owned 0700
directory. It can hold up to four regular 0600 backups of at most
4096 bytes each. Keep each directory/filename pair within 16 bytes
including the slash. The existing backup commands still require one
flat operand for cp and cmp, and cp requires an absent destination.
There is no recursive listing or change of working directory.

The runner takes three distinct names in target, sibling and directory
order. It uses the same filenames inside the directory and rejects
console lines longer than 64 bytes. Review the exact inputs first.
Use one guarded disposable pool, no network or host devices and fresh
firmware per boot. Allow 60 seconds to prompt, 330 for work, 9 for stop
and 360 total per boot. Stop on the first failure and retain evidence.
Verify the preceding capture, names, emulator, ISO, disk identity and
stopped digest before each continuation.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names alpha beta safe --check rescue-select \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names alpha beta safe --check rescue-select-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names alpha beta safe --check rescue-select-verify
~~~

1. Start with all three paths absent. Create two different files and
   list the empty directory. Copy beta before alpha, require an ordered
   listing and compare both copies. Require nonempty rmdir to fail.
   Damage alpha, verify hashes and check five prohibited commands.
2. List both backups cold and verify the damaged target and intact
   copies. Restore only alpha. Compare it before removing its backup.
   List beta alone and verify both copies of beta again.
3. Confirm only beta remains in safe. Verify restored alpha by bytes
   and digest and compare beta again. Remove the last backup, require
   an empty listing, remove safe and verify both original files.
   Require 20/17/13 reclaims, clean stops and intact guards.

### Back up and recover a file in a private directory

For [#520](https://github.com/gonz0w/Aether/issues/520), follow the
[filename rules and build steps](#choose-rescue-filenames-across-cold-boots)
using fresh private outputs and `--rescue-backup` on all three builders.
Keep the qualified Toybox and tr. The 3,420,704-byte archive has SHA-256
`b6542252dd9c3387e81c17534859ea9613e01f7f84e5ee18cc8aa4d1e6f31884`.
The development-rescue-backup ISO has SHA-256
`d53b6e7e7ecb638a00a219a79cb8497e1dc9a1523ba18be118f9ed4e54b215d7`.

Give three distinct names in source, directory and child order. The
directory and child together with their separating slash must fit in
16 bytes. The runner also checks each complete 64-byte console line.
Use a fresh, owned 0700 directory with one ordinary file up to 4096 bytes.
Copy to an absent destination with cp. Compare a flat and nested file
with cmp. Either operand may be the nested one. Use cat, sha256sum and
rm on the child directly. Recursive operations, nested shell redirection
and changes to a populated directory's mode are outside this profile.

Review the inputs and exact image first. Use one guarded disposable pool,
fresh firmware for each boot, no NIC or host devices. Allow 60 seconds
to prompt, 330 for work, 9 for stop and 360 total per boot. Stop on the
first failure and retain evidence. Verify prior captures, names, emulator,
ISO, disk identity and stopped digest before each continuation.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names src safe copy --check rescue-backup \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names src safe copy --check rescue-backup-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names src safe copy --check rescue-backup-verify
~~~

1. Verify absence of src and safe. Create src and safe, then copy src to
   safe/copy. Read and compare the copy. Require nonempty rmdir to fail,
   damage src and verify both digests. Check five forbidden argument lists.
2. Confirm the damaged source and intact backup cold. Remove src, restore
   it from safe/copy and verify its digest and equality before removing
   the backup and directory. Check the restored digest again.
3. Confirm cold directory absence and restored file bytes and digest.
   Require 15/12/4 reclaims, clean stops and intact guards. This exercises
   recovery from file damage on one healthy filesystem.

### Manage a directory across cold boots

For [#519](https://github.com/gonz0w/Aether/issues/519), use the
[filename rules and build steps](#choose-rescue-filenames-across-cold-boots)
with fresh private outputs and `--rescue-dirs` on all three builders.
Keep the qualified Toybox and tr. Use the dedicated filesystem engine.
The 3,410,784-byte archive has SHA-256
`3ca76da0be33f854c97deb31ec7a2c969e0ff3780a7fcf92da8873d2f23b94e9`.
The development-rescue-dirs ISO has SHA-256
`cd1f5961d0f712b64615290b83441afd368bd006de1262e15d586865254e7246`.

Select one absent name directly under /home. The runner allows up to
seven bytes to keep the longest status check within 64 bytes. Use only
an empty directory owned by the development account. The allowed forms
are mkdir DIR, ls -d DIR, chmod 700 or 755 DIR, rmdir DIR and
`find DIR -maxdepth 0 -type d -perm 0700` (or 0755). Find prints the
path implicitly on a match. No traversal or recursive changes.

Review the exact image, fixture and inputs before running. Use fresh
firmware for each boot, one guarded disposable testpool, no NIC or host
devices. Allow 60 seconds to prompt, 330 for work, 9 for stop and 360
total per boot. Stop on first failure and retain evidence.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --directory work --check rescue-dirs \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --directory work --check rescue-dirs-remove
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --directory work --check rescue-dirs-verify
~~~

1. Create and list the directory. Require a 0700 match and silence for
   0755. Change to 0755 and reverse the checks. Require denial of nesting,
   traversal, outside listing, unrestricted find and chmod 777.
2. Verify the prior capture, emulator, ISO, name and stopped disk before
   each continuation. List and confirm 0755 cold, restore 0700, verify
   both predicates again, remove and check absence.
3. Confirm absence cold. Recreate, confirm private mode and remove again.
   Require final absence, intact guards, clean stops and 14/9/6 reclaims.
   This checks persisted metadata on a healthy pool. It does not test
   access by a second account.

### Transform and recover selected files

For [#517](https://github.com/gonz0w/Aether/issues/517), follow the
[filename rules and build steps](#choose-rescue-filenames-across-cold-boots)
with fresh private outputs, passing `--rescue-transform` to all three
builders in place of `--rescue-names`. Keep the qualified tr and Toybox.
The 3,405,040-byte archive has SHA-256
`ac72e0e0b4cca609373769cfc185e2ec32fbd0af15703401e15e3b85bb33ba83`.
The development-rescue-transform ISO has SHA-256
`6c92289ed00666e94c84ebacdd305ab8cbf8754d132ab34553c231541ca5c9e4`.

Use distinct ordinary files directly under /home. The four named readers
receive read access to their input. The shell opens the output and both
streams for tr. Redirection can truncate an existing output before a
utility runs. Use a separate scratch file and keep the backup untouched.
These examples each replace the scratch contents.

~~~sh
/bin/head -n 2 /home/src >/home/out
/bin/wc -l /home/src >/home/out
/bin/sort --parallel=1 -S 64K /home/src >/home/out
/bin/awk '{print $1}' /home/src >/home/out
/bin/tr -d '[:space:]' </home/src >/home/out
~~~

Review the exact image, fixture and inputs for one three-boot sequence.
Use fresh firmware each time and one guarded disposable testpool with
no NIC or host device. Allow 60 seconds to prompt, 330 for work, 9 for
stop and 360 total per boot. Stop on first failure and retain evidence.
Use the same source, backup and scratch names throughout. The runner
rejects commands over 64 bytes including the status check and return.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names src bak out --check rescue-transform \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names src bak out --check rescue-transform-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names src bak out --check rescue-transform-verify
~~~

1. Require three absent names. Write three rows (z 3, a 1, b 2) and
   copy to backup. Read back each of the first four outputs. Verify
   the exact digest of z3a1b2 without a newline and confirm source
   integrity and backup equality. Overwrite the source with damaged.
   Require five refusals with status 126 and no utility admission for
   traversal, nesting, an outside path, an awk script file and a tr operand.
2. Before each continuation verify prior capture, disk identity and stopped
   digest, names, emulator and ISO. Check damaged content, backup and
   scratch hashes, remove the damaged file, confirm absence, restore by
   copy and verify the original hash and equality.
3. Reopen cold again. Verify source, backup and scratch, compare the
   restored files and repeat head and wc. Require 20, 9 and 8 reclaims,
   intact guards and clean stops. This checks ordinary file recovery on
   a healthy pool.

### Inspect selected files across cold boots

For [#514](https://github.com/gonz0w/Aether/issues/514), use the
[filename rules and build steps below](#choose-rescue-filenames-across-cold-boots)
with fresh private outputs. Pass `--rescue-inspect` in place of
`--rescue-names` to all three builders. Keep the qualified tr and Toybox.
The 3,404,592-byte archive has SHA-256
`f113fbcfb21bf19c18df692c2767ad37c38590775463d13e5e63f43bf530d5ad`.
The development-rescue-inspect ISO has SHA-256
`578ff1c6a7d712b2b6a8a88861486670861f2c99b30ee1bfc75e8759c9037d83`.

The five additional forms open only their named inputs for reading.
FILE and OTHER are distinct absolute paths directly under /home.

~~~sh
/bin/grep -F Aether FILE
/bin/sed s/old/new/g FILE
/bin/tail -n 2 FILE
/bin/sha256sum FILE
/bin/cmp FILE OTHER
~~~

Review the exact image, fixture and commands before one offline two-boot
sequence. Use fresh firmware each boot and one guarded disposable pool.
Allow 60 seconds to prompt, 330 for work, 9 for stop and 360 total per
boot. Stop on first failure and preserve the session. Supply the same
three names in source, identical copy and different file order.

~~~sh
set -e
umask 077
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names app-A.conf _SAFE_1234567890 old.2 \
  --check rescue-inspect --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names app-A.conf _SAFE_1234567890 old.2 \
  --check rescue-inspect-verify
~~~

1. Require absent names. Write three lines (a, Aether old, z), copy
   the file with cp and write other to the third. Require exact grep
   match and no-match status 1, sed output only, the last two lines,
   the original SHA-256 with pathname and cmp equality and first
   difference (status 1). Require five refusals with status 126 and
   no utility admission for traversal, in-place editing, a nested path,
   a path outside /home and identical cmp operands.
2. Verify the first capture, names, image, emulator, disk identity
   and stopped digest before reopening cold. Repeat all seven inspection
   checks. Require 15 and 9 reclaims, intact guards and clean stops.

### Choose rescue filenames across cold boots

For [#512](https://github.com/gonz0w/Aether/issues/512), start from the
[immutable rescue links](../../userland/experiments/package-hash-fit/README.md#immutable-rescue-set-links).
Use fresh private output paths under userland/build. Pass `--rescue-names`
to build-rescue-set.py for the new helper links. Keep the same qualified
Toybox and tr inputs. The path archive is 3,403,488 bytes with SHA-256
`1ab92f28ec03e2eceb49b8a1f5fb770c5f6a2a8b7f529d5555acafa16c93b4b7`.
The separate `development-rescue-names` ISO has SHA-256
`aac2225e74b091c85d60701573a2fb3ac4fd62c7249f9b1dd3a275e28df6885b`. Other rescue images keep their original pins.

~~~sh
set -e
umask 077
python3 -B sys-init/scripts/rescue_set.py --rescue-names "$WORK" \
  "$QUALIFIED_TR" "$QUALIFIED_TOYBOX" "$archive"
python3 -B sys-init/scripts/build-development.py "$image" \
  --rescue-names "$archive" --base "$base" --tools-lock .deps/source-tools.json \
  --sources "$sources"
~~~

Review the exact ISO, commands and fixture before one three-boot sequence.
Use one healthy guarded testpool, no NIC, fresh firmware per boot and
no host device. Allow 60 seconds to prompt, 330 for the session, 9 for
stop and 360 total per boot. Stop on any failure and preserve the session.
Each continuation requires the preceding successful capture, disk
identity and stopped digest, ISO and emulator identity.

~~~sh
set -e
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names app-A.conf _SAFE_1234567890 old.2 --check rescue-names --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names app-A.conf _SAFE_1234567890 old.2 --check rescue-names-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --names app-A.conf _SAFE_1234567890 old.2 --check rescue-names-verify
~~~

Choose three distinct leaf names in active, backup and moved order.
Use the same names on every boot. Each name takes 1–16 ASCII letters,
digits, underscores, dots or hyphens. Begin with a letter, digit or
underscore and avoid consecutive dots. This keeps both operands within
the console line limit. The five explicit /bin tools take absolute
paths directly under /home. Only the selected operands are available
to each child. Copy and move require distinct names and refuse replacement.
Shell redirection retains its existing behavior.

1. Require three absent names. Seed backup with mode=safe and active
   with damaged, each newline terminated. Read both, list active, move
   active to moved and check absence and moved contents. Expect status
   126 and no utility admission for traversal, nested names, a destination
   outside /home, identical move operands and a removal option.
2. Reopen cold. Verify the missing active file, read moved and backup,
   list moved, copy backup to active, read and list active, remove moved,
   confirm absence and reread backup.
3. Reopen cold again. List and read active, read backup and confirm
   moved remains absent. Require 12, 10 and 5 reclaims respectively,
   intact guards and clean stops. This covers ordinary files on a
   healthy pool. Directory operations and damaged pool repair remain out of scope.

### Recover a named file across cold boots

For [#509](https://github.com/gonz0w/Aether/issues/509), start from the
[immutable rescue links](../../userland/experiments/package-hash-fit/README.md#immutable-rescue-set-links).
Use fresh private output paths under userland/build. Pass `--rescue-paths`
to build-rescue-set.py for the new helper links. Keep the same qualified
Toybox and tr inputs. The path archive is 3,397,824 bytes with SHA-256
`549448cfb074acaca80d0c4b5e6c3f04e4256114365126c41e801b3d17207e6e`.
The separate `development-rescue-paths` ISO has SHA-256
`e5781110644954560f2b603a13e1d34ed468253a1ecac22bf7e8c5c6237c659d`. Other rescue images keep their original pins.

~~~sh
set -e
umask 077
python3 -B sys-init/scripts/rescue_set.py --rescue-paths "$WORK" \
  "$QUALIFIED_TR" "$QUALIFIED_TOYBOX" "$archive"
python3 -B sys-init/scripts/build-development.py "$image" \
  --rescue-paths "$archive" --base "$base" --tools-lock .deps/source-tools.json \
  --sources "$sources"
~~~

Review the exact ISO, commands and fixture before one three-boot sequence.
Use one healthy guarded testpool, no NIC, fresh firmware per boot and
no host device. Allow 60 seconds to prompt, 330 for the session, 9 for
stop and 360 total per boot. Stop on any failure and preserve the session.
Each continuation requires the preceding successful capture, disk
identity and stopped digest, ISO and emulator identity.

~~~sh
set -e
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --check rescue-paths --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --check rescue-paths-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --check rescue-paths-verify
~~~

1. Require three absent files. Seed backup with `mode=safe` and active
   with `damaged`, each with one newline. Hash backup, list and read
   active, move active to moved, check active is absent and hash moved.
2. Reopen the disk cold. Verify the missing active name and both hashes.
   Copy backup to active, read and list it, remove moved and verify absence.
3. Reopen cold again. List and read active, hash backup and check moved
   is still absent. Require 7, 8 and 5 reclaims respectively, intact guards,
   clean halt and confirmed emulator stop.

The closed forms are `cat /home/active`, `ls /home/active`,
`mv /home/active /home/moved`, `cp /home/backup /home/active` and
`rm /home/moved`. The runner uses explicit /bin executables.
This tests ordinary files on a healthy pool. General operands,
directory operations and filesystem repair remain outside this check.

### Check rescue tools on disposable storage

For [#506](https://github.com/gonz0w/Aether/issues/506), build a separate
`development-rescue-storage` image with the same archive and sh as the
32-name diskless check. Use a new private image and session under
userland/build. Review the prepared ISO and runner before one offline
QEMU boot. The reviewed ISO SHA-256 is
`f6ade88162c5bbffae7f132ac08e35983a44929b5ba7565e538ff55d0f99fd69`.

~~~sh
python3 -B sys-init/scripts/build-development.py "$image" \
  --rescue-storage "$set_dir/archive.bin" --base "$base" \
  --tools-lock .deps/source-tools.json --sources "$sources"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-storage \
  --fixture "$sources/testpool_zstd.tar.gz"
~~~

Use fresh firmware variables and only the guarded disposable pool.
Allow 60 seconds to prompt, 330 for the session, 9 to stop and 360
total. Stop on failure and retain the attempt, UART and result.
Never use a host device or attach media to the diskless check.

The shell opens ordinary files in /home. The tools keep their fixed
arguments and inherit the redirected streams. Require external echo
to create active, sed to transform a two-line seed, grep, awk and
sort to inspect it, tr to write a compact copy and tail to save a
backup. External printf overwrites active with shorter content.
Tail restores it from backup. Check all five sha256sum readings,
including the exact final newline, each status, 14 child generations,
16 reclaims, a changed disk with intact guards and a clean stop.
This covers nine external utilities on a healthy pool in one boot.
The other fixed forms retain their separate diskless coverage.
The cold recovery check below uses shell builtins.

### Restore a file on a disposable pool

For [#503](https://github.com/gonz0w/Aether/issues/503), use the
storage-backed `--rescue` image above in a new private session.
The reviewed ISO SHA-256 is
`7969976f29ccab3412b6d24144a761319a8ad605758d76f1e2f7abcc7b3556c6`.
Keep the 32-command diskless image isolated from this disk. This check
uses shell builtins and the existing development /home grant. It
requires a healthy OpenZFS pool and only tests text file recovery.

Review the runner and image before the three boots. Use one fresh
fixture, no network, fresh firmware variables per boot and the same
private disk. Allow 60 seconds to prompt, 330 for the session, 9 to
stop and 360 total per boot. Stop on any failure. Keep the session
and inspect its receipts before advancing. Never attach a host device.

~~~sh
set -e
session="$image/file-recovery"
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --check rescue-files --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --check rescue-restore
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$qemu" --check rescue-verify
~~~

1. Check that /home/active and /home/backup are absent. Create active
   with `mode=safe`, read it, save the bytes read to backup and verify
   the copy. Overwrite active with `bad` and check that no suffix remains.
2. Reopen both files after a cold boot. Restore active from the value
   read from backup and inspect the result.
3. Reopen after a second cold boot and verify both files contain exactly
   `mode=safe`. This stage has no shell writes to either file.

Each read uses an empty delimiter and reaches EOF with status 1.
The expected text has no newline. Require the complete bracketed
value and successful writes. Each boot retains attempt.json, uart.bin
and result.json in its boot directory. Advance only after replaying
the previous capture, confirming shell and engine retirement, halt
and QEMU stop, and matching the ISO, emulator, disk identity, guards
and full stopped disk digest. The final disk is disposable.

### Rescue console lifecycle

For [#474](https://github.com/gonz0w/Aether/issues/474), use the same reviewed
rescue ISO. Run the session and terminal host controls in
`sys-init/tests/test_development_sessions.py` and
`sys-init/tests/test_development_terminal.py`. Use one fresh private session.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/lifecycle" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-lifecycle \
  --fixture "$sources/testpool_zstd.tar.gz"
```

The runner waits for a complete `WAIT` line before sending Ctrl-C during
a shell read. Require status 130, the original PID and saved variable,
and no output from the interrupted command tail. Ctrl-D at the next empty
prompt must end the shell successfully. Check the Owner's `mode_cleanup=0`
after restoring the guest TTY snapshot, both reclaims, halt and confirmed
QEMU stop. The automated transport does not change host terminal settings.

Stop on any failure. Only after a passing result and confirmed cleanup,
repeat with a new directory such as `$image/lifecycle-cold` and a new disk.
Compare the two receipts for equal ISO, QEMU and initial fixture hashes,
distinct disk identities and fresh shell state on both boots. Each boot
retains the 360 second limit. EOF shuts down this image. Cold restart
does not establish live respawn, disconnect handling or storage independence.

## Diskless rescue

For [#476](https://github.com/gonz0w/Aether/issues/476), follow the same
offline build prerequisites. Use a fresh destination. The development
envelope still carries the validated engine and package inputs. At boot
the kernel skips block initialization and the Owner starts only the
rescue shell. The shell has a console, clock and a synthetic working
directory of `/`. File access is denied. There is no data disk or network.

```sh
image="$PWD/userland/build/diskless"
python3 -B sys-init/scripts/build-development.py "$image" --rescue-diskless \
  --base "$work" --tools-lock "$tools_lock" --sources "$sources"
python3 -B sys-init/tests/test_diskless_rescue.py
python3 -B -m unittest discover -s tests -p test_native_rescue_diskless.py
```

Repeat the rescue host Runtime checks with `--rescue-diskless` and with
no rescue option in distinct directories. Review the paired image, stack,
limits and no-disk command before one run in a fresh session.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-diskless
```

Require the diskless marker, interactive sh, exact results for printf,
test, `[`, true, false, echo and pwd, negative existence probes for
/home and /pkg, exit 0, one shell reclaimed, clean halt and confirmed
host stop. The final block pass line is a shared harness marker.
Keep the attempt, serial capture and result. On failure stop and inspect
the session. Preserve firmware variables if shutdown is uncertain.
This smoke covers builtins only. It does not qualify external tools,
mounted storage, interactive recovery or lifecycle tests on this profile.

## Complete diskless rescue image

[#501](https://github.com/gonz0w/Aether/issues/501) combines the
[#498](https://github.com/gonz0w/Aether/issues/498) command set with
the [restricted Toybox executable](#restricted-diskless-commands).
Zsh running as sh provides the 32nd name. Start with the offline prerequisites above and the
[immutable rescue set links](../../userland/experiments/package-hash-fit/README.md#immutable-rescue-set-links).
Keep WORK set to those link outputs. QUALIFIED_TR is the pinned #490
executable. Set QUALIFIED_TOYBOX to the restricted grep-cut.stripped.elf
from the rescue-tools link with SHA-256
`515048ae6fb60edf47d2b6f45144a6cc1f805d47794148ded2078be22a7d75cd`.
Use a fresh private directory under userland/build.

~~~sh
umask 077
set_dir="$PWD/userland/build/rescue-set"
mkdir "$set_dir"
export AETHER_RESCUE_SET_ARCHIVE="$set_dir/archive.bin"
python3 -B sys-init/scripts/rescue_set.py "$WORK" "$QUALIFIED_TR" "$QUALIFIED_TOYBOX" "$AETHER_RESCUE_SET_ARCHIVE"
python3 -B sys-init/tests/test_rescue_set.py
python3 -B -m unittest discover -s tests -p test_native_rescue_set.py -v
python3 -B sys-init/scripts/build-development.py "$set_dir/image" \
  --rescue-set "$AETHER_RESCUE_SET_ARCHIVE" --base "$work" \
  --tools-lock "$tools_lock" --sources "$sources"
~~~

Require the actual archive test to run without skips, followed by a
prepared `development-rescue-set` receipt. The 3,396,784-byte archive
has SHA-256 `f6daf7ac6bb5f380b42895988b3f5989f16dee192b499744da7f132b0adada19`.
Each row below is a little-endian 32-bit length followed by exactly
one stripped ELF in this order. The digest covers the complete stream
including lengths. The kernel checks the archive and the 1,024-byte
Owner descriptor. The descriptor contains `AERSET01`, the binary archive
digest and 984 zero bytes. The Owner also checks the descriptor against
its own compiled digest.

| Fixed shell command | ELF bytes | Load pages |
| --- | ---: | ---: |
| `/bin/awk '{print $1}'` | 275848 | 108 |
| `/bin/chmod 600 /missing` | 152144 | 59 |
| `/bin/cmp /missing /absent` | 109088 | 64 |
| `/bin/cp /missing /absent` | 195240 | 70 |
| `/bin/find /missing -print` | 436704 | 129 |
| `/bin/grep -F Aether` | 299920 | 112 |
| `/bin/ls /missing` | 253632 | 85 |
| `/bin/mv /missing /absent` | 199704 | 71 |
| `/bin/rm /missing` | 154824 | 60 |
| `/bin/sed s/old/new/g` | 283632 | 91 |
| `/bin/sha256sum` | 150248 | 58 |
| `/bin/sort --parallel=1 -S 64K` | 243552 | 82 |
| `/bin/stty -a` | 157480 | 60 |
| `/bin/tail -n 2` | 168864 | 63 |
| `/bin/tr -d '[:space:]'` | 135832 | 55 |
| Shared restricted Toybox | 180008 | 68 |

Only one direct child of the rescue shell can execute. The shell and
Owner check the exact path and argument vector. The kernel selects by
bare name and exact arguments, with no environment. The existing
address and length fields must be 0x9c0000 and 1. They select this
operation only. The kernel reads no executable bytes from that address
and maps no tool cache. Only the chosen ELF enters the child. The load
counts include stack pages and exclude runtime allocations.

File probes use absent paths. There is no data disk or persistent
namespace. The stty selection only requests a report. No additional
terminal control, helper process, arbitrary awk or sed program, or
network access is granted. The earlier Toybox and standalone tr profiles remain
separate. The #493 guest evidence applies only to standalone tr.

### Check all 32 rescue names

Use the freshly built image and a new private session directory name
under userland/build. Verify the prepared ISO SHA-256
`67e335589d64e94ab251503d2d2b98ddb7377294d8f7fd634b7df03355ce633f` and review the runner
before one offline session. No fixture, NIC or data disk. Use fresh
firmware variables. Stop on failure and preserve the attempt, UART
and result. Limits are 60 seconds to prompt, 330 for the session,
9 to stop and 360 total.

~~~sh
python3 -B sys-init/tests/test_diskless_rescue.py
python3 -B sys-init/tests/test_development_terminal.py
python3 -B sys-init/scripts/run-development.py "$set_dir/image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-complete
~~~

Verify interactive sh, then run the 15 GNU and mawk cases below,
followed by the 16 Toybox applets. Require explicit /bin paths even
for builtin names. true, printf, echo, [, pwd, basename and dirname
must succeed. false and the negative test return 1. cat, head, wc,
mkdir and rmdir report permission denied. ln reports Function not
implemented and mktemp fails quietly. Each Toybox invocation admits
68 pages. Only the exact forms in TOYBOX_STEPS are enabled.

Require 31 consecutive child generations and matching kernel and shell
statuses, seven retirement phases each including sh, 32 reclaims, clean
halt and confirmed emulator stop. This covers fixed invocations without
persistent storage. No generic Toybox dispatcher is exposed.

## Immutable GNU and mawk rescue set

The following evidence and --check rescue-set apply to the earlier
15-command ISO only. Its archive SHA-256 was
`14c5faae490287372764acdaf81c183d85e8b1e28d0aba8f9baac8cbc69807a9`.

### Check the immutable rescue set

For [#498](https://github.com/gonz0w/Aether/issues/498), review the runner
and prepared ISO with SHA-256
`18696b54535aa64ff05e3891fb997348e969574c7aadb72e8b0533764ae68ddd`.
Use a new private session under userland/build with fresh firmware
variables, no data disk and no NIC. Allow one boot, 60 seconds to
prompt, 330 for the session, 9 to stop and 360 total. Preserve the
attempt, UART and result on failure and stop without retry.

~~~sh
python3 -B sys-init/tests/test_diskless_rescue.py
python3 -B sys-init/tests/test_development_terminal.py
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-set
~~~

Require diagnostic evidence naming the unavailable path and status 1
for chmod, cp, find, mv and rm or 2 for cmp and ls. Check stty separately
for denied terminal access. Require exactly one denial for ‘/missing’
from find, with no error restoring the working directory. Require
permission denied for ls and stty. A startup error is insufficient evidence
of a missing path. After each stream exec send short canonical records
and Ctrl-D together. Check echoes and the exact transformation, digest,
last two lines, match, sorted duplicates or first field with status 0.
Require the listed load pages, matching terminal and shell statuses,
seven cleanup phases per process, 16 reclaims, clean halt and confirmed
emulator stop. This does not qualify operations on real files.

## Standalone GNU tr rescue module

[#490](https://github.com/gonz0w/Aether/issues/490) selects a diskless
development image with one external command. First follow the
[GNU tr link recipe](../../userland/experiments/package-hash-fit/README.md#fixed-gnu-tr-rescue-module).
Use the offline prerequisites above. Set WORK to the private link output.

```sh
export AETHER_RESCUE_TR_ELF="$WORK/tr.stripped.elf"
python3 -B sys-init/tests/test_rescue_tr.py
python3 -B -m unittest discover -s tests -p test_native_rescue_tr.py -v
image="$PWD/userland/build/rescue-tr"
python3 -B sys-init/scripts/build-development.py "$image" \
  --rescue-tr "$AETHER_RESCUE_TR_ELF" --base "$work" \
  --tools-lock "$tools_lock" --sources "$sources"
```

Require the actual-target test to run without skips. The prepared role
must be `development-rescue-tr`. The reference contains `AERTR001`, a
little-endian 32-bit ELF length, 52 zero bytes and exactly the pinned
135832-byte executable. The kernel checks the ELF identity. The Owner
checks the full reference digest before staging one copy at 0x9c0000.
Neither ordinary package rows nor the Toybox executable enter this profile.
The envelope still carries the inactive filesystem engine. No data disk,
engine startup, network or installation is required.

Only `/bin/tr -d '[:space:]'` is admitted. The shell passes bare `tr`
and no environment to one direct child. The kernel compares the staged
bytes and argument vector before replacement. The helper uses musl exit
so GNU close_stdout can flush before the wrapped process cleanup.
Host checks cover selection and repeated replacement with simulated
hardware.

### Check GNU tr on the rescue console

For [#493](https://github.com/gonz0w/Aether/issues/493), review the runner,
the exact prepared image and its receipt before one offline boot. Use
a fresh session under userland/build and the pinned QEMU. The limits
are 60 seconds to first prompt, 330 for the session, 9 for stop and
360 total. No network, fixture or data disk. Stop on failure and retain
the attempt, UART and result for review.

~~~sh
python3 -B sys-init/tests/test_diskless_rescue.py
python3 -B sys-init/tests/test_development_terminal.py
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-tr
~~~

After the sh identity check and the single 55-page child admission, wait
for the exec marker before sending two records. The first contains A,
space, b, tab, C. The second contains space, 7, space, z. Wait for both
echoes with CRLF, then send Ctrl-D on the empty line. Require exactly
`AbC7z` without a final newline immediately before the child terminal
record. This checks visible buffering at the serial boundary. Require
zero child status, all seven cleanup phases before the shell reports
`TR 0`, another prompt, shell exit zero, two reclaims, clean halt and
confirmed emulator stop. This check covers only this invocation.

## Restricted diskless commands

For [#479](https://github.com/gonz0w/Aether/issues/479), use the offline
prerequisites above and a fresh private output. The tools profile replaces
the grep/cut cache row with one [restricted Toybox executable](../../userland/experiments/package-hash-fit/README.md#restricted-rescue-tools).
Bytecount and standalone wc remain inert compatibility inputs. The new
row carries the notices and selection for boot only. It cannot be installed.

```sh
image="$PWD/userland/build/rescue-tools"
python3 -B sys-init/scripts/build-development.py "$image" --rescue-tools \
  --base "$work" --tools-lock "$tools_lock" --sources "$sources"
python3 -B sys-init/tests/test_diskless_rescue.py
python3 -B sys-init/tests/test_engine_loss_image.py
python3 -B -m unittest discover -s tests -p test_native_rescue_diskless.py
```

Use the rescue Runtime checks with `--rescue-tools` as well as the previous
profiles. Review the actual shell and tool hashes, command table, kernel,
Owner stack and cache fit. The image builder rejects a different linked
shell or tool. Investigate drift before changing an identity. After review
run one fresh session with no fixture.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/session" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-tools
```

Use explicit `/bin/NAME` paths. PATH remains /nonexistent. The allowlist
contains `[`, basename, cat, dirname, echo, false, head, ln, mkdir, mktemp,
printf, pwd, rmdir, test, true and wc. These paths select a static image
without opening files. Only one direct child may run at a time. The shell
passes a bare command name and no environment. The Owner checks the path,
arguments and streams. The kernel compares the staged executable with its
read-only reference before replacing the copied shell. File operations
still fail closed except for the synthetic working directory.

Require four slot 2 executions with true, false, printf and echo results,
then a fifth copy refused at /bin/toybox with status 126 and no image
replacement. Require all six processes reclaimed, clean halt and confirmed
host stop. Retain the attempt, UART and result. Stop on failure without a
retry.

For the other 12 applets, review the same tools image and the separate
workload before one fresh boot. Use a new session directory, no fixture
and the same time, cleanup and evidence limits.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/applets" \
  --qemu "$(command -v qemu-system-x86_64)" --check rescue-applets
```

Expect a successful string comparison with `[`, root from pwd and the
components b and /a from basename and dirname on /a/b. Expect status 1
for the remaining eight. The existence test is false. Reading /missing
with cat, head or wc and changing it with mkdir or rmdir must report
permission denied. Hard linking to /new must report an unimplemented
operation. Quiet mktemp must return no name. Require 12 separate 68-page
executions with exact child output and matching kernel and shell statuses,
13 reclaims including the shell, clean halt and confirmed host stop.
Stop on any mismatch without retry. Neither check establishes successful
file operations, pipelines or child signal handling.

## Configure the serial services

To choose the boot policy, copy the [serial plan](../examples/serial-boot.json)
and edit `filesystem.replacements_after_exit` before building. Keep the plan
as UTF-8 JSON, at most 4096 bytes. Use the offline inputs from [Build](#build).
The choice is fixed when the ISO is built.

| Value | Use | After Zsh exits |
| --- | --- | --- |
| `0` | Interactive shell | Export the pool, reclaim the filesystem and halt. |
| `2` | Scripted replacement check only | Reopen the same pool twice after confirmed retirement. Refuse a third replacement, export and halt. |

For an interactive shell, set the value to `0`, build as below and continue
with [First boot](#first-boot) using this `image`. The sample ships with
`2` for the supervised check. It never restarts Zsh.

```sh
tools_lock="${tools_lock:-$work/tools.json}"
plan="$PWD/userland/build/serial-boot.json"
cp -i sys-init/examples/serial-boot.json "$plan"
# Choose 0 or 2 in the copy before building.
image="$PWD/userland/build/serial-services"
python3 -B sys-init/scripts/build-development.py "$image" \
  --services "$plan" --base "$work" --tools-lock "$tools_lock" --sources "$sources"
```

The filesystem must use the private pool. The serial Zsh dependency
`filesystem.ready` requires the current engine's ready indication and both
authenticated namespace greetings. Sys-init checks the engine again before
starting Zsh. The fixed terminal and process services run inside sys-init.
The plan cannot choose a device, grant permissions, supply shell commands
or select another package. Unknown fields and duplicate keys are errors.

The SHA-256 pins select the expected filesystem and Zsh ELF bytes. If a pin
fails, check the source archives and tool lock against the reviewed build.
Review intentional binary changes before updating the plan.

The configured builder records the plan and actual image member hashes,
including the sys-init Owner and boot data, in `iso/serial-boot.json`.
The launcher checks this lock and the envelope against `iso/image.json`.
Keep these files together. Trust the build directory as a unit. These
local hashes do not authenticate a replacement directory.

After changing the base filesystem or Zsh, check the shipped example
against the build before handing it to another operator. This works on
either the ordinary base image or the supervised build above. It reads
the actual executables and leaves the plan untouched.

```sh
python3 -B - "$image/inputs" <<'PY'
import hashlib
from pathlib import Path
import sys
sys.path.insert(0, 'sys-init/scripts')
import serial_boot
plan = serial_boot.read_plan(Path('sys-init/examples/serial-boot.json'))
members = {name: hashlib.sha256((Path(sys.argv[1]) / name).read_bytes()).hexdigest()
           for name in ('filesystem.elf', 'zsh.elf')}
if serial_boot.validate(plan, members) != 2:
    raise SystemExit('The example must select two replacements')
PY
```

For the sample value `2`, use a fresh session for each check. Run the
following only after reviewing the image and disposable inputs. Check the
first result and confirmed host stop before starting the blank disk case.
Stop on an unexpected result.

```sh
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/restart" \
  --qemu "$qemu" --check engine-restart --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/blank" \
  --qemu "$qemu" --check failure
```

On the first run, expect the native startup and ready messages, one shell
session, terminal restoration and final filesystem export. See
[Bounded filesystem replacement](#bounded-filesystem-replacement) for the
two refusals. On the blank disk, filesystem startup fails and Zsh stays
blocked. A successful refusal check confirms reclaim and unchanged media.
Export remains unknown. The expected supervisor panic is confined to the
failure check. Neither scripted case publishes reusable media.

Read `boot-1/result.json` in each session for the captured outcome. If
capture or cleanup is incomplete, preserve the session, verify host stop
and investigate the failed step. Never reuse a disk with unknown export.
Editing the source plan after building does not reconfigure the ISO.

## Compiler and foreground tools on one image

Use both flags to select the private `development-cc-terminal` image.
The compiler's four package frames include bytecount, wc, TinyCC with
the runner, and Make. The combined profile excludes grep, cut, optional
source archives, external package disks and service restart plans. The
[development source restrictions](R1-SOURCE-REVIEW.md) still apply.
For the separately reviewed musl and wc inputs, follow the
[combined candidate instructions](R1-SOURCE-REVIEW.md#combined-candidate-inputs)
from the SDK build onward. Never reuse a development disk across images.

Build from the [offline prerequisites](#build) in a fresh directory.

```sh
image="$PWD/userland/build/combined"
python3 -B sys-init/scripts/build-development.py "$image" \
  --with-cc --with-terminal --base "$work" \
  --tools-lock "$work/tools.json" --sources "$sources"
```

For host checks, use the compiler's `development-cc --runtime-host-tests`
command with `--with-terminal`. Check the image and Owner reports for
`development-cc-terminal`. The artifact lock carries that mode under
`development-cc`. The envelope remains AENFS018. Check the exact ISO,
reference, Owner, stack and kernel flags before proposing a boot.

After separate review and execution approval, pass **both flags** to
`run-development.py` on every launch. For a fresh manual session use

```sh
session="$image/session"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --with-terminal --qemu "$qemu" \
  --fixture "$sources/testpool_zstd.tar.gz"
```

Use `pkg import` and `pkg import wc` once to enable the two
[foreground tools](#foreground-command-input-and-disconnect).
Only direct invocations of those tools can read the terminal, join
a pipeline or receive group Ctrl-C. Make still runs one recipe at a
time. Use explicit inputs or file redirection for compiler and program
work. See [local installation](#install-a-local-program) and
[removal](#remove-a-local-program). The framed console keeps its
330-second session and 360-second total limits, including manual use.

Exit with `exit 0`. For a cold session, omit `--fixture` and keep
the same image and session path. The launcher matches the latest boot
result to the confirmed export, ISO, disk identity and stopped disk
digest. A disconnect, newer incomplete attempt or uncertain host stop
blocks reuse. Preserve failed sessions for diagnosis.

For the scripted check, start separately with a new disposable pool.
Follow the [local package sequence](#offline-local-package-check) and
its stopped readbacks with both flags on each development launch.
After `local-absent`, use `--check pipeline` on that same session.
This last stage imports bytecount and wc. Use separate fresh sessions
for `--check terminal` and `--check hangup` since the former imports
bytecount too and the latter ends the session without a reusable export.
Stop on the first unexpected result.

### Preserve a pool after a failed start or import

Stop using the session if startup fails, a disk digest changes or an
import ends without a complete success line. Do not run another import
to find out what happened. Keep the original disk and the attempt
directory together until the outcome is known. Never replace the disk
with a blank fixture, edit a receipt or move a prior export back into
place.

1. Confirm that QEMU stopped and its process group is gone. If either
   fact is uncertain, leave the media alone. An unanswered request may
   have reached storage.
2. Check the latest `boot-N/result.json` and `boot-N/uart.bin` for a
   scripted run. Missing evidence means the outcome is unknown. A
   startup refusal with no shell and complete cleanup still gives you
   no usable export. Matching before and after hashes only show that
   this attempt left the disk unchanged.
3. For Make, a partial progress line means publication is unconfirmed.
   Closing the import early can leave `make-candidate` private. A later
   import cannot replace it. `pkg recover` only finishes removal of a
   local program. It cannot clear an interrupted Make import.
4. Preserve any newer user work. An earlier verified export can only
   account for the files it contains. If the affected disk may hold
   newer work, keep it isolated for separate recovery. Never roll user
   data back to make a package check pass.

### Recover from an isolated checkpoint

This procedure is for the [frozen combined image](R1-CANDIDATE.md#frozen-outputs)
on private disposable QEMU media. It keeps a verified clean export while
testing installations on separate working copies. Recovery starts a new
copy from that export. It cannot salvage a damaged pool without a good
checkpoint or preserve edits made only on a discarded copy.

Obtain separate execution approval and review the build and scripts first.
Use absolute paths. Set `image` to the combined build directory, `qemu`
to the pinned executable, `fixture` to the pinned pool archive and `work`
to a new private directory. Run one command at a time. Stop on any
unexpected result. Confirm complete capture, host stop, absent process
group and the indicated result in each `boot-N/result.json` before
continuing. Never reuse a failed session or change a receipt.

```sh
run_check() {
    python3 -B sys-init/scripts/run-development.py "$image/iso" "$@" \
      --with-cc --with-terminal --qemu "$qemu"
}
run_check "$work/seed" --check recovery-seed --fixture "$fixture"
```

Confirm the native reader succeeded and Make is absent. Verify the
stopped disk SHA-256 against `after`, compare `export.json` with the
first boot result and retain its digest separately. Keep that original
digest for all three copies. Do not refresh it after a change.

```sh
cmp "$work/seed/boot-1/result.json" "$work/seed/export.json"
shasum -a 256 "$work/seed/native-namespace.raw" "$work/seed/export.json"
```

Set `pin` to the retained **export.json** SHA-256. Each new session
takes a lock on the seed and checks its identity, latest clean export,
image and whole disk. Keep the seed and all sessions in the same private
parent. The launcher refuses existing destinations.

```sh
run_check "$work/damaged" --check recovery-damage --checkpoint "$work/seed" "$pin"
```

Expect the same startup refusal and cleanup as the
[blank test](#check-refusal-on-blank-storage) with a populated disk
missing only the four label configurations. Require unchanged damaged
bytes and no export. Leave the failed copy isolated.

```sh
run_check "$work/cut" --check recovery-cut --checkpoint "$work/seed" "$pin"
```

Zsh closes the import after the first two progress bytes. Require
`CUT 0 i`, refused Make verification and `READ 0`. This is a controlled
interruption before publication, followed by clean shutdown. No reusable
export is issued for the interrupted copy. Leave it untouched.

```sh
run_check "$work/restored" --check recovery-install --checkpoint "$work/seed" "$pin"
```

Only this scripted Make import has a 450-second workload budget and a
480-second overall ceiling. The other checks keep 330 and 360 seconds.
The transport reserves the last nine workload seconds for stopping.
If it reaches the deadline, keep the copy isolated even if disk writes
continued until the stop. No cold verification or automatic retry follows.

Require successful installation, verification and file readback on this
new copy. Confirm the clean export and check the disk digest before
reopening that session.

```sh
run_check "$work/restored" --check recovery-cold
```

Require the second boot to verify Make, run GNU Make 4.4.1 and return
`READ 0` again. Check the seed digest and identity remain unchanged.
The reader is a separate program compiled on Aether. It shares the
guest filesystem service and does not independently parse raw ZFS blocks.
These checks give no assurance about sudden power loss or in-place repair.

### Check recovery evidence without booting

Run `python3 -B sys-init/tests/test_development_recovery.py` and
`python3 -B sys-init/tests/test_recovery_workload.py` from the repository root. These host controls need a C compiler. They create
temporary test files and never attach a disk.

The [label check](../scripts/run-development.py) reads a stopped export
and computes the expected whole-disk SHA-256 for loss of all four pool
configurations. It requires the original export digest, both guards and
the original pool name in each configuration. Each label is 256 KiB.
Only bytes 16384 through 131071 inclusive in each label are projected as
zero. Compare the result with the independently measured digest of the
fault fixture. A mismatch means stop. A match says nothing about whether
a guest can reopen the pool.

The [separate file reader](../tests/recovery-files.c) expects `notes` to
contain `keep my notes` and one newline, and `draft` to contain
`chapter two` without a newline. It reads through EOF, checks for
I/O errors and requires a successful close. Status 41 identifies a
failure on `notes` and 42 a failure on `draft`. Only zero confirms both
files. This check covers those two files, independent of package status.
It cannot establish the contents of other files or recover newer edits.

### Check the file and local package limits

Use a fresh disposable pool on the [frozen combined image](R1-CANDIDATE.md#frozen-outputs).
These checks exercise the 64 KiB home file limit and eight local package
slots. They do not fill the underlying OpenZFS pool.

Run `python3 -B sys-init/tests/test_recovery_workload.py` for host
controls. Obtain separate review and guest approval before booting.
Use absolute paths for the combined build directory `image`, the new
session `pool`, the pinned archive `fixture` and the emulator `qemu`.

```sh
capacity_check() {
    python3 -B sys-init/scripts/run-development.py "$image/iso" "$pool" \
      --with-cc --with-terminal --qemu "$qemu" --check "$@"
}
capacity_check capacity-seed --fixture "$fixture"
```

Check each result before issuing the next command. Require a clean
export, a stopped emulator, matching disk identity and digest, and
`READ 0`. On any unexpected result, stop and preserve the evidence.
The [program](../tests/capacity-files.c) compiled on Aether writes
sixteen distinct 4 KiB blocks and flushes them. It requires a stream
error on the extra byte. The read pass checks every byte through EOF
and checks a separate note. Only the fill command requests file creation.

| Next command | Required outcome |
| --- | --- |
| `capacity_check capacity-half` | Install slots 1 through 4. Move the home executable to the next name after each snapshot. Run the fourth installed copy. |
| `capacity_check capacity-full` | Install slots 5 through 8. The ninth install reports no space. The list still contains exactly the original eight programs. |
| `capacity_check capacity-free` | Reopen with all eight present. Confirm slot 9 is absent, remove slot 1, then install the unchanged ninth candidate and run it. |
| `capacity_check capacity-cold` | Reopen with exactly slots 2 through 9. Verify removal of slot 1 and run the verified ninth program again. |

All stages use the normal 330-second workload and 360-second total
limits. The longer Make import allowance does not apply.

On 2026-12-29 UTC, [#410](https://github.com/gonz0w/Aether/issues/410)
passed one offline sequence on the frozen combined ISO
`4d2ac5073fa4b0623e5e21246e2efa386bd644e39b5a7a2104d03071ee6418da`.
QEMU 11.1.1 reopened the same disposable disk across five boots.
The file reached 65,536 bytes and the extra byte failed. Every boot
verified the file and note through EOF. The local package counts were
0, 4, 8, 8 and 8. The ninth install failed with no space left and the
original eight survived a cold boot. Removing slot 1 let the same
candidate install as slot 9. It ran before and after the final reboot.
Each boot halted and exported cleanly. The final export receipt had SHA-256
`f64e59b3055279b80cdf9ed30a487ee5ba46659485f1bcf413dfa405fe702a76`.

### Check refusal on blank storage

Use this check only after separate review and approval. Set `$image` to
the combined build directory and `$blank` to a new session path in a
private directory. Use absolute paths. Omit `--fixture`. The launcher
creates a disposable blank disk with guards at both ends. It refuses an
existing session directory.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$blank" \
  --with-cc --with-terminal --check failure --qemu "$qemu"
```

The check succeeds only if storage startup fails before Zsh starts. Expect
the filesystem engine to exit with status 5, all seven cleanup phases,
a readiness failure and the supervisor panic. This panic is expected only
in the scripted storage refusal checks. The combined profile uses the kernel cleanup records to
confirm reclaim. The base profile's separate `FS RECLAIMED` marker does
not apply here.

Inspect `$blank/boot-1/result.json`. Require complete capture and host
stop, no shell admission, no operator input, matching before and after
disk hashes and no `export.json`. The filesystem export remains unverified.
Never resume this session. For a normal boot, use a separate new session
and the reviewed pool fixture. Preserve any unexpected outcome and stop.
This check covers missing pool data. It does not repair damaged storage.

## Foreground command input and disconnect

For one private serial session, build the opt-in terminal image using
[the offline prerequisites](#build). Use the supplied launcher with this
image. It encodes operator input before forwarding it to the guest.

```sh
image="$PWD/userland/build/foreground"
python3 -B sys-init/scripts/build-development.py "$image" --with-terminal \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/session" \
  --with-terminal --qemu "$(command -v qemu-system-x86_64)" \
  --fixture "$sources/testpool_zstd.tar.gz"
```

At the Zsh prompt, run `pkg import`, then `/pkg/bytecount --decimal`.
Type `abc`, press Enter, then press Ctrl-D on the empty line. Expect
`4` including the newline. Start bytecount again and press Ctrl-C.
At the next prompt, `print $?` should report `130`. Run `exit 0` to
export the pool and halt. This mode uses a fresh disposable disk every
time. It does not publish a disk for a later session.

Bytecount, wc, grep and cut can read the terminal after import. Existing
file redirection still selects the file. The Rust owner hands the terminal
to the foreground reader. With two concurrent tools it checks that their
pipe ends match, then checks both generations before signalling them. Only Zsh changes modes. The kernel records a real signal
termination and the shell receives the wait result after cleanup. Zsh
continues to use `+m`. There are no background jobs, stop/continue, or
general process-group controls in this profile.

To try a pipeline, import both tools and use an ordinary home file.

```sh
pkg import
pkg import wc
print -r -- alpha beta > a
/pkg/bytecount --decimal < a | /pkg/wc -l > b
cat b
v=$(/pkg/bytecount --decimal < a)
print "$v"
```

Expect one line in the count output (`1`) and an input length of `11`.
Start `/pkg/bytecount --decimal | /pkg/wc -l` and press Ctrl-C once
both stages are ready. Check `print $?` for `130`. The pipeline and
substitution examples use separate commands. Nested forks and a third
concurrent child are refused. For the combined offline check, use
`--check pipeline` with a fresh path. It also checks a rejected second
stage and continued use of the original file and variable.

The launcher sends FF FF for a literal byte FF and FF 00 on host input
loss or SIGHUP. Ctrl-D stays input. Hangup ends the session, discards
pending input and prevents reconnection. Sys-init stops the admitted
processes, reclaims their resources and restores terminal state before
export. Check `boot-1/result.json` for confirmed shutdown. Preserve
incomplete sessions for diagnosis and never resume unconfirmed media.
The guest buffers up to 128 decoded bytes. An ordinary byte beyond that
bound during a foreground command fails the session with overflow.

For the reviewed offline checks, add `--check terminal` to the launcher
command using a fresh session path. After confirming the outcome and host
stop, use another fresh path and `--check hangup` for disconnect at the
prompt. Each run allows 330 seconds plus bounded cleanup. Stop at the
first unexpected result. The scripted hangup exercises the framed guest
path. Host terminal loss is checked separately in the launcher tests.

## First boot

Run from a foreground terminal with the pinned QEMU on PATH.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)" --fixture "$sources/testpool_zstd.tar.gz"
```

Wait for `AETHER-ZSH> `. Backspace edits the line and Ctrl-C cancels it.
Try the following in the guest. Use `exit 0` to request a clean shutdown.

```zsh
print -rn -- hello > draft
print -rn -- '!' >> draft
cat draft
print -rn -- abcdef > draft
mv draft saved
print temporary > spare
rm spare
pkg import
pkg import wc
pkg list
pkg verify
pkg verify wc
/pkg/bytecount --decimal < /home/saved
print one > lines
print two >> lines
print -rn -- tail >> lines
/pkg/wc -l < /home/lines
exit 0
```

Wait for the export, Owner cleanup, kernel halt and launcher return. Start
the same disk again without the fixture.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)"
```

`cat saved` should print `abcdef`. Run `pkg list`, `pkg verify` and `pkg verify wc`.
Repeat both commands with the same input files. Expect `6` bytes and `2`
newlines. The unterminated tail contributes no newline. The launcher checks the ISO digest,
disk identity and stopped media hash against the previous clean export.
A timeout, interruption or uncertain shutdown blocks automatic reuse. Retain
the failure receipt and start a different disposable session.

## In-place home file truncation

Use the unconfigured base development image and a fresh disposable session.
The writer checks a shorter overwrite, an empty file, append, refusal while
a reader holds the same file and a subsequent successful write. Run the
second command only after a passing writer, confirmed shutdown and export.
The cold check requires the same ISO, disk identity and exported disk hash.
Stop on any unexpected result and preserve the receipts.

```sh
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/truncation" \
  --qemu "$qemu" --check truncate --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/truncation" \
  --qemu "$qemu" --check truncate-cold
```

## List source files

With `wc` installed, try this at the Zsh prompt in a fresh home with no
other C files. Create the files in reverse order to see how Zsh sorts
the matches.

```sh
print "int z;" > z.c
print "int a;" > a.c
print -rl -- *.c > sources
cat sources
/pkg/wc -l < /home/sources
```

Expect `a.c` and `z.c` on separate lines, then `2`. After a clean export
and restart, run `print -r -- *.c` to discover the names again and repeat
the last two commands to check the saved list. Regenerate it after changes.
This counts lines, so use filenames without embedded newlines.

Directory reads cover up to 16 entries per directory. A larger
listing fails as a whole. Zsh can still open eligible files by name.
Neither the package directory nor the system root is browsable.

## Install grep and cut on the next boot

After the first clean export, use the same ISO and session without
`--fixture`. Each boot permits 80 mutation attempts. Installing all three
packages would need at least 90. Run the new import early in a fresh
session. It checks for 51 remaining attempts before creating a candidate.

```sh
pkg import toybox-dev
pkg list
pkg verify toybox-dev
printf 'aaa\t1\tusr/bin/grep\nbbb\t2\ta b\n' > rows
/pkg/cut -f3 < /home/rows
print -r -- 'S["GENERATE_STDIO_H_FALSE"]=""' > conf
/pkg/grep 'GENERATE_STDIO_H_FALSE"]=""' < /home/conf
exit 0
```

Expect two paths, `usr/bin/grep` and `a b`, then the matching header
row. On the next clean boot verify all three and repeat the commands
without importing. These two exact argument forms use redirected readable
home files. Other patterns, flags, operands, aliases and a general Toybox
dispatcher are unavailable. This does not run Make or the build-root
manifest consumer. The read correction is scoped to this package.
The vanilla fit remains available for comparison.

## Boundaries

- One q35 TCG CPU, 256 MiB guest RAM, 64 MiB native pool, serial console,
  no network. The launcher normally allows 330 seconds on the host clock,
  with a 60-second first prompt deadline and 360 seconds total. Only manual
  `--with-cc` allows 900 seconds and 930 seconds total. The first prompt
  limit and nine-second stop reserve still apply.
  Use a dedicated foreground terminal. Exit well before the deadline. Each new boot creates fresh process identities.
- Use flat names of 1–64 bytes in `/home`. Files hold up to 4 KiB each
  (64 KiB and one level of project directories on the compiler image).
  `cat` is a Zsh helper for text. Rename requires a free destination and a
  closed source. Overwrite of a nonempty file requires closed aliases.
  The service truncates the held file in place, preserving its name and
  identity. Later writes can still fail and leave empty or partial contents.
- The [engine limits](../../userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md)
  include 80 mutations (96 with Make), 8192 filesystem requests and 20 observed objects.
  The compiler image allows 192 mutations, 16384 requests and 40 observed objects.
  Cleanup and startup consume some of these budgets. Closing files releases
  handles. Deletion frees provenance slots. Generation and mutation counters
  never rewind in a live session. The shell normally admits one foreground
  child at a time. The opt-in terminal profile admits two direct children
  for a pipeline. The eight reusable child slots have 48 generations each (96 on
  the compiler image) and the seven
  synchronization pipes have 64 generations each. The session also ends
  at 4 million scan and transfer credits or 64 KiB of UART output. Other
  deadlines and limits may stop it sooner. Kernel lifecycle messages appear
  between external command output and the next prompt.
- Alongside the two commands above, use `/pkg/bytecount --decimal` and `/pkg/wc -l`.
  Use home input redirection. Outside the opt-in terminal profile, wc
  requires a readable home file on stdin. Other wc flags and filename
  operands are denied. Only the [foreground console](#foreground-command-input-and-disconnect)
  supports two-stage pipelines. Only the compiler image supports
  [removing local installations](#remove-a-local-program). Embedded
  packages cannot be removed. Background job control, service activation,
  fetching and general storage recovery remain unsupported.
- The image attaches three ordered local bundles in one read-only reference
  to the Owner. The development limits are 48 KiB for bytecount, 100 KiB
  for wc, 196 KiB for toybox-dev and 344 KiB together. The development
  envelope AENFS014 keeps the bytecount and wc records first, then
  AEDEVGC1 with one stripped ELF and both license texts. One reusable
  execution buffer of at most 176 KiB serves all four commands. Each
  install is independent. Omitted names on import and verify select bytecount.
  Listing without a name checks all installed packages. The build
  packs the native directory records, modes, ELF and notice with no dependencies.
  The Owner pins the complete distribution independently of the mutable disk.
  A private candidate contains the ELF followed by its notice and records.
  For wc and toybox-dev, the shell reads one status line from its private import descriptor.
  Each partial read stages up to five 4 KiB writes under the existing request
  deadline. Closing early leaves an unpublished candidate. The complete
  success line requires verified publication and installed readback.
  A single non-replacing rename publishes those bytes together. The development
  installation has its own layout and cannot be exchanged with the earlier
  multi-boot package script fixtures. A leftover candidate blocks reinstall.
  Listing, verification and execution each require an exact disk reread. Only
  the verified installed ELF prefix enters the runner. Package code receives
  inherited descriptors and no filesystem root, terminal control or device grant.

## Focused checks

Use fresh private directories under `userland/build`. The first, install and
cold boots use exactly the same ISO and disk. Continue only after each
previous boot succeeds and the emulator stops. The failure check uses a separate blank disk and expects startup
to stop before the shell, with the disk unchanged.

```sh
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --work "$image/controls" --toolchain "$work/tools.json"
python3 -B pkg-mgr/tests/development_bundle_test.py
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/check" \
  --qemu "$qemu" --check first --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/check" \
  --qemu "$qemu" --check install
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/check" \
  --qemu "$qemu" --check cold
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/blank" \
  --qemu "$qemu" --check failure
```

The first check generates the source list. The first, install and cold
checks each expand the pattern again, read the saved list and count its
lines with installed wc. Inspect `boot-*/result.json`
and the scripted UART trace for failures. Manual sessions do not save a
transcript. Keep only compact evidence after testing and remove owned build
and session files once the emulator is confirmed stopped.

### Measure the base serial session

For [#325](https://github.com/gonz0w/Aether/issues/325), use the default
[build](#build) and the first, install and cold commands in
[Focused checks](#focused-checks). Keep one ISO and one disposable disk
through all three boots. Use a fresh session path and the pinned test pool
for each sequence. Record the source revision, local diff digest, default
build command, tool lock, Python and QEMU versions, firmware, ISO and fixture
digests. Use offline pc-q35-11.1, TCG, one qemu64 CPU and 256 MiB.
Keep the development image separate from installed-media results in #239.

After each successful command, record these host monotonic seconds from
the session's current `export.json` before starting the next boot.

- `transport.first_prompt_seconds` measures capture start before QEMU
  launch through observation of the first complete Zsh prompt.
- `bytecount_prompt_seconds` gives two durations in execution order.
  Each starts at the prompt that triggers the command and ends at the
  next prompt. This includes serial transfer, shell and child cleanup.
  Both runs must print 6 and RUN 0 for the six bytes of `abcdef`.
  Keep the repeat separate because wc commands run between calls.
- `package_prompt_seconds` records the same prompt-to-prompt interval
  for each successful base package operation. On first boot, `IMPORT`
  and `WCIMPORT` measure bytecount and wc installation. All three
  stages record `LIST`, `VERIFY` (bytecount), `WCVERIFY` and the three
  wc inputs `SOURCES`, `LINES` and `EMPTY`. Each result must occur in
  its own command interval. The `exit_to_stop` value starts at the
  prompt for `exit 0` and ends after transport cleanup. Other commands,
  including refusals and toybox-dev installation, are outside these
  measurements. Do not use their sum as the total.
- `transport.elapsed_seconds` includes host stop and capture cleanup.
  Disk hashing and receipt publication happen later. None of these
  observations measures guest CPU time.

For a separately authorized comparison, preselect three sequential
sequences per build, no discarded warmup, no concurrent builds or guests.
Report median and range separately by boot stage and invocation. Cold
means a new QEMU process reopening the stopped disk. Host caches may
persist. Record host contention and retain outliers. Stop at the first
unexpected result, keep the failure and report incomplete coverage
without retries. Require the initial denied write, later saved-file
readback, checked child reclaim, clean halt, confirmed stop and matching
disk identity and digest at each handoff. Never sample an attempt or
reuse a disk after uncertain export. This recipe grants no execution.

## Filesystem failure before shell admission

On the base development image the Owner checks the current filesystem handle
again after namespace setup, immediately before launching Zsh. Only a live,
ready engine with no terminal result can proceed. A failed check uses the
existing stop and cleanup reserve. `FS RECLAIMED` requires a terminal result,
successful reclaim and a stale handle. `FS UNCERTAIN` or a missing result
leaves cleanup unconfirmed. Neither proves export.

For a reviewed, offline failure test, build a separate image. Use the inputs
above and a fresh private session. This test Owner stops the real filesystem
after setup. Only the scripted check accepts the `development-engine-loss`
image. It accepts no manual input.

```sh
loss="$PWD/userland/build/engine-loss"
python3 -B sys-init/scripts/build-development.py "$loss" --engine-loss \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B sys-init/scripts/run-development.py "$loss/iso" "$loss/check" \
  --qemu "$qemu" --check engine-loss --fixture "$sources/testpool_zstd.tar.gz"
```

For both this check and the blank disk check above, inspect
`boot-1/result.json`. A pass requires the expected startup failure, confirmed
engine reclaim, no shell, complete capture and a stopped emulator. The blank
disk must stay unchanged. The fixture can change during setup. The runner
records both hashes and publishes no export for either failure. Discard the
stopped test media. These checks do not cover a failure after admission or
a replacement filesystem.

## Bounded filesystem replacement

The private `--engine-restart` image runs a single Zsh session. After Zsh
exits with status zero, sys-init checks that no clients remain and the
terminal has been restored. It asks the filesystem to disconnect, checks
normal exit after export, verifies channel EOF and broken pipe, checks
both local closes, reclaims the engine and confirms that its handle is
stale. Any failed operation ends the sequence. The first time, a request
made before that last confirmation must be refused with both retries left.

Only this image lets sys-init redelegate the original region (sector 8,
2097152 sectors, rights 7) with the existing region operation. The kernel
records a clean retirement only after the ready engine exited normally,
closed its block grant, lost its mappings and had its backing cleared.
All application slots and channels must be retired. The same slot's next
generation can receive the unchanged region once per retirement. The
supervisor cannot read or write it after delegation. Installed, Make,
compiler and ordinary development images keep their existing lifetimes.

Each replacement reimports the same pool, reopens the package and home
roots, publishes readiness and completes both greetings on fresh channels.
No shell or application cache is created for these two generations. The third
request after confirmed retirement of the first two engines is refused
while generation three is still healthy. It then exports and shuts down.
All three lifetimes share the existing request budget and session limits.
An uncertain export or an unexpected engine loss cannot authorize recovery.

After separate review, use the pinned inputs from the build section and a
fresh session. The scripted input is `print FS-SESSION; exit 0`.

```sh
trial="$PWD/userland/build/engine-restart"
python3 -B sys-init/scripts/build-development.py "$trial" --engine-restart \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B sys-init/scripts/run-development.py "$trial/iso" "$trial/check" \
  --qemu "$qemu" --check engine-restart --fixture "$sources/testpool_zstd.tar.gz"
```

Inspect `check/boot-1/result.json` for the two refusals, two replacements,
four reclaims, final halt and confirmed emulator stop. No continuation
receipt is published. Retire the stopped media. This exercise covers
orderly replacement after client exit. It does not recover a crashed
filesystem or restart a shell.

## Opt-in GNU Make version probe

[#265](https://github.com/gonz0w/Aether/issues/265) selects a separate
`development-make` image. The default build and its three packages still
use AENFS014. The [capacity proposal](../../pkg-mgr/docs/DEVELOPMENT-CAPACITY.md)
defines ceilings. The AENFS017 selection requires exactly four rows.
Rebuild any older unpublished embedded-Make image before using this profile.
AENFS015 belongs exclusively to installed sessions. The three-row live image
remains AENFS014 and the separate read-only disk profile remains AENFS016.
There is no runtime registration or automatic addition to the offline base.

Use the same offline prerequisites, plus the unmodified GNU Make 4.4.1
release archive `make-4.4.1.tar.gz` in the source directory. The
[builder](../scripts/build-development-make.py) checks the
[pinned source and COPYING](../../pkg-mgr/development_bundle.py), uses
the guarded SDK and existing development providers, and bootstraps with
`/bin/dash` and GNU sed. Use a trusted offline build host with private fresh
output and network access disabled. The archive hash binds the selected bytes.
Signer enrollment, source authenticity and distribution remain out of scope.
The installed object contains the stripped executable, unmodified GPLv3
notice, descriptor, package state, target and modes. No manual is selected.
The license stays with the object. The upstream version text reports the
configure host triple `x86_64-pc-linux-musl`. Execution uses the Aether ABI.

```sh
image="$PWD/userland/build/make-image"
session="$PWD/userland/build/make-session"
python3 -B sys-init/scripts/build-development.py "$image" --with-make \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --development-make --work "$image/controls" --toolchain "$work/tools.json"
python3 -B pkg-mgr/tests/development_bundle_test.py
python3 -B sys-init/tests/test_development_make.py
```

Review the actual sources, fit, image and disposable inputs before booting.
Run each stage only after the preceding one succeeds and QEMU has stopped.
Use the same image and disk. The first two boots install bytecount and wc,
then grep and cut. Start Make early on its own boot. The engine needs
90 remaining attempts out of 96 before creation, based on the maximum
frame. The Owner writes only the actual payload and checks it both before
and after publication. An interrupted import can leave a private candidate.
Stop on failure and retain the disk, attempt and UART evidence for review.

```sh
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check first --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check install
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check make-install
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check make-cold
```

The Make checks exercise `pkg import make`, `pkg list`, `pkg verify make`,
duplicate refusal and `/pkg/make --version`. Cold reopen requires the
same exported disk identity and hash, the saved home file, all four
verified packages, bytecount and the same Make output without a new import.
For manual use select `--with-make` and omit `--check`. The version
invocation retains its original restrictions and can report upstream
TMPDIR and getcwd diagnostics.

## Native Make recipes

Build a fresh embedded image with `--with-make` as above. In Zsh, run
`pkg import wc` and save these inputs on the first boot. The recipe uses
a tab before each command. `printf` supplies it through `\t`.

```sh
print "int z;" > z.c
print "int a;" > a.c
print -rl -- *.c > sources
printf '.PHONY: all bad\nall:\n\t@/pkg/wc -l\n' > Makefile
printf 'count: sources\n\t@/pkg/wc -l\n' >> Makefile
printf 'bad:\n\t@/pkg/wc -c\n' >> Makefile
exit 0
```

After clean export and restart, install Make first to leave enough
mutation attempts. Use the same ISO and session without the fixture.

```sh
pkg import make
pkg verify make
pkg verify wc
/pkg/make -f/home/Makefile < sources > count
cat count
```

Expect `2`. After another clean restart, check the saved result. The
first named invocation should report that `count` is up to date. It
must leave the saved output alone. Rebuild to a separate file after
changing the source list.

```sh
print -P 'UTC %D{%s}'
cat count
[[ count -nt sources ]] && print fresh
/pkg/make -f/home/Makefile count < sources
print "int b;" > b.c
print -rl -- *.c > sources
[[ sources -nt count ]] && print stale
/pkg/make -f/home/Makefile count < sources > next
cat next
/pkg/make -f/home/Makefile bad < sources
print $?
```

Expect `3` for the new count. The deliberately unsupported `wc -c`
command reports `Permission denied` and makes GNU Make return `2`.
Redirections belong to Zsh. Opening
an existing output with `>` can truncate it even if the recipe fails.

The embedded build selects the staged fork provider. The linker excludes
unsupported spawn and vfork calls during GNU configure and final link.
The image builder checks the generated fork selection. The separately
pinned read-only disk retains its version-only binary.

### Time and file metadata

The embedded launcher uses `-rtc base=utc,clock=vm` so a cold boot
starts from host UTC. The filesystem service establishes its existing
unauthenticated q35 RTC anchor and advances it with the monotonic clock.
The QEMU clock can pause with the VM. This is a local development clock
without network synchronization, authenticated time or protection against
host clock rollback. No application receives an RTC handle or permission
to set time.

In the embedded profile only, an authenticated Zsh or recipe Make session
can request realtime with FILE operation 27. Its four arguments are zero
and it has no input body. A successful reply has result zero and a 16-byte
body containing little-endian 64-bit UTC seconds and nanoseconds. The
Owner forwards the request over the existing AF09 channel using operation
18 with zero fields after the epoch. The engine checks the live session
and returns seconds and nanoseconds in reply words 3 and 4. Values outside
nonnegative signed 64-bit seconds or 0–999,999,999 nanoseconds fail.
Both requests count against the existing budgets.

For regular home files, path stat obtains a temporary metadata lease.
Descriptor stat borrows its open handle. The development view keeps
its own permissions and local inode labels and copies the checked
OpenZFS access, modification, change and birth timestamps. The C stat
adapter exposes the first three. Synthetic package and control records
remain virtual.

The FILE owner allows the recipe invocation to read `/home/Makefile`,
observe cwd and stat ordinary non-hidden files directly in `/home`.
This grants no additional file content reads. Only an optional
single target of 1–64 ASCII letters, digits, underscores or hyphens is
accepted. It cannot start with a hyphen. The kernel checks Make against
the fourth immutable package member before granting the existing one-level
process role. Its copied child can execute a verified ordinary tool with
the existing exact arguments and inherited descriptors. Only one command
can run at a time. The child cannot start a shell, fork or invoke Make.
Use direct commands. Zsh prepares redirections before Make checks
dependencies, so redirecting a named target onto itself can truncate
it and make it appear current. General shell syntax, recursive Make,
arbitrary flags and a compiler are outside this profile.

For the scripted check, use a new private session. Review the inputs and
stopped export before each step. Stop if any step fails.

```sh
session="$PWD/userland/build/recipe-session"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check recipe-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check recipe-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-make --qemu "$qemu" --check recipe-rebuild
```

## Build and run native C

The optional AENFS018 image for [#304](https://github.com/gonz0w/Aether/issues/304)
pairs GNU Make with TinyCC as a bootstrap. Clang remains the longer-term
goal. Use the offline Make prerequisites above and add the unmodified
[Debian upstream source archive](https://deb.debian.org/debian/pool/main/t/tcc/tcc_0.9.27+git20200814.62c30a4a.orig.tar.bz2)
to `$sources`. The [compiler builder](../scripts/build-development-cc.py)
requires that exact filename, 708943 bytes and SHA-256
`d63c113bcdd657f51c8ee197a0b0a24203603313e19a52b5f678d40ab7f5df35`.
It preserves TinyCC's COPYING file in the image. Keep the upstream source,
license and rebuild instructions available together. These local checks
do not establish signer identity or qualify distribution.

```sh
image="$PWD/userland/build/cc-image"
session="$PWD/userland/build/cc-session"
python3 -B sys-init/scripts/build-development.py "$image" --with-cc \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B sys-init/tests/test_development_cc_builder.py
python3 -B sys-init/tests/test_development_cc.py
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --development-cc --work "$image/controls" --toolchain "$work/tools.json"
```

The third row holds two read-only tools in place of the grep/cut bundle.
The image still supports the bytecount, wc and Make packages. The compiler
and runner are built into this image only. No installation or activation
step exists for either tool. Select `--with-cc` on every boot.

Start a fresh session and rebuild programs from earlier compiler images.
The new libc calls changed the pinned runner data displacement from
154240 to 154624 bytes. Local packages cannot be replaced in place.

For a manual session use a new private session path with the reviewed
fixture. After a clean exit, omit `--fixture` to reopen the same disk.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --fixture "$sources/testpool_zstd.tar.gz"
```

At the Zsh prompt, import Make once, early in a fresh boot. Save the rule
and source, then exit cleanly.

```sh
pkg import make
printf 'app: main.c\n\t@/bin/cc\n' > Makefile
print 'int main(void) { return 6 * 7; }' > main.c
exit 0
```

After reopening the disk, check that Make succeeds before renaming the
output. The runner returns the program's exit status. Expect `42`.

```sh
pkg verify make
/pkg/make -f/home/Makefile app < main.c > new
print $?
mv new app
/bin/run < app
print $?
```

Run `/pkg/make -f/home/Makefile app < main.c` with the saved input to
see the up-to-date message. After editing `main.c`, redirect the rebuild
to `new` again. Use `/bin/run < new` after success. Redirecting straight
to `app` would truncate it before Make checks its timestamp. The direct
command `/bin/cc < main.c > new` also works without Make.

### Run a home program from Zsh

On the compiler image, use `aether-run [--] NAME [ARG ...]` for a program
built under `/home`. For example, after saving the program above as `app`,
run these commands at the prompt.

```sh
aether-run --help
aether-run --version
aether-run app
print $?
```

Expect 42 from the last command. The name must be a single filename of
letters, digits, underscores, dots or hyphens. A leading dot or hyphen and
consecutive dots are reserved. The name and up to three arguments may each
use at most 31 bytes. After the name even `--help` and `""` are child data.
Zsh supplies stdin, stdout and stderr, including any redirects. This
builtin never searches PATH, selects a package or grants named files.
See [the runner contract](../../userland/docs/AETHER-RUN.md) for startup
and settlement details.

Help and version return 0 on delivery. Invalid usage returns 64. An
unavailable name or a known selection refusal returns 2. Runner I/O or
result errors return 1. A normal program exit retains its value, including
1, 2, 64 and 126.

For the automated check use a fresh session, then use its verified export
only after a successful first run and confirmed stop. Each offline run
allows 330 seconds of work and 360 seconds including cleanup.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check runner-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check runner-cold
```

For the [combined frozen candidate](R1-CANDIDATE.md#check-the-public-runner-on-the-frozen-image),
pass both `--with-cc` and `--with-terminal` on both boots. The last clean
export must be the matching `runner-seed` result. A manual session or a
package check cannot supply it.

The [extended runner checks](../../docs/R1-EXTENDED-CHECKS.md) describe
the expected slot order, memory accounting and cleanup records for these
two scripts. If verification fails, keep the first failure and stop before
reusing the disk.

### Build a program from multiple files

With Make installed, use a fresh working set in `/home`. This example
replaces the earlier example's Makefile and source. It exercises a shared
header, a separate translation unit and the runner's libc.

```sh
printf 'app: main.c plus.c api.h\n' > Makefile
printf '\t@/bin/cc main.c plus.c api.h\n' >> Makefile
printf '#define STEP 0\nint plus(int);\n' > api.h
printf '#include "api.h"\n#include <string.h>\n' > main.c
print 'int main(void){return plus(strlen("aether"));}' >> main.c
print '#include "api.h"' > plus.c
print 'int plus(int n){return n*7+STEP;}' >> plus.c
/pkg/make -f/home/Makefile app > new
print $?
```

After status zero, run `mv new app`, then `/bin/run app` and `print $?`.
Expect 42. After a clean restart, `/pkg/make -f/home/Makefile app` should
skip the build. Change just the header and build into a separate file.

```sh
printf '#define STEP 1\nint plus(int);\n' > api.h
/pkg/make -f/home/Makefile app > new
print $?
```

After status zero, expect `/bin/run new` to return 43. Always check the
compiler or Make status before running or promoting an output. A skipped
recipe writes Make's diagnostic to stdout. Check that a dependency is
newer before redirecting a rebuild.

### Compile and link separate object files

[#311](https://github.com/gonz0w/Aether/issues/311) adds `-c` to the
compiler image. Each invocation writes one file to stdout by default. Compile one
C source with its named headers, or link one to eight previously compiled
`.o` files. Mixing objects with source in a single invocation is unsupported.

For example, put the [stats sources and Makefile](../examples/stats) in a
fresh `/home` with Make installed. This small ASCII utility counts lines,
words, bytes and maximum display width with configurable tab stops.
Build it directly with the following commands.

```sh
/bin/cc -c main.c stats.h > main.o
/bin/cc -c scan.c stats.h tabs.h > scan.o
/bin/cc main.o scan.o > stats
printf 'a\tb\none two' > input
/bin/run stats < input
```

Expect `1 4 11 9`. Use `/bin/run stats -c < input` for just the byte count.
Check each return status before continuing. To use Make instead, start
with no existing outputs and issue these commands individually.

```sh
/pkg/make -f/home/Makefile main.o > tmp
mv tmp main.o
/pkg/make -f/home/Makefile scan.o > tmp
mv tmp scan.o
/pkg/make -f/home/Makefile stats > tmp
mv tmp stats
```

For these stdout recipes, use a separate invocation per changed object, then link. All recipes in
one invocation share stdout. Redirecting several builds to one file would
concatenate their output. To rebuild after editing `tabs.h`, check that
it is newer than `scan.o`. Build `scan.o` into `tmp`, keep the previous
object under a fresh name and move the successful output into place.
Run the final Make rule into `next`. The existing `main.o` is reused.
The [offline object check](#offline-object-check) transfers and runs this
example automatically on a fresh disk.

### Static libraries and multiple Make outputs

[#315](https://github.com/gonz0w/Aether/issues/315) lets each compiler
invocation publish one file with a trailing `-o NAME`. Make can now build
several objects, archives and programs without redirecting its stdout.
For example, put the [recase files](../examples/recase) and the unchanged
[bytecount.c](../../pkg-mgr/recipes/bytecount/bytecount.c) directly in a
fresh `/home` on a compiler image with GNU Make installed. Run each step
after the preceding one succeeds.

```sh
/pkg/make -f/home/Makefile all
print "AeTher 42" > input
/bin/run recase < input > result
cat result
/bin/run bc --decimal < result
```

Expect `AETHER 42` and `10` including the newline. A second build of
`recase` should skip all recipes. Change `mode.h` to `#define MAP tolower`
and run the same `all` build. Only `map.o`, `libcase.a` and `recase`
should change. Run the new program to get `aether 42`.

The [Makefile](../examples/recase/Makefile) uses GNU Make automatic
variables. To build the library and its client directly, use the following
commands.

```sh
/bin/cc -c main.c -o main.o
/bin/cc -c map.c mode.h -o map.o
/bin/cc -ar map.o -o libcase.a
/bin/cc main.o libcase.a -o recase
```

Use `-c` for one source plus any declared headers, `-ar` for objects,
and no initial option for a final link. Supply at least one direct object
when linking archives. The compiler accepts up to eight inputs and ten
arguments total including `/bin/cc`, options and the output. Omit `-o`
to use stdout. The archive is a deterministic short-name Unix ar container
with one to eight Aether objects and a 64 KiB total limit. Member basenames
include the `.o` suffix and fit 15 bytes. Directories are stripped from
member names. Duplicate basenames are rejected. The reader checks every member
and rejects indexes, long names and other header encodings. It takes
direct objects first and rescans archives in input order for unresolved
references, including `main`, until no more members are needed. At most
eight objects can participate in a link.

Named outputs must end in `.o` for compilation or `.a` for archiving.
Programs use extensionless names other than `Makefile`. The committed
compiler has one write-only open for that name. The filesystem checks a
prior file's format and checksum before allowing same-kind replacement.
Compilation and link failures leave the previous result alone. After in-place
truncation, a storage failure during writing can leave an empty or
partial file. Check the status and move aside damaged output before
rebuilding. Shell redirection still truncates first and lacks these checks.

### Build and install comm

The [Aether port of Toybox comm](../../pkg-mgr/recipes/comm/comm.c)
compares **two text files sorted in byte order**. It reads both files
concurrently. Equal lines pair off one at a time, so extra copies appear
in the corresponding file's unique output. A missing final newline is
accepted. Embedded NUL bytes are rejected. Sort order is the caller's
responsibility.

Use a fresh compiler image and session as above. Import Make once with
`pkg import make`. Save the [Makefile](../../pkg-mgr/recipes/comm/Makefile),
`comm.c` and [Toybox license](../../pkg-mgr/recipes/comm/LICENSE) in
`/home`. Preserve the Makefile's recipe tab. At the Zsh prompt, check each
status before continuing.

```sh
print -rl -- ant bee bee fox yak > a
print -rl -- bee cat fox hen > b
/pkg/make -f/home/Makefile comm
/bin/run --read=a,b comm -12 a b
pkg install comm
```

The filter prints `bee` and `fox`. After a clean exit and restart, create
three new files with the installed program.

```sh
pkg verify comm
pkg run --read=a,b --create=x,y,z comm a b x y z
cat x
cat y
cat z
```

| File | Contents, one entry per line |
| --- | --- |
| `x` | `ant`, `bee`, `yak` from the left input only |
| `y` | `cat`, `hen` from the right input only |
| `z` | `bee`, `fox` from both inputs |

With just two operands, `comm` writes tab-separated columns to stdout.
Use `-1`, `-2` or `-3` together or individually in one option word to
suppress columns. A single `-` input reads stdin. With five operands, the
last three are output filenames. Status 0 means success, 1 means an I/O
or text error and 2 means invalid usage. **Creation is exclusive per file.**
An existing file is never replaced. On failure earlier outputs may be
empty or incomplete. Check the status before using them and pick fresh
names for another run.

#### Grant file access for one launch

Both `/bin/run` and `pkg run` accept optional `--read=a,b` and
`--create=x,y,z` before the program name, in that order. The launcher
removes the options before entering the program. Supply filenames again
as required by the program. Ordinary arguments grant no access.

- Give one or two input names and one to three output names when using
  the respective options. Use distinct relative names without spaces or
  empty entries. Each name is at most 63 bytes and may include one project
  directory under `/home`. Each option word must fit in 159 bytes.
- Both options together leave room for five program arguments. The older
  `--read FILE` form remains available for one input without creation.
- Inputs open with `r` or `rb`. Each named output permits one exclusive
  create attempt with `wx` or `wbx`. A failed attempt consumes that name.
  There is no append, replacement, removal or directory grant. The file
  service binds these permissions to the committed process generation.

#### Reproduce the comm check

The port uses Ilya Kuzmich's `toys/posix/comm.c` from Toybox 0.8.14.
The source member has SHA-256
`9eee7c0964bfe5f73276bf33be0af53622756c466bc74fa894192770b9b191d5`.
The [provenance test](../../pkg-mgr/tests/comm_test.py) compares the
original notice, merge loop and license against the [existing archive
pin](../../pkg-mgr/development_bundle.py). The port replaces Toybox's
multicall setup with a standalone entry point and checked stdio, and
adds split output. The automated session sends the reviewed text files
in three bounded transfers. All compilation and installation happen in
the guest.

Use a new disposable session. Review the ISO, fixture and first command,
then review each stopped export before the next launch. Stop on failure.
The build stage checks an unchanged rebuild, writes into `d/`, installs
and removes the home program. The cold stage verifies the saved contents,
creates new outputs, filters stdout, and checks refusals and preservation.

```sh
AETHER_TOYBOX_ARCHIVE="$sources/toybox-0.8.14.tar.gz" python3 -B pkg-mgr/tests/comm_test.py
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check comm-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check comm-first
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check comm-next
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check comm-last
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check comm-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check comm-cold
```

### Build and install xxd

Use the [Toybox xxd port](../../pkg-mgr/recipes/xxd/xxd.c) to inspect binary
files or reconstruct them from addressed hex rows. Use a fresh compiler
session with the [Makefile](../../pkg-mgr/recipes/xxd/Makefile), `xxd.c`
and [license](../../pkg-mgr/recipes/xxd/LICENSE) in `/home`. Keep the tab
before the recipe command. Skip the import if Make is already installed.
Check the exit status after each step.

```sh
pkg import make
/pkg/make -f/home/Makefile xxd
print Aether > a
/bin/run --read=a xxd -s 2 a
pkg install xxd
pkg verify xxd
pkg run --read=a --create=hex xxd a hex
pkg run --read=hex --create=copy xxd -r hex copy
cat copy
```

The first dump starts at offset `00000002` with `7468 6572 0a` and
`ther.`. The installed program writes a full dump to `hex` and converts
it back to `copy`. Expect `Aether` followed by a newline. Both outputs
must be new. The [file grants](#grant-file-access-for-one-launch) apply
for one launch each.

To change bytes out of order while creating a file, give each row a
hexadecimal address. This example writes `cat` and a newline, then seeks
back to change the first byte to `b`.

```sh
print -rl -- '00000000: 6361 740a' '00000000: 62' > rows
pkg run --read=rows --create=word xxd -r rows word
cat word
```

- `xxd [-s N] INPUT [OUTPUT]` reads from decimal byte offset N (0 through
  65536). Rows show up to 16 bytes grouped in pairs and printable ASCII.
  Omit OUTPUT for stdout. A named dump can exceed the 64 KiB file limit
  even when the input fits.
- `xxd -r INPUT OUTPUT` requires a **new** file. Use eight hex digits,
  a colon, a space and 1 to 16 hex byte pairs per line. Separate groups
  with one space. Two spaces start an ignored ASCII column. Use LF line
  endings and at most 127 bytes per row before the newline. Later rows
  can change earlier bytes in this same open output. The program writes
  zeros to fill gaps. The maximum reconstructed size is 65536 bytes.
- Status 0 means success, 1 indicates bad data or an I/O error and 2
  indicates incorrect usage. A failed write or parse can leave a partial
  file. Inspect it before choosing a fresh output name. The filesystem
  and session limits still apply to all reads, writes and seeks.

#### Reproduce the xxd check

The port adapts the regular dump and hex decoder from the Android Open
Source Project's `toys/other/xxd.c` in Toybox 0.8.14. The
[provenance test](../../pkg-mgr/tests/xxd_test.py) checks the
[archive pin](../../pkg-mgr/development_bundle.py), upstream member,
notice, decoder and license. The standalone entry point replaces the
multicall setup and uses a bounded row parser, checked buffered stdio
and exclusive output creation.

Use a fresh session. Review the image and fixture first, then run one
command at a time. Check the stopped export before each subsequent boot
and stop on any failure. The first four stages transfer the pinned recipe,
license and source. The build checks a second unchanged Make invocation,
writes across the stream buffer boundary, patches earlier bytes, reads
from offset 1024, installs the program and removes the home executable.
After restart the check verifies the package, round-trips text, refuses
ungranted access, malformed input and replacement, then reads the saved
binary again.

```sh
AETHER_TOYBOX_ARCHIVE="$sources/toybox-0.8.14.tar.gz" python3 -B pkg-mgr/tests/xxd_test.py
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check xxd-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check xxd-first
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check xxd-next
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check xxd-last
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check xxd-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check xxd-cold
```

### Build and install zpipe

Build the zlib 1.3.2 inflate library and a streaming decoder from the
[pinned archive](../../pkg-mgr/recipes/zlib/source.kv) on Aether.
This port accepts one zlib-wrapped stream. Use `puff` for raw DEFLATE.
Compression, gzip containers and preset dictionaries are outside this port.

Select a fresh compiler image and a new session. Choose only one source
set per image. The builder checks the archive and the combined 113,296
source bytes against SHA-256
`52c355f6e9bcc250f56b51d7233bd14004d0932b4c7575b018fa112c1a34ab8e`.
The Owner checks the same digest before exposing 13 read-only names.
The sources include the upstream inflate implementation, a configuration
include added to Adler-32, a decoder-only
[header and CLI](../../pkg-mgr/recipes/zpipe-native/) and the license.
Keep all notices. The normal compiler image and `--with-puff` retain their
existing file sets.

```sh
python3 -B sys-init/scripts/build-development.py "$image" --with-cc --with-zpipe \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
```

For interactive use, boot with `--with-cc`, run `pkg import make`, save the
[copy helper](../examples/puff/copy.c) as `/home/copy.c` and run
`/bin/cc copy.c -o copy` from `/home`. Exit cleanly and reopen the same
session between groups. Check each status before continuing.

```sh
/bin/run copy 52247 < /src/inflate.c > inflate.c
/bin/run copy 16672 < /src/inftrees.c > inftrees.c
/bin/run copy 12982 < /src/inffast.c > inffast.c
/bin/run copy 5039 < /src/adler32.c > adler32.c
/bin/run copy 3003 < /src/inftrees.h > inftrees.h
/bin/run copy 6683 < /src/inflate.h > inflate.h
/bin/run copy 422 < /src/inffast.h > inffast.h
/bin/run copy 5968 < /src/inffixed.h > inffixed.h
/bin/run copy 5537 < /src/zutil.h > zutil.h
/bin/run copy 122 < /src/config.h > config.h
/bin/run copy 2776 < /src/zpipe.c > zpipe.c
/bin/run copy 514 < /src/Makefile > Makefile
/bin/run copy 1331 < /src/LICENSE > LICENSE
printf '\x78\x9c\x73\x4c\x2d\xc9\x48\x2d\x52' > data
printf '\x70\x44\xa6\xb8\x00\x52\xa0\x07\x56' >> data
```

The [Makefile](../../pkg-mgr/recipes/zpipe-native/Makefile) builds five
objects, archives four as `libinflate.a` and links the decoder. A second
invocation should skip all seven commands. Expect `Aether Aether Aether`.

```sh
/pkg/make -f/home/Makefile zpipe
/pkg/make -f/home/Makefile zpipe
/bin/run zpipe -d < data > out
cat out
```

On reopening, select the upstream division-free checksum implementation.
Only `adler32.o`, the archive and the executable should rebuild. Install
the result and remove the home executable.

```sh
print '#define NO_DIVIDE' > config.h
/pkg/make -f/home/Makefile zpipe
/pkg/make -f/home/Makefile zpipe
/bin/run zpipe -d < data > out
cat out
pkg install zpipe
rm zpipe
```

After another clean restart, verify and use the installed snapshot.

```sh
pkg verify zpipe
pkg run zpipe -d < data > cold
cat cold
```

Use fresh output paths for your own data. Files retain the 64 KiB limit.
Invalid or trailing input and I/O failures return 1 and may leave partial
output. Discard that output. Usage errors return 2.

#### Reproduce the zpipe check

The [host controls](../../pkg-mgr/tests/zpipe_native_test.py) use
`AETHER_ZLIB_ARCHIVE` and the optional `AETHER_CC_HOST_COMPILER` harness.
The native sequence uses a new disposable disk and transfers source only.
Review each launch and its stopped predecessor separately. Stop on any
failure. The cold check also rejects a truncated stream.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check zpipe-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check zpipe-source
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check zpipe-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check zpipe-config
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check zpipe-cold
```

### Build and install puff

Use this port of Mark Adler's `pufftest.c` and `puff.c` to inspect or
expand **raw DEFLATE** data. Supply a small trusted stream. The utility
reads the whole input into memory. With `-w` it allocates the entire
expanded result, writes binary stdout and leaves write errors unchecked.
Redirect output and verify the result. Diagnostics go to stderr. This
example handles neither archive containers nor gzip headers.

Build a fresh image and use a new session. The optional `--with-puff`
flag requires `--with-cc` at build time. The builder reads only the
three unchanged members under `contrib/puff/` in the
[pinned zlib archive](../../pkg-mgr/recipes/zlib/source.kv).
Keep the notices including the license in `puff.h`. The 44,300-byte
concatenation has SHA-256
`c88ebc77d60094f6a1bf0f2a80dfb4e87cc12afa86a3b0822331524e6c92a550`.
It follows the four executable rows in the checked reference. The shell
can read three fixed paths without a host mount. No puff binary is supplied.

```sh
python3 -B sys-init/scripts/build-development.py "$image" --with-cc --with-puff \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
```

For interactive use, follow the compiler boot instructions above. From
`/home`, run `pkg import make` and `mkdir data`, then exit cleanly.
On reopening, save the [copy helper](../examples/puff/copy.c) as
`copy.c` and the [recipe](../../pkg-mgr/recipes/puff/Makefile) as
`Makefile` with literal recipe tabs. Compile the helper with
`/bin/cc copy.c -o copy`. Check each command's status before proceeding.
Use fresh output names. Reopen between groups as in the automated check.

```sh
/bin/run copy 37891 < /src/puff.c > puff.c
/bin/run copy 1415 < /src/puff.h > puff.h
/bin/run copy 4994 < /src/pufftest.c > pufftest.c
printf '\x73\x4c\x2d\xc9\x48\x2d\x52\x70\x44\xa6\xb8\x00' > data/in
```

```sh
/pkg/make -f/home/Makefile puff
/bin/run --read data/in puff -w data/in > out
cat out
pkg install puff
rm puff
```

After a clean exit and restart, run the installed copy.

```sh
pkg verify puff
pkg run --read data/in puff -w data/in > cold
cat cold
```

Both files should contain `Aether Aether Aether` and a newline (21 bytes).
The first `data/in` grants a read for this launch. The second tells puff
which file to open. Ordinary arguments grant no access. Use
`/bin/run --read FILE PROGRAM [args]` or `pkg run --read FILE NAME [args]`
with at most five nonempty program arguments. Use the exact relative name
of one regular file in home or a single project directory. Absolute names,
parent traversal and writable opens are unavailable. Output still uses
inherited streams.

For the automated check use a separate fresh session. Review the candidate
and first command before launch, then each stopped export before continuing.
Stop on failure. The preparation step sends only the helper and Makefile.
The build checks a second unchanged Make invocation. The cold check expects
status 3 without a grant, with a different file granted and with a missing
file. A truncated stream exercises `longjmp` and returns 2.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check puff-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check puff-prepare
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check puff-source
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check puff-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check puff-cold
```

### Build and install bin-writer

The upstream `bin-writer` utility converts hexadecimal byte pairs on
standard input to binary on standard output. Supply two digits per byte
and exactly one separator between pairs. The final separator is optional.
Upstream does not validate malformed input or check each write. Use
known-good input and check the resulting file. Redirect binary data to
a file to avoid sending control bytes to the console.

The source is the unchanged 748-byte
`contrib/puff/bin-writer.c` in the [pinned zlib 1.3.2 archive](../../pkg-mgr/recipes/zlib/source.kv).
Its SHA-256 is
`3e425db304213f97b268a5372b606224e3ea72f3728d277e640bdc1ec5315cd8`.
Keep the original zlib and puff notices with the archive. Only the
[Aether Makefile](../../pkg-mgr/recipes/bin-writer/Makefile) is local.
The archive stays on the host. The launcher verifies both hashes, reads
one member in memory and sends source and Makefile as quoted data to Zsh.
Aether compiles, links and installs the executable.

From `/home`, with Make imported and these files saved as
`src/bin-writer.c` and `Makefile`, run the following commands.

```sh
/pkg/make -f/home/Makefile bin-writer
print '41 65 74 68 65 72 0a' > hex
/bin/run bin-writer < hex > text
cat text
pkg install bin-writer
pkg verify bin-writer
pkg run bin-writer < hex > copy
cat copy
```

Both files should contain `Aether` followed by a newline. Installation
requires a fresh package name. Use `pkg run bin-writer` on later boots.

For the automated check, use a new disposable session. Review the ISO,
fixture and first command before starting. Review each stopped export
before the next command and stop on failure. Only the second stage needs
the zlib archive. The third stage checks an unchanged rebuild and removes
the home executable after installation. The last stage verifies and runs
the installed copy. It checks text, empty input and the four output bytes
`41 00 7a 21` from `41,00,7A,21`.

```sh
AETHER_ZLIB_ARCHIVE="$sources/zlib-1.3.2.tar.gz" \
  python3 -B sys-init/tests/test_development_cc.py
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check writer-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check writer-source --zlib-archive "$sources/zlib-1.3.2.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check writer-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check writer-cold
```

### Build a project

Use the compiler image and import Make once. From `/home`, run
`mkdir src inc build`. Place the [lines example](../examples/lines)
in those directories with its Makefile directly in `/home`. Run the
following commands from `/home`.

```sh
print -rl -- src/*.c
/pkg/make -f/home/Makefile all
printf 'one\ntwo\n\nfour' > input
/bin/run lines < input
/bin/run lines -c < build/liblines.a
pkg install lines
pkg run lines < input
```

The program prints line lengths and frequencies in ascending order.
Expect `0 1`, `3 2` and `4 1` on separate lines. It counts the final
unterminated line and rejects lines longer than 12287 bytes. The `-c`
option counts bytes instead. The archive is larger than 32 KiB.

Use a single directory level, such as `src/main.c`, `inc/lines.h`
and `build/main.o`. Name each header explicitly on the command line
and include it by that same path. Make can inspect project timestamps
and read the top-level Makefile. Only the compiler can open its declared
build inputs and one output during a recipe. The shell supports listing,
reading, writing, removing files and renaming within a directory. Directory
deletion, deeper directories, parent traversal in build paths and moves
between directories are denied. Installation still takes a top-level
program. Rebuild existing V3 programs against the new runner before use.

### Install a local program

On the compiler image, use the [freq Makefile and sources](../examples/freq)
and the unchanged [bytecount.c](../../pkg-mgr/recipes/bytecount/bytecount.c).
Place these files directly in `/home`. Import Make once, then start a fresh
boot for the build. The example uses eight sequential foreground launches.
It counts up to 1024 distinct words of up to 19 ASCII letters in first-seen
order, folding uppercase to lowercase.

```sh
print "Red blue RED green Red blue" > input
/pkg/make -f/home/Makefile all
/bin/run freq < input
```

On the next boot, check each command's status before continuing.

```sh
pkg install freq
pkg install bc
pkg verify freq
pkg verify bc
```

The installed copies survive removal of the home executables and a clean
restart. To count only words occurring at least twice and measure the result,
run the following commands after restart.

```sh
pkg list
pkg run freq 2 < input > result
cat result
pkg run bc --decimal < result
```

Expect two lines with counts 3 for red and 2 for blue, then 17 bytes.
`pkg run NAME [args]` selects `/bin/run @NAME` explicitly. It inherits
the same streams and argument limits as a named home run. It never
searches PATH or runs an installation hook. Check the exit status.
Success returns zero. The example returns 64 on an invalid threshold.

Use a lowercase ASCII letter first, followed by lowercase letters,
digits or hyphens, at most 24 bytes total. Reserved names are
`bytecount`, `wc`, `make`, `toybox-dev`, `cc`, `run`, `grep` and `cut`.
At most eight local programs share a 16-entry directory with embedded
packages and staging files. A local install snapshots a closed, checked
`/home/NAME` in the current `AETC0003` format. Rebuild older programs if
the runner displacement changed. Installation refuses an existing name.

The [package record](../../pkg-mgr/development_local.rs) starts with
`ALP1`, 24 bytes of zero-padded name, a little-endian 32-bit program
length, and SHA-256 over the first 32 bytes and the program. The service
rereads the staged record, publishes it by held rename without replacement,
then rereads the published bytes. Listing, verification and launch recheck
the digest and executable. This detects corruption and does not authenticate
the author. An interrupted install can leave a hidden stage blocking reuse
or a published record. Check the result before proceeding. Updates and automatic
recovery are outside this profile.

### Remove a local program

On the compiler development image, use `pkg remove freq` to remove the
installed copy. A successful command prints `removed freq local` and returns
zero. Run `pkg list` to check the remaining packages. The home program, if
present, stays runnable with `aether-run freq`. Embedded packages such as
Make cannot be removed. This command never stops or activates a service.

Removal first verifies the installation in the private `/pkg` root and
moves `local-freq` to `purge-freq` without replacement. The filesystem owner
checks the held identity. After durable withdrawal, the entry appears as
`freq pending` and still counts toward the eight programs. Launch, verification
and reinstallation are blocked. The second step verifies the pending record
again, removes only that object and confirms absence.

If interrupted, check `pkg list` on the confirmed export. For `freq pending`,
run `pkg recover freq` to finish deletion. Recovery cannot restore the
program. For `freq local`, verify the program before deciding to start a new
removal. An absent name gives no receipt for a past operation. Both commands
return nonzero on failure, including an absent target. Never replay an
uncertain change. If listing fails, records conflict, or export or shutdown
is uncertain, stop and preserve the disk for inspection. There is no forced
cleanup, stage repair or power-loss guarantee.

### Compiler and runner contract

[#308](https://github.com/gonz0w/Aether/issues/308) adds up to eight
distinct regular files under `/home`, each 1–65536 bytes.
C source and header files must contain no NUL. Pass at least one `.c` file and name each project `.h` explicitly.
Use 1–63 bytes per compiler path, including at most one slash.
Each component uses ASCII letters, digits, underscores, dots or hyphens.
No leading dot or hyphen, consecutive dots or absolute paths. Only the
options documented above are supported. The input grant follows the committed compiler process and
expires with it. The preprocessor reads from memory only. A user header
cannot replace a built-in header. With no operands the compiler reads
one source from stdin.

Each C file is compiled separately, then linked in memory by the same
invocation. Define one external `int main(void)` or
`int main(int argc, char **argv)`. Only Zsh can invoke `/bin/run`.
Use `/bin/run app [args]` for a named snapshot, with up to seven arguments.
Empty arguments are supported for flat home names without file grants. The program sees `app` as `argv[0]` and can consume redirected
stdin, for example `/bin/run out --decimal < data > count`. Make recipes
can invoke the compiler. Neither command adds a PATH search.

The [built-in header subset](../../userland/experiments/filesystem-service/development-cc-headers.h)
covers `stddef.h`, `stdint.h`, `stdbool.h`, `limits.h`, `errno.h`, `unistd.h`,
`stdlib.h`, `string.h`, `ctype.h`, `setjmp.h` and `stdio.h`. The [runner export table](../../userland/experiments/filesystem-service/development-cc-exports.def)
lists the supported calls, including heap allocation, `atoi`, `strtol`, string and
memory operations, character classification and conversion, and buffered
I/O on inherited `stdin`, `stdout` and `stderr`. The target libc owns the
opaque streams. Use `printf`, `fprintf`, `snprintf` and `sscanf` for formatted
I/O. The runner supports `setjmp`, `longjmp`, `fclose` and `fopen` with
read and exclusive-create modes for [explicit names](#grant-file-access-for-one-launch).
Use `getline` to read variable-length lines. Use `fseek` with `SEEK_SET`,
`SEEK_CUR` or `SEEK_END` and `ftell` on seekable streams. Seeking past
the end does not extend a file. Fill gaps explicitly before writing data.
The image builder checks each eight-byte
jump slot against its linked provider and measures the displacement to a
private, 16-byte-aligned writable array in the runner's non-executable BSS.
The 64 KiB RX slot ends immediately before the libc jump table. The compiler
image allows a 160 KiB runner and a 480 KiB `AEDEVCC4` row within the
960 KiB reference. Only the pinned `--with-zpipe` source set allows a
1020 KiB reference, leaving a guard page before the Make cache. The row encodes the slot offset and data displacement
as two little-endian 32-bit byte counts in its eight-byte geometry field.
The Owner limits are 168 KiB of code and 392 pages. The per-process budget
is unchanged.

`AETO0001` is a [compiler-specific relocatable object](../../userland/experiments/filesystem-service/development-cc-object.h)
with text, initialized data, zero-fill size, symbols, relocations and names.
The linker handles x86-64 PC32 and PLT32 and relaxes a checked GOTPCREL
load into a direct address calculation. It resolves local and external
definitions, COMMON and the fixed exports. The limit is 1024 symbols across
inputs. Host ELF objects, dynamic linking, absolute pointer initializers,
alignments above 16 and calendar macros are unsupported.

The `AETC0003` executable has a little-endian 16-bit payload size, a 16-bit
entry offset relative to text and a 32-bit FNV-1a checksum of the encoded
size, offset and payload. Four 16-bit values precede text and initial data
in the payload. They give text length, initialized length, BSS length
including padding, and the runner data displacement in units of 16 bytes.
The complete file must fit 64 KiB. Initial data and BSS together can use
up to 64 KiB. Each individual 16-bit length is limited to 65535 bytes.
Every run starts with a cleared private array and copies
its checked initial bytes. Rebuild if a new runner changes the displacement.
The runner also accepts `AETC0001` and `AETC0002` records of up to 4096 bytes
at the end of the expanded slot to preserve existing jump displacements.
The checksum detects damage. It provides no authenticity or code safety.
Treat every input program as untrusted native code. The FILE owner reads
the held file from offset zero in chunks of up to 4096 bytes into private staging. The kernel checks
the command, immutable runner bytes, complete record and zero padding
before loading the snapshot in the runner's read-only executable slot.
The application receives no writable executable mapping or extra device,
process or file authority.

### Offline compiler check

Use a separate fresh session. Review the exact image and fixture before
the first boot and each stopped export before proceeding. Stop on failure.
Each invocation has the standard 360-second total bound.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check cc-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check cc-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check cc-rebuild
```

Require the original result across restart, a skipped build, a changed
result of `43`, refusal of invalid C and malformed executable input,
and the original result after both failures. Full hosted C, self-hosting
and the installed OS remain outside this check.

For the multi-file and package check use a **different fresh session**
and the same separate review, export and stop rules. Use the preceding
launcher commands with `link-seed`, `link-build`, `link-rebuild` in place of
the three `cc-*` checks. Finally run the following command on that export.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check link-package
```

Require the header-only change from 42 to 43, refusal of an undeclared
header with empty output, refusal of malformed input, and a preserved
original. The package stage transfers the pinned, unchanged 2288-byte
`pkg-mgr/recipes/bytecount/bytecount.c` through Zsh, builds it using Make,
then expects six input bytes to produce `6` followed by LF.

For host controls, use the verified compiler build's extracted TinyCC
source and generated config with the pinned host Clang. Build in private
scratch. The checks inspect output bytes without executing generated code.

```sh
fs="$PWD/userland/experiments/filesystem-service"
"$clang" -Oz -fno-builtin -I"$image/cc-fit/upstream" \
  "$fs/development-cc.c" -o "$image/host-cc"
AETHER_CC_HOST_COMPILER="$image/host-cc" \
  python3 -B sys-init/tests/test_development_cc_builder.py
"$clang" -Oz -fno-builtin -I"$image/cc-fit/upstream" \
  "$fs/development-cc-link-tests.c" -o "$image/link-controls"
"$image/link-controls" units > "$image/units.record"
```

The linker control accepts `valid`, `named`, `static`, `bss`, `common`,
`large` and `bss-limit` for successful links. Use `object-main` and
`object-helper` to produce two object files, then pass their paths to
`link`. The `absolute`, `overaligned`, `bss-overflow`, `text-object`,
`undefined`, `missing`, `offset`, `symbol`, `type`, `addend`, `relocation-size`,
`table-size`, `string`, `length` and `literal` cases must return 2 with
empty stdout.

### Offline project check

Run the compiler and engine checks above and the following launcher controls.

```sh
python3 -B sys-init/tests/test_development_sessions.py
python3 -B sys-init/tests/test_development_cc.py
```

For the native check use a new session and the command below once for
each stage in order. Append `--fixture "$sources/testpool_zstd.tar.gz"`
only to the first command. Review the exact image and input first, then
the preceding stopped export before every subsequent stage. Stop on failure.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check "$stage"
```

1. `project-seed` imports Make and creates src, inc and build.
2. `project-source` writes the pinned Makefile, header and main and verifies Make.
3. `project-data` writes the other source, lists both files and checks the depth limit.
4. `project-build` runs ten descendants, measures the large object, archive and
   program, checks output and skips an unchanged target.
5. `project-rebuild` edits one source, checks the three affected recipes,
   installs the result and removes the home program.
6. `project-cold` verifies and runs the installed package after restart.

Each automated stage retains its 360-second total limit. The longer manual
deadline and generation exhaustion are tested separately on the host.

### Offline local package check

Use a new private session. Review the image, source pins and seed command
before launch. Run the command below once per stage, substituting `stage`
in order. Add `--fixture "$sources/testpool_zstd.tar.gz"` only for
`local-seed`. Separately review each exact stopped export before the next
stage. Stop on failure. Each boot has a 360-second total deadline.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check "$stage"
```

1. `local-seed` imports Make.
2. `local-source` verifies Make and writes the Makefile, freq.c and words.h.
3. `local-words` writes words.c.
4. `local-first` writes the first 1144 bytes of bytecount.c.
5. `local-last` appends its remaining 1144 bytes and prepares input.
6. `local-build` checks the five recipes, program size above 16 KiB and formatted output.
7. `local-install` installs both programs, checks duplicate, malformed and
   reserved name refusals, verifies freq and removes both home executables.
8. `local-cold` confirms their absence, lists and verifies the packages,
   runs both, checks the filtered output length and rejects threshold zero.
9. `local-withdraw` rejects removal of Make and recovery of a live package.
   It sends just the first request of `pkg remove freq`, checks the pending
   listing and exits cleanly before deletion.
10. `local-recover` checks the cold pending listing, relinks the home program,
    rejects reinstallation and finishes removal with `pkg recover freq`.
    It rejects repeat recovery, reinstalls and runs `pkg remove freq`.
11. `local-absent` checks the cold listing, rejects verification and launch
    of the removed program and runs both installed bc and home freq.

For #379, use separate read-only observations between stages. Before any
boot, build the five readers below with the same pinned tools and the
compiler image's engine. Set `operation` to the compiler ISO SHA-256. Use
checkpoint 0 after `local-cold`, 1 after `local-withdraw` and 2 after
`local-absent`. Use section `original` at each and `tools` at 0 and 1.

```sh
reader="$work/obs$checkpoint$section"
python3 -B scripts/build-package-removal-observer.py --development \
  --checkpoint "$checkpoint" --section "$section" --operation "$operation" \
  --work "$reader" --base-engine "$image/engine" --support "$base/support" \
  --sdk "$base/sdk/stage/usr" --runtime "$base/runtime" --tools-lock "$tools"
```

After each indicated export, set `parent` to the reviewed SHA-256 of
`$session/export.json` and `report` to that of `$reader/observer.json`.

```sh
python3 -B sys-init/scripts/run-package-readback.py --development "$stage" \
  "$session" --image "$reader" --qemu "$qemu" --firmware "$firmware" \
  --image-report-sha256 "$report" --parent-sha256 "$parent" --section "$section"
```

Each reader uses the READ1 grant and requires an unchanged whole disk after
shutdown. The original projection binds the root, bc record, input and
freq.c bytes. The tools projection compares the complete freq record across
withdrawal. Both check names and record hashes. Stop on any disagreement.

Use `--zig "$zig"` with the development-cc Owner runtime host checks to
exercise the linked SHA-256 implementation. The compiler engine controls
include storage limits and the argument handoff.

### Offline library check

Use a new disposable session and the compiler ISO. Review each command
before launch and stop on failure. Use the exact stopped export for each
subsequent stage. The first boot installs Make. The next three transfer
the pinned example and both halves of the unchanged package source.
The last two check the recipe order, child counts, output, selective
rebuild, unrelated file protection and failed link preservation described
above. The host compiler tests also check lazy extraction, malformed
unused members and deterministic output without executing guest code.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check library-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check library-source
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check library-first
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check library-last
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check library-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check library-rebuild
```

### Offline object check

Use a **new** private session for the six stages below. Review the image
before the first stage and the exact stopped export before each subsequent
stage. Stop on failure. Each stage has the same 360-second total limit.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check object-seed --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check object-prepare
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check object-main
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check object-build
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check object-link
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --with-cc --qemu "$qemu" --check object-rebuild
```

The launcher checks the pinned example files before sending quoted data
through Zsh. The three transfer stages each send fewer than 1900 bytes
including commands to stay within the serial session budget. The first
ends just before the main function and the second appends it. The guest
compiles both objects across boots, restarts, links the saved
objects, counts the bytes in its own program and one object, and rejects
a damaged object and an attempted object execution. After another restart
it checks the saved program, skips an up-to-date target, changes only
the tab width, rebuilds the scanner and relinks. Require the original
result again after the changed one.

## Read-only Make disk

The opt-in AENFS016 image takes bytecount, wc and toybox-dev from the
ISO. Its kernel and package supervisor independently pin one GNU Make
4.4.1 selection. Prepare this image once with the offline prerequisites
above. The ISO build takes no Make fit or archive. Use the separate
[package intake and packing steps](../../pkg-mgr/docs/BINARY-PACKAGE.md#image-independent-gnu-make-intake)
to produce the medium from a registered private root. This works with
a local checkout, without giving the guest a network connection.
The original profiles keep their own boot formats.

```sh
image="$PWD/userland/build/disk-image"
session="$PWD/userland/build/disk-session"
media="$work/media/make.raw"
python3 -B sys-init/scripts/build-development.py "$image" --with-package-disk \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B sys-init/tests/test_development_disk.py
python3 -B pkg-mgr/tests/origins_make_test.py
zig test kernel/arch/x86_64/package_block.zig
zig test --dep contract --dep media --dep baseline \
  -Mroot=tests/native_development_disk.zig -Mcontract=kernel/native_fs_package_import.zig \
  -Mmedia="$media" -Mbaseline="$image/owner/boot-data.bin"
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --development-disk --work "$image/controls" --toolchain "$work/tools.json"
```

Test the actual package logic against bounded storage responses and the
same SHA-256 provider. Use absolute paths and the reviewed Zig and Rust
tools from the build. The tests exercise refused publication, interrupted
writes, changed bytes, and execution staging without the source disk.

```sh
zig build-obj sys-init/prototypes/native-filesystem-session/query_digest.zig \
  -O ReleaseSmall -femit-bin="$image/digest.o"
AETHER_DEVELOPMENT_PIN="$image/owner/development.sha256" \
AETHER_DEVELOPMENT_PREFIX_TEST_DATA="$image/owner/boot-data.bin" \
AETHER_DEVELOPMENT_DISK_TEST_DATA="$media" \
rustc --edition=2021 --cfg fs_development_make --cfg fs_development_disk \
  --test -Dwarnings -Dunsafe_op_in_unsafe_fn -Clink-arg="$image/digest.o" \
  pkg-mgr/tests/development-disk.rs -o "$image/disk-tests"
"$image/disk-tests"
```

### Guest trial gate

Require reviewed inputs, fits and explicit execution approval. Use only
fresh disposable storage. Follow the four checks in the Make procedure
above with `--with-package-disk` in place of `--with-make`. Add
`--package-disk "$media"` **only** for `--check make-install`.
Keep the ISO and exported pool unchanged between boots. Stop after any
failure or uncertain shutdown. Each boot has 360 seconds including cleanup.

The guarded writable fixture is at PCI slot 5. The optional 651-sector
read-only disk is at slot 6. The kernel reads and stops the second device
before handing the supervisor a read-only, non-executable snapshot.
The host launcher holds the package file open and checks its identity and
digest before and after use. QEMU owns the image lock. The launcher test
requires the matching `qemu-io` tool to exercise this read-only open without
starting a guest. The package disk must remain unchanged through shutdown. Only
`pkg import make` publishes the verified candidate. The last check boots
without that disk and must verify the installed object, run the pinned
executable with `--version`, preserve the earlier packages and saved file,
and export cleanly. No hot-plug, general builds, network fetch, installer
changes or release trust are implied. See the
[layout and limits](../../pkg-mgr/docs/DEVELOPMENT-CAPACITY.md#read-only-make-disk-proposal).

## Four configurable Make packages

Use this optional AENFS019 profile to test one registered Make selection
per private pool. The [host preparation](../../pkg-mgr/docs/ORIGINS-CHOICES.md#prepare-four-read-only-make-disks)
produces four disks and a separate table. Review the table independently
and supply its approved SHA-256 as `pins_sha256`. Keep the same offline
prerequisites and trusted tools as the read-only disk profile.

```sh
image="$PWD/userland/build/make-choices"
python3 -B sys-init/scripts/build-development.py "$image" \
  --with-make-choices "$media/pins.bin" --make-choices-sha256 "$pins_sha256" \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
python3 -B pkg-mgr/tests/origins_make_install_test.py
python3 -B sys-init/tests/test_development_choices.py
python3 -B sys-init/tests/test_development_disk.py
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --development-disk --work "$image/controls" --toolchain "$work/tools.json"
zig test kernel/native_make_choices.zig
zig test kernel/arch/x86_64/package_block.zig
zig test --dep elf --dep image -Mroot=tests/native_make_choices.zig \
  -Melf=kernel/native_elf.zig -Mimage="$v_stage/usr/bin/make"
```

Run the Rust controls with the same digest object and compiler as above.
Keep the test concatenation separate from the four read-only disks.

```sh
cat "$media/vanilla.raw" "$media/lean.raw" "$media/docs.raw" \
  "$media/corrected.raw" > "$image/test-data.bin"
AETHER_DEVELOPMENT_PIN="$image/owner/development.sha256" \
AETHER_DEVELOPMENT_PREFIX_TEST_DATA="$image/owner/boot-data.bin" \
AETHER_DEVELOPMENT_DISK_TEST_DATA="$media/vanilla.raw" \
AETHER_MAKE_CHOICES="$media/pins.bin" \
AETHER_MAKE_CHOICES_TEST_DATA="$image/test-data.bin" \
rustc --edition=2021 --cfg fs_development_make --cfg fs_development_disk \
  --cfg fs_development_choices --test -Dwarnings -Dunsafe_op_in_unsafe_fn \
  -Clink-arg="$image/digest.o" pkg-mgr/tests/development-disk.rs -o "$image/choice-tests"
"$image/choice-tests"
```

After linked fit checks, separate review and execution approval, start
with `choice=vanilla`. Repeat for `lean`, `docs` and `corrected` only
after a complete success. Each selection requires a new session directory
and a new writable pool. Use the same ISO throughout. Stop on the first
failure or uncertain shutdown. Keep the existing 360-second boot limit.

```sh
set -eu
session="$work/session-$choice"
qemu="$(command -v qemu-system-x86_64)"
make_boot() {
  python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
    --with-make-choices --qemu "$qemu" --check "$@"
}
make_boot first --fixture "$sources/testpool_zstd.tar.gz"
make_boot install
make_boot make-install --make-choice "$choice" --package-disk "$media/$choice.raw"
make_boot make-cold
```

Only the import boot attaches the read-only disk. The last boot must
report `verified make 4.4.1` followed by the same choice name, run
`/pkg/make --version`, refuse other arguments, recover prior packages
and saved data, and export cleanly. The manual is a pinned
member of the checked object for three selections. This profile adds
no manual reader, recipe builds, arbitrary overlays or installer changes.
