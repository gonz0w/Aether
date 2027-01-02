# Consolidated desktop native checkpoint

This checkpoint prepares evidence for [#411](https://github.com/gonz0w/Aether/issues/411),
[#415](https://github.com/gonz0w/Aether/issues/415),
[#247](https://github.com/gonz0w/Aether/issues/247) and
[#249](https://github.com/gonz0w/Aether/issues/249). The installed session in
[#246](https://github.com/gonz0w/Aether/issues/246) and
[Desktop #52](https://github.com/gonz0w/aether-desktop/issues/52) consume
their results. This preparation authorizes host checks and independent review.
A guest campaign needs its own recorded scope, reviewed inputs and execution
authority. Keep the previously rejected host observations and spent attempts.

The three profiles below have different launch contracts and evidence. Keep
their identities and results distinct in one checkpoint record. A success in
one profile cannot fill another profile's acceptance item.

## 1. Go volatile file service

Use the [ABI 9 file parent](../userland/experiments/go-runtime/fileio/README.md)
with the existing backend, read-only C child and broker. Record independently
reviewed source and image hashes, loader admission, the frozen envelope and
the applicable runtime limits. Preserve the Go build failure and corrected
build receipt already recorded under #411.

For each generation, the parent in slot 0 reads the initial `ab`, requests a
read-only child in slot 2 and collects it once. The child continues at the
shared file position, checks the remaining bytes and EOF, and exits. The
parent appends 58 `X` bytes, checks capacity and EOF, and closes. The broker
checks the complete 64-byte record and final backend handle closure. Record
denial of wider child rights and ensure an uncertain reply cannot be replayed.

The complete native oracle requires generations 1 and 2 in slot order 2, 0,
1, child and parent exit detail 29, backend exit detail 17, supervisor result
100 and six reclaims. The file is volatile. [#636](https://github.com/gonz0w/Aether/issues/636)
tracks persistent Go storage separately.

## 2. Private X.Org drawing profile

The reviewed #448 drawing path uses the separate `AENDSK01` ABI 17 profile.
Freeze the server, independent XCB client and owner with their source, SDK,
keymap and license identities. The [drawing recipe](../userland/experiments/socket-libc/draw-build.py)
checks the client and owner. The [desktop loader](../kernel/native_desktop.zig)
enforces the existing server and client budgets, including the 256-page server
heap. The bundle allows at most 1,536 KiB for the server, 1,024 KiB for the
client and 16,384 bytes for the owner. Apply the existing measured page limits
and retain actual values for the frozen artifacts.

The native client must negotiate XKB and RandR 1.5 or newer, draw the known
pattern and verify the 256 returned pixels. Retain exact client and server
termination, supervisor result 100 and two reclaims. The prior pixel witness
predated extension negotiation. A linked client or host-supplied reply does
not establish native extension replies. This private profile has its own
connection and does not establish installed-seat or installed-stream faults.

## 3. Installed offline session and remaining faults

Use the separately registered [#632 selection](https://github.com/gonz0w/Aether/pull/632)
as the installed offline baseline. Keep both #603 selections and stock separate.
The [selection code](../scripts/desktop_selection.py) pins its manifest and
payload receipt. Check the 131 payloads, manager-only delta, source identities
and snapshot before treating it as the same candidate. The prior combined
run used one CPU, 512 MiB and no NIC, with a 1,500-second install limit and
180 seconds per cold session. Its guest checks passed but host qualification
failed. A later approved checkpoint must retain its own unchanged limits and
the host gate, and must account for that rejection.

The installed X server owns the `/tmp/X0` listener. The manager and admitted
terminals use distinct X11 connections. The committed module owns `/tmp/f`
for the Go command client and the existing manager probe. Preserve the
authenticated roles and live generations at the dispatcher. Names, display
numbers and caller-supplied identities do not grant authority. The visible
profile has ten endpoint slots, 32-byte X11 queues, 16-byte other queues and
at most two pending peers per listener. Transfers carry at most 16 bytes per
request. Full queues return EAGAIN, readers drain queued bytes before EOF,
and writes to a disconnected peer return EPIPE. The installed command reader
uses its existing six-second monotonic deadline. See the
[stream coverage map](desktop-streams.md) for the full contract and host limits.

The existing joined host fixture uses simulated peers, roles and clock. The
remaining live work needs reviewed fault instrumentation and authorization as
part of a shared checkpoint. Capture, in order, authorized X11 and command
traffic, partial transfer and backpressure, deadline and interrupted transfer,
peer loss, disconnect and reconnect, and denial of foreign or stale endpoints.
Check both service boundaries and account for descriptors, buffers and process
reclaims. Verify event delivery and actual XKB and RandR replies under #247.
Preserve the established channel ordering and never replay an uncertain write.

The #249 [frame contract](https://github.com/gonz0w/Aether/issues/249#issuecomment-7930364102)
and [reviewed implementation](https://github.com/gonz0w/Aether/issues/249#issuecomment-7930690175)
place the sole framebuffer grant with the display service. The producer uses
one 320×240 XRGB8888 frame, 1,280-byte stride and 307,200-byte extent, with
one outstanding frame until acknowledgment. Check visible drawing and repaint,
invalid geometry, out-of-range updates, denied mapping and stale buffers after
producer exit. Check keyboard and pointer events, modifiers, clicks and focus,
inactive-session denial, input overflow and disconnect. Replacement must not
replay old input. The installed kernel admits only epochs 1 and 2 even though
the generic producer supports a wider range. Record serial recovery and resource
cleanup for both ordinary Quit and any selected failure path.

## Review and stopping conditions

Before any future native launch, reconcile the exact profile inputs, source and
tool identities, applicable limits, separate review and owner authority. Obtain
the required exclusive host handoff and service coordination for the selected
campaign. Recheck the host gate and candidate identities at launch. Preserve
the original attempt bounds and stop on an unexpected result or changed input.
Record failures, missing checks, output identities and verified teardown.
Host tests, public CI, an incomplete trace or an emulated pass do not by
themselves establish the missing installed acceptance or physical hardware
qualification. This plan changes no grants, selections or execution limits.

## Offline preparation and retained evidence

Use the public tree at c23a0076 with these tests. Set absolute paths for
`SDK` (the SDK pinned by the X11 recipe), `INPUTS` (offline X11 archives),
`STAGES` (reviewed keymap and size-optimized server dependencies), `PARENT`
(the #637 Go output) and `INSTALLED` (retained #632 stage containing
`serial-kit` and `visible-pkg`). Keep the latter read-only. Use fresh output
directories. The installed libxcb archive differs from the diskless pin.
For the latter use the #448 sources and their adapter inventory.

```sh
set -eu
timeout 300 python3 -B tests/desktop_checkpoint_files.py --sdk "$SDK" --output zig-out/desk-files-01
mkdir -m 700 zig-out/desk-x
git archive 3a00995af882cadf05c69f1ece01c3777a22e6d9 userland/experiments/x11 \
  userland/experiments/socket-libc user/native-memory/adapter.h | tar -x -C zig-out/desk-x
(
  cd zig-out/desk-x
  mkdir userland/build
  cp -R "$STAGES/keymap" "$STAGES/xvfb-deps-size" userland/build/
  python3 -B - <<'PY'
import hashlib, json, runpy
from pathlib import Path
names = runpy.run_path('userland/experiments/x11/server.py')['ADAPTER_FILES']
files = {p: hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in sorted(names)}
Path('adapter.json').write_text(json.dumps(dict(root=str(Path.cwd()), files=files)))
PY
  timeout 180 python3 -B userland/experiments/x11/build.py --inputs "$INPUTS" --sdk "$SDK"
)
timeout 180 python3 -B userland/experiments/socket-libc/draw-build.py \
  --sdk "$SDK" --xcb zig-out/desk-x/userland/build/x11 --output zig-out/desk-x/draw
(
  cd zig-out/desk-x
  timeout 180 python3 -B userland/experiments/x11/server.py --inputs "$INPUTS" \
    --sdk "$SDK" --runtime-manifest adapter.json \
    --manifest-sha256 "$(shasum -a256 adapter.json | cut -d' ' -f1)"
)
timeout 300 python3 -B tests/desktop_checkpoint.py --parent "$PARENT" \
  --workers zig-out/desk-files-01 --draw zig-out/desk-x/draw \
  --server zig-out/desk-x/userland/build/xvfb-runtime/Xvfb.elf \
  --installed "$INSTALLED" --output zig-out/checkpoint-01
python3 -B -m unittest discover -s tests -p test_desktop_checkpoint.py
```

The host loaders admitted 22, 66 and 22 pages with a 5,528-byte broker,
and 627 and 91 pages with an 11,200-byte owner. Each rejected the other
profile and a corrupted header. The worker build uses the current pinned SDK.
The drawing outputs matched the three reviewed #448 hashes. The installed
comparison covers the kit manifest, seed and cold ISOs and provider snapshot.
It does not requalify the host or grant a new attempt.

Verify the retained freeze in place. The file envelope includes fresh entropy,
so a rebuild needs its own review and receipt. Keep the payloads private.

```sh
cd zig-out/checkpoint-01
shasum -a256 -c <<'SUMS'
cf7dbe64842acf6ae1791fc210426ba0240a5ec71468312d8e5ed5f58198b1e2  receipt.json
cca83cd37d0a704e40ed3aa82558b952ddb7fbedefc5006cb4c82f0a23ed1232  files.bin
e349627ed48759e0b9e616c5d8d8624c3ae2f4e0b5a88c00044b2df477ebc7b4  drawing.bin
SUMS
```

## Host fault diagnostics

Run the separate fault fixtures from the repository root with Python 3,
Clang, Rust 1.98.0 with the `x86_64-unknown-none` target and the project's
Zig toolchain installed. The dispatcher also compiles as a freestanding library.

```sh
python3 -B -m unittest discover -s tests -p test_live_faults.py -v
```

The [adapter phases](live_adapter.c) run in host processes with separate
C adapter descriptor tables. The [host controller](live_adapter.rs) assigns
fixture roles and routes synchronous wire requests to the visible socket. The
phases exercise both endpoint paths, queue pressure, short writes, a monotonic
wait and a signal-interrupted wait, peer closure and reconnection. A successful
restart requires all endpoints to have closed.

The server-loss case fills two X11 queues, one accepted and one still
waiting for accept. The server adapter exits without sending close requests.
After waiting for that exit, the controller retires the server role. The
existing command stream must still exchange data. Both X clients must see
hangup, EOF and a broken pipe. Restart stays blocked until the last client
closes. A new generation then exchanges only fresh bytes on the same path.
Run just this adapter suite with
`python3 -B -m unittest discover -s tests -p test_live_faults.py -k test_adapters -v`.

The processes and role records are host fixtures. They do not establish
installed process admission, native waits, automatic detection of X.Org
loss, display revocation or serial recovery.

The [dispatcher diagnostic](live_streams.rs) separately calls the visible
owner's dispatcher with fixture process records. It exercises role and
current-generation checks, both queues, peer retirement, stale handles and a
fresh session. Its isolated runtime issues no kernel calls and does not launch
peers. The [host runner](live_stream_check.py) stages the owner for this check.

The [display helper](live_seat.h) takes caller-owned producer state and mapped
buffer pointers. Its fault injection is confined to the request mapping. The
[host seat checks](live_seat.rs) connect that C producer to the Rust seat service
with arrays representing the mappings. They cover frame contents and repaint,
geometry and stride rejection, input decoding, overflow and replacement without
replaying old input. The input failure case leaves Shift and a button down,
a partial mouse packet in the decoder and Ctrl pending in the trusted
filter. It models cleared shared pages and reuses the producer storage
and framebuffer. The replacement must repaint the full screen, deliver a
bare closing bracket to X, accept fresh presses and issue exactly one
recovery request for a new Ctrl+] chord. Run the display checks alone with
`python3 -B -m unittest discover -s tests -p test_live_faults.py -k test_display -v`.

The [mapping diagnostic](live_mapping.zig) supplies a
read-only predicate for checking retirement and tests mapping denial and modeled
teardown. Host arrays and modeled cleanup cannot observe an actual kernel grant
revocation or page-table flush.

Native acceptance still requires live authorized clients and services, real
XKB and RandR replies, foreign-session denial, fault handling, resource cleanup
and serial recovery under the applicable reviewed checkpoint. These fixtures
supply no guest execution authority or installed acceptance on their own.

## Separate native candidate

The [candidate builder](native_candidate.py) assembles two offline images for
this checkpoint. It consumes the retained file and drawing envelopes above and
checks the boot manifest, SDK and XCB inputs. Set `SDK` to the pinned target SDK,
`XCB` to the reviewed diskless XCB stage and `DEPS` to the directory containing
the original pinned boot files and manifest. The manifest and its files must be
regular files. Choose a fresh output directory directly under `zig-out`.

```sh
timeout 600 python3 -B tests/native_candidate.py \
  --checkpoint zig-out/checkpoint-01 --sdk "$SDK" --xcb "$XCB" \
  --deps "$DEPS" --output zig-out/native-r1-01
```

The builder emits `files.iso`, `drawing.iso` and a receipt. It checks loader
admission and reads the kernel and native module back from each image. Keep the
receipt and images together for separate review. The existing installed
selections and their limits remain unchanged. The file image retains the ABI 9
volatile-file fixture. Its expected serial record has two generations in slot
order 2, 0, 1, with exit details 29, 29 and 17 for each generation, followed by
supervisor result 100 and six reclaims.

The separate ABI 17 drawing client runs the [dispatcher preflight](candidate_runtime.rs)
and [seat preflight](candidate_seat.rs), then exercises pressure, partial
transfer, timeout, drain and closure through the private native connection
owner. It opens an X11 connection, checks a property notification and disconnects.
A second connection runs the existing XKB, RandR and known-pixel drawing checks.
The candidate entry returns 124, 125, 126 or 127 when the dispatcher, seat,
transport or first X connection phase fails, respectively. The drawing phase
retains its existing failure statuses. A successful drawing serial record requires
client exit detail 0, server termination detail 143, supervisor result 100 and
two reclaims.

The dispatcher and seat preflights supply their own role records and buffers.
The seat uses one-word pixel and framebuffer slices to stay within the client
budget. For the five malformed layout fields, a valid layout with those same
short slices would also return error 33. These cases check rejection before
acknowledgment only. The full-buffer host fixture isolates geometry rejection.
Keep native geometry denial on complete mappings open even if this client
succeeds. The input checks start from a modeled completed frame.

These structural preflights do not establish installed admission, framebuffer
grant revocation or real keyboard and pointer delivery. A later authorized
checkpoint must independently account for those gaps, the previously rejected
host qualification and the applicable isolation gate. Building these images does
not authorize or establish a guest run.

Run the focused host controls with
`python3 -B -m unittest discover -s tests -p test_native_candidate.py -v`.
They exercise the two preflight entries, the pressure sequence through the
host bridge, fresh-output checks and rejection of changed inputs. The host
bridge supplies the clock. Each build has a separate identity. Retain private
images and the receipt together. A partial directory without a verified
receipt is ineligible.

For the retained pair, set `CANDIDATE` to its directory. Verify before reuse
without rebuilding or starting a guest.

```sh
PYTHONPATH=tests python3 -B - "$CANDIDATE" <<'PY'
from pathlib import Path
import sys
from native_candidate import verify
verify(Path(sys.argv[1]), '94b941cc472da60363052037aa97d18cbc46accc9561da340b481823ec15ac20')
PY
```

Host read-back matched both kernels and both native modules. The 425,712-byte
client measured 96 of 128 pages including its stack. The server measured
627 of 640 pages with its heap. The owner remained 11,200 bytes. Compiler
reports summed 10,032 bytes of Rust frames and 440 bytes of probe C frames.
These estimates cover the added preflight code. Native stack use and event
delivery still require observation.

## Replay the later diskless trials

The [#244 evidence review](https://github.com/gonz0w/Aether/issues/244#issuecomment-8294886800)
covers two later attempts. The original #641 verification command above
remains specific to its own build. These replacement receipts describe
builds before execution. The separate attempt records supply the observations.

From the repository root, use the following four retained directories.
Keep their contents unchanged. The replay needs no emulator or SDK.

| Variable | Required contents |
| --- | --- |
| `PAIR` | Replacement receipt `7f1dd0c9`, `files.iso` and `drawing.iso` |
| `FIRST` | Attempt 03 result.json and both files/native-serial.log and drawing/native-serial.log |
| `REPLACEMENT` | [#679](https://github.com/gonz0w/Aether/pull/679) receipt `a74017b2` and corrected drawing.iso |
| `SECOND` | Attempt 04 result.json and drawing/native-serial.log |

```sh
PYTHONPATH=tests python3 -B -c \
  'from test_native_candidate import replay_diskless, Path; import sys; print(replay_diskless(*map(Path, sys.argv[1:])))' \
  "$PAIR" "$FIRST" "$REPLACEMENT" "$SECOND"
python3 -B -m unittest discover -s tests -p test_native_candidate.py -k history -k replay -k swapped -v
```

The [host replay](test_native_candidate.py) pins the two result records and
uses their full digests for the receipts and captures. It checks the image
hashes, the relationship between the two drawing receipts and the ordered
serial outcomes. It prints the ISO digests in this order.

| ISO prefix | Expected outcome |
| --- | --- |
| `532bcef0` | ABI 9 volatile file checks passed twice with six total reclaims. |
| `5fd754e2` | The original ABI 17 server exited 1. Supervisor 2411, zero reclaims and a rejected native profile must remain visible. |
| `3c5cf9e5` | Corrected drawing completed with client 0, server termination 143, supervisor 100 and two reclaims. |

A successful replay confirms the recorded failure as well as the two
successes. It does not rebuild the server, launch a guest, renew an attempt
or qualify persistent files, installed admission, real input or recovery.
If any required files are missing, leave the replay unavailable.
