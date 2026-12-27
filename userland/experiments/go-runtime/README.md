# Initial amd64 Go runtime transport

[Issue #414](https://github.com/gonz0w/Aether/issues/414) owns this experiment.
The maintainer selected a 2.5 MiB total application budget for the port. These
entry points begin the native transport portion of that work. They can become
`src/runtime/sys_aether_amd64.s` in a separately pinned Go source tree.

`write1(fd uintptr, p unsafe.Pointer, n int32) int32` uses the existing
[byte-stream profile v1](../../../docs/NATIVE-IO.md). ABI0 places fd, pointer,
count and result at FP offsets 0, 8, 16 and 24. The adapter sends operation
0x21001 through interrupt 0x81, with DI, SI and DX holding stream, pointer and
count. It bounds a nonnegative request to 16 bytes, preserves short progress
and signed native errors, and rejects a negative count with -22 before entry.
A zero count still enters the kernel so its holder and stream checks apply.
The kernel owns caller validation, source-range checking and retained output.

This entry point supports the caller-local stdout/stderr route selected by
that profile. General descriptors, arbitrary file writes and other launch
profiles need their own adapters. An eventual runtime must handle short
progress and EAGAIN explicitly. It must not busy-spin on a full retained buffer.
The code supplies no retry or waiting policy.

`exit(code int32)` uses operation 0x100e7, which reaches process finish in
`kernel/arch/x86_64/native_c.zig`. If that terminal operation unexpectedly
returns, the code repeatedly executes UD2. It cannot return into its caller.
Thread exit has a distinct lifetime contract and remains unimplemented.

Run the focused checks from the repository root with the installed Go 1.27.0.
The runner disables automatic SDK, workspace and module downloads. It writes a
uniquely named receipt under `userland/experiments/go-runtime/build/` and
removes its temporary binaries and caches. Earlier failure receipts are retained.
Each subprocess has a 180-second timeout. Use the existing 300-second focused
aggregate bound.

```sh
timeout 300 python3 -B -O userland/experiments/go-runtime/check.py
python3 -B -O -m unittest discover -s userland/experiments/go-runtime -p test_check.py -v
```

The production object is assembled under the runtime package name and inspected
for ABI0 stack offsets, each native operation number and interrupt, and the
terminal fault loop. Verdicts remain active under Python optimization. The same
source bytes are assembled for a separate host package with the `aether` tag
and an explicit trap substitution. The substitute records registers and
returns chosen values. Host tests cover request sizes from zero through
INT32_MAX, negative lengths, stdout/stderr and foreign stream selectors,
positive/short/error results and process exit codes. The production object
never executes in these tests. The host variant tests returning exit calls,
while disassembly checks the production nonreturning fallback. On an arm64
Mac, the host test requires the installed Rosetta amd64 execution support.

The trap stub tests argument and return transport. It does not validate native
stream authority, pointer translation, output delivery, scheduling, terminal
cleanup or failure containment. Kernel byte-stream tests own those checks.
Go 1.27.0 supplies local assembler diagnostics only. The desktop requires its
supported SDK baseline before a desktop build can be accepted.

Beyond the closed image below, a complete `aether/amd64` port still needs source-pinned toolchain registration,
linker support with mapped TLS, bootstrap entry with truthful stack bounds,
per-thread FS/TLS, memory allocation and GC geometry within the selected budget,
thread and wake/park support, standard timers, signals, entropy and actual FD startup
bindings. The stock Go arena index and allocation chunks exceed this budget.
The freestanding profile avoids those stock runtime dependencies.
The diskless boot below exercises native execution separately from the
ordinary runner regression under #414.

## Ordinary loader and retained stdout

The ordinary fixture uses the existing native application startup, set-FS,
retained stdout and exit operations. Its entry checks SP at 0x0800c000,
binds the mapped TLS template and runs the write/exit program. It makes no
clock, command-channel or namespace call. The full cooperative runtime
exercise above continues to select its development clock and stream profile.

From the repository root, use a fresh output directory for each attempt.

```sh
python3 -B -O userland/experiments/go-runtime/ordinary_build.py \
  .deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz \
  --output zig-out/ports/go/ordinary
```

This builds the actual Go ELF and passes it through the kernel's ordinary
128-page parser and application window check. The build rejects missing or
unmapped TLS and truncated bytes, then checks repeated stateless admission.
The inspected executable contains only the bounded allocation and write/exit
closure, with no clock grant or stock syscall dependency. The same Go main
and allocator run in the host controls with exact, short, refused and
exhausted write outcomes. Receipts retain input hashes, commands, loader
output and the ELF digest. Extracted tools, caches and binaries are removed.

This is loader and transport build evidence. The ordinary runner's launch,
exit collection, startup refusal and backing reuse still need a reviewed
native witness. The retained stdout adapter does not implement installed
filesystem descriptors or the Zsh process-service protocol. Go helpers that
need those interfaces remain under #411 and #416.

## Freestanding runtime

Cam selected write, exit and bounded storage first. The experiment in
[freestanding](freestanding) uses the official Go 1.27.2 darwin/arm64
compiler distribution, from [go1.27.2](https://github.com/golang/go/tree/022c8636110ebac86a9b88724cda168ed713c21f).
Its [Go license](https://github.com/golang/go/blob/go1.27.2/LICENSE) and
third-party notices remain in the unmodified archive. The local runtime
and build code are BSD-2-Clause. The helper framing adaptation below retains
GPL-2.0-or-later, with its license in freestanding/COPYING.helper. The compiler is a development input only.

Acquire the archive once on an arm64 Mac. The SHA-256 pin in fit.py comes
from the [Go download index](https://go.dev/dl/?mode=json&include=all).
Run the offline checks from the repository root with Python 3.14 and Zig 0.16.0.
The earlier ABI checks above still use the installed Go 1.27.0.

```sh
mkdir -p .deps/go-bootstrap
archive=.deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 100 -o "$archive" https://go.dev/dl/go1.27.2.darwin-arm64.tar.gz
timeout 300 python3 -B -O userland/experiments/go-runtime/fit.py "$archive"
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/go-runtime -p test_fit.py -v
```

The recipe verifies the archive before extraction, uses a private temporary
directory and deletes extracted tools, intermediates, ELF and caches on exit.
A compact JSON receipt in build/ retains commands, result and image hash.
No installed Go source, release image or runner input is changed.

The Go tools use linux/amd64 v1 as their ELF and calling-convention backend,
with cgo disabled. The explicit import table contains only this runtime.
There is no Linux startup, system call layer or standard library in the
image. The compiler maps aether/runtime to the runtime package. The linker
requires a map initialization symbol and module descriptor storage even in
a map-free program. Neither is used for runtime services. The small
post-link step extends the program header table in existing padding, shifts
section headers and describes the initialized writable runtime.tlsInit
symbol as PT_TLS. It leaves all segment addresses and code unchanged.
The raw image lacks PT_TLS and must fail parseApplication. The final image
must pass, then fail again with TLS moved outside the loads.

The entry requires the native trial SP at 0x0800c000. It requests FS
through native operation 0x1009e and faults on refusal. A single 16-byte
initialized block serves this sole thread. FS-8 and R14 hold a nil g.
All reachable paths are nosplit, with no g access beyond ABI0 reloads.
The loader maps 48 KiB below the initial SP. The closed program has no
recursion, stack growth, package initialization, memory service, signals or
background threads. The disassembly check bounds the combined frame
reservations and verifies the expected code symbols, two compiler-generated
newproc calls, clock operations and stack switches.

### Allocation and cooperative scheduling

The [heap](freestanding/runtime/heap.go) contains 4,096 aligned 16-byte
slots. An allocation may span contiguous slots, up to 8 KiB per object.
Each slot records the object start, and a start records its span. Interior
pointers anywhere in that span retain the entire object. Reserve returns nil when full. The compiler allocation path collects once on exhaustion and exits if still full.
[GC](freestanding/runtime/sched.go) conservatively scans aligned words in
pointer-bearing globals, the main stack and each live task stack. Interior
pointers keep their containing object alive. A bounded worklist traces
every word of each reachable object, including cycles. Sweep clears dead
slots for reuse. Integer lookalikes can keep objects alive. All mutation
stops while collecting, so this build disables compiler write barriers.
This relies on the pinned amd64 calling convention spilling live values
across calls and on the reviewed, nonrecursive program.

Go statements start up to four cooperative tasks with separate fixed 8 KiB
stacks on one kernel thread. Run dispatches runnable tasks in slot order.
Gosched yields explicitly, and Sleep records an absolute deadline for
a delay up to 100 ms. When all live tasks sleep, Run requests a bounded
wait for the earliest deadline with the worker's
[monotonic grant](../../../docs/NATIVE-CLOCKS.md). The development build
selects `-Dnative-go-clock=true`. The default stays off. There is no
wall clock, thread creation, preemption or general time package here.

The [native exercise](freestanding/exercise.go) checks zero-token refusals,
a past deadline and an excessive wait. One goroutine yields while holding
a local pointer and a globally rooted cycle. The other allocates 5,000
objects to force collection and checks explicit reclamation. The first
checks both roots and sleeps for at least 20 ms while the other advances.
After both return, removing the global root must allow reclamation. Exit
codes 80 through 99 signal runtime or exercise failures. Only then can
the worker write `Go on Aether\n` to stdout. It exits 0 on full delivery,
74 on a short or failed write and 70 on exhausted output storage.

The image measures 37,608 file bytes and 55 pages (220 KiB) including
16 startup pages. The unchanged limits are 384 image pages and 640 total.
The host tests exercise writes, exhaustion, interior roots, cycles, a full
mark worklist and cleared slot reuse. Real stack switching and timing
require the guest. This subset has no general GOOS, standard library,
channels, growing stacks or a complete desktop helper.

## FvwmCommand read-only port (#416)

The [host check](fvwmcommand/check.py) builds Desktop's real
`bin/FvwmPrompt/cmd/fvwmcommand` from
[1713b24d](https://github.com/gonz0w/aether-desktop/commit/1713b24d9823d2b412b92d6dcb8b96f3977ed19c).
Supply a local Desktop Git repository containing the commit. The check
uses its pinned module tree, including vendor, independent of checkout
changes. Use the Go 1.27.2 archive described below on the development Mac.
Run from the system root with local Unix sockets available.

```sh
timeout 300 python3 -Bu userland/experiments/go-runtime/fvwmcommand/check.py \
  "$DESKTOP" .deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz
```

The [source patch](fvwmcommand/readonly.patch) preserves the upstream
GPL-2.0-or-later terms. It restricts the executable to these two forms.

```sh
FvwmCommand --version
FvwmCommand -f /tmp/f --request '{"version":1,"id":"one","method":"query","resource":"files"}'
```

The command selects Desktop's Query instead of Request. Require a matching
ID even on refusals. The first request sets read-only mode. Only a positive,
correlated admission releases the files query on the same connection.
No UID, environment search or arbitrary command selects a service. The
test links a private temporary host socket in place of the assigned service
path. The responder checks both frames, denial, fragmented and unrelated
records, the six-second deadline, wrong and missing IDs, early close,
exact formatted stdout, status, EOF and fresh invocation. Separately, the
sys-init socket tests deny the X server access to the live module listener.
The kernel parser checks the actual 512-byte sys-init argument record and
rejects truncation. The ordinary 31-byte argument route cannot carry this query.

### Stock SDK comparison

These are host checks. No native executable is installed or run.
The pinned SDK rejects `GOOS=aether GOARCH=amd64`. The existing freestanding
profile supplies its own runtime without the standard library graph for
JSON, Unix networking, contexts, channels and deadlines. For size comparison
the check links a stripped cgo-free stock amd64 ELF at 0x201000 and requires
Aether's application loader to reject it. It measured 3,199,100 bytes and
851 pages including startup, above 1,572,864 bytes and 384 pages. The
comparison image lacks mapped TLS and still requires Linux system calls.
### Installed FvwmCommand for the visible session

Use the same desktop repository and Go archive as above. Desktop main at
[0de2c525](https://github.com/gonz0w/aether-desktop/commit/0de2c525a108e2b24cd3cf9560930f1efab27d88)
has the same FvwmPrompt module tree as 1713b24d. The command version names
the CLI source revision. Run from the Aether root with a fresh output path.

```sh
tool=userland/experiments/go-runtime/fvwmcommand/check.py
sdk=.deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz
timeout 300 python3 -Bu "$tool" --bounded --real "$DESKTOP" "$sdk"
timeout 300 python3 -Bu "$tool" "$DESKTOP" "$sdk" --output zig-out/installed/FvwmCommand
```

The [host control](fvwmcommand/real/README.md) links actual local FvwmMFL
dispatch from the selected source. A separate connection attempts an action
after admission. The command never has an action option. Other controls
corrupt the ID, end the stream or withhold a real reply. Require EOF and
reaping before the next invocation. Only an installed check exercises the
full module and its event loop.

The [port](fvwmcommand/target/port.py) specializes Desktop's options, parse,
run and requestOnce after applying the allowlist. It retains the option
consumption loop and dispatch for the two supported forms. It substitutes
bounded scalar parsing, exact option names, boolean error returns and a
sorted four-space JSON writer for standard library facilities. The build
runs that generated code with host trap replacements, including short
progress, denial, early close, wrong ID, timeout and reuse. Use
`--target-tests` instead of `--output FILE` to run just those controls.
The target uses the same loader, static stack inspection, Go heap, single
thread and TLS as the installed probe. The receipt includes the source
and adapted program digests. Keep Desktop COPYING with the packaged command.

The installed reader is synchronous. It checks the inherited thread clock
with 0x2800f under one six-second absolute deadline. It reads at most 16 bytes
per SK receive, retaining any following record bytes, and bounds repeated
EAGAIN. A completed exchange closes the private socket before writing output.
After uncertain frame progress, process retirement owns cleanup. No background
reader, timeout thread or retry survives a return. The visible owner verifies
all 278 bytes of stdout against the provider-free result before accepting
exit zero. No user-controlled bytes are sent to the serial console.

This profile handles empty subscriptions and provider lists. It rejects
nonempty arrays and does not cover active providers, generic socket paths,
or the other eleven planned Go programs. The four-program headless probe
remains separate.

### Bounded command runtime (#414)

The optional profile shares [the exchange](fvwmcommand/bounded/exchange.go)
between the patched Desktop CLI and the freestanding Go worker. The host
build replaces the call to transport.Query and removes compiler stack
directives. Desktop still owns parsing, formatting and exit status.
Use the same pinned inputs as above.

```sh
g=userland/experiments/go-runtime
sdk=.deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz
timeout 300 python3 -Bu "$g/fvwmcommand/check.py" --bounded "$DESKTOP" "$sdk"
timeout 180 python3 -B -O -m unittest discover -s "$g" -p 'test_*[it].py' -v
timeout 300 python3 -B -O "$g/guest.py" --bounded --prepare "$sdk"
```

Each invocation admits only the fixed files request. One reader processes
up to 32 LF-terminated records of at most 4096 bytes each, including LF.
JSON objects allow four levels, 24 fields total, unescaped printable ASCII
strings, integers, booleans, empty arrays and null. Duplicate names, uppercase key bytes,
unsupported encodings and ambiguous IDs fail closed. Integers stay in decimal
text. Unknown events cannot grant admission. A single six-second deadline
covers both requests. The host uses a private Unix socket with close and join.
The native worker receives only its supervisor's private input and output.
Its cooperative reader parks on empty input and its watchdog cancels it.
The scheduler drains both tasks before the worker can finish.

Use the diskless review and one-attempt procedure below with output directory
`zig-out/go-command-414`. After independent review of that specific digest
and with execution authority, run once.

```sh
python3 -B -O "$g/guest.py" --bounded --boot "${REVIEWED_DIGEST:?}"
```

A supervisor byte selects a 50 ms parent deadline with admission withheld
on launch one, then the normal deadline with reordered fields, unsolicited
events and exact integer 9007199254740993 on launch two. Require cancellation
before the first join, no files query on timeout, exact frames and final
worker output, stale handle refusal and two reclaims. This checks a runtime
slice. The guest does not launch Desktop, resolve a pathname or run the CLI.


## Desktop helper framing

[helper.go](freestanding/helper.go) adapts sendLine and its write-progress
accounting from Aether Desktop transport/session.go at
[c83e5480ec4de0689c4f2d7a574d2b416a6ddd35](https://github.com/gonz0w/aether-desktop/blob/c83e5480ec4de0689c4f2d7a574d2b416a6ddd35/bin/FvwmPrompt/transport/session.go).
The source file SHA-256 is
`d7026bf819b316bff1416bce9055f3bb3b3d7c7c69bd65541b5ada57ac0862f7`.
The adaptation preserves GPL-2.0-or-later and the upstream license text.
The combined experimental worker therefore includes GPL-covered code.
Source and host checks use this retained adaptation, with no mutable sibling
input during builds.

The native workload builds 1000-byte commands and 4096-byte request lines
using dynamic make/append, converts the bytes into strings and frames the
line with a newline. Compiler makeslice, growslice, slicebytetostring and
concatbyte2 use bounded contiguous storage. Live slices and strings survive
collection. Frame rejects NUL, CR, LF, empty lines and over-limit input.
Progress accepts complete and partial writes, rejects invalid counts and
zero progress, and reports failure after partial progress so the caller
can close. The test accounts for 16-byte writes without sending a command.
The host TestFrames covers both ceilings and failures. TestSpans checks
retention through a pointer into an object's final slot, a transitive tail
pointer, object bounds and zeroed reuse.

The complete helper still needs JSON, net, context, deadlines, error values,
session lifecycle and actual command-channel admission. Framing alone grants
no access. Keep desktop commands separate from the X11 listener.

## Private command exchange

[command.go](freestanding/command.go) exchanges actual MFL JSON lines through
caller-bound AENFD001 stdin/stdout. The independently compiled sys-init
[peer](../../../sys-init/prototypes/native-supervisor/go_io.rs) checks every
request byte and replies through the held worker handle. The selected protocol
comes from Aether Desktop transport/request.go at
[52bba4949](https://github.com/gonz0w/aether-desktop/blob/52bba4949/bin/FvwmPrompt/transport/request.go),
SHA-256 `74b12f55fa7c04b54a541b679fe2fd6aea8f2ed54150167dc22289db18c08732`.
The local command and peer code are original BSD-2-Clause. The earlier framing
adaptation retains its GPL terms.

The client requests read-only mode with ID readonly and waits for its explicit
admission. It then queries appearance with ID a and verifies a correlated
version-one successful reply. A second query with ID b receives a deliberately
wrong-ID reply and must reject it. The peer has no command execution path.
An action request fails locally before any write. Reading the output stream as
input returns EBADF. Each call writes at most sixteen bytes or reads at most
four, and input EAGAIN yields to the peer. Each receive uses a 128-byte limit
and at most 100,000 read/yield steps under the existing guest deadline.

This closed client accepts only the three selected request strings and exact
reply encodings. It rejects malformed JSON, wrong IDs, error statuses, EOF and
transport failure. It processes one reply at a time. It provides no general
JSON parser, endpoint discovery, filesystem name or FvwmMFL execution. The host
TestCommandExchange substitutes three-byte writes and two-byte reads, including
EAGAIN, and tests failures. The native peer and client communicate through real
kernel stream operations. Native behavior requires the reviewed guest boot.

Together the three request frames and final completion line occupy 234 bytes
of the existing 256-byte retained output. The 1910-byte peer fits its one-page
limit. Two launches check independent queues, stale handles, normal exit,
closure and reclaim. No X11 endpoint or authority is shared.

## Actual FvwmMFL command dispatcher

The [mfl recipe](mfl/prepare.py) builds two independent native applications.
The Go client and C dispatcher hold opposite ends of two private owner-created
channels. The ABI17 owner transfers the endpoints once, checks normal exits,
reclaims both domains and repeats for three generations. The Go clock/GC witness
above retains its own AENFD001 profile and source path.

[sources.json](mfl/sources.json) pins the actual Aether Desktop source at
[39dbcd3ff970d9685cd372b0753fd15b400dec18](https://github.com/gonz0w/aether-desktop/commit/39dbcd3ff970d9685cd372b0753fd15b400dec18).
The C recipe compiles unchanged request.c, cJSON.c and background_plan.c. It
extracts the unchanged parser/read-only guard and local-dispatch statements from
client_request, plus the complete client_local_result, request_add_strings and
event table. Every included source/header is hash-checked before selection.
The original stream.h guard omits unused Xlib/libevent stream declarations.
Its required limits and event constants come from the pinned original headers.
The wrapper accepts set_mode and connection queries and rejects other routes.
It also denies capabilities, whose complete upstream snapshot advertises APIs
outside this trial. The original mfl_request_is_action gate refuses a valid
settings-preview action after read-only admission. The original parser rejects
a duplicate JSON ID. Original mfl_request_reply and cJSON produce every reply.

This is a selected native module implementation with a narrow channel adapter.
The Go client requests read-only mode, queries connection state, verifies the
correlated real reply, tests the real action refusal and duplicate-ID error,
then exits. It checks a foreign channel refusal. Reads and writes make bounded
short progress, yielding on EAGAIN. Its exact expected reply encodings are checked
against the actual host dispatcher output before preparation can succeed.
The C dispatcher has no core command, X11, environment-selected socket or device
access. It keeps one fresh process-local connection record and a 32 KiB cJSON
arena. The arena resets only after every live allocation is freed.

Run from this development worktree with verified SDK and pinned source files.
The output zig-out/go-mfl-414 must be absent. Preparation builds and tests the
actual dispatcher on the host, verifies both target images and malformed ELF
controls, checks the complete envelope and truncation control, then reads the
embedded envelope back from the ISO. Each subprocess is bounded at 180 seconds.
Keep the aggregate preparation under 300 seconds.

```sh
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/go-runtime -p test_mfl.py -v
timeout 300 python3 -B -O userland/experiments/go-runtime/mfl/prepare.py --prepare /path/to/pinned/aether-desktop /path/to/verified/sdk .deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz
```

The initial Go image measures 28,164 bytes and 53 pages including startup.
The C image measures 89,848 bytes and 47 pages. Each fits the existing 640-page
application trial. The owner occupies 960 bytes in the existing ABI17 profile.
Preparation stores compact mfl-*.json receipts under build/. The source recipe,
source pin and notices remain the authority for upstream licenses. The selected
module statements retain GPL-2.0-or-later, cJSON retains its MIT terms, and the
local adapter/runtime retain BSD-2-Clause. Package origins are go-command-client
at /usr/libexec/aether/go-command-client and mfl-command-peer at
/usr/libexec/aether/mfl-command-peer. These names select no service activation.

Freeze source and review the printed candidate identity and bounded run before
execution. The integrating lead may use the authorized one-shot development run.

```sh
python3 -B -O userland/experiments/go-runtime/mfl/prepare.py --boot "${REVIEWED_DIGEST:?review the prepared candidate}"
```

The runner uses q35 TCG, one CPU, 256 MiB, no NIC/data disk, a private firmware
variables copy and a 30-second deadline. A digest mismatch or an occupied attempt
file refuses before QEMU. Require six normal exit records across three pairs,
supervisor result 100, six reclaims and the exact connections pass marker. Stop
on any mismatch, preserve compact diagnostics and confirm process termination
before removing owned images, sources and caches. The host tests and ELF fit
alone establish no native execution or desktop session result.

## Diskless development boot

The separate [sys-init witness](../../../sys-init/prototypes/native-supervisor/go_io.rs)
runs the pinned ELF twice under [AENFD001](../../../docs/NATIVE-IO.md).
It uses the existing 128-page supervised profile, which is smaller than
the application trial. No kernel options raise quotas. Its 32 deterministic
bootstrap bytes are development data only. This program never requests entropy.
The witness verifies the exact retained stdout bytes, normal exit, closure
and old-generation refusal inside the guest. Serial receives lifecycle
records and the final verdict. The program's text stays on the worker stream.

Run from a dedicated public development worktree with the archive above,
the verified boot inputs in .deps, Rust 1.98.0 with x86_64-unknown-none and
the versions in boot/dependencies.json. Keep the release environment unset.
The output path zig-out/go-guest-414 must be absent before preparation.

```sh
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/go-runtime -p test_guest.py -v
timeout 300 python3 -B -O userland/experiments/go-runtime/guest.py --prepare .deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz
```

Preparation reuses fit.py, pins the worker SHA-256, compiles the one-page
supervisor and reads the envelope back from the ISO. Before boot, freeze
the source and review the printed hashes, inputs, exact candidate digest,
limits, oracle and run authority in #414. Each new ISO needs its own review.

```sh
python3 -B -O userland/experiments/go-runtime/guest.py --boot "${REVIEWED_DIGEST:?review the prepared candidate first}"
```

The existing I/O smoke runner uses one TCG CPU, 256 MiB of VM memory, no
NIC or data drive, a disposable firmware variables copy and a 30-second
deadline. The attempt file is created exclusively before QEMU starts.
Failure consumes the attempt. Confirm stop and preserve diagnostics before
cleanup or replanning. On success require supervisor result 100 with two
reclaims before the exact native I/O pass line and no panic. Record the
hashes and relevant serial lines in #414. After confirmed stop remove the
owned output directory and retain the compact fit receipt. This boot
exercises the experimental supervisor directly. Running through the
persistent Zsh runner and checking an actual desktop helper remain open.

The [live manager observation adapter](mfl/live/README.md) extends the actual-module
checkpoint with an observed window XID/name and the Go validator. Its combined
profile and native acceptance are owned by #416.

The [standalone module experiment](mfl/standalone/README.md) connects Go to the
full FvwmMFL process and validates two manager-observed windows.

### Native command fault fixture

Use the same inputs as the [visible command](#installed-fvwmcommand-for-the-visible-session)
and a fresh directory for the dedicated two-session fixture.

```sh
timeout 300 python3 -Bu "$tool" "$DESKTOP" "$sdk" --command-faults --output zig-out/faults/FvwmCommand
```

The receipt records `command_faults: true` and hashes the test entry point.
The same startup checks authenticate slot 4 and its generation before the
fixture selects the first PID (12). That process calls the generated CLI
five times on the packed argv. Each call must return 1. The first four
must finish before six seconds with no transport error. The last must
take at least six and less than twelve seconds on the granted monotonic
clock. Status 74, 75 or 76 indicates a failed assertion. The expected
first process exit is 1. A new process runs the ordinary query in the
second session and must exit 0.

See [the paired supervisor](../../../docs/NATIVE-DESKTOP.md#command-fault-fixture)
for the private receipt, stream controls and teardown checks.
