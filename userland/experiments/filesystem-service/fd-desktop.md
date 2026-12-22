# Native desktop client adapter

This development adapter routes the real manager and FvwmMFL through the
existing native descriptor, copy-fork and exec clients. It does not provide
X.Org, guest qualification or a general executable search path.

Compile the existing descriptor client closure with `AEFD_DESKTOP`,
`AEFD_FORK_BINDINGS` and `AEFD_EXEC_BINDINGS`. Add `fd-desktop.c` and
`fd-desktop-native.c`, `fd-desktop-io.c`, the real `fd-fork-native.c`, `fd-fork-stage.c`,
`fd-fork-frame.c`, `fd-exec.c` and `fd-exec-native.c`. Use
`fd-desktop-native.c` instead of `fd-shell-entry.c`. Retain the matched public
musl fork, runtime and `copy_rebind` implementation. Link with
`--wrap=main`, `--wrap=__aether_io`, `--wrap=_exit`, `--wrap=read`,
`--wrap=write`, `--wrap=close`, `--wrap=readv` and `--wrap=writev`.
The wrapped I/O symbol is `__wrap___aether_io`; runtime retains its raw
`__aether_io` definition. The explicit scalar and vector wrappers call the
authenticated client entry directly. They are required because the pinned
runtime's internal syscall references can bypass wrapping its raw I/O symbol.
Inspect the matched target's call sites when linking; references internal to
libc or the runtime need separate routing evidence.

The I/O wrappers are selected only with `AEFD_DESKTOP`. They preserve errno
on success and translate raw client failures to libc `-1` and errno. Scalar
lengths and aggregate vector lengths must fit SSIZE_MAX; nonempty pointer
ranges must be nonnull and must not wrap. The vector count is bounded at
the pinned musl limit of 1024. Validate every vector before any transfer,
then submit at most one bounded prefix of the first nonempty vector. This
permits partial nonblocking transfer without retrying after an uncertain
outcome. Empty transfers still reach the authenticated descriptor client.

The entry admits one native startup record and publishes readiness before
calling the real main with its original arguments. Manager slot 1 requires
reserved descriptors 0, 1 and 2 with CLOEXEC. Module slot 2 requires the exact
six-argument form below. Unsupported slots and failed admission/readiness
stop the image. A returning main finalizes the descriptor client through the
existing wrapped exit.

The only supported `execvp` and `execve` invocation has this form.

```
/usr/local/libexec/fvwm3/1.1.6/FvwmMFL WRITE_FD READ_FD none WINDOW CONTEXT
```

The path must also be argv[0]. File descriptors are distinct canonical decimal
values from 0 through 15. WINDOW and CONTEXT are canonical lowercase,
unprefixed hexadecimal strings, 1 through 16 digits. Zero is `0`. Validation
precedes transport. The borrowed compact argument list is
`[WRITE_FD, READ_FD, WINDOW, CONTEXT]`. The existing 608-byte exec codec receives
path `FvwmMFL`, argc 4 and envc 0. The Owner supplies the environment and must
reconstruct the six arguments for the module image. Caller environment entries
are never forwarded. The Owner independently validates live inherited pipe
authority and the matched image before commit. A known refusal returns errno;
an unknown exec outcome uses the existing direct fail-stop path.

In this closed profile the Owner completes pending pipe requests with EAGAIN.
All pipes have immutable nonblocking status, shared by aliases and copies.
F_GETFL reports the endpoint's access mode plus O_NONBLOCK. F_SETFL accepts
supported access flags with O_NONBLOCK retained and rejects clearing it or
adding unsupported flags. Other profiles retain their current behavior.

Follow the [integrated build and host checks](../../../docs/NATIVE-DESKTOP.md#host-checks)
for the matched client and Owner. Run `python3 -B tests/check_desktop_traffic.py`
from the repository root to exercise the client and Owner transcript alone.
The host supplies channel observations and the native copy result.

## Joint desktop probe

The desktop fork adapter validates the kernel's 16 auxiliary pairs plus
the terminator. It checks the child memory, reader, writer and thread
grants before updating any inherited entry. The fourth output comes from
r8. The child must still be single threaded. Musl completes its own TID
and list repair. The session-runtime witness keeps its smaller layout.

Only the joint Owner dispatches the private stream frames. Each little-endian
32-byte request carries four 32-bit fields (0x534b, operation, handle and
count) and up to 16 bytes of data with zero padding. The reply starts with
a signed result and can carry receive data at offset 16. The module listens
on the fixed name `/tmp/f` after its first confirmed exec. The manager
connects. Each direction has 32 bytes of buffering. A reader drains queued
bytes before EOF. A writer gets EPIPE after peer close. Listener and
accepted endpoint have independent lifetimes. The client retires on an
uncertain exchange or malformed reply. Handles are separate from FDs,
and the service does not create a filesystem socket or expose poll readiness.
