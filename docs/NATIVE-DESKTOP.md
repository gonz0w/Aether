# Experimental native desktop loader

The opt-in desktop profile provides loader capacity for the real `fvwm3` and
`FvwmMFL` images, packed startup arguments and two inherited module pipes.
Ordinary profiles retain their existing limits. This checkpoint covers host
checks and kernel compilation.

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

The desktop profile partitions 16,000 of 16,384 backing pages between five
process slots of 1,536 pages each, the engine (8,192) and the Owner (128).
The linked client build used 994 pages for the manager and 93 for the
module, leaving 542 and 1,443
respectively. These counts include the 16-page stack. Runtime heap and
mapping demand remain unmeasured. Admission requires a file of at most
5 MiB, at most 1,280 pages including stack and load segments within
`[0x200000, 0x800000)`.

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

The kernel still reserves a physical pool for each process at boot. Stack
growth shares its 1,536 pages with the image, heap, TLS and other mappings.
An 8 MiB reservation does not guarantee that much resident memory. The
initial mapping remains eager, as do ordinary anonymous mmap requests.
Kernel copies require already resident user buffers. Fork copies resident
pages privately. Exec retires the old mappings and starts with an empty
extension. General VM objects and copy-on-write are tracked in
[VM-01](https://github.com/gonz0w/Aether/issues/31).

## Launch contract

The `AENFS020` envelope contains the engine and an `AENMX013` payload.
Caches one and two hold the manager and module. Cache three is reserved.
The host fixture substitutes module bytes for the engine and reserved image.
Never boot or distribute this fixture.

The Owner adapter in
`sys-init/prototypes/native-filesystem-session/desktop_exec.rs` packs
512-byte argument records for a first-generation manager in slot 1
(`0x23002`) and module replacement in its copied child in slot 2
(`0x23006`, then `0x23007`). Each process needs a fresh Owner RPC pair.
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
The cross-link used 47,608 of 49,152 code bytes and 3,656 of 4,096 runtime
bytes. The conservative stack estimate was 8,032 of 65,528 usable bytes, leaving 57,496 bytes.
Measure stack use again with any compiler or profile change.

The loader check calls the real fault handler with synthetic fault addresses
and error codes. It checks sparse allocation, zeroing, guards, denial without
partial updates, private copies and clean replacement. To verify the memory
planner, startup contract, Owner mapping and stack inspector separately, run

```sh
zig test kernel/native_memory.zig
zig test kernel/native_launch.zig
python3 -B -m unittest discover -s tests -p test_fs_owner_stack.py
python3 -B -m unittest discover -s tests -p test_owner_stack_constants.py
```

## Remaining integration

A guest must still demonstrate hardware fault delivery, instruction retry,
translation invalidation, isolation, exhaustion and safe reuse after exit.
The static Owner estimate also needs a guest high-water measurement.

The opt-in Clang client links the musl fork and shim and routes the selected
module through two nonblocking pipes. The [client contract](../userland/experiments/filesystem-service/fd-desktop.md)
describes descriptor admission and the closed exec request. Live engine
and IPC scheduling, display and socket descriptors, guest execution, X.Org,
Go, installation and release qualification remain open.
