# Capability-controlled TCP in QEMU

The [#204 image](https://github.com/gonz0w/Aether/issues/204) runs a native
client, TCP service and VirtIO driver in separate address spaces. A real
listener runs in a second process on the host. Both ends use separate
instances of the pinned smoltcp stack. They exchange Ethernet frames on
an unnamed Unix socket pair. No host IP socket, bridge, data disk or
external network is involved. Ordinary boot stays offline.

## Run the exchange

Use the [boot tools](../README.md) and the
[frozen dependencies and focused checks](../userland/experiments/network/README.md#check-scoped-tcp).
From the repository root without `SMOLTCP_*` overrides, run

```sh
python3 -B scripts/native_tcp.py prepare
```

This selects `-Dsmp=false -Dnative-tcp=true`, checks three ELF layouts
with the kernel loader and builds the [peer](../userland/experiments/network/examples/tcp_peer.rs).
Review the exact sources, page counts, printed digests and
[execution limits](../PROJECT.md#scoped-tcp-decision-2026-12-13).
With execution authority, substitute the reviewed ISO and peer SHA-256
digests in that order.

```sh
python3 -B scripts/native_tcp.py boot ISO_SHA256 PEER_SHA256
```

The [launcher](../scripts/native_tcp.py) checks both digests, consumes the
attempt and enforces a 30-second guest deadline. The peer gets one socket
endpoint as standard input and output. It reads a fresh seed and a
24-byte challenge from the build host's random source.

1. Check an ungranted client before admitting the socket holder. The
   holder must be unable to listen or connect to another destination.
2. Connect from `192.0.2.1:42000` to `192.0.2.2:42001`. Send the byte
   values 0 through 23. The first 18-byte write accepts eight. The peer
   drops the first data segment. The next write must report backpressure.
   The peer requires the same sequence number and bytes on retransmission.
3. The peer checks the first 24 bytes and sends its challenge. Aether
   reads at most seven bytes at a time and echoes exactly what it read.
   The peer verifies the remaining 24 bytes in order. The guest checks
   peak stream occupancy of eight bytes sent and 24 received.
4. The guest initiates FIN close. The listener closes after receiving FIN
   and requires the final ACK. The service retains the tuple through
   TIME-WAIT until the provider releases both endpoints.
5. Connect from port 42002. Check that the first handle cannot access
   this socket. Revoke the second handle and check denial immediately.
   The peer requires a reset on an established connection and no data.
   Stop the driver and repeat the ungranted probe after reclamation.

Require `TCP PEER PASS`, the [five exits and cleanup records](NATIVE-UDP.md#verify-a-candidate)
and zero launcher exit after both processes stop. The peer measures
elapsed wall time from its first SYN receipt to handshake completion
and to receipt of the full echo. The latter includes deliberate loss.
These timings describe one isolated run. They cannot establish throughput
or compatibility with other TCP stacks.

Inspect `peer.log`, `native-serial.log` and `qemu.log` in
`userland/build/net204/image` on failure. Retain compact digests,
timings, results and any short failure excerpt. Remove owned
`userland/build/net204` outputs after confirmed stop. Diagnose,
correct and obtain fresh review before a new attempt.

## Authority and traffic policy

The image reuses the [socket launcher and grants](NATIVE-UDP.md#grants-and-lifetime).
Only the protocol worker gets the live driver channel and tick access.
It uses its own launch entropy for TCP. Only the driver holds the
[VirtIO device](NATIVE-VIRTIO-NET.md). The kernel owns the 32 KiB of
DMA storage. The client has a request writer and a reply reader.
Neither the client nor the launcher has raw packet access.

The [service](../userland/experiments/network/src/tcp.rs) owns one TCP
socket, an eight-byte send buffer and a 64-byte receive buffer. Each peer
buffer holds 64 bytes. Each side pins the [two link addresses](NATIVE-IPV4.md)
and uses a 114-byte IPv4 MTU. This profile requires no ARP. Frames are
exactly 128 bytes with zero padding outside the IP length. The driver
copies one frame in eight 16-byte transfers. Its [T, R and S operations](NATIVE-IPV4.md#isolation-and-progress)
retain their completion and shutdown rules.

Check direction, MAC and IP addresses, active ports, IP and TCP headers,
lengths, padding and both checksums before stack ingress and before every
device submission, including retransmissions and control traffic. The IPv4
header is 20 bytes, with TTL 64 and DF set. Fragmentation is disabled.
The stack owns TCP options, sequencing, flow control and retransmission.
The driver and service are trusted on this private link. No TLS, general
socket API or programmable firewall is provided.

## Client contract

The [native adapter](../user/native-network/tcp.rs) allows one synchronous
32-byte request at a time. Bytes 0–2 carry operation, socket generation
and length or read capacity. CONNECT uses IPv4 octets at 4–7 and a
little-endian port at 8–9. WRITE uses bytes 10–27. Unused bytes are zero.

| Operation | Result |
| --- | --- |
| 1 CONNECT | Generation zero and the fixed peer only. Start a handshake and return zero with generation 1 or 2. |
| 2 LISTEN | Denied with −13. |
| 3 WRITE | Offer 1–18 bytes. Advance by the accepted count only. A full queue returns −11. |
| 4 READ | Request 1–18 bytes. Return available bytes, −11 while waiting or zero at EOF. |
| 5 STATUS | Return 0 while opening, 1 when established, 2 while closing and 3 after settlement. |
| 6 CLOSE | Start graceful close. Only STATUS remains available on that generation. |
| 7 REVOKE | Invalidate the established second generation before aborting. Drain the reset before accepting STOP. |
| 8 STOP | Generation zero. Require settled revocation before starting driver shutdown. |

The reply carries a signed little-endian 32-bit result, generation at
byte 4, cumulative transmit and receive peaks at 5 and 6, and read data
starting at 10. A wrong endpoint returns −13. A stale generation returns
−9. Queue acceptance and device completion cannot establish remote delivery.

The service samples monotonic ticks of 10 ms. A three-second socket
timeout bounds unacknowledged work. Close uses a separate 1300-tick
limit to include the provider's ten-second TIME-WAIT. The whole session
has a 2500-tick limit. Clock failure, expiry, unexpected reset or failed
cleanup ends the experiment. No uncertain request is replayed.
