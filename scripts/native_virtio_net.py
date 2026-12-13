# SPDX-License-Identifier: BSD-2-Clause
"""Build a dedicated VirtIO network image or run its reviewed digest once."""
import hashlib
import json
import select
import shutil
import socket
import struct
import subprocess
import sys
import time

from deps import DEPS, LOCK, ROOT, verify
from native_loopback import PASS, build_network_image, check_serial, digest

IMAGE = ROOT / 'userland/build/net201/image'
MAC = '52:54:00:12:34:56'
PEER = bytes.fromhex('020000000001')


def exchange(data, number):
    """Require exactly one length-prefixed Ethernet frame per round."""
    prefix = struct.pack('!I', 60)
    source = bytes.fromhex(MAC.replace(':', ''))
    payload = bytes(i ^ number for i in range(46))
    if number not in (0, 1) or data != prefix + PEER + source + b'\x88\xb5' + payload:
        raise RuntimeError('Unexpected guest Ethernet frame')
    print('TX', number, hashlib.sha256(data[4:]).hexdigest(), flush=True)
    return prefix + source + PEER + b'\x88\xb5' + bytes(b ^ 255 for b in payload)


def guest_status(process, serial):
    if process.poll() is not None:
        raise RuntimeError('QEMU stopped before verified cleanup')
    if serial.stat().st_size > 4 * 1024 * 1024:
        raise RuntimeError('Serial output limit exceeded')
    data = serial.read_bytes()
    if b'AETHER PANIC:' in data or b'NATIVE fault' in data:
        raise RuntimeError('Guest failure, inspect native-serial.log')
    return data


def observe(process, peer, serial, respond, rounds, marker, verify_serial):
    deadline = time.monotonic() + 30
    pending = bytearray()
    number = 0
    while time.monotonic() < deadline:
        data = guest_status(process, serial)
        if select.select([peer], [], [], 0.02)[0]:
            part = peer.recv(64 - len(pending))
            if not part or number >= rounds:
                raise RuntimeError('Lost peer or extra Ethernet traffic')
            pending.extend(part)
            if len(pending) >= 4 and pending[:4] != struct.pack('!I', 60):
                raise RuntimeError('Unexpected Ethernet frame length')
            if len(pending) == 64:
                response = respond(bytes(pending), number)
                if response:
                    peer.sendall(response)
                pending.clear()
                number += 1
        elif marker in data.splitlines():
            if number != rounds or pending:
                raise RuntimeError('Incomplete Ethernet exchange')
            verify_serial(data)
            return
    raise TimeoutError('No complete exchange and cleanup within 30 seconds')


def boot(expected, image=IMAGE, respond=exchange, rounds=2, marker=PASS, verify_serial=check_serial,
         stream_peer=None):
    iso = image / 'aether.iso'
    serial = image / 'native-serial.log'
    verify()
    if digest(iso) != expected:
        raise ValueError('Image differs from the reviewed SHA-256')
    version = subprocess.check_output(['qemu-system-x86_64', '--version'], text=True, timeout=5)
    if version.splitlines()[0] != 'QEMU emulator version ' + LOCK['qemu']:
        raise RuntimeError('QEMU version mismatch')
    (image / 'attempted').touch(exist_ok=False)
    variables = image / 'vars.fd'
    shutil.copyfile(DEPS / 'firmware/vars.fd', variables)
    serial.write_bytes(b'')
    # No named socket, listening port, host interface, user networking or bridge.
    peer, backend = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    with peer, backend, (image / 'qemu.log').open('wb') as log:
        peer.settimeout(1)
        backend.setblocking(False)
        fd = backend.fileno()
        args = ['qemu-system-x86_64', '-machine', 'pc-q35-11.1', '-accel', 'tcg',
                '-cpu', 'qemu64', '-smp', '1', '-m', '256M',
                '-drive', f'if=pflash,format=raw,readonly=on,file={DEPS / "firmware/code.fd"}',
                '-drive', f'if=pflash,format=raw,file={variables}', '-cdrom', str(iso),
                '-boot', 'order=d,strict=on', '-vga', 'std', '-display', 'none',
                '-serial', f'file:{serial}', '-monitor', 'none', '-no-reboot', '-no-shutdown',
                '-netdev', f'socket,id=isolated,fd={fd}',
                '-device', f'virtio-net-pci,netdev=isolated,mac={MAC},disable-modern=on,'
                           'mq=off,rx_queue_size=256,tx_queue_size=256,romfile=']
        (image / 'qemu.json').write_text(json.dumps(args, indent=2) + '\n')
        process = subprocess.Popen(args, pass_fds=(fd,), stdout=log, stderr=subprocess.STDOUT)
        try:
            backend.close()
            if stream_peer is None:
                observe(process, peer, serial, respond, rounds, marker, verify_serial)
            else:
                stream_peer(process, peer, serial)
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)
    verify_serial(serial.read_bytes())


if __name__ == '__main__':
    if sys.argv[1:] == ['prepare']:
        verify()
        IMAGE.mkdir(mode=0o700, parents=True)
        build_network_image(IMAGE, '-Dnative-virtio-net=true', ['--cfg', 'virtio_net'])
    elif len(sys.argv) == 3 and sys.argv[1] == 'boot':
        boot(sys.argv[2])
        print('PASS: two Ethernet exchanges, driver teardown and QEMU stop')
    else:
        sys.exit('Usage: python3 -B scripts/native_virtio_net.py prepare | boot SHA256')
