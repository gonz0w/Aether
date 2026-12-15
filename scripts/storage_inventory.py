# SPDX-License-Identifier: BSD-2-Clause
"""Trusted bindings for the fixed, offline ABI22 inventory experiment."""
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import struct
import tempfile

from deps import ROOT
from openzfs_namespace import FIXTURE_BYTES, FIXTURE_IMAGE_SHA256, prepare_fixture

OUT = ROOT / 'userland/build/inventory232'
ISO = OUT / 'image/aether.iso'
POOL = OUT / 'namespace-pool.img'
BLANK = OUT / 'blank.raw'
BLANK_BYTES = 64 * 1024 * 1024
ROW = struct.Struct('<QQIIBBBB4x')


def identity(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('Expected one direct regular backing per medium')
    key = f'{info.st_dev}/{info.st_ino}'.encode()
    return [int.from_bytes(hashlib.sha256(key).digest()[:8], 'little'),
            info.st_size, info.st_mtime_ns, info.st_ctime_ns]


def observe(files):
    before = [identity(os.fstat(f.fileno())) for f in files]
    ids = {entry[0] for entry in before}
    if 0 in ids or len(ids) != len(files):
        raise ValueError('Ambiguous backing identity')
    hashes = []
    for f in files:
        f.seek(0)
        hashes.append(hashlib.file_digest(f, 'sha256').hexdigest())
        f.seek(0)
    if (before != [identity(os.fstat(f.fileno())) for f in files]
            or before != [identity(os.lstat(f.name)) for f in files]):
        raise ValueError('Backing changed during inspection')
    return [entry + [digest] for entry, digest in zip(before, hashes, strict=True)]


def open_direct(path, flags):
    return os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def open_media(stack, out=OUT, *, iso=None):
    files = []
    blank = out / 'blank.raw'
    for path in (iso or out / 'image/aether.iso', out / 'namespace-pool.img', blank):
        identity(path.lstat())
        files.append(stack.enter_context(open(path, 'r+b' if path == blank else 'rb', opener=open_direct)))
    return files


def descriptor_sets(stack, files):
    # QEMU probes read-only before opening the writable disk. Both access
    # modes in set 3 must name the same verified direct backing.
    blank = files[2]
    probe = stack.enter_context(open(blank.name, 'rb', opener=open_direct))
    if identity(os.fstat(probe.fileno())) != identity(os.fstat(blank.fileno())):
        raise ValueError('Blank disk replaced during descriptor binding')
    args = []
    fds = tuple(f.fileno() for f in (*files, probe))
    for index, fd in zip((1, 2, 3, 3), fds, strict=True):
        args.extend(['-add-fd', f'fd={fd},set={index}'])
    return args, fds


def validate(records, expected, blank_bytes=BLANK_BYTES):
    iso, pool, blank = records
    zero = hashlib.sha256()
    for _ in range(blank_bytes // (1024 * 1024)):
        zero.update(bytes(1024 * 1024))
    if (iso[-1] != expected or not iso[1] or iso[1] % 2048
            or pool[1] != FIXTURE_BYTES or pool[-1] != FIXTURE_IMAGE_SHA256
            or blank[1] != blank_bytes or blank[-1] != zero.hexdigest()):
        raise ValueError('Unverified live, seed or blank image')


def prepare(out=OUT, blank_bytes=BLANK_BYTES):
    prepare_fixture(out, archive=ROOT / '.deps/source-inputs/testpool_zstd.tar.gz')
    with (out / 'blank.raw').open('xb') as disk:
        disk.truncate(blank_bytes)
    with ExitStack() as stack:
        records = observe(open_media(stack, out))
        validate(records, records[0][-1], blank_bytes)
    (out / 'bindings.json').write_text(json.dumps(records) + '\n')
    print('Verified ISO, testpool_zstd and blank', records)


def describe(records, order, generation):
    iso, pool, blank = records
    rows = [(iso[0], iso[1], 2048, 0, 0, 15, 255, 255)]
    for slot, index in enumerate(order, 5):
        if index == 1:
            rows.append((pool[0], pool[1], 512, 512, slot, 13, 0, 1))
        else:
            rows.append((blank[0], blank[1], 512, 512, slot, 24, 0, 0))
    wire = struct.pack('<8sQ', b'AEINV001', generation)
    lines = ['', 'Storage observations', f'generation {generation:016x}']
    for row in rows:
        wire += ROW.pack(*row)
        key, size, logical, physical, slot, flags, partitions, membership = row
        lines.extend([f'slot {slot}', f'id {key:016x}', f'bytes {size}', f'logical {logical}',
                      f'physical {physical or "unknown"}', f'flags {flags}',
                      'read-only ' + ('yes' if flags & 1 else 'no'),
                      'live ' + ('yes' if flags & 2 else 'no'),
                      'in-use ' + ('yes' if flags & 4 else 'no'), 'ancestry direct',
                      'zero verified ' + ('yes' if flags & 16 else 'no'),
                      'partitions ' + ('unknown' if partitions == 255 else '0'),
                      'pool ' + {0: 'none', 1: 'testpool_zstd', 255: 'unknown'}[membership],
                      'health unknown'])
    return wire, '\r\n'.join([*lines, 'Choice> ']).encode()


def media_args(stack, files, manifest, order):
    args, fds = descriptor_sets(stack, files)
    args.extend(['-drive', 'if=ide,media=cdrom,format=raw,readonly=on,file=/dev/fdset/1',
                 '-fw_cfg', f'name=opt/org.aether/storage,file={manifest}'])
    for slot, index in enumerate(order, 5):
        ro = 'on' if index == 1 else 'off'
        args.extend(['-drive', f'if=none,id=d{slot},format=raw,readonly={ro},file=/dev/fdset/{index+1}',
                     '-device', f'virtio-blk-pci,drive=d{slot},addr=0x{slot},disable-modern=on,'
                     'logical_block_size=512,physical_block_size=512'])
    return args, fds


def launch(boot, expected, direction, *, directory=OUT, media=None, blank_bytes=BLANK_BYTES):
    reverse = direction == 'reverse'
    if reverse and not (directory / 'forward/passed').is_file():
        raise ValueError('Forward observation has not passed')
    out = directory / direction
    out.mkdir()
    pinned = json.loads((directory / 'bindings.json').read_text())
    iso = directory / 'image/aether.iso'
    order = (2, 1) if reverse else (1, 2)
    with ExitStack() as stack:
        files = open_media(stack, media or directory, iso=iso)
        before = observe(files)
        validate(before, expected, blank_bytes)
        if before != pinned:
            raise ValueError('Prepared media replaced')
        wire, reply = describe(before, order, secrets.randbelow(2**64 - 1) + 1)
        manifest = out / 'snapshot.bin'
        manifest.write_bytes(wire)
        args, fds = media_args(stack, files, manifest, order)
        try:
            boot(expected, False, out=out, iso=iso, media=args, fds=fds, reply=reply)
        finally:
            after = observe(files)
            (out / 'after.json').write_text(json.dumps(after) + '\n')
            if after != before:
                raise RuntimeError('Media changed during the session')
    (out / 'passed').touch(exist_ok=False)


def check():
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / 'disk'
        path.write_bytes(b'abc')
        with path.open('rb') as f:
            observe([f])
            for failure in ('duplicate', 'hard link', 'replacement'):
                if failure == 'hard link':
                    (path.parent / 'alias').hardlink_to(path)
                if failure == 'replacement':
                    (path.parent / 'alias').unlink()
                    path.rename(path.parent / 'old')
                    path.write_bytes(b'abc')
                try:
                    observe([f, f] if failure == 'duplicate' else [f])
                except ValueError:
                    continue
                raise AssertionError(failure)
        with ExitStack() as stack:
            paths = [Path(tmp) / name for name in ('iso', 'seed', 'blank')]
            for item in paths:
                item.write_bytes(b'abc')
            files = [stack.enter_context(open(item, 'rb' if i < 2 else 'r+b'))
                     for i, item in enumerate(paths)]
            args, fds = descriptor_sets(stack, files)
            if args[-4:] != ['-add-fd', f'fd={fds[2]},set=3', '-add-fd', f'fd={fds[3]},set=3']:
                raise AssertionError('Missing paired blank descriptors')
            paths[2].rename(Path(tmp) / 'previous')
            paths[2].write_bytes(b'abc')
            try:
                descriptor_sets(stack, files)
            except ValueError:
                pass
            else:
                raise AssertionError('Unexpected probe backing')
    print('Passed duplicate, linked, replacement and descriptor binding controls')
