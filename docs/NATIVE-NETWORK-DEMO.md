# One native client using UDP and TCP in QEMU

The [#205 experiment](https://github.com/gonz0w/Aether/issues/205) starts a
[native Rust client](../user/native-network/tcp.rs), a protocol service
and a VirtIO driver in three address spaces. The client exchanges
[UDP datagrams](../user/native-network/demo.rs) while a TCP connection is
established, then exercises stream I/O, close and revocation. The only
peer is a host process on an unnamed socket pair. No host network port,
bridge, external traffic or data disk is involved.

For **offline Zsh and storage**, use the [development image](../sys-init/docs/DEVELOPMENT-IMAGE.md).
It boots without a NIC. Package installation cannot select a network
profile or delegate a socket. The build rejects combining the development
filesystem session with the network demo.

## Run the demo

Use the [boot tools](../README.md) and the
[frozen dependencies and focused checks](../userland/experiments/network/README.md#check-the-combined-client).
From the repository root with no `SMOLTCP_*` overrides, run

```sh
python3 -B scripts/native_tcp.py demo prepare
```

This selects `-Dsmp=false -Dnative-network-demo=true`, checks worker
admission and builds the [peer](../userland/experiments/network/examples/tcp_peer.rs).
Review the sources, measurements, digests and
[execution limits](../PROJECT.md#combined-network-demonstration-2026-12-13).
With execution authority, supply the printed ISO and peer SHA-256 values.

```sh
python3 -B scripts/native_tcp.py demo boot ISO_SHA256 PEER_SHA256
```

The [runner](../scripts/native_tcp.py) checks both digests and consumes
one attempt with a 30-second guest deadline. Require the UDP and TCP peer
passes, the five terminal records below, the supervisor's five reclaims,
`AETHER NATIVE PROGRAM PASS` and a successful runner exit after both
processes stop. Inspect `peer.log`, `native-serial.log`, `qemu.json` and
`qemu.log` under `userland/build/net205/image`. Keep compact hashes,
measurements and short failure excerpts. Diagnose, correct and obtain
fresh review after failure. Remove owned outputs after verified stop.

## Grants and packet checks

The [service](../userland/experiments/network/src/tcp.rs) owns both
protocols. One client request and reply pair and one driver pair carry
copied records. Only the driver has device access. The kernel owns 32 KiB
of DMA memory. The client cannot listen, send raw frames, choose another
peer, administer policy or read device or timer state.

Each synchronous 32-byte request uses byte 3 to select
[TCP](NATIVE-TCP.md#client-contract) (0) or
[UDP](NATIVE-UDP.md#datagram-contract) (1). All other tags fail.
The tag selects a protocol within the authenticated grant. Replies use
the existing layout for the one outstanding request. UDP is limited to
the first established TCP generation. A live UDP binding prevents TCP
close. UDP close retires that binding permanently. UDP cannot stop the
combined service.

Both protocols use guest `192.0.2.1:42000` and peer `192.0.2.2:42001`.
The service dispatches ARP and UDP separately from TCP before stack
ingress. It enforces the existing 60-byte ARP and UDP contract with
zero extension to 128 bytes. The TCP path checks the active tuple and
packet before ingress and every transmission, including control packets
and retries. UDP checks the binding, peer, neighbor and datagram before
submission. TCP maintenance continues on UDP turns. The driver and
service are trusted. These fixed checks provide no programmable firewall,
general sockets, service restart or protection against a malicious driver.

## Evidence to compare

1. Require denial of TCP listen, a wrong destination and a wrong UDP bind.
   The peer must see the first handshake complete before ARP. The client
   sends `00 75 64 70 ff`, returns a fresh 18-byte challenge exactly,
   receives `fe 00 7f` and rejects stale operations after close.
2. Run the [TCP exchange](NATIVE-TCP.md#run-the-exchange) including loss
   of the first eight bytes, ordered echo of a separate random challenge,
   FIN and TIME-WAIT. Revoke a second connection from port 42002 and
   require an established reset.
3. After the final reply the service exits deliberately without the
   driver's shutdown handshake. An RX descriptor is still posted and TX
   is idle. The kernel stops the device before closing channels. Reuse
   requires confirmed reset, disabled bus mastering, disabled queues and
   cleared DMA. Uncertain backing stays retained.
4. Require an ungranted probe (33), then service exit (42), then driver
   (45) and client (41) in either order, finally a fresh ungranted probe
   (43). The driver checks EOF and refusal of all six device operations.
   The client checks EOF and a broken pipe. The kernel gates the last
   probe on cleanup and the outstanding RX ownership record.

The [reviewed run](https://github.com/gonz0w/Aether/issues/205#issuecomment-7679133806)
on QEMU 11.1.1 used 18, 27 and 19 pages of 128 each for driver,
service and client respectively. The peer saw 15 guest TCP frames
including one retransmission. Guest stream queue peaks were eight
bytes sent and 24 received. Peer receive occupancy peaked at eight bytes.

| Measurement | Result |
| --- | ---: |
| Guest UDP payload sent / received | 23 / 21 bytes |
| Guest TCP payload sent / received, excluding retries | 48 / 24 bytes |
| Handshake | 3,057 µs |
| SYN to full TCP echo | 1,017,751 µs |

The guest and peer use separate instances of smoltcp 0.14.0. The peer
measures wall time from first SYN. The echo interval includes UDP,
backpressure and deliberate loss. These are single-run observations,
with no throughput or cross-provider interoperability claim.
