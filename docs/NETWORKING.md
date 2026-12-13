# Networking and firewall design

The maintainer selected this direction on 2026-12-13. Aether boots offline.
A separate [native loopback image](NATIVE-LOOPBACK.md) runs two isolated
Rust programs in QEMU. A connect-only client exchanges TCP data with a
service on 127.0.0.1. The [host checks](../userland/experiments/network/README.md)
also exercise UDP. A separate [VirtIO image](NATIVE-VIRTIO-NET.md) exchanges
Ethernet frames with a private QEMU peer and verifies DMA cleanup.
The [static IPv4 image](NATIVE-IPV4.md) runs a separate protocol worker
and exchanges ARP and ICMP echo in both directions. The
[UDP image](NATIVE-UDP.md) lets a separate native client exchange 0–18 byte
datagrams with a fixed peer. The [TCP image](NATIVE-TCP.md) grants outbound
connect only. Its client exchanges binary data, recovers a dropped segment,
closes one connection gracefully and revokes a second one.

The [combined demo](NATIVE-NETWORK-DEMO.md) runs both protocols in one
image. A single native client exchanges UDP datagrams during an established
TCP connection with one private QEMU peer. The Zsh development image
stays offline. No image enables external networking or a configurable
firewall. [Networking](https://github.com/gonz0w/Aether/issues/190),
[firewall design](https://github.com/gonz0w/Aether/issues/191) and
[firewall delivery](https://github.com/gonz0w/Aether/issues/192) own the
scope, dependencies and evidence. This direction grants no device access,
kernel ABI, production exposure or resource increase.

## Follow a connection

Suppose a client needs one TCP connection to a particular peer. Give it
permission to connect to that endpoint. It cannot use that grant to listen,
send raw frames, inspect other clients' traffic or change the rules. Package
installation grants no network access.

1. The kernel authenticates the caller's binding. The Rust service checks the
   holder, generation, requested operation, endpoint and remaining capacity.
   A name, descriptor number or caller-supplied identity cannot grant access.
2. The service checks outbound policy before opening a flow. Both the grant
   and policy must allow the operation. The service owns the socket, transport
   state, timers and corresponding firewall state.
3. Before handing a packet to the driver, enforce egress policy. On receipt,
   validate the frame and enforce ingress policy before delivery. Cover
   automatic replies, retransmissions and control traffic too. ARP requires
   explicit link-layer handling. Loopback still checks socket and traffic policy.
4. An authorized client waits on [readiness](READINESS-WAITS.md). A notification
   means it should check the operation again. Local queue acceptance, device
   completion and remote delivery are different facts. Preserve partial progress
   and uncertainty under the [service I/O contract](SERVICE-IO.md).
5. Close, cancellation and revocation stop new use. Retain outstanding buffers
   until their last owner returns them. A client can lose access before TCP
   finishes closing. In particular, a socket in TIME-WAIT still has protocol
   state. Never reuse an old capability generation.

[Local Unix sockets](UNIX-SOCKETS.md) remain a separate IPC mechanism.
Use the native service directly. Add a narrow musl adapter only when a
specific application requires one.

## Ownership and isolation

| Owner | Responsibility |
| --- | --- |
| Per-core Zig kernel | Capabilities, protected memory, IPC, interrupts, scheduling, device access and DMA backing |
| Isolated network driver | Exclusive use of one VirtIO receive/transmit queue pair through bounded copies |
| Rust network service | IPv4, ARP, scoped ICMP, UDP, TCP, socket checks, packet policy and flow state |
| Firewall administrator | Validate a candidate policy and request atomic activation through a separate grant |
| Observer | Read authorized counters and bounded diagnostics without changing policy |
| sys-init | Opt-in startup, readiness, shutdown and recovery ordering |

Start with one protocol owner and run filtering alongside it. That keeps a
policy decision and its flow update together without an extra IPC round trip
for every packet. This service is trusted for the traffic it controls. Raw
device queues stay inaccessible to clients. Keep administration off the
packet path. A separate driver still belongs to the trust boundary for the
queue it controls.

Apply the [device contract](DEVICE-SERVICES.md). Give the driver only its
assigned resources. Check descriptor identity, direction, length and ownership
before use. Stop admissions before teardown. Confirm device quiescence before
reusing DMA memory. If completion is uncertain, retain the backing, close the
affected path and report the failure. A replacement must have fresh grants.
Keep offline boot and local storage independent of network availability.

In the [IPv4 experiment](NATIVE-IPV4.md#packet-policy), a fixed policy
checks incoming frames before updating the neighbor or accepting a reply.
It checks every generated frame before the service passes it to the driver.
This includes ARP and echo replies. Malformed, unsupported and unexpected
input cannot refresh state. The driver and service are trusted for this
private link. The [UDP service](NATIVE-UDP.md#datagram-contract) also checks
the authenticated channel, bind, generation and peer before allowing client
traffic. Its one-slot queues distinguish cancellation, local submission,
device completion and receive overflow.

The [TCP service](NATIVE-TCP.md#authority-and-traffic-policy) checks
the active tuple on ingress and egress, including retransmissions and
resets. The first connection retains its tuple through TIME-WAIT. The
second uses a distinct local port. Revocation stops new client I/O
before sending the reset.

In the combined demo the service checks each request against the client's
fixed grants and applies the same packet checks to each protocol. Loss
of the service stops the device before the kernel wakes the driver and
client through channel closure. The driver remains trusted. The fixed
checks exercise the boundaries for #191 and #192.

## PF-inspired policy

Use a native Rust implementation. Take stateful filtering and readable rules
from [OpenBSD PF](https://man.openbsd.org/OpenBSD-7.8/pf.conf.5). Aether
uses **default deny** and the **first matching terminal rule** for each new
decision. This differs from PF's usual last-match behavior. There is no PF
syntax compatibility commitment. Treat FreeBSD PF and IPFW as distinct
[designs](https://docs.freebsd.org/en/books/handbook/firewalls/).

- Validate the complete candidate before replacing active policy atomically.
  Reject ambiguous or unsupported input. Keep the last accepted policy on
  failure. Without a trustworthy enforcement path, deny traffic.
- Bind each cached decision to the owning grant, generation, flow and policy
  revision. Check that binding before relying on established state. After
  a policy change, reauthorize affected traffic before allowing more of it.
  Revoked grants cannot be rescued by an old allow decision. Data already
  handed to a device may be in flight.
- Bound and expire connection state. Limit work, pending operations and bytes
  per client and overall. Refuse new work on exhaustion. Never bypass checks
  to keep processing. Keep enough counters and rate-limited diagnostics to
  explain denials without disclosing payloads or unrelated activity.
- Reject unsupported protocols and fragments until their validation and
  enforcement are specified. Require policy coverage for every supported
  path before enabling it. NAT, forwarding and programmable filters require
  separate designs.

The [Windows reauthorization model](https://learn.microsoft.com/en-us/windows/win32/fwp/ale-re-authorization)
and [FreeBSD's restricted networking service](https://man.freebsd.org/cgi/man.cgi?query=cap_net&sektion=3)
illustrate two complementary questions. Who may open this socket? Is this
connection still permitted? The firewall comparison must settle the exact
rule format, state limits, update semantics and failure cases before delivery.

## Performance without shared mutable flow tables

Start with fixed buffers, bounded copies and one queue pair. Sleep when idle.
Under load, drain a finite batch, service transmit completions and timers, then
yield. Use [monotonic deadlines](CLOCKS-TIMERS.md) and authorized fresh entropy
on each boot. Test-only time and seeds must never be fallback providers.
[Linux NAPI](https://docs.kernel.org/networking/napi.html) is a useful model
for limiting work per poll.

For scaling, steer independent connections to different queues and cores.
Keep both directions, timers and firewall decisions for one flow at a single
authoritative owner. A packet arriving on another core must reach that owner
through authenticated transport. A hardware hash alone cannot establish
ownership. Share immutable policy and aggregate local counters. Prove that
global quotas, revocation and policy changes still hold across cores before
enabling this layout. Keep flows pinned until a handover protocol can exclude
two live owners and stale state.

[OpenBSD 7.8](https://www.openbsd.org/78.html) and
[Maestro](https://www.usenix.org/conference/nsdi24/presentation/pereira)
show why per-connection locality matters. [Machnet](https://arxiv.org/abs/2502.09281)
motivates starting with basic virtual hardware. The
[LionsOS firewall](https://www.trustworthy.systems/projects/LionsOS/firewall)
shows how isolated components can pass packet references through queues.
Consider zero-copy only after measuring copying costs and proving exclusive
access, revocation and DMA cleanup.

Measure useful bytes and packets per second, median and tail latency, CPU
time, drops, queue occupancy and memory per connection on matched workloads.
Include small packets, bulk transfer and overload with enforcement enabled.
Record the machine, queue count, traffic and policy. No throughput or security
comparison with a production OS follows from an in-memory or QEMU run.
