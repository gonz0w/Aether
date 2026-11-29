# Running the package state queries on Aether

This issue17 checkpoint runs the unchanged package manager's
`state.sh list /pkg` and `state.sh files /pkg bytecount` as direct Zsh
sessions. Each uses the original root check, schema, metadata verifier and
view script with the registered native bytecount record. The two queries
share their input set, build work and review.
[Approved composition](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257951388).

Both commands passed from independent cold copies of the same stopped writer
disk. List printed the 25-byte dependency row for bytecount 0.1. Files
printed the complete 218-byte executable and license rows, including each
file's SHA-256 digest, size and mode. Both exited zero with empty stderr.

Each query ran 29 external commands, collected all 46 descendants and used
53 pipe generations across four pipes. The Rust Owner cleaned up the
temporary files, pipes and console holders. Each boot used 207 namespace
requests with zero namespace mutations, reclaimed 48 domains and exported
before the host confirmed shutdown. These queries read a registered fixture.
Importing the actual bundle and running its installed payload remain in issue 18.

## Build inputs

Use the source SDK, runtime and OpenZFS support from
[R1-ZSH-SOURCE](R1-ZSH-SOURCE.md). Build the selected query Zsh, pinned mawk
and nine-command Toybox multicall against that SDK. The
[target utility producer](../../userland/experiments/package-hash-fit/README.md#package-state-query-tool-fit)
records its measured geometry and numeric uid control.

Stage these ten files together for both writers and both readers. Keep their
source bytes identical across all four roles.

| ID | File | Source |
| --- | --- | --- |
| 1 | mawk.elf | Matched target build |
| 2 | .pkg-mgr-root | `pkg-mgr-fixture-v1` followed by LF |
| 3 | world | Empty file |
| 4 | bytecount.tsv | Native bytecount state fixture |
| 5 | toybox.elf | Matched target multicall build |
| 6 | state.sh | pkg-mgr/mk |
| 7 | check-root.sh | pkg-mgr/mk |
| 8 | verify-metadata.sh | pkg-mgr/mk |
| 9 | state-schema.awk | pkg-mgr/mk |
| 10 | state-views.awk | pkg-mgr/mk |

The source builder checks the original script and record hashes. Each
role's source input directory also contains `filesystem.elf`, `owner.bin`,
`zsh.elf` and `helper.elf`. Both ELF names contain the same selected Zsh.
Build the matching engine and Rust Owner using their `--query-inputs`
argument and the roles `query-seed-first`, `query-seed-second`,
`query-list` and `query-files`.

Place an `artifacts.json` beside each role's inputs after reviewing the
complete component fits. It uses schema `aether-r1-source-zsh-v1`, with a
`roles` object containing the selected role's `members` SHA-256 map and
composed `envelope` SHA-256. The image command requires the reviewed hash
of this adjacent lock.

```sh
python3 -B sys-init/scripts/build-persistent-zsh.py "$role" "$image_work" \
  --source-inputs "$role_inputs" --source-artifact-lock-sha256 "$reviewed_lock_sha" \
  --zig "$zig" --rustc "$rustc" --xorriso "$xorriso"
```

The selected `native-package-query` build uses the `AENFS011` outer envelope
and the existing `AENMX011` nested application envelope. Its `AEPQ0001`
reference has a 1024-byte header with ten 64-byte member rows. Each row binds
ID, permissions, byte length, offset and SHA-256. The first writer embeds
members1–4 and creates the six directories. The second embeds members5–10.
Readers receive the descriptor alone and load the actual persisted files.
A canonical descriptor identity binds all four roles to the same input set.

Only this selector admits the fifth existing application partition and
Owner-mediated Zsh re-entry for the two checking scripts. The checked
512-byte argument record carries 20 argv offsets, ten environment offsets
and 384 bytes of NUL-terminated strings. Root application admission wraps
that record in `AENAP003`. The existing eager loader receives verified
executable cache bytes from the Rust Owner.

The Owner has at most192 backing pages. Its cold mappings contain the two
verified executables, the remaining file bytes, one read-only descriptor,
the existing runtime region and workspace, and the guarded stack. Each
writer maps its reference without the cold caches. Each boot has at most
256 namespace requests, including its export and shutdown obligations.

## Run the four roles

Run the first writer with a fresh private session, the reviewed image and
the pinned disposable fixture.

```sh
python3 -B sys-init/scripts/run-package-query.py seed-first "$session" \
  --fixture "$fixture" --image "$first_image" \
  --image-report-sha256 "$first_report_sha" --qemu "$qemu" --firmware "$firmware"
```

Continue only from its passed result, confirmed export and known host stop.
The second writer uses the same session and original stopped disk.

```sh
python3 -B sys-init/scripts/run-package-query.py seed-second "$session" \
  --image "$second_image" --image-report-sha256 "$second_report_sha" \
  --qemu "$qemu" --firmware "$firmware"
```

Each cold query runs from its own sparse copy of the completed second-writer
disk. The runner validates the original disk hash and stopped lineage before
creating the copy. The other query also starts from that completed writer.

```sh
python3 -B sys-init/scripts/run-package-query.py list "$session" \
  --image "$list_image" --image-report-sha256 "$list_report_sha" \
  --qemu "$qemu" --firmware "$firmware"
python3 -B sys-init/scripts/run-package-query.py files "$session" \
  --image "$files_image" --image-report-sha256 "$files_report_sha" \
  --qemu "$qemu" --firmware "$firmware"
```

The matched 272,232-byte mawk and 211,520-byte Toybox require 79 and 76 writer mutations. Both writers
must satisfy the existing80-effect ceiling and reference bound. The readers
must report zero filesystem mutations. Their private volatile scratch
contains at most six files and is discarded at session cleanup. The runner
checks complete output, all29 executable commits, generation-bound ancestry,
normal terminal/reclaim pairs, finite pipe generations, final halt/export
ordering and confirmed process-group stop. A failed phase retains its
attempt and result and stops the cohort.

## Focused host checks

Run from the repository root.

```sh
python3 -B -m unittest discover -s tests -p test_native_package_query.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_query_payload.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_query_image.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_query_run.py -v
```

The four checks cover the kernel admission path, manifest, image assembly
and serial transcript. The file and process checks take the same tools lock
used by the source build and a fresh evidence directory for each command.

```sh
fs=userland/experiments/filesystem-service
python3 -B "$fs/query-file-controls.py" --tools-lock "$tools_lock" --evidence "$file_evidence"
python3 -B "$fs/query-process-controls.py" --legacy --tools-lock "$tools_lock" --evidence "$process_evidence"
python3 -B sys-init/scripts/build-r1-zsh-owner.py query-list --host-tests \
  --work "$owner_work" --zig "$zig" --rustc "$rustc"
for role in query-seed-first query-list; do
  python3 -B sys-init/scripts/build-r1-zsh-owner.py "$role" --runtime-host-tests \
    --work "$checks/$role" --rustc "$rustc"
done
```

The Owner checks exercise directory enumeration, complete content verification,
shared offsets, append and the open-directory cleanup sequence used by Toybox. The runtime checks cover
request accounting and phase-specific access to directory contents.
The matched native cohort establishes
actual process scheduling, workload fit and shutdown. Full native package
import, verification, bytecount execution and reboot remain in issue18.
Broader full-root coverage remains in issue141.
