# Experimental native desktop loader

The opt-in desktop profile provides loader capacity for the real `fvwm3` and
`FvwmMFL` images, packed startup arguments and two inherited module pipes.
Ordinary profiles retain their existing limits. The host checks use the real images. A
separate diskless x86_64 QEMU guest runs a dedicated memory workload.

## Profile and capacity

Select the ABI31 filesystem Owner stack with `-Dnative-fs-application-profile=true`
and `-Dnative-desktop=true`. The kernel-check command below compiles the kernel
without consuming or validating the image. Set `image` to an absolute path.

```sh
zig build kernel-check -j2 -Dsmp=false -Dnative-c-image="$image" \
  -Dnative-memory=true -Dnative-memory-large=true -Dnative-image-large=true \
  -Dnative-backing=true -Dnative-service-memory=true -Dnative-threads=true \
  -Dnative-thread-pair=true -Dnative-thread-reuse=true \
  -Dnative-thread-origin=true -Dnative-service-workers=true \
  -Dnative-clock=true -Dnative-entropy=true -Dnative-rtc=true \
  -Dnative-service-block=true -Dnative-service-cleanup-trace=true \
  -Dnative-service-channel=true -Dnative-service-channel-wait=true \
  -Dnative-service-activation=true -Dnative-service-zpl-budget=true \
  -Dnative-process-freeze=true -Dnative-process-copy=true \
  -Dnative-process-exec=true -Dnative-signal-actions=true \
  -Dnative-signal-public=true -Dnative-copy-signals=true \
  -Dnative-runner-local=true -Dnative-parent-identity=true \
  -Dnative-pipeline-capacity=true -Dnative-session-lifecycle=true \
  -Dnative-fs-session=true -Dnative-fs-session-init=true \
  -Dnative-fs-owner-data=true -Dnative-fs-owner-stack=true \
  -Dnative-fs-application-profile=true -Dnative-desktop=true
```

The kernel validates the complete boot memory map and collects page-aligned
usable ranges above 1 MiB, including fragmented memory above 4 GiB. The
supervisor reserves 128 contiguous pages. The ordinary desktop probe
reserves 8,192 engine pages across the usable ranges. The installed desktop
sizes the filesystem service from the remaining usable pages as shown below. Half the remaining pages are retained as system
headroom. Application frames, ledgers and page tables share the other half.
The former fixed 40,960-frame application ceiling no longer applies. The
supervisor mappings and metadata share an architectural 512 GiB virtual window.
Application capacity is derived from usable RAM and ranges from 7 to 126
processes. Slots 0 and 6 remain reserved for the engine and supervisor.
Applications share the pool, with no guaranteed per-slot share. The host loader fixture uses 45,500 frames.

The installed profile uses these thresholds after the supervisor reservation.
They allow for boot files, firmware and reserved regions below nominal RAM.
The package writer and cold reader use the same rule.

| Usable memory | Engine budget, including its image |
| --- | --- |
| Below 384 MiB | 32 MiB |
| 384 MiB to below 3 GiB | 64 MiB |
| 3 GiB to below 6 GiB | 128 MiB |
| 6 GiB to below 12 GiB | 256 MiB |
| 12 GiB and above | 512 MiB |

Above 32 MiB the engine uses a separate supervisor-only alias starting
64 MiB into the backing window. Its ledger, alias leaves and user tables
follow the application leaves in the charged metadata region. The engine
retains exclusive scatter frames. A mapping scan uses a 1 KiB bitmap per
window and carries free runs across windows.

The sizing target is 16 GiB, eight virtual CPUs, 2560 × 1440, sixteen
terminals, an editor and concurrent builds. With 15.5 GiB of usable memory
the host planner assigns 512 MiB to the engine, 126 process slots, about
3.35 GiB to shared application frames and 4.15 GiB to mapping structures
and metadata. It leaves 7.5 GiB outside those pools. These figures describe
reservation arithmetic. Workload throughput, CPU scaling and interactive
capacity still need guest measurements.

Admission still requires a file of at most 5 MiB, at most 1,280 startup
pages including stack and load segments within `[0x200000, 0x800000)`.
Page tables, virtual ranges and process slots remain bounded.

## Stack reservations and first access

The desktop filesystem supervisor (Owner) has 16 zeroed, writable,
non-executable pages in its existing partition. The 64 KiB stack spans
`[0x7f2000, 0x802000)` with an unmapped page on each side. The ABI31
entry pointer stays at `0x802000 - 8`. The stack is resident from startup.

Each application has a private 8 MiB virtual stack range, including the
existing 64 KiB startup mapping at `[0x08000000, 0x08010000)`. The initial
stack pointer stays at `0x0800c000`. The lower portion starts empty. Only a
user read or write to an absent page in `[0x07810000, 0x08000000)` can
grow it. The local kernel checks the live process and its memory grant,
reserves a free backing slot and leaf table, clears one 4 KiB page and
maps it writable and non-executable. Reloading CR3 resumes the faulting
instruction. Protection, instruction fetch, guard and out-of-range faults
or exhausted resources follow the existing terminal fault path.

Image, heap, TLS, stack and other resident application pages all use
the shared pool. The kernel tracks private frames through sparse kernel
mappings for each slot. The single CPU serializes admission with allocation.
The initial stack is eager. Its 8 MiB virtual range does not guarantee
8 MiB of physical memory.

## Anonymous mappings

A desktop application reserves virtual addresses, page-table space and
one unit of capacity per page at mmap time. Query `0x22000` reports
unreserved capacity in RAX. This equals free physical frames minus
untouched reservations and credits held for shared frame copies. The total in R8 is the boot-sized application
pool. Other mappings or processes can consume the remaining capacity
between calls. Over-budget requests return ENOMEM without publication.

The first permitted user data access takes a private 4 KiB frame, clears
it and retries the instruction. A write to a read-only page, instruction
fetch or access to PROT_NONE cannot allocate a frame. Protection can
change before or after first access. Kernel copies require resident user
buffers, so callers must touch new buffers before passing them to syscalls.

Fork reserves the child's full commitment before publication. Resident
frames, including read-only pages, are shared with write-protected translations
while each process retains its logical permissions. A permitted user or kernel
write creates a private frame. Untouched anonymous pages remain absent in the
child. Exec can reuse outgoing capacity after detachment. Unmap, replacement
and reclamation cancel unused reservations. The last reference to a resident
frame is scrubbed and verified before reuse. Translation flushes precede reuse.
General VM objects remain under [VM-01](https://github.com/gonz0w/Aether/issues/31).

## Threads and executable admission

Applications receive generation-bound memory and thread grants. The runtime exposes all
32 reserved worker records per application at every admitted process count.
The [host budget](PERSONAL-VM.md#check-workstation-sizing-on-the-host)
uses the same process, channel and worker limits. The auxiliary vector entry `0xa006` supplies the thread grant.
Use `0x28006` with the 96-byte descriptor. A worker needs separate resident,
writable anonymous stack and TLS ranges and a PROT_NONE page immediately
below its stack. A process can admit up to 65,536 workers over its lifetime.
While workers are outstanding, domain-wide channel waits return EINVAL.
Active thread ranges stay pinned until exit. Process freeze requires all
workers to retire. TIDs change on reuse, and clear-TID and retirement follow the
existing thread operations.

The supervisor may stage an executable in the third cache with its supervisor
grant. Operations `0x2300c` through `0x2300f` begin an upload, append sequential
chunks of at most 64 KiB, validate and seal the image, and revoke the grant.
Pass `0xa001` in RDI. Begin takes the byte length in RSI and returns a grant.
Append takes that grant in RSI, the source address in RDX, the chunk size in
R10 and the next offset in R8. Seal and revoke take the grant in RSI.
Clear unused operands. Launch with `0x23002`, the sealed grant in RSI, zero
in RDX, the argument record in R10 and a fresh channel pair in R8 and R9.
With a live, ready filesystem engine and no prior application admissions,
the first launch takes slot 1. Subsequent launches and copies select an
available slot from 2 upward, skipping the supervisor.
A frozen application outside slot 1 can also take the grant in RDX for
`0x23007`. Publication of an already copied image can follow revocation.
The 5 MiB image and 1,280 startup-page limits still apply. Invalid images,
out-of-order chunks and stale grants are refused.

## Launch contract

The `AENFS020` envelope contains the engine and an `AENMX013` payload.
Caches one and two hold the manager and module. Cache three is reserved.
The host fixture substitutes module bytes for the engine and reserved image.
Never boot or distribute this fixture.

The Owner adapter in
`sys-init/prototypes/native-filesystem-session/desktop_exec.rs` packs
512-byte argument records for a first-generation manager in slot 1
(`0x23002`) and module replacement in its copied child in slot 2
(`0x23006`, then `0x23007`). Each process needs a fresh Owner RPC pair. A
supervisor copy request with destination zero selects a free application slot.
The source must be frozen with its current token, and
each child needs a fresh channel pair. Reclaimed slots can be reused with a new
generation. Exhausted generations are refused. The existing module image `0xc002` remains available.
The loader fixture starts the manager on display `:0` with a module path
and a StartFunction for FvwmMFL. The module receives its path, write FD, read FD, `none`,
window and context in lowercase hexadecimal. The integrated test uses
`6 3 none 0 8` after the path. Only those two pipe ends may survive exec in the pipe table. A console
would require a separate inheritance decision.

The Owner must authenticate the fork and keep admission closed through
replacement. Confirm the token, cache and generation via `0x23008` before
retiring the child factory and queuing the 304-byte `AEFDB001` descriptor
record in the Owner workspace. Publish via `0x23009` only after queuing
succeeds. Transfer the record after publication so the new client can
drain the 256-byte channel while the Owner sends it. Contain the
session on ambiguous replacement or a later failure.

## Host checks

The checks use Python 3, Zig 0.16.0, Rust 1.98.0 via rustup and Homebrew
Clang 21.1.8 with the macOS SDK selected by `xcrun`. The Rust Owner build
selects `--cfg native_package_hash` for the two-pipe stream implementation
and its factory retirement operation. This selection is
local to the Rust dependency graph. The desktop kernel excludes the
package hash profile. Install the `x86_64-unknown-none` Rust target.

From the repository root, build the opt-in processes with an absolute path to
the Aether source tree, then pass the resulting absolute image paths to the
loader check.

```sh
python3 /absolute/fvwm3/tools/maintenance/aether_wm.py \
  --sdk /absolute/sdk --runtime /absolute/runtime --clients /absolute/clients \
  --compiler-rt /absolute/compiler-rt --output /absolute/new-output \
  --process-sources /absolute/Aether
python3 -B tests/check_desktop_loader.py \
  /absolute/new-output/stage/usr/local/bin/fvwm3 \
  /absolute/new-output/stage/usr/local/libexec/fvwm3/1.1.6/FvwmMFL
```

The loader runs `tests/check_desktop_traffic.py`, including four C suites.
It passes real C requests to `sys-init/scripts/check-desktop-owner.py`,
replays the replies in C and uses the captured arguments in the Zig loader.
The transcript exercises both directions of the pipes and an empty read.
The host supplies kernel control results and channel observations.

To retain the checked ABI31 code separately, run
`python3 -B sys-init/scripts/measure-desktop-owner.py --output NEW_FILE`.
The earlier cross-link used 47,608 code bytes and 3,656 of 4,096 runtime
bytes. The conservative stack estimate was 8,032 of 65,528 usable bytes, leaving 57,496 bytes.
The desktop supervisor code budget is now 65,536 bytes within its existing
partition. The ordinary Owner retains its 49,152-byte limit. Measure stack use
again with any compiler or profile change.

The loader check calls the real fault handler with synthetic fault addresses
and error codes. It checks sparse allocation, zeroing, guards, denial without
partial updates, private copies and clean replacement. To verify the memory
planner, startup contract, Owner mapping and stack inspector separately, run

```sh
zig test kernel/desktop_vm_tests.zig
zig test kernel/boot_backing.zig
zig test kernel/arch/x86_64/backing_pool.zig
zig test kernel/native_memory.zig
zig test kernel/native_launch.zig
python3 -B -m unittest discover -s tests -p test_fs_owner_stack.py
python3 -B -m unittest discover -s tests -p test_owner_stack_constants.py
```

## Native musl and filesystem workload

An opt-in candidate uses an Aether native SDK to build the musl pthread
application and its filesystem loader. Supply the SDK during preparation.
Review the resulting manifest before its single-use boot.

```sh
python3 -B tests/check_desktop_vm.py --prepare .tmp/vm-runtime --ram-mib 256 --runtime-sdk /absolute/native-current/sdk
python3 -B tests/check_desktop_vm.py --boot .tmp/vm-runtime --sha256 "$runtime_digest"
```

The workload uses the real AF07 client with an immutable read-only USTAR
AFSRPC07 miniature server. It exercises executable loading and musl pthread
lifecycle under memory pressure, including refusal and recovery after the
pressure peer returns frames. Memory query `0x22000` reports the application
worker capacity in R9 for the opt-in desktop musl mode. The server is a test
fixture and does not establish OpenZFS or general POSIX support.

For [#431](https://github.com/gonz0w/Aether/issues/431) both reviewed QEMU
guests reached zero free application frames. Replacement returned ENOMEM
and the original process resumed with its data intact. After the pressure
peer exited, the supervisor retried with the same sealed static ELF. The
musl program checked pthread creation under pressure, synchronized two
workers with separate initialized TLS, joined both and reused a worker slot.
Both guests returned all frames and reservations. The expanded workload also
checked detached workers and six thread-specific-data destructors.

| Guest RAM | Frames touched by pressure allocation | Frames returned / total |
| --- | --- | --- |
| 256 MiB | 16,820 | 16,866 / 16,866 |
| 512 MiB | 44,881 | 44,927 / 44,927 |

## Persistent executable candidate

The selected sys-init Owner can stage `thread` through its existing AF07 root
connection. It checks the complete file against a selected size and SHA-256
before sealing and launching the image. The connection remains with the Owner
for normal session shutdown. The candidate uses a pinned OpenZFS engine and a
separate test supervisor to seed one executable into a guarded disposable
1 GiB pool. The second 512 MiB guest cold-opens that stopped pool and launches
through sys-init. Each guest must export the pool and stop cleanly.

```sh
python3 -B tests/check_desktop_vm.py --prepare-pool .tmp/pair --deps /absolute/path/to/.deps
python3 -B tests/check_desktop_vm.py --boot-pool .tmp/pair --sha256 "$pair_digest"
```

Review the pair and its digest independently before the single-use boot sequence.
Both reviewed 512 MiB guests passed for [#433](https://github.com/gonz0w/Aether/issues/433).
The seed wrote and read back the 35,264-byte static musl program and exported
the pool. After the stopped disk was checked, the cold Owner verified the file,
started the program, completed descriptor startup and collected clean program
and service exits. The service exported the pool and the Owner reclaimed both
processes before halting. The cold image contained the expected size and hash,
with trapping cache entries. Installed graphical and release qualification remain
open.

The linked Owner used 56,904 of 65,536 code bytes and 3,656 of 4,096 runtime
bytes. Its conservative static stack estimate was 8,336 of 65,528 usable bytes.
This estimate does not measure live stack high-water use.

## Installed desktop executables

Supply both installed binaries to select the AF07 manager and module roles.
The normal session stages the manager, then stages the authenticated module
request for fork and exec. It queues startup and preserves the selected pipes.

```sh
python3 -B sys-init/scripts/measure-desktop-owner.py --desktop-manager /absolute/fvwm3 --desktop-module /absolute/FvwmMFL
python3 -B sys-init/scripts/check-desktop-program.py --desktop-manager /absolute/fvwm3 --desktop-module /absolute/FvwmMFL
python3 -B tests/check_desktop_vm.py --prepare-pool .tmp/desktop-pair --deps /absolute/.deps --desktop-prefix /installed/usr/local
python3 -B tests/check_desktop_vm.py --boot-pool .tmp/desktop-pair --sha256 "$pair_digest"
```

The measure command also accepts `--desktop-entry manager` for `fvwm3 -V`
or `--desktop-entry module` for a standalone module diagnostic. The expected
exit statuses are zero and one respectively. These are entry checks. The normal
session is selected by omitting `--desktop-entry`.

Review the three single-use guests and their digest before boot. The separate
writer uses verified historical AF07 inputs from the retained SDK checkout and
delivery records. It writes fixed names in chunks up to 512 KiB. Each cold
image carries the size and hash pins and trapping cache entries. A separately
reviewed matching writer may be supplied with `--writer PATH --writer-sha256
DIGEST`. The host loader passed for the real binaries in cached and staged
modes. Use the process build from [Desktop #507](https://github.com/gonz0w/aether-desktop/pull/507)
and the desktop runtime built with `--desktop`. The desktop mapping calls
read the current memory capability from auxv before pthread initialization
and after the child rebind. FVWM checks its three reserved streams with
`reopen_fd()`. In each session only the manager matching the current
desktop epoch can query console metadata with musl `fstat` on descriptors
0 through 2 after consuming its greeting and before its first request.
Both channel capabilities must still match their live endpoints. Later descriptor changes belong to the client and
Owner. General descriptor metadata remains open.

Only the private installed probe uses a 180-second deadline per guest and
an 18,000-tick ceiling. It omits successful channel wait traces while
retaining errors and the 4 MiB serial bound. The seed verified 3,739,592
bytes of `fvwm3` and 322,248 bytes of `FvwmMFL` in a guarded disposable
pool. Each cold guest ran a fresh sys-init Owner against that same pool.
The host checked the stopped media at every handoff.

| Offline 512 MiB guest | Application status | Halt ticks | Processes reclaimed |
| --- | --- | ---: | ---: |
| Seed and readback | Writer exited 0 | 5,243 | 1 |
| Cold manager | `fvwm3 -V` exited 0 | 5,752 | 2 |
| Cold module | Standalone `FvwmMFL` exited 1 | 2,107 | 2 |

All three guests exported cleanly and passed for
[#435](https://github.com/gonz0w/Aether/issues/435). The standalone
status confirms the expected unsuccessful exit without a manager. The
check did not capture stderr or identify the exact error branch.

The normal session Owner measured 57,816 of 65,536 code bytes and 3,656 of
4,096 runtime bytes. Its conservative static stack estimate was 11,528 of
65,528 usable bytes. Graphical session and release qualification remain open.

## Manager and module together

Use the process build paired with [#439](https://github.com/gonz0w/Aether/issues/439)
for this separate check. To measure the joint Owner, add
`--desktop-entry joint` to the matched two-file measurement. Add `--joint`
to the installed `--prepare-pool` command above with a fresh directory.
Review both sealed candidates before using the same `--boot-pool` command.
The guarded writer runs first. After verified export and shutdown, one cold
guest imports the disk. The installed profile limits apply to both guests.

Sys-init starts `fvwm3 --aether-ipc-check` with a fixed environment.
The manager creates two nonblocking pipes and a socket pair before fork.
Across exec the child keeps its two module pipe ends and socket 17.
Socket 16 has close-on-exec set. Before libevent can reuse an FD, the
module checks both slots, sends a tag on 17 and closes it. The manager
requires the tag and EOF on 16 after dropping its own copy of 17.

The module uses its libevent poll base, wakeup pair and buffered callbacks.
It binds `/tmp/f` in the session’s volatile socket filesystem and sets mode
0600. The manager receives normal startup frames and checks the environment,
message mask and socket metadata. It connects, verifies the greeting and
sends a SetEnv command and JSON barrier. The headless check admits only its
expected display-independent commands. The regular module dispatcher uses
a context without a window or pointer. FVWM must actually change the
environment and execute Send_Reply. The client checks the correlated
MX_REPLY result. Shutdown requires socket and pipe EOF, exact child wait,
and ENOENT for the removed node.

The oracle checks fourteen observations by slot, generation and offset.
The child checks inheritance (172), arguments (163) and listener setup
(169) in order. Parent return (162) may interleave. Startup (170) and
greeting (171) precede the queued barrier (164) and observed edit (173).
Those two observations can race, as can the completed dispatch (165) and
processed response (166) after flushing. EOF (167) can race child exit.
Both must precede wait (168) and node removal verification (174).
Manager exit precedes engine export completion and three reclaims.

Only the joint profile reserves one non-renewable 1,500-tick shutdown
window from authenticated manager termination through export and halt.
The 18,000-tick guest ceiling and 180-second host timeout still apply.
Other profiles retain the 500-tick drain. Installed guests print a separate
exit tick for each process so the manager-to-engine interval can be checked.

The joint Owner measured 63,376 of 65,536 code bytes, 4,032 of 4,096
runtime bytes and an estimated 11,560 of 65,528 usable stack bytes.

The first installed dispatch run reached listener setup, then fvwm3
faulted in monitor_get_current while expanding a literal command before
opening a display. The corrected Aether build skips that query for
literals when no display is open. A fresh reviewed pair passed all
fourteen observations. The writer halted at 5,017 ticks. In the cold
guest FvwmMFL, fvwm3 and the engine exited zero at 4,873, 4,875 and
5,254 ticks. Export and three reclaims completed by halt at 5,256 ticks.
See [#444](https://github.com/gonz0w/Aether/issues/444) for both pairs.
This check excludes commands that require a graphical session.

### Earlier stream descriptor check

The first joint run with socket descriptors completed the protocol and
both applications exited zero, then the supervisor faulted while waiting
for export. Its common trap did not identify the error. Timing suggested
expiry of the short drain. A separately reviewed fresh pair with the
longer joint window and exit tracing passed. The writer halted at 5,494
ticks. The module, manager and engine exited zero at 5,403, 5,405 and
5,833 ticks in the cold guest. Export and all three reclaims completed
by halt at 5,834 ticks. The measured 428-tick manager-to-engine interval
is below the old threshold, so this run does not prove the original cause.
See [#439](https://github.com/gonz0w/Aether/issues/439) for the hashes
and failed attempt.

### Earlier private stream check

The first cold attempt stopped at child exit 114. The old fork adapter
expected the auxiliary terminator one pair too early. The corrected
desktop adapter verifies the thread grant and updates all four grants
before returning to musl. A separately reviewed fresh pair passed.
The seed verified 3,744,264 bytes of fvwm3 and 325,344 bytes of FvwmMFL
and exported at 4,993 ticks. The cold guest recorded all eight markers,
three zero exits and three reclaims at 5,174 ticks. Both stopped media
checks passed. [Issue #437](https://github.com/gonz0w/Aether/issues/437)
records the exact candidate and result hashes.

## Native memory check

Use the [freestanding probe](../tests/desktop_vm/README.md) with the
pinned boot dependencies, Zig, xorriso, QEMU and Homebrew LLVM and LLD 21.
Prepare fresh ignored directories with other source writers stopped.
Review both manifests, the probe, kernel and launch settings. Set
`small_digest` and `large_digest` to the independently reviewed SHA-256
values of the respective `candidate.json` files. Each boot consumes its
candidate. Stop on any unexpected result before the next boot.

```sh
PYTHONPATH=tests python3 -B -m unittest test_desktop_vm
mkdir -p .tmp
python3 -B tests/check_desktop_vm.py --prepare .tmp/vm-small --ram-mib 256
python3 -B tests/check_desktop_vm.py --prepare .tmp/vm-large --ram-mib 512
python3 -B tests/check_desktop_vm.py --boot .tmp/vm-small --sha256 "$small_digest"
python3 -B tests/check_desktop_vm.py --boot .tmp/vm-large --sha256 "$large_digest"
python3 -B tests/check_desktop_vm.py --compare .tmp/vm-small .tmp/vm-large
```

The probe selects `-Dnative-desktop-vm-probe=true` with the desktop profile.
Each boot uses one TCG CPU, disposable firmware variables, no network and
no data disk. The harness allows 60 seconds per boot. It requires the
same kernel and workload with higher application capacity on the larger
guest. The probe runs multiple processes on the single CPU. It checks stack faults,
sparse access, refusal, unmap and zeroed reuse. Three forks exercise concurrent
children, inherited data, independent writes, slot recycling and generation
changes. A larger guest also exercises a 161 MiB reservation. Guard and
protected reads must terminate, stale handles must be refused, and all frames
and reservations must return before `AETHER DESKTOP VM PASS`. The expanded probe
also exercises staged ELF validation, six concurrent helpers, replacement,
guarded thread stacks, TLS, TID retirement and reuse.

Both reviewed QEMU guests passed the freestanding probe for
[#429](https://github.com/gonz0w/Aether/issues/429). Each ran six concurrent
helpers, admitted three worker threads over two lifetimes of the first stack
and reclaimed ten processes. The figures below are specific to these boots.
The worker budget is divided among the available application slots.

| Guest RAM | Application slots | Workers per application | Frames returned / total |
| --- | --- | --- | --- |
| 256 MiB | 7 | 32 | 16,883 / 16,883 |
| 512 MiB | 13 | 19 | 44,944 / 44,944 |

## Remaining integration

The current selector admits two named roles in the provisioned dataset.
Deployment, general executable lookup, live Owner stack high-water usage
and interactive desktop memory demand remain open.

The opt-in Clang client links the musl fork and shim and routes the selected
module through two nonblocking pipes. The [client contract](../userland/experiments/filesystem-service/fd-desktop.md)
describes descriptor admission, socket limits and the closed exec request.
The joint check uses real module frames with a headless manager peer.
Display-dependent commands, wider client access, persistent socket nodes
and installed graphical qualification with Go and X.Org remain open.

## Four installed programs for #246

This build-only path selects an installed descriptor ABI separately from the
two-image IPC check. The trusted build inputs are an Origins manifest and
a payload receipt with independently reviewed SHA-256 digests. The manifest
uses the desktop development schema with launch_abi set to
`aether-installed-af-unix-v1`. The receipt binds every payload to that
manifest. Keep the source notices and dependency records in the staged root.
The staging tool invokes pkg-mgr registration and verification without
activating anything.

| Program | Package path | File in the private test pool | Slot |
| --- | --- | --- | --- |
| FVWM | usr/local/bin/fvwm3 | fvwm3 | 1 |
| FvwmMFL | usr/local/libexec/fvwm3/1.1.6/FvwmMFL | FvwmMFL | 2 |
| X.Org | usr/libexec/aether/Xvfb | Xvfb | 3 |
| Go command client | usr/libexec/aether/go-command-client | go-command-client | 4 |

### Rebuild the installed package inputs

Use the local [Origins #26](https://github.com/gonz0w/Aether-origins/issues/26)
selection `packages/inputs/aether-desktop-installed.json`, the guarded SDK,
the source archives reviewed there and a fresh output directory. No build
uses a sibling checkout implicitly. Build the libraries, rendering dependencies
and keymap as described in the [X.Org recipe](../userland/experiments/x11/README.md).
From the system root build the installed descriptor archive.

```sh
mkdir -p zig-out/installed
python3 -B userland/experiments/filesystem-service/desktop-service.py \
  --sdk "$SDK" --output zig-out/installed/descriptor.a
```

Check the archive against
`b3045914e07fe8a014cee7c0c9cfdbe4d6450a423c89f26f0cadaa1206a2e0a8`.
Follow the installed X.Org recipe to seal the local inputs and link Xvfb.
Build the [Go helper](../userland/experiments/go-runtime/installed/README.md)
with the same selected compiler archive used for its license. The helper
performs a finite read-only exchange and exits. The server has an embedded
keymap and listens only on the session's X11 endpoint.

Supply absolute physical paths. PAIR is Desktop #52's installed client candidate
directory containing stage, cJSON-LICENSE.txt and compiler-rt-LICENSE.TXT. LICENSES is the
matching client overlay's sysroot/usr/share/licenses directory. The overlay
tree digest in that build receipt is
`491ce492e97ca3e2b697bb151958190eb090827517660350a8505e09a6378411`.
BUNDLE must be absent. The collector checks each input against the reviewed
receipt before writing any payload. It reads named regular notice members
without unpacking the source trees.

```sh
ORIGINS_SHA=626066d5f9cdeca1e06aa22f2321d42ef7aa05455fd89f090ef7cf0b5af0c9bd
RECEIPT=pkg-mgr/fixtures/desktop-development/installed.json
RECEIPT_SHA=b632962ee5fadda8a0ed811641e98185a0837c99f53fbf1aba569487cf36cda7
python3 -B pkg-mgr/fixtures/desktop-development/bundle.py \
  --receipt-sha256 "$RECEIPT_SHA" --manifest "$ORIGINS_MANIFEST" \
  --xserver userland/build/xvfb-installed/Xvfb.elf \
  --go zig-out/installed/go-command-client --pair "$PAIR" --licenses "$LICENSES" \
  --sdk "$SDK" --x11 "$X11_ARCHIVES" --compiler "$GO_ARCHIVE" --bundle "$BUNDLE"
```

The [Desktop #52](https://github.com/gonz0w/aether-desktop/issues/52)
pair uses the installed X11 alias and FIONREAD adapter. Build the client
overlay with this tree's XCB recipe. FVWM opens display :0 through Xlib
and libxcb. The Unix opener initializes the entire address before connect
so the adapter can retain strict padding checks. Package admission alone
does not verify the live X11 exchange or shutdown.

### Stage and prepare

Run from the system root. Supply a new private pkg-mgr root, a fresh
preparation directory and the existing pinned OpenZFS build dependencies.

```sh
python3 -B pkg-mgr/tools/desktop-development.py \
  --manifest "$ORIGINS_MANIFEST" --manifest-sha256 "$ORIGINS_SHA" \
  --payload-receipt "$RECEIPT" --payload-sha256 "$RECEIPT_SHA" \
  --bundle "$BUNDLE" --root "$PKG_ROOT"
python3 -B tests/check_desktop_vm.py --prepare-pool "$NEW_DIR" --deps "$DEPS" \
  --joint --desktop-prefix "$PKG_ROOT" --package-pins "$ORIGINS_SHA" "$RECEIPT_SHA"
```

Preparation reconstructs the package records using the current pkg-mgr
recipe and the two reviewed pins. It compares the original staging tree
against that reconstruction before capturing the four AEDSK002 images.
A pending replacement, changed recipe, changed dependency, extra record or
unlisted payload stops the build. The package profile requires a fresh
writer and cold verifier. Supplying an external writer is refused.

### Installed OpenZFS layout

The isolated desktop pool stores the four executables at the package paths
above and the notices under `/usr/share/licenses`. The dataset also carries
`/var/db/pkg-mgr/state/world`, the four v2 records in
`/var/db/pkg-mgr/state/packages` and the manifests, dependencies, build
records, origins, receipt and result in `/var/db/pkg-mgr/desktop-evidence`.
There is one file per installed path. The staged directory structure and
fixture marker stay on the host. The current selection has 146 files and
66 directories. Directory creation keeps the existing single-user owner
1000 and mode 0700. Program modes are 0755, notices 0644 and records 0600.

Only the seed engine contains compressed payloads. Use Python 3.14 with
zstd 1.5.7 for this build. A 320 KiB output region and 192 KiB static
OpenZFS decoder workspace share the original 512 KiB seed buffer. Identical
chunks share compressed storage. Each namespace and write operation retires
before buffer reuse. The writer creates the result record last. Neither
that record alone nor a partial tree admits a session. A failed seed needs
a fresh private fixture. In-place repair and upgrade are outside this profile.

The filesystem service checks the tree before its AF07 handoff on both
seed and cold import. The cold table has only component names, parent
indices, metadata, file sizes and digests. Checks cover parent and link
counts, directory membership, UID/GID, ACLs, modes and SHA-256, including
zero-length files. The four existing single-component launcher queries
resolve through the verified parents. A competing flat file fails import.
Sys-init still streams and checks the selected executable hashes separately.

To verify a private extracted desktop tree on the host, use the following
command with the reviewed pins. It requires no staging directory, never
mounts a disk and does not modify the tree. See [pkg-mgr package
state](../pkg-mgr/docs/PACKAGE-STATE.md#installed-desktop-verification).
The original AF07 pair and the installed four-program selection have
different engine identities. The latter still needs guest boot, export,
reimport and live service evidence. Native package queries and changes to
the installed state remain separate work.

```sh
python3 -B pkg-mgr/tools/desktop-snapshot.py --installed "$EXTRACTED_ROOT" \
  --package-pins "$ORIGINS_SHA" "$RECEIPT_SHA"
python3 -B -m unittest discover -s tests -p test_desktop_package_tree.py
```

For a package-only candidate, use the same staged pkg-mgr root and pins
as the installed selection. Preparation builds both engines from one capture.
It excludes a prebuilt writer and cannot be combined with `--joint`.

```sh
python3 -B tests/check_desktop_vm.py --prepare-pool "$NEW_DIR" --deps "$DEPS" \
  --package-check --desktop-prefix "$STAGED_PKG_ROOT" \
  --package-pins "$ORIGINS_SHA" "$RECEIPT_SHA"
```

Both package engines specialize the generated AF07 runtime after verifying
the instrumented v3 backend hash. The engine accepts 8,192, 16,384, 32,768,
65,536 or 131,072 pages with the same 82 thread slots. The 128-page role
retains two slots. Other counts and failed queries are rejected. Compare
the original and selected `runtime_admission` hashes in both build receipts.
The archived runtime and desktop application thread path stay unchanged.

Review both candidate manifests, the writer and reader hashes, supervisor
hashes, package identities and pristine media before separately authorizing
`python3 -B tests/check_desktop_vm.py --boot-pool "$NEW_DIR" --sha256 "$PAIR_SHA"`.
Only the `package-seed` guest uses `-Dnative-desktop-package-seed=true`
with the installed probe. Its ceiling is 1,500 seconds and 150,000 ticks.
The cold reader and other installed roles retain 180 seconds and 18,000 ticks.
For package-seed, package-cold and services, both wall and monotonic time
must stay below the role limit from attempt creation through QEMU stop
and final serial validation. The result records both elapsed times in
nanoseconds. A late marker cannot authorize a cold boot.
For the visible six-program seed only, a nonempty regular file of at most
128 KiB fits one record. The writer decodes it before assignment and reserves
the new object's data in the create transaction. It sets the size, stages the
bytes and waits for that transaction to sync. After close and eviction it
retires the exact byte count once. An error stops the seed without replay.
Directories, empty files, larger files and the four-program profile retain
separate namespace and chunk retirement. No transaction spans files.
Slot zero reports
one advisory observation per 32 completed entries (byte 1 through 15)
and byte 255 for the final entry, at most 16 observations. These cannot
satisfy the supervisor checks. The seed supervisor must report
216 and 217, a clean filesystem exit, then 218 and one reclaim. The stopped
disk hash must still match at handoff. The cold reader must verify the tree
without the writer chunks, check all four file lookups and report 219 and
220, a clean filesystem exit, then 221 and one reclaim. Each guest must halt
and report the block pass marker. Any attempted boot consumes the pair.
Neither guest starts a desktop process. Live service evidence remains separate.

### Package seed entropy failures

For the installed package writer only, the first slot 0 mapping refusal
due to exhaustion prints one bounded serial row before returning ENOMEM.

```text
NATIVE SEED MMAP v=1 slot=0 bytes=N backing_free=B records_free=R cause=C
```

N is the requested byte count. B and R count uncommitted 4 KiB backing
pages and ledger slots at refusal. C is `quota` for insufficient records,
`arena` for no contiguous virtual run despite sufficient records, or
`tables` for a failed leaf table reservation. This describes the first
refusal only. Correlate it with later allocation errors and the export
result. The row conveys no addresses and cannot authorize reuse of media.
Run `python3 -B tests/test_native_mmap_diagnostic.py` from the system root.

The installed desktop filesystem engine uses the
[renewable service grant](NATIVE-ENTROPY.md#installed-desktop-filesystem-service).
Only this writer adds two observations to failure site 29. A failed draw
still terminates the filesystem process with exit 125. No retry or substitute
data is allowed. The writer and cold reader each start with 4,096 bytes,
including the eight-byte initialization draw. Each delivered kernel tick
restores up to 256 bytes within that burst limit. Each draw requests 1 to
256 bytes.

For a failure during creation, read the slot 0, generation 1 observations
in order. After any progress markers, three consecutive eight-byte records
carry site 29, the cause, and the requested chunk length minus one. Thus
`29 28 255` identifies an exhausted grant on a 256-byte request. The count
is the size of the failed draw, not the total file size or remaining quota.
The host reports a specific cause only with an intact sequence and the
matching terminal exit. A lone 29 cannot establish exhaustion.

| Cause | Meaning |
| --- | --- |
| 9, 13 | Closed grant, access denied |
| 14, 22 | Invalid destination, invalid request |
| 28 | Insufficient credit for this draw |
| 0, 1, 2 | Zero, short or oversized completion |
| 255 | Other negative result |

The diagnostic carries no entropy bytes, pointers or selectors. Successful
draws add no observations. Keep the cold reader and ordinary AF07 builds
on their original failure path. For focused host checks run the package
tree test above and `python3 -B -m unittest discover -s tests -p test_desktop_pool.py`.
The [original 4 KiB lifetime trial](https://github.com/gonz0w/Aether/issues/451#issuecomment-8005149950)
reported `29 28 3` on a four-byte draw. The host fixture supplies controlled
trap results. A fresh reviewed pair must verify the new policy in the guest.

Diskless programs under aether-development
have a different startup and transport contract. With both pins, `--joint` selects
a package seed and a headless services boot. Both must export.
After setup and the first X11 reply, the generation-one slot 4 Go client
must exit zero after its four replies. Sys-init then enters one 15-second
drain within the 180-second cold limit. It stops FVWM first, then FvwmMFL
and Xvfb (kind 3, detail 143). These are controlled stops, distinct from
application Quit or EOF. It reclaims the module, server, client and manager
in that order. AF07 must export and exit zero before the fifth reclaim,
init halt and block pass. Only after QEMU is reaped and the stopped media
is checked does the harness write the cold export receipt.
This does not exercise the visible seat.

Sys-init validates file size and SHA-256 while streaming each program from
the held filesystem connection. Only a verified image may seal. The Owner
revokes each staging grant after its launch attempt. The supervisor uses
paired launch 0x23002 with RDX zero for ordinary placement. On the installed
profile only, 3 or 4 selects an unused first-generation service slot while
the first manager is live. The manager PID is the session parent reported
by getppid. Sys-init retains termination and cleanup responsibility. These
services get fresh channels and empty descriptor maps. They cannot acquire
the fork factory, access FILE operations or inherit manager pipes.

The manager waits for its startup record while Xvfb starts with display :0.
Sys-init releases the manager when the authenticated server listens on
/tmp/X0. The installed manager's SetRCDefaults starts FvwmMFL once
using its compiled module directory. Sys-init keeps the ModulePath command
to avoid a startup-file search and omits the redundant StartFunction.
Desktop #52 resolves only the packaged module without access(X_OK).
FVWM passes two pipe ends to its copied child in slot 2. The Owner
verifies the installed module image before replacement. FvwmMFL uses
the exact session endpoint and poll without the headless probe's signal
pair, keeping both services within six endpoints. Once it commits and listens
on /tmp/f, sys-init starts the Go command client. A socket path never grants
membership. Failure during startup retires admission and retains outstanding
native cleanup obligations. The limits remain 65,536 code bytes, 4,096
runtime bytes and 65,528 usable stack bytes. Check every final link.

For focused checks, pass the same four image paths to both tools. Use
`--desktop-manager`, `--desktop-module`, `--desktop-xserver` and
`--desktop-goclient` with `sys-init/scripts/check-desktop-program.py` and
`sys-init/scripts/measure-desktop-owner.py`. Add `--desktop-entry joint` to
the measurement only. These direct paths are test inputs. Only the package
command above selects the installed build. Run the following host controls.

```sh
python3 -B -m unittest discover -s pkg-mgr/tests -p desktop_development_test.py
python3 -B -m unittest discover -s tests -p test_desktop_seed.py
python3 -B -m unittest discover -s tests -p test_desktop_pool.py
```

### Visible session preparation (#246 and #249)

For new visible development candidates use [Desktop main](https://github.com/gonz0w/aether-desktop/tree/main).
Resolve it once at preparation time in a clean linked worktree. Keep the
worktree and inputs fixed through review and execution. For example, set
`DESKTOP` to the Desktop repository and `SOURCE` to a fresh absolute path.

```sh
set -e
git -C "$DESKTOP" fetch --no-tags origin refs/heads/main
revision=$(git -C "$DESKTOP" rev-parse --verify 'FETCH_HEAD^{commit}')
git -C "$DESKTOP" worktree add --detach "$SOURCE" "$revision"
git -C "$SOURCE" log -1 --format='%H %T'
```

Record that commit and tree with the candidate. Follow the
[process build](https://github.com/gonz0w/aether-desktop/blob/main/tools/maintenance/AETHER-PACKAGING.md#link-the-native-module-process-client)
in that checkout for both fvwm3 and FvwmMFL. Use its COPYING and
THIRD_PARTY_NOTICES.md in the license overlay and compare its
`tools/maintenance/aether-visible-manager.argv` with the Origins input.
Review changed payloads against `installed-visible.json` and refresh the
receipt and digest before staging. Run the loader check, Desktop's
`verify-visible-stage` and `verify-visible-argv` on the new package and
sys-init record. Boot only the reviewed bytes, without resolving the
branch again. Keep the Aether terminal, Origins manifest and launch ABI
under their own checks.

The current visible receipt records the manager and module built from
[Desktop 0de2c525](https://github.com/gonz0w/aether-desktop/commit/0de2c525a108e2b24cd3cf9560930f1efab27d88).
Use this revision for replay of that receipt only.

The installed four-program profile remains the headless control. To check a
different producer build, pass an independently pinned `--payload-receipt`
to the fixture bundle command with its matching `--receipt-sha256`. The
receipt still binds the Origins manifest and every staged file. This changes
neither the installed selection nor its launch authority.

See [the X11 checks](../userland/experiments/x11/README.md#installed-display-and-terminal-host-checks-249-246)
for the separate seat and terminal builds. The filesystem owner keeps serial
recovery and two independent foreground shells. The Rust seat alone needs
the framebuffer and input grant. The mapping and PTY tests exercise models
outside the running kernel. A visible boot still needs an installed Origins
selection and pkg-mgr receipt for the additional programs, a separate session
owner, kernel admission and revocation, and a reviewed guest check for both
windows, shell input, recovery and cold export. The four-program fixture
cannot provide that evidence.

### Visible command client

The visible selection replaces only the slot 4 probe with
[installed FvwmCommand](../userland/experiments/go-runtime/README.md#installed-fvwmcommand-for-the-visible-session).
Pass `--go zig-out/installed/FvwmCommand` alongside its sibling JSON receipt.
Use the Origins visible manifest with digest
`d4a2835b2d0eae06dbe3dbb9d98ba472b7bf7102400db21203a26c5bea9c6778`
and payload receipt
`bd26795d63254d960ad1cb2f4ea73d9b7fce88c7bca9b746cf850fe7e0fc9ae1`.
There are 130 payloads including the Desktop license for the Go command.
The separate Origins change keeps the go-command-client package and
changes its first member to `installed/FvwmCommand` at
`usr/local/bin/FvwmCommand`. It appends a mode 0644 member
`notices/go-command-client/COPYING.desktop` at
`usr/share/licenses/go-command-client/COPYING.desktop` after LICENSE.go.
The collector uses the same Desktop COPYING as the manager. The previous
129-file manifest does not match the new receipt.

Sys-init packs argv with the literal endpoint and the entire files query.
The same epoch and channel checks apply to the authenticated private output
stream. Write frames use operation 2, selector 1, zero offset and at most
16 bytes. The owner compares each chunk at its current cursor and requires
the exact full reply before accepting a normal exit. Restart resets this
cursor only after confirmed settlement. The slot cannot use X11 or write
arbitrary serial output. Socket operations retain their separate SK frame.

### Two-terminal Slate development session

For [#246](https://github.com/gonz0w/Aether/issues/246) use the
[Desktop Slate manager](https://github.com/gonz0w/aether-desktop/blob/563e0a220ae6faac5cd05d46c9ec9d6bb7598bbf/tools/maintenance/AETHER-PACKAGING.md#build-and-verify-the-slate-manager)
and [Origins selection](https://github.com/gonz0w/Aether-origins/blob/7d57ee8094c4cc9bf81fc1e7993af4e73614f042/packages/desktop/README.md#slate-window-decoration-candidate).
Keep the previous 130-file profile for replay. This selection leaves
the headless session, personal VM pins and launch ABI unchanged.

1. Build the manager and FvwmMFL together with `--slate` and
   `--process-sources`. The process client cannot open arbitrary absolute
   paths. The manager reads an immutable copy of the approved fragment
   for this exact path. A rule change requires a new manager and receipt.
2. Use the visible bundle and stage commands with the same six programs,
   `packages/inputs/aether-desktop-installed-visible-slate.json` from Origins
   and `pkg-mgr/fixtures/desktop-development/installed-visible-slate.json`
   from Aether. Their respective SHA-256 digests are
   `04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98`
   and `6a67337e352586f007b6194e5a07af2eb571853ded618b31cd48550b6aa1c1d2`.
3. Require 131 files. The manager owns the argument file and
   `/usr/local/share/fvwm3/aether-decorations.fvwm` at mode 0644.
   The ninth argument reads that file after placement and click focus.
   Run the supervisor check below with these pins. Use the linked Desktop
   verifier directly with `--slate` for both stage and record checks.
   The older verifier patch applies only to the original profile.
4. Check the exact 512-byte record against
   `02251d9d6d192fb26e8d6c2e958aa108ad5b6f3b33cdc94ac597d10e47cf6fa5`.
   Confirm the seed and cold engine agree on the snapshot including
   package state. A new guest requires fresh reviewed inputs and media.
   Check both title bars and borders before and after focusing each
   terminal, independent shell input, return to serial and clean export.
   Package validation alone does not demonstrate these interactions.

#### Personal Slate selection

Build [Desktop commit d6843ed9](https://github.com/gonz0w/aether-desktop/commit/d6843ed9c6efc616ec6254c58730b811e4f555b0)
with `--personal-config` in addition to the two manager flags above.
Its tree is `60d96cbee8bef00c70702a93b1ba11d8d57d9939`. Build the
manager and FvwmMFL together and refresh the notices from that source.
Keep the Origins Slate selection and launch record. For this offline
candidate use `pkg-mgr/fixtures/desktop-development/installed-visible-personal-r1.json`
and the following SHA-256 pins throughout the bundle, stage and
supervisor checks.

- Origins manifest: `04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98`
- Aether payload receipt: `08e96a6ab83833f34984f666015b3754d58133201e5628f920d41c6ffddc19d2`

The earlier [Desktop #642](https://github.com/gonz0w/aether-desktop/pull/642)
personal selection remains available for replay with
`pkg-mgr/fixtures/desktop-development/installed-visible-personal.json`
and receipt SHA-256
`bacfdaa79c35907633a5b4a2ac19e01b0f5c77ca51cd4cf91f5c2e2d506ffd50`.
Both receipts enable the personal manager protocol with the same Origins
manifest. The new candidate is a private staged package for review. It
still requires the reviewed guest checks above.
The [private network profile](NETWORKING.md#installed-desktop-check)
accepts either reviewed bundle. Each has its own combined receipt
after staging the interactive display and network workers. Use the R1
bundle for a new trial. Keep the earlier Desktop #642 inputs for replay.

The serial owner uses LLVM machine outlining for the visible base
desktop to retain the 132 KiB code limit and static stack check.

From serial Zsh on a fresh home, after verifying stock Slate, try

```sh
print -r -- 'Colorset 2 fg #e5edf0, bg #883366' > /home/fvwm/config
desktop
```

Redirection replaces existing rules. A user create provisions the
0700 directory. The filesystem service reads only that user's fixed
regular file (0400 or 0600, one link, up to 4095 bytes, no NUL).
Missing or empty input preserves stock Slate. Invalid input or a failed
read aborts startup before any personal commands run. Use trusted rules
only. Changes take effect on the next session.

Offline selector 7 carries one data page per epoch before image staging.
The combined personal network profile reserves selectors 7–9 for the
three network images and uses selector 10 for this page at offset zero.
The original private network profile admits no configuration page. The
service binds it to the provisioned home grant. Byte one marks success,
followed by the exact file bytes. The visible owner lends this snapshot
only to the manager through SK operation 18, up to 16 bytes per request.
It clears the buffer at teardown. No home handle passes to FVWM.
The six executable selectors and headless arguments stay unchanged.

#### Offline EWMH diagnostic selection

For the bounded [Desktop #16](https://github.com/gonz0w/aether-desktop/issues/16)
and [#18](https://github.com/gonz0w/aether-desktop/issues/18) probe,
build a separate XCB terminal with
`userland/experiments/x11/terminal.py --ewmh-diagnostic`, supplying its
usual `--sdk`, `--descriptor` and `--output` arguments. Use the offline
R1 inputs above with the same Origins manifest and
`pkg-mgr/fixtures/desktop-development/installed-visible-xcb-diagnostic.json`.
Pass the manifest SHA-256
`04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98`
and diagnostic receipt SHA-256
`fc6bc8bb7fd0467354a358565fa6ba4d487d789736e7a86dbe6a73cc79d99339`
to the bundle, stage and supervisor checks. This is an offline selection.

Once both terminal prompts appear, focus each terminal and press F8
once without modifiers. F8 is consumed by the terminal and does not
enter the PTY. A purple marker and six swatches appear in that terminal.
Green means the observed condition passed, while pink means it did not.
From left to right the swatches check the supporting window's ancestry
and self-reference, its UTF-8 name, five selected supported atoms, the
two named clients, their published and server stacking order, and the
active window against X input focus. Each terminal takes one snapshot.
The bounded observer requires exactly two clients and rejects malformed
or oversized replies. It does not cover every EWMH protocol or establish
a guest result by itself.

For the separate geometry selection, build the terminal with
`--ewmh-geometry` and use
`pkg-mgr/fixtures/desktop-development/installed-visible-xcb-geometry.json`
with the same Origins manifest. The geometry receipt SHA-256 is
`3ee60ca95af2ec11654ee76685c2a6a612cf947fa791869b95d5dc4d53111877`.
Use both pins for bundle, stage and supervisor checks. Focus each
terminal and press F8 as above.
The marker is followed by ten swatches. The first six have the meanings
above. The remaining four check the desktop count and current desktop,
the desktop geometry and viewport bounds, the work area, and the frame
extents against X server geometry and translated coordinates. The work
area check applies to this fixture without struts. The observer accepts
up to sixteen desktops and expects a page-aligned virtual canvas.

For the separate activation selection, build with `--ewmh-activation` and
use `pkg-mgr/fixtures/desktop-development/installed-visible-xcb-activation.json`
with the same Origins manifest. The activation receipt SHA-256 is
`17d18e0830477ac5a7ae50232805c011add7273ddeaa18715d3e2b6ffa250022`.
This standalone selection pairs the manager and FvwmMFL built from Desktop
`f1e6b5b1bd719be3b79728f9e711139c8c7cc616` with the activation terminal.
That manager includes the embedded ConfigFvwmDefaults from Desktop #671.
The same nine manager arguments remain in use. The earlier stock package
and selections retain their existing pins. Use both activation pins for
bundle, stage and supervisor checks. After both prompts appear, focus each
terminal in turn and press F8 without modifiers. Each terminal uses its
existing XCB connection and displays nineteen swatches. The first ten
record the property and geometry checks above before the activation requests.

The next five swatches record, in order, a timed application request
activating the other terminal, refusal of an older application request
back to the observing terminal, acceptance of an older pager request back,
and zero-time application requests to the other terminal and back. Each
comparison requires X input focus and `_NET_ACTIVE_WINDOW` to agree.
The observer samples a bounded number of times and stops the request
sequence at its first failure. Later swatches stay pink when they were not
reached. Successful completion returns focus to the observing terminal.
These checks cover this two-terminal fixture and do not establish behavior
for every timestamp, client, configuration or EWMH protocol.

The four squares after the fifteen checks encode a diagnostic status as
bits 0 through 3 from left to right. Green represents one and pink zero.
Code zero means the request sequence completed. Codes 1 through 8 identify
the key guard, precondition, send error, transport error, focus mismatch,
publication failure or mismatch, convergence failure, and stale-request
check failure respectively. For focus and publication comparisons, the
observer checks both values together. A disagreement can identify which
side did not match. If neither matched, or matching did not remain stable,
the observer reports convergence failure. The completed request swatches
identify the last stage reached. Status codes describe the bounded
observation and do not by themselves establish the underlying cause.

Use [the activation reader](../tests/desktop_vm/activation.py) to decode
the nineteen results from each terminal. A click to recover an obscured
marker disqualifies the run. After serial completion and VM stop, record
the outcome and bind the changed disk to the result before reporting any
diagnostic mismatch. An export receipt can accompany a failed check.
Run the host controls with
`python3 -B -m unittest discover -s tests -p test_desktop_activation.py`.

The scripted host test needs XCB headers and the XCB library. From the
repository root, set `XCB_INCLUDE` and `XCB_LIB` to their directories,
then run the test.

```sh
clang -DAETHER_EWMH_GEOMETRY -DAETHER_EWMH_ACTIVATION \
  -std=c11 -Wall -Wextra -Werror -I "$XCB_INCLUDE" \
  userland/experiments/x11/terminal-ewmh-test.c \
  -L "$XCB_LIB" -lxcb -o /tmp/aether-terminal-ewmh-test
/tmp/aether-terminal-ewmh-test
```

This test uses scripted XCB replies and does not run a server or a guest.
The installed diagnostic still requires its separately reviewed guest
check. The standard terminal remains the ordinary selection.

#### Offline focus offers and lifecycle

For Aether #246 and Desktop #18, the separate opt-in
`--ewmh-lifecycle` terminal probes W11 and W12 using its existing XCB
connection. Use the [lifecycle receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-xcb-lifecycle.json)
for the separate offline package. Select this terminal independently of
the other diagnostic options. Both clients advertise `WM_TAKE_FOCUS` and
`WM_DELETE_WINDOW` before mapping. F8 runs the probe once on the focused
terminal in the two-client fixture.

The probe activates the peer, then requests focus for the observing
terminal. It checks a `WM_TAKE_FOCUS` message with a nonzero timestamp
that is no earlier than the F8 timestamp, and checks X focus and the
active-window property. It requests iconification, checks `IconicState`
and that the client is unmapped, then maps it and checks `NormalState`,
viewability and restored focus. The peer must remain viewable and in
`NormalState`. Two matching samples establish each converged state. A
failed check keeps its failure even if recovery restores the terminal.
Up to 64 received events are deferred and replayed by the ordinary event
loop. A full queue stops the observation.

The F8 strip uses a purple marker, seventeen bit swatches and a distinct
completion square. Eight bits record checks, four encode the stage, four
encode failure and one records restoration. Green means set and pink
means clear. The stages cover baseline, peer focus, focus offer,
iconification, unmapping, remapping, focus restoration and the final
check. Two six-cell grayscale rows record desktop count, current desktop,
the observing client's `WM_STATE`, the peer's `WM_STATE`, whether the
observer has focus and whether the peer is present. The
[lifecycle reader](../tests/desktop_vm/lifecycle.py) requires all eight
checks, restoration, zero stage and failure, and the row
`[1, 0, 1, 1, 1, 1]` both before and after the sequence.

Check the reader and scripted manager independently before selecting a
fresh offline pair. The C control needs XCB headers and the XCB library.

```sh
python3 -B -m unittest discover -s tests -p test_lifecycle.py
clang -std=c11 -Wall -Wextra -Werror -I "$XCB_INCLUDE" \
  userland/experiments/x11/terminal-lifecycle-test.c \
  -L "$XCB_LIB" -lxcb -o /tmp/aether-terminal-lifecycle-test
/tmp/aether-terminal-lifecycle-test
```

Host controls, live X, package and fit checks, and independent source and
frozen media review precede the authorized offline install and cold
session. The session must verify both terminals, normal Quit, the original
live serial shell and both exports. The standard terminal remains the
ordinary selection. This fixture covers one pair of clients on one
desktop and does not establish behavior for all focus models or clients.

#### Offline fullscreen monitor requests

For Aether #246 and Desktop #18, the separate opt-in
`--ewmh-fullscreen` terminal probes W08 and W03 using its existing
XCB connection. Use the [fullscreen receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-xcb-fullscreen.json)
for the separate offline package. Select this terminal independently of
the other diagnostic options. F8 runs the probe once on the focused
terminal in the two-client fixture.

The probe selects the sole active monitor with index zero for all four
edges. It then sends an invalid index and enters fullscreen. The changed
fullscreen state witnesses that the earlier request was processed, while
the selection must remain valid. The client checks root geometry in
fullscreen, then exits and checks its original geometry and state. The
valid monitor selection remains published after exit. The restoration
indicator covers geometry and state, and cannot turn a failed check into
a pass.

The F8 strip uses a purple marker, seventeen bit swatches and a distinct
completion square. Eight bits record checks, four encode the stage, four
encode failure and one records restoration. Green means set and pink means
clear. Two six-cell grayscale rows record desktop count, current desktop,
fullscreen state, selection presence, width check and height check before
and after the sequence. The [fullscreen reader](../tests/desktop_vm/fullscreen.py)
requires all eight checks, restoration, zero stage and failure, baseline
`[1, 0, 0, 0, 1, 1]` and final `[1, 0, 0, 1, 1, 1]`.

Check the reader and scripted manager independently before selecting a
fresh offline pair. The C control needs XCB headers and the XCB library.

```sh
python3 -B -m unittest discover -s tests -p test_fullscreen.py
clang -std=c11 -Wall -Wextra -Werror -I "$XCB_INCLUDE" \
  userland/experiments/x11/terminal-fullscreen-test.c \
  -L "$XCB_LIB" -lxcb -o /tmp/aether-terminal-fullscreen-test
/tmp/aether-terminal-fullscreen-test
```

Host controls, live X, package and fit checks, and independent source and
frozen media review precede the authorized offline install and cold
session. The session must verify both terminals, normal Quit, the original
live serial shell and both exports. The one-monitor fixture leaves physical
and multi-monitor behavior open.

#### Offline work-area requests

For Aether #246 and Desktop #18, the separate opt-in
`--ewmh-workareas` terminal probes R11, W06 and W07 using its existing
XCB connection. Use the [work-area receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-xcb-workareas.json)
for the separate offline package. Select this terminal independently of
other diagnostic options. F8 runs the probe once on the focused terminal.
The fixture starts with two listed clients, one current desktop and a
full-root work area. The observing terminal has no strut and is not sticky.

The probe temporarily makes the terminal sticky, then requests a 12-pixel
legacy top reservation and a 24-pixel partial top reservation. It changes
the legacy value to 16 and the partial value to 20, then removes the
partial property to expose the legacy reservation. Removing the legacy
property returns the full work area. The probe restores the terminal's
original state and reports restoration separately from the checks. A failed
check remains a failure even if restoration succeeds.

The F8 strip has a purple marker, seventeen bit swatches and a completion
square. Eight bits record the checks, four encode the stage, four encode
failure and one records restoration. Green means set and pink means clear.
Two six-cell grayscale rows encode desktop count, current desktop, top
reservation, sticky state, legacy property presence and partial property
presence before and after the sequence. The [work-area reader](../tests/desktop_vm/workareas.py)
requires all eight checks, restoration, zero stage and failure, and the
matching baseline and final rows `[1, 0, 0, 0, 0, 0]`. The completion
square distinguishes this profile from the desktop-request diagnostic.

Check the reader and scripted manager independently before selecting a
fresh offline pair. The C control needs XCB headers and the XCB library.

```sh
python3 -B -m unittest discover -s tests -p test_workareas.py
clang -std=c11 -Wall -Wextra -Werror -I "$XCB_INCLUDE" \
  userland/experiments/x11/terminal-workareas-test.c \
  -L "$XCB_LIB" -lxcb -o /tmp/aether-terminal-workareas-test
/tmp/aether-terminal-workareas-test
```

Host controls, package and fit checks, and independent source and frozen
media review precede the authorized offline install and cold session. The
session must verify both terminals, normal Quit, the original live serial
shell and both exports. The two-client fixture checks the selected
reservation sequence. Broader work-area behavior remains open.

#### Offline desktop requests

For Aether #246 and Desktop #16 and #18, the separate opt-in
`--ewmh-desktops` terminal probes R07, R08 and R12 using its existing XCB
connection. Select it independently of the other diagnostic terminal
options. F8 runs the probe once on the focused terminal. It requires two
listed clients on the current desktop, a valid initial publication and a
desktop count below 16.

The probe adds one desktop, switches to it, requests a shrink while it is
current, and returns to the original current desktop. It moves the other
client to the added desktop, requests the shrink while that desktop is
occupied, and moves the client back. It then requests the original count.
Each changed publication is a FIFO barrier for the preceding refusal.
The observer waits for two consecutive matching snapshots, including
viewport and workarea lengths. On failure it attempts to restore current
desktop, client desktop and count without repeating the test. Restoration
is reported separately and does not turn a failed test into success.

The F8 strip uses a purple marker followed by bit swatches. Eight bits
represent initial validation, growth, switch, current-desktop shrink
refusal, client move, occupied-desktop shrink refusal, final shrink and
final comparison. The next four bits encode stage, the following four
encode failure, and the next bit records restoration. Green means set
and pink means clear. The last square is cyan when complete and amber
otherwise. Two six-cell grayscale rows encode the initial and final
count, current desktop, each client's desktop, viewport element count and
workarea element count. Each byte is repeated across RGB. A complete
success has all eight checks and restoration set, with stage and failure
zero. Failure codes distinguish key, precondition, send, transport,
timeout and mismatch. These observations cover the selected two-client
fixture and do not establish general desktop conformance. Stock and
network selections retain their existing pins.

The [desktop reader](../tests/desktop_vm/desktops.py) decodes the raised
upper terminal. A click can expose the completed strip after the other
client returns. It cannot change the recorded result. Each value cell
is 4×4 pixels. The rows start at client (4,142) and (4,150). The columns
are contiguous, in the order listed above. Check the reader and scripted
manager independently before selecting a fresh offline pair.

```sh
python3 -B -m unittest discover -s tests -p test_desktop_requests.py
clang -std=c11 -Wall -Wextra -Werror -I "$XCB_INCLUDE" \
  userland/experiments/x11/terminal-desktops-test.c \
  -L "$XCB_LIB" -lxcb -o /tmp/aether-terminal-desktops-test
/tmp/aether-terminal-desktops-test
```

### Visible session launch input

[Desktop #530](https://github.com/gonz0w/aether-desktop/issues/530) owns
the visible FVWM arguments. [Origins #53](https://github.com/gonz0w/Aether-origins/issues/53)
pins the input in the separate installed visible selection. Use the bundle
command above with the visible manifest and matching receipt digest, adding
`--payload-receipt pkg-mgr/fixtures/desktop-development/installed-visible.json`,
`--display "$DISPLAY_ELF"` and `--terminal "$TERMINAL_ELF"`. The fixture reads
the argument file beside the Origins manifest under `installed/`. Stage the
bundle with pkg-mgr using the same manifest, receipt and both digests.

Run the following host check from the Aether root with the resulting private
package root and a fresh record path.

```sh
python3 -B sys-init/scripts/check-desktop-program.py --visible-root "$PKG_ROOT" \
  --package-pins "$ORIGINS_SHA256" "$RECEIPT_SHA256" --record "$RECORD"
```

Desktop 0de2c525's host verifier still expects the headless probe. Use
the [GPL-2.0-or-later verifier patch](../userland/experiments/go-runtime/fvwmcommand/target/desktop-stage.patch)
only for a private copy of that verifier and its test. Keep the runtime
checkout untouched. From the Aether root set SOURCE to the clean pinned
Desktop checkout, PAIR to its built candidate directory, and use absolute
paths for PKG_ROOT and RECORD. Use the two visible digests above.

```sh
set -eu
test "$(git -C "$SOURCE" rev-parse HEAD)" = 0de2c525a108e2b24cd3cf9560930f1efab27d88
git -C "$SOURCE" diff --exit-code HEAD -- tools/maintenance
patch_file="$PWD/userland/experiments/go-runtime/fvwmcommand/target/desktop-stage.patch"
scratch=$(mktemp -d)
tools=tools/maintenance
mkdir -p "$scratch/$tools/tests"
cp "$SOURCE/$tools/aether_package.py" "$scratch/$tools/"
cp "$SOURCE/$tools/tests/test_aether_stage.py" "$scratch/$tools/tests/"
(cd "$scratch" && git apply --no-index "$patch_file")
export PYTHONPATH="$SOURCE/$tools"
python3 -B "$scratch/$tools/aether_package.py" verify-visible-stage \
  --candidate "$PAIR" --stage-root "$PKG_ROOT" \
  --manifest-sha256 "$ORIGINS_SHA256" --payload-sha256 "$RECEIPT_SHA256"
python3 -B "$scratch/$tools/aether_package.py" verify-visible-argv --record "$RECORD"
```

Remove the temporary verifier directory after checking the output.
The check captures both the six binaries and the manager's mode 0644
argument file from verified package state. Sys-init encodes the seven literal
arguments into the kernel's 512-byte record. No shell parses the file.
Desktop can check the exported record independently. The original headless
selection keeps its five arguments.
Aether owns the native session and device handoff. Aether-dist tracks
release assembly in DIST-051.

### Visible AF09 provider preflight

The visible check also runs the AF09 client and service with a modeled
dataset populated from the same six images. It compiles the native crate
list with the production warning and unsafe-code restrictions. The
filesystem bridge owns the digest calls. Policy checks the complete digest
and exact length before making any role available.

For the guarded development pool, use the pinned inputs from the
[R1 source build](../sys-init/docs/R1-ZSH-SOURCE.md). Set `work` to that
build's input directory and `NEW_DIR` to a fresh path under `userland/build`.

```sh
python3 -B scripts/r1_openzfs_engine.py development --work "$NEW_DIR" \
  --support "$work/support" --sdk "$work/sdk/stage/usr" \
  --runtime "$work/runtime" --toolchain "$work/tools.json" \
  --visible-root "$PKG_ROOT" --package-pins "$ORIGINS_SHA256" "$RECEIPT_SHA256"
```

Compare `visible-roles.bin` with the reviewed AEDSK003 record and the
snapshot digest in `engine.json` with the seed selection. The engine contains
the size and digest pins. It must read the executables from the cold pool.
A successful link leaves the pool import, session handoff and export checks
open. See the [AF09 contract](../userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md).

For the visible serial owner, use the base development profile with
`--with-terminal --with-desktop --visible-roles`. The target build takes the
bytecount ELF as `--probe` and writes the SHA-256 of the complete pkg-mgr
development bundle to `development.sha256`. For the matching
`--runtime-host-tests` invocation, pass that raw 32-byte file as `--probe`.
If the build directory has been retired, decode the matching native receipt's
`reference_sha256` from hex into a fresh scratch file. These controls cover
the serial supervisor, including failed handoff cleanup, without booting a VM.

For this visible profile alone, retain the raw grep/cut receipt digest and
generated Toybox config digest for audit. pkg-mgr verifies both recorded config
hashes against the build's `.config` before hashing the bytes following its
generated date line. In the packaged fit record, `@visible-fit@` represents
the verified scratch directory in command paths and provider flags. Command
order, arguments, config settings and executable digests remain bound.
Other profiles continue to hash the original receipt.

The private 512 MiB visible profile requires at least 384 MiB of usable RAM
after the boot supervisor allowance. Its serial owner reserves 88 MiB first.
AF09 takes the first 16,384 pages, matching the installed writer's 64 MiB
budget. Nine 640-page process slots and the 208-page supervisor follow.
The remaining 176 pages stay unassigned. The peer excludes this entire range
and receives no filesystem engine. Other serial profiles keep their old quotas.

The builder verifies the pinned runtime and recompiles its original backend
against the archived object before replacing only the local memory admission
check. This AF09 runtime accepts exactly 16,384 pages and retains the 82-worker
limit. The receipt binds both runtime archives and the selected object.
Run `zig test kernel/desktop_vm_tests.zig --test-filter 'visible serial'`
to check the old 26-page refusal, the new allocation, limits and disjointness.

Both visible owners suppress routine clock parks, clock expirations and
successful storage waits on UART. Nonzero storage statuses, process exits and
cleanup records remain enabled. Each visible PTY master reports its first
valid reply, first output and crossings of 12 and 64 bytes, coalescing
simultaneous events. These eight rows at most contain no payload. The serial capture limit stays at 4 MiB.
Check the emission guards with
`python3 -B tests/test_native_zsh_terminfo_trace.py`.

For #464 the filesystem supervisor can check the SIGINT disposition of
each live graphical shell while enabling ISIG. Match the original launch
handle, serial parent, unchanged image and live channels. This check cannot
post a signal. Each shell emits at most one private UART mode marker on
entry to the check and one ready marker after startup. Only a positive
master byte count establishes delivery. On a graphical supervisor fault,
detach all roots and release sparse process pages through the normal
last-reference scrub. The visible peer has no engine in slot zero.

Run `zig test kernel/native_desktop_console.zig` and
`python3 -B -m unittest discover -s tests -p test_native_foreground_terminal.py -k actual_foreground_operation`
for the slot, generation and nonposting controls.

The visible AF09 build uses the locked LLVM objcopy with `--strip-debug`
on the Zig digest object before linking. Its DWARF line table names a private
cache path and key. The receipt identifies the linked object and both tools.
Compare the linked object and the complete filesystem ELF across independent
work directories before admitting the combined image.

Only the visible package seed writer assigns the generated mutation provider
the logical filename `/build/aether/desktop-seed/zpl-mutate.c`. The OpenZFS
ACL assertion embeds this name. Keep its line number and compare complete
writer and payload bytes across fresh roots before review.

### Visible supervisor preflight

The visible program check above includes both terminal startup records and
the ten-endpoint socket tests. Only the host tests import Rust's standard
library. Cross-link the separate graphical supervisor from the same staged
selection, with a fresh output path under `userland/build`.

```sh
python3 -B sys-init/scripts/measure-desktop-owner.py --visible-root "$PKG_ROOT" \
  --package-pins "$ORIGINS_SHA256" "$RECEIPT_SHA256" --output "$NEW_DIR/peer.bin"
```

The supervisor receives no block, engine image or cleanup grant. It requests
verified role pages from the serial supervisor. Check the reported six image
identities against the provider and retain the existing limits of 65536 code
bytes, 4096 resident bytes and 65528 usable stack bytes. A passing measurement
does not establish live launch, PTY operation, reclamation or export.

The visible peer handles timer interrupts while it owns the CPU. After
committing each master request to the host supervisor, rotate the host run
queue before resuming. This gives runnable shells a scheduling opportunity
even if every timer tick lands on the peer. Upload and retirement replies
keep their original scheduling. Run the focused boundary regression with
`python3 -B -m unittest discover -s tests -p test_native_foreground_terminal.py -k actual_visible_exchange`.

For #464, compare the ready tick with the first validated output callback.
The private supervisor emits one 16-byte UART row per graphical root. In
`P2W12 Q12 01234`, shell slot 2 requested 12 bytes, 12 entered its own
queue and the supervisor observed host tick 1234 before the write. Match
shells 2 and 3 to masters 5 and 7 respectively. Only a positive master
reply confirms delivery. The trace contains no terminal text.

### Visible input and supervisor progress

For #464 the private QMP driver uses the exposed client strips at (200, 30)
and (200, 208). The focus guard in `tests/desktop_vm/visible_focus.py`
checks both overlapping frame edges for a visible bevel and an obscured
opposite border, then matches the
prompt at the active underline on the selected grid. Send the first letter
alone. Require its echo and a one-cell cursor advance on that same row
before sending the remaining text and Return. A previously echoed command
or a pointer position alone cannot satisfy this check. The original cold
deadline covers all input and rendering. Run
`python3 -B -m unittest discover -s tests -p test_desktop_vm.py -k VisibleFocus`.

For the #246 drag check, capture both titles and prompts with the lower
frame raised. Hold Ctrl+Shift and left-drag inside its client from (160, 120)
to (176, 120). Release the button before the modifiers. Require two captures
with the same displacement from `moved_lower`, both prompts and the moved
cursor. Use that displacement for the lower grid and title in `enter`.
Verify separate `echo blue` and `echo red` replies and fresh prompts on the
lower and upper grids respectively, matching first PTY admissions to the
original titles. Open the root menu at (315, 110) and verify Quit, serial
shell identity and export within the same cold deadline.

The visible peer supervisor selects dispatch observation with `0x2a000`,
grant `0xe002`, RSI 1 and other arguments zero. It receives the event
sequence in RDX and an empty-channel mask in R8, sampled together with
interrupts masked. The ordinary RSI 0 observation still returns ticks.
A set bit for worker slot N skips just the speculative request read.
It requires an open, empty FIFO, the supervisor as reader and the worker
as writer with its current reply capability. All exit checks still run.
An arrival after the observation changes the sequence, so an idle park
cannot sleep through it. Transfers still require the original endpoint.

The graphical supervisor yields after a productive scan so woken clients
can use their replies before another sweep. It charges that yield to the
same million-credit budget. Idle scans still park against the observation
taken before scanning. The supervisor retains the same balance across
restart. It reports remaining credits in the high 32 bits of the existing
focus yield. The kernel traces the first productive yield per session
and each new lower 100,000-credit band. The visible program check covers both paths
and refusal on exhaustion. A failed runtime retains the terminal UD2.
For this supervisor only, RAX 0x50545946 identifies a failure with the
signed error in RDI, remaining credits in RSI and current poll slot in RDX
(zero outside the main poll). The kernel records those scalars at the fault
without granting the graphical supervisor serial access.

A visible status query and each completed or empty FIFO transfer return
to the same peer context. They retain the active address space unless
validation split a copy-on-write mapping on either page. Scheduling,
cross-kernel transfers and all faults retain the normal root reload.
Run `python3 -B -m unittest discover -s tests -p test_native_channel_copy.py`
for the boundary and split cases.

The visible supervisor uses its existing yield to report bounded X11
event classes for FVWM and terminal slots 5 and 7. The hexadecimal masks
use 01 for SetInputFocus, 02 and 04 for button press and release, 08 and
10 for focus in and out, 20 for the first key press since focus and 40
for exposure. Only the manager also reports 80 for UngrabPointer,
100 for GrabPointer, 200 for ReplayPointer and 400 for other AllowEvents.
These are requests observed in the stream. They do not establish server
success. The existing 64-row cap applies across both launches.
The fragment count covers all successful peer channel
transfers. Compare differences between rows on the peer tick clock.
The PTY acceptance row is a separate master acknowledgment. Neither
diagnostic includes key contents. Do not equate peer ticks with host
ticks or the driver's elapsed seconds.

Run the lower command while its prompt is already exposed, then raise
the upper window for its command and exit. Check the surviving lower
terminal before exiting it. Serial return restores changed terminal
settings only. Wait for all reclaims and clean filesystem export.

### Partial startup recovery

For the manager loss probe only, add `--stop-before-manager-greeting`
to the visible `measure-desktop-owner.py` command with both package pins.
Keep the ordinary installed images and serial owner. Once X listens,
sys-init queries the live manager and stops it through its existing handle.
The ordinary greeting must hit a closed reader (EPIPE) and the manager
must have a confirmed forced stop. Any other probe outcome fails closed.

Within the existing 1500-tick drain, require stops with detail 143 and
phase 7 reclamation of slots 1, 8 and 3 in order. Sys-init closes both
retained channel ends for each connected child and checks stale handles.
Only these three roles in the current generation can return 1 before
either graphical shell exists. Both this path and the seven-child
successful return require a retired seat with cleared mappings, empty
ownerless channels, no live children, no staged image and all frames back.
The desktop stays retired. Other startup failures remain outside this probe.

Run `zig test kernel/native_desktop_console.zig` and the visible exchange
and program checks above. For a separately reviewed fresh 1500/180 pair,
save a shell-local variable and print `$$` before invoking `desktop`.
Check status 1 and the original PID and variable, then submit a new command
at the recovered prompt. Exit 0 and require zero descendants, zero root,
pipe and mode statuses, both host reclaims and clean disk export.

### Sign out with both graphical terminals open

Wait for the successful read-only Go exchange, both Zsh prompts and
the completed lower-window raise. Leave both shells open. Capture the
windows and click the exposed root to their right (306, 110 on the
320×240 desktop). Use `visible_focus.activate_quit` with a fresh capture
on each poll. It checks the entire **5. Quit Fvwm** label at the same
position in two consecutive frames using Xvfb's built-in 6×13 fixed
font at 2× scale. Save the matching frame before pressing `5`. A border
repaint or pointer movement alone must never authorize input. Reject any
key accepted by a terminal PTY. Run the VisibleFocus controls above.

The manager closes its X connection before it exits. Sys-init keeps the
server and seat running until it observes that normal status 0. An early
exit, fault or nonzero status cannot authorize sign-out. FvwmMFL may
finish first only after pipe EOF and successful removal of its socket.
Module exit alone cannot initiate sign-out.

The existing bounded drain stops both terminal clients and any remaining
module, then retires the seat and server. Require seven graphical reclaims,
revoked seat mappings, empty channels and full frame accounting. The serial
owner collects both graphical shells before returning status 0. Check the
original PID and shell-local variable, run a new serial command, then
exit 0. Expect four host reclaims including the serial shell and filesystem
engine, two collected descendants, zero cleanup errors and clean export.

### Restart from the original serial Zsh

The visible development profile allows one more foreground call after
successful retirement. A failed startup or a second handback is final.
The host checks that the original shell and engine are still bound and
all descendants are gone. The peer resumes the existing supervisor only
on that call. It keeps its region, budget and the kernel's cumulative
clock, process, image and channel counters. Local socket numbers advance
across the reset. Reinitializing the controller drains queued PS/2 bytes
before the new seat gets its token and the shared scanout gets epoch 2.
Disabled ports can hide queued bytes. Drain once with both ports disabled
and again after enabling them, sharing the original 64-byte cutoff.
Each drain also checks for an empty output buffer.
The warm seat trace reports both counts only after checking the source
and value of the keyboard ACK and both mouse ACKs. Exercise the queued
key release with `zig test kernel/native_desktop_devices.zig -O ReleaseSafe`.

The visible kernel and peer use ReleaseSafe to fit two launches within
the existing time budget with safety checks enabled. The seed and other
profiles keep their original build modes. Check the linked footprint and
the single read-only supervisor copy before a reviewed 1500/180 pair.

After the first live serial check, queue a printable key on the graphical
keyboard. Run `desktop` again in that same shell. Require generation 2
for all seven workers and both graphical shells, two new prompts, and
no accepted PTY input before deliberate typing. Check stale process,
channel and seat tokens against the replacements. With both titles exposed, bind `Aether Terminal`
to PTY slot 5 and `Aether Terminal 2` to slot 7. Either may be lower.
Reject missing or duplicate titles. Recheck the selected title on raise
and first echo. Require the first accepted keys in the order established
by those titles before sending each command tail. In the lower and upper
terminals respectively, run `echo blue` and `echo red`. Check the first
key echo, output and next prompt in each window. Repeat the rendered
Quit check, verify serial status, PID and local state again, and exit 0.
Require 14 graphical and six host reclaims, four collected descendants
and clean export from the same boot. This does not cover restart after
failure or an unbounded interactive session.

### Command fault fixture

Build the [test command](../userland/experiments/go-runtime/README.md#native-command-fault-fixture)
in a fresh directory. Keep the visible manifest and all other payloads fixed.
Create a private receipt from the ordinary one in the Aether root.

```sh
python3 - <<'PYTHON'
import hashlib, json
from pathlib import Path
stage = Path("zig-out/faults")
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()
base = Path("pkg-mgr/fixtures/desktop-development/installed-visible.json")
assert digest(base) == "bd26795d63254d960ad1cb2f4ea73d9b7fce88c7bca9b746cf850fe7e0fc9ae1"
receipt = json.loads(base.read_bytes())
command = json.loads((stage / "FvwmCommand.json").read_bytes())
assert command["command_faults"] and command["sha256"] == digest(stage / "FvwmCommand")
receipt["files"]["installed/FvwmCommand"] = command["sha256"]
out = stage / "payloads.json"
with out.open("x") as f:
    f.write(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
print(digest(out))
PYTHON
```

Use that receipt and digest throughout bundle, stage, role, seed and cold
builds. Add `--command-faults` to the visible
`sys-init/scripts/measure-desktop-owner.py` invocation. The manager loss
profile is mutually exclusive. The regular package pin excludes the
fixture. Run `sys-init/scripts/check-desktop-program.py` with the
visible root and both trial pins to exercise the peer controls.

The first authenticated slot 4 stream goes to a private scripted responder.
It denies connection to /tmp/f, changes the files reply ID, closes before a
reply, refuses read-only admission and finally withholds the files reply.
Each new socket requires the previous close and uses a distinct handle.
Check the full request, including padding. Reject stdout, stale handles
and unexpected requests. After the full final query and EAGAIN, expiration
can interrupt a frame. Require the expected terminal receipt and reclaim
both channels even when it is unsafe to send a final close.

For a separately reviewed offline 1500/180 seed and cold pair, require
slot 4 normal exits 1 then 0, each before FVWM Quit. Verify all seven
desktop reclaims and both graphical shells per session, serial recovery,
same-disk export and stopped guests. The second command must use the real
FvwmMFL and match all 278 output bytes. The injected failures exercise the
client and supervisor. Fault handling inside FvwmMFL remains separate.

### Interactive development profile (#452)

Use the visible development inputs above with the same package pins across
all builders. Build the display with an additional `--cfg native_interactive`
and issue a separate payload receipt for that display. Select `--interactive`
on `scripts/r1_openzfs_engine.py development`,
`sys-init/scripts/build-r1-zsh-owner.py development` (terminal, desktop and
visible roles), and `sys-init/scripts/measure-desktop-owner.py` (visible root).
Pack that development envelope and add `-Dnative-interactive=true` to the
visible kernel build with the measured peer. Require the granted q35
monotonic clock. Keep the normal automated 1500/180 profiles unchanged.

Keep an independent raw serial terminal attached to the guest UART.
At serial Zsh run `desktop`. In the graphical window hold either Control
key, press and release the right square bracket key, then release Control.
If the seat or terminal clients stall, send Ctrl+] (one byte 0x1d, no
Return) through the serial terminal. Disable any host-side binding for that
byte. Rescue becomes available at the first PTY exchange. Before that
point the startup deadline covers stalls and an early seat chord stays
latched. Other serial input during graphical ownership is discarded. Wait for
the original serial prompt before typing again. Run `desktop` once more
after confirmed clean handback. The two-epoch identity limit still applies.
Use `exit 0` in serial Zsh to request export. Require the zero-status owner,
complete reclaims, init halt and native block pass before treating the
disk as clean. Retain unconfirmed media for recovery after a forced stop.

Sys-init measures elapsed nanoseconds via supervisor operation 0x2800f
with zero arguments. Startup allows 180 seconds for serial and 120 for
graphics through the two initial PTY prompt deliveries. Each incomplete
operation has 60 seconds, including fragments. Graphical withdrawal and
reaping share 30 seconds. Final export has 60 seconds. A quiet active
session has no elapsed limit. Checkpoints use scheduler ticks for wakeups
only. Completed transactions can replenish work allowances. Poison,
identity exhaustion, live grants and finite storage remain binding.

Run the console and device Zig tests, the display Rust tests with
`--cfg native_interactive`, the matched desktop program checker and the
interactive serial lifetime and engine controls before review. Only the
reviewed fault fixture adds `--interactive-rescue-probe` to peer measurement
and `-Dnative-interactive-rescue-probe=true` to the kernel. In epoch two
send UART byte 0x14 to suspend slots 5, 7 and 8, confirm the freeze and
then exercise UART rescue. Production has no freeze operation.

Use one single-use offline sequence on one CPU with 512 MiB and no NIC.
Allow 1500 seconds to seed, 180 to import bytecount and write a home file
and 720 for cold readback and both launches. Check stopped disk identity
between stages. After verifying the package and file, require both rendered
prompts, over 180 seconds without input, a title-directed external byte
count, local escape, fresh prompts without stale input and another command
before the freeze. Check serial PID and a shell variable after both stops.
Require every child status and reclaim, device release and clean export.
These are finite acceptance bounds. An operator launcher is separate work.

## Offline interactive Slate

For the offline R1 compiler image, stage the R1 personal package using
`installed-visible-personal-r1-interactive.json`. Substitute only the
interactive display from #597 in the 131 payloads. Use the fixture's
manifest digest and the SHA-256 of the fixture itself as the package pins
for the seed snapshot, interactive visible OpenZFS engine, program check and
graphical owner measurement. The offline config loan uses selector 7.
Omit all three network workers, network flags and peer.

Build the serial owner with `development-cc --interactive --with-terminal
--with-desktop --visible-roles --offline-slate`. This selects personal
config custody and machine outlining within the existing 168 KiB mapping.
Keep the earlier base and network selections separate. Follow the
[offline package check](PERSONAL-VM.md#offline-r1-package-check).

### Installed Slate core defaults

For the defaults check use the matched manager and FvwmMFL from
[Desktop 6833452c](https://github.com/gonz0w/aether-desktop/commit/6833452c9877c2e02c78d75a099a2215f39d7ce5)
with `--process-sources`, `--slate` and `--personal-config`. Use
`installed-visible-personal-r1-defaults.json` throughout the offline
procedure above. Its receipt SHA-256 is
`a9e282a498a861e4f1dbc6bec32087bc530b883049f7d088d9ec8c4952047827`.
The original offline and private network receipts retain their prior pair.

The manager embeds the shipped ConfigFvwmDefaults file, SHA-256
`5da2867485f5a185061ce79edd84f28966fc0fd3df9c44ed1d184348b26782ce`.
Startup checks for the activation function before the nine launch
arguments and personal configuration take effect. Set a distinct personal
active color as above. After clicking a terminal, move the pointer into
the other client without clicking. Verify the next command stays with the
clicked title. Click the other terminal and repeat in reverse. Check the
personal color, serial recovery and clean export on the same disk.

### One personal startup plan for offline and opt-in networking

Use the fixed bundle above as `BASE/visible-bundle`, the unchanged Slate
Origins input as `BASE/manifest.json` and the fixed offline defaults
receipt as `BASE/payloads.json`. The paired command derives two manifests
locally. Both pin Desktop `f1e6b5b` and the exact bytes of
[the personal plan](../pkg-mgr/fixtures/desktop-development/personal-slate-plan.json).
The plan covers the six programs, two configuration inputs and nine
arguments. The complete receipts also bind all 123 notices. The personal
configuration under /home remains writable and loads after the defaults.

Use fresh, distinct output roots and the three reviewed role digests in
netdrv, netstack, netcheck order.

```sh
python3 -B scripts/stage_desktop_network.py "$BASE" "$ROLES" "$NETWORK" \
  --network-slate --offline-root "$OFFLINE" \
  --sha256 "$NETDRV_SHA" "$NETSTACK_SHA" "$NETCHECK_SHA"
python3 -B -m unittest discover -s tests -p test_installed_engine.py
```

Use the roots only after success. Each root records its own manifest and
receipt hashes in `desktop-evidence/result.json`. Match these against
`PLANNED_OFFLINE` or `PLANNED_NETWORK` in
[scripts/desktop_selection.py](../scripts/desktop_selection.py) before
using the corresponding build procedure. The command reconstructs both
package snapshots and compares all 131 shared payloads, including modes.
Only the three executables under /usr/libexec/aether are added. Package
state and evidence differ because the network profile has a seventh
package. The offline selection requires no NIC at boot. Keep the private
peer and network supervisor flags exclusive to the opt-in profile.

Run the [host audit](DESKTOP-AUDIT.md) on both stages before using their
receipts for package, reboot or distribution claims.

### Separate offline client-order candidate

The separate `OFFLINE_SLATE_ORDER` selection uses Desktop `08e239042`,
including the client-order fix in Desktop #684. Its Origins SHA-256 is
`9004a7cd533348b6fb97c7000ac779139c9e98b7e5ac7e7cf495addab8888025`
and its payload receipt SHA-256 is
`9504a4d3d116a56ea19ff8a4d17a917acd2b3602d5ca014acdc86acb8ba55fb3`.
Supply its separately prepared stage and both exact hashes to the visible
offline build procedure. It keeps the standard terminal and existing
personal defaults. The paired `PLANNED_OFFLINE` and `PLANNED_NETWORK`
selections and their staging procedure remain unchanged. This selection
does not enable networking or change a default.

The [Desktop host record](https://github.com/gonz0w/aether-desktop/blob/c12cd108feb0998b964194850fee9065f2e6a216/dev-docs/verification/SLATE-OFFLINE-684-2026-12-29.md)
records its package, launch and fit checks. It has no installed guest or
release qualification.

### One pinned manager Restart diagnostic

Aether #246 with Desktop #18 and #52. For the offline diagnostic, use
Desktop's `--pinned-restart --slate --personal-config` manager build
with the matched process sources and the separate
[package receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-pinned-restart.json).
Its SHA-256 is
`b45d66aff95173a019c9afce2c3851f87959671836c6b745a6e2eea9356bbb30`.
Keep the stock, activation, interactive and network selections separate.

Use `--pinned-restart` with the offline visible invocations of
`check-desktop-program.py`, `measure-desktop-owner.py` and the development
`build-r1-zsh-owner.py` with both terminal and desktop and visible roles.
The first two reject a mismatched receipt or missing switch. Select
`-Dnative-desktop-restart=true` only for the companion offline kernel.
The default remains off.

Only this diagnostic allows the supervisor to read the pinned manager
and module images (roles 1 and 2) while the serial shell and exactly two
graphical shells hold their file views. Both graphical views must still
be shells. An extra child, a pending operation, an outstanding ticket,
a retired file service or an unready source blocks the read. Neither
shell receives a file handle. The kernel still checks the handoff phase
and the image loader still verifies the selected size and digest.
Ordinary launches retain the existing root-only read path.

For client controls, run the following from
`userland/experiments/filesystem-service` with a fresh output directory.

```sh
clang -std=c17 -Wall -Wextra -Werror -DAEFD_DESKTOP -DAEFD_FORK_BINDINGS \
  -DAEFD_EXEC_BINDINGS fd-restart.c fd-restart-tests.c -o "$NEW_DIR/restart"
"$NEW_DIR/restart"
```

The diagnostic binds F9 to plain Restart. The manager must have exactly
two clients. The supervisor admits one request from its live manager
channel after the command client exits and both terminals are running.
It reserves two fresh channel pairs and stages the manager before
teardown. The existing 32-byte framing carries selector 0x5253, operation,
offset, count and up to 16 payload bytes. The owner stores up to 4,096
bytes across its resident state and unused workspace tail. It seals a
contiguous record once. No application supplies a path, image or argv.

The manager closes X and module resources, drains workers, sends its
final frame and freezes. Only the supervisor may submit 0x23010 with
the manager handle, sealed grant, freeze sequence, original 512 launch
bytes and two fresh endpoints. The kernel checks the original image and
arguments together. Require the exact receipt before and after publication.
The replacement retains its PID and nonzero freeze receipt. Only the
published pinned replacement in epoch 1 can use that receipt for the
same three console metadata queries as the initial manager. Both live
endpoints, readiness, a consumed greeting and no prior outgoing request
are still required. The diagnostic reports at most three replacement
`fstat` descriptor numbers and results on serial. Require 0, 1 and 2
in order with result 0. Check the host router with

```sh
zig test -O ReleaseSafe -j1 --dep build_options \
  -Mroot=kernel/native_teardown_tests.zig \
  -Mbuild_options=kernel/native_restart_options.zig --test-filter 'native restart'
```

Both pinned profiles use the same absolute 1,500-tick deadline from
reservation, including image staging. Refuse to start if that deadline
would reach the 18,000-tick session limit. Progress cannot extend it.
The independent 1,500-tick cleanup limit is unchanged.

Only the order supervisor reports these handoff events through its
yield (selector 0x5254). Serial rows give the event, current tick,
absolute deadline, phase, polling slot and status. Phases 0 through 7
denote live, writing, sealed, draining, reading, loaded, ready and done.
A failed dispatch reports the error before containment when budget
remains. The kernel accepts at most 12 rows. No payloads are reported.

The module receives generation 2 while the desktop stays in epoch 1.
Require publication, record consumption, module exec, greeting and
native readiness. Listener creation and the manager's readiness reply
must both occur before completion. The latter confirms window capture.
Application readiness cannot be inferred from image admission alone.
The owner continues serving X and both
terminal connections, retires only old manager and module sockets and
clears the private record after the successor confirms loading. Normal
Quit after renewal requires eight peer reclaims. Failed handoff uses the
failure handback and cannot report successful restoration. If a page
read fails during reservation, the serial owner keeps the resumed PTY
reply without sending the packet twice. After a successful replacement
and Quit, both schedulers retire this one-shot diagnostic. The serial
shell remains available. Quit without replacement retains the ordinary
relaunch rule.

Only in this diagnostic, the published replacement manager can repeat
the initial console metadata checks on descriptors 0 through 2. It must
be ready and unfrozen in slot 1 of the original epoch with the verified
pin consumed. The same supervisor endpoint, launch read, empty channel
and writable output checks apply. The first reply ends this startup
window. This grants no file access or new descriptor.

The replacement manager marks progress with yield tag `0x4656`.
Only its ready main thread in the published, pinned slot 1 of epoch 1
can produce `NATIVE FVWM step=N tick=T`. The kernel accepts at most
20 strictly increasing IDs. These best-effort observations contain no
client data. A gap does not establish that an operation failed. The
yield itself can affect timing. It never extends the handoff deadline.

| Steps | Milestones |
| --- | --- |
| 1–2 | Record validated, then window state load returned |
| 3–4 | Return from defaults, reach startup configuration |
| 5–6 | Before the last argv command, after the argv command loop |
| 7–8 | Configuration finished, enter the event loop |
| 9–10 | Enter recapture, obtain the root window tree |
| 11–12 | Before unmapping the first eligible window and after its map handler |
| 13–14 | Same boundaries for the second eligible window |
| 15–16 | Capture order verified, reach startup functions |
| 17–18 | Enter and return from global restore |
| 19–20 | Before confirmation and after its successful reply |

Both pinned receipts use this step map. The final argv command reads
Slate decorations. Step 7 follows the personal configuration attempt
and precedes the F9 binding. Command and function returns do not prove
success. Windows are numbered in tree scan order, independently of
opening order. Only step 15 checks the captured pair against the record.
The final step can appear after the supervisor outcome.

Only the pinned replacement tests a literal menu key shortcut in
the top-level embedded defaults. Line 90 retains both monitor lookups
to establish current and previous monitor state. Later single-line
`Silent Key` commands through line 210 can omit those queries during
literal expansion on the same single-monitor topology generation.
Variable expansion, nested commands, first launch and normal command
dispatch retain their usual paths. No handoff limit changes.

The original pinned profile retains its 1,500-tick handoff and reports one `NATIVE restart` line when handoff
completes or a pending dispatch fails, before cleanup. Only the visible
supervisor in epoch 1 with a valid manager pin uses yield tag `0x5253`.
A missing line proves neither success nor expiry. The kernel samples
the report tick and derives the start from the unchanged absolute
deadline minus 1,500 ticks. Use the reason to identify the check that
failed. The report tick can be later than the failing check.

| Field | Values |
| --- | --- |
| phase | 1 writing, 2 sealed, 3 draining, 4 reading, 5 loaded, 6 ready, 7 done |
| module | Last step reached, from 0 waiting through 1 staging, 2 exec, 3 receipt, 4 publish, 5 startup write, 6 greeting wait and 7 ready |
| slot | Current poll slot or 0 outside polling |
| reason | 0 dispatch, 1 explicit deadline check, 2 failed park, 3 missing peer, 4 complete |
| status | Dispatch error or raw failed park result, 0 on completion, -4096 for an unrepresentable error |

The packed word uses bits 0–15 for deadline, then four bits each for
phase, module, slot and reason. The upper half holds the nonnegative
error magnitude. The kernel rejects out-of-range fields and duplicate
reports. The report carries no arguments, paths or client bytes. It
cannot change cleanup, renew the deadline or grant a serial channel.

The host checks include the transport, owner state and actual kernel
handler with test controls. They do not prove the full bridge, installed
cost, terminal continuity or recovery. Require separate review of the
frozen inputs and offline guest procedure before any guest run.

### Pinned Restart dispatch and spending

In the offline order diagnostic only, productive scans use the supervisor
yield selector `0x5832` with the same focus report. When the supervisor
resumes, the kernel returns the same event sequence and FIFO mask as
the private dispatch observation. Sampling on return includes producer
writes during the yield. Consume the pair once before the next scan.
Initial scans and scans after park still request a separate observation.
The supervisor refuses a saved observation at zero credit. For ten busy
single-request scans the host control spends 51 operations instead of
60, including ten yields and forty transfers. FIFO fragments stay at
16 bytes. The resumed mask can also carry a live status sample in bit
16 + slot for an empty, supervisor-owned request FIFO. Only admitted,
ready, unfrozen, nonterminal generation-one manager, X and terminal
workers qualify. The sample replaces a separate status query only
during recapture, after the record is loaded and before confirmation.
The seat, module, nonempty queues and any missing hint still require
the normal poll. The owner discards the sample after one scan. A
subsequent exit changes the event sequence checked before parking.
No status hint completes a lifecycle transition or renews a deadline.

The supervisor charges actual poll deltas to the selected peer.
Selector `0x5350` emits nonzero `NATIVE spend` rows. Each row costs a
yield. Bits 0–19 carry the balance at the boundary, 20–39 the cost,
40–43 the class, 44–47 the slot and 48–49 the interval. Upper bits
must be zero. At most 124 rows are accepted. Intervals end after
reservation (0), completed handoff (1), the first 100,000 operations
of repaint (2, omitted for earlier Quit) and manager exit (3).
Socket writes, reads and readiness are classes 0, 1 and 2. Replies
returning EAGAIN take class 3 instead. Other peer work, including
control frames, takes class 4. Class 5 in slot zero accounts for the
rest, including preceding trace yields. The last trace and cleanup
still consume credit after the final boundary. Use
`desktop_vm.restart.check_spending` on the cold serial log to compare
every closed interval with its balance change. Peer attribution
describes the client being serviced, not the origin of its traffic.

The diagnostic terminal combines adjacent dirty cells on one line and
contiguous ink pixels within one glyph row. No clean cell or gap is
filled. The scripted XCB test checks all eight-cell masks and all
five-pixel glyph rows.

### Installed Restart observation

For the separate order check, rebuild the pinned Slate manager and module
with independent mapping order and build the diagnostic terminal using `terminal.py --ewmh-restart` with the
same SDK and descriptor archive. Use
[the order receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-restart-order.json)
and the same offline Restart switches above. Exercise
`terminal-ewmh-test.c` with `-DAETHER_EWMH_RESTART` and run
`python3 -B -m unittest discover -s tests -p test_desktop_restart.py`.

Check all 13 image loads. After the initial 11, require a second
slot 1 load in generation 1 after slot 2 reclamation and before manager
publication, then slot 2 in generation 2. The manager retains its PID.
Reject missing, extra or reordered loads.

With the former 3,000-tick order allowance, the offline run at
Aether 8f8bccd61 and Desktop 511be31c6 spent 315,440
operations before recapture, 254,155 in recapture and 188,024 through
repaint and Quit. The remaining 242,381 credits precede final reporting
and cleanup. The original host check expected 12 loads and failed after
shutdown. The corrected observer passed on the retained serial log and
frames. This result applies only to the original guest inputs.

The current order receipt combines independent client ordering with
the literal menu key shortcut under the original 1,500-tick limit.
From validation of the replacement record until confirmation begins,
the order build resolves the current monitor at the origin if exactly
one monitor covers the entire X root. It still updates current and
previous monitor names. Other layouts and requests for actual pointer
coordinates keep the X query. Retain the startup and restore steps
alongside both F8 snapshots and the final lifecycle trace.

The two diagnostic terminals serialize their initial XID append and map
requests on the private X server. The observer compares this order with
the FVWM client list. Store different shell values in both PTYs. Raise
the first client A over B, send F8 to A and inspect the strip at client
offset (4,130). Each square is 8 pixels wide at a 10-pixel pitch.
Require purple, eight green, eight red and amber. Check the B,A stack
against the root frame tree, both live XIDs, the supporting window,
active window and input focus. F8 subscribes to the original supporting
window's destruction. The probe does not initiate a focus change.

Only the first real MapNotify for each diagnostic client requests focus.
Reparenting during Restart may map both clients again. Neither client
should take focus from the other on remap. The diagnostic coalesces map
and focus events in each batch and queries GetInputFocus. It samples
again on destruction of the original supporting window. The 4×4 square
at client offset (200,130) records green for focus before destruction,
teal for focus after it and red for no confirmed focus. An idle terminal
waits 40 ms between polls while input and pending work keep the 1 ms
interval. The shared operation count and all deadlines stay fixed.

Before each F8 and when reading its result, require
`desktop_vm.restart.focus_ready` alongside the active upper frame and
matching title. Require the lower square red. Reject any F8 strip on
the lower client. The key event, actual X focus and published active
window must also agree in the snapshot.
Within the existing frame wait, require `xid_row_ready` for the current
phase before accepting a passing strip. The last count cell can still
be unpainted when the strip is already visible. Send F8 only once per phase.
Decode the six XIDs (map, published list and stack) and three counts
from client rows 142 and 150 with `desktop_vm.restart.read_xids`.
Require two clients, publication in map order and reverse stacking
at each observation. Compare both rows across Restart with `check_xids`.

Send F9 once. Require retirement of the original module and admission
of generation 2 in the same desktop epoch. Verify the restored stack
before changing focus. If focus needs restoring, recheck the unchanged
stack on a second frame before clicking the already topmost A. Wait for
confirmed server focus before repeating F8 on A. Require purple and 17 green
squares, including the phase marker. The stored XIDs must match and
exactly one destruction of the previous supporting window must have
been observed, even if its numeric ID is reused. Read the saved values
from both shells by title. Activate the rendered Quit item only after
it is stable. Require the same serial Zsh PID and shell value, eight
peer and four serial-side reclaims, and a clean stopped disk export.
The diagnostic is separate from both personal plan selections.

## Stock Go pair on the host

Use an isolated public checkout and Rust 1.98.0. Run
`python3 -B sys-init/scripts/check-desktop-owner.py --stock-pair` from its
root. This checks a separate startup plan for FvwmDesktop (write fd 4,
read fd 3) and its adjacent fvwm-desktop-worker (stdin and stdout).
The module and worker each lose their pipe factory and unused ends.
The early exit control checks reclamation and refusal of stale handles.

For the status exchange set `desktop` to a clean
[Desktop checkout](https://github.com/gonz0w/aether-desktop/tree/74d7aabe48dcb48a3c21b93c83f28ad1685e4272)
at that revision and use Go 1.27.2. Keep the session offline.

```sh
export FVWM_SESSION_OWNER="$PWD/.desktop-scratch/owner/stock-pair/relay"
export FVWM_SESSION_WORKER="$PWD/.desktop-scratch/owner/stock-pair/worker"
export GOWORK=off GOENV=off GOPROXY=off GOSUMDB=off GOTOOLCHAIN=local
export CGO_ENABLED=0 GOTELEMETRY=off
(
  cd "$desktop/bin/FvwmPrompt" &&
  go test -mod=vendor -tags=aether_session_test -c \
    -o "$FVWM_SESSION_WORKER" ./cmd/fvwmdesktopworker &&
  go test -mod=vendor -tags=aether_session_test -count=1 -v \
    -run '^TestSessionStatus$' ./internal/desktopcontroller
)
```

Require two 52-byte requests, two exact 89-byte replies, EOF and reaping.
The manager's queued byte must survive both generations. Retire the two
generated binaries and their stock-pair directory after recording results.
The builder refuses to reuse an existing directory.

The host fixture models the panel in two contexts. It holds the manager
pipes in one stream owner and gives the test driver access only to a second
owner for worker traffic. References and process IDs can coincide. Route
tags come from the trusted host test and cannot authenticate a native caller.
The fixture stops on pending operations and limits each exchange to 128
frames including termination. The test starts the Go worker test process.
It does not execute the packed argument records or start a window manager.
Native use still needs authenticated routing, process and resource admission,
file access and checked installation. Existing FvwmMFL profiles stay fixed.

## Native stock launch development profile

[Issue #411](https://github.com/gonz0w/Aether/issues/411) authorizes a
separate non-visible four-image Owner. Use the host tools above and
four distinct inputs in a trusted, stationary build tree. The panel
and worker must be adjacent regular files with the names shown.

```sh
python3 -B sys-init/scripts/check-desktop-program.py \
  --desktop-manager "$manager" --desktop-xserver "$xserver" \
  --stock-pair "$modules/FvwmDesktop" "$modules/fvwm-desktop-worker"
python3 -B sys-init/scripts/measure-desktop-owner.py --desktop-entry joint \
  --desktop-manager "$manager" --desktop-xserver "$xserver" \
  --stock-pair "$modules/FvwmDesktop" "$modules/fvwm-desktop-worker"
```

Both commands select `native_desktop_stock` and compile the AESTK001
manifest with manager, panel, xserver and worker size and SHA-256 pins.
The supervisor reads those four fixed basenames from the immutable
root. It rejects duplicate image digests at compile time. Application
FILE requests fail before body transfer. The launch check has no
application discovery or persistent settings access.

1. The manager in slot 1 starts after Xvfb in slot 3 listens on /tmp/X0.
   Its StartFunction requests FvwmDesktop. The manager must use the
   [stock exec adapter](../userland/experiments/filesystem-service/fd-desktop.md#stock-launch-selection)
   and support this module selection. The existing FvwmMFL-only manager
   cannot supply that request.
2. Only the manager's copied slot 2 can replace its image with the
   pinned panel. Keep the existing two inherited module pipes, validated
   descriptors, exec receipt, retirement of the child factory and readiness.
3. After replacement the panel binds and listens on /tmp/w using the
   session socket protocol. The Owner launches the worker once in slot 4
   with a fresh channel pair and an empty descriptor table. The worker
   must connect to /tmp/w. Only the worker can connect. After accepting
   the worker, the panel must close the listener before connecting to
   /tmp/X0. The committed panel may connect to that X server on its own
   stream. The manager retains its separate X stream, and the worker
   cannot connect to X11. This profile has seven socket endpoints and
   two names. Socket requests use 32-byte frames and transfer at most
   16 data bytes at a time. The earlier host pipe fixture has different
   worker startup records.
4. The existing service probe ends on successful worker exit and drains
   the session. This is a one-shot launch profile. It does not keep a
   graphical desktop alive.

These commands check the Owner and its inputs on the host. They do not
install the programs, validate executable behavior or authorize a guest.
Keep the visible profiles, personal Slate, network and installed command
checks separate. A native observation still requires separate approval.

### Capture the stock development packages on the host

Start with the [Desktop #782 private stage](https://github.com/gonz0w/aether-desktop/blob/ef2dd9f90d03f4fea527e778f33a137a31256e9b/tools/maintenance/AETHER-PACKAGING.md#stage-the-four-stock-programs).
Keep the temporary package root stationary and use its absolute path
from the Aether source root.

```sh
python3 -B - "$pkg_root" <<'PYTHON'
from pathlib import Path
import runpy
import sys

snapshot = runpy.run_path('pkg-mgr/tools/desktop-snapshot.py')
files, programs = snapshot['capture_stock'](Path(sys.argv[1]))
print(snapshot['identity'](files), len(files), sorted(programs))
PYTHON
```

The separate reader pins both local records and rebuilds package state in
a fresh temporary directory. It compares the staged bytes and modes before
returning the manager, panel, X server and worker from the reconstruction.
The pinned stage yields 150 files including package state. The ordinary
reader still rejects that selection. This host check does not write an
OpenZFS seed, select a cold boot profile or run the four programs.

### Prepare matching stock tables

With Python 3.14 and zstd 1.5.7, use fresh private scratch directories
for the writer and cold reader. From the source root, set `pkg_root`
as above and `scratch` to an existing private temporary directory.
Keep the writer directory stationary while using its assembly file.

```sh
PYTHONPATH=tests python3 -B - "$pkg_root" "$scratch" <<'PYTHON'
from pathlib import Path
import runpy
import sys
from desktop_vm import package_tree

snapshot = runpy.run_path(str(package_tree.SNAPSHOT))
files, _ = snapshot['capture_stock'](Path(sys.argv[1]))
for name, cold in [('seed', False), ('cold', True)]:
    work = Path(sys.argv[2]) / name
    work.mkdir()
    package_tree.encode_stock(work, files, cold)
PYTHON
```

The encoder requires the complete reviewed snapshot identity, including
all notices and package state. Both headers select manager, panel, server
and worker in that order. Only the writer receives compressed chunks.
These host outputs still need separate seed supervisor and cold Owner
integration. The ordinary installed command continues to use its existing
selection.

### Link the stock filesystem pair on the host

Use the same private package root and the existing pinned AF07 build
dependencies. Choose a fresh output path under private scratch outside
the inputs. Run from the source root. This builds the filesystem engines
only. It does not run the preparation or boot commands.

```sh
python3 -B - "$pkg_root" "$DEPS" "$output" <<'PYTHON'
import hashlib
import os
from pathlib import Path
import sys

sys.path.insert(0, 'tests')
from check_desktop_vm import run_build
from desktop_vm import package_tree

root, deps, output = (Path(arg).absolute() for arg in sys.argv[1:])
env = dict(os.environ, ZIG_LOCAL_CACHE_DIR=str(output / 'cache'),
           ZIG_GLOBAL_CACHE_DIR=str(output / 'global-cache'),
           PYTHONDONTWRITEBYTECODE='1')
engines = package_tree.link_stock_pair(output, root, deps, run_build, env)
for role, engine in zip(('writer', 'reader'), engines):
    print(role, len(engine), hashlib.sha256(engine).hexdigest())
PYTHON
```

Both builds use one verified snapshot. Only the writer selects the
package seed diagnostic and embeds the compressed chunks. Inspect each
local `filesystem.json` for its loader result and ELF identity. Keep
build records private. An engine link cannot establish a successful
import, a working supervisor or a desktop session.

### Check the stock seed supervisor

Use the same stationary stock package root. Choose a fresh directory
`seed_work` outside that root. From the source root run the host transcript
and cross-link the supervisor.

```sh
python3 -B -m unittest discover -s tests -p test_desktop_seed.py
python3 -B - "$pkg_root" "$seed_work" <<'PYTHON'
import os
from pathlib import Path
import runpy
import sys

sys.path.insert(0, 'tests')
from check_desktop_vm import run_build
from desktop_vm import package_tree

snapshot = runpy.run_path(str(package_tree.SNAPSHOT))
files, _ = snapshot['capture_stock'](Path(sys.argv[1]))
code = package_tree.stock_seed_supervisor(Path(sys.argv[2]), files, run_build, dict(os.environ))
print(len(code))
PYTHON
```

Only the stock seed checks the four ordered names `fvwm3`,
`FvwmDesktop`, `Xvfb` and `fvwm-desktop-worker` against sizes from the
pinned snapshot. Each lookup must close before the next one. Use the
separate stock Owner for cold launch. The package-cold verification
supervisor and existing runner still require their original selections.
This check never creates a pool or dispatches either payload.

### Separate stock runner

The stock pair uses the ordinary Xvfb from the installed #449 build.
[Desktop verified the server and notices](https://github.com/gonz0w/aether-desktop/blob/aff7ebed17d1ffc2d4c625d5be88058a47c3afcc/dev-docs/verification/CORRECTED-XVFB-2027-01-01.md).
The earlier #703 pair completed its one-shot worker exchange. Keep it
consumed. This selection requires the [bounded readback pair](https://github.com/gonz0w/aether-desktop/blob/ef2dd9f90d03f4fea527e778f33a137a31256e9b/dev-docs/verification/PANEL-READBACK-2027-01-02.md).
After FVWM configuration and the first exchange, the panel waits for
exposure, draws a refresh arrow and checks its foreground and background
with GetImage. A second acknowledged exchange and EOF let the worker
exit and the supervisor drain. Host preparation cannot establish real
rendering or interactive input. Keep the persistent pair separate.

The stock runner accepts only the two complete payload hashes recorded
in [stock.py](../tests/desktop_vm/stock.py). In an isolated directory
place the reviewed writer and reader filesystem ELFs as
`writer-engine.bin` and `reader-engine.bin`, the stock seed supervisor as
`writer-owner.bin` and the measured stock Owner as `reader-owner.bin`.
Use private regular files. Generating a new build does not automatically
approve new payload identities.

Run the disk-free controls from the public Aether root.

```sh
python3 -B -m unittest discover -s tests -p test_desktop_pool.py
python3 -B -m unittest discover -s tests -p test_desktop_vm.py
```

Preparation creates a fresh private OpenZFS fixture. Use a new directory
outside the checkout, the retained dependencies and the four inputs
above. Keep all installed, visible and network selections separate.

```sh
python3 -B tests/check_desktop_vm.py --prepare-pool "$NEW_DIR" \
  --deps "$DEPS" --stock-pair "$INPUTS"
```

Only after separate execution approval and review of the exact pair
digest, use `--boot-stock-pool "$NEW_DIR" --sha256 "$PAIR_SHA256"`.
The ordinary pool command rejects this pair. The runner checks both
candidates before claiming the pair once. The seed has 1500 seconds.
Only its stopped, changed and verified disk may pass to the 180-second
cold stage. Any failed attempt consumes the pair.

The cold trace requires X setup, both Go processes returning zero,
controlled manager and server stops, all five reclaims and a clean
filesystem exit and halt. Panel collection may precede the worker
exit. Success covers one status exchange only. A persistent graphical
desktop still needs separate startup and drawing evidence.
