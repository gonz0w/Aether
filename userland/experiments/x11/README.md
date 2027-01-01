# X11 libraries for Aether

See [X.Org patch selection and upgrade checks](patches/README.md) for
the vanilla link check and the Aether runtime and display builds.

This [#247](https://github.com/gonz0w/Aether/issues/247) experiment builds
libXau and libxcb core, Render, RandR and XKB for the Aether x86_64 musl
development SDK. It stages only the
xorgproto headers used here. An independent static executable links the
Xauthority reader and disposal code against the target library. It uses
an in-memory record with synthetic data and a checked, initialized TLS
word. Nothing in these checks reads a session cookie or opens a display.

## Inputs

Use a dedicated public worktree and Python 3.11 or newer. Supply the retained
native development SDK directory as SDK. Its SHA256SUMS digest is pinned
in build.py. The SDK supplies the target headers, startup objects, libc and
the tools.lock.json pins for Clang, LLD and LLVM tools. Keep these inputs
read-only. This private SDK is separate from the frozen release candidate.

Acquire the upstream archives separately from the offline build. Their
SHA-256 pins come from the [protocol](https://github.com/freebsd/freebsd-ports/blob/983dd3edd9676cbb9520990a6d85d00ebf8d273c/x11/xorgproto/distinfo)
and [authority](https://github.com/freebsd/freebsd-ports/blob/983dd3edd9676cbb9520990a6d85d00ebf8d273c/x11/libXau/distinfo)
distinfo records. The recipe verifies both before consuming their members.
Keep libXau COPYING, COPYING-x11proto and COPYRIGHT.musl with the staging
output. Hash comparison does not verify a publisher signature. Review the
complete redistribution obligations before packaging.

Run from the repository root. Skip acquisition when all four inputs are present.

```sh
mkdir -p .deps/x11
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/xorgproto-2026.1.tar.xz https://www.x.org/releases/individual/proto/xorgproto-2026.1.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libXau-1.0.12.tar.xz https://www.x.org/releases/individual/lib/libXau-1.0.12.tar.xz
```

The two XCB archives use the same immutable ports revision's
[libxcb](https://github.com/freebsd/freebsd-ports/blob/983dd3edd9676cbb9520990a6d85d00ebf8d273c/x11/libxcb/distinfo)
and [xcb-proto](https://github.com/freebsd/freebsd-ports/blob/983dd3edd9676cbb9520990a6d85d00ebf8d273c/x11/xcb-proto/distinfo)
records. libxcb 1.17.0 is pinned to
`599ebf9996710fea71622e6e184f3a8ad5b43d0e5fa8c4e407123c88a59a6d55`.
xcb-proto 1.17.0 is pinned to
`2c1bacd2110f4799f74de6ebb714b94cf6f80fb112316b1219480fd22562148c`.
Acquire them before building.

```sh
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libxcb-1.17.0.tar.xz https://xcb.freedesktop.org/dist/libxcb-1.17.0.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/xcb-proto-1.17.0.tar.xz https://xcb.freedesktop.org/dist/xcb-proto-1.17.0.tar.xz
```

## Build and admission

```sh
timeout 180 python3 -B userland/experiments/x11/check-inputs.py
timeout 180 python3 -B userland/experiments/x11/build.py --inputs .deps/x11 --sdk "${SDK:?set SDK to the Aether musl development SDK}"
timeout 180 zig test --dep native_elf -Mroot=userland/experiments/x11/admission.zig -Mnative_elf=kernel/native_elf.zig
```

The build uses an empty sysroot, an explicit header list, no inherited
include or link flags and no configure scripts. The compiler triple selects
the musl C ABI. Static linking uses the Aether startup and libc objects.
All eight upstream libXau objects use the single-threaded configuration
with pathconf, unistd.h and explicit_bzero. Threaded client use needs its
own review. Check x86_64 archive members, linked symbols, no external
imports or relocations and the Aether interrupt transport. The linker can
retain musl's local hidden zero-valued _DYNAMIC entry. The build rejects
every other named undefined symbol.

Zig 0.16.0 checks the final executable through the real application parser
and rejects a corrupted ELF header. An uninitialized TLS-only segment can
lie outside mapped loads. The nonzero initial word gives this consumer a
file-backed TLS image and lets it check the startup value if later run.

The output directory userland/build/x11 must be absent. It receives the
headers, notices, lib/libXau.a and authority.elf. Record the hashes and
page count, then remove the owned stage and test caches after the check.
No target executable is run. Native Xauthority parsing, filesystem locking,
connection admission, XCB requests, Xvfb, keyboard behavior and the visible session
remain open.

## XCB build scope

The verified upstream Python generator and xcbgen modules produce xproto,
bigreq, xc_misc, render, randr and xkb bindings from the pinned XML sources.
The development host used Python 3.14.7. Python modules are loaded only from the
verified source tree in a temporary directory with a clean environment.
The build compiles all eight upstream core objects and stages libxcb.a,
libxcb-render.a, libxcb-randr.a and libxcb-xkb.a with their headers and notices.
Compiler file-prefix mapping makes temporary source paths stable. Keep the
verified archives as development inputs. The script temporarily extracts the
needed upstream files, removes those files on completion or failure and refuses
an occupied output directory. Allow at most 256 MiB for this owned build and
its generated stage, with a 180-second command deadline.

The recipe initializes the pathname socket address in the extracted
libxcb 1.17.0 xcb_util.c. Its Unix opener passes the full structure to
connect. Uninitialized bytes after the NUL fail the installed adapter's
padding check before the Owner sees a request. The pinned source archive
stays unchanged. Exercise the opener with nonzero stack fill and the
real adapter using the following command from the system root.

```sh
python3 -B userland/experiments/x11/test_installed.py Installed.test_xcb_display_connect
```

The XCB configuration retains the upstream 16,384-byte output queue, uses poll
and libc pthread synchronization, and disables XDMCP and abstract sockets.
HAVE_SENDMSG is explicitly zero independently of DRI3. Inspect xcb-undefined.txt
for the compiled core imports. They include recv, writev, poll, fcntl, close,
shutdown, pthread mutexes and condition waits. The generic utility object also
requires socket, connect, address lookup, socket options and peer information.
This is an inventory of compiled dependencies. No thread creation, named
connection or network authority follows from linking them. The linked musl
resolver can include recvmsg even though this XCB core uses recv.

xcb-link.elf retains real attach, RandR version-query and XKB-extension code
through volatile typed function pointers. Its main checks those references and
initialized TLS. It never opens a connection or sends a request. The SDK requires
an __aether_io descriptor hook. This witness supplies a documented ENOSYS refusal
for every hook request because it has no installed descriptor owner. Replace
that witness hook with the reviewed #415 facade before selecting a native client.
A successful link or loader check cannot establish working sockets, pthreads,
blocking, timers, cookies or extension responses.

The recipe checks x86_64 archive members, retained consumer symbols, no external
imports, runtime fixups, interpreter or Linux syscall instruction, and an Aether
interrupt transport. The two Zig admission cases use the unchanged real loader
and corrupt each header as a refusal control. check-inputs.py rejects missing and
corrupted XCB archives before extraction. Compare output hashes across fresh
builds to check host include/library search-path isolation. Remove only the
owned userland/build/x11 stage and dedicated zig-out caches after retaining
compact results in #247. No installation or release gate changes are selected.

## Xvfb server compilation

The next offline recipe compiles nine original X.Org server units against
Aether's development musl headers. It covers the Xvfb input/output entry points,
extension registration, server main, request dispatch, connection management,
readiness, request I/O and the poll backend. It creates libxvfb-start.a with
real unresolved server and library references recorded in undefined.txt.

Acquire these additional [reviewed source pins](https://github.com/gonz0w/Aether/issues/247#issuecomment-7849963654)
from the upstream release directories. The exact names and SHA-256 values are
in xvfb.py. Keep each verified archive under .deps/x11.

```sh
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/xorg-server-21.1.26.tar.xz https://www.x.org/releases/individual/xserver/xorg-server-21.1.26.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/xtrans-1.6.0.tar.xz https://www.x.org/releases/individual/lib/xtrans-1.6.0.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libXfont2-2.0.10.tar.xz https://www.x.org/releases/individual/lib/libXfont2-2.0.10.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/pixman-0.46.4.tar.xz https://cairographics.org/releases/pixman-0.46.4.tar.xz
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/x11 -p test_xvfb.py -v
timeout 180 python3 -B -O userland/experiments/x11/xvfb.py --inputs .deps/x11 --sdk "${SDK:?set SDK to the Aether musl development SDK}"
```

Run from the repository root with Python 3.14.7 and the pinned SDK tools.
No Meson or Ninja is needed for this object checkpoint. It extracts verified
sources into a private temporary directory and removes them after completion
or failure. The output directory userland/build/xvfb must be absent. Keep the
compact xvfb-*.json receipts under userland/build, including failed receipts.
Record the archive hash and imports, then remove only the generated xvfb stage.
The extracted sources and stage use less than 256 MiB. Each command has the
existing 180-second bound. Preserve the source archives as development inputs.

The explicit dix-config.h is limited to these objects. It enables software
Render, RandR, XKB, XInput, XFixes and Damage declarations, uses libc poll,
disables input-thread creation and leaves SHM, GLX, device drivers and mmap
framebuffer paths unselected. The unchanged server defaults still request
1280 by 1024 at depth 24. A future launch must explicitly select 320 by 240
and enforce the reviewed grants and resource bounds. No runtime operation is
implemented by these configuration definitions. Initialized TLS and ELF
admission apply later to a complete executable.

The recipe verifies every source before extraction, uses target headers with
an empty sysroot and a clean compiler environment, and checks the x86_64
object headers and expected exported/imported symbols. Ten missing or changed
source controls reject before extraction. It retains upstream notices for
server, protocol, Xtrans, pixman and Xfont2. Those two libraries supply headers
here. The dependency recipe below builds their target archives.
Per-file redistribution review remains required before packaging.

The full link below builds the remaining server objects and Xtrans.
Verify listener and authentication behavior with #415 before desktop use.
Full Meson configuration would also need pinned host Meson/Ninja and target
pkg-config metadata. Runtime fonts, keymaps, private session admission, server execution and
pixels remain open in #247. This object
checkpoint makes no executable-size or peak-memory claim.

## Software rendering and bitmap font dependencies

The dependencies.py recipe builds four static Aether target archives. Pixman
uses its upstream generic C implementation and compiler TLS, with SIMD backends
unselected. Xfont2 includes bitmap BDF/PCF support, built-in fixed/cursor fonts,
file readers and gzip support. Fontenc uses zlib for encoding files. FreeType,
bzip2, font servers and their network transport are unselected in this first
bitmap-font configuration. Those choices match the first Xvfb font requirement.

The added fontenc pin is from the earlier [source review](https://github.com/gonz0w/Aether/issues/247#issuecomment-7849963654).
The zlib 1.4 pin is recorded in the [Buildroot security update](https://lists.buildroot.org/pipermail/buildroot/2026-November/816095.html).
The recipe checks their SHA-256 values along with the existing pixman, Xfont2
and protocol pins before any extraction. Archive hash comparison does not
verify a publisher signature. Acquire the two new source archives once.

```sh
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libfontenc-1.1.10.tar.xz https://www.x.org/releases/individual/lib/libfontenc-1.1.10.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/zlib-1.4.tar.xz https://zlib.net/zlib-1.4.tar.xz
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/x11 -p test_dependencies.py -v
timeout 180 python3 -B -O userland/experiments/x11/dependencies.py --inputs .deps/x11 --sdk "${SDK:?set SDK to the Aether musl development SDK}"
timeout 180 zig test --dep native_elf -Mroot=userland/experiments/x11/dependency-admission.zig -Mnative_elf=kernel/native_elf.zig
```

Use the same Python 3.14.7, LLVM 21.1.8 and verified SDK as the other recipes.
The output directory userland/build/xvfb-deps must be absent. Every build uses
an empty sysroot, explicit verified headers, clean compiler environment and
mapped temporary source paths. It extracts into a temporary directory and
removes sources/intermediates after completion or failure. Allow 256 MiB for
this dependency experiment and the existing 180-second command bound. It
stages public headers, archives, selected configuration, upstream notices,
musl notice and imported symbol inventories. Retain the source archives as
current dependencies. Record hashes in #247 and remove the generated stage
and dedicated Zig caches after retaining compact deps-*.json receipts.

The native dependency-link.elf retains real image-creation, encoding, font
initialization and compression functions through typed volatile pointers.
That pulls the bitmap/font registration code and decompressor into a complete
static consumer. It checks initialized TLS and pointer linkage in main.
Its required SDK descriptor hook refuses every request with ENOSYS. No image,
font or stream operation runs during this build. The recipe checks target
objects, static closure, retained consumer symbols, no runtime relocations
and disassembles bounded address ranges to reject Linux syscall instructions.
The separate Zig check admits the image through the unchanged application
parser, counts all load and startup pages and rejects a corrupted ELF header.

The initial consumer measured 687,648 file bytes and 168 pages including
startup. This measures the closed link witness. Full Xvfb will also include
server state, pixels, heaps and runtime resources. The full link below includes Xtrans and the server XKM reader.
Runtime font and keymap access and session authority remain open. Native dependency behavior still requires an executable guest check.
The pinned upstream notices govern the libraries. The original recipe and
link witness use BSD-2-Clause and do not relicense upstream payloads.

## Full Xvfb static link experiment

server.py extends the source build to the software server, DIX, fb, mi,
Render, RandR, XInput, XFixes, Damage, sync, Present, OS and XKB units. It
uses each selected upstream Meson source list, the upstream stub main and
XInput/XKB stubs. The server supplies its own XKM reader. The added
libxkbfile and Xlib archives supply headers only. The pinned libmd SHA-1
source supplies X.Org's existing glyph hash interface. SHA-1 is not selected
for capability or package integrity.

Acquire the added sources using the exact PINS in server.py. Header pins
come from the upstream [Xlib announcement](https://www.mail-archive.com/xorg-announce%40lists.x.org/msg01796.html)
and [XKB file announcement](https://www.mail-archive.com/xorg-announce%40lists.x.org/msg01871.html).
The SHA-1 source pin comes from the [libmd announcement reference](https://marc.info/?l=buildroot&m=168796518030223&w=2).

```sh
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libX11-1.8.12.tar.xz https://www.x.org/releases/individual/lib/libX11-1.8.12.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libxkbfile-1.2.0.tar.xz https://www.x.org/releases/individual/lib/libxkbfile-1.2.0.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/libmd-1.1.0.tar.xz https://archive.hadrons.org/software/libmd/libmd-1.1.0.tar.xz
timeout 180 python3 -B -O userland/experiments/x11/dependencies.py --inputs .deps/x11 --sdk "$SDK" --size-profile
timeout 180 python3 -B -O userland/experiments/x11/server.py --inputs .deps/x11 --sdk "$SDK"
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/x11 -p test_server.py -v
timeout 180 zig test --dep native_elf -Mroot=userland/experiments/x11/server-admission.zig -Mnative_elf=kernel/native_elf.zig
```

Run the ordinary X11 recipe above first to produce libXau. The full server
requires its exact hash and the four separate xvfb-deps-size archives.
The size profile leaves the original dependency recipe and archive hashes
available. It adds -Oz, function/data sections and removes unwind tables.
Server objects additionally retain stack protection, use section collection
and safe identical-code folding, and strip the executable. Original Aether
C has no unwind path. No feature is removed by these linker choices.

The development server uses the upstream MAXDEVICES override at 32 and
keeps MAXCLIENTS at 2048. This bounds static per-device arrays. Device-ID
validation and runtime input admission still need review and guest checks.
It does not grant 32 devices or 2048 clients. Actual runtime resources must
fit the selected profile before launch. The map file checks retained server
symbols even though the executable is stripped. The SDK descriptor hook
returns ENOSYS for every request, with a nonzero initialized TLS word so
ELF TLS is mapped. Replace that hook with the reviewed descriptor owner
before selecting an executable server session.

precompiled-keymap.c replaces runtime compilation for this build. It accepts
only evdev/pc105/us with empty options/variant and reads the fixed delegated
file /usr/share/X11/xkb/aether-us.xkm. Missing files, incomplete XKM sections,
foreign selection and runtime string/named compilation fail closed. It
never spawns xkbcomp, constructs output filenames, deletes the map or falls
back to another map. test_server.py checks the actual selection and cleanup
function bodies with host I/O/parser doubles, plus all missing/changed source
pins. Production types and XkmReadFile linkage come from the actual server.
Use the [precompiled map recipe](KEYMAP.md) to generate the fixed map on
the host and check key symbols through libxkbfile. The server has a
separate XKM reader. It still needs a read-only guest file grant and a
native load check. A filesystem path grants no authority by itself.

Use a 256 MiB temporary build allowance and the existing 180-second leaf /
300-second focused bounds. Preserve failed server-*.json receipts and compact
results. Remove only owned xvfb-server, xvfb-deps-size and dedicated cache
outputs after final review. The pinned archives remain current dependencies.
A successful static link does not establish loader acceptance, live sockets,
fonts, keyboard behavior, display output or R1 qualification.

The current size profile links 244 native units and passes the unchanged
application ELF parser at 1,316,920 file bytes and 370 pages including the
startup stack. The first links were 507, 474 and 428 pages as source closure
and unused-section/size flags improved. The 32-device build with separate
size dependency archives fits under the unchanged cap.
Only 14 pages remain under image admission. The 640-page application trial
would leave 195 pages after this image and 75 pages of 320 by 240 pixels
at four bytes each. That arithmetic excludes dynamic allocations, font
caches, queues, page rounding for extra mappings and session state.
The smaller ABI17 socket fixture from #415 cannot launch this image.
Do not infer a working server from the link. MAXDEVICES validation, actual
keymap contents and live descriptor behavior remain target checks.

## Closed desktop runtime candidate

The dedicated desktop experiment links runtime.c and runtime-storage.c instead
of the upstream stub main and the refusing descriptor witness. It embeds the
verified 12,224-byte US XKM and opens a read-only fmemopen stream for the actual
server XKM parser. The libc allocator uses one explicitly mapped 256-page
RW/NX region at 0x04000000. First-fit blocks coalesce on free, preserve live
allocations on failed realloc and honor aligned allocation. Both public and
musl internal allocator names route through this allocator. It creates no
memory grants or mappings. A missing grant is a startup failure.

The server's fixed argv selects display 0, 320x240x24, built-in fonts, no lock
file, Unix transport only, no reset and audit level zero. Access control is
provided by the separate authenticated transport owner. The -ac selection
applies only to the closed profile where all other transport paths are
unavailable. It requires the #415 session grant check before listener access.
The original link-only recipe remains available without runtime arguments.

Supply an explicit JSON adapter manifest and its SHA-256 to server.py. The
manifest contains an absolute repository root and a files object mapping
repository-relative names to exact SHA-256 hashes. Include socket-libc.c,
socket-libc.h, wire.c, wire.h, native.c, native-start.S and xtrans-io.c under
userland/experiments/socket-libc, and user/native-memory/adapter.h. The recipe
verifies every listed input before compiling it. Paths with parent traversal
or absolute source names are refused. Retain the exact manifest with compact
results when integrating a candidate.

```sh
timeout 180 python3 -B userland/experiments/x11/server.py --inputs .deps/x11 --sdk "$SDK" --runtime-manifest "$ADAPTER_MANIFEST" --manifest-sha256 "$ADAPTER_MANIFEST_SHA256"
timeout 180 zig test --dep native_elf -Mroot=userland/experiments/x11/runtime-admission.zig -Mnative_elf=kernel/native_elf.zig
clang -std=c11 -Wall -Wextra -Werror -DAETHER_HEAP_HOST_TEST userland/experiments/x11/test_storage.c -o /tmp/aether-xvfb-storage
/tmp/aether-xvfb-storage
```

The fresh output path is userland/build/xvfb-runtime. This candidate's main
runs dix_main, and the existing native entry captures the caller-bound
monotonic token before libc startup. Its clock and descriptor-limit wrappers
report only the selected profile. Unsupported wall-clock/resource requests
fail. Standard output and error use the bounded retained native output path.
Signal handlers and filesystem operations still require actual native support
or truthful refusal. Numeric stages 101/102 mark main/dix_main, 110 opens the
embedded map, 111/112 enter display/screen initialization, 113 enters Dispatch
and 120 enters FatalError. Stage requests pass no pointers and zero unused
registers. Kernel policy owns their admission and diagnostic limit.

The private runtime starts with 16 event slots for the virtual core
devices. The upstream growth and allocation failure paths remain in place.
The upstream -maxclients 64 option selects its smallest runtime limit.
The transport owner still admits just one client. The virtual pointer
retains 16 motion samples per device. A master sample includes three 32-bit
values per valuator plus the timestamp, so the 36-valuator history alone
saves over 100 KiB compared with the original 256 samples. Stage 114 marks
a decoded map with every required section, 130 a missing map and 256 plus
a mask the missing sections. The first heap exhaustion reports 1024 plus
the requested size rounded up to units of 64 bytes.

The server stores 24 internal events per input batch. The original 100
records consumed 308,800 bytes per buffer. Limit a pointer fill to four
barrier events in addition to its raw and device events. The scroll loop
reserves twelve remaining records before generating a press/release pair.
The existing bounded excess-event handling remains. This small virtual input
profile requires separate input-load testing before interactive use.

The private runtime selects Xorg's no-lock-file implementation. The owner
serializes X0 and admits a single designated client. Upstream ignores the
-nolock argument for an unprivileged server, so this profile omits it.
The loader receipt records the current file size and image pages including
startup. Add the dedicated 256-page heap to check the 640-page total. The real loader and corrupt-header control
pass. The initial runtime candidate lacked initialized TLS, which the parser
rejected. Initialized, checked TLS fixes the mapping. Map inspection also
exposed musl's internal allocator path, now wrapped and excluded by an explicit
link guard. Host storage tests cover fragmentation, coalescing, overflow,
exhaustion, alignment, full-capacity reuse and realloc failure preservation.
A static link and these controls do not establish successful server startup.
The integrating lead owns the separately reviewed guest candidate and all R1
qualification remains separate.

The size-profile pixman cache is process-local for the single-thread desktop
profile. Its upstream TLS declaration expands to an empty storage qualifier
only in that profile. The ordinary dependency build keeps compiler TLS.
This prevents the 384-byte fast-path cache from forcing musl's startup TLS
allocation through mmap before main. Runtime ELF verification requires one
initialized TLS template of at most 16 bytes. The actual loader still checks
that template against mapped loads. This profile must not gain threads while
using a process-local pixman cache. Runtime input tests require all eight
adapter sources and headers to have manifest pins, and reject excess TLS.

FatalError diagnostics emit stage 120 followed by 32768 plus the low 15 bits
of a hash over at most the first 64 format-string bytes. The kernel receives
only this numeric value. Hash collisions are possible. The value identifies
a candidate site for diagnosis and is never an authorization decision.

## Checked framebuffer and PS/2 development profile

Add --devices to the explicit runtime build to select a separately granted
boot framebuffer and read-only input stream. The original runtime selection
keeps its earlier behavior. This entry captures the caller-bound R13 input
token before libc startup and retains the existing R12 clock capture.
Only the server receives these grants.

The DDX uses the actual screen pixmap after X.Org rendering. It checks one
320x240 depth-24, 32-bpp screen and sufficient row stride, then presents it
at 2x nearest-neighbor scale in a centered 640x480 rectangle at (80,60).
The checked boot framebuffer is 800x600, pitch 3200, RGB shifts 16/8/0,
at virtual address 0x02000000. Its border uses Hearth dark 0x211e19.
The border is initialized once and unchanged pixels are skipped on later
copies. There is no shadow allocation. Stage 115 is emitted only once when
the actual copied top-left 16x16 source region is black except for the white
4x4 application rectangle at (10,10). All four scaled copies are checked.
A generic nonzero pixel cannot satisfy this condition.

The server polls at most 64 input bytes per block-handler invocation through
trap 0x28016 with RDI holding its input token and other arguments zero.
EAGAIN ends the batch. Keyboard bytes use tag 0x100 and mouse bytes 0x200.
The q35 controller must deliver translated set-1 keyboard scans and standard
three-byte PS/2 mouse packets. The parser preserves partial packet state,
ignores malformed tags and unsynchronized packet starts, suppresses duplicate
key makes, recognizes supported extended keys and skips Pause sequences.
Mouse overflow packets are discarded. Motion uses signed nine-bit deltas
with inverted Y and the standard left/right/middle button mapping.

Events enter the actual Xvfb keyboard and pointer devices through
QueueKeyboardEvents and QueuePointerEvents, followed by mieq processing.
No XTEST request or client-generated input event participates. The block
handler bounds its next poll delay to 10 ms and services screen updates
while the client waits. QMP 'a' should produce X keycode 38 press/release,
Return keycode 36, relative (+24,+12) motion in source coordinates and
button 1 press/release for a left click. Physical framebuffer deltas are
twice the X coordinates. The normal pointer starts near source center.

```sh
timeout 180 python3 -B userland/experiments/x11/server.py --inputs .deps/x11 --sdk "$SDK" --runtime-manifest "$ADAPTER_MANIFEST" --manifest-sha256 "$ADAPTER_MANIFEST_SHA256" --devices
clang -std=c11 -Wall -Wextra -Werror userland/experiments/x11/test_devices.c -o /tmp/aether-devices-test
/tmp/aether-devices-test
timeout 180 python3 -B -O userland/experiments/x11/test_scanout.py
timeout 180 zig test --dep native_elf -Mroot=userland/experiments/x11/devices-admission.zig -Mnative_elf=kernel/native_elf.zig
```

The fresh output directory is userland/build/xvfb-devices. Host tests cover
real decoder state transitions and the actual scanout function body with a
host framebuffer substitute. They check the scaled picture, border, bounds,
format refusal and exact stage oracle. They cannot establish hardware input
or DIX delivery. The integrating lead owns the separately reviewed kernel
input/framebuffer grant, QMP input, screenshot comparison and guest cleanup.
Shared Experience pins and broad conformance remain unavailable in this
public checkout. Palette use alone makes no renderer-conformance claim.

For this device build, TouchListenerGone and GestureListenerGone check the
same device list as upstream before allocating scratch events on disconnect. A keyboard and
pointer without touch or gesture classes have no such listeners.
If a matching class exists, the original allocation and cleanup still run. The
device witness rejects allocator failures and FatalError through shutdown.

### Five-worker desktop server

The standalone FvwmMFL session uses a separate server build. Its X.Org
heap is 384 pages (1.5 MiB), matched only by slot zero in the AENDSK03
kernel profile. The earlier devices server, manager and module retain 256
pages. File limits, device rights and the precompiled keymap do not change.
Use the same adapter manifest and prerequisites as the devices build.

```sh
timeout 180 python3 -B userland/experiments/x11/server.py --inputs .deps/x11 --sdk "$SDK" --runtime-manifest "$ADAPTER_MANIFEST" --manifest-sha256 "$ADAPTER_MANIFEST_SHA256" --devices --modules
clang -std=c11 -Wall -Wextra -Werror -DAETHER_HEAP_HOST_TEST -DAETHER_FIVE_WORKER_SERVER userland/experiments/x11/test_storage.c -o /tmp/aether-xvfb-modules-storage
/tmp/aether-xvfb-modules-storage
```

Supply userland/build/xvfb-modules to the modules source map in pkg-mgr.
The separate Origins input is server/Xvfb-modules.elf. Run the default
allocator test above as well to check the original bound.

The same modules server supports the independent XCB clients in AENDSK06.
In X.Org 21.1.26 the internal repeat flag occupies the sequence field until
delivery. A first recipient's sequence number could make the next recipient
see a false repeat and receive a release before the press. The modules
recipe now copies a single core key event on the stack for each recipient
before XKB filtering and sequence stamping. The upstream archive and device
path stay unchanged. Earlier server receipts use revision 0911030.

Run the test_server.py command above with the pinned X.Org archive in
.deps/x11. The core key test compiles the original and adjusted delivery
paths with a recording output sink. It checks ordinary keys, real repeats
and detectable autorepeat. A missing archive leaves that coverage open.

## Separate display service producer

The #249 development profile selects `--display-service --devices --modules`.
It writes one 320×240 XRGB8888 frame to the private shared mapping and receives
bounded raw input from the separate display service. It has no framebuffer
mapping or controller-read grant. A nonzero startup R13 token rejects startup.
Existing direct-device builds retain their behavior.

The producer header starts at 0x02200000, pixels at 0x02201000 and the
read-only display response at 0x0224c000. Words are aligned little-endian
atomic u32 values. Header words 0–7 contain sequence, the kernel-seeded session epoch, width
320, height 240, stride 1280, format 0x34325258, extent 307200 and consumed
input count. Response words 0–2 contain acknowledged sequence, generation
and produced input count. Its 64-entry tagged raw input ring begins at
word 16. The kernel seeds header word 1 with epoch 1 through 8 before launching
X.Org. The producer captures it once into private state and preserves that
word when initializing metadata. Zero, epoch 9 and larger values reject
initialization in the bounded AENDSK10 profile.
The response must match the captured epoch. Replies from both earlier and
future sessions are refused. Response generation zero is
accepted only before display initialization, with zero input and acknowledgment
counters. An old epoch cannot release a frame or deliver input into a later
session. Each new process initializes its private decoder and frame counters.

Pixel stores are relaxed. Publishing the next sequence uses release
ordering. A frame remains immutable until an acquire read observes its
acknowledgment. A busy producer leaves the submitted frame untouched and
samples the current software pixmap at the next block callback. Sequence
exhaustion, stale or ahead acknowledgments, input count regression, ring
overrun and malformed tags fail closed. The existing PS/2 decoder consumes
at most 64 input words, publishing consumed count with release ordering.
There are no new startup stage markers.

Run from the X.Org development worktree root with prepared dependency
outputs. Supply the reviewed adapter manifest and its SHA-256 independently.

```sh
clang -std=c11 -Wall -Wextra -Werror -fsanitize=address,undefined userland/experiments/x11/test_display_producer.c -o zig-out/full-loop/display-producer-test
zig-out/full-loop/display-producer-test
python3 -B -m unittest discover -s userland/experiments/x11 -p test_runtime_inputs.py -v
python3 -B userland/experiments/x11/test_scanout.py
timeout 180 python3 -B -O userland/experiments/x11/server.py --inputs .deps/x11 --sdk "$SDK" --runtime-manifest "$ADAPTER" --manifest-sha256 "$ADAPTER_SHA256" --devices --modules --display-service
```

The fresh output is `userland/build/xvfb-display/Xvfb.elf`. Clang's C11
atomic builtins keep this profile compatible with the pinned SDK's strict
headers, which omit stdatomic.h. Host controls and an actual target link
establish producer behavior and build fit. End-to-end display authority,
mapping isolation and native presentation remain integration checks.


## Extension negotiation in the native drawing client

The AENDSK01 drawing client now sends RandR QueryVersion 1.5 and XKB
UseExtension 1.0 on its admitted X11 connection before drawing. It requires
RandR 1.5 or newer and a supported XKB 1.x reply. Both replies must be
ordinary, fixed-size replies without a protocol error. Failure settles both
requests, disconnects and exits 123. Success continues the existing known
pixel drawing/readback and normal disconnect witness.

The drawing recipe pins the two extension libraries and their generated
headers along with the existing core XCB inputs. Build the library stage
first, then run these commands from the repository root.

```sh
python3 -B -m unittest discover -s userland/experiments/socket-libc -p test_xcb_inputs.py
python3 -B userland/experiments/socket-libc/draw-build.py --sdk "$SDK" --xcb userland/build/x11 --output zig-out/x11-draw
```

The controls run the actual negotiation function under ASan/UBSan with
controlled reply and error objects, including old versions, unavailable
extensions, malformed replies and successful negotiation. They check that
both replies are settled and all returned allocations freed. The native
link verifies both request/reply paths and application loader admission.
Live extension acceptance and pixels still need the separately reviewed
AENDSK01 guest. A library link alone supplies no server execution evidence.

## Installed X.Org service for #246

The installed build uses the authenticated filesystem Owner's AF_UNIX
namespace and AEFDB001 startup record for slot 3. It receives the conventional
X11 address through the checked /tmp/X0 alias. The pkg-mgr input uses
usr/libexec/aether/Xvfb and launch_abi aether-installed-af-unix-v1.
The service entry calls the installed desktop runtime initializer before
entering dix_main. Memory allocation uses the installed runtime's checked
mapping calls. The runtime provides monotonic clock reads and bounded sleeps.
The pinned XKB keymap remains embedded and Xtrans directory creation is omitted
because the session Owner creates and authorizes its private socket namespace.

Build libraries, rendering dependencies and the keymap with the existing
commands above. Build the service descriptor archive using
userland/experiments/filesystem-service/desktop-service.py. Take its reviewed
archive SHA-256 from the descriptor build receipt. From the system root, run
these commands with absent output paths.

```sh
python3 -B userland/experiments/x11/installed.py \
  --descriptor zig-out/installed/descriptor.a \
  --descriptor-sha256 "$DESCRIPTOR_SHA256" --output "$NEW_MANIFEST"
python3 -B userland/experiments/x11/server.py --inputs .deps/x11 \
  --sdk ../native-current/sdk --installed-manifest "$NEW_MANIFEST" \
  --installed-sha256 "$MANIFEST_SHA256"
```

The first command prints MANIFEST_SHA256. The build pins the external archive,
descriptor and runtime source inputs, then compiles the installed runtime
against the checked SDK. It produces userland/build/xvfb-installed/Xvfb.elf
and source notices. No fixed-address diskless allocator, private clock token
or diskless stream transport is linked. Keep the notices alongside the Origins
package payload. The installed build and diskless flags cannot be combined.

The installed Xtrans listener checks its new descriptor against
`sysconf(_SC_OPEN_MAX)` before bind. Xvfb supplies 32 for this query to
cover the existing socket range 16 through 31. Other queries go to libc.
The target does not implement the rlimit calls used by musl for this query.

The installed Xvfb runtime starts a reaper thread before opening the display.
The kernel refuses a whole-process channel wait while that thread exists.
For this server only, the descriptor client yields on EAGAIN during a
32-byte control exchange and resumes at the current byte offset. Each
direction keeps its 16,384-attempt limit. A failed yield, other transfer
error or exhausted budget retires the channel without replaying the request.

With the pinned Xtrans and xorgproto archives in .deps/x11, the installed
host test below traces the Xtrans listener through the C adapter and Rust
socket owner. It delays replies behind a yield and models the kernel's
threaded wait refusal. Expect socket creation, ENOENT on the initial unlink,
then successful bind and listen. Withhold the first reply to check that
one request exhausts the budget without a second socket creation.

For #415 the installed server emits bounded numeric observations on slot 3
through the existing eight-byte observation path. The only permitted peer
is the manager. No request bodies, paths or identifiers are reported.

| Value | Server observation |
| --- | --- |
| 221 | Xtrans accepted the connection |
| 222 | Authorization succeeded and setup output is about to start |
| 223–225 | Confirmed writes cover the eight-byte prefix, half the body and the entire setup respectively |
| 226 | First positive request read after setup |
| 227 | First dispatch has opcode 98 and five words, consistent with Xlib probing BIG-REQUESTS |
| 228–229 | Confirmed writes cover 16 then 32 bytes of the first reply |
| 230–239 | Dispatch counts 2, 4, 8 and successive powers of two through 1024 |
| 250 | Unexpected first request shape, stop |

These marks measure server progress. They cannot establish client receipt
alone. The services observer requires 221 through 229 in order before
Go exit zero and the normal exit tick. Exercise the observer from the
root with `python3 -B -m unittest discover -s tests -p test_desktop_pool.py -k services_require`.

Only the installed Xvfb build classifies selected FatalError formats at
AbortServer exit, after upstream cleanup. Codes 151 and 152 mean partial
and missing listeners, 153 screen creation, 154 poll initialization,
155 and 156 default text and cursor fonts, 157 and 158 event queue and
store, 159 screen bookkeeping, 160 allocation, 161 core devices,
162 XTest and 163 server client creation. Other aborts retain status 1.
No formatted messages or arguments cross the service boundary.

### Retain installed build evidence

Use one private checkout throughout. Regenerate the installed manifest
after changing any source. The selection includes `build.py`,
`dependencies.py`, `keymap.py`, `precompiled-keymap.c` and the display
producer and decoder. The verifier rejects older selections and other
checkout roots. Supply all 15 pinned archives even when intermediate
libraries are already present.

The server prints the path to its JSON receipt. Require a successful exit,
no `failure` and an empty `compile_failures` list. Compare the following
fields under `installed_inputs` before retiring disposable outputs.

- Match `manifest_sha256` to the exact manifest bytes, `files` to the full
  selection and `archives` to the original tarballs.
- Check `generated`, `compile_units` and `link_inputs` against the build.
  Link paths use the command log's `/xvfb` placeholder for temporary files.
- Check the SDK and tool lock hashes against the runtime record and its
  tool identities. Inspect `patches` for the selected X.Org overlays.

Rehash `Xvfb.elf` and `Xvfb.map` against `outputs`, then compare the ELF
digest with the matching installed package receipt. Keep compact receipts
and failure diagnostics private. These hashes do not authenticate the
builder, establish how prerequisite libraries were built or qualify a guest.

For the application admission check, copy the resulting ELF to
zig-out/installed/Xvfb and run the following focused controls.

```sh
python3 -B -m unittest discover -s userland/experiments/x11 -p test_installed.py
zig test --cache-dir zig-out/installed/x-cache \
  --global-cache-dir zig-out/installed/x-global --dep native_elf \
  -Mroot=userland/experiments/x11/installed-admission.zig \
  -Mnative_elf=kernel/native_elf.zig
```

Link inspection requires the real installed descriptor startup, native I/O
wrapper, Aether interrupt transport and no Linux syscall instruction, external
imports or runtime relocations. These checks establish target artifact fit
and build identity. Guest listener admission, real X11 exchange and session
cleanup need the separately reviewed installed session experiment.

### Installed display and terminal host checks (#249, #246)

For the separate display producer, append `--display-service` to the installed
server command above. Use the ordinary installed descriptor for Xvfb. This
writes `userland/build/xvfb-installed-display/Xvfb.elf`. Leave out the
development `--devices` and `--modules` switches. The producer exchanges
frames and input with the Rust seat and has no direct device access.

From the system root, use a fresh output directory D and the same SDK and
X11 libraries as the server. The terminal requires its own descriptor archive.

```sh
X=userland/experiments/x11
python3 -B userland/experiments/filesystem-service/desktop-service.py \
  --sdk "$SDK" --terminal --output "$D/terminal.a"
python3 -B "$X/terminal.py" --sdk "$SDK" --descriptor "$D/terminal.a" \
  --output "$D/aether-terminal"
rustc +1.98.0 --target=x86_64-unknown-none --edition=2024 -C opt-level=z \
  -C panic=abort -C relocation-model=static -C lto=fat -C codegen-units=1 \
  -C link-arg=-Tuser/native-init/sustained-worker.ld -C strip=symbols \
  user/display/desktop.rs -o "$D/display.elf"
clang -std=c11 -Wall -Wextra -Werror -c "$X/seat-test.c" -o "$D/seat.o"
rustc +1.98.0 --edition=2024 --test --cfg x11_peer -C link-arg="$D/seat.o" \
  user/display/desktop.rs -o "$D/seat-test"
"$D/seat-test"
zig test kernel/native_desktop_display.zig
zig test kernel/native_desktop_console.zig
```

The host tests cover the C producer and Rust peer, generation checks,
opposite mapping permissions, stale peer rejection and independent PTY
input credit. The terminal uses the installed /tmp/X0 transport and accepts
only its assigned startup identity in epoch 1 or 2 and matching argv[0]
(`aether-terminal` or `aether-terminal-2`). Neither terminal inherits
descriptors. At 320 by 240 the windows overlap. Verify focus and raise on
each, then close one and verify the survivor before checking serial recovery.

### Graphical resize and hangup (#246)

On the installed US keymap, focus the terminal and use Ctrl+Shift+minus
to shrink its client by four columns and two rows, or Ctrl+Shift+equals
to grow it by the same step. FVWM decides the actual geometry. Only an
X ConfigureNotify updates the grid and the dimensions reported to the
PTY. Ctrl+Shift+W closes that frontend, including a live shell session.
These shortcuts consume their keypress locally.

To move a focused terminal, hold Ctrl+Shift and drag with the left mouse
button inside the client. The terminal releases its pointer grab and sends
`_NET_WM_MOVERESIZE` to FVWM, which tracks the pointer until release.
Ordinary clicks remain available for focus.

From the system root, use a fresh work directory for `D` and run

```sh
X=userland/experiments/x11
clang -std=c11 -Wall -Wextra -Werror "$X/terminal-state-test.c" -o "$D/terminal-state-test"
"$D/terminal-state-test"
```

For the installed check, run `print $COLUMNS $LINES` before and after
shrinking the focused window. Verify both changed frame edges as well as
the shell output. Close that window while its shell is at the prompt.
Require frontend exit before the supervisor stops and reaps the matching
shell. Match the PTY by its first accepted input, since stacking alone
does not identify a process. Run the same command in the survivor and
check its original dimensions before exiting to serial and exporting.
This exercises supervisor handling of master loss. It does not establish
POSIX SIGHUP delivery to a foreground process group.
