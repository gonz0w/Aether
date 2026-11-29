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

Phase 4 needs at least 592 namespace requests for startup, necessary mutation
work and shutdown. Adding the first pass of each required Find scan raises the
current source-derived floor to 1,048. Ordinary reads, stats and further
directory requests are additional. Verify has a partial floor of 332
including its first state and stage scans and shutdown. Read-only phases
reuse complete directory snapshots and load the verified installed record
into the otherwise unused binary.sh cache while the session holds the disk
read-only.

The approved diagnostic uses 8,192 requests and 512 KiB of host stdout
capture for import, 2,048 requests and 128 KiB for verify, and 512 requests
for list and files. Seed and installed bytecount run stay at 256 requests.
Remaining stages retain 64 KiB of stdout capture. The guest deadlines,
mutation limits and six-request shutdown reserve apply to every stage.
[Diagnostic approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7261028340)

The closed import profile allows 132 KiB of Owner RX and 208 Owner pages
within the existing 64 MiB pool. The approved 16 KiB stack leaves 16,376
usable bytes at the existing stack top. The matched importer and verify Owners
link at 129,968 RX bytes and 30,776 Runtime bytes, and both pass the linked
14,472-byte stack audit. Reviewed offline sizing and an exact run disposition
precede the approved bounded diagnostic approach for namespace usage and timing.
[Code and backing approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260732791)
[Stack approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260859289)
[Evidence approach](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260937662)

On an import-profile dispatch failure with EPIPE, the Owner can append a
16-byte ASCII observation after its existing failure row using one spare
cleanup credit. The last field, N plus two hexadecimal digits, names the
last counted namespace request header. Zero means none. Body frames keep
the header's opcode. A peer observation gives the slot, transfer direction
and cached request family (F for FILE, S for stream, X for exec, K for fork,
C for child-ready, ? for an incomplete header). The next two digits hold the
low opcode byte for FILE or stream requests. A startup write can have no
cached request. FS xport and FS reply distinguish a filesystem transport
error from a remote error. An untraced EPIPE has no recorded source.
Short diagnostic output leaves the original failure and cleanup in force.
