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
stays offline. The [firewall build](NATIVE-FIREWALL.md) adds separate
local administration and observation grants. It revokes UDP while
TCP stays connected, then blocks that stream with data outstanding.
The [restart image](NATIVE-FIREWALL.md#restart-in-one-boot) replaces the
five workers after enforcement loss. It starts denied and requires fresh
policy before a new TCP connection can reach the same private peer.
No image enables external networking. [Networking](https://github.com/gonz0w/Aether/issues/190),
[firewall design](https://github.com/gonz0w/Aether/issues/191) and
[firewall delivery](https://github.com/gonz0w/Aether/issues/192) own the
scope, dependencies and evidence. This direction grants no device access,
kernel ABI, production exposure or resource increase.

## Installed desktop check

The [personal VM](PERSONAL-VM.md#optional-private-network-check) can
select a seventh private package. Use the pinned offline desktop bundle,
the frozen Cargo cache and Rust 1.98.0. From the repository root run

```sh
work="$PWD/userland/build/network583"
python3 -B scripts/build_desktop_network.py --work "$work"
CARGO_TARGET_DIR="$work/cargo" cargo +1.98.0 build --frozen --release \
  --manifest-path userland/experiments/network/Cargo.toml --features demo-link --example tcp_peer
python3 -B scripts/stage_desktop_network.py "$base" "$work/roles" "$work/visible-pkg" \
  --sha256 "$driver_pin" "$protocol_pin" "$client_pin"
zig test kernel/native_desktop_network_tests.zig
python3 -B tests/test_personal_vm.py
```

Review the three ELF hashes in receipt.json before staging. The base
contains manifest.json, payloads.json and visible-bundle. Stage into an
absent path. Use the resulting manifest and payload pins for the installed
seed and every visible-root consumer. Add `--desktop-network` to the
interactive development-cc builds of r1_openzfs_engine.py,
build-r1-zsh-owner.py and measure-desktop-owner.py and the installed
check-desktop-program.py controls. Keep the 8 MiB seed cap and 512 MiB VM.
The private inputs and bounded preparation procedure in the personal VM
guide still apply.

For personal Slate, start from the [personal manager](NATIVE-DESKTOP.md)
bundle and its matching manifest and receipt. Place the reviewed
[interactive display](NATIVE-DESKTOP.md#interactive-development-profile-452)
built with `--cfg native_interactive` at `$base/interactive-display`
(SHA-256 `fb5431c57c0ccc13917151b9096ebea09ee994bcdf21808e689995235e7e0e7d`).
The stager verifies the original bundle before substituting this seat in
the combined receipt. The offline seat lacks the Ctrl+] recovery call.

For the R1 bundle use `installed-visible-personal-r1.json` as
`$base/payloads.json` with the matching manager, FvwmMFL and notices.
Expect combined manifest `7aa11cf9c8659e47ceb08b8373ba5217d2ac96da0aaa8b4c05cd694599cfcdea`
and payload receipt `595d2fd5fe023cefbbe9f379112c59cdd4c01695e86e8496db985d05aec95cb4`.
The earlier bundle produces a different receipt. Never mix their files.

Add `--network-slate` to stage_desktop_network.py and build-r1-zsh-owner.py. Keep `--desktop-network`
on all four builds and controls above. The engine and graphical builders
require both combined pins from scripts/desktop_selection.py. A partial
match fails before admission. This selection installs 134 files including
FvwmCommand. FvwmDesktop and fvwm-desktop-worker belong to the separate
stock panel work in #411.

Only the cold opt-in kernel selects `-Dnative-desktop-network=true`.
One inherited socket pair links legacy VirtIO to the reviewed peer.
No host port is opened. The graphical supervisor creates channels 12–15
for slots 9–11. Only the driver can access the device. The protocol service
gets both channel pairs and its clock. The check client gets the socket
protocol only. Normal first-session handback requires exits 45, 42 and
41 respectively, all workers reclaimed and DMA stopped. Interrupted
startup uses the serial recovery path and still requires quiescence.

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

The [firewall design](FIREWALL.md) records the accepted policy and
the limits of current enforcement. The filtered Rust service requires
both a live socket grant and an allowing rule. Use first terminal match,
default deny in both directions and atomic updates that reauthorize
existing connections. The combined demo still uses fixed checks.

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
