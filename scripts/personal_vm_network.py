# SPDX-License-Identifier: BSD-2-Clause
"""One private TCP/UDP peer. No host interface, forwarded ports or external routes."""
import contextlib
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from personal_vm_kit import check, vm

PEER = Path(__file__).resolve().parents[1] / 'userland/build/network583/cargo/release/examples/tcp_peer'


def verify_peer(boot, pin):
    expected = boot.get('private_peer')
    check(pin == expected, 'network selection differs from installed kit')
    if pin is not None:
        check(PEER.is_file() and not PEER.is_symlink() and vm.digest(PEER) == pin,
              'private peer differs from the reviewed executable')


def connected(command, fd):
    at = command.index('-nic')
    check(command[at:at+2] == ['-nic', 'none'] and command.count('-nic') == 1
          and '-netdev' not in command and '-net' not in command
          and not any('virtio-net' in arg for arg in command)
          and fd >= 3, 'expected one offline QEMU configuration')
    # Append after the existing disk and entropy devices to keep their PCI order.
    return command[:at] + command[at+2:] + [
        '-netdev', f'socket,id=private,fd={fd}',
        '-device', 'virtio-net-pci,netdev=private,mac=52:54:00:12:34:56,disable-modern=on,'
                   'mq=off,rx_queue_size=256,tx_queue_size=256,romfile=']


def validate_dialogue(rows):
    check(rows[-1:] == [b'TCP PEER PASS']
          and rows.count(b'TCP PEER PASS') == 1
          and rows.count(b'UDP PASS during TCP, 23 received, 21 sent') == 1
          and rows.count(b'TCP FIN acknowledged, 48 received, 24 sent, one loss recovered') == 1,
          'incomplete private network dialogue')


@contextlib.contextmanager
def private_link(command, directory, spawn, note):
    # Only hand the guest its end. The listener starts on the first frame,
    # so an idle serial session cannot spend the exchange timeout.
    peer, backend = socket.socketpair()
    with peer, backend, tempfile.TemporaryFile() as log:
        backend.setblocking(False)
        fd = backend.fileno()
        process = spawn(connected(command, fd), directory, (fd,))
        backend.close()
        listener = None
        deadline = None
        complete = False

        def poll(final):
            nonlocal listener, deadline, complete
            readable = bool(select.select([peer], [], [], 0)[0])
            if listener is None and readable:
                listener = subprocess.Popen([PEER], stdin=peer, stdout=peer, stderr=log)
                deadline = time.monotonic() + 30
            if listener is None:
                return
            if not complete:
                status = listener.poll()
                check(log.tell() <= 4096 and status in (None, 0), 'private peer failed')
                if status is None:
                    check(not final and time.monotonic() < deadline, 'private peer timed out')
                    return
                log.seek(0)
                validate_dialogue(log.read(4097).splitlines())
            check(not select.select([peer], [], [], 0)[0], 'unexpected trailing network traffic')
            if not complete:
                complete = True
                note("Private network dialogue verified")

        failed = False

        def observe(*, final=False):
            nonlocal failed
            if failed:
                return
            try:
                poll(final)
            except (ValueError, OSError) as error:
                # A withdrawn desktop may have interrupted the exchange.
                # Preserve serial access and the ordinary clean export path.
                failed = True
                if listener is not None and listener.poll() is None:
                    listener.kill()
                note(f"Private network check failed. {error}")

        try:
            yield process, observe
        finally:
            if listener is not None and listener.poll() is None:
                listener.kill()
                listener.wait(timeout=5)
