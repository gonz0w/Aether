# Static IPv4 on a private QEMU link

This [#202 experiment](https://github.com/gonz0w/Aether/issues/202) runs an
isolated Rust driver and a separate Rust IPv4 service. Each endpoint resolves
the other with ARP and sends one ICMP echo request. The peer runs inside
the launcher on an unnamed Unix socket pair. The normal image stays offline.

| Endpoint | IPv4 on the isolated /30 | Ethernet address |
| --- | --- | --- |
| Aether | `192.0.2.1` | `52:54:00:12:34:56` |
| Private peer | `192.0.2.2` | `02:00:00:00:00:01` |

There is no gateway, forwarding, host network interface, bridge, listening
port or data disk. This image has no shell command, general socket API,
firewall administrator, UDP, TCP, DHCP, DNS or IPv6 support.

## Run the experiment

Use the [boot tools](../README.md) and [frozen Rust dependencies](../userland/experiments/network/README.md).
From the repository root, with no `SMOLTCP_*` overrides, run

```sh
python3 -B scripts/native_ipv4.py prepare
```

This builds both workers, checks their ELF layouts and page counts with the
kernel loader and produces a separate ISO with `-Dsmp=false -Dnative-ipv4=true`.
Review the exact source, loader results, image hashes and
[execution limits](../PROJECT.md#isolated-ipv4-decision-2026-12-13).
With execution authority, substitute the reviewed ISO digest for SHA256 in

```sh
python3 -B scripts/native_ipv4.py boot SHA256
```

The runner consumes the attempt before launch and enforces a 30-second
guest deadline. The [peer](../scripts/native_ipv4.py) checks the four
complete guest Ethernet frames independently of the Rust packet library.

1. Aether broadcasts an ARP request. The peer claims a wrong address
   (`192.0.2.9`) before sending the true reply. The guest must reject
   exactly one frame and use the validated neighbor for its first ping.
2. The peer verifies the guest echo request and returns its 18 data bytes.
   Aether verifies the reply. The peer also broadcasts its own ARP request.
3. After checking Aether's ARP reply, the peer sends an echo request
   carrying 18 fresh random bytes. Aether must return the received bytes.
4. The peer compares the entire reply, including both checksums. The
   driver collects the final TX completion and stops with RX still posted.

Require four TX hashes, normal exits 17 and 29 in either order, replacement
exit 33, `NATIVE supervisor result=100 reclaimed=3`, `AETHER NATIVE INIT PASS`
and a zero runner exit after QEMU stops. Inspect `native-serial.log` and
`qemu.log` under `userland/build/net202/image` on failure. Keep compact
hashes, the challenge, results and any short failure excerpt. Remove the
owned `userland/build/net202` after confirmed stop. Diagnose, correct
and obtain fresh review before another attempt.

## Isolation and progress

The [standalone supervisor](../user/native-network/supervisor.rs) starts
two workers using the existing paired endpoints. The
[VirtIO driver](NATIVE-VIRTIO-NET.md) in slot 0 alone can invoke the
device operations. The kernel retains the DMA addresses and enforces the
same 32 KiB reservation and cleanup conditions. Only the protocol worker
in slot 1, generation 1, with both endpoints still bound can sample PIT
ticks through its own reader using `int 0x81` operation `0x25000` with
zero unused arguments. A copied selector grants nothing. The replacement
gets neither ticks nor device access.

The [worker adapter](../user/native-network/ipv4.rs) allows one synchronous
request at a time. A command occupies the first byte of a zero-padded
16-byte message. A frame occupies four further messages with four trailing
zero bytes. Partial transfers resume at the unconsumed suffix.

| Command | Result |
| --- | --- |
| T plus frame | Submit once and return A after TX completion. A second submission must report busy until collection. |
| R | Poll at most one RX completion. Repost after collection. Return D plus one 60-byte frame, or N for no frame or a different size. |
| S | Confirm reset, queue detachment, bus-master shutdown and cleared DMA. Return P and wait for A before closing. |

The service samples time each step, handles at most one incoming frame
and waits for completion of any output before requesting more input.
Polling and message loops have finite limits and yield on backpressure.
A timeout or malformed IPC ends the experiment. No uncertain operation
is replayed.

## Packet policy

The [protocol service](../userland/experiments/network/src/ipv4.rs) is the
trusted packet policy owner. It checks ingress before changing neighbor
or dialogue state and checks every output before handing it to the driver,
including both automatic replies. No ordinary application can submit
a frame. These are fixed [policy boundaries](NETWORKING.md) for a trusted
pair of workers. Neither a programmable firewall nor containment of a
compromised driver is established.

Only the listed endpoint tuples and expected operation order are accepted.
ARP requests use broadcast with a zero target hardware address. Replies
must be unicast. The single neighbor expires after 1000 delivered ticks.
Resolution must finish before 300 ticks and the session before 2500 ticks.
One tick represents 10 ms of delivered PIT time. A backward clock, timeout
or expired neighbor closes the path.

Echo packets have a 20-byte IPv4 header, total length 46, TTL 64, DF set,
no fragmentation or options, ICMP code zero and valid IPv4 and ICMP
checksums. The guest uses identifier `0x202`, sequence 1 and data bytes
0 through 17. The peer uses identifier `0x303` and sequence 2. Other
traffic cannot create or refresh neighbor state.
