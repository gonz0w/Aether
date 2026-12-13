# SPDX-License-Identifier: BSD-2-Clause
"""Prepare, bind and reconcile one approved disposable-disk operation."""
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import struct
import subprocess
import sys
import tempfile

from deps import ROOT
import storage_inventory as inventory

OUT = ROOT / 'userland/build/claim233'
ISO = OUT / 'image/aether.iso'
LBA = 2048
LENGTH = 512
VALUE = 0xa5
OFFSET = LBA * 512
PLAN_BYTES = 144


def write_new(path, data):
    with open(path, 'xb', opener=inventory.open_direct) as stream:
        stream.write(data)
    path.chmod(0o400)


def read_fixed(path, count):
    with open(path, 'rb', opener=inventory.open_direct) as stream:
        inventory.identity(os.fstat(stream.fileno()))
        data = stream.read(count + 1)
    if len(data) != count:
        raise ValueError('Unexpected approval record size')
    return data


def make_plan(records, generation):
    snapshot, _ = inventory.describe(records, (1, 2), generation)
    return b'AECLM001' + snapshot + struct.pack('<QQIB3x', records[2][0], LBA, LENGTH, VALUE)


def verify_plan(plan, records, expected):
    if len(plan) != PLAN_BYTES or hashlib.sha256(plan).hexdigest() != expected:
        raise ValueError('Plan differs from the reviewed SHA-256')
    generation = int.from_bytes(plan[16:24], 'little')
    if not generation or plan != make_plan(records, generation):
        raise ValueError('Plan or target differs from the prepared bindings')


def prepare():
    inventory.prepare(OUT)
    records = json.loads((OUT / 'bindings.json').read_text())
    plan = make_plan(records, secrets.randbelow(2**64 - 1) + 1)
    write_new(OUT / 'snapshot.bin', plan[8:120])
    write_new(OUT / 'plan.bin', plan)
    print('Claim plan', json.dumps({
        'iso_sha256': records[0][-1], 'target_id': f'{records[2][0]:016x}',
        'target_bytes': records[2][1], 'lba': LBA, 'length': LENGTH, 'value': VALUE,
        'generation': f'{int.from_bytes(plan[16:24], "little"):016x}',
        'plan_sha256': hashlib.sha256(plan).hexdigest(),
    }))


def verify_blank(stream):
    """Compare every byte, including both sides of the one approved sector."""
    stream.seek(0)
    cursor = 0
    chunk_size = 1024 * 1024
    while cursor < inventory.BLANK_BYTES:
        count = min(chunk_size, inventory.BLANK_BYTES - cursor)
        expected = bytearray(count)
        start = max(cursor, OFFSET)
        end = min(cursor + count, OFFSET + LENGTH)
        if start < end:
            expected[start - cursor:end - cursor] = bytes([VALUE]) * (end - start)
        if stream.read(count) != expected:
            raise ValueError('Target differs inside or outside the approved sector')
        cursor += count
    if stream.read(1):
        raise ValueError('Target grew beyond the approved capacity')
    stream.seek(0)


def lock_target(stream):
    # Cooperating launchers reserve byte 0 for the entire claim lifetime.
    # Leave QEMU's own permission locks at offsets 100 and 200 intact.
    fcntl.lockf(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB, 1, 0, os.SEEK_SET)


def reconcile(files, before, out, boot_ok):
    result = {'boot_completed': boot_ok, 'state': 'reconciliation required'}
    try:
        after = inventory.observe(files)
        result['before'] = before
        result['after'] = after
        if after[:2] != before[:2]:
            raise ValueError('A protected medium changed')
        if after[2][:2] != before[2][:2]:
            raise ValueError('Target identity or capacity changed')
        if not boot_ok and after == before:
            result['state'] = 'media unchanged; guest failed'
            return
        verify_blank(files[2])
        result['state'] = 'exact approved contents' if boot_ok else 'effects verified; guest failed'
    except (OSError, ValueError) as error:
        result['error'] = str(error)
        raise
    finally:
        write_new(out / 'reconcile.json', (json.dumps(result) + '\n').encode())


def launch(boot, expected_iso_sha, expected_plan_sha):
    # Consuming the attempt precedes even validation. Nothing rearms it after
    # uncertainty, failed preflight or a stopped VM.
    out = OUT / 'run'
    out.mkdir(mode=0o700)
    plan = read_fixed(OUT / 'plan.bin', PLAN_BYTES)
    pinned = json.loads((OUT / 'bindings.json').read_text())
    verify_plan(plan, pinned, expected_plan_sha)
    if read_fixed(OUT / 'snapshot.bin', 112) != plan[8:120]:
        raise ValueError('Inventory differs from the approved plan')
    with ExitStack() as stack:
        files = inventory.open_media(stack, OUT)
        lock_target(files[2])
        before = inventory.observe(files)
        inventory.validate(before, expected_iso_sha)
        if before != pinned:
            raise ValueError('Prepared media replaced or edited')
        verify_plan(plan, before, expected_plan_sha)
        # Give QEMU run-private copies of the exact reviewed records.
        manifest = out / 'snapshot.bin'
        approved = out / 'plan.bin'
        write_new(manifest, plan[8:120])
        write_new(approved, plan)
        args, fds = inventory.media_args(stack, files, manifest, (1, 2))
        args.extend(['-fw_cfg', f'name=opt/org.aether/claim,file={approved}'])
        boot_ok = False
        try:
            boot(expected_iso_sha, False, out=out, iso=ISO, media=args, fds=fds, claim=True)
            boot_ok = True
        finally:
            reconcile(files, before, out, boot_ok)
    (out / 'passed').touch(exist_ok=False)


def check():
    inventory.check()
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp)
        paths = [out / name for name in ('iso', 'pool', 'blank')]
        paths[0].write_bytes(bytes(2048))
        paths[1].write_bytes(bytes(512))
        with paths[2].open('xb') as stream:
            stream.truncate(inventory.BLANK_BYTES)
        with ExitStack() as stack:
            files = [stack.enter_context(open(path, 'r+b')) for path in paths]
            before = inventory.observe(files)
            plan = make_plan(before, 1)
            digest = hashlib.sha256(plan).hexdigest()
            verify_plan(plan, before, digest)
            assert len(plan) == PLAN_BYTES and plan[8:16] == b'AEINV001'
            assert struct.unpack('<QQIB3x', plan[120:]) == (before[2][0], LBA, LENGTH, VALUE)
            for offset in (0, 16, 24, 120, 128, 136, 140, 143):
                changed = bytearray(plan)
                changed[offset] ^= 1
                try:
                    verify_plan(changed, before, hashlib.sha256(changed).hexdigest())
                except ValueError:
                    pass
                else:
                    raise AssertionError('Altered plan accepted')
            try:
                verify_plan(plan, before, '0' * 64)
            except ValueError:
                pass
            else:
                raise AssertionError('Unreviewed plan accepted')
            lock_target(files[2])
            # POSIX byte locks belong to processes. An independent process
            # must be able to take the two QEMU ranges but not our claim.
            subprocess.run([sys.executable, '-B', '-c', """
import errno, fcntl, sys
with open(sys.argv[1], 'r+b') as probe:
    flags = fcntl.LOCK_EX | fcntl.LOCK_NB
    for offset in (100, 200):
        fcntl.lockf(probe.fileno(), flags, 64, offset)
    try:
        fcntl.lockf(probe.fileno(), flags, 1, 0)
    except OSError as error:
        if error.errno not in (errno.EACCES, errno.EAGAIN):
            raise
    else:
        raise AssertionError('Competing claim accepted')
""", paths[2]], check=True, timeout=5)
            startup = out / 'startup-failed'
            startup.mkdir()
            reconcile(files, before, startup, False)
            assert json.loads((startup / 'reconcile.json').read_text())['state'] == 'media unchanged; guest failed'
            blank = files[2]
            blank.seek(OFFSET)
            blank.write(bytes([VALUE]) * LENGTH)
            blank.flush()
            verify_blank(blank)
            reconcile(files, before, out, True)
            assert json.loads((out / 'reconcile.json').read_text())['state'] == 'exact approved contents'
            failed = out / 'guest-failed'
            failed.mkdir()
            reconcile(files, before, failed, False)
            assert json.loads((failed / 'reconcile.json').read_text())['state'] == 'effects verified; guest failed'
            for at in (0, OFFSET - 1, OFFSET + LENGTH, inventory.BLANK_BYTES - 1):
                blank.seek(at)
                blank.write(b'!')
                blank.flush()
                try:
                    verify_blank(blank)
                except ValueError:
                    pass
                else:
                    raise AssertionError('Out-of-scope write accepted')
                blank.seek(at)
                blank.write(b'\0')
                blank.flush()
            protected = out / 'protected-changed'
            protected.mkdir()
            files[1].write(b'!')
            files[1].flush()
            try:
                reconcile(files, before, protected, True)
            except ValueError:
                pass
            else:
                raise AssertionError('Protected medium mutation accepted')
            receipt = json.loads((protected / 'reconcile.json').read_text())
            assert receipt['state'] == 'reconciliation required' and receipt['error'] == 'A protected medium changed'
            paths[2].rename(out / 'previous')
            paths[2].write_bytes(b'changed')
            try:
                inventory.observe(files)
            except ValueError:
                pass
            else:
                raise AssertionError('Replaced target accepted')
    print('Passed bound plan, competing lock, complete-media and replacement controls')
