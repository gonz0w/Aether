# Native bytecount import fit

The selected profile supports one direct command under a fresh Rust filesystem
Owner. The importer and cold validation use the pinned package scripts. The
approved limits cover nine applications, seven pipes, a fixed 64 MiB native
pool and a 1,152-byte launch record. [Issue 18 design and decision](https://github.com/gonz0w/Aether/issues/18#issuecomment-7259709925)

For both installed runs, the root shell redirects bytecount's input and output
and follows the command with `exit $?`. This keeps Zsh from replacing the
shell with its final command and passes the child's status back to the Owner.
Only a child can exec. The import startup check accepts this exact command.

The installed executable uses the Owner's separate 48 KiB cache at `0x9c0000`.
Only the import profile can pass this address to the kernel. The kernel requires
the exact mapped length for phase 8. The import and query `--runtime-host-tests`
exercise the Owner call and check that invalid spans never reach the kernel.

From the system root, use the existing pinned SDK, tool lock and offline
archives. The source builds and host controls do not start a guest.

```sh
python3 -B -m unittest discover -s tests -p test_native_package_import.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_import_image.py -v
python3 -B -m unittest discover -s sys-init/tests -p test_package_import_run.py -v
python3 -B sys-init/scripts/build-r1-zsh-owner.py import-fit --runtime-host-tests \
  --work "$work/import-controls" --rustc "$rustc"
python3 -B sys-init/scripts/build-r1-zsh-owner.py import-fit --host-tests \
  --work "$work/import-file-controls" --rustc "$rustc" --zig "$zig"
python3 -B userland/experiments/filesystem-service/r1-zsh-source.py --import-only \
  --sdk "$sdk" --sources "$sources" --tools-lock "$tools" --out-dir "$work/import-zsh"
python3 -B userland/experiments/awk-reference/build-native.py --import \
  --sdk "$sdk" --archive "$mawk_archive" --tools-lock "$tools" --out-dir "$work/import-mawk"
python3 -B userland/experiments/package-hash-fit/build.py --profile state-import \
  --sdk "$sdk" --archive "$toybox_archive" --tools-lock "$tools" --work "$work/import-toybox"
```

### Rebuild the scripted bytecount input set

The earlier `--bytecount-only` command selects the 42,904-byte fixture.
For the scripted import role, use the dedicated offline builder after the
Zsh, mawk and Toybox builds above. It selects the query/import FILE providers,
links the unchanged bytecount source against the original SDK, and strips only
the linked ELF. Set `mawk` to the import builder's `mawk.elf` and `toybox`
to `state-import/state-import.stripped.elf`. Work and output directories must
be fresh, separate physical paths with existing parents.

```sh
python3 -B sys-init/scripts/build-package-import-inputs.py \
  --sdk "$sdk" --tools-lock "$tools" --mawk "$mawk" --toybox "$toybox" \
  --work "$work/import-bytecount" --out-dir "$work/import-inputs"
python3 -B -m unittest discover -s sys-init/tests -p test_package_import_inputs.py -v
```

The builder pins the current SDK receipt, tool lock, source, template, license,
mawk and Toybox. The selected bytecount is 27,632 bytes with SHA-256
`186e9a58ec814d85a70b6decbf2086f6dcab93bba80c75e6dc0390710e318d93`.
The historical #18 installed ELF was 27,728 bytes with a different digest.
Both require seven 4 KiB payload chunks. This builder selects the current
artifact and leaves the earlier fixture intact.

The output directory contains exactly the 19 input members. The builder
recomputes the v2 record's manifest and build fingerprints and produces a
native target record and descriptor. Their independent SHA-256 pins are
printed after successful host checks and retained in `WORK/inputs.json`.
Use these reviewed pins for the Owner and image builders below. The helper
checks all eight reference phases against the existing size and mutation
bounds before staging. It then runs real host `native-import`, package
verification and removal preflight on its own private root. That executable
is an Aether input and is never executed on the host.

Each tool run has a 180-second and 4 MiB output bound within a 300-second
whole build budget. `WORK/commands.json`, numbered tool logs and the compact
input receipt identify the build. Preserve a failed work directory for
inspection. After the selected checks, retain compact receipts and remove
inactive owned build intermediates under the repository retention policy.
These checks establish host admission and reference fit. Linked Owner fits,
guest execution, deletion authority and restart recovery require their own
evidence.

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

For a fresh non-boot lease, path metadata and verified-file checks reuse the
complete metadata reply that just validated that same held object's identity.
They perform no intervening persistent mutation and keep the existing close and
failure ordering. Caller-held files and permanent boot directories still make a
fresh metadata request. The receipt is copied directly into the caller's current
result buffer; it is not an object, path or handle cache.

Each qualifying call removes one namespace opcode12 request and its four64-byte
frames: the header, reply and two padded metadata body frames. At full16-byte
transfers this removes16 successful transfers, or32 ordinary observation/transfer
credits. Read, EOF, hash, identity and final-close checks remain. This is an exact
per-call wire reduction, not a measured whole-import saving or completion claim.
The `--host-tests` command above exercises actual import Source/Client code,
including its other compiled test cases, with controlled disk replies and the
real digest implementation. It checks exact request order/count, repeat-call
freshness, held/boot leases, malformed metadata, identity and final-close errors.
The existing query-list `--host-tests` command checks the unchanged query profile.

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

In phases 4 through 8 the [pending transaction check](../../userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md#scripted-command-admission)
adds two requests on success. Opcode 15 lists the held package root into
the existing 4 KiB buffer. Opcode 12 rechecks its identity and metadata.
The import host tests cover both requests and refusal before payload access.
The limits below are unchanged. Full native fit and timing on this revision
still require measurement.

Phase 4 needs at least 594 namespace requests for startup, necessary mutation
work and shutdown. Adding the first pass of each required Find scan raises the
current source-derived floor to 1,050. Ordinary reads, stats and further
directory requests are additional. Verify has a partial floor of 334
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

Only the phase 4 importer waits for namespace transport progress through the
existing event park under its original absolute deadline. It preserves the
sequence observed before the transfer that returned EAGAIN, so an event between
that transfer and park registration causes an immediate recheck. Unrelated or
spurious events are hints; the original framed transfer must still complete.
Partial frames, errors and deadline expiry keep their existing behavior. Other
import phases, query/hash profiles and peer waits retain their existing yield
path. The `import-fit --runtime-host-tests` command above checks both transfer
directions, the event race, delayed and partial progress, deadline and budget
refusals, malformed observations and phase isolation using controlled kernel
leaves. These host counts do not establish native timing or complete import fit.

Only the `import` stage adds host receipt timing to its transport record. The
`uart_host_timing` object uses schema `aether-import-uart-host-timing-v1`, with
`fields` equal to `["line_start", "line_end", "elapsed_us"]` and `units` equal
to `["bytes", "bytes", "microseconds"]`. Each `events` row holds those three
integers. Offsets select the original half-open byte range in `uart.bin`,
including LF; the line itself identifies admission, terminal or cleanup.
`clock` is `host-monotonic-elapsed`, `origin` is `capture-start`, and `timestamp`
is `read-completing-line`. The timestamp belongs to the host read that receives
the line's LF. Lines completed in one read share a timestamp, including during
stop/drain. Host scheduling and buffering are included; these are not guest
execution times.

The parser recognizes the existing `NATIVE MEMORY admitted slot=`,
`NATIVE terminal slot=` and `NATIVE CLEANUP v=1 slot=` prefixes. It scans only
newly retained stdout bytes and stores offsets rather than another UART copy.
The existing stdout byte cap also bounds the event count. A cap-cut or
unterminated line has no event; `stdout_truncated` records stdout overflow and
`last_complete_line_offset` identifies the retained complete-line extent.
Prefix timing is diagnostic and does not validate the line. The exact UART,
its digest, deadlines, capture limits and all success/failure acceptance checks
remain unchanged. Seeds, list, files, verify, installed execution and other
runner profiles do not enable timing. The focused `test_package_import_run.py`
command above checks split reads, actual stop/drain, truncation, role isolation
and the maximum event count under the existing capture cap, without a guest.
[Host timing discussion](https://github.com/gonz0w/Aether/issues/18#issuecomment-7264699182)

The closed import profile allows 132 KiB of Owner RX and 208 Owner pages
within the existing 64 MiB pool. The approved 16 KiB stack leaves 16,376
usable bytes at the existing stack top. The matched importer and verify Owners
link at 129,968 RX bytes and 30,776 Runtime bytes, and both pass the linked
14,472-byte stack audit. Reviewed offline sizing and an exact run disposition
precede the approved bounded diagnostic approach for namespace usage and timing.
[Code and backing approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260732791)
[Stack approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260859289)
[Evidence approach](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260937662)

On an import-profile EPIPE failure or a dispatch EIO (−5), the Owner can append a
16-byte ASCII observation after its existing failure row using one spare
cleanup credit. The last field, N plus two hexadecimal digits, names the
last counted namespace request header. Zero means none. Body frames keep
the header's opcode. A peer observation gives the slot, transfer direction
and cached request family (F for FILE, S for stream, X for exec, K for fork,
C for child-ready, ? for an incomplete header). The next two digits hold the
low opcode byte for FILE or stream requests. A startup write can have no
cached request. FS xport and FS reply distinguish a filesystem transport
error from a remote error. An untraced row identifies the last counted opcode
without identifying which component produced the error.
Short diagnostic output leaves the original failure and cleanup in force.

For phase4 dispatch EIO, a recorded namespace opcode11 (RemoveDirectory) attempt
uses that same optional16-byte slot for `N1 `, twelve lowercase hexadecimal
digits, and LF. Decode the digits into six bytes. Bytes0–3 hold the raw signed32
reply status, little endian. Byte4 contains these bit flags:

- Bit0: this op11 is still the last counted namespace header; clear means historical.
- Bit1: an op11 attempt was recorded.
- Bit2: its first receive completed the64-byte frame.
- Bit3: the complete frame matches AF09 magic, request epoch, zero reply token
  and zero reserved word7. This checks structure only.
- Bit4: the raw status fits signed32 and bytes0–3 are available.
- Bit5: the complete reply has a nonzero assigned TXG.
- Bit6: the complete reply has a nonzero staged-byte length.
- Bit7: the first receive was attempted.

Byte5 is the raw mutation-state value;255 means255 or greater. Interpret status,
state and header flags only when bit2 is set, and status only when bit4 is set.
Flags3 mark an admitted request without a receive attempt; flags131 mark an
incomplete receive. For example, `N1 e4ffffff9f00` plus LF records a structurally
valid, complete unassigned −28 reply for the latest namespace header. These are
raw header observations. The existing Client still validates semantic status,
state, TXG and byte relationships and can retire on a malformed reply. No
replay or continued admission follows from this record.

A new op11 resets the observation. A different counted header marks it historical;
body frames do neither. It freezes before containment and survives Client close.
It does not identify a FILE path or claim to be the terminal cause. Other phases,
successful runs and EPIPE retain their existing output. No additional serial
call, authority, credit, mapping or timing allowance is introduced. The existing
`import-fit --runtime-host-tests` command checks actual Namespace framing and
Client validation/retirement, split and incomplete replies, stale/wrong headers,
raw wide fields, historical/current attribution, phase/freeze gates and bounded
failure output. Its extra direct Client link applies only to this host test.

The phase4 engine emits D9 version2 only when its last named operation was a
dispatched RemoveDirectory with a preserved policy result. Byte4 is the engine's
actual mutation-attempt count. Byte5 records0 for success,1 WriteLimit,2 Full,
3 Denied,4 Backend,5 WriteFailed,6 Uncertain or7 other. Bytes6–7 contain the full
bounded request count as little-endian unsigned16. D9 stop, flags, errno, opcode
and reply offsets retain their existing meanings. Other requests and roles use
version1. Decode only fields whose complete bytes were received; a short prefix
cannot supply the later errno/opcode/reply fields. Engine attempts and the Owner's
successful nonzero-TXG mutation count are different quantities.

Phase 4 can also append a credit observation after a failure, using only spare
prepaid serial calls and the existing 112-byte aggregate diagnostic ceiling.
The first timeout observed in the instrumented Budget/event, channel-transfer,
Runtime control/receipt, Files-return, Namespace framed-return or final-run
boundary is retained. This is not necessarily the terminal cause: a caller can
handle a timeout or translate it into a different error. Direct copy, exec and
serial results handled inside child replies are not universally instrumented.
The original failure row remains authoritative for the final errno and remaining
ordinary credits. Successful runs and other phases emit no credit record.

A complete record is exactly 31 ASCII bytes: `CR1 <origin> <data>` plus LF.
`data` has 24 characters from `ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/`.
It encodes these seven unsigned 20-bit charged-credit counts in order:

1. Namespace transfers returning a positive count within the borrowed slice.
2. Namespace transfers without such progress, including preflight refusal,
   EAGAIN, EOF, other errors and oversized results.
3. Namespace event waits, including their observation and park debit.
4. Peer transfers returning a positive count within the borrowed slice.
5. Peer transfer/poll attempts without such progress, including preflight
   refusal, EAGAIN, EOF, other errors and oversized results.
6. Peer waits/yields, including their observation debit.
7. Runtime control/receipt calls and dispatch observations/parks.

Counts measure successful ordinary-credit debits, not calls or payload bytes.
Each transfer category includes its preceding observation debit; a refusal after
that debit still contributes one. The fields cover disjoint synchronous leaves,
so nested namespace work is not also charged as a peer poll. The remaining
category is `(999988 - b) - sum(fields)`, where `b` is the original failure row's
remaining ordinary credits. It includes endpoint prepayments and other work.
No prepaid cleanup credit is counted again. Counters freeze before containment.

Pack each field least significant bit first, concatenate the seven 20-bit
fields, and map successive six-bit groups to the alphabet above, low bit first.
The final character's upper four bits are zero. There is no `=` padding or
sentinel. A decoder must reject incomplete records, wrong length/alphabet,
nonzero unused bits or a sum exceeding `999988 - b`.

Origins identify the first instrumented boundary returning or detecting -110:
`C` is insufficient ordinary credits; `O` is a raw event observation result;
`D` is the local deadline check after a successful observation; `K` is a raw
kernel park result; `W` is the local deadline check after a successful park;
`I` is an inherited failed Budget. `F` is a forwarded transfer/control/Files
result or an otherwise untagged final-run boundary, with no inferred lower
cause. `P` is Namespace framed-loop poll exhaustion: every -110 from its
transfer/wait leaves is observed first, so an otherwise untagged framed -110
identifies that loop bound. Error auxiliary registers are never observations.

With only one spare serial call, the Owner emits the six-byte origin-only
record `CR0 <origin>` plus LF. It contains no counts. With no spare call, or
insufficient remaining byte capacity, it omits the credit record. Existing
EPIPE/dispatch-EIO IO rows take priority. Each chunk is attempted once, with no
observation, wait or retry; short, erroneous or unknown serial results stop the
optional output. Mandatory console-close and fault credits remain reserved.
The existing `import-fit --runtime-host-tests` command checks charge partition,
partial preflight refusal, all origin boundaries, framing-loop exhaustion,
encoding, fallback and output failures. Host checks do not establish native
credit demand, timing, export or import completion.

The import-profile regular-file provider joins two nonempty spans totaling at most 96
bytes within one guarded write. It rechecks their captured lengths, exact total
and disjoint valid ranges after guard entry. Larger writes keep their borrowed
4096-byte prefix; stream/TTY writes keep16-byte behavior. Known partial results
remain musl's responsibility, and unknown results do not permit replay.

An actual-source host control of the pinned mawk string-output branch and musl
stdout/overflow/write path, with the real FILE adapter and current package data,
found three writes each for manifest208 bytes, build metadata689 bytes and modes77
bytes: buffered first-line prefix, separate newline, then final flush. The first
lines are95,18 and29 bytes. The bounded join changes those three-write sequences
to two writes with identical contents. That saves three FILE requests in the host
control. The original lower bound of 73 effects omitted six writes from the three
mawk outputs and two explicit Zsh flushes. Accounting for these raises the lower
bound to 81 before the change and 78 after it. The actual workload must still
finish within the 80-attempt limit on Aether. The filesystem README documents
`query-file-controls.py --musl-source PATH` for checking the provider's handling
of writes and its other profiles. Separate linked fits and native evidence
qualify the workload.

## Sealed removal

The [scripted removal role](../../pkg-mgr/docs/REMOVAL.md#scripted-native-role)
uses the same independently pinned 19 members. Its private request selects
the transaction when building the binaries. The phase 4 image envelope
remains unchanged. The controller starts only the filesystem engine, sends
the exact request digest and checks the returned intent digest, checkpoint
and counted backend calls. The completion line follows export, normal engine
termination, channel closure and reclaim. An incomplete exchange grants no
continuation.

From the repository root, check the store policy with the actual staged
members. Use fresh output directories for the backend control.

```sh
rustc --edition=2021 -Dwarnings --test pkg-mgr/tests/removal.rs -o "$work/transaction-tests"
AETHER_REMOVAL_FIXTURE="$assets" "$work/transaction-tests" --test-threads=1
python3 -B userland/experiments/filesystem-service/removal-backend-controls.py \
  --tools-lock "$tools" --base "$base" --work "$work/cleanup" --evidence "$evidence"
python3 -B -m unittest discover -s sys-init/tests -p 'test_*package_removal*.py'
```

The host transaction fixture uses the macOS system SHA-256 implementation.
Repeat its compile and run with a fresh output and
`--cfg fs_removal_recovery_controls` to check the additional recovery
controls. The engine selects these controls only for checkpoint 1 to 2.
It rejects a stale operation and a damaged in-memory intent, then rereads
the saved intent before moving the package. It never damages the disk to
exercise refusal.

Use the reviewed SDK, runtime and support parent as `base`. For each ordinary
role, build the engine with the same arguments for the import assets and
pins as the Owner. Run the sealer on the matching component outputs.

```sh
python3 -B scripts/r1_openzfs_engine.py "$role" --work "$engine_work" \
  --sdk "$base/sdk/stage/usr" --support "$base/support" --runtime "$base/runtime" \
  --toolchain "$tools" --import-inputs "$assets" \
  --import-descriptor-sha256 "$descriptor_sha" --import-target-sha256 "$target_sha"
python3 -B sys-init/scripts/seal-package-import.py "$role" "$role_inputs" \
  --apps "$work/import-zsh" --engine "$engine_work" --owner "$owner_work" --inputs "$assets"
```

Review the printed lock digest before using the source image command above.
Keep the stopped disk from the ordered import and reboot stages. Each new
request is an exclusive file. Set `record_sha` to the reviewed installed v2
record digest. The initial request creates a fresh operation ID. Preserve
its bytes and the intent digest returned by the successfully stopped role.

```sh
python3 -B sys-init/scripts/removal_request.py "$request" --record "$record_sha" --to 1
python3 -B sys-init/scripts/removal_request.py "$next" --record "$record_sha" \
  --previous "$request" --previous-sha256 "$request_sha" --intent "$intent" --to 2
```

For each removal image, build the Owner, engine and persistent image with
role `import` and both `--removal-request "$request"` and
`--removal-request-sha256 "$request_sha"`. Select `removal` in the sealer
with `--request "$request" --request-sha256 "$request_sha"`. Both linked
binaries must contain the same request and digest. The image report identifies
the role as `removal`. Use a separately reviewed image report digest for
each step. Under the approved disposable offline trial only, select exactly
one new stage on the original session.

```sh
python3 -B sys-init/scripts/run-package-removal.py "$stage" "$session" \
  --image "$image_work" --image-report-sha256 "$image_report_sha" \
  --qemu "$qemu" --firmware "$firmware" --request "$request" --request-sha256 "$request_sha"
```

The order is `remove-01` through `remove-13`, then `verify-receipt` with
a second target of 13. Use the immediately preceding successful request for
each new seal. The runner verifies the complete removal chain and the current
disk against the last stopped result before launch. A consumed stage,
missing predecessor, different disk, unconfirmed export or wrong pin blocks
continuation. Stop at the first unexpected result. Keep the compact failure
receipt and preserve media with uncertain effects.

### Independent readback

Keep the general OpenZFS objects from a pinned phase-one engine in
`reader_base`. Build the independent observer for the exact stopped
checkpoint. Build two images per checkpoint using `--section original` and
`--section tools`, with separate work directories. Both check the complete
package tree. They divide the unrelated checks between the original zstd
file and the pm and bundle directories. The initial check uses checkpoint 0 and omits `--intent`.
All later builds require the returned intent digest. The operation is the
lowercase hex of bytes 40 through 71 of the original request.

```sh
python3 -B scripts/build-package-removal-observer.py --work "$reader" \
  --base-engine "$reader_base" --sdk "$base/sdk/stage/usr" --support "$base/support" \
  --runtime "$base/runtime" --tools-lock "$tools" --checkpoint 0 --operation "$operation" --section "$section"
python3 -B sys-init/scripts/run-package-readback.py reboot-import-run "$session" \
  --image "$reader" --image-report-sha256 "$reader_report_sha" \
  --section "$section" --parent-sha256 "$stopped_result_sha" --qemu "$qemu" --firmware "$firmware"
python3 -B sys-init/scripts/run-package-guard.py "$session" --image "$list_image" \
  --readback-sha256 "$pending_readback_sha" --qemu "$qemu" --firmware "$firmware"
```

Run the original observation first. The tools observation requires the
same parent receipt, disk and operation. Supply the actual previous stage name in place of `reboot-import-run` for
each subsequent observation. The reader uses the existing virtio attachment,
which rejects a hardware read-only backend. The controller grants READ1 to
the initial generation only. The independent provider requires a read-only
SPA and compares object identities, surviving contents, expected absences,
saved intent, record and progress. The controller observes revoked access
on two later generations. The host requires an identical whole-disk hash,
and compares the digest of unrelated files with the initial observation.

Run the last command once after checkpoint 1 with the successful tools readback digest.
The previously successful list image must refuse at the exact pending guard
before shell admission. This deliberate startup failure uses a disposable
QEMU overlay and makes no claim of export. Check the original stopped disk
hash afterward. Host controls are `test_package_readback.py` and
`test_package_guard.py` under `sys-init/tests`.
