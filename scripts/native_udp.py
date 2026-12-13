# SPDX-License-Identifier: BSD-2-Clause
"""Compare every guest frame with the private UDP peer's expected dialogue."""
from functools import partial
import os
import struct
import sys

from deps import ROOT, verify
from native_ipv4 import arp, checksum, exchange, inbound, outbound
from native_loopback import build_network_image, build_protocol
from native_virtio_net import boot

IMAGE = ROOT / 'userland/build/net203/image'
PASS = b'AETHER NATIVE PROGRAM PASS'


def datagram(sender, source, receiver, target, sport, dport, data):
    udp = struct.pack('!HHHH', sport, dport, 8 + len(data), 0) + data
    pseudo = source + target + struct.pack('!BBH', 0, 17, len(udp))
    check = checksum(pseudo + udp + bytes(len(udp) % 2))
    if check == bytes(2):
        check = b'\xff\xff'
    ip = struct.pack('!BBHHHBBH', 0x45, 0, 20 + len(udp), 0, 0x4000, 64, 17, 0) + source + target
    return (receiver + sender + b'\x08\x00' + ip[:10] + checksum(ip) + ip[12:]
            + udp[:6] + check + data + bytes(18 - len(data)))


challenge = os.urandom(18)
DIALOGUE = (
    (arp(*outbound, False), (arp(*inbound, True),)),
    (datagram(*outbound, 42000, 42001, b'\x00udp\xff'),
     (datagram(*inbound, 42001, 42002, b'wrong'),
      datagram(*inbound, 42001, 42000, challenge),
      datagram(*inbound, 42001, 42000, b'overflow'))),
    (datagram(*outbound, 42000, 42001, challenge), (datagram(*inbound, 42001, 42000, b''),)),
    (datagram(*outbound, 42000, 42001, b''), (datagram(*inbound, 42001, 42000, b'\xfe\x00\x7f'),)),
)


def check_serial(data, *, demo=False):
    lines = data.splitlines()
    terminals = [line for line in lines if line.startswith(b'NATIVE terminal slot=')]
    before = b'NATIVE terminal slot=2 generation=1 kind=1 detail=33'
    driver, service = (45, 42) if demo else (17, 29)
    workers = [f'NATIVE terminal slot=0 generation=1 kind=1 detail={driver}'.encode(),
               f'NATIVE terminal slot=1 generation=1 kind=1 detail={service}'.encode(),
               b'NATIVE terminal slot=2 generation=2 kind=1 detail=41']
    after = b'NATIVE terminal slot=2 generation=3 kind=1 detail=43'
    cleanup = b'NATIVE supervisor result=100 reclaimed=5'
    if (terminals[:1] != [before] or sorted(terminals[1:4]) != workers or terminals[4:] != [after]
            or (demo and terminals[1] != workers[1])
            or lines.count(cleanup) != 1 or lines.count(PASS) != 1
            or not lines.index(after) < lines.index(cleanup) < lines.index(PASS)
            or b'AETHER PANIC:' in data or b'NATIVE fault' in data):
        raise RuntimeError('Unexpected socket terminal or cleanup record')


def prepare():
    verify()
    IMAGE.mkdir(mode=0o700, parents=True)
    library = build_protocol(IMAGE.parent, '--features', 'udp-link')
    build_network_image(IMAGE, '-Dnative-udp=true',
                        ['--cfg', 'virtio_net', '--cfg', 'ipv4_link', '--cfg', 'udp_link', *library])


if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        prepare()
    elif len(sys.argv) == 3 and sys.argv[1] == 'boot':
        print('Peer UDP challenge', challenge.hex(), flush=True)
        boot(sys.argv[2], IMAGE, partial(exchange, dialogue=DIALOGUE), len(DIALOGUE), PASS, check_serial)
        print('PASS: isolated UDP both ways, denial probes, queue pressure, rebind and QEMU stop')
    else:
        sys.exit('Usage: python3 -B scripts/native_udp.py prepare | boot SHA256')
