# SPDX-License-Identifier: BSD-2-Clause
"""Collect conservative notices for the internal combined R1 candidate.

Inputs must already have passed the candidate's digest checks. This preserves
text and provenance, without deciding license compatibility or release rights.
"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import tarfile

MAX_MEMBER = 8 * 1024 * 1024
MAX_OUTPUT = 16 * 1024 * 1024
MAX_ARCHIVE = 64 * 1024 * 1024
MAX_ENTRIES = 12000
MAX_READ = 256 * 1024 * 1024
CORRECTIONS = {
    "0001-fix-pathological-slowness-incorrect-mappings-in-icon.patch",
    "0002-qsort-fix-leonardo-heap-corruption-from-bug-in-doubl.patch",
    "cve-2026-107891.patch",
}
ARCHIVES = {
    'musl-1.2.6.tar.gz': 'musl-1.2.6/',
    'musl_1.2.6-2.debian.tar.xz': '',
    'toybox_0.8.15+dfsg.orig.tar.xz': 'toybox-0.8.15/',
    'make-4.4.1.tar.gz': 'make-4.4.1/',
    'tcc_0.9.27+git20200814.62c30a4a.orig.tar.bz2': '',
    'zsh-5.9.2.tar.xz': 'zsh-5.9.2/',
    'ncurses-6.6.tar.gz': 'ncurses-6.6/',
    'libtirpc-1.3.6.tar.bz2': 'libtirpc-1.3.6/',
    'openzfs-71a9f.tar.gz': 'zfs-71a9f9578616a90c3c14bb59629fb4d31bfd68d1/',
    'zlib-1.3.2.tar.gz': 'zlib-1.3.2/',
}
NOTICE = re.compile(r'^(COPYING|COPYRIGHT|LICEN[SC]E|NOTICE|AUTHORS)([.-].*)?$|^THIRDPARTYLICENSE', re.I)
COMMENTS = re.compile(rb'/\*.*?\*/|(?m:(?:^[ \t]*//[^\n]*\n)+)', re.S)
TERMS = re.compile(rb'copyright|license|licence|redistribut|permission|warranty|SPDX-', re.I)
SOURCE = {'.c', '.h', '.S', '.inc'}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_regular(path, limit=MAX_MEMBER):
    path = Path(path).absolute()
    if path.resolve(strict=True) != path:
        raise ValueError('linked notice input')
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError('notice input must be a bounded regular file')
        data = stream.read(limit + 1)
        if len(data) != info.st_size:
            raise ValueError('notice input changed while reading')
    return data


def selected(package, name, zfs_sources):
    """Conservative compiled areas plus original license files in those areas."""
    p = PurePosixPath(name)
    if package.startswith('musl_'):
        return name == 'debian/copyright' or name in {'debian/patches/' + p for p in CORRECTIONS}
    if '/' not in name and NOTICE.match(p.name):
        return True
    if package.startswith('openzfs'):
        return (name in zfs_sources or name.startswith(('include/', 'module/icp/include/',
                'module/zstd/lib/')) or name == 'module/zstd/zstd-in.c'
                or ('THIRDPARTYLICENSE' in name and name.startswith((
                    'module/icp/algs/skein/', 'module/icp/asm-x86_64/aes/',
                    'module/icp/asm-x86_64/modes/', 'module/zfs/'))))
    if package.startswith('toybox'):
        return name in ('main.c', 'toys/posix/wc.c', 'toys.h', 'lib.h') or name.startswith('lib/')
    if package.startswith('libtirpc'):
        return name in {'src/' + n + '.c' for n in (
            'xdr', 'xdr_mem', 'xdr_array', 'xdr_float', 'xdr_reference', 'xdr_sizeof')} or name.startswith('tirpc/')
    if package.startswith('zlib'):
        return '/' not in name
    if package.startswith('musl'):
        return name.startswith(('src/', 'include/', 'arch/x86_64/', 'arch/generic/'))
    if package.startswith('make'):
        return name.startswith(('src/', 'lib/'))
    if package.startswith('tcc'):
        return '/' not in name or name.startswith('include/')
    if package.startswith('zsh'):
        return name.startswith('Src/')
    if package.startswith('ncurses'):
        return name.startswith(('ncurses/', 'include/')) or name == 'misc/terminfo.src'
    return False


def notice_bytes(name, data):
    if NOTICE.match(PurePosixPath(name).name) or name == 'debian/copyright':
        return data, 'complete-file'
    if name.startswith('debian/patches/'):
        # The exact small correction patches also retain their authorship.
        return data, 'complete-patch'
    if name == 'misc/terminfo.src':
        lines = data.splitlines(keepends=True)
        end = next((i for i, line in enumerate(lines) if line.strip() and not line.startswith(b'#')), len(lines))
        return b''.join(lines[:end]), 'initial-comments'
    if PurePosixPath(name).suffix in SOURCE:
        return b'\n\n'.join(m.group() for m in COMMENTS.finditer(data) if TERMS.search(m.group())), 'license-comments'
    return b'', 'none'


def collect(root, archives, tools, destination):
    """Write notice text and index.json to a new directory and return the index.

    The index intentionally overestimates retained code. It is a companion to the
    exact archive/source inventory and linker maps. It grants no release approval.
    """
    root, destination = Path(root).absolute(), Path(destination).absolute()
    if set(archives) != set(ARCHIVES):
        raise ValueError('expected the ten reviewed candidate archives')
    if destination.parent.resolve(strict=True) != destination.parent:
        raise ValueError('linked notice destination parent')
    destination.mkdir(mode=0o700)
    rows, total, consumed = [], 0, 0
    archive_pins = {}

    def emit(origin, source, raw, body, kind):
        nonlocal total
        if not body:
            return
        total += len(body)
        if total > MAX_OUTPUT:
            raise ValueError('notice output limit exceeded')
        filename = f'{len(rows):04d}-' + digest(body)[:16] + '.txt'
        (destination / filename).write_bytes(body)
        rows.append(dict(origin=origin, source=source, source_sha256=digest(raw),
                         output=filename, sha256=digest(body), bytes=len(body), extraction=kind))

    config = json.loads(read_regular(root / 'scripts/r1-openzfs-compile.json'))
    zfs_sources = {arg.removeprefix('@zfs/') for row in config['actions'] for arg in row if isinstance(arg, str) and arg.startswith('@zfs/')}
    overlays = json.loads(read_regular(root / 'user/storage/openzfs-volume/r1-source-overlays/inputs.json'))
    zfs_sources.update(row['source'] for row in overlays.values())
    # Support lists are reviewed data constants from the same frozen checkout.
    import ast
    tree = ast.parse(read_regular(root / 'scripts/r1_openzfs_support.py'))
    constants = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) and node.targets[0].id in ('ZSTD', 'CRYPTO', 'SPL', 'BASELINE'):
            constants[node.targets[0].id] = ast.literal_eval(node.value)
    zfs_sources.update(constants['BASELINE'].values())
    zfs_sources.update('lib/libspl/' + p for p in constants['SPL'].values())
    zfs_sources.update('module/zstd/lib/' + p for p in constants['ZSTD'])
    zfs_sources.update('module/icp/asm-x86_64/' + p for p in constants['CRYPTO'])
    for package, prefix in sorted(ARCHIVES.items()):
        path = Path(archives[package])
        raw_archive = read_regular(path, MAX_ARCHIVE)
        archive_pins[package] = digest(raw_archive)
        import io
        first = len(rows)
        with tarfile.open(fileobj=io.BytesIO(raw_archive), mode='r:*') as archive:
            members, names = [], set()
            for member in archive:
                canonical = PurePosixPath(member.name).as_posix()
                if len(members) >= MAX_ENTRIES or canonical in names:
                    raise ValueError('duplicate archive member or entry limit')
                names.add(canonical)
                members.append(member)
            for member in sorted(members, key=lambda m: m.name):
                parts = PurePosixPath(member.name).parts
                if member.name.startswith('/') or '..' in parts or '\\' in member.name:
                    raise ValueError('unsafe archive member name')
                if not member.name.startswith(prefix):
                    continue
                name = member.name[len(prefix):]
                if not selected(package, name, zfs_sources) or member.isdir():
                    continue
                if not member.isfile():
                    raise ValueError('linked notice archive member')
                if not 0 <= member.size <= MAX_MEMBER:
                    raise ValueError('notice member size limit')
                consumed += member.size
                if consumed > MAX_READ:
                    raise ValueError('notice input total exceeded')
                raw = archive.extractfile(member).read(MAX_MEMBER + 1)
                if len(raw) != member.size:
                    raise ValueError('notice member length differs')
                body, kind = notice_bytes(name, raw)
                emit(package, member.name, raw, body, kind)
        if len(rows) == first:
            raise ValueError('archive yielded no notices')
    local = ['LICENSE', 'userland/LICENSE', 'sys-init/LICENSE', 'pkg-mgr/LICENSE', 'boot/LICENSE-Limine-Protocol.txt', '.deps/limine/LICENSE',
             'pkg-mgr/recipes/bytecount/LICENSE', 'pkg-mgr/recipes/wc/LICENSE']
    for name in local:
        raw = read_regular(root / name)
        emit('aether-checkout', name, raw, raw, 'complete-file')
    for label, path in (
        ('zig/LICENSE', Path(tools['zig']).parent.parent / 'LICENSE'),
        ('rust/COPYRIGHT-library.html', Path(tools['rustc']).parent.parent / 'share/doc/rust/COPYRIGHT-library.html'),
    ):
        raw = read_regular(path)
        emit('installed-runtime-notices', label, raw, raw, 'complete-file')
    result = dict(schema='aether-r1-notices-v1', scope='Conservative source notices from compiled areas. May include discarded code. Source and relink delivery, specialist review and publication remain separate.',
                  archives=archive_pins, files=rows, bytes=total)
    (destination / 'index.json').write_text(json.dumps(result, indent=2, sort_keys=True) + '\n')
    return result
