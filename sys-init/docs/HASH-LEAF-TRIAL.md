# Native hash-leaf trial

Issues [17](https://github.com/gonz0w/Aether/issues/17) and
[18](https://github.com/gonz0w/Aether/issues/18) select one source-built
seed/cold experiment. Cold runs the unchanged `verify-metadata.sh hash-file
/pkg/input` through noninteractive Zsh, with Owner-held read-only inputs and
bounded shell descendants and pipes.

## Verified cold boot

Zsh ran the persisted `dirname` and `sha256sum` tools once each and returned
0. The script printed the SHA-256 of the six bytes `abcdef` followed by LF.
The Owner checked all 65 stdout bytes and observed empty stderr.

| Observation | Seed | Cold |
| --- | ---: | ---: |
| Namespace requests | 70 | 137 |
| Filesystem mutations | 58 | 0 |
| Reclaimed domains | 1 | 6 |
| Elapsed seconds | 128.65 | 37.44 |

Cold boot used the disk exported by the stopped seed. Four descendants exited
normally and their parents reaped them. The shell used two pipe objects across
five creations. Both stages exported the filesystem and halted, and the host
confirmed QEMU had stopped. The broader utility closure and the native package
import remain open. [Trial result](https://github.com/gonz0w/Aether/issues/17#issuecomment-7256884844).

## Build matched inputs

Use the pinned tools, offline sources, guarded SDK, runtime and OpenZFS support
from [R1-ZSH-SOURCE.md](R1-ZSH-SOURCE.md). From the repository root, use a fresh
`work` under `userland/build/hash-leaf` and the same tools lock and SDK for all
inputs. Build source Zsh and both pinned Toybox tools:

```sh
python3 -B userland/experiments/filesystem-service/r1-zsh-source.py \
  --hash-leaf-only --sdk "$work/sdk" --sources "$sources" \
  --tools-lock "$work/tools.json" --out-dir "$work/apps"
python3 -B userland/experiments/package-hash-fit/build.py \
  --profile hash-leaf --sdk "$work/sdk" --archive "$toybox_archive" \
  --tools-lock "$work/tools.json" --work "$work/tools"
```

Select the built `dirname` and `sha256sum` ELF paths as `dirname_elf` and
`sha256sum_elf`. Each must fit the 96 KiB intake. Build matched engines and
Owners with the same tool bytes:

```sh
for role in hash-seed hash-cold; do
  python3 -B scripts/r1_openzfs_engine.py "$role" --work "$work/engine-$role" \
    --support "$work/support" --sdk "$work/sdk/stage/usr" \
    --runtime "$work/runtime" --toolchain "$work/tools.json" \
    --hash-dirname "$dirname_elf" --hash-sha256sum "$sha256sum_elf"
  python3 -B sys-init/scripts/build-r1-zsh-owner.py "$role" --work "$work/owner-$role" \
    --rustc "$rust_root/bin/rustc" --linker "$lld" \
    --objcopy "$llvm_bin/llvm-objcopy" --objdump "$llvm_bin/llvm-objdump" \
    --dirname "$dirname_elf" --sha256sum "$sha256sum_elf"
done
```

For each role prepare a fresh source-input directory containing exactly
`zsh.elf`, `helper.elf`, `owner.bin`, `filesystem.elf`, `verify-metadata.sh`,
`dirname.elf`, and `sha256sum.elf`. Both Zsh members are the same
`$work/apps/hash-zsh.elf`; use the matching role's Owner and engine, the tracked
`pkg-mgr/mk/verify-metadata.sh`, and the two matched tools. The image builder
derives the canonical boot reference from the script, tools and literal
`abcdef`. It checks the role's source artifact lock; update and review that lock
against final matched artifacts before image admission. Then build each image:

```sh
for role in hash-seed hash-cold; do
  python3 -B sys-init/scripts/build-persistent-zsh.py "$role" "$work/image-$role" \
    --source-inputs "$work/inputs-$role" --zig "$zig" \
    --rustc "$rust_root/bin/rustc" --xorriso "$xorriso"
done
```

The approved bounds include 128 Owner backing pages, 124 KiB RX, 12 KiB stack,
at most 59 read-only input pages, a 96 KiB snapshot and 256 namespace requests.
The seed ledger is derived from the final tool sizes and must be at most 67
mutations; cold permits none. Fresh affected fits and separate review precede
the cohort. Stop and replan if a required bound fails.

The [approved seed-only timing amendment](https://github.com/gonz0w/Aether/issues/17#issuecomment-7109133532)
keeps engine readiness, its `/pkg` bootstrap creation and both validated greetings
under absolute tick6000. A fresh observation must pass that outgoing deadline
before the remaining57 ordered seed mutations use absolute tick24000. After
seed success, a fresh observation checked against24000 sets finish/export to
`min(observed_tick + 6000, 30000)`. These are absolute boundaries from the same
clock origin; expired phases cannot be extended and counters are never reset.
Cold startup6000/dispatch24000/finish and all host limits remain unchanged.

The hash-only Zsh build keeps AUTOCD's scratch buffer in its own function
frame. The builder reports the nested command, lookup and execution frames.
The 64 KiB stack mapping gives 48 KiB below the initial stack pointer. The
static frame check and guarded cold workload together qualify this use.

## Guarded cohort

After review and image admission, use each image report's SHA-256 as its pin.
The fixture is the pinned test pool described in the source guide:

```sh
python3 -B sys-init/scripts/run-hash-leaf.py seed "$work/session" \
  --image "$work/image-hash-seed" --image-report-sha256 "$seed_report_pin" \
  --qemu "$qemu" --firmware "$PWD/.deps/firmware" \
  --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-hash-leaf.py cold "$work/session" \
  --image "$work/image-hash-cold" --image-report-sha256 "$cold_report_pin" \
  --qemu "$qemu" --firmware "$PWD/.deps/firmware"
```

Each stage is single use; cold requires the successful seed receipt and stopped
media identity. Stop at the first unexpected result and preserve compact failure
evidence. Seed admits no shell and reports `root_status=unused`. Cold requires
root exit zero, the exact SHA-256 of `abcdef` followed by LF, zero mutations,
and terminal observation and reclaim of every cumulative descendant generation.
Both require export, halt and confirmed host cleanup; the runner rejects panic
and incomplete capture. The kernel prints `NATIVE init halted` before its final
`AETHER NATIVE BLOCK PASS`, after checking worker/channel and device closure.
The Owner verifies export before engine reclaim and its summary. The
`aether-hash-leaf-result-v1` observation records
role, reference hash, request and mutation counts, descendants, reclaims,
export and digest verification. Retain compact commands, identities, results
and short failures; remove owned generated images, disks and build outputs after
the run under the existing retention rules.

The successful Owner also emits one `AETHER HASH TRACE v=1` row before its
summary. It contains at most153 ordered three-byte records encoded as lowercase
hex: `(1,parent_pid,child_pid)` for actual fork, `(2,pid,tool_id)` for committed
exec (2 dirname,3 sha256sum), `(3,pid,object*16+generation)` for actual pipe
creation, and `(4,parent_pid,child_pid)` for confirmed reap. These are PIDs and
closed indices, never capabilities. The bound follows the existing45 possible
descendant lifetimes and18 pipe creations. Seed has no events. The cold observer
checks the full parent/role sequence against kernel terminal generations,
complete reaping, both tools, at most four live applications, and each pipe's
actual creation/reuse count. A missing or inconsistent trace fails the trial.

Root uses the existing admitted-app `0x2300a` route and320-byte `AENAP002`
record, with the live engine and held Owner namespace endpoints. Authentication
has already used those endpoints, so the hash-only preflight permits their
history after both queues drain; it retains live counterpart, holder, generation,
direction, distinct-object and open checks. Process endpoints must be pristine.
Only process endpoints transfer to Root; namespace custody stays in the Owner.
The file-exec profile's generic-launch denial remains in place.

With the 70,608-byte `dirname` and 83,392-byte `sha256sum`, seed has 58 semantic mutations, including
the engine-local `/pkg` creation. Its Owner phase ledger is70 namespace RPCs:
57 remaining effects,6 held-reference lookups and7 shutdown calls. Cold initial
authentication costs77 RPCs; fresh dirname/SHA snapshots add24/27. Input reads
and consumed shell metadata operations are counted during the guarded trial.
Every ordinary request funds the7-call shutdown reserve within256; no fork or
exec resets that count. These source-derived costs are not a measured peak.

On failure, containment may emit `AETHER HASH FAIL v=1` with the original
error (`c`), phase (`p`), last observed tick (`t`), attempted namespace requests
(`n`) and remaining ordinary credits (`b`). The at-most96-byte record uses only
spare prepaid cleanup credits after engine/peer cleanup; console close and fault
retain their credits. Each short serial chunk gets one attempt, so a missing or
partial record never establishes successful cleanup. No timer is extended to
produce diagnostics. Failed media without confirmed export cannot supply cold
readback, even when host termination is known.

In the one-off dirname diagnostic, the first three-byte write to pipe
selector 6 returned EPIPE. No bytes reached the reader. The corrected
wait-flag handling preserved the tool's genuine exit status of 1.
[Cold diagnostic result](https://github.com/gonz0w/Aether/issues/17#issuecomment-7116275718).

With the pipe read corrected, the persisted `dirname` exited 0. Zsh then
stalled during command substitution, before `sha256sum`. The Aether profile
returns ENOSYS for the PID probe in upstream Zsh's wait loop. The host
confirmed guest termination and all four domains were reclaimed.
[Cold wait result](https://github.com/gonz0w/Aether/issues/17#issuecomment-7116677758).

## Focused controls

Run the affected kernel `tests/test_native_package_hash.py`, image and runner
controls in `sys-init/tests/test_hash_leaf_image.py` and
`sys-init/tests/test_hash_leaf_run.py`, and engine profile controls in
`userland/experiments/filesystem-service/home_engine_build_tests.py`. Run the
consumer controls with the pinned rustc and tools lock as documented in
[HASH-LEAF.md](../../userland/experiments/filesystem-service/HASH-LEAF.md).
These checks do not replace final target fits, the native cohort or its review.
