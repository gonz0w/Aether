# SPDX-License-Identifier: BSD-2-Clause
"""One independent Ethernet peer for the isolated IPv4 image."""
import hashlib
import os
import struct
import sys

from deps import ROOT, verify
from native_loopback import build_network_image, build_protocol
from native_virtio_net import MAC, PEER, boot

IMAGE = ROOT / 'userland/build/net202/image'
GUEST = bytes.fromhex(MAC.replace(':', ''))
LOCAL = bytes((192, 0, 2, 1))
REMOTE = bytes((192, 0, 2, 2))


def checksum(data):
    total = sum(word for word, in struct.iter_unpack('!H', data))
    while total >> 16:
        total = (total & 65535) + (total >> 16)
    return struct.pack('!H', total ^ 65535)


def arp(sender, source, receiver, target, reply):
    destination = receiver if reply else b'\xff' * 6
    header = struct.pack('!HHBBH', 1, 0x0800, 6, 4, 2 if reply else 1)
    body = sender + source + (receiver if reply else bytes(6)) + target
    return destination + sender + b'\x08\x06' + header + body + bytes(18)


def echo(sender, source, receiver, target, reply, ident, sequence, data):
    icmp = struct.pack('!BBHHH', 0 if reply else 8, 0, 0, ident, sequence) + data
    ip = struct.pack('!BBHHHBBH', 0x45, 0, 20 + len(icmp), 0, 0x4000, 64, 1, 0) + source + target
    return (receiver + sender + b'\x08\x00' + ip[:10] + checksum(ip) + ip[12:]
            + icmp[:2] + checksum(icmp) + icmp[4:])


outbound = GUEST, LOCAL, PEER, REMOTE
inbound = PEER, REMOTE, GUEST, LOCAL
guest_ping = 0x202, 1, bytes(range(18))
# Only the peer knows the challenge before sending the request.
peer_ping = 0x303, 2, os.urandom(18)
# Match each complete guest frame before releasing the next peer input.
# The first response deliberately claims an address outside the /30.
DIALOGUE = (
    (arp(*outbound, False), (arp(PEER, bytes((192, 0, 2, 9)), GUEST, LOCAL, True),
                             arp(*inbound, True))),
    (echo(*outbound, False, *guest_ping), (echo(*inbound, True, *guest_ping), arp(*inbound, False))),
    (arp(*outbound, True), (echo(*inbound, False, *peer_ping),)),
    (echo(*outbound, True, *peer_ping), ()),
)


def exchange(data, number, dialogue=DIALOGUE):
    expected, replies = dialogue[number]
    if data != struct.pack('!I', len(expected)) + expected:
        raise RuntimeError(f'Unexpected IPv4 link frame at step {number}')
    print('TX', number, hashlib.sha256(expected).hexdigest(), flush=True)
    return b''.join(struct.pack('!I', len(reply)) + reply for reply in replies)


def prepare():
    verify()
    IMAGE.mkdir(mode=0o700, parents=True)
    library = build_protocol(IMAGE.parent, '--features', 'ipv4-link')
    build_network_image(IMAGE, '-Dnative-ipv4=true',
                        ['--cfg', 'virtio_net', '--cfg', 'ipv4_link', *library])


if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        prepare()
    elif len(sys.argv) == 3 and sys.argv[1] == 'boot':
        print('Peer echo challenge', peer_ping[2].hex(), flush=True)
        boot(sys.argv[2], IMAGE, exchange, len(DIALOGUE))
        print('PASS: ARP and ICMP echo in both directions, driver teardown and QEMU stop')
    else:
        sys.exit('Usage: python3 -B scripts/native_ipv4.py prepare | boot SHA256')
