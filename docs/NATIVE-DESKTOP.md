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
supervisor reserves 128 contiguous pages, and the engine reserves 8,192 pages
across the usable ranges. Half the remaining pages are retained as system
headroom. Application frames, ledgers and page tables share the other half.
The former fixed 40,960-frame application ceiling no longer applies. The
supervisor mappings and metadata share an architectural 512 GiB virtual window.
Application capacity is derived from usable RAM and ranges from 7 to 126
processes. Slots 0 and 6 remain reserved for the engine and supervisor.
Applications share the pool, with no guaranteed per-slot share. The host loader fixture uses 45,500 frames.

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

Applications receive generation-bound memory and thread grants. Thread capacity
is derived from the admitted process capacity, from 2 to 32 worker slots per
application. The auxiliary vector entry `0xa006` supplies the thread grant.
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
The manager starts on display `:0` with a module path and a StartFunction
for FvwmMFL. The module receives its path, write FD, read FD, `none`,
window and context in lowercase hexadecimal. The integrated test uses
`6 3 none 0 8` after the path. Only those two pipe ends may survive exec. A console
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

Deployment and a general executable loader remain open. The real manager and
module have host loader coverage. Guest execution, measurement of the real
Owner stack high-water mark and live desktop memory demand remain open.

The opt-in Clang client links the musl fork and shim and routes the selected
module through two nonblocking pipes. The [client contract](../userland/experiments/filesystem-service/fd-desktop.md)
describes descriptor admission and the closed exec request. Live engine
and IPC scheduling, display and socket descriptors, guest execution of the
manager and module, X.Org, Go, installation and release qualification remain open.
