# SPDX-License-Identifier: BSD-2-Clause
"""Separate notice supplement for OpenZFS overlay and support inputs."""
import io
import json
import tarfile

from r1_notices import ARCHIVES, MAX_ARCHIVE, MAX_MEMBER, digest, notice_bytes, read_regular

ARCHIVE = 'openzfs-71a9f.tar.gz'
ARCHIVE_SHA256 = 'bd042e3e172d3194c5c5230bf427a54acaf8718f9981789ddd81ad18e8ab46a8'
# Expected license comments, keyed by upstream path before source generation.
NOTICES = {
    'lib/libzpool/arc_os.c': '471f6cdc07b645d7f27bf7453276caf0fbba8a9be4c5df9fb09de1ca13733d3f',
    'module/zfs/arc.c': 'd166abe76ab8ff295272b7aa73f64d0baae223414457a62e5198a0662ff02a71',
    'module/zfs/spa.c': 'ba4f019fb6f61f00ebd72a81a08d008ea3c1f35ddfc9ba9d06be132640174938',
    'module/zfs/txg.c': 'f96805c767f9605f3233dad7bec82d67536e67c9633f4140cf88254bd9bf35a2',
    'module/zfs/vdev_label.c': '6803db236c6991ae7ce1f714cd4e99feeff8774647cf77456232fbf4dce8708f',
    'module/zfs/zio.c': '37c665c7932cbd0383739f88e3e10f5c05dffe90a9a7f198f46c14f2da40f914',
    'lib/libzutil/zutil_import.c': 'b037480c773ceedd8716d7dfa991f950421e08765e6d4a66f621da2bf23d2343',
    'module/zfs/zfs_quota.c': '19bb06973995235b1e6d106f23eb2c1ea1794abb46a77c07d3cfacd198f20f15',
}
SUPPORT_HEADERS = {
    'lib/libspl/include/os/linux/sys/vfs.h': '89c4ffa72fbb91cb801660f8fef90e5c8c68caf83c0e87b066e007a30528bc61',
    'module/zstd/include/zstd_compat_wrapper.h': '0559431273eaaf838ff7f87ef543e7fbc6f1b81700c106a2a8c7635c1dc77c94',
}
TUNABLES_HEADERS = {
    'lib/libspl/include/string.h': 'b7ff14f8abd70a452aa3842e8dff7f5b66f0fcb2979936b03f6adf070152883c',
    'lib/libspl/include/stdlib.h': 'efe0b09e885d49ee5de64f2712994387e0f8f392ca1c7cf0396663adc1f5dc6b',
    'lib/libspl/include/sys/tunables.h': '16be939aee1b750ad3661c87641a3d8fbf0ccabcb0047ff559f52f114c04f595',
}
ARCHITECTURE_HEADERS = {
    'lib/libspl/include/os/linux/sys/ia32/asm_linkage.h':
        'b258fd4b1bec7991d12d298ab3b35b08826fb3b237dd1d564cdaa473378d3d39',
    'lib/libspl/include/sys/isa_defs.h': 'd90beac812af6b78ab41d266e1ae62fd2d86457d87b55a316aaff8df7677645b',
}


def supplement(archive):
    """Return deterministic UTF-8 JSON without writing into the frozen companion."""
    return _collect(archive, NOTICES)


def support_headers(archive):
    """Collect the two support headers separately from the overlay records."""
    return _collect(archive, SUPPORT_HEADERS)


def tunables_headers(archive):
    """Collect the three libspl headers included directly by tunables.c."""
    return _collect(archive, TUNABLES_HEADERS)


def architecture_headers(archive):
    """Collect libspl architecture notices observed in the support dependency trace."""
    return _collect(archive, ARCHITECTURE_HEADERS)


def _collect(archive, expected):
    data = read_regular(archive, MAX_ARCHIVE)
    if digest(data) != ARCHIVE_SHA256:
        raise ValueError('unexpected OpenZFS archive')
    prefix = ARCHIVES[ARCHIVE]
    files = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:*') as source:
        for member in source:
            name = member.name.removeprefix(prefix)
            if not member.name.startswith(prefix) or name not in expected:
                continue
            if name in files or not member.isfile() or not 0 < member.size <= MAX_MEMBER:
                raise ValueError('invalid OpenZFS member ' + name)
            raw = source.extractfile(member).read(MAX_MEMBER + 1)
            body, kind = notice_bytes(name, raw)
            if len(raw) != member.size or not body or digest(body) != expected[name]:
                raise ValueError('changed OpenZFS notice ' + name)
            files[name] = dict(source=member.name, source_sha256=digest(raw),
                               extraction=kind, sha256=digest(body), text=body.decode('utf-8'))
    if files.keys() != expected.keys():
        raise ValueError('incomplete OpenZFS notice supplement')
    record = dict(archive=ARCHIVE, archive_sha256=ARCHIVE_SHA256, files=files)
    return (json.dumps(record, sort_keys=True, indent=2) + '\n').encode('utf-8')
