# Native mawk producer

The selected #17 batch builds the full, unmodified mawk 1.3.4-20260302 program
for the bounded package record/schema and view commands. The Rust Owner retains
filesystem custody. This producer builds and inspects the executable; it does
not admit a process, change an intake limit, grant file access, or run a guest.
The existing host and Linux reference builders remain separate.

## Inputs and command

Provision the exact archive in `source.lock.json`, the existing guarded Aether
musl SDK, and the current pinned tools in `.deps/source-tools.json`. The SDK
must include its `sdk.json`, verified `stage/usr` members and retained matching
`musl-1.2.6` source for the real stdio/fork providers. No download or installation
occurs. Commands below run from the system repository root.

```sh
python3 -B userland/experiments/awk-reference/build-native.py \
  --archive /path/to/mawk-1.3.4-20260302.tgz \
  --sdk userland/build/hash-leaf/sdk \
  --tools-lock .deps/source-tools.json \
  --out-dir userland/build/mawk-native
```

The output directory must be fresh and under `userland/build`. The only provider
selection is `r1-zsh-source.py::build_mawk_providers`. It returns the real ordered
target objects, linker wraps and compile flags. The producer rejects missing,
duplicate, foreign or non-relocatable objects, and requires exactly one real
staged `_Fork.o`. There is no caller-supplied object list or fallback to hash,
host or Linux reference bindings.

The compiler driver uses the existing `x86_64-linux-musl` ABI spelling with an
explicit freestanding Aether sysroot, headers, CRT and libc. This spelling does
not select Linux runtime objects. Source compilation uses C17, `-Oz`, strong
stack protection, section splitting and stack-usage records. Paths map to
`/src/aether`, `/build/aether` and `/sdk/aether`; receipt object/log identifiers
are relative to the output directory. Recorded location substitutions recover
the exact original command arguments.

Mawk's two upstream table generators use the pinned compiler and the installed
macOS arm64 development SDK. They emit tables only. Their host executables are
never included in the target link. Release timestamps preserve the shipped parser
instead of regenerating it with an unrelated yacc. All archived C source hashes
are checked after the build, including generated `scancode.c`.

The existing classification probe must compile and link before the musl
`isnan`/`isinf` cache answers are selected. No classification program is executed
by this producer. Default locale, regex and optional builtin configuration follows
the measured source build; linkable functions do not imply native authority.

## Outputs and checks

Success retains `mawk.elf`, its actual `config.h`, bounded tool logs and
`build.json`. The receipt binds archive/tool/SDK/provider identities, ordered
mawk and provider objects, before/after strip sizes, load segments and the actual
production loader parser/layout result. It rejects unresolved externals, an
interpreter/dynamic image, writable executable loads, executable stack declarations
and disassembled Linux `syscall`/`sysenter` instructions. The loader harness runs
on the development host and parses the ELF as data; it never executes mawk.

The receipt's success status means target build and static fit only. Native argv,
held script/record inputs, stdin/stdout/stderr, allocation peaks, status and complete
cleanup need the matched Owner/profile and native trial. The earlier measured
269,448-byte hash-provider baseline is a comparison, not a minimum, a mawk binding
pin or permission to increase a resource limit.

```sh
python3 -B userland/experiments/awk-reference/test-native.py
```

These focused controls check target-object rejection and order, shipped Makefile
object selection, executable-shape refusals, actual shell-wrapper argument routing,
stable receipt identifiers and source-pin refusal before effects. They do not
rebuild mawk or supply runtime semantics. Run one fresh source build when the
matched provider changes; do not repeat an unchanged passing build for bookkeeping.

## Bounds and retention

The build uses the existing bounded tool runner: 180 seconds per leaf, 300 seconds
for the aggregate, and at most 4 MiB captured per command. Logs over 1 MiB retain
their captured hash/size and last 1 MiB. Success removes its generated source,
objects, table generators, wrappers, probe ELF, loader harness and local caches.
The current named `mawk.elf` remains for matching image construction and review;
retire it after its consumer completes. A failed build records the failing command
and leaves only its owned working directory for bounded diagnosis, then retirement.
Never delete the canonical SDK, archive, source checkout or shared tool caches.
