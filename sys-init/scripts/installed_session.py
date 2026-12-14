# SPDX-License-Identifier: BSD-2-Clause
"""Build the sys-init peer for an installed engine. Never publish a boot image."""
from pathlib import Path
import tempfile
from types import SimpleNamespace

import offline_base
from offline_base import image, owner


def checked_members(engine, supervisor, files, settings, result, fit):
    """Bind the two new early binaries to the inspected base and its settings."""
    if (result['role'] != 'installed' or fit['role'] != 'installed'
            or result['installed']['first_boot_sha256'] != image.digest(settings)
            or fit['first_boot_sha256'] != image.digest(settings)
            or fit['reference_sha256'] != image.digest(files['boot-data.bin'])
            or result['engine_sha256'] != image.digest(engine)
            or fit['owner_sha256'] != image.digest(supervisor)
            or engine == files['filesystem.elf'] or supervisor == files['owner.bin']):
        raise ValueError('Inconsistent installed engine and sys-init selection')
    return {**files, 'filesystem.elf': engine, 'owner.bin': supervisor}


def build(work, source, settings, result, tools):
    files = offline_base.inputs(source, result['installed']['manifest_sha256'])
    paths = {name: Path(tools[name]['path']) for name in ('zig', 'rustc', 'objdump', 'objcopy')}
    args = SimpleNamespace(role='development', work=work / 'owner',
                           terminfo=source / 'assets/vt100', linker=Path(tools['lld']['path']), **paths)
    fit = owner.build(args, installed=(files['boot-data.bin'], settings))
    members = checked_members((work / 'filesystem.elf').read_bytes(),
                              (args.work / 'owner.bin').read_bytes(), files, settings, result, fit)

    # Exercise the kernel's current parser and backing limits in a private
    # scratch directory. The live envelope must never be offered for launch
    # with an installed partition request.
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        scratch = Path(tmp)
        packed = image.pack_envelope('development', members['filesystem.elf'], members, None)
        (scratch / 'envelope.bin').write_bytes(packed)
        geometry = image.check_source_geometry('development', scratch, str(args.zig),
                                               dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=tmp))
    return dict(profile='installed', members={k: image.digest(v) for k, v in members.items()},
                geometry=geometry, owner_bytes=fit['owner_bytes'], runtime_bytes=fit['runtime_bytes'],
                stack_bytes=fit['stack_bytes'])
