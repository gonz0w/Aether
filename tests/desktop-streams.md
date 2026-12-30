# Desktop session stream coverage map

[Aether #415](https://github.com/gonz0w/Aether/issues/415) owns the shared
stream evidence for [#247](https://github.com/gonz0w/Aether/issues/247) and
the installed session in [#246](https://github.com/gonz0w/Aether/issues/246).
This map describes the selected visible-session interfaces and their evidence
limits. It does not change a service contract or qualify native execution.

## Consumers and operations

| Consumer | Existing operations and authority | Remaining native evidence |
| --- | --- | --- |
| X.Org, FVWM and XCB terminals | The X server owns the `/tmp/X0` listener. The manager and two admitted terminals connect as separate roles. The installed adapter maps exactly `/tmp/.X11-unix/X0` to `/tmp/X0` for the supported path operations. It exposes socket, bind, listen, accept, connect, scalar and vector I/O, poll, ppoll, FIONREAD and close. The [terminal](../userland/experiments/x11/xcb-terminal.c) connects a nonblocking stream and hands its descriptor to XCB. Socket references close on final release or retirement. | Exercise foreign or stale authorization, a short or interrupted transfer, server loss, disconnect, reconnect and endpoint, descriptor and buffer cleanup against live native peers. XKB and RandR replies also remain under #247. |
| FvwmCommand and FvwmMFL | The committed module owns the distinct `/tmp/f` listener. The admitted Go client connects, sends read-only admission followed by a correlated files query, receives framed replies and closes. Its installed synchronous reader uses a six-second absolute monotonic deadline, bounded EAGAIN progress and up to 16 bytes per receive. An uncertain transfer leaves cleanup to process retirement. | Exercise actual endpoint backpressure, interrupted transfer, peer loss, reconnect and stale handles. Confirm X11 access cannot open the command channel and command access cannot open X11. |

The [desktop adapter contract](../userland/experiments/filesystem-service/fd-desktop.md)
describes descriptor routing, path validation and cleanup. The installed Go
[target adapter](../userland/experiments/go-runtime/fvwmcommand/target/adapter.go)
and [runtime description](../userland/experiments/go-runtime/README.md#installed-fvwmcommand-for-the-visible-session)
describe the bounded client. The [manager development notes](../userland/experiments/x11/MANAGER.md)
also distinguish the earlier private transport from the installed adapter.
The [XCB builder](../userland/experiments/x11/build.py) sets `HAVE_SENDMSG`
to zero and independently checks core imports for `recv`, `writev`, `poll`,
`fcntl`, `close` and `shutdown`. It rejects `sendmsg` and `recvmsg` there.
Other linked functions can retain those symbols. Neither the symbols nor
a DRI3 setting prove that descriptor passing occurred. The X11 adapter
uses nonblocking descriptors and supports close-on-exec. Unlink removes
the name. Rebinding creates a new inode, independent of accepted peers.

The [Go reader](../userland/experiments/go-runtime/fvwmcommand/target/adapter.go)
has no asynchronous reader to cancel or join. It checks time before refills
and at completion. The send loop has its own bounded attempt count. Neither
the deadline nor the poll interval can preempt a blocked service call.
The manager has explicit access to both paths. Terminal access to X11 does
not imply access to the module.

## Shared owners and bounds

- [#34](https://github.com/gonz0w/Aether/issues/34) owns shared file
  ownership beyond bounded profiles. The selected adapter tracks references
  and close-on-exec across supported copy and replacement. Last close or
  retirement releases an endpoint. This does not close the wider ownership work.
- [#35](https://github.com/gonz0w/Aether/issues/35) owns service I/O
  completion and typed device control. The client validates replies and
  refuses malformed or uncertain completion. Native interruption and peer-loss
  outcomes need direct evidence.
- [#36](https://github.com/gonz0w/Aether/issues/36) owns readiness and
  wait-many consumers. The adapter polls authenticated handles without
  consuming data, accepts at most 32 entries and uses monotonic time with short
  sleeps for positive waits. `ppoll` supports a null signal mask. This is not
  a kernel event subscription or signal-mask replacement.
- [#37](https://github.com/gonz0w/Aether/issues/37) owns local sockets and
  authorized descriptor passing. The visible [socket implementation](../sys-init/prototypes/native-filesystem-session/desktop_socket.rs)
  has ten endpoint slots and six roles, including both terminals. X11 receive
  queues hold 32 bytes and other streams hold 16 bytes. Transfers carry at
  most 16 bytes per request. A listener queues at most two pending peers,
  subject to available endpoints. Full queues return EAGAIN. Readers drain
  queued data before EOF, while writes to a disconnected peer return EPIPE.

The [visible owner](../sys-init/prototypes/native-filesystem-session/visible_owner.rs)
checks service role and generation before dispatch. A socket name, display
number or caller-supplied identity alone is not authority. The visible socket
has separate X11 and command roles and does not expose a general socket
namespace or descriptor passing. The six-endpoint, 16-byte description in the
older adapter contract applies to its smaller profile, not the visible limits
above.

## Existing evidence and open acceptance

The [#448 host checks](https://github.com/gonz0w/Aether/issues/415#issuecomment-7957750454)
covered selected client and owner operations, partial writes, backpressure,
reconnect, stale identities, role separation and cleanup using host-provided
observations. The [installed pair](https://github.com/gonz0w/Aether/issues/464#issuecomment-8099969333)
exercised separate X11 and command streams and normal cleanup. The [#557
command fault pair](https://github.com/gonz0w/Aether/issues/416#issuecomment-8123430462)
covered short transfers, EOF and a six-second timeout with a scripted peer,
followed by a successful real module exchange. That scripted fault peer does
not establish live shared-transport failure behavior.

The diagnostic in this batch exercises selected host paths. It does not by
itself establish native wait behavior, real X server loss, cross-session
denial or cleanup. Keep #415 and #247 open until the missing native cases and
their review complete under an approved shared checkpoint.

## Run the separate host diagnostic

From the repository root with Clang and Rust 1.98.0 installed, run

```sh
python3 -B -m unittest discover -s tests -p test_visible_streams.py -v
```

The [driver](desktop_streams.rs) links the visible Rust socket implementation
to the [C adapter fixture](desktop_streams.c). It supplies startup and roles,
passes the adapter's frames directly to the socket and substitutes a monotonic
clock and interrupted sleep. Other peers send wire requests. It checks a
blocked writer, a three-byte partial write on resumption, independent command
progress, both reconnects, server retirement with a pending client, rejection
of stale handles and a fresh session. The 2 ms simulated poll is a fixture
input. It does not change the installed command deadline.

The test bypasses the outer process dispatcher and launches no X server,
terminal or Go process. At the next approved native checkpoint retain actual
role and generation checks, live pressure and loss, XKB and RandR 1.5+
replies, the authorized reconnect and final resource counts. Check both
service boundaries independently. No standalone guest is part of this tool.
