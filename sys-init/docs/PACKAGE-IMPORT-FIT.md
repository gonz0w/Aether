# Native bytecount import fit

The selected profile supports one direct command under a fresh Rust filesystem
Owner. The importer and cold validation use the pinned package scripts. The
approved limits cover nine applications, seven pipes, a fixed 64 MiB native
pool and a 1,152-byte launch record. [Issue 18 design and decision](https://github.com/gonz0w/Aether/issues/18#issuecomment-7259709925)

From the system root, use the existing pinned SDK, tool lock and offline
archives. The source builds and host controls do not start a guest.

```sh
python3 -B -m unittest discover -s tests -p test_native_package_import.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_import_image.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_import_run.py -v
python3 -B sys-init/scripts/build-r1-zsh-owner.py import-fit --runtime-host-tests \
  --work "$work/import-controls" --rustc "$rustc"
python3 -B userland/experiments/filesystem-service/r1-zsh-source.py --import-only \
  --sdk "$sdk" --sources "$sources" --tools-lock "$tools" --out-dir "$work/import-zsh"
python3 -B userland/experiments/awk-reference/build-native.py --import \
  --sdk "$sdk" --archive "$mawk_archive" --tools-lock "$tools" --out-dir "$work/import-mawk"
python3 -B userland/experiments/package-hash-fit/build.py --profile state-import \
  --sdk "$sdk" --archive "$toybox_archive" --tools-lock "$tools" --work "$work/import-toybox"
```

The AEPQ0002 reference carries 19 source members. The three seed roles publish
mawk and the base directories, Toybox, then the pinned scripts, bundle and
input. The workspace needs all 19 original filenames from
`package_import_payload.py`. The independently checked bundle descriptor and
target digests are required by the Rust Owner builder.

```sh
python3 -B sys-init/scripts/build-r1-zsh-owner.py "$role" --import-inputs "$assets" \
  --import-descriptor-sha256 "$descriptor_sha" --import-target-sha256 "$target_sha" \
  --work "$owner_work" --rustc "$rustc" --linker "$lld" --objcopy "$objcopy" \
  --objdump "$objdump" --zig "$zig"
```

The persistent backend checks both live parent directories and the exact source
object before a rename. Package publication performs the stage and record moves
separately. Crash recovery can therefore encounter an unregistered stage.
The focused control entry point is described in the [filesystem service
README](../../userland/experiments/filesystem-service/README.md).

The source image builder binds each phase to an adjacent reviewed `artifacts.json`
whose member hashes cover the same 19 files plus that phase's engine, Owner and
Zsh. It verifies the two independent bundle pins and the composed envelope
digest. After matching and reviewing the component fits, its arguments are
`build-persistent-zsh.py "$role" "$image_work" --source-inputs "$role_inputs"`
along with the reviewed `--source-artifact-lock-sha256`, both import bundle pins,
and the pinned `--zig`, `--rustc` and `--xorriso` tools.

The guarded `run-package-import.py` runner uses one original disposable disk.
After the three seed stages it selects import, list, files, verify and run in
that order. The `reboot-import-list`, `reboot-import-files`,
`reboot-import-verify` and `reboot-import-run` stages reuse the matching source
images on the stopped disk. Each stage requires a passing predecessor, matching
input identity, confirmed export and host stop, and the previous whole-disk
hash. The first run creates and writes `/pkg/output`. The repeated run checks the
held two-byte preimage and writes exactly `6` plus LF at offset zero.

With the measured target inputs, initial verification takes 216 namespace
requests before the replacement-path absence check. The current Owner must
make at least 586 requests for cold startup, creation and the other required
mutations. That excludes ordinary reads, directory scans, extra lease opens,
final byte checks and export. Phase 4 may use up to 512 attempted requests
including the existing shutdown reserve. Other roles retain 256.
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260161481)

The integrated import Owner source linked with a 130,896-byte RX segment
against the 126,976-byte limit. With the matched caches it needs 200 Owner
pages against 192. The integrated stack remains open after smaller fixed
frames were reworked. The reader phases also need complete request fits.
Complete the matching checks before selecting a guest run.
