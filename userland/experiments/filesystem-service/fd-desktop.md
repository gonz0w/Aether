# Native desktop client adapter

This development adapter routes the real manager and FvwmMFL through the
existing native descriptor, copy-fork and exec clients. It does not provide
X.Org, guest qualification or a general executable search path.

Compile the existing descriptor client closure with `AEFD_DESKTOP`,
`AEFD_FORK_BINDINGS` and `AEFD_EXEC_BINDINGS`. Add `fd-desktop.c` and
`fd-desktop-native.c`, `fd-desktop-io.c`, `fd-desktop-socket.c`, the real `fd-fork-native.c`, `fd-fork-stage.c`,
`fd-fork-frame.c`, `fd-exec.c` and `fd-exec-native.c`. Use
`fd-desktop-native.c` instead of `fd-shell-entry.c`. Retain the matched public
musl fork, runtime and `copy_rebind` implementation. Link with
`--wrap=main`, `--wrap=__aether_io`, `--wrap=_exit`, `--wrap=read`,
`--wrap=write`, `--wrap=close`, `--wrap=readv` and `--wrap=writev`.
For the process build also wrap socket, socketpair, bind, listen, connect,
accept, accept4, send, recv, sendto, recvfrom, poll, ppoll, getsockopt,
setsockopt, ioctl, stat, lstat, chmod and unlink. Non-/tmp paths still use libc.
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

### Local stream descriptors

The installed joint probe starts the authenticated manager and first child.
The Owner also supports two explicitly assigned service roles in the existing
third and fourth process slots. The trusted launcher must call
`admit_desktop_service` with the selected X server or Go client after image
verification and channel installation. The Owner checks the process identity,
first epoch, current generation and lifetime. A fork, a numeric slot or a
client message cannot select a role. The two-image launcher still needs the
installed X.Org and Go executable selection under #246. The host traffic
control supplies their admitted channels and checks revocation.

The X server binds `/tmp/X0` and the manager connects. The committed module
binds `/tmp/f` for the Go command client and the existing manager probe.
Neither service worker can access the other name. Reserved connections
cannot be inherited by the module or attached to an already shared socket.
The diskless drawing probe uses its own private transport.

Sockets use FDs 16–31, separate from the ordinary file and pipe table. After a
successful native copy the child gets its own references and close-on-exec
flags. The confirmed replacement drops flagged references before accepting
requests from the new image. After startup the child restores the remaining
descriptors at their original numbers. Closing one copy preserves other
holders. The last close or process retirement releases the endpoint.

The session has six endpoint slots including pending connections and six
volatile directory entries. Bind creates a socket inode with mode 0600 in
the session’s /tmp. Each absolute path is one nonempty component under
/tmp, up to 16 bytes including the prefix. Stat and lstat report the inode
and mode. Authorized clients need the owner write bit for connect. Only the creator
can chmod or unlink. Last close leaves a stale node until unlink. Unlink
allows a fresh inode at the same path without redirecting existing streams.
The namespace ends with the session. There is no durable OpenZFS socket
type, cross-session access, descriptor passing, duplication or blocking mode.

A listener admits up to two pending peers, subject to available endpoints.
Last close drops pending peers and leaves any linked inode in place.
Accepted streams remain independent. Each endpoint buffers 16 bytes. Readers
drain queued bytes before EOF. Full queues return EAGAIN and disconnected
writes return EPIPE.
Socketpair joins two fresh descriptors directly. F_GETFL reports nonblocking
mode. SO_KEEPALIVE and SO_REUSEADDR are local flags without network probes
or an override for occupied names.

Poll queries each requested endpoint without consuming data. Pipe queries
check the holder, direction and generation. Socket queries check process
identity and a non-recycled handle. Positive waits use the monotonic
clock and short sleeps between scans. At most 32 entries are accepted.
Ppoll accepts a null signal mask and rounds positive timeouts up to
milliseconds. The client does not provide signal-mask replacement or
a kernel event subscription.

The installed adapter translates exactly `/tmp/.X11-unix/X0` to `/tmp/X0`
for bind, connect, stat, lstat, chmod and unlink. The Owner authorizes the
short endpoint using the caller's role. Other display numbers, extra path
components and spelling variations do not select this alias. A sockaddr
may omit its terminal NUL when its supplied length ends at the last path
character. When a NUL is supplied, every remaining byte within the supplied
sockaddr length must be zero. Nonzero trailing bytes are refused before
transport. The filesystem calls take an ordinary NUL-terminated C string.

Each 32-byte request uses four little-endian 32-bit fields (0x534b,
operation, handle and argument) followed by up to 16 bytes with zero
padding. A signed result starts each reply. Reads return bytes at offset 16.
Stat returns a positive inode and a mode word at offset 4. Unused bytes
must be zero. The client retires on malformed or uncertain completion.

| Operation | Argument |
| --- | --- |
| 1 socket | FD in handle field, close-on-exec bit in argument |
| 2 bind, 4 connect | Name length, followed by name bytes |
| 3 listen | Backlog |
| 5 accept | FD plus 32 if close-on-exec |
| 8 close, 9 status | Zero |
| 6 send, 7 receive | Transfer size |
| 10 pipe status | Generation, with pipe selector in the handle field |
| 11 pair | Second unused socket handle |
| 12 set descriptor flags | Close-on-exec bit |
| 13 restore | FD in handle field, zero argument. Returns token or zero for empty |
| 14 stat, 15 chmod, 16 unlink | Path length and bytes. Mode in handle field for chmod, otherwise zero |
| 17 readable bytes | Live connected socket handle, zero argument and payload. Returns the receive queue length |

Xtrans can query buffered input with `ioctl(fd, FIONREAD, &count)` through
`--wrap=ioctl`. The Owner observes the authenticated endpoint without consuming
bytes. A successful count ranges from zero through the existing 16-byte queue
bound. After peer close, buffered bytes remain readable until drained. An
empty drained socket reports zero. Invalid handles and unconnected sockets
return their ordinary descriptor or connection errors. The adapter validates
the complete reply before changing the caller's output. Unsupported ioctl
operations are refused.

## Stock launch selection

For the separate [stock Owner](../../../docs/NATIVE-DESKTOP.md#native-stock-launch-development-profile),
compile the manager adapter consistently with `AEFD_DESKTOP_STOCK` in
addition to the desktop flags. It accepts only the absolute module path
`/usr/local/libexec/fvwm3/1.1.6/FvwmDesktop` and sends the compact name
`FvwmDesktop`. The argument shape and error handling stay the same.
The default build still accepts only FvwmMFL. Run
`python3 -B tests/check_desktop_traffic.py` from the system root for both
adapter checks and the original session replay.
