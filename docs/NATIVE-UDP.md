# Capability-controlled UDP in QEMU

In the [#203 image](https://github.com/gonz0w/Aether/issues/203), one native
Rust client can bind `192.0.2.1:42000` and exchange binary datagrams with
`192.0.2.2:42001`. Each datagram carries 0–18 bytes. The private
[IPv4 link](NATIVE-IPV4.md) uses an unnamed Unix socket pair. The peer
never opens a host network port. This image has no bridge, routing, data
disk, general socket API or configurable firewall. Ordinary boot stays offline.

## Verify a candidate

Use the [boot tools](../README.md) and the
[frozen dependencies and focused checks](../userland/experiments/network/README.md#check-scoped-udp).
From the repository root without `SMOLTCP_*` overrides, run

```sh
python3 -B scripts/native_udp.py prepare
```

This selects `-Dsmp=false -Dnative-udp=true`, checks all three ELF layouts
and prints SHA-256 digests. Review the sources, loader counts, image and
[execution limits](../PROJECT.md#scoped-udp-decision-2026-12-13).
With execution authority, replace SHA256 with the reviewed ISO digest.

```sh
python3 -B scripts/native_udp.py boot SHA256
```

The [peer](../scripts/native_udp.py) consumes one attempt and enforces a
30-second guest deadline. It independently constructs the four permitted
guest frames and compares every byte including checksums and padding.

1. An ungranted process tries copied channel and device selectors. The
   authorized client then attempts a forbidden bind. Only its valid bind
   may trigger the ARP request. The peer returns one ARP reply.
2. The client checks denied destination, oversize, cancellation and a full
   transmit slot. Only `00 75 64 70 ff` may leave. The peer sends a wrong-port
   packet, a fresh 18-byte challenge and another valid datagram while full.
3. The client requires one policy drop and one overflow. After a short read
   it must receive and return the whole challenge. The peer sends an empty
   datagram. A second receive must report an empty queue.
4. The client closes, checks stale operations, rebinds and sends an empty
   datagram. The peer returns `fe 00 7f`. The client verifies the bytes and
   closes again. A replacement probes retired selectors after cleanup.

Require four TX hashes, a normal exit 33, exits 17, 29 and 41 in any order,
then exit 43, `NATIVE supervisor result=100 reclaimed=5`,
`AETHER NATIVE PROGRAM PASS` and a successful runner exit after QEMU stops.
On failure inspect `native-serial.log` and `qemu.log` under
`userland/build/net203/image`. Keep compact hashes, the challenge,
results and any short failure excerpt. Remove owned `userland/build/net203`
outputs after confirmed stop. Diagnose, correct and review before another run.

## Grants and lifetime

The [launcher](../user/native-network/supervisor.rs) uses the existing
`AENPG001` program envelope and ABI 8. Each worker has at most 128 pages.
The supervisor can create, delegate and close channels but cannot read
or write them. Each of four unidirectional channels holds 32 bytes.

| Slot | Holder | Authority |
| --- | --- | --- |
| 0 | [VirtIO driver](NATIVE-VIRTIO-NET.md) | One RX/TX pair and copied frame requests on channels 0 and 1. Only the kernel handles DMA addresses. |
| 1 | [UDP service](../userland/experiments/network/src/udp.rs) | Opposite driver endpoints, tick samples through its bound reader and the service ends of channels 2 and 3. |
| 2 | [Native client](../user/native-network/udp.rs) | Only worker generation 2 receives the request writer and reply reader. Generations 1 and 3 have no endpoints. |

The kernel checks the live owner and channel direction. A generation or
numeric selector cannot grant access. The driver and protocol service are
trusted for this isolated link. The client cannot submit frames, access
the device, sample ticks or change packet policy.

The service polls at most one frame per step using the [driver protocol](NATIVE-IPV4.md#isolation-and-progress).
It samples delivered 10 ms ticks even while idle. ARP resolution has a
300-tick deadline. A solicited reply establishes one neighbor for 1000
ticks. The session ends by 2500 ticks. Expiry or a backward clock invalidates
the binding, neighbor and both queues. Polling and IPC loops are bounded.
A failed transfer ends the experiment without replay. Shutdown requires
device reset, bus mastering disabled and 32 KiB of DMA memory cleared.
Uncertain backing remains unavailable for reuse.

## Datagram contract

The client submits one 32-byte request at a time in two 16-byte parts.
Bytes 0–2 carry the operation, socket generation and length or receive
capacity. Bytes 4–7 hold the IPv4 octets and 8–9 the little-endian port.
Bytes 10–27 hold data. Unused bytes must be zero.

| Op | Effect |
| --- | --- |
| 1 BIND | Use generation zero and the fixed local endpoint. Issue generation 1 or 2. Reject an active bind with −16 and a third generation with −28. |
| 2 SEND | Check the peer, queue one whole datagram and return its length. A full slot returns −11. Oversize returns −90. |
| 3 FLUSH | Return −11 for no pending send or unresolved neighbor. Otherwise validate and submit once, then reply after TX completion. This cannot guarantee delivery. |
| 4 CANCEL | Discard an unsubmitted send. An empty slot returns −11. Submitted traffic cannot be recalled. |
| 5 RECV | Return one datagram and its length, including zero. An empty queue returns −11. Insufficient capacity returns −90 and retains the datagram. |
| 6 STATUS | Inspect the current binding and drop counters. |
| 7 CLOSE | Discard both queues and retire the generation. A rebind can reuse a live neighbor. Late packets on the same tuple cannot be distinguished on the wire. |
| 8 STOP | All other bytes zero. Accepted only after both closes. Confirm driver shutdown before replying. |

The 32-byte reply starts with a little-endian signed 32-bit result.
Bytes 4–8 report the live generation (zero if closed), neighbor validity,
RX occupancy, full drops and policy drops. The two counters saturate at
255 and persist across rebind. Received data starts at byte 10. Other
bytes are zero. A forbidden endpoint returns −13 and stale operations
return −9. A malformed record returns −22 and an unknown operation on a
live socket returns −38.

Ingress and egress require the exact link addresses, IPs and ports in
their respective directions. Require 60-byte Ethernet frames with zero
padding, a 20-byte IPv4 header, TTL 64, DF set, no fragments or options,
consistent lengths and valid IPv4 and nonzero UDP checksums. Reject
unexpected packets before delivery. If the receive slot is occupied,
drop the newest valid datagram and preserve the first.
