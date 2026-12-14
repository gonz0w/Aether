# SPDX-License-Identifier: BSD-2-Clause
"""Trusted, single-use descriptor handoff for the fixed creation partition."""
from contextlib import contextmanager, ExitStack
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re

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


def make_plan(records, generation, guids):
    validate_records(records)
    if type(generation) is not int or not 0 < generation < 2**64:
        raise ValueError('Expected a fresh nonzero launch generation')
    guids = bytes(guids)
    gpt.validate_guids(guids)
    snapshot = bytearray(inventory.describe(records, (1, 2), generation)[0])
    snapshot[104:112] = bytes([6, 8, 2, 0, 0, 0, 0, 0])
    return b'AEZFS001' + bytes(snapshot) + guids + gpt.metadata(guids)


def verify_plan(plan, records, expected):
    if (not isinstance(plan, bytes) or len(plan) != PLAN_BYTES
            or not isinstance(expected, str) or not re.fullmatch('[0-9a-f]{64}', expected)
            or hashlib.sha256(plan).hexdigest() != expected):
        raise ValueError('Partition plan differs from the reviewed SHA-256')
    generation = int.from_bytes(plan[16:24], 'little')
    if plan != make_plan(records, generation, plan[120:168]):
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
                   'plan_sha256': plan_sha, 'before': before}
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
