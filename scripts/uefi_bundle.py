#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Inspect, prepare or verify a FAT32 preview, or stage it on a stopped disposable disk."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile

from deps import ROOT
from storage_gpt import validate_guids

sys.path[:0] = [str(ROOT / 'pkg-mgr'), str(ROOT / 'sys-init/scripts')]
import base_install
import offline_base
from offline_base import image
import first_boot
import installed_partition
import installed_session

SIZE = 256 * 1024 * 1024
SCHEMA = 'aether-esp-preview-v1'
NAMES = ('EFI/BOOT/BOOTX64.EFI', 'limine.conf', 'BOOT/AETHER',
         'BOOT/PROTECT.BIN', 'BOOT/DISPLAY.BIN', 'BOOT/LIFE.BIN',
         'BOOT/SMP.BIN', 'BOOT/NATIVE.BIN', 'BOOT/AETHER.TXT',
         'BOOT/LIMINE.TXT', 'BOOT/TARGET.BIN')
digest = image.digest


class PreviewError(ValueError):
    """Fixed messages safe to show to the developer."""


def inventory(payload):
    return {name: dict(bytes=len(data), sha256=digest(data))
            for name, data in zip(NAMES[:-1], payload, strict=True)}


def selection(guids, pool, leaf, installation, report_pin, payload, *, installed=None):
    if not re.fullmatch('[0-9a-f]{96}', guids):
        raise ValueError('Invalid GPT identity')
    validate_guids(bytes.fromhex(guids))
    if (pool == leaf or any(type(n) is not int or not 0 < n < 2**64 for n in (pool, leaf))):
        raise ValueError('Invalid pool or leaf GUID')
    record = dict(schema=SCHEMA, target='x86_64-aether', runtime='development',
                  gpt_guids=guids, pool_guid=pool, leaf_guid=leaf,
                  root='rpool/ROOT/default', installation=installation,
                  esp_first_lba=2048, esp_bytes=SIZE,
                  image_report_sha256=report_pin, members=inventory(payload))
    if installed is not None:
        record.update(schema='aether-esp-installed-v1', runtime='installed', installed=installed)
    raw = (json.dumps(record, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')
    return [*payload, raw]


def authorize(files, pin, record_pin):
    if digest(files[-1]) != pin:
        raise PreviewError('Selection changed. Review the target and build before preparing a new preview.')
    selected = json.loads(files[-1])
    if (selected['installation']['record_sha256'] != record_pin
            or selected['members'] != inventory(files[:-1])):
        raise PreviewError('The selected files or installation record changed. Check the reviewed pins.')


def modules(iso, report, kernel, native):
    """The image receipt pins the ISO, but does not hash these four modules separately."""
    path = iso / 'image/aether.iso'
    tool = shutil.which('xorriso')
    if (not tool or image.identity(Path(tool)) != report['tools']['xorriso']['sha256']
            or digest(image.read_member(iso, 'image/aether.iso', 32 << 20)) != report['iso_sha256']):
        raise ValueError('Wrong optical image or build tool')
    result = []
    for name in ('protection.bin', 'display.bin', 'lifecycle.bin', 'smp-supervisor.bin'):
        data = image.read_member(iso, 'image/boot/' + name, 4128 if name == 'lifecycle.bin' else 4096)
        result.append(data)
    # Read fixed ISO paths to stdout. Never extract a supplied path or mount media.
    paths = ('aether', 'protection.bin', 'display.bin', 'lifecycle.bin', 'smp-supervisor.bin', 'native-c.bin')
    for name, data in zip(paths, [kernel, *result, native], strict=True):
        command = [tool, '-no_rc', '-indev', 'stdio:' + str(path), '-osirrox', 'on',
                   '-concat', 'overwrite', '-', '/boot/' + name, '--', '-end']
        if subprocess.check_output(command, stderr=subprocess.DEVNULL, timeout=15) != data:
            raise ValueError('Boot module differs from the selected image')
    life = result[2]
    if len(life) <= 32 or life[:32] != struct.pack('<8sIIQII', b'AELIFE01', 1, 1, 0x400000, len(life) - 32, 0):
        raise ValueError('Wrong lifecycle module')
    return result


def installed_payload(args, identity, items, live_kernel):
    """Reconstruct #275 from the reviewed receipt and the original offline base."""
    root = args.installed_build.absolute()
    raw = image.read_member(root, 'engine.json', 1 << 20)
    if digest(raw) != args.installed_receipt_sha256:
        raise PreviewError('Installed build receipt changed. Check the reviewed digest.')
    report = json.loads(raw, object_pairs_hook=offline_base.unique)
    fixture = getattr(args, 'settings_fixture', None)
    if report.get('settings_fixture') != fixture or ('settings_fixture' in report and
                                                     fixture not in ('missing', 'corrupt')):
        raise ValueError('Wrong installed settings fixture')
    session = report['session']
    expected = dict(identity, pool_guid=args.pool_guid, leaf_guid=args.leaf_guid, dataset='rpool/ROOT/home')
    if report['installed'] != expected or session['profile'] != 'installed':
        raise ValueError('Wrong installed root or base')

    original, owner, shell, data, settings, _ = items
    files = {'filesystem.elf': original, 'owner.bin': owner, 'zsh.elf': shell,
             'helper.elf': shell, 'boot-data.bin': data}
    engine = image.read_member(root, 'filesystem.elf', offline_base.LIMITS['filesystem.elf'])
    supervisor = image.read_member(root, 'owner/owner.bin', offline_base.LIMITS['owner.bin'])
    fit = json.loads(image.read_member(root, 'owner/owner.json', 1 << 20),
                     object_pairs_hook=offline_base.unique)
    members = installed_session.checked_members(engine, supervisor, files, settings, report, fit)
    if (session['members'] != {k: digest(v) for k, v in members.items()}
            or report['bytes'] != len(engine) or session['owner_bytes'] != len(supervisor)
            or image.read_member(root, 'owner/first-boot.bin', 80) != settings):
        raise ValueError('Wrong early service or settings')

    native = installed_session.envelope(members)
    if image.read_member(root, 'envelope.bin') != native:
        raise ValueError('Installed envelope differs from the selected members')
    kernel = image.read_member(root, 'bin/aether')
    pins = installed_partition.selection(args.installed_backing, bytes.fromhex(args.gpt_guids),
                                         args.pool_guid, args.leaf_guid, native)
    target = dict(backing=args.installed_backing, gpt=args.gpt_guids, envelope_sha256=pins[:32].hex(),
                  target_sha256=pins[32:].hex(), kernel_sha256=digest(kernel))
    if (session['kernel'] != target or kernel == live_kernel
            or kernel[:7] != b'\x7fELF\x02\x01\x01' or kernel[18:20] != b'\x3e\x00'):
        raise ValueError('Wrong installed kernel or target')
    binding = dict(backing=args.installed_backing, receipt_sha256=digest(raw),
                   target_sha256=target['target_sha256'])
    if fixture:
        binding['settings_fixture'] = fixture
    return kernel, native, binding


def inputs(args):
    build = args.build.absolute()
    iso = build / 'iso'
    settings = first_boot.read(args.settings)
    identity, items = base_install.installation(build, args.install_lock_sha256, settings=settings)
    raw = image.read_member(iso, 'image.json', 1 << 20)
    report = json.loads(raw, object_pairs_hook=offline_base.unique)
    if (report['schema'] != image.SCHEMA or report['role'] != 'development'
            or report['status'] != 'prepared' or report['build_child_reaped'] is not True
            or report['source_artifact_lock_sha256'] != identity['manifest_sha256']
            or report['kernel_sources'] != image.kernel_sources()
            or report['boot_inputs'] != image.boot_pins()):
        raise ValueError('A matching development image is required')
    kernel = image.read_member(iso, 'image/bin/aether')
    if (digest(kernel) != report['kernel_sha256'] or kernel[:7] != b'\x7fELF\x02\x01\x01'
            or kernel[18:20] != b'\x3e\x00'):
        raise ValueError('Kernel does not match the x86_64 image')
    engine, owner, shell, data, _, _ = items
    members = {'owner.bin': owner, 'zsh.elf': shell, 'helper.elf': shell, 'boot-data.bin': data}
    native = image.pack_envelope('development', engine, members, report['envelope_sha256'])
    config = ('timeout: 0\nserial: yes\n\n/Aether\n    protocol: limine\n'
              '    path: boot():/BOOT/AETHER\n    resolution: 800x600x32\n' +
              ''.join(f'    module_path: boot():/{name}\n' for name in NAMES[3:8])).encode('ascii')
    loader, notice = (image.read_member(ROOT / '.deps', name)
                      for name in ('limine/BOOTX64.EFI', 'limine/LICENSE'))
    if digest(loader) != image.BOOT_PINS['limine/BOOTX64.EFI'] or digest(notice) != image.BOOT_PINS['limine/LICENSE']:
        raise ValueError('Boot dependency changed')
    shared = modules(iso, report, kernel, native)
    binding = None
    if args.installed_build is not None:
        kernel, native, binding = installed_payload(args, identity, items, kernel)
    payload = [loader, config, kernel, *shared, native, image.read_member(ROOT, 'LICENSE', 16384), notice]
    return selection(args.gpt_guids, args.pool_guid, args.leaf_guid, identity, digest(raw), payload,
                     installed=binding)


def compile_tool(tmp):
    lib, tool = tmp / 'libuefi_bundle.rlib', tmp / 'uefi-preview'
    rust = ['rustc', '+1.98.0', '--edition=2024', '-O']
    subprocess.run([*rust, '--crate-type=rlib', '--crate-name=uefi_bundle',
                    ROOT / 'userland/experiments/uefi-bundle.rs', '-o', lib], check=True)
    subprocess.run([*rust, ROOT / 'scripts/uefi_preview.rs', '--extern', f'uefi_bundle={lib}',
                    '-o', tool], check=True)
    return tool


def packet(files):
    # Use a stable FAT serial derived from the externally reviewed selection.
    return hashlib.sha256(files[-1]).digest()[:4] + b''.join(
        struct.pack('<I', len(data)) + data for data in files)


def verify(tool, files, path):
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_size != SIZE or before.st_nlink != 1:
        raise PreviewError('Expected a single regular 256 MiB preview file.')
    checksum = hashlib.sha256()
    with path.open('rb') as stream, subprocess.Popen([tool, 'verify'], stdin=subprocess.PIPE) as child:
        try:
            with child.stdin:
                child.stdin.write(packet(files))
                for _ in range(SIZE // (1 << 20)):
                    chunk = stream.read(1 << 20)
                    checksum.update(chunk)
                    child.stdin.write(chunk)
        except BrokenPipeError:
            raise PreviewError('Readback failed. Keep this preview out of use.') from None
        after = os.fstat(stream.fileno())
        if (child.wait() or stream.read(1) or not os.path.samestat(before, after)
                or not os.path.samestat(after, path.lstat()) or before.st_ctime_ns != after.st_ctime_ns):
            raise PreviewError('Incomplete or changed ESP preview. Check the original build.')
    return checksum.hexdigest()


def prepare(tool, files, path):
    # Publish only after a complete, successful second pass. Never replace an existing file.
    if os.path.lexists(path):
        raise FileExistsError('Use a fresh preview directory')
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        candidate = Path(tmp) / 'esp.fat'
        with candidate.open('xb') as stream:
            subprocess.run([tool, 'prepare'], input=packet(files), stdout=stream, check=True)
        checksum = verify(tool, files, candidate)
        os.link(candidate, path)
    return checksum


def main():
    parser = image.Usage(description=__doc__, epilog='See docs/NATIVE-UEFI-BUNDLE.md for the review procedure.')
    parser.add_argument('--version', action='version', version=SCHEMA)
    parser.add_argument('action', choices=('inspect', 'prepare', 'verify', 'stage'))
    parser.add_argument('--build', type=Path, required=True)
    parser.add_argument('--settings', type=Path, required=True)
    parser.add_argument('--install-lock-sha256', required=True)
    parser.add_argument('--gpt-guids', required=True, help='disk, EFI and ZFS GUIDs in GPT byte order, as hex')
    parser.add_argument('--pool-guid', type=int, required=True)
    parser.add_argument('--leaf-guid', type=int, required=True)
    parser.add_argument('--installed-build', type=Path, help='matched installed kernel and session build')
    parser.add_argument('--settings-fixture', choices=('missing', 'corrupt'),
                        help='TEST ONLY: match a sealed settings writer for a disposable target')
    parser.add_argument('--installed-receipt-sha256', help='reviewed engine.json SHA-256')
    parser.add_argument('--installed-backing', type=int, help='selected direct backing identity')
    parser.add_argument('--install-record-sha256')
    parser.add_argument('--selection-sha256')
    parser.add_argument('--work', type=Path, help='private preview directory under userland/build')
    parser.add_argument('--media', type=Path, help='stopped QEMU media directory for stage only')
    parser.add_argument('--cold-receipt-sha256', help='reviewed cold-run/result.json SHA-256')
    parser.add_argument('--preview-sha256', help='reviewed installed esp.fat SHA-256')
    args = parser.parse_args()
    staging = (args.media, args.cold_receipt_sha256, args.preview_sha256)
    if args.action == 'stage':
        if not all(staging) or args.installed_build is None:
            parser.error('Stage requires installed inputs, --media, --cold-receipt-sha256 and --preview-sha256')
    elif any(value is not None for value in staging):
        parser.error('Only stage accepts media, cold receipt and preview pins')
    installed = (args.installed_build, args.installed_receipt_sha256, args.installed_backing)
    if args.settings_fixture and not all(installed):
        parser.error('A settings fixture requires the bound installed build')
    if any(value is not None for value in installed) and not all(installed):
        parser.error('Use --installed-build, --installed-receipt-sha256 and --installed-backing together')
    pins = (args.install_record_sha256, args.selection_sha256, args.work)
    if (args.action == 'inspect' and any(pin is not None for pin in pins)
            or args.action != 'inspect' and not all(pins)):
        parser.error('Prepare, verify and stage require --install-record-sha256, --selection-sha256 and --work')
    files = inputs(args)
    result = dict(selection_sha256=digest(files[-1]))
    if args.action == 'inspect':
        result['selection'] = json.loads(files[-1])
    else:
        authorize(files, args.selection_sha256, args.install_record_sha256)
        work = args.work.absolute()
        if (work.parent != ROOT / 'userland/build' or work.parent.resolve(strict=True) != work.parent
                or work.name in ('.', '..')):
            raise ValueError('Use a direct child of userland/build')
        if args.action == 'prepare':
            work.mkdir(mode=0o700)
        if work.resolve(strict=True) != work or not work.is_dir() or work.stat().st_mode & 0o077:
            raise ValueError('Use a private directory')
        with tempfile.TemporaryDirectory() as tmp:
            tool = compile_tool(Path(tmp))
            operation = prepare if args.action == 'prepare' else verify
            result['preview_sha256'] = operation(tool, files, work / 'esp.fat')
        if args.action == 'stage':
            import uefi_stage
            if result['preview_sha256'] != args.preview_sha256:
                raise PreviewError('Preview differs from the reviewed SHA-256.')
            try:
                result['stage_receipt_sha256'] = uefi_stage.stage(
                    args.media, args.cold_receipt_sha256, json.loads(files[-1]),
                    args.selection_sha256, work / 'esp.fat', args.preview_sha256)
            except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError):
                raise PreviewError('Staging stopped. Reconcile the disk and receipts before further use.') from None
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    try:
        main()
    except PreviewError as error:
        print('[ERROR]', error, file=sys.stderr)
        sys.exit(1)
    except (ValueError, KeyError, TypeError, OSError, RecursionError, subprocess.SubprocessError,
            offline_base.Blocked):
        print('[ERROR] Cannot complete the EFI preview. Check the build, settings, pins and work directory.',
              file=sys.stderr)
        sys.exit(1)
