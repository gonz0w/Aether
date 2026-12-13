# Rust loopback, isolated IPv4, UDP and TCP

This isolated experiment evaluates [smoltcp 0.14.0](https://docs.rs/smoltcp/0.14.0/smoltcp/)
for [Aether networking](../../../docs/NETWORKING.md). It compiles a
`no_std` library for `x86_64-unknown-none`. The checks run the same adapter
on the build host with in-memory packets. They use no host sockets or NIC.
The [native TCP loopback experiment](../../../docs/NATIVE-LOOPBACK.md) links the
client and service into separate executables for a single-use QEMU image.
The separate [static IPv4 experiment](../../../docs/NATIVE-IPV4.md) uses
smoltcp wire types to exchange ARP and ICMP echo with a private QEMU peer.
The [UDP image](../../../docs/NATIVE-UDP.md) adds an isolated native client
with one permitted bind and destination. The [TCP image](../../../docs/NATIVE-TCP.md)
uses an outbound grant and a real listener on the private peer.
The [combined demo](../../../docs/NATIVE-NETWORK-DEMO.md) gives one
client both grants. Ordinary boot stays offline.

## Run the experiment

Use Rust and Cargo 1.98.0 with the bare target installed. From the repository
root, enter the following commands in one shell. The fetch step needs
crates.io access on first use. Keep the dependency cache separate from
generated build files. Use the default upstream configuration with no
`SMOLTCP_*` overrides.

```sh
cd userland/experiments/network
export CARGO_HOME="$PWD/../../../.deps/net-cargo"
export CARGO_TARGET_DIR="$PWD/../../build/net199"
cargo +1.98.0 fetch --locked
cargo +1.98.0 build --frozen --release --target x86_64-unknown-none
cargo +1.98.0 test --frozen --lib
```

The build produces a Rust library under the target directory. The first three
checks exercise a full packet queue with a simultaneous reply, UDP delivery
under backpressure followed by close and rebind, and a real TCP handshake,
binary payload and orderly shutdown. The TCP check advances synthetic time
in 160 steps of 100 ms. It requires observing TIME-WAIT and then CLOSED.
A false `is_open()` alone does not establish complete teardown.

The fourth check runs both halves of the native TCP dialogue with host
channels and synthetic ticks. It covers partial sends, exact binary echo,
read readiness, timeout, cancellation, exhaustion, full close, generation
reuse and revocation. Native caller authentication requires the guest.

The checks stop on a mismatch. Inspect the failing assertion before changing
a bound or the lock file. Remove the owned target directory after recording
results. The dependency cache is reusable.

## Check the isolated link

Use the same working directory and Cargo cache as above. Run

```sh
export CARGO_TARGET_DIR="$PWD/../../build/net202/cargo"
cargo +1.98.0 test --frozen --features ipv4-link --lib ipv4
```

The [protocol checks](src/ipv4/tests.rs) exercise one expiring neighbor,
failed resolution, invalid lengths, spoofing, replay, egress checks and
echoing an arbitrary challenge. Each step processes at most one frame and
returns at most one frame. The native caller waits for TX completion before
advancing. The [guest procedure](../../../docs/NATIVE-IPV4.md) checks the
actual queue limits, endpoint rights and independent peer. Remove the
owned target directory after recording results.

## Check scoped UDP

From the same directory with the same Cargo cache, run

```sh
export CARGO_TARGET_DIR="$PWD/../../build/net203/cargo"
cargo +1.98.0 test --frozen --features udp-link --lib udp
```

The [UDP checks](src/udp/tests.rs) cover atomic endpoint checks, malformed
packets, an empty datagram, short receives, one queued datagram per direction,
cancellation, expiry and socket reuse. The [service](src/udp.rs) uses the
`ipv4-link` wire types and a fixed record per datagram. The
[QEMU procedure](../../../docs/NATIVE-UDP.md) checks grants and delivery
against an independent peer. Keep the dependency cache and remove the
owned target directory after collecting results.

## Check scoped TCP

From the same directory with the same Cargo cache, run

```sh
export CARGO_TARGET_DIR="$PWD/../../build/net204/cargo"
cargo +1.98.0 test --frozen --features tcp-link --lib tcp::tests
cargo +1.98.0 test --frozen --features tcp-link --example tcp_peer
```

The [service checks](src/tcp/tests.rs) cover a lost SYN, timeout, reset,
malformed packets, endpoint denial and output pressure. The
[listener test](examples/tcp_peer.rs) drives the [service](src/tcp.rs)
over copied frames and advances its clock through retransmission and
TIME-WAIT. The feature uses the same pinned packet types as `ipv4-link`.
The [native run](../../../docs/NATIVE-TCP.md) also checks the actual
client, grants, queues, driver shutdown and process cleanup. Remove
the owned target directory after recording the results.

## Check the combined client

Use the frozen cache above from this directory. Choose a fresh target
directory for the demo.

```sh
export CARGO_TARGET_DIR="$PWD/../../build/net205/cargo"
cargo +1.98.0 test --frozen --features demo-link --lib tcp::
cargo +1.98.0 test --frozen --features demo-link --example tcp_peer
```

The `demo-link` feature combines `udp-link` and `tcp-link`. Check tagged
requests, UDP lifetime and padding, then run both protocols against the
[private listener](examples/tcp_peer.rs) with copied frames. The
[guest run](../../../docs/NATIVE-NETWORK-DEMO.md) additionally verifies
channel grants and driver cleanup on service loss.

## Check the firewall evaluator

Use the frozen cache above from this directory. The `firewall` feature
builds the [evaluator](src/firewall.rs) and [flow owner](src/firewall/state.rs) independently of
the demo. It adds no guest code path or dependencies.

```sh
export CARGO_TARGET_DIR="$PWD/../../build/firewall216/cargo"
cargo +1.98.0 test --frozen --features firewall --lib firewall::
cargo +1.98.0 clippy --frozen --features firewall --lib --tests --no-deps -- -D warnings
cargo +1.98.0 build --frozen --release --features firewall --target x86_64-unknown-none
```

The [focused checks](src/firewall/tests.rs) cover ordering, default denial,
invalid and unreachable rules, and the endpoint and direction boundaries.
Remove the owned target directory after recording results. The bare target
build produces a library. No packet is filtered by running these commands.

The [firewall contract](../../../docs/FIREWALL.md) fixes one role and link.
`Policy::validate` borrows immutable rules in evaluation order. Each carries
a nonzero ID, action, operation and optional exact local port. Omit the port
for ARP. On transport rules an omitted port matches only the local ports
of that operation. TCP permits 42000 and 42002. UDP permits 42000. Flow
operations require the private peer on port 42001. Supply endpoints in
local/peer order even on replies.

Reject more than 16 input records before scanning. The current nine
operations cover twelve distinct cases across the allowed ports, so at
most twelve records can each reach a new case. Earlier exact rules can
jointly make a later wildcard unreachable. A matched deny returns its ID.
An unmatched or invalid endpoint returns deny without an ID. The service
must still authenticate grants, validate frames and enforce live state.

### Stateful authorization

Use one `state::Owner<W>` for the trusted service and link incarnation.
Supply the actual authenticated grant generations for the two protocols.
Never use client-selected identities. The owner starts at revision zero
with no permission. Keep handles private to the service. A flow needs its
opening, transmit and reply rules. UDP also needs send and both ARP rules.
The owner admits one live TCP flow and one UDP binding. Within an instance
TCP may open twice on distinct ports and UDP may bind only once.

- Supply monotonic ticks on use and call `advance` while idle. The earlier
  of the supplied absolute deadline and the 2500-tick session end applies.
  Backward time or explicit `clock_failed` disables further use. Report
  loss or a detected stall immediately. Equal samples alone are normal.
- Choose a bounded, copyable work item for `W`. Each flow holds one item
  per direction. Check the frame and transport phase before queuing.
  Supply endpoints in local/peer order. The owner only accepts replies
  after successful outbound submission. UDP also requires a solicited
  neighbor. Resolution expires after 300 ticks, the neighbor after 1000.
  Neither an update nor incoming traffic extends a deadline.
- For `solicit` and `transmit`, return true only after synchronous submission
  and false only when nothing was submitted. A failed transmit leaves
  work pending. If settlement is uncertain, stop the path. Treat `receive`
  as the delivery boundary. Never hold returned bytes for later delivery
  without another authorization check.
- Call `replace` between settled handoffs with the expected revision and
  a complete candidate. Rejection preserves unexpired flows. Success
  rechecks both flows, updates matched IDs and keeps only authorized work.
  A rollback needs a fresh revision. Cached IDs confer no rights.
  Use `close` for completed transport cleanup and `revoke` for grant loss.
  Both are independent of queue and revision capacity.

The [state tests](src/firewall/state/tests.rs) use deterministic tick
samples and queued values. They verify selective denial, retry retention,
expiry, invalid updates, exhaustion and stale handles. The adapter still
owns authentication, packet validation, TCP sequencing, driver fencing
and cancellation of transport work outside these slots.

## Check the filtered service

The opt-in `filtered-link` feature combines `demo-link` and `firewall`.
From this directory with the frozen cache above, run

```sh
export CARGO_TARGET_DIR="$PWD/../../build/firewall217/cargo"
cargo +1.98.0 test --frozen --features filtered-link --lib tcp::
cargo +1.98.0 test --frozen --features filtered-link --example tcp_peer
cargo +1.98.0 clippy --frozen --features filtered-link --lib --tests --example tcp_peer --no-deps -- -D warnings
```

The [copied-frame peer](examples/tcp_peer.rs) first checks the fixed
dialogue. A second session removes UDP with a reply and a send pending.
Neither can escape after rollback. The same TCP stream recovers a lost
segment, echoes the challenge and clears TIME-WAIT. Blocking the second
stream before its queued reset leaves the wire silent. A third session
checks the [live peer](../../../docs/NATIVE-FIREWALL.md#what-the-exchange-proves)
with an unacknowledged segment on the original stream. The
[service checks](src/tcp/tests.rs) also block TCP with unread data and a
retry outstanding, then verify exact UDP delivery despite unsolicited,
fragmented and wrong-channel input.

To compile the protocol worker alone, run from the repository root

```sh
export CARGO_HOME="$PWD/.deps/net-cargo"
export CARGO_TARGET_DIR="$PWD/userland/build/firewall217/cargo"
libs="$CARGO_TARGET_DIR/x86_64-unknown-none/release"
RUSTFLAGS="-Cembed-bitcode=yes -Crelocation-model=static" \
  cargo +1.98.0 build --frozen --release --target x86_64-unknown-none \
    --features filtered-link --manifest-path userland/experiments/network/Cargo.toml &&
rustc +1.98.0 --edition=2024 --target x86_64-unknown-none \
  -Cpanic=abort -Crelocation-model=static -Copt-level=s -Clto=fat \
  -Ccodegen-units=1 -Cstrip=symbols -Clink-arg=-Tuser/native-network/worker.ld \
  --cfg socket_link --cfg network_demo --cfg virtio_net --cfg ipv4_link \
  --cfg tcp_link --cfg filtered_link --extern "aether_network=$libs/libaether_network.rlib" \
  -L "dependency=$libs/deps" user/native-network/worker.rs -o "$libs/filtered.elf"
```

Remove the owned `userland/build/firewall217` directory after recording
results. This links one worker under the existing linker limits. Guest
admission, actual channel checks and QEMU operation remain unverified.

### Service boundary

The [native adapter](../../../user/native-network/tcp.rs) reads both halves
of each request from the one dedicated kernel channel. Its binding pairs
the private launch seed and driver reader with that client reader. The
reader identifies both grants within this single launch. Never export the
seed or accept an identity from request bytes. Channel loss terminates
the service. The fixed worker installs nine explicit pilot permissions
once. The separate [control profile](../../../docs/NATIVE-FIREWALL.md)
starts denied and exposes only a channel-local revision number.

The [filter](src/tcp/filter.rs) admits a complete flow before TCP connect
or publication of a staged UDP bind. The UDP binding still starts during
the first established stream. Once bound it survives a TCP hard block.
Each frame must pass the fixed parser and the current flow decision.
Only a solicited ARP reply can install the neighbor. A submitted datagram
opens the UDP reply window. TCP sequence and window checks stay in smoltcp.
The owner uses unit tokens for immediate frame handoff. Bytes stay in
the existing transport buffers, with authorization checked again before
a client request can consume them.

Driver submission waits for completion. Client replies finish before the
next turn. A replacement can run only after these callbacks return.
Already submitted bytes cannot be recalled. On denial the service drops
both UDP queues or stops polling the retired TCP socket, including pending
ACK, FIN, retry and reset work. Only a fresh connect on the other port can
reuse TCP storage, which smoltcp resets before use. A failed handoff ends
the service. No socket opcode installs policy.

## Check control and counters

Use the frozen cache above from this directory. Run

```sh
export CARGO_TARGET_DIR="$PWD/../../build/firewall218/cargo"
cargo +1.98.0 test --frozen --features filtered-link --lib -- tcp:: firewall::state::
cargo +1.98.0 test --frozen --features filtered-link --example tcp_peer
cargo +1.98.0 clippy --frozen --features filtered-link --lib --tests --example tcp_peer --no-deps -- -D warnings
```

The [service test](src/tcp/control_tests.rs) drives the channel adapter,
socket requests and copied frames together. It checks all nine effective
rule totals and reason counts, including a lost acknowledgement, a stale
update and administrator loss. The [record tests](src/tcp/control.rs)
cover malformed candidates, interrupted input, saturation and revision
isolation. The [restart checks](src/tcp/restart_tests.rs) cover fresh
bindings, stale sockets, default denial, clock failure and the second
TCP port. For the [restart image](../../../docs/NATIVE-FIREWALL.md#restart-in-one-boot),
use `firewall220` in place of `firewall218` in the target directory.
The [native build](../../../docs/NATIVE-FIREWALL.md#build-and-check)
checks the kernel grant matrix and loader fit separately. Remove the
owned target directory after recording results.

## Why this adapter

The provider's stock loopback requires allocation. Aether uses two fixed
1500-byte frames and permits one queued packet. A receive token borrows
one frame while its reply token has exclusive access to the other. Queue
pressure withholds a transmit token until the pending frame is consumed.
A service step calls maintenance, polls at most one ingress packet and
performs one bounded egress pass over caller-supplied socket storage.
It never loops until the queue is empty. An immediate reply can take the
available transmit slot. This model makes no fairness or throughput claim.

For the locked release build on the bare target, Rust `size_of` reports
3208 bytes for `Loopback` including both frames, 416 per socket slot,
16 for `SocketSet` and 24 per UDP metadata entry. The UDP check supplies
one socket, two metadata entries and two 32-byte buffers. TCP uses two
sockets and four 256-byte buffers. These are object sizes, excluding code,
call stacks and temporaries. The native build separately checks mapped pages.

## Provider decision

The native loopback service uses smoltcp. Its IP device interface
allows bounded processing and borrowed storage without writing a TCP stack.
The experiment's owner supplies all socket storage, timestamps and the seed.
Only tests use a fixed seed and clock. Native use requires a monotonic time
source and a fresh authorized seed, with startup refusal if unavailable.
An untrusted caller must never supply a provider handle directly. Check
capacity before adding a socket because inserting into a full fixed
`SocketSet` can panic. The experiment only inserts statically known sockets.

Before adopting this stack for a device, check native readiness and
cancellation, resource limits, entropy quality, timer behavior under load,
interoperability with an independent peer, congestion control, and driver
cleanup. The loopback configuration omits Ethernet, IPv6, fragmentation and
optional TCP congestion algorithms. It cannot establish readiness for external traffic.

## Dependency and license record

[Cargo.toml](Cargo.toml) disables smoltcp defaults and selects only
`medium-ip`, `proto-ipv4`, `socket-udp` and `socket-tcp`. Cargo enables
the common `socket` feature. The opt-in `ipv4-link` feature also enables
`smoltcp/medium-ethernet` for its packet types. [Cargo.lock](Cargo.lock) pins the crates.io
versions and SHA-256 checksums. The eight unmodified upstream crates retain
their terms.

| Crates | Declared license choices |
| --- | --- |
| smoltcp, managed | 0BSD |
| bitflags, cfg-if, hash32, heapless, stable_deref_trait | MIT or Apache-2.0 |
| byteorder | Unlicense or MIT |

The smoltcp build script generates configuration. The heapless script checks
target properties and may invoke rustc to probe compiler support. The host
build trusts those scripts and the pinned toolchain. The adapter forbids
unsafe Rust in first-party code. This says nothing about unsafe code in
dependencies. No third-party source or binaries are distributed here.
Preserve [required notices](../../../docs/LICENSING.md) before distributing
a linked artifact. Review features, scripts, licenses and resource costs on
any pin change. Removing this standalone crate and its documentation links
leaves the OS build unchanged.
