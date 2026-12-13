# SPDX-License-Identifier: BSD-2-Clause
"""Single-use TCP image and private listener with one intentional data loss."""
import os
import select
import subprocess
import sys
import time

from deps import ROOT, verify
from native_loopback import build_network_image, build_protocol, command, digest
from native_udp import PASS, check_serial
from native_virtio_net import boot, guest_status

OUT = ROOT / 'userland/build/net204'
IMAGE = OUT / 'image'
PEER = OUT / 'cargo/release/examples/tcp_peer'


def prepare():
    verify()
    IMAGE.mkdir(mode=0o700, parents=True)
    library = build_protocol(OUT, '--features', 'tcp-link')
    command(['cargo', '+1.98.0', 'build', '--frozen', '--release', '--features', 'tcp-link',
             '--example', 'tcp_peer'], cwd=ROOT / 'userland/experiments/network',
            env={**os.environ, 'CARGO_HOME': str(ROOT / '.deps/net-cargo'),
                 'CARGO_TARGET_DIR': str(OUT / 'cargo')})
    print(digest(PEER), PEER.name, PEER.stat().st_size)
    build_network_image(IMAGE, '-Dnative-tcp=true',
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
                    print(result, end='')
                    return
                time.sleep(0.02)
            raise TimeoutError('TCP peer and guest did not finish in 30 seconds')
        finally:
            if listener.poll() is None:
                listener.kill()
                listener.wait(timeout=3)


if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        prepare()
    elif len(sys.argv) == 4 and sys.argv[1] == 'boot':
        if digest(PEER) != sys.argv[3]:
            raise ValueError('TCP peer differs from the reviewed SHA-256')
        boot(sys.argv[2], IMAGE, verify_serial=check_serial, stream_peer=observe_tcp)
        print('PASS: TCP data, loss recovery, FIN, revocation, reset and QEMU stop')
    else:
        sys.exit('Usage: python3 -B scripts/native_tcp.py prepare | boot ISO_SHA256 PEER_SHA256')
