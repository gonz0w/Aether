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


def envelope(members):
    """Keep installed boot and preview reconstruction on the same wire format."""
    return b'AENFS015' + image.pack_envelope('development', members['filesystem.elf'], members, None)[8:]


def build(work, source, settings, result, tools, backing, guids):
    files = offline_base.inputs(source, result['installed']['manifest_sha256'])
    paths = {name: Path(tools[name]['path']) for name in ('zig', 'rustc', 'objdump', 'objcopy')}
    args = SimpleNamespace(role='development', work=work / 'owner',
                           terminfo=source / 'assets/vt100', linker=Path(tools['lld']['path']), **paths)
    fit = owner.build(args, installed=(files['boot-data.bin'], settings))
    members = checked_members((work / 'filesystem.elf').read_bytes(),
                              (args.work / 'owner.bin').read_bytes(), files, settings, result, fit)

    # Only the installed parser admits this envelope. A build without a
    # target selection checks the same geometry and discards the envelope.
    packed = envelope(members)
    with tempfile.TemporaryDirectory(dir=work) as tmp:
        scratch = Path(tmp)
        (scratch / 'envelope.bin').write_bytes(packed)
        environment = dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=tmp)
        geometry = image.check_source_geometry('development', scratch, str(args.zig),
                                               environment, installed=True)
        session = dict(profile='installed', members={k: image.digest(v) for k, v in members.items()},
                       geometry=geometry, owner_bytes=fit['owner_bytes'], runtime_bytes=fit['runtime_bytes'],
                       stack_bytes=fit['stack_bytes'])
        if backing is not None:
            session['kernel'] = kernel(work, packed, result['installed'], backing, guids,
                                       str(args.zig), scratch, environment)
        return session


def kernel(work, packed, roots, backing, guids, zig, scratch, environment):
    import installed_partition

    pins = installed_partition.selection(backing, guids, roots['pool_guid'], roots['leaf_guid'], packed)
    path = work / 'envelope.bin'
    path.write_bytes(packed)
    command = [zig, 'build', 'installed-kernel', '-p', str(work),
               '--cache-dir', str(scratch / 'cache'), '--global-cache-dir', str(scratch / 'global'),
               '-Dsmp=false', f'-Dnative-c-image={path}', f'-Dnative-installed={pins.hex()}',
               '-Dnative-package-hash=true']
    command.extend(f'-D{flag}=true' for flag in image.KERNEL_FLAGS)
    image.run_tool(command, environment, work / 'logs/installed-kernel.log', cwd=image.ROOT)
    if image.identity(path) != pins[:32].hex():
        raise ValueError('Installed payload changed during kernel build')
    return dict(backing=backing, gpt=guids.hex(), envelope_sha256=pins[:32].hex(),
                target_sha256=pins[32:].hex(), kernel_sha256=image.identity(work / 'bin/aether'))
