#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Prepare and run the reviewed, offline root-pool creation and cold readback."""
import argparse
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import uuid

from deps import DEPS, LOCK, ROOT, verify
from emulator import wait_for_boot
import storage_claim as claim
import storage_gpt as gpt
import storage_inventory as inventory
import storage_partition as partition

LIMIT = 4 * 1024 * 1024
MARKER = b'AETHER NATIVE BLOCK PASS'


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def checked_json(path, pin=None):
    path = Path(path)
    with open(path, 'rb', opener=inventory.open_direct) as stream:
        inventory.identity(os.fstat(stream.fileno()))
        data = stream.read(LIMIT + 1)
    if len(data) > LIMIT or (pin is not None and hashlib.sha256(data).hexdigest() != pin):
        raise ValueError('Control record differs from reviewed SHA-256')
    result = json.loads(data)
    if not isinstance(result, dict):
        raise ValueError('Expected an object control record')
    return result


def save_json(path, value):
    claim.write_new(path, (json.dumps(value, indent=2) + '\n').encode())


def installation(record, pin):
    """An installer image needs an independent pin at every handoff."""
    if 'installation' not in record:
        if pin is not None or 'installation_state' in record or 'first_boot_state' in record:
            raise ValueError('Installation identity is missing from this profile')
        return None
    value = record['installation']
    hashes = {'manifest_sha256', 'record_sha256'}
    if isinstance(value, dict) and 'first_boot_sha256' in value:
        hashes.add('first_boot_sha256')
    elif 'first_boot_state' in record:
        raise ValueError('First-boot result without a settings identity')
    if (not isinstance(value, dict)
            or set(value) != hashes | {'payload_bytes'}
            or any(not isinstance(value.get(key), str)
                   or re.fullmatch('[0-9a-f]{64}', value[key]) is None
                   for key in hashes)
            or type(value.get('payload_bytes')) is not int
            or not 0 < value['payload_bytes'] <= 8388608
            or pin != value['record_sha256']):
        raise ValueError('Installation metadata differs from the reviewed record')
    return value


def match_installation(record, other, pin, *, published=False):
    value = installation(record, pin)
    if installation(other, pin) != value:
        raise ValueError('Installation identity changed across the handoff')
    if published and value is not None:
        if other.get('installation_state') != 'published':
            raise ValueError('Cold verification requires a published installation receipt')
        if 'first_boot_sha256' in value and other.get('first_boot_state') != 'staged':
            raise ValueError('First-boot settings are incomplete')
    return value


def stage_image(image, destination, role, install_pin=None):
    image = Path(image)
    record = checked_json(image.parent / 'root.json')
    if record.get('role') != role or record.get('iso_sha256') != digest(image):
        raise ValueError('Wrong root-pool build role or image digest')
    installation(record, install_pin)
    destination.mkdir(mode=0o700)
    for source in (image, image.parent / 'root.json'):
        with open(source, 'rb', opener=inventory.open_direct) as incoming:
            inventory.identity(os.fstat(incoming.fileno()))
            with (destination / source.name).open('xb') as output:
                shutil.copyfileobj(incoming, output)
    if digest(destination / 'aether.iso') != record['iso_sha256']:
        raise ValueError('Image changed during staging')
    return record


def prepare(args):
    root = args.media.resolve()
    root.mkdir(mode=0o700)
    record = stage_image(args.iso, root / 'image', 'root-create', args.install_record_sha256)
    if record.get('pool_guid') != 0 or record.get('leaf_guid') != 0:
        raise ValueError('Creation build must discover fresh pool and leaf GUIDs')
    inventory.prepare_fixture(root, archive=args.seed_archive)
    guids = b''.join(uuid.uuid4().bytes_le for _ in range(3))
    with (root / 'blank.raw').open('xb') as stream:
        stream.truncate(gpt.DISK_BYTES)
        metadata = gpt.metadata(guids)
        for i, lba in enumerate(gpt.WRITE_LBAS):
            stream.seek(lba * 512)
            stream.write(metadata[i * 512:(i + 1) * 512])
        stream.flush()
        os.fsync(stream.fileno())
    claim.write_new(root / 'guids.bin', guids)
    print('Prepared fresh GPT media. Run plan create before independent review.')


def view(root, *, cold=False):
    with ExitStack() as stack:
        if cold:
            files, _, _ = partition.cold_media(stack, root, root / 'cold-snapshot.bin')
        else:
            files = inventory.open_media(stack, root)
            claim.lock_target(files[2])
        records = inventory.observe(files)
        return records


def plan(args, *, expected_records=None):
    root = args.media.resolve()
    cold = args.role == 'cold'
    directory = root / ('cold-image' if cold else 'image')
    if cold:
        if args.iso is None or args.creation_receipt_sha256 is None:
            raise ValueError('Cold planning requires its ISO and reviewed creation receipt digest')
        creation = checked_json(root / 'run/result.json', args.creation_receipt_sha256)
        stopped = checked_json(root / 'run/reconcile.json')
        record = stage_image(args.iso, directory, 'root-read', args.install_record_sha256)
        match_installation(record, creation, args.install_record_sha256, published=True)
        if (record.get('pool_guid'), record.get('leaf_guid')) != (creation.get('pool_guid'), creation.get('leaf_guid')):
            raise ValueError('Cold build does not bind the created pool and leaf GUIDs')
    else:
        if args.iso is not None or args.creation_receipt_sha256 is not None:
            raise ValueError('Creation planning uses the already prepared ISO')
        record = checked_json(directory / 'root.json')
    installed = installation(record, args.install_record_sha256)
    records = view(root, cold=cold)
    if expected_records is not None and records != expected_records:
        raise ValueError('Root media differ from the verified GPT handoff')
    partition.validate_records(records, record['iso_sha256'])
    guids = claim.read_fixed(root / 'guids.bin', 48)
    raw = partition.make_plan(records, secrets.randbelow(2**64 - 1) + 1, guids, readonly=cold)
    with open(root / 'blank.raw', 'rb', opener=inventory.open_direct) as disk:
        if cold:
            partition.verify_export(creation, stopped, records, guids)
            partition.verify_metadata(disk, raw)
            if partition.protected_digest(disk) != stopped['protected_sha256']:
                raise ValueError('Protected disk bytes differ from creation')
        else:
            gpt.verify_disk(disk, raw)
    name = 'cold-' if cold else ''
    claim.write_new(root / (name + 'plan.bin'), raw)
    review = {'role': 'root-read' if cold else 'root-create', 'records': records,
              'iso_sha256': record['iso_sha256'], 'build_sha256': digest(directory / 'root.json'),
              'plan_sha256': hashlib.sha256(raw).hexdigest()}
    if installed is not None:
        review['installation'] = installed
    if cold:
        review.update(creation_receipt_sha256=args.creation_receipt_sha256,
                      reconciliation_sha256=digest(root / 'run/reconcile.json'))
    path = root / (name + 'review.json')
    save_json(path, review)
    print(json.dumps({'review_sha256': digest(path), **review}, indent=2))


def trace(serial, cold, expected_pool=0, expected_leaf=0, *, installation=False, settings=False):
    lines = serial.splitlines()
    pattern = r'NATIVE observation slot=0 generation=1 offset=(\d+) byte=(\d+)'
    rows = [re.fullmatch(pattern, line) for line in lines if line.startswith('NATIVE observation ')]
    if (len(rows) != 21 or any(row is None or int(row[1]) != i * 8 or int(row[2]) > 255
                              for i, row in enumerate(rows))):
        raise ValueError('Root-pool observation identity, length or offset mismatch')
    tags = bytes(int(row[2]) for row in rows)
    pool = int.from_bytes(tags[4:12], 'little')
    leaf = int.from_bytes(tags[12:20], 'little')
    tag = (b'K' if cold else b'P') if installation else (b'V' if cold else b'C')
    if settings:
        if not installation:
            raise ValueError('First-boot settings require installation')
        tag = b'H' if cold else b'S'
    if (tags[:4] != b'BTI' + tag or tags[-1:] != b'R'
            or not pool or not leaf or pool == leaf
            or (cold and (pool, leaf) != (expected_pool, expected_leaf))):
        raise ValueError('Root-pool result or pool identity mismatch')
    terminal = 'NATIVE terminal slot=0 generation=1 kind=1 detail=0'
    cleanup = [f'NATIVE CLEANUP v=1 slot=0 generation=1 phase={phase} '
               f'selected={0 if phase == 1 else 2} pages=8192 reclaimed={1 if phase == 7 else 0}'
               for phase in range(1, 8)]
    final = 'NATIVE supervisor result=100 reclaimed=1'
    if ([line for line in lines if line.startswith('NATIVE terminal ')] != [terminal]
            or [line for line in lines if line.startswith('NATIVE CLEANUP ')] != cleanup
            or [line for line in lines if line.startswith('NATIVE supervisor result=')] != [final]
            or lines.count(MARKER.decode()) != 1
            or any('AETHER PANIC:' in line or 'NATIVE fault' in line for line in lines)):
        raise ValueError('Root-pool terminal, cleanup or final status mismatch')
    ordered = [row[0] for row in rows] + [terminal, *cleanup, final, MARKER.decode()]
    if [lines.index(line) for line in ordered] != sorted(lines.index(line) for line in ordered):
        raise ValueError('Root-pool observations or cleanup out of order')
    return {'pool_guid': pool, 'leaf_guid': leaf, 'cleanup_phases': 7}


def boot(out, bound, *, installation=False):
    """One bounded QEMU child, always reaped before the descriptor handoff ends."""
    deadline = 360 if installation else 60
    verify()
    qemu = shutil.which('qemu-system-x86_64')
    if not qemu or subprocess.check_output([qemu, '--version'], text=True, timeout=5).splitlines()[0] != (
            'QEMU emulator version ' + LOCK['qemu']):
        raise ValueError('QEMU version differs from the pinned storage runner')
    (out / 'attempted').touch(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=out) as temp:
        variables = Path(temp) / 'vars.fd'
        shutil.copyfile(DEPS / 'firmware/vars.fd', variables)
        serial = out / 'serial.log'
        args = [qemu, '-machine', 'pc-q35-11.1', '-accel', 'tcg', '-cpu', 'qemu64',
                '-smp', '1', '-m', '256M', '-nic', 'none',
                '-drive', f'if=pflash,format=raw,readonly=on,file={DEPS / "firmware/code.fd"}',
                '-drive', f'if=pflash,format=raw,file={variables}', *bound.args,
                '-object', 'rng-random,id=random,filename=/dev/urandom',
                '-device', 'virtio-rng-pci,rng=random,addr=0x4,disable-modern=on,max-bytes=1048576,period=1000',
                '-rtc', 'base=2026-12-13T12:00:00,clock=vm',
                '-boot', 'order=d,strict=on', '-vga', 'std', '-display', 'none',
                '-serial', f'file:{serial}', '-monitor', 'none', '-no-reboot', '-no-shutdown']
        save_json(out / 'qemu.json', {'argv': args, 'deadline_seconds': deadline,
                                    'qemu_sha256': digest(qemu)})
        with (out / 'qemu.log').open('xb') as log:
            child = subprocess.Popen(args, pass_fds=bound.fds, stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            try:
                def output_bound():
                    if any(path.exists() and path.stat().st_size > LIMIT for path in (serial, out / 'qemu.log')):
                        raise RuntimeError('QEMU output exceeds storage capture limit')
                wait_for_boot(child, serial, deadline, marker=MARKER, poll=output_bound)
                output_bound()
            finally:
                stopping = child.poll() is None
                if stopping:
                    child.terminate()
                    try:
                        child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(timeout=3)
                save_json(out / 'stop.json', {'qemu_exit': child.returncode, 'stopped': child.poll() is not None})
                if child.poll() is None:
                    raise RuntimeError('QEMU stop unconfirmed. Retain all media.')
                bound.confirm_stopped()
            if not stopping or child.returncode not in (0, -signal.SIGTERM):
                raise RuntimeError('Unexpected QEMU stop status')
            output_bound()
    return serial.read_text()


def launch(args):
    root = args.media.resolve()
    cold = args.role == 'cold'
    prefix = 'cold-' if cold else ''
    review = checked_json(root / (prefix + 'review.json'), args.review_sha256)
    raw = claim.read_fixed(root / (prefix + 'plan.bin'), partition.PLAN_BYTES)
    directory = root / ('cold-image' if cold else 'image')
    build = checked_json(directory / 'root.json', review['build_sha256'])
    role = 'root-read' if cold else 'root-create'
    installed = match_installation(build, review, args.install_record_sha256)
    if (review.get('role') != role or build.get('role') != role
            or review.get('iso_sha256') != args.iso_sha256 or digest(directory / 'aether.iso') != args.iso_sha256
            or review.get('plan_sha256') != args.plan_sha256 or build.get('iso_sha256') != args.iso_sha256):
        raise ValueError('Launch differs from the reviewed role, plan or image')
    if cold:
        creation = checked_json(root / 'run/result.json', review['creation_receipt_sha256'])
        stopped = checked_json(root / 'run/reconcile.json', review['reconciliation_sha256'])
        match_installation(build, creation, args.install_record_sha256, published=True)
        if (build.get('pool_guid'), build.get('leaf_guid')) != (creation.get('pool_guid'), creation.get('leaf_guid')):
            raise ValueError('Cold image does not bind the exported identities')
        context = partition.cold_handoff(root, review['records'], raw, args.iso_sha256,
                                         args.plan_sha256, creation, stopped)
    else:
        context = partition.handoff(root, root / 'run', review['records'], raw,
                                    args.iso_sha256, args.plan_sha256)
    out = root / ('cold-run' if cold else 'run')
    settings = installed is not None and 'first_boot_sha256' in installed
    with context as bound:
        result = trace(boot(out, bound, installation=installed is not None), cold,
                       build.get('pool_guid'), build.get('leaf_guid'),
                       installation=installed is not None, settings=settings)
    reconciled = checked_json(out / 'reconcile.json')
    expected_state = 'all media unchanged; launch stopped' if cold else 'protected media unchanged; launch stopped'
    if reconciled.get('stopped') is not True or reconciled.get('state') != expected_state:
        raise ValueError('No successful stopped media reconciliation')
    if installed is not None:
        result.update(installation=installed, installation_state='verified' if cold else 'published')
    result.update(role=role, success=True, iso_sha256=args.iso_sha256,
                  plan_sha256=args.plan_sha256, review_sha256=args.review_sha256,
                  gpt_guids=raw[120:168].hex(), after=reconciled['after'])
    if settings:
        result['first_boot_state'] = 'prepared' if cold else 'staged'
    save_json(out / 'result.json', result)
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    prepare_command = commands.add_parser('prepare')
    prepare_command.add_argument('--media', type=Path, required=True)
    prepare_command.add_argument('--iso', type=Path, required=True)
    prepare_command.add_argument('--install-record-sha256')
    prepare_command.add_argument('--seed-archive', type=Path,
                                 default=ROOT / '.deps/source-inputs/testpool_zstd.tar.gz')
    for name in ('plan', 'launch'):
        command = commands.add_parser(name)
        command.add_argument('role', choices=('create', 'cold'))
        command.add_argument('--media', type=Path, required=True)
        command.add_argument('--install-record-sha256')
        if name == 'plan':
            command.add_argument('--iso', type=Path)
            command.add_argument('--creation-receipt-sha256')
        else:
            command.add_argument('--iso-sha256', required=True)
            command.add_argument('--plan-sha256', required=True)
            command.add_argument('--review-sha256', required=True)
    args = parser.parse_args()
    {'prepare': prepare, 'plan': plan, 'launch': launch}[args.command](args)


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
