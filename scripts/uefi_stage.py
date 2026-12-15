# SPDX-License-Identifier: BSD-2-Clause
"""One stopped, exclusively held QEMU backing. No device paths or mount operations."""
import fcntl
import hashlib
import json
import os
import re

from deps import ROOT
import storage_claim as claim
import storage_gpt as gpt
import storage_inventory as inventory
import storage_partition as partition
import storage_roots as roots

START = 2048 * 512
SIZE = 256 << 20
DISK_BYTES = gpt.DISK_BYTES
CHUNK = 1 << 20


def admission(media, cold_pin, selected):
    """Walk the pinned cold receipt back to the creation and both confirmed stops."""
    if not re.fullmatch('[0-9a-f]{64}', cold_pin):
        raise ValueError('Missing cold verification pin')
    cold = roots.checked_json(media / 'cold-run/result.json', cold_pin)
    review = roots.checked_json(media / 'cold-review.json', cold['review_sha256'])
    created = roots.checked_json(media / 'run/result.json', review['creation_receipt_sha256'])
    exported = roots.checked_json(media / 'run/reconcile.json', review['reconciliation_sha256'])
    final = roots.checked_json(media / 'cold-run/reconcile.json')
    records = cold['after']
    guids = bytes.fromhex(selected['gpt_guids'])
    partition.verify_export(created, exported, records, guids)
    plan = claim.read_fixed(media / 'cold-plan.bin', partition.PLAN_BYTES)
    partition.verify_plan(plan, records, cold['plan_sha256'], readonly=True)
    record_pin = selected['installation']['record_sha256']
    installation = roots.match_installation(cold, created, record_pin, published=True)
    if (selected['schema'] != 'aether-esp-installed-v1' or selected['runtime'] != 'installed'
            or selected['esp_first_lba'] * 512 != START or selected['esp_bytes'] != SIZE
            or selected['installed']['backing'] != records[2][0]
            or installation != selected['installation'] or 'first_boot_sha256' not in installation
            or review['installation'] != installation or review['records'] != records
            or review['role'] != 'root-read' or cold['role'] != 'root-read' or cold['success'] is not True
            or cold['installation_state'] != 'verified' or cold['first_boot_state'] != 'prepared'
            or cold['cleanup_phases'] != 7 or created['cleanup_phases'] != 7
            or plan[120:168] != guids or cold['iso_sha256'] != review['iso_sha256']
            or cold['iso_sha256'] != records[0][4] or cold['plan_sha256'] != review['plan_sha256']
            or cold['plan_sha256'] != final['plan_sha256']
            or final['state'] != 'all media unchanged; launch stopped' or final['stopped'] is not True
            or final['before'] != records or final['after'] != records
            or any(cold[key] != created[key] or cold[key] != selected[key]
                   for key in ('pool_guid', 'leaf_guid', 'gpt_guids'))):
        raise ValueError('Inconsistent installed selection or stopped media')
    for directory in ('run', 'cold-run'):
        stop = roots.checked_json(media / directory / 'stop.json')
        if stop['stopped'] is not True or stop['qemu_exit'] not in (0, -15):
            raise ValueError('Unconfirmed guest stop')
    return records[2], plan


def read_at(stream, offset, length):
    if stream.seek(offset) != offset:
        raise OSError('Unexpected stream position')
    data = stream.read(length)
    if len(data) != length:
        raise OSError('Incomplete media read')
    return data


def protected(disk):
    result = hashlib.sha256()
    for begin, end in ((0, START), (START + SIZE, DISK_BYTES)):
        for pos in range(begin, end, CHUNK):
            result.update(read_at(disk, pos, min(CHUNK, end - pos)))
    return result.hexdigest()


def write_at(disk, offset, data):
    if offset < 0 or offset + len(data) > SIZE or disk.seek(START + offset) != START + offset:
        raise ValueError('Outside the approved EFI extent')
    if disk.write(data) != len(data):
        raise OSError('Incomplete EFI write')


def apply(disk, preview, preview_pin):
    """Locked streams only. No retry on a short transfer or an uncertain flush."""
    if disk.seek(0, os.SEEK_END) != DISK_BYTES or preview.seek(0, os.SEEK_END) != SIZE:
        raise ValueError('Wrong backing or preview size')
    before = protected(disk)
    digest = hashlib.sha256()
    chunks = []
    for offset in range(0, SIZE, CHUNK):
        if read_at(disk, START + offset, CHUNK) != bytes(CHUNK):
            raise ValueError('Expected an empty EFI partition')
        data = read_at(preview, offset, CHUNK)
        digest.update(data)
        chunks.append(hashlib.sha256(data).digest())
    if digest.hexdigest() != preview_pin:
        raise ValueError('Preview changed before staging')

    # Bind each transfer to the bytes verified above. Leave the primary
    # boot sector blank until the rest has been flushed. This is not atomic.
    for index, expected in enumerate(chunks):
        offset = index * CHUNK
        data = read_at(preview, offset, CHUNK)
        if hashlib.sha256(data).digest() != expected:
            raise ValueError('Preview changed during staging')
        if index == 0:
            primary = data[:512]
            write_at(disk, 512, data[512:])
        else:
            write_at(disk, offset, data)
    disk.flush()
    os.fsync(disk.fileno())
    write_at(disk, 0, primary)
    disk.flush()
    os.fsync(disk.fileno())

    for index, expected in enumerate(chunks):
        data = read_at(disk, START + index * CHUNK, CHUNK)
        if hashlib.sha256(data).digest() != expected:
            raise ValueError('EFI readback mismatch')
    if protected(disk) != before:
        raise ValueError('Protected bytes changed')
    return before


def save(path, value):
    with open(path, 'xb', opener=inventory.open_direct) as stream:
        stream.write((json.dumps(value, indent=2) + '\n').encode())
        stream.flush()
        os.fsync(stream.fileno())


def stage(media, cold_pin, selected, selection_pin, preview_path, preview_pin):
    media = media.absolute()
    if (media.parent != ROOT / 'userland/build' or media.resolve(strict=True) != media
            or not media.is_dir() or media.stat().st_mode & 0o077):
        raise ValueError('Expected a private disposable media directory')
    before, plan = admission(media, cold_pin, selected)
    path = media / 'blank.raw'
    if inventory.identity(path.lstat()) != before[:4]:
        raise ValueError('Target identity changed')
    attempt = media / 'esp-stage'
    receipt = dict(cold_receipt_sha256=cold_pin, selection_sha256=selection_pin,
                   preview_sha256=preview_pin, before=before, first_lba=START // 512, bytes=SIZE)
    with open(preview_path, 'rb', buffering=0, opener=inventory.open_direct) as preview:
        inventory.identity(os.fstat(preview.fileno()))
        fcntl.lockf(preview, fcntl.LOCK_SH | fcntl.LOCK_NB)
        # Keep one descriptor from observation through readback. A second
        # open/close of this inode can drop process-owned record locks.
        with open(path, 'r+b', buffering=0, opener=inventory.open_direct) as disk:
            fcntl.lockf(disk, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if inventory.observe([disk])[0] != before:
                raise ValueError('Stopped target changed')
            partition.verify_metadata(disk, plan)
            attempt.mkdir(mode=0o700)
            save(attempt / 'attempt.json', receipt)
            receipt['protected_sha256'] = apply(disk, preview, preview_pin)
            after = inventory.observe([disk])[0]
            if after[:2] != before[:2]:
                raise ValueError('Target replaced during staging')
            receipt.update(after=after, state='staged and verified')
    # Publish only after readback and successful descriptor close. Anything
    # else leaves the attempt directory consumed and requires reconciliation.
    save(attempt / 'result.tmp', receipt)
    os.rename(attempt / 'result.tmp', attempt / 'result.json')
    return roots.digest(attempt / 'result.json')
