# SPDX-License-Identifier: BSD-2-Clause
"""Trusted, single-use descriptor handoff for the fixed creation partition."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import uuid

import storage_claim as claim
import storage_gpt as gpt
import storage_inventory as inventory

PLAN_BYTES = 2728
FIRST = 526336
COUNT = 520192


def validate_records(records, iso_sha=None):
    if not isinstance(records, (list, tuple)) or len(records) != 3:
        raise ValueError('Expected live ISO, protected pool and target bindings')
    ids = []
    for record in records:
        if (not isinstance(record, (list, tuple)) or len(record) != 5
                or any(type(value) is not int or not 0 <= value < 2**64 for value in record[:4])
                or not isinstance(record[4], str) or not re.fullmatch('[0-9a-f]{64}', record[4])):
            raise ValueError('Invalid media binding')
        ids.append(record[0])
    if 0 in ids or len(set(ids)) != 3:
        raise ValueError('Ambiguous backing identities')
    iso, seed, target = records
    if (not iso[1] or iso[1] % 2048 or (iso_sha is not None and iso[4] != iso_sha)
            or seed[1] != inventory.FIXTURE_BYTES or seed[4] != inventory.FIXTURE_IMAGE_SHA256
            or target[1] != gpt.DISK_BYTES):
        raise ValueError('Unverified live, seed or target binding')


def make_plan(records, generation, guids, *, readonly=False):
    validate_records(records)
    if type(generation) is not int or not 0 < generation < 2**64:
        raise ValueError('Expected a fresh nonzero launch generation')
    guids = bytes(guids)
    gpt.validate_guids(guids)
    snapshot = bytearray(inventory.describe(records, (1, 2), generation)[0])
    snapshot[104:112] = bytes([6, 8, 2, 0, 0, 0, 0, 0])
    return (b'AEZFR001' if readonly else b'AEZFS001') + bytes(snapshot) + guids + gpt.metadata(guids)


def verify_plan(plan, records, expected, *, readonly=False):
    if (not isinstance(plan, bytes) or len(plan) != PLAN_BYTES
            or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected)
            or hashlib.sha256(plan).hexdigest() != expected):
        raise ValueError('Partition plan differs from the reviewed SHA-256')
    generation = int.from_bytes(plan[16:24], 'little')
    if plan != make_plan(records, generation, plan[120:168], readonly=readonly):
        raise ValueError('Partition plan differs from reviewed identity or geometry')


def protected_digest(stream):
    """Hash every byte outside the selected partition, with bounded storage."""
    result = hashlib.sha256()
    for start, end in ((0, FIRST * 512), ((FIRST + COUNT) * 512, gpt.DISK_BYTES)):
        stream.seek(start)
        while start < end:
            count = min(1024 * 1024, end - start)
            data = stream.read(count)
            if len(data) != count:
                raise ValueError('Truncated protected disk range')
            result.update(data)
            start += count
    stream.seek(0)
    return result.hexdigest()


@dataclass
class Handoff:
    args: list
    fds: tuple
    stopped: bool = False

    def confirm_stopped(self):
        """The trusted launcher calls only after its child has been reaped."""
        self.stopped = True


@contextmanager
def handoff(media_root, run_dir, reviewed, plan, iso_sha, plan_sha):
    """Hold the lock and verified descriptors through one stopped launch.

    The caller supplies independently reviewed bindings and digests, controls
    both directories and excludes hotplug and outside writers. It must run its
    subprocess inside this context, stop and reap it in a finally clause, then
    call confirm_stopped(). No subprocess is started here. Any exception or
    missing stop requires inspection, never reuse of this run directory.
    """
    media_root, run_dir = Path(media_root), Path(run_dir)
    if run_dir != media_root / 'run':
        raise ValueError('Expected the single run directory for these media')
    run_dir.mkdir(mode=0o700)
    if not isinstance(iso_sha, str) or not re.fullmatch('[0-9a-f]{64}', iso_sha):
        raise ValueError('Expected the independently reviewed ISO SHA-256')
    validate_records(reviewed, iso_sha)
    verify_plan(plan, reviewed, plan_sha)
    with ExitStack() as stack:
        files = inventory.open_media(stack, media_root)
        claim.lock_target(files[2])
        before = inventory.observe(files)
        if before != reviewed:
            raise ValueError('Reviewed media were replaced or edited')
        validate_records(before, iso_sha)
        verify_plan(plan, before, plan_sha)
        # This checks both full GPT copies and the whole initially blank disk.
        checked = gpt.verify_disk(files[2], plan)
        if checked['target_sha256'] != before[2][4]:
            raise ValueError('Target changed during partition validation')
        protected = protected_digest(files[2])
        claim.write_new(run_dir / 'snapshot.bin', plan[8:120])
        claim.write_new(run_dir / 'roots.bin', plan)
        args, fds = inventory.media_args(stack, files, run_dir / 'snapshot.bin', (1, 2))
        args.extend(['-fw_cfg', f'name=opt/org.aether/roots,file={run_dir / "roots.bin"}'])
        bound = Handoff(args, fds)
        receipt = {'state': 'reconciliation required', 'stopped': False,
                   'plan_sha256': plan_sha, 'protected_sha256': protected, 'before': before}
        try:
            yield bound
        finally:
            try:
                receipt['stopped'] = bound.stopped
                after = inventory.observe(files)
                receipt['after'] = after
                if after[:2] != before[:2] or after[2][:2] != before[2][:2]:
                    raise ValueError('Protected medium or target identity changed')
                if protected_digest(files[2]) != protected:
                    raise ValueError('Disk changed outside the selected partition')
                if not bound.stopped:
                    raise RuntimeError('Launch stop unconfirmed; inspect before recovery')
                receipt['state'] = 'protected media unchanged; launch stopped'
            except (OSError, ValueError, RuntimeError) as error:
                receipt['error'] = str(error)
                raise
            finally:
                claim.write_new(run_dir / 'reconcile.json', (json.dumps(receipt) + '\n').encode())


def verify_metadata(stream, plan):
    """Check both canonical GPT copies while allowing populated partition data."""
    for index, lba in enumerate(gpt.WRITE_LBAS):
        if gpt.read_sector(stream, lba) != plan[168 + index * 512:168 + (index + 1) * 512]:
            raise ValueError('GPT metadata changed after creation')
        if index in (0, 2) and any(gpt.read_sector(stream, lba + 1, 31)):
            raise ValueError('GPT array tail changed after creation')


def cold_media(stack, media_root, manifest):
    return readonly_media(stack, media_root, manifest, media_root / 'cold-image/aether.iso')


def readonly_media(stack, media_root, manifest, iso):
    """Hold a writable lock handle, inheriting only read-only media descriptors."""
    lock = stack.enter_context(open(media_root / 'blank.raw', 'r+b', opener=inventory.open_direct))
    claim.lock_target(lock)
    files = [stack.enter_context(open(path, 'rb', opener=inventory.open_direct)) for path in (
        iso, media_root / 'namespace-pool.img', media_root / 'blank.raw')]
    if inventory.identity(os.fstat(lock.fileno())) != inventory.identity(os.fstat(files[2].fileno())):
        raise ValueError('Target replaced during read-only descriptor binding')
    fds = tuple(file.fileno() for file in files)
    args = []
    for index, fd in enumerate(fds, 1):
        args.extend(['-add-fd', f'fd={fd},set={index}'])
    args.extend(['-drive', 'if=ide,media=cdrom,format=raw,readonly=on,file=/dev/fdset/1',
                 '-fw_cfg', f'name=opt/org.aether/storage,file={manifest}'])
    for slot, index in ((5, 2), (6, 3)):
        args.extend(['-drive', f'if=none,id=d{slot},format=raw,readonly=on,file=/dev/fdset/{index}',
                     '-device', f'virtio-blk-pci,drive=d{slot},addr=0x{slot},disable-modern=on,'
                     'logical_block_size=512,physical_block_size=512'])
    return files, args, fds


def verify_export(receipt, reconciliation, records, guids):
    """Bind cold admission to a successful creation and its stopped media view."""
    if not isinstance(receipt, dict) or not isinstance(reconciliation, dict):
        raise ValueError('Expected a creation result and stopped reconciliation')
    validate_records(records)
    validate_records(receipt.get('after'))
    if (receipt.get('role') != 'root-create' or receipt.get('success') is not True
            or type(receipt.get('pool_guid')) is not int or not 0 < receipt['pool_guid'] < 2**64
            or type(receipt.get('leaf_guid')) is not int or not 0 < receipt['leaf_guid'] < 2**64
            or receipt['pool_guid'] == receipt['leaf_guid']
            or receipt.get('gpt_guids') != bytes(guids).hex()
            or reconciliation.get('state') != 'protected media unchanged; launch stopped'
            or reconciliation.get('stopped') is not True
            or receipt.get('after') != reconciliation.get('after')
            or receipt['after'][1:] != records[1:]):
        raise ValueError('Cold import requires the exact successfully exported and stopped disk')
    if not re.fullmatch('[0-9a-f]{64}', reconciliation.get('protected_sha256', '')):
        raise ValueError('Missing protected-range creation digest')


@contextmanager
def cold_handoff(media_root, reviewed, plan, iso_sha, plan_sha, receipt, reconciliation):
    """One read-only boot over the exact verified creation backing and contents."""
    media_root = Path(media_root)
    out = media_root / 'cold-run'
    out.mkdir(mode=0o700)
    validate_records(reviewed, iso_sha)
    verify_plan(plan, reviewed, plan_sha, readonly=True)
    verify_export(receipt, reconciliation, reviewed, plan[120:168])
    with ExitStack() as stack:
        files, args, fds = cold_media(stack, media_root, out / 'snapshot.bin')
        before = inventory.observe(files)
        if before != reviewed:
            raise ValueError('Cold media differs from the reviewed export')
        verify_metadata(files[2], plan)
        if protected_digest(files[2]) != reconciliation['protected_sha256']:
            raise ValueError('Protected bytes differ from creation')
        claim.write_new(out / 'snapshot.bin', plan[8:120])
        claim.write_new(out / 'roots.bin', plan)
        args.extend(['-fw_cfg', f'name=opt/org.aether/roots,file={out / "roots.bin"}'])
        bound = Handoff(args, fds)
        result = {'state': 'reconciliation required', 'stopped': False,
                  'plan_sha256': plan_sha, 'before': before}
        try:
            yield bound
        finally:
            try:
                result['stopped'] = bound.stopped
                result['after'] = inventory.observe(files)
                if result['after'] != before:
                    raise ValueError('Media changed during read-only import')
                if not bound.stopped:
                    raise RuntimeError('Cold launch stop unconfirmed; inspect before recovery')
                result['state'] = 'all media unchanged; launch stopped'
            except (OSError, ValueError, RuntimeError) as error:
                result['error'] = str(error)
                raise
            finally:
                claim.write_new(out / 'reconcile.json', (json.dumps(result) + '\n').encode())


INSPECTION = inventory.ROOT / 'userland/build/partition530'
REJECTIONS = INSPECTION.with_name('partition530-rejections')
CASES = ('match', 'missing', 'stale', 'backing', 'guid', 'roles', 'cold', 'extent',
         'blank', 'primary', 'backup')


def observation(case, snapshot, creation):
    # Mutate only the inert firmware observation, never the approved source.
    if case not in CASES:
        raise ValueError('Unknown inspection case')
    if case == 'missing':
        return None
    record = bytearray(creation)
    if case == 'stale':
        record[16:24] = snapshot[8:16]
    elif case == 'backing':
        record[88] ^= 1
    elif case == 'guid':
        record[152] ^= 1
        record[168:] = gpt.metadata(bytes(record[120:168]))
    elif case == 'roles':
        record[24:32], record[56:64] = record[56:64], record[24:32]
    elif case == 'cold':
        record[:8] = b'AEZFR001'
    elif case == 'extent':
        # First LBA of entry two in each copy of the partition array.
        for offset in (168 + 128 + 32, 168 + 1024 + 128 + 32):
            record[offset] ^= 1
    return bytes(record)


def fixture_metadata(case, guids):
    data = bytearray(gpt.metadata(guids))
    if case == 'blank':
        return bytes(len(data))
    if case in ('primary', 'backup'):
        data[1536 if case == 'primary' else 512] ^= 1
    return bytes(data)


def target_digest(stream, creation, case):
    if case in ('blank', 'primary', 'backup'):
        return gpt.verify_contents(stream, fixture_metadata(case, creation[120:168]))
    return gpt.verify_disk(stream, creation)['target_sha256']



def inspection_snapshot(records, generation):
    if type(generation) is not int or not 0 < generation < 2**64:
        raise ValueError('Expected a fresh inspection generation')
    raw, _ = inventory.describe(records, (1, 2), generation)
    return raw[:104] + bytes([6, 9, 2, 0, 0, 0, 0, 0])


def inspection_review(records, snapshot, creation, case=None):
    validate_records(records)
    generation = int.from_bytes(snapshot[8:16], 'little')
    if snapshot != inspection_snapshot(records, generation) or snapshot[8:16] == creation[16:24]:
        raise ValueError('Invalid inspection roles or reused generation')
    pin = hashlib.sha256(creation).hexdigest()
    verify_plan(creation, records, pin)
    review = dict(media=records, creation_sha256=pin, inspection_sha256=hashlib.sha256(snapshot).hexdigest())
    if case is not None:
        payload = observation(case, snapshot, creation)
        review.update(case=case, observation_sha256=hashlib.sha256(payload).hexdigest() if payload else None)
    return (json.dumps(review, sort_keys=True) + '\n').encode()


def prepare_inspection(root=INSPECTION):
    _prepare(root, root / 'image/aether.iso', None)


def _prepare(root, iso, case):
    inventory.prepare_fixture(root, archive=inventory.ROOT / '.deps/source-inputs/testpool_zstd.tar.gz')
    guids = b''.join(uuid.uuid4().bytes_le for _ in range(3))
    with (root / 'blank.raw').open('xb') as disk:
        disk.truncate(gpt.DISK_BYTES)
        metadata = fixture_metadata(case, guids)
        for index, lba in enumerate(gpt.WRITE_LBAS):
            disk.seek(lba * 512)
            disk.write(metadata[index * 512:(index + 1) * 512])
        disk.flush()
        os.fsync(disk.fileno())
    with ExitStack() as stack:
        files, _, _ = readonly_media(stack, root, root / 'snapshot.bin', iso)
        records = inventory.observe(files)
        snapshot = inspection_snapshot(records, secrets.randbelow(2**64 - 1) + 1)
        creation = make_plan(records, secrets.randbelow(2**64 - 1) + 1, guids)
        review = inspection_review(records, snapshot, creation, case)
        if target_digest(files[2], creation, case) != records[2][4]:
            raise ValueError('Prepared GPT changed during verification')
    claim.write_new(root / 'snapshot.bin', snapshot)
    claim.write_new(root / 'creation.bin', creation)
    claim.write_new(root / 'review.json', review)
    pin = hashlib.sha256(review).hexdigest()
    print(case or 'Inspection', 'review SHA-256', pin)
    return pin


def prepare_rejections(root=REJECTIONS):
    pins = {}
    for case in CASES:
        (root / case).mkdir(mode=0o700)
        pins[case] = _prepare(root / case, root / 'image/aether.iso', case)
    manifest = (json.dumps(pins, sort_keys=True) + '\n').encode()
    claim.write_new(root / 'cases.json', manifest)
    print('Cases SHA-256', hashlib.sha256(manifest).hexdigest())


def launch_rejections(boot, iso_sha, cases_sha, root=REJECTIONS):
    manifest = (root / 'cases.json').read_bytes()
    if hashlib.sha256(manifest).hexdigest() != cases_sha:
        raise ValueError('Different rejection set')
    pins = json.loads(manifest)
    if set(pins) != set(CASES):
        raise ValueError('Incomplete rejection set')
    (root / 'started').touch(exist_ok=False)
    for case in CASES:
        print('Checking', case, flush=True)
        _launch(boot, iso_sha, pins[case], root / case, root / 'image/aether.iso', case)
    (root / 'passed').touch(exist_ok=False)


def launch_inspection(boot, iso_sha, review_sha, root=INSPECTION):
    _launch(boot, iso_sha, review_sha, root, root / 'image/aether.iso', None)


def _launch(boot, iso_sha, review_sha, root, iso, case):
    out = root / 'inspection'
    out.mkdir(mode=0o700)
    snapshot = claim.read_fixed(root / 'snapshot.bin', 112)
    creation = claim.read_fixed(root / 'creation.bin', PLAN_BYTES)
    with ExitStack() as stack:
        files, args, fds = readonly_media(stack, root, out / 'snapshot.bin', iso)
        before = inventory.observe(files)
        validate_records(before, iso_sha)
        review = inspection_review(before, snapshot, creation, case)
        if (hashlib.sha256(review).hexdigest() != review_sha
                or claim.read_fixed(root / 'review.json', len(review)) != review):
            raise ValueError('Inspection differs from reviewed media or records')
        if target_digest(files[2], creation, case) != before[2][4]:
            raise ValueError('Target changed during inspection')
        # This observation is separate from both claim and engine approval files.
        guids = creation[120:168]
        claim.write_new(out / 'snapshot.bin', snapshot)
        claim.write_new(out / 'guids.bin', guids)
        args.extend(['-fw_cfg', f'name=opt/org.aether/gpt,file={out / "guids.bin"}'])
        payload = creation if case is None else observation(case, snapshot, creation)
        if payload is not None:
            claim.write_new(out / 'observation.bin', payload)
            args.extend(['-fw_cfg', f'name=opt/org.aether/gpt-observation,file={out / "observation.bin"}'])
        result = dict(before=before, review_sha256=review_sha, boot_completed=False)
        try:
            boot(iso_sha, False, out=out, iso=iso, media=args, fds=fds, inspection=(snapshot, guids),
                 **({'case': case} if case else {}))
            result['boot_completed'] = True
        finally:
            try:
                result['after'] = inventory.observe(files)
                if result['after'] != before:
                    raise ValueError('Read-only inspection media changed')
            finally:
                claim.write_new(out / 'reconcile.json', (json.dumps(result) + '\n').encode())
    (out / 'passed').touch(exist_ok=False)
