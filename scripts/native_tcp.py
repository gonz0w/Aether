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
RESTART = __name__ == '__main__' and sys.argv[1:2] == ['restart']
FIREWALL = RESTART or (__name__ == '__main__' and sys.argv[1:2] == ['firewall'])
FEATURE = 'filtered-link' if FIREWALL else 'demo-link' if DEMO else 'tcp-link'
OUT = ROOT / 'userland/build' / ('firewall220' if RESTART else 'firewall218' if FIREWALL else 'net205' if DEMO else 'net204')
IMAGE = OUT / 'image'
PEER = OUT / 'cargo/release/examples/tcp_peer'


def check_serial(data):
    if not FIREWALL:
        return check_socket_serial(data, demo=DEMO)
    lines = data.splitlines()
    terminals = [line for line in lines if line.startswith(b'NATIVE terminal slot=')]
    generations = 2 if RESTART else 1
    for generation in range(1, generations + 1):
        lost = RESTART and generation == 1
        statuses = (45, 44 if lost else 42, 41, 46, 47)
        expected = [f'NATIVE terminal slot={slot} generation={generation} kind=1 detail={status}'.encode()
                    for slot, status in enumerate(statuses)]
        group = terminals[5 * (generation - 1):5 * generation]
        if sorted(group) != expected:
            raise RuntimeError('Wrong firewall role, generation or terminal status')
        if lost:
            # Only the observer can finish before enforcement loss.
            if any(group.index(expected[i]) < group.index(expected[1]) for i in (0, 2, 3)):
                raise RuntimeError('Worker ended before enforcement loss')
        elif group[2] != expected[1] or set(group[:2]) != set(expected[3:]):
            raise RuntimeError('Unexpected firewall shutdown order')
    cleanup = f'NATIVE supervisor result=100 reclaimed={5 * generations}'.encode()
    if (len(terminals) != 5 * generations or lines.count(cleanup) != 1 or lines.count(PASS) != 1
            or not lines.index(terminals[-1]) < lines.index(cleanup) < lines.index(PASS)
            or b'AETHER PANIC:' in data or b'NATIVE fault' in data):
        raise RuntimeError('Unexpected firewall worker result or incomplete cleanup')


def prepare():
    verify()
    IMAGE.mkdir(mode=0o700, parents=True)
    library = build_protocol(OUT, '--features', FEATURE)
    command(['cargo', '+1.98.0', 'build', '--frozen', '--release', '--features', FEATURE,
             '--example', 'tcp_peer'], cwd=ROOT / 'userland/experiments/network',
            env={**os.environ, 'CARGO_HOME': str(ROOT / '.deps/net-cargo'),
                 'CARGO_TARGET_DIR': str(OUT / 'cargo')})
    print(digest(PEER), PEER.name, PEER.stat().st_size)
    profile = '-Dnative-network-demo=true' if DEMO else '-Dnative-tcp=true'
    flags = ['--cfg', 'virtio_net', '--cfg', 'ipv4_link', '--cfg', 'tcp_link']
    if FIREWALL:
        profile = '-Dnative-firewall-restart=true' if RESTART else '-Dnative-firewall=true'
        flags.extend(['--cfg', 'filtered_link'])
    build_network_image(IMAGE, profile, [*flags, *library])


def observe_tcp(process, peer, serial):
    deadline = time.monotonic() + 30
    # Give the listener only its half of the inherited socket pair. Keep
    # our descriptor open to catch unexpected traffic after the last expected frame.
    peer.setblocking(True)
    log = IMAGE / 'peer.log'
    with log.open('wb') as output:
        args = [PEER, '--restart'] if RESTART else [PEER]
        listener = subprocess.Popen(args, stdin=peer, stdout=peer, stderr=output)
        try:
            while time.monotonic() < deadline:
                data = guest_status(process, serial)
                status = listener.poll()
                if log.stat().st_size > 4096 or status not in (None, 0):
                    raise RuntimeError('TCP peer failed, inspect peer.log')
                if status == 0 and PASS in data.splitlines():
                    check_serial(data)
                    if select.select([peer], [], [], 0.02)[0]:
                        raise RuntimeError('Extra Ethernet traffic or lost peer after completion')
                    result = log.read_text()
                    if result.splitlines()[-1:] != ['TCP PEER PASS']:
                        raise RuntimeError('Missing TCP completion record')
                    if (DEMO or FIREWALL) and result.splitlines().count('UDP PASS during TCP, 23 received, 21 sent') != 1:
                        raise RuntimeError('Missing UDP exchange during established TCP')
                    if FIREWALL:
                        exchange = 'FIREWALL TCP PASS tx=11 rx=7 echo=24 unacked=8'
                        expected = [exchange]
                        if RESTART:
                            expected += [exchange, 'FIREWALL RESTART PASS ports=42000,42002']
                        if [line for line in result.splitlines() if line.startswith('FIREWALL ')] != expected:
                            raise RuntimeError('Missing or extra live firewall exchange')
                    print(result, end='')
                    return
                time.sleep(0.02)
            raise TimeoutError('TCP peer and guest did not finish in 30 seconds')
        finally:
            if listener.poll() is None:
                listener.kill()
                listener.wait(timeout=3)


if __name__ == '__main__':
    args = sys.argv[2:] if DEMO or FIREWALL else sys.argv[1:]
    if args == ['prepare']:
        prepare()
    elif len(args) == 3 and args[0] == 'boot':
        if digest(PEER) != args[2]:
            raise ValueError('TCP peer differs from the reviewed SHA-256')
        boot(args[1], IMAGE, verify_serial=check_serial, stream_peer=observe_tcp)
        if RESTART:
            print('PASS: enforcement loss, default deny, stale grant rejection, fresh TCP and QEMU stop')
        elif FIREWALL:
            print('PASS: live UDP revocation, original TCP echo, silent hard block and QEMU stop')
        else:
            print('PASS: TCP data, loss recovery, FIN, revocation, reset and QEMU stop')
    else:
        sys.exit('Usage: python3 -B scripts/native_tcp.py [demo|firewall|restart] prepare | boot ISO_SHA256 PEER_SHA256')
