# FVWM development manager

Issue #417 selects a diskless development handoff from the actual FVWM main
at `9c6308ca287bd5ef2a51d6386579af9f67e91ae8`. This is host build evidence;
this lane did not execute a guest or qualify R1. The source checkout is read-only.
The lead owns integration, target loader limits, package assembly and review.

`manager_build.py` verifies the source commit, pinned offline host wheels and
supplied session-object digest. It archives the exact source into a private
build directory and invokes its real `tools/maintenance/aether_wm.py` Meson
recipe. That recipe verifies the SDK, UTC runtime, complete native dependency
overlay and compiler-rt inputs. Meson feature checks use the original startup
and runtime. After all 204 compilation steps, the script repeats the actual
Ninja final link with the supplied session, allocator and manager glue.
The source and intermediate directory are removed on completion or failure.
The generated stage remains available for the lead's live package assembly.

The only source changes to upstream startup remove the three `reopen_fd`
calls and the user-directory `mkdir` call. This profile has no stdio or writable
filesystem grants. It does not manufacture valid descriptors or filesystem
success. Launch with argv `fvwm3 -display :0` and environment `DISPLAY=:0`,
`HOME=/`, `FVWM_USERDIR=/`. Existing unsupported OS requests retain their
refusal behavior. This profile has one thread and a separate bounded 1 MiB
RW/NX heap at `0x04000000`, using the existing `runtime-storage.c` allocator.

Real option parsing reaches the wrapped `XOpenDisplay(":0")`; the wrapper
calls the supplied `aether_desktop_main` and terminates with its result. It
never returns a fake Xlib Display. Full FVWM Xlib initialization, placement,
configuration loading, modules, fonts and its ordinary event loop are not
implemented by this handoff. The XCB session owns the executable drawing and
event flow. `aether_fvwm_geometry` exports the actual upstream `gravity_resize`
operation with checked bounds for decoration geometry. Host tests exercise
northwest, center and southeast gravity and refusal without output mutation.

The supplied session contains a second copy of the same upstream cJSON and
background-plan source. The script makes only the exact overlapping
`cJSON_*` and `background_plan_format` symbols local in a private copy, rejects
any other duplicate, and checks that all other exports remain identical.
The original session bytes remain unchanged. The receipt records the exact
localized symbols and derived hash. No duplicate-symbol override is used.
The final manager replaces only the UTC runtime guard with `_aesp_start` and
`__aether_io`; the ordinary FvwmMFL target retains its original UTC guard.

Run from the isolated worktree root with `userland/build/fvwm-manager` absent:

```sh
timeout 180 python3 -B userland/experiments/x11/manager_build.py --session ../desktop-platform/zig-out/manager2/session.o --session-sha256 648e6c87beca9f50f3ff1d83b6f9766dc4eb2ce79845b5509b31f1d63303b02d
timeout 180 python3 -B userland/experiments/x11/test_manager_geometry.py
timeout 180 python3 -B userland/experiments/x11/check_manager.py --image userland/build/fvwm-manager/stage/usr/local/bin/fvwm3 --sdk ../native-current/sdk --output userland/build/fvwm-manager/native-check.json
```

The native XCB and Xau stages must exist first, built with `build.py` as in
README. Final-link substitutions are checked and recorded; their hashes match
the full native overlay's corresponding archives. The real no-FD-passing XCB
path calls the session's `recv`, `writev` and bounded `poll` facade. The image
also retains resolver/Xlib `sendmsg` and `recvmsg` functions, outside those
selected XCB paths. No network authority follows from linking them.

## Accepted host results

The final staged `fvwm3` is 3,712,520 bytes, SHA-256
`46235a45af27fa72995dfeabebe5d050805c97cdc94a2962cac519113051c0af`.
`receipt.json` records the real build closure. The executable is static x86_64,
with no external imports, relocations or interpreter, and exactly eight TLS
bytes. The native inspection streamed all instructions: 178 native `int 0x81`
sites and zero `syscall` or `sysenter` instructions. It checked actual startup,
XOpenDisplay handoff, exit and XCB input/output/poll call edges.
`native-check.json` retains the compact result and disassembly digest.
This is separate from target loader fit and guest execution.

The X.Org stages were also reproduced unchanged: Xvfb devices executable
1,326,536 bytes, SHA-256
`9caf71c0e809783384940932dfd67b520e04d163879e1c09b9008f312a7afbc4`;
precompiled keymap SHA-256
`65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768`.
The verified runtime adapter manifest SHA-256 remains
`3f257e619174e8f7e3d2fcc6d5142016613420ff732ead51cc9db72f4ee0737d`.

Earlier failed manager receipts `fvwm-manager-failed1.json` through
`fvwm-manager-failed6.json` retain failures. They exposed a missing temporary
config include; application symbols incorrectly entering feature probes;
application XCB exports entering probes; a mistaken Ninja target selector;
real duplicate upstream cJSON exports; and the obsolete UTC guard after the
successful session link. Each correction changed inputs before rebuilding.
The first geometry-test relocation used the wrong source-parent depth and
failed before compilation; correcting the relative path passed the real test.
The first native checker expected a direct output-to-writev edge; inspecting
the linked instructions established the actual `_xcb_conn_wait` intermediate,
and the corrected checker passed. No target failure was hidden by a fake
success or a changed runtime limit.

Retain FVWM COPYING and THIRD_PARTY_NOTICES, compiler-rt-LICENSE.TXT, SDK
COPYRIGHT.musl, the native overlay's checked component notices and the original
BSD-2-Clause adaptation sources. Package eligibility, full corresponding
source and distribution acceptance belong to the lead's package review.

## Upstream event loop and standalone module

The owner's next #247/#417 selection adds `--full-loop` to the same recipe.
This selection retains `main`, `XOpenDisplay`, `HandleEvents`, `AddWindow` and
upstream module registration, packet queues and dispatch. The previous handoff
remains separately selectable. The full profile never wraps `XOpenDisplay`.

Supply the manager transport object assembled from the platform lane's
socket-libc.c, wire.c, native.c, native-start.S and module-manager.c, compiled
with AETHER_MANAGER. Supply the Go lane's standalone module object and source
patcher. The latter adapts startup to its explicitly admitted listener and pipes.
Both input sets belong to the lead's independently pinned package selection.

The manager's exact `:0` display name resolves through its XCB connection entry
points to the existing owner-granted `x11` stream. Other display names and supplied
authentication are refused. Real Xlib constructs the Display from the actual
server handshake. XCB uses recv, writev and poll without descriptor passing.
No filesystem socket, hostname resolution or new device grant follows.
The server uses its existing built-in fixed and cursor fonts. Use `DefaultFont
fixed`, `UseUSPosition`, `!GrabFocus` and `!GrabFocusTransient` for the two-window
input trial. The supplied CLI configuration avoids filesystem config reads.
Unsupported filesystem and wall-clock calls retain their ordinary errors.
The fixed `aether` hostname is only a display-name component.

The module source adaptation preserves its real parser, callbacks and libevent
loop. The platform adaptation replaces module creation for exactly FvwmMFL with
one owner request, installs its two private nonblocking endpoints and retains
upstream module_create/module_register. The original defaults launch FvwmMFL
before processing CLI configuration. The lead owns startup and containment.

Both processes capture the caller-bound monotonic token before normal musl
startup. Each uses the existing fixed 256-page allocator. The manager's actual
poll adapter repeats at most 100,000 slices of at most 100 milliseconds, while
the external QEMU development deadline remains authoritative. Long waits retain
the caller's timeout, errors propagate and an exhausted local bound fails.

Run from the system root, with absolute input paths and the reviewed digest.

```sh
python3 -B -O userland/experiments/x11/manager_build.py --full-loop --session "$MANAGER_OBJECT" --session-sha256 "$MANAGER_SHA" --module-object "$MODULE_OBJECT" --module-patcher "$MODULE_PATCHER"
python3 -B -O userland/experiments/x11/check_manager.py --full-loop --image userland/build/fvwm-full-loop/stage/usr/local/bin/fvwm3 --sdk "$SDK" --output zig-out/full-loop/manager-check.json
python3 -B userland/experiments/x11/test_full_loop.py
```

Fresh full-loop build outputs measured 980 manager pages including stack and
79 module pages, plus a 256-page heap for each. The manager uses 1,236 pages
against its approved 1,536-page development slot. Both have four TLS bytes.
The manager checker found actual main-to-XOpenDisplay and main-to-HandleEvents
calls, Xlib-to-XCB transport calls, real module launch/registration, 178 native
interrupt sites and zero Linux syscall instructions. Host admission tests pass
for the exact display, wrong display/authentication, socket/connect failure and
poll slicing, timeout and error behavior. The host test's first compile lacked
macOS's absent SOCK_NONBLOCK constant, then passed with a target-only mock flag.

The first full build failed its preliminary link on the module launch symbol.
The platform patcher now permits a weak unresolved reference only for the
preliminary link, and the final checker requires the real native definition.
The second build linked the manager but its module relink rejected an absent XCB
archive that the module does not use. Restricting that replacement to present
inputs passed both final links. A subsequent build added the explicitly private
XCB display resolver after inspecting Xlib's normal filesystem socket path.
The first call-edge checker assumed a direct XOpenDisplay-to-xcb_connect edge.
Disassembly established the actual _XConnectXCB intermediate and its corrected
check passed. All compact failure logs and receipts remain retained. Host builds
and these controls do not establish guest or R1 qualification.

The first corrected diskless boot reached module startup. libevent's polling
backend still initialized its internal signal pipe before dispatch. The
standalone link now redirects evutil_make_internal_pipe_ to the module's
private 64-byte FIFO. Check the linked evsig_init_ call with llvm-objdump
on the staged FvwmMFL. The original helper can remain in the static archive
object, but the startup call must resolve to the private implementation.
The module measures 275,224 bytes and the manager is byte-identical.
