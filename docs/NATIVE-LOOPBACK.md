# Native TCP loopback

This opt-in image runs a Rust client and a Rust echo service in separate
Aether address spaces on one CPU. The client sends binary data to
`127.0.0.1:1234` and checks every byte it receives. Only the service owns
the [TCP stack](../userland/experiments/network/README.md), including the
client side of each connection. The application uses two copied channels.
The socket data crosses TCP in memory. No host socket, NIC or disk is involved.

## Run one reviewed image

Use the [boot tools](../README.md) and the Rust dependency cache from the
[experiment instructions](../userland/experiments/network/README.md).
From the repository root, with no `SMOLTCP_*` overrides, run

```sh
python3 -B scripts/native_loopback.py prepare
```

This builds the two workers, links the supervisor, checks the envelope and
both ELF layouts with the kernel loader, and builds a separate ISO with
`-Dsmp=false -Dnative-loopback=true`. Review the exact sources, loader
counts, image hashes and [execution limits](../PROJECT.md#native-loopback-decision-2026-12-13).
With execution authority, substitute the reviewed ISO digest for SHA256 in

```sh
python3 -B scripts/native_loopback.py boot SHA256
```

The runner checks the digest, consumes the attempt before starting QEMU
and uses the existing 30-second native watchdog with `-nic none`. Require
a zero command exit. The serial log must show normal service and client
exits 17 and 29 in either order, followed by replacement exit 33,
`NATIVE supervisor result=100 reclaimed=3` and `AETHER NATIVE INIT PASS`.
The last marker alone cannot establish the exchange.

Inspect `userland/build/net200/image/native-serial.log` on failure. Preserve
compact hashes, results and any short failure excerpt. Once the VM is known
stopped, remove the owned `userland/build/net200` directory. Never redistribute
or reboot this image. A new attempt needs a corrected, freshly seeded and
reviewed build.

## Authority and startup

The trusted [fixture supervisor](../user/native-network/supervisor.rs) uses
[init ABI 6](NATIVE-INIT.md) and [paired transfer](NATIVE-FILES.md). The
kernel authenticates each caller against the actual channel end. A selector
copied to another domain grants nothing. Each launch requires the matching
image, slot, generation and channel directions.

| Worker | Admission and rights |
| --- | --- |
| Service | Image 0 in slot 0 once. Owns the request reader, reply writer, clock read and private listener. |
| Client | Image 1 in slot 1. Holds the opposite ends and can connect only to the fixed service. |
| Replacement | Image 1 in slot 1 after both reclaims. No endpoints or clock. Checks denial of the old selectors. |

The [entry adapter](../user/native-network/worker.rs) validates the fixed
startup addresses and reads only its own auxiliary vector. Preparation draws
32 bytes from the host OS for one boot. The service uses eight bytes from its
private 16-byte `AT_RANDOM` slice. Reusing the service slot could disclose the
seed to a replacement, so the kernel refuses it. The client has a separate
slice and does not use it. This trusts the builder and boot chain.

Only the live service can use its request reader with `int 0x81` operation
`0x25000` and zero unused arguments. That operation returns monotonic
delivered PIT ticks. It grants no task observation or control. The service
uses 10 ms per tick and refuses backward time or 2,500 ticks of runtime.
Delayed interrupts can slow this clock. The kernel limit remains 3,000 ticks.
Worker readiness signals entry into the request loop. TCP readiness is
tracked separately.

## Socket operations

The [client](../userland/experiments/network/src/client.rs) submits one
16-byte request at a time to the [service](../userland/experiments/network/src/service.rs).
All integers are little-endian. A request contains an opcode and a length
(one byte each), two zero bytes, a 32-bit handle and eight payload bytes.
A reply contains a signed 32-bit result, a 32-bit handle and eight data bytes.
Unused request fields and padding must be zero. Reject malformed requests
with EINVAL. Reject unknown operations on a live socket with ENOSYS.

| Opcode | Permission, action and completion |
| --- | --- |
| 1 OPEN | Channel holder only, zero handle. Allocate the client slot and return its generation handle. The service starts its own listener. |
| 2 CONNECT | Live socket only. Initiate TCP from port 5678 to the fixed listener. Success admits the handshake. |
| 3 SEND, 4 RECV | Request 0–8 bytes. Return actual local progress. Retry EAGAIN after checking readiness. Send only the unaccepted suffix. |
| 5 LISTEN | Deny with EACCES. The client never receives bind or listen authority. |
| 6 WAIT | Register one read wait against a live generation. The payload is a relative u64 limit of 1–100 ticks. Return a new ticket. |
| 7 STATUS, 8 CANCEL, 9 ACK | Use the exact ticket. Report pending (0), readable (1), timeout (2) or canceled (3). ACK consumes a terminal result. |
| 10 CLOSE | Retire the handle immediately. Gracefully close an established stream. Abort an incomplete connection. |
| 11 REVOKE | Surrender the caller's current socket, cancel its pending wait and abort both local TCP ends. No right to control other clients. |
| 12 SHUTDOWN | Finish this private session only after both sockets, all waits and the packet queue are clear. |

The authenticated pair identifies one grantee. Guessed, stale or foreign
handles return EBADF. Readiness is a hint. The client must perform the
receive and check the actual count. The service samples deadline and
readability before handling cancellation. Expiry wins a simultaneous ready
event. A completed wait survives subsequent cancellation until ACK.
This fixture polls and yields on empty channels. It implements no general
wait set, listener delegation or supervisor-driven revocation.

## Limits and cleanup

The kernel copies each frame through a 32-byte FIFO per direction. The
workers keep partial frames private, yield when blocked and fail on truncated
EOF or channel loss. Never replay an operation after an uncertain reply.
The service owns two TCP sockets, four four-byte stream buffers, two packet
frames and one queued packet. Each generation accepts at most 32 send bytes.
A second live OPEN returns EMFILE. OPEN during cleanup returns EBUSY.
Two generations exhaust the socket budget. At most 16 wait tickets can
be issued during the session.

The first connection echoes 32 binary bytes. Four-byte buffers force partial
progress. The client checks the send limit, closes and tries the old handle.
The service observes TIME-WAIT and waits for CLOSED, cleared endpoint tuples
and an empty link before reuse. The new connection echoes another byte.
The client then revokes it during a pending read wait, verifies cancellation
and checks rejection of later operations. Both workers close their channel
ends. The supervisor collects the normal terminal records and reclaims
the workers before the ungranted replacement runs.

The experimental launcher and the service are trusted to enforce this
fixed topology. The kernel authenticates channel ownership and isolates
memory. Unsafe entry and trap code borrows live buffers for synchronous
copies only. The protocol library forbids unsafe code. The existing 128-page
worker budget includes 16 stack pages. Admission measures mapped pages.
Peak stack usage remains unmeasured.

The ordinary development image still boots offline. The experiment adds
no POSIX socket API, sys-init startup policy, firewall or external peer.
See the [networking design](NETWORKING.md) for those boundaries.
