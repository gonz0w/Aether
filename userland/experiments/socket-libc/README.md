# Experimental connected-pair libc adapter

[#415](https://github.com/gonz0w/Aether/issues/415) owns the current work.
`socket-libc.c` exports socketpair, socket, bind, listen, connect, accept,
read, write, writev, poll, recv, send, close, dup and fcntl for an explicitly selected development runtime. It calls a synchronous
external transport callback. The connection owner resolves opaque handles to
its private Rust `socketpair::Reference` values. Requests contain no caller
identity. The authenticated transport supplies that identity independently.

The runtime supplies `aesp_runtime()` and stable, exclusively borrowed context
storage. It must reserve FDs 0, 1 and 2 and every descriptor used by another
runtime component before exposing these calls. The adapter allocates only
unreserved empty slots in its sixteen-entry table. Operations on reserved FDs
return EBADF without contacting the owner. This object cannot be combined with
the existing shell libc bindings until a shared descriptor dispatcher is
selected. Its FD table is private bookkeeping and confers no resource access
against a caller that bypasses it.

The callback contract is a local experimental interface. Creation must atomically
admit both references or return an error with no retained reference. Duplication
must either retain one reference or have no effect. Close errors retain the FD.
Only validated replies establish definite completion or rejection. A lost
or malformed reply disables further exchanges and leaves owner cleanup to
terminal observation. Never retry an ambiguous operation.
Handles must be nonzero, unique across live references and never reused during
the transport's lifetime. They remain bound to its authenticated caller. The
owner checks the reference on every resource operation.

Only AF_UNIX, SOCK_STREAM with SOCK_NONBLOCK and optional SOCK_CLOEXEC, protocol
zero, are supported. Blocking streams remain unavailable, so blocking creation and
clearing O_NONBLOCK return EOPNOTSUPP. F_GETFL checks the owner's actual status.
F_SETFL accepts the already selected nonblocking state. The existing Rust core
owns shared endpoint status. CLOEXEC is stored per descriptor and duplicated
according to F_DUPFD or F_DUPFD_CLOEXEC. This adapter supplies no fork or exec
path, so flag storage alone does not establish exec inheritance behavior.

Each I/O call transfers at most sixteen bytes through the owner's two 32-byte
queues. Empty nonblocking reads and full writes return immediate EAGAIN. A
closed peer produces drain then EOF for reads and EPIPE for writes. Signal
delivery for broken pipes is outside this profile. Send/recv accept flags zero
only. Unsupported socket flags and protocols fail explicitly. FD capacity is
checked before contacting the owner. The four-reference owner limit is checked
independently. Each alias closes its retained reference. Process termination
must quiesce calls and use the owner's close_caller cleanup before identity
reuse. The opt-in native dispatcher below applies this cleanup after confirmed terminal
observation. Ordinary shell lifecycle paths remain separate.

Run from the repository root using Python 3.14, host Clang and Rust 1.98.0.
The optional target check requires the separately retained development musl SDK,
whose manifest digest is pinned in check.py. It verifies SDK staged inputs and
target tools before compiling. It never modifies that SDK.

```sh
timeout 180 python3 -B userland/experiments/socket-libc/check.py --sdk ../native-current/sdk
```

Without `--sdk`, the command runs the cross-language host check only. The recipe
compiles the same C function bodies under prefixed symbol names for host testing,
links them with the existing Rust Pair and a host-only authenticated transport
fixture, then executes the C checks. The fixture owns its Pair and its private
handle table. Its identity switches represent trusted connection changes for
negative tests. Fixture controls are absent from target code. Initialized staging
arrays and raw copies preserve const write inputs, uninitialized C read buffers
and untouched bytes after short reads.

The target check compiles the real libc names into an x86_64-unknown-none object
with verified musl headers and LLVM 21.1.8. The target compiler receives only
LC_ALL and TMPDIR environment variables, disables default configuration files
and uses explicit headers with -nostdinc. It checks exports and expects only
`aesp_runtime`, `__errno_location` and `memset` imports. The extended check links the
native application with the channel callback and process context, and
compiles the connection owner. Guest execution is separate.

The host cases cover immediate EAGAIN, two 79-byte bidirectional exchanges,
partial writes, backpressure, reserved descriptors, FD and owner reference
exhaustion, atomic creation refusal, alias flags, foreign caller rejection,
stale handle rejection, zero-length I/O, invalid flags, const inputs,
uninitialized destination storage, close/drain/EOF/EPIPE and clean reconnect.
The command prints tool versions, results and source hashes. It uses a fresh
private directory under userland/build and removes its generated files on exit.
Keep only the compact result in the issue. Each subprocess has a 180-second
limit. The native dispatcher is selected only by the explicit development cfg below.
Shared shell FD admission, unbounded waits, exec and the full desktop session
authorization remain open. Record QEMU observations separately.
The existing R1 qualification inputs remain separate.


## Native connection development profile

socket_dispatch.rs owns one Pair, one pending accepted endpoint and four
opaque reference bindings. The
connection supervisor selects it only under rustc cfg socket_pair. It uses
existing channel operations 0x24001 and 0x24002. The launched child handle,
selected channel and retained connection bind caller identity. No request
contains a caller, PID, pathname or authority selector. Two authenticated participants can be admitted. Pair creation keeps both
ends with one caller. The listener grants one endpoint to each selected peer. References use a monotonically increasing
64-bit counter that refuses exhaustion. No wire handle survives a confirmed
client termination or authorizes a different connection.

The private 32-byte request contains a little-endian operation at 0, byte
count at 4, handle at 8 and up to 16 write bytes at 16. Operations 0 through
11 select pair creation, read, write, close, duplicate, get-status, readiness,
unconnected socket, bind, listen, connect and accept. Every unused
byte must be zero. The reply contains the adapter status at 0, count at 4,
first handle at 8 and second handle or read bytes at 16. Failed replies
contain status only. This local development wire defines no shared standard.
The owner validates a full frame before applying an operation once. Its
transport retains a completed reply until delivery or confirmed failure.

native.c supplies aesp_runtime using only startup's delegated reader and
writer auxv entries. It accumulates partial frames, yields on EAGAIN and
bounds each full transfer to 100,000 attempts. It keeps one outstanding
request. Unknown completion or malformed reply permanently poisons this
connection and reports EIO. It never retries an ambiguous operation. The
owner releases retained references after observing terminal kind 1, then
closes channels and reclaims the process. Any queued bytes are cleared
before the identity is admitted again.

The native supervisor launches an independent server in slot zero and client
in slot one, then admits their exact connection identities. The server binds
and listens, the client connects, and accept yields the server endpoint.
Both exchange six bytes through writev and poll. Client binding and server
connecting are denied. Three rounds use the existing three-generation bound
and yield six normal terminations and reclaims. Requests from stopped
identities are denied before each next round. EOF racing terminal observation
is retried through lifecycle observation. A partial frame at termination is
refused.

The extended check runs the C calls through the serialized owner,
checks six ambiguous or malformed reply controls, stale identities and
terminal cleanup, links the native client against the pinned development
SDK, checks its real ELF admission and corrupted-header refusal, and parses
the complete three-image envelope with kernel native_launch.bundle. Rust
1.98.0 compiles the owner with the existing four-page connections linker
script. The listener selects the existing AENMX002/ABI17 envelope with four code
pages and one stack page. The simpler ABI9 profile keeps its existing cap.
The libxcb worker measured 193,472 file bytes and 62 pages including
startup. Normal shell descriptor code is unchanged.

### Real libxcb transport

Use the [X11 recipe](https://github.com/gonz0w/Aether/issues/247) from
the separate #247 checkout at cb21333. Build its pinned X11 stage using
the same SDK. The four SHA-256 pins in check.py cover libxcb 1.17.0,
libXau 1.0.12 and the two headers exposed to this build. Preserve the
upstream notices in that stage. Without --xcb the check builds the
stream-only worker. The following procedure selects the real library.

The authenticated client calls xcb_connect_to_fd after the stream test.
An independent wire peer checks the little-endian X11 setup, returns a
single 320 by 240 depth-24 screen and answers GetInputFocus. The client
checks the setup and reply through libxcb and disconnects. The server
requires hangup and EOF. This exchange uses private admission with no
cookie or general pathname. It does not run Xvfb or draw pixels.

The static link wraps libxcb's infinite poll requests with a 100 ms per-call
deadline. On expiry the wrapper returns ETIMEDOUT. Other calls preserve
the adapter policy. A single-threaded 40 KiB arena serves the closed
worker's wrapped allocations. It recycles and coalesces released reply
storage while the connection is live, resets after the last free and refuses
exhaustion. The client checks for zero live allocations and a closed
descriptor after disconnect. This arena is for one connection per process.
The link retains the actual musl mutex implementation without granting
thread creation. No memory service or replacement shell allocator is used.

To prepare one guest input, add --envelope with a fresh output path. This
uses exclusive creation and refuses an occupied path or symlink. The script
removes all other generated files and caches. Keep the envelope only until
the guarded guest check finishes, then retain compact hashes and logs.

```sh
set -e
sdk="$PWD/../native-current/sdk"
xorg="$PWD"
(cd "$xorg" && timeout 180 python3 -B -O userland/experiments/x11/build.py --inputs .deps/x11 --sdk "$sdk")
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/socket-libc -p test_xcb_inputs.py -v
mkdir -p zig-out/socket-dispatch
timeout 180 python3 -B userland/experiments/socket-libc/check.py --sdk "$sdk" --xcb "$xorg/userland/build/x11" --envelope zig-out/socket-dispatch/native-c.bin
d="$PWD/zig-out/socket-guest-415"
mkdir -m 700 "$d"
cp zig-out/socket-dispatch/native-c.bin "$d/native-c.bin"
timeout 180 zig build -j2 -Dsmp=false -Dnative-socket-clock=true -Dnative-c-image="$d/native-c.bin" -p "$d" --cache-dir "$d/local" --global-cache-dir "$d/global"
timeout 30 xorriso -osirrox on -indev "$d/aether.iso" -extract /boot/native-c.bin "$d/embedded.bin"
cmp "$d/native-c.bin" "$d/embedded.bin"
shasum -a 256 "$d/aether.iso" "$d/native-c.bin" "$d/bin/aether"
```

Use a dedicated worktree with the root boot dependencies verified and the
release environment unset. Stop on the first error. Freeze the inputs and
review the exact source, binaries, runner and permitted attempt in #415.
The integrating lead may boot the reviewed diskless ISO once under the
existing 30-second native smoke runner. The guest has one TCG CPU, 256 MiB,
private firmware variables, no NIC and no data disk.

```sh
python3 -B - "$REVIEWED_ISO_SHA256" <<'PYTHON'
import hashlib
from pathlib import Path
import sys
sys.path.insert(0, "scripts")
import native_smoke
d = Path("zig-out/socket-guest-415")
image = d / "aether.iso"
if hashlib.sha256(image.read_bytes()).hexdigest() != sys.argv[1]:
    raise SystemExit("unreviewed image")
(d / "attempt").touch(exist_ok=False)
native_smoke.run(image, marker=b"AETHER NATIVE CONNECTIONS PASS")
PYTHON
```

Require six terminal records with kind 1 and status 0, slots 0 and 1 in each
of generations 1, 2 and 3, then supervisor result 100 with six reclaims and
the exact connections pass marker. Stop on unexpected results. Confirm
QEMU termination before removing owned output. Keep the serial tail and
hashes in #415. No ordinary shell profile or frozen qualification input
participates. Remove the generated X11 stage after all consumers finish.
Mixed shell descriptors, indefinite waits, filesystem namespace lookup
and interactions with a live X.Org server remain open.

## Private listener and readiness contract

The trusted owner calls grant_listener after admitting the selected server and
client generations. The wire has no operation for creating that grant. The
private name x11 is accepted only within this owner. A command channel name,
foreign caller or stale reference fails without mutation. Bind reserves one
name, listen enables a backlog of one, connect allocates the two endpoints,
and accept publishes the pending server reference. An empty accept returns
EAGAIN. Further connections refuse while the pair is live. Closing the
listener clears an unaccepted endpoint. Confirmed loss of either participant
revokes the listener grant and clears pending admission. Live accepted streams
retain their ordinary peer-close and drain behavior. A future listener needs
fresh admitted identities and a new owner grant.

The C facade accepts only AF_UNIX SOCK_STREAM|SOCK_NONBLOCK, backlog one,
and the private sockaddr_un name x11. Accept requires NULL address outputs.
The returned endpoint is nonblocking. Unsupported modes fail explicitly.
This profile exposes no global pathname or UID admission rule.

Writev accepts at most sixteen vectors, preflights length overflow and null
buffers, joins at most sixteen bytes and performs one bounded stream write.
The returned count spans vector boundaries and reports short progress. Poll
accepts at most sixteen entries and timeouts zero through 100 milliseconds. It reports advisory POLLIN,
POLLOUT, POLLHUP and local POLLNVAL, ignores negative descriptors, never
consumes input and installs no waiter. Infinite or larger timeouts return EOPNOTSUPP. Positive timeouts require
startup-selected clock callbacks and a caller-bound monotonic read grant.
The default zero-timeout behavior needs no clock. Queue capacity and peer
liveness are rechecked by each subsequent I/O operation.

## Bounded timed polling

The development clock variant installs the optional context callbacks now and
yield. A positive poll timeout from 1 through 100 ms reads a starting monotonic
value, checks addition overflow, and rescans readiness until data, peer status,
or the absolute deadline. Every unavailable scan explicitly yields so that
other processes can run. Clock failure, reversal, or a stalled clock beyond
100,000 scans returns EIO. A successful timeout returns zero only after a
verified elapsed deadline. No pending waiter or replay is retained.

The native-start.S entry saves the R12 clock token to aesp_clock_token before
jumping to the ordinary libc _start. The target linker must select
_aesp_start as entry and include its object. The runtime reads operation
0x28013 using only that grant, with all unused arguments zero. Yield uses the
existing 0x1fffe operation. The selected profile grants reads only. Native
checks require a zero-token read to return -13 and wait operation 0x28014 to
return -38. They measure the 1 ms empty-poll deadline and use timed poll for
client/server readiness. Recv with flags zero performs the same bounded read
as the stream adapter. Other flags remain unsupported.

Host controls cover readiness appearing between scans, exact simulated timeout,
zero/no-clock behavior, unsupported infinite/large waits, overflow, clock error,
reversal and nonprogress. A real CLOCK_MONOTONIC 2 ms empty poll checks the
elapsed-time boundary on the development host. Host results do not establish
guest clock behavior. Independent guest evidence belongs in #415.

## Real Xvfb drawing client and Xtrans adaptation

The desktop_xvfb owner configuration launches exactly two images. Image zero
is the real Xvfb server in slot zero, image one is the drawing client in slot
one. The existing launcher gives them client and worker argv names. It admits
the exact two generations and grants the private listener before serving
requests. The client uses the real libxcb library to attach, create a GC, fill
a black 16 by 16 area and draw a white 4 by 4 rectangle at 10,10. GetImage
returns the area. Every one of the 256 pixels must match the expected pattern,
and black and white must be distinct. It verifies the protocol, 320 by 240
screen, depth 24 and 32-bit pixel format before decoding bytes.

The client disconnects and sends an explicit completion frame15 over its
separate authenticated control channel. Only the selected drawing supervisor
interprets that frame, only from the client, once, with zero unused bytes.
A successful client exit must follow completion. The owner then requests an
explicit stop of the still-live server, checks kind3/detail143, closes channels
and reclaims both domains. Unexpected server exit or missing completion fails.
The general stream dispatcher does not accept completion as a socket operation.

Xtrans remains upstream UNIX transport code. xtrans-io.c adapts its exact
/tmp/.X11-unix/X0 address to the private owner name x11. Other displays,
Internet sockets and abstract addresses are refused. Its directory and socket
metadata describe only that private owner namespace. Bind/listen/accept keep
the enforced single-connection capacity and nonblocking status. The fixed
profile uses a backlog of one. FIONREAD queries the real buffered byte count
through socket operation12, with caller/reference checks. It never invents
available bytes. Shutdown and socket options remain explicitly unsupported.
Close removes actual references. The server build separately adapts diagnostics
and its bounded memory allocator.

From the development worktree, after building the pinned X11 stage, prepare
client, owner and Xtrans shim with the verified SDK. The output must be fresh.

```sh
timeout 180 python3 -B userland/experiments/socket-libc/draw-build.py --sdk ../native-current/sdk --xcb userland/build/x11 --output zig-out/desktop-draw-final
```

The client negotiates XKB 1.0 and RandR 1.5 before drawing. Exit 123 means
one of the required extensions was unavailable or its reply was invalid.
The recipe checks the client against the real ELF loader and refuses a corrupted
header. It retains real drawing and image-reply symbols with no unresolved
imports. The owner remains below the existing 16 KiB code bound. wraps.json
lists the server linker wrappers for xtrans-io.o. Server compilation adds the
shared native runtime with AESP_XTRANS_RUNTIME, forwarding its SDK descriptor
hook to aesp_os_io. The server owner supplies that hook. The client uses the
ordinary native runtime and the existing bounded libxcb storage allocator.

The client retries listener startup for at most five elapsed seconds, explicitly
yielding through a 1 ms timed poll between attempts. Libxcb infinite waits map to
one 100 ms bound with timeout reported as ETIMEDOUT. The client can inspect only
its admitted stream. Stage hashes and focused host checks cannot establish
server pixels. The integrating lead owns combined preflight and guest evidence.
The existing R1 qualification inputs remain separate.

### Diskless desktop development boot

Use the matching X11 runtime build from #247. From this worktree run each
host check with its own timeout. The guest needs independent review of the
exact prepared candidate and both source trees before the final command.

```sh
timeout 180 zig test kernel/native_desktop.zig
timeout 30 python3 -B -O tests/test_desktop_smoke.py
timeout 300 python3 -B -O scripts/desktop_smoke.py --prepare userland/build/xvfb-runtime/Xvfb.elf zig-out/desktop-draw-final/draw-client.elf zig-out/desktop-draw-final/desktop-owner.raw
python3 -B -O scripts/desktop_smoke.py --boot REVIEWED_SHA256
```

Preparation requires a fresh zig-out/desktop-guest. It checks the complete
AENDSK01 envelope through the actual ELF and layout parsers, mutates each
ELF header as a negative control and compares the embedded bytes after ISO
creation. The header is eight magic bytes, three little-endian u32 byte
lengths in server, client, supervisor order, a zero u32, then two 16-byte
deterministic startup slots and the three payloads. No authentication relies
on startup bytes. The 16 KiB ABI17 supervisor receives only one paired
launch per worker, image 0xc001 in slot 0 and 0xc002 in slot 1. The third
legacy image selector cannot launch. Only slot 0 may use 384 image and
startup pages plus a zeroed 256-page RW/NX heap starting at 0x04000000.
Slot 1 keeps ordinary 128-page admission. No general mapping or thread
grant exists. Only the active server can emit up to 64 numeric stage
observations through 0x28015 with an unsigned nonzero 16-bit argument
and remaining arguments zero. These diagnostics cannot signal success.

The build requires -Dnative-x11-probe=true with the BSP socket clock and
excludes release, sustained init, memory grants and device networking.
Boot once on q35 TCG, one CPU, 256 MiB, private firmware variables, no
NIC or data disk. After the 30-second runner stops and reaps QEMU, require
the drawing client's normal status 0, explicit server stop kind 3 status
143, supervisor result 100 with two reclaims and the connections marker
in that order. A panic, missing event or changed digest fails. Preserve
the small logs on failure and replan before preparing a corrected image.
This virtual screen has no physical scanout or interactive desktop.
