# SPDX-License-Identifier: BSD-2-Clause
"""Trusted fixture and independent whole-media GPT check for the ABI22 profile."""
from contextlib import ExitStack
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import struct
import tempfile
import uuid
import zlib

from deps import ROOT
import storage_claim as claim
import storage_inventory as inventory

OUT = ROOT / 'userland/build/gpt234'
ISO = OUT / 'image/aether.iso'
SECTOR = 512
SECTORS = 1048576
DISK_BYTES = SECTOR * SECTORS
FIRST_USABLE = 34
LAST_USABLE = SECTORS - 34
BACKUP_ARRAY = SECTORS - 33
WRITE_LBAS = (BACKUP_ARRAY, SECTORS - 1, 2, 1, 0)
PLAN_BYTES = 2728
ESP = uuid.UUID('c12a7328-f81f-11d2-ba4b-00a0c93ec93b').bytes_le
ZFS = uuid.UUID('6a898cc3-1dd2-11b2-99a6-080020736631').bytes_le
PARTITIONS = ((ESP, 2048, 526335, 'EFI'), (ZFS, 526336, 1046527, 'ZFS'))
HEADER = struct.Struct('<8sIIIIQQQQ16sQIII')


def validate_guids(guids):
    guids = bytes(guids)
    if len(guids) != 48:
        raise ValueError('Expected three GUIDs')
    values = [uuid.UUID(bytes_le=guids[i:i + 16]) for i in range(0, 48, 16)]
    if len(set(values)) != 3 or any(value.version != 4 or value.variant != uuid.RFC_4122 for value in values):
        raise ValueError('Expected three distinct UUID4 identifiers')
    return values


def metadata(guids):
    validate_guids(guids)
    entries = bytearray(128 * 128)
    for i, (kind, first, last, name) in enumerate(PARTITIONS):
        struct.pack_into('<16s16sQQQ72s', entries, i * 128, kind,
                         guids[(i + 1) * 16:(i + 2) * 16], first, last, 0, name.encode('utf-16le'))
    entries_crc = zlib.crc32(entries)

    def header(current, alternate, table):
        result = bytearray(SECTOR)
        HEADER.pack_into(result, 0, b'EFI PART', 0x10000, HEADER.size, 0, 0,
                         current, alternate, FIRST_USABLE, LAST_USABLE,
                         guids[:16], table, 128, 128, entries_crc)
        struct.pack_into('<I', result, 16, zlib.crc32(result[:HEADER.size]))
        return bytes(result)

    pmbr = bytearray(SECTOR)
    struct.pack_into('<B3sB3sII', pmbr, 446, 0, b'\0\2\0', 0xee,
                     bytes.fromhex('450441'), 1, SECTORS - 1)
    pmbr[510:512] = b'\x55\xaa'
    return (bytes(entries[:SECTOR]) + header(SECTORS - 1, 1, BACKUP_ARRAY)
            + bytes(entries[:SECTOR]) + header(1, SECTORS - 1, 2) + bytes(pmbr))


def make_plan(records, generation, guids):
    snapshot, _ = inventory.describe(records, (1, 2), generation)
    return b'AEGPT001' + snapshot + guids + metadata(guids)


def verify_plan(plan, records, expected):
    if len(plan) != PLAN_BYTES or hashlib.sha256(plan).hexdigest() != expected:
        raise ValueError('GPT plan differs from the reviewed SHA-256')
    generation = int.from_bytes(plan[16:24], 'little')
    if not generation or plan != make_plan(records, generation, plan[120:168]):
        raise ValueError('GPT plan differs from prepared identity or geometry')
    if records[2][1] != DISK_BYTES:
        raise ValueError('Unsupported GPT target capacity')


def prepare():
    inventory.prepare(OUT, DISK_BYTES)
    records = json.loads((OUT / 'bindings.json').read_text())
    prepare_plan(OUT, records)


def prepare_plan(directory, records):
    guids = b''.join(uuid.uuid4().bytes_le for _ in range(3))
    plan = make_plan(records, secrets.randbelow(2**64 - 1) + 1, guids)
    for name, data in (('snapshot.bin', plan[8:120]), ('guids.bin', guids), ('plan.bin', plan)):
        claim.write_new(directory / name, data)
    print('GPT plan', json.dumps({
        'iso_sha256': records[0][-1], 'target_id': f'{records[2][0]:016x}',
        'generation': f'{int.from_bytes(plan[16:24], "little"):016x}',
        'plan_sha256': hashlib.sha256(plan).hexdigest(), 'target_bytes': DISK_BYTES,
        'write_lbas': WRITE_LBAS, 'partition_guids': [str(value) for value in validate_guids(guids)[1:]],
        'partitions': [[first, last] for _, first, last, _ in PARTITIONS],
    }))


def read_sector(stream, lba, count=1):
    stream.seek(lba * SECTOR)
    result = stream.read(count * SECTOR)
    if len(result) != count * SECTOR:
        raise ValueError('Truncated GPT metadata')
    return result


def decode_header(raw, lba, guids):
    fields = HEADER.unpack_from(raw)
    signature, revision, size, crc, reserved, current, alternate, first, last, disk, table, count, width, entries_crc = fields
    if (signature != b'EFI PART' or revision != 0x10000 or size != 92 or reserved
            or current != lba or alternate != (SECTORS - 1 if lba == 1 else 1)
            or first != FIRST_USABLE or last != LAST_USABLE or disk != guids[:16]
            or table != (2 if lba == 1 else BACKUP_ARRAY) or count != 128 or width != 128
            or any(raw[92:])):
        raise ValueError('Unsupported or inconsistent GPT header')
    check = bytearray(raw[:size])
    check[16:20] = bytes(4)
    if zlib.crc32(check) != crc:
        raise ValueError('GPT header checksum mismatch')
    return table, entries_crc


def decode_entries(raw, crc, guids):
    if len(raw) != 16384 or zlib.crc32(raw) != crc:
        raise ValueError('GPT array checksum mismatch')
    refs = []
    for i, expected in enumerate(PARTITIONS):
        kind, first, last, name = expected
        actual = struct.unpack_from('<16s16sQQQ72s', raw, i * 128)
        if actual != (kind, guids[(i + 1) * 16:(i + 2) * 16], first, last, 0,
                      name.encode('utf-16le').ljust(72, b'\0')):
            raise ValueError('Unexpected partition type, GUID, extent or name')
        refs.append({'guid': str(uuid.UUID(bytes_le=actual[1])), 'first_lba': first, 'last_lba': last})
    if any(raw[256:]):
        raise ValueError('Unexpected extra partition or array data')
    return refs


def verify_disk(stream, plan):
    guids = plan[120:168]
    validate_guids(guids)
    # Parse the on-disk structures independently, including full arrays.
    refs = None
    arrays = []
    for lba in (1, SECTORS - 1):
        table, crc = decode_header(read_sector(stream, lba), lba, guids)
        array = read_sector(stream, table, 32)
        current = decode_entries(array, crc, guids)
        if refs is not None and current != refs:
            raise ValueError('GPT copies disagree')
        refs = current
        arrays.append(array)
    if arrays[0] != arrays[1]:
        raise ValueError('GPT partition arrays disagree')
    pmbr = read_sector(stream, 0)
    if (any(pmbr[:446]) or pmbr[446:462] != struct.pack('<B3sB3sII', 0, b'\0\2\0', 0xee,
            bytes.fromhex('450441'), 1, SECTORS - 1) or any(pmbr[462:510]) or pmbr[510:] != b'\x55\xaa'):
        raise ValueError('Invalid protective MBR')
    return {'target_sha256': verify_contents(stream, plan[168:]), 'partitions': refs}


def verify_contents(stream, metadata):
    # Check every other sector against the original all-zero target.
    if len(metadata) != 512 * len(WRITE_LBAS):
        raise ValueError('Unexpected metadata length')
    stream.seek(0)
    hashed = hashlib.sha256()
    cursor = 0
    while cursor < DISK_BYTES:
        expected = bytearray(min(1024 * 1024, DISK_BYTES - cursor))
        for index, lba in enumerate(WRITE_LBAS):
            start = lba * SECTOR - cursor
            if 0 <= start < len(expected):
                expected[start:start + SECTOR] = metadata[index * SECTOR:(index + 1) * SECTOR]
        actual = stream.read(len(expected))
        if actual != expected:
            raise ValueError('Target changed outside or inside approved GPT metadata')
        hashed.update(actual)
        cursor += len(actual)
    if stream.read(1):
        raise ValueError('Target grew beyond its approved capacity')
    stream.seek(0)
    return hashed.hexdigest()


def inspect_disk(stream, plan):
    """Read only. Never repair or select one GPT copy as an automatic winner."""
    try:
        result = verify_disk(stream, plan)
        return {'state': 'exact approved GPT', **result}
    except (OSError, ValueError) as error:
        return {'state': 'partial or unknown', 'error': str(error)}


def reconcile(files, before, out, plan, boot_ok):
    result = {'boot_completed': boot_ok, 'state': 'reconciliation required'}
    try:
        after = inventory.observe(files)
        result.update(before=before, after=after)
        if after[:2] != before[:2]:
            raise ValueError('A protected medium changed')
        if after[2][:2] != before[2][:2]:
            raise ValueError('GPT target identity or capacity changed')
        if not boot_ok and after == before:
            result['state'] = 'media unchanged; guest failed'
            return
        result.update(inspect_disk(files[2], plan))
        if result['state'] != 'exact approved GPT':
            raise RuntimeError('Partial or unknown GPT. Stop and run gpt inspect before recovery. '
                               + result['error'])
        if not boot_ok:
            result['state'] = 'GPT verified; guest failed'
    except (OSError, ValueError) as error:
        result['error'] = str(error)
        raise
    finally:
        claim.write_new(out / 'reconcile.json', (json.dumps(result) + '\n').encode())


def launch(boot, expected_iso_sha, expected_plan_sha, *, preview=False, directory=OUT,
           media=None, reviewed=None):
    out = directory / 'run'
    out.mkdir(mode=0o700)
    iso = directory / 'image/aether.iso'
    plan = claim.read_fixed(directory / 'plan.bin', PLAN_BYTES)
    pinned = json.loads((directory / 'bindings.json').read_text())
    if reviewed is not None and pinned != reviewed:
        raise ValueError('GPT bindings differ from the confirmed inventory')
    verify_plan(plan, pinned, expected_plan_sha)
    if (claim.read_fixed(directory / 'snapshot.bin', 112) != plan[8:120]
            or claim.read_fixed(directory / 'guids.bin', 48) != plan[120:168]):
        raise ValueError('GPT inspection inputs differ from the reviewed plan')
    with ExitStack() as stack:
        files = inventory.open_media(stack, media or directory, iso=iso)
        claim.lock_target(files[2])
        before = inventory.observe(files)
        inventory.validate(before, expected_iso_sha, DISK_BYTES)
        if before != pinned:
            raise ValueError('Prepared GPT media replaced or edited')
        verify_plan(plan, before, expected_plan_sha)
        for name, data in (('snapshot.bin', plan[8:120]), ('guids.bin', plan[120:168]), ('plan.bin', plan)):
            claim.write_new(out / name, data)
        args, fds = inventory.media_args(stack, files, out / 'snapshot.bin', (1, 2))
        args.extend(['-fw_cfg', f'name=opt/org.aether/gpt,file={out / "guids.bin"}'])
        if not preview:
            args.extend(['-fw_cfg', f'name=opt/org.aether/claim,file={out / "plan.bin"}'])
        boot_ok = False
        try:
            options = {'gpt_preview': True} if preview else {}
            boot(expected_iso_sha, False, out=out, iso=iso, media=args, fds=fds, gpt=plan, **options)
            boot_ok = True
        finally:
            if preview:
                after = inventory.observe(files)
                receipt = {'boot_completed': boot_ok, 'before': before, 'after': after,
                           'state': 'preview unchanged' if after == before else 'preview media changed'}
                claim.write_new(out / 'reconcile.json', (json.dumps(receipt) + '\n').encode())
                if after != before:
                    raise ValueError('Preview changed media')
            else:
                reconcile(files, before, out, plan, boot_ok)
    (out / 'passed').touch(exist_ok=False)


def inspect():
    """Inspect only the prepared private target after a stopped experiment."""
    plan = claim.read_fixed(OUT / 'plan.bin', PLAN_BYTES)
    pinned = json.loads((OUT / 'bindings.json').read_text())
    verify_plan(plan, pinned, hashlib.sha256(plan).hexdigest())
    with ExitStack() as stack:
        paths = (ISO, OUT / 'namespace-pool.img', OUT / 'blank.raw')
        files = [stack.enter_context(open(path, 'rb', opener=inventory.open_direct)) for path in paths]
        fcntl.lockf(files[2].fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB, 1, 0, os.SEEK_SET)
        after = inventory.observe(files)
        if after[:2] != pinned[:2] or after[2][:2] != pinned[2][:2]:
            raise ValueError('Prepared media changed identity, capacity or protected contents')
        result = inspect_disk(files[2], plan)
        if after == pinned:
            result = {'state': 'blank and unchanged'}
    print(json.dumps(result))
    return result


def check():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        path = root / 'target'
        with path.open('xb') as stream:
            stream.truncate(DISK_BYTES)
        guids = b''.join(uuid.uuid4().bytes_le for _ in range(3))
        records = [[1, 2048, 0, 0, 'iso'], [2, 1024 * 1024 * 1024, 0, 0, 'pool'],
                   [3, DISK_BYTES, 0, 0, 'blank']]
        plan = make_plan(records, 1, guids)
        verify_plan(plan, records, hashlib.sha256(plan).hexdigest())
        for at in (0, 16, 24, 120, 128, 167, 168, 680, 2200):
            changed = bytearray(plan)
            changed[at] ^= 1
            try:
                verify_plan(changed, records, hashlib.sha256(changed).hexdigest())
            except ValueError:
                pass
            else:
                # GUID bytes may change into another valid UUID4. The outer
                # reviewed digest must still reject that modified proposal.
                try:
                    verify_plan(changed, records, hashlib.sha256(plan).hexdigest())
                except ValueError:
                    pass
                else:
                    raise AssertionError('Changed plan accepted')
        protected = [root / 'iso', root / 'pool']
        for item in protected:
            item.write_bytes(bytes(2048))
        with ExitStack() as stack:
            files = [stack.enter_context(item.open('r+b')) for item in (*protected, path)]
            before = inventory.observe(files)
            startup = root / 'startup'
            startup.mkdir()
            reconcile(files, before, startup, plan, False)
            assert json.loads((startup / 'reconcile.json').read_text())['state'] == 'media unchanged; guest failed'
            stream = files[2]
            assert inspect_disk(stream, plan)['state'] == 'partial or unknown'
            for count, lba in enumerate(WRITE_LBAS, 1):
                stream.seek(lba * SECTOR)
                stream.write(plan[168 + (count - 1) * SECTOR:168 + count * SECTOR])
                stream.flush()
                state = inspect_disk(stream, plan)['state']
                assert state == ('exact approved GPT' if count == 5 else 'partial or unknown')
            for offset in (16 + SECTOR, 2 * SECTOR + 127, (SECTORS - 1) * SECTOR + 20,
                           (BACKUP_ARRAY + 31) * SECTOR, 1048576, DISK_BYTES - 1):
                stream.seek(offset)
                old = stream.read(1)
                stream.seek(offset)
                stream.write(bytes([old[0] ^ 1]))
                stream.flush()
                assert inspect_disk(stream, plan)['state'] == 'partial or unknown'
                stream.seek(offset)
                stream.write(old)
                stream.flush()
            assert inspect_disk(stream, plan)['state'] == 'exact approved GPT'
            done = root / 'done'
            done.mkdir()
            reconcile(files, before, done, plan, True)
            result = json.loads((done / 'reconcile.json').read_text())
            assert result['state'] == 'exact approved GPT' and result['boot_completed']
            failed = root / 'guest-failed'
            failed.mkdir()
            reconcile(files, before, failed, plan, False)
            assert json.loads((failed / 'reconcile.json').read_text())['state'] == 'GPT verified; guest failed'
            files[0].write(b'!')
            files[0].flush()
            changed = root / 'protected-changed'
            changed.mkdir()
            try:
                reconcile(files, before, changed, plan, True)
            except ValueError:
                pass
            else:
                raise AssertionError('Protected medium change accepted')
            assert json.loads((changed / 'reconcile.json').read_text())['state'] == 'reconciliation required'
    print('Passed GPT plan binding, checksum, interruption and full-media controls')
