# SPDX-License-Identifier: BSD-2-Clause
"""One private TCP/UDP peer. No host interface, forwarded ports or external routes."""
import contextlib
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import time

from personal_vm_kit import check, vm

PEER = Path(__file__).resolve().parents[1] / 'userland/build/network583/cargo/release/examples/tcp_peer'


# Receive-only UEFI phase. Each record includes a four-byte QEMU length.
FIRMWARE_LIMIT = 16
MAX_FRAME = 1514


def drain_firmware(peer, pending, count, note):
    # Bound work even if the sender never yields. No read can extend into
    # another record and no bytes here can be handed off to the TCP peer.
    while select.select([peer], [], [], 0)[0]:
        check(count < FIRMWARE_LIMIT, 'firmware frame limit exceeded')
        if len(pending) < 4:
            needed = 4 - len(pending)
        else:
            size = int.from_bytes(pending[:4], 'big')
            needed = 4 + size - len(pending)
        chunk = peer.recv(needed)
        check(chunk, 'private socket closed during firmware startup')
        pending.extend(chunk)
        if len(pending) < 4:
            continue
        size = int.from_bytes(pending[:4], 'big')
        check(54 <= size <= MAX_FRAME, 'invalid firmware frame length')
        if len(pending) < 4 + size:
            continue
        frame = pending[4:]
        # Validate the IPv6 multicast envelope only. Firmware gets no
        # responses and its payload is never part of guest acceptance.
        note(f'Private firmware frame bytes={size} data={frame.hex()}')
        check(frame[:2] == bytes.fromhex('3333') and frame[2:6] == frame[50:54]
              and frame[6:14] == bytes.fromhex('52540012345686dd')
              and frame[14] >> 4 == 6 and frame[38] == 0xff
              and int.from_bytes(frame[18:20], 'big') == size - 54,
              'invalid firmware multicast envelope')
        count += 1
        pending.clear()
    return count


def verify_peer(boot, pin):
    expected = boot.get('private_peer')
    check(pin == expected, 'network selection differs from installed kit')
    if pin is not None:
        check(PEER.is_file() and not PEER.is_symlink() and vm.digest(PEER) == pin,
              'private peer differs from the reviewed executable')


def connected(command, fd):
    # Match the standalone NIC check. Never fall back to a network boot.
    boot = command.index('-boot')
    check(command.count('-boot') == 1 and command[boot:boot+2] == ['-boot', 'd'],
          'expected optical boot')
    command = command.copy()
    command[boot + 1] = 'order=d,strict=on'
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

        pending = bytearray()
        firmware_count = 0
        guest_started = False

        def poll(final, firmware):
            nonlocal listener, deadline, complete, firmware_count, guest_started
            if firmware:
                check(not guest_started and not final, 'unexpected firmware phase')
                firmware_count = drain_firmware(peer, pending, firmware_count, note)
                return
            check(not pending, 'incomplete firmware record at kernel handoff')
            guest_started = True
            readable = bool(select.select([peer], [], [], 0)[0])
            if listener is None and readable:
                if deadline is None:
                    deadline = time.monotonic() + 30
                # Peek without consuming bytes or changing the listener's blocking mode.
                packet = peer.recv(132, socket.MSG_PEEK)
                check(packet, 'private socket closed before the first frame')
                size = int.from_bytes(packet[:4], 'big') if len(packet) >= 4 else None
                if size is None or (size == 128 and len(packet) < 132):
                    check(not final and time.monotonic() < deadline,
                          f'incomplete first packet {packet.hex()}')
                    return
                note(f'Private network first frame bytes={size} data={packet[4:4+size].hex()}')
                check(size == 128, 'unexpected first frame length')
                listener = subprocess.Popen([PEER], stdin=peer, stdout=peer, stderr=log)
            if listener is None:
                return
            if not complete:
                status = listener.poll()
                check(status in (None, 0), f'private peer exited with status {status}')
                check(log.tell() <= 4096, 'private peer log exceeded 4096 bytes')
                if status is None:
                    check(not final and time.monotonic() < deadline, 'private peer timed out')
                    return
                log.seek(0)
                validate_dialogue(log.read(4097).splitlines())
            check(not select.select([peer], [], [], 0)[0], 'unexpected trailing network traffic')
            if not complete:
                complete = True
                note(f'Private peer diagnostic {os.pread(log.fileno(), 4096, 0)!r}')
                note("Private network dialogue verified")

        failed = False

        def observe(*, firmware=False, final=False):
            nonlocal failed
            if failed:
                return
            try:
                poll(final, firmware)
            except (ValueError, OSError) as error:
                # A withdrawn desktop may have interrupted the exchange.
                # Preserve serial access and the ordinary clean export path.
                failed = True
                if listener is not None and listener.poll() is None:
                    listener.kill()
                diagnostic = os.pread(log.fileno(), 4096, 0)
                note(f"Private network check failed. {error}. Peer diagnostic {diagnostic!r}")

        try:
            yield process, observe
        finally:
            if listener is not None and listener.poll() is None:
                listener.kill()
                listener.wait(timeout=5)
