# SPDX-License-Identifier: BSD-2-Clause
"""Single-use TCP or combined UDP/TCP image and private listener with one intentional data loss."""
import os
import select
import subprocess
import sys
import time

from deps import ROOT, verify
from native_loopback import build_network_image, build_protocol, command, digest
from native_udp import PASS, check_serial as check_socket_serial
from native_virtio_net import boot, guest_status

DEMO = __name__ == '__main__' and sys.argv[1:2] == ['demo']
FEATURE = 'demo-link' if DEMO else 'tcp-link'
OUT = ROOT / ('userland/build/net205' if DEMO else 'userland/build/net204')
IMAGE = OUT / 'image'
PEER = OUT / 'cargo/release/examples/tcp_peer'


def check_serial(data):
    check_socket_serial(data, demo=DEMO)


def prepare():
    verify()
    IMAGE.mkdir(mode=0o700, parents=True)
    library = build_protocol(OUT, '--features', FEATURE)
    command(['cargo', '+1.98.0', 'build', '--frozen', '--release', '--features', FEATURE,
             '--example', 'tcp_peer'], cwd=ROOT / 'userland/experiments/network',
            env={**os.environ, 'CARGO_HOME': str(ROOT / '.deps/net-cargo'),
                 'CARGO_TARGET_DIR': str(OUT / 'cargo')})
    print(digest(PEER), PEER.name, PEER.stat().st_size)
    build_network_image(IMAGE, '-Dnative-network-demo=true' if DEMO else '-Dnative-tcp=true',
                        ['--cfg', 'virtio_net', '--cfg', 'ipv4_link', '--cfg', 'tcp_link', *library])


def observe_tcp(process, peer, serial):
    deadline = time.monotonic() + 30
    # Give the listener only its half of the inherited socket pair. Keep
    # our descriptor open to catch unexpected traffic after its final RST.
    peer.setblocking(True)
    log = IMAGE / 'peer.log'
    with log.open('wb') as output:
        listener = subprocess.Popen([PEER], stdin=peer, stdout=peer, stderr=output)
        try:
            while time.monotonic() < deadline:
                data = guest_status(process, serial)
                status = listener.poll()
                if log.stat().st_size > 4096 or status not in (None, 0):
                    raise RuntimeError('TCP peer failed, inspect peer.log')
                if status == 0 and PASS in data.splitlines():
                    check_serial(data)
                    if select.select([peer], [], [], 0.02)[0]:
                        raise RuntimeError('Extra Ethernet traffic or lost peer after reset')
                    result = log.read_text()
                    if result.splitlines()[-1:] != ['TCP PEER PASS']:
                        raise RuntimeError('Missing TCP completion record')
                    if DEMO and result.splitlines().count('UDP PASS during TCP, 23 received, 21 sent') != 1:
                        raise RuntimeError('Missing UDP exchange during established TCP')
                    print(result, end='')
                    return
                time.sleep(0.02)
            raise TimeoutError('TCP peer and guest did not finish in 30 seconds')
        finally:
            if listener.poll() is None:
                listener.kill()
                listener.wait(timeout=3)


if __name__ == '__main__':
    args = sys.argv[2:] if DEMO else sys.argv[1:]
    if sys.argv[1:] == ['firewall', 'prepare']:
        verify()
        out = ROOT / 'userland/build/firewall218'
        (out / 'image').mkdir(mode=0o700, parents=True)
        library = build_protocol(out, '--features', 'filtered-link')
        build_network_image(out / 'image', '-Dnative-firewall=true',
                            ['--cfg', 'virtio_net', '--cfg', 'ipv4_link', '--cfg', 'tcp_link',
                             '--cfg', 'filtered_link', *library])
    elif args == ['prepare']:
        prepare()
    elif len(args) == 3 and args[0] == 'boot':
        if digest(PEER) != args[2]:
            raise ValueError('TCP peer differs from the reviewed SHA-256')
        boot(args[1], IMAGE, verify_serial=check_serial, stream_peer=observe_tcp)
        print('PASS: TCP data, loss recovery, FIN, revocation, reset and QEMU stop')
    else:
        sys.exit('Usage: python3 -B scripts/native_tcp.py [demo] prepare | boot ISO_SHA256 PEER_SHA256')
