# Isolated VirtIO Ethernet in QEMU

The [#201 experiment](https://github.com/gonz0w/Aether/issues/201) gives
one native Rust driver a receive queue and a transmit queue. It exchanges
two frames with a private peer, then stops with a receive buffer still
posted. The ordinary image stays offline. The [TCP loopback image](NATIVE-LOOPBACK.md)
remains separate. This image has no IP stack, packet filter or external link.

## Run one reviewed image

Use the [boot tools](../README.md), Rust 1.98.0 and the
`x86_64-unknown-none` target. From the repository root run

```sh
zig test kernel/net_queue.zig --cache-dir userland/build/net201/zig --global-cache-dir userland/build/net201/global
python3 -B scripts/native_virtio_net.py prepare
```

Preparation checks the worker ELF layouts with the kernel loader and builds
a single-use ISO with `-Dsmp=false -Dnative-virtio-net=true`. Review the
source, sizes, hashes and [execution limits](../PROJECT.md#virtio-network-decision-2026-12-13).
With execution authority, replace SHA256 with the reviewed ISO digest in

```sh
python3 -B scripts/native_virtio_net.py boot SHA256
```

The [runner](../scripts/native_virtio_net.py) checks the digest and QEMU
version and consumes the attempt before launch. QEMU inherits one end of
an unnamed Unix socket pair. There is no listening port, bridge, host
network interface or data disk. The peer checks both 60-byte Ethernet
frames using [QEMU stream framing](https://github.com/qemu/qemu/blob/master/net/socket.c).
Destination is `02:00:00:00:00:01`, source is `52:54:00:12:34:56` and
EtherType is `0x88b5`. Each payload byte is its index (0–45) XOR the
round number (0 then 1). The peer swaps the addresses and inverts every
payload byte. The driver checks the complete reply before advancing.

Require a zero runner exit, two TX hashes and confirmed QEMU stop. Within
30 seconds the serial log must show normal driver and client exits 17 and
29 in either order, then replacement exit 33, `NATIVE supervisor result=100 reclaimed=3`
and `AETHER NATIVE INIT PASS`. On failure inspect `native-serial.log` and
`qemu.log` under `userland/build/net201/image`. Keep compact results,
hashes and short failure excerpts. Remove the owned `userland/build/net201`
only after confirmed stop. Diagnose, correct and obtain fresh review before
another attempt.

## Driver grant

The [fixture supervisor](../user/native-network/supervisor.rs) uses the
`AENIN001` envelope and [paired endpoints](NATIVE-FILES.md). This is a
standalone launcher. Production sys-init policy stays unchanged. Only the
first image in slot 0, generation 1, with the request reader and reply writer
still bound can drive the device. The [Rust worker](../user/native-network/virtio.rs)
uses the reader as a selector. Copying its value grants nothing. A second
worker and its replacement check denial. Their channels carry control
messages only.

For `int 0x81` put the operation in RAX, the selector in RDI and any buffer
address and length in RSI and RDX. Zero unused arguments including R10, R8
and R9. Successful calls return zero except receive completion.

| Operation | Effect |
| --- | --- |
| `0x2c000` | Start the fixed device once. |
| `0x2c001` | Post one empty receive buffer. |
| `0x2c002` | Copy 60–1514 readable bytes and submit one frame. |
| `0x2c003` | Collect a transmit completion. This alone cannot establish delivery. |
| `0x2c004` | Supply 1514 writable bytes. Collect and copy a valid receive frame and return its length. |
| `0x2c005` | Stop admission and verify teardown. |

A foreign holder gets EACCES. Invalid arguments return EINVAL and invalid
memory returns EFAULT. A second submission returns EBUSY until collection,
even if the device has already completed it. Poll returns EAGAIN while
pending and EBADF without a posted chain. After successful stop the former
driver gets EBADF. Device errors close the path with EIO.

## Queue ownership and cleanup

The [Zig transport](../kernel/arch/x86_64/virtio_net.zig) alone programs
PCI and holds DMA addresses. It accepts one legacy QEMU device on bus 0,
checks the fixed MAC, negotiates only the MAC feature and polls with INTx
masked and MSI/MSI-X disabled. Each 256-entry [split queue](https://docs.oasis-open.org/virtio/virtio/v1.2/virtio-v1.2.html)
uses three pages for descriptors and rings plus one private frame page.
The total is 32 KiB. No user page is a DMA target.

Each direction permits one chain with a ten-byte header and frame data.
Publication hands it to the device. Barriers order publication and completion
reads. Check the used index modulo 65536, head, descriptor addresses, flags,
links and lengths. TX must report zero written bytes. RX must include a
zero header and 60–1514 bytes. Reject malformed or unexpected completions
and permanently retain the backing.

Explicit stop, loss of a driver endpoint, driver termination, supervisor
termination or the watchdog stops a live device. Require reset acknowledgement,
PCI bus mastering off and both queue page numbers zero before clearing and
reading back all eight pages. Any uncertainty leaves the region reserved
for the rest of the boot. No restart or reassignment is supported. The
[queue tests](../kernel/net_queue.zig) cover stale completions and every
combination of the three stop observations. This relies on the reviewed
QEMU device honoring reset. It provides no IOMMU isolation or evidence of
physical hardware containment.
