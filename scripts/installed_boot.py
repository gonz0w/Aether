#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Boot one reviewed, stopped Aether disk in offline QEMU and check serial Zsh."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile

from deps import DEPS, LOCK, ROOT, verify
import installed_partition as installed
import storage_claim as claim
import storage_gpt as gpt
import storage_inventory as inventory
import storage_partition as partition
import storage_roots as roots
import uefi_stage as stage

sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
import first_boot
import persistent_zsh_serial as serial

INPUTS = (b'print -r -- "INSTALLED $AETHER_HOSTNAME $TERM $LC_ALL $TZ $HOME"\r',
          b'exit 0\r')
COMMANDS = {
    'check': INPUTS,
    'save': (INPUTS[0], b'print -rn -- abcdef > saved; print "WRITE $?"\r',
             b'pkg import; print "IMPORT $?"\r', INPUTS[1]),
    'readback': (INPUTS[0], b'cat saved; print " SAVED $?"\r',
                 b'pkg verify; print "VERIFY $?"\r',
                 b'/pkg/bytecount --decimal < /home/saved; print "RUN $?"\r', INPUTS[1]),
}
FIXTURE_EXITS = {'missing': 201, 'corrupt': 202, 'unavailable': 204}
OWNER = re.compile(rb'AETHER DEVELOPMENT OWNER v=1 requests=\d+ descendants=(\d+) '
                   rb'root_status=0 pipe_cleanup=0 mode_cleanup=0\n')


class InvalidSettings(ValueError):
    """The local build failed preflight before this launcher started QEMU."""


class StartupFailure(RuntimeError):
    """The engine exited before shell admission and the stopped disk was checked."""


def admit(media, stage_pin, inspection, build, save_pin=None, *, fixture=None):
    """The reviewed stage receipt binds both the cold export and the installed selection."""
    if not re.fullmatch('[0-9a-f]{64}', stage_pin):
        raise ValueError('Missing stage pin')
    receipt = roots.checked_json(media / 'esp-stage/result.json', stage_pin)
    selected = roots.checked_json(inspection)['selection']
    raw = (json.dumps(selected, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')
    if (receipt['state'] != 'staged and verified'
            or receipt['first_lba'] * 512 != stage.START or receipt['bytes'] != stage.SIZE
            or hashlib.sha256(raw).hexdigest() != receipt['selection_sha256']):
        raise ValueError('Wrong stage or selection')
    installed.fixture_binding(fixture, selected['installed'])
    if fixture and save_pin is not None:
        raise ValueError('Cannot reboot an installed fixture')
    try:
        settings = claim.read_fixed(build / 'owner/first-boot.bin', 80)
        if hashlib.sha256(settings).hexdigest() != selected['installation']['first_boot_sha256']:
            raise ValueError
        hostname = first_boot.hostname(settings)
    except (OSError, ValueError, KeyError, TypeError):
        raise InvalidSettings('Missing, invalid or mismatched first-boot settings.') from None
    cold, _ = stage.admission(media, receipt['cold_receipt_sha256'], selected)
    before = receipt['after']
    if receipt['before'] != cold or before[:2] != cold[:2]:
        raise ValueError('Staged disk differs from the exported backing')

    member = selected['members']['BOOT/NATIVE.BIN']
    envelope = claim.read_fixed(build / 'envelope.bin', member['bytes'])
    pins = bytes.fromhex(member['sha256'] + selected['installed']['target_sha256'])
    target = (bytes.fromhex(selected['gpt_guids']), selected['pool_guid'], selected['leaf_guid'],
              envelope, pins)
    generation = secrets.randbelow(2**64 - 1) + 1
    protected = None
    if save_pin is not None:
        # Reconstruct the first plan from the original staged observation.
        saved = roots.checked_json(media / 'installed-run/result.json', save_pin)
        original = installed.launch_plan(before, saved['generation'], *target)
        protected = saved['protected_sha256']
        if (saved.get('mode') != 'save' or saved['state'] != 'exported and stopped'
                or saved['stage_receipt_sha256'] != stage_pin or saved['before'] != before
                or saved['after'][:2] != before[:2] or saved['after'][4] == before[4]
                or saved['plan_sha256'] != hashlib.sha256(original).hexdigest()
                or not re.fullmatch('[0-9a-f]{64}', protected) or saved['generation'] == generation):
            raise ValueError('Invalid installed export or reused generation')
        before = saved['after']
    plan = installed.launch_plan(before, generation, *target)
    return before, plan, hostname, receipt['preview_sha256'], protected


def verify_esp(disk, digest):
    actual = hashlib.sha256()
    for offset in range(stage.START, stage.START + stage.SIZE, stage.CHUNK):
        actual.update(stage.read_at(disk, offset, stage.CHUNK))
    if actual.hexdigest() != digest:
        raise ValueError('EFI bundle changed')


def command(out, qemu, variables, fds):
    # Both fdset entries refer to one disk. QEMU probes read-only before opening writable.
    return [qemu, '-no-user-config', '-nodefaults', '-machine', 'pc-q35-11.1',
            '-accel', 'tcg', '-cpu', 'qemu64', '-smp', '1', '-m', '256M',
            '-drive', f'if=pflash,format=raw,readonly=on,file={DEPS / "firmware/code.fd"}',
            '-drive', f'if=pflash,format=raw,file={variables}',
            '-add-fd', f'fd={fds[0]},set=3', '-add-fd', f'fd={fds[1]},set=3',
            '-drive', 'if=none,id=root,format=raw,cache=writeback,file=/dev/fdset/3',
            '-device', 'virtio-blk-pci,drive=root,addr=0x6,disable-modern=on,'
                       'logical_block_size=512,physical_block_size=512,bootindex=1',
            '-fw_cfg', f'name=opt/org.aether/installed-plan,file={out / "plan.bin"}',
            '-fw_cfg', f'name=opt/org.aether/installed-snapshot,file={out / "snapshot.bin"}',
            '-object', 'rng-random,id=random,filename=/dev/urandom',
            '-device', 'virtio-rng-pci,rng=random,addr=0x4,disable-modern=on,max-bytes=1048576,period=1000',
            '-rtc', 'base=2026-12-13T12:00:00,clock=vm', '-boot', 'strict=on',
            '-nic', 'none', '-device', 'VGA,addr=0x1', '-display', 'none',
            '-serial', 'stdio', '-monitor', 'none', '-no-reboot', '-no-shutdown']


def check(raw, transport, hostname, mode='check'):
    if (transport['status'] != 'complete' or transport['terminal'] != 'halt'
            or not all(transport[k] is True for k in ('host_stop_confirmed', 'group_absent', 'capture_complete'))
            or transport['returncode'] not in (0, -15)
            or [s['accepted_bytes'] for s in transport['input_stages']] != list(map(len, COMMANDS[mode]))):
        raise ValueError('Incomplete session or uncertain shutdown')
    text = raw.replace(b'\r', b'')
    expected = b'\nINSTALLED ' + hostname + b' vt100 C UTC0 /home\n'
    prompts = text.split(serial.PROMPT)
    descendants = int(mode == 'readback')
    if (len(prompts) != len(COMMANDS[mode]) + 1 or prompts[1].count(expected) != 1
            or OWNER.findall(prompts[-1]) != [str(descendants).encode()]
            or not serial.HALT.search(prompts[-1])
            or text.count(b'AETHER NATIVE BLOCK PASS') != 1 or b'AETHER PANIC:' in text):
        raise ValueError('Missing settings, Owner cleanup or halt')
    if mode == 'save':
        if (prompts[2].count(b'\nWRITE 0\n') != 1
                or prompts[3].count(b'\ninstalled bytecount 0.1\nIMPORT 0\n') != 1):
            raise ValueError('Missing home write or package import')
    if mode == 'readback':
        if (prompts[2].count(b'\nabcdef SAVED 0\n') != 1
                or prompts[3].count(b'\nverified bytecount 0.1\nVERIFY 0\n') != 1
                or b'\ninstalled ' in text
                or len(re.findall(rb'\n6\n(?:NATIVE (?:terminal|CLEANUP) [^\n]*\n)*RUN 0\n', prompts[4])) != 1):
            raise ValueError('Missing saved file, package verification or execution')
    for index in range(2 + descendants):
        slot = str(index).encode()
        section = prompts[4] if index == 2 else prompts[-1]
        if (section.count(b'NATIVE terminal slot=' + slot + b' generation=1 kind=1 detail=0\n') != 1
                or section.count(b'NATIVE CLEANUP v=1 slot=' + slot + b' generation=1 phase=7 ') != 1):
            raise ValueError('Missing worker reclamation')


def startup_exit(raw, transport, *, fixture=False):
    """Recognize a failed ordinary capture, never a successful boot or a specific disk fault."""
    if fixture:
        if (transport.get('status') != 'complete' or transport.get('terminal') != 'startup-failure'
                or 'error' in transport):
            return None
    elif (transport.get('status') != 'failed' or transport.get('terminal') is not None
          or transport.get('error') != 'unexpected guest panic'):
        return None
    if ('stop_error' in transport or 'terminal_error' in transport
            or transport.get('returncode') not in (0, -15)
            or not all(transport.get(key) is True for key in (
                'host_stop_confirmed', 'group_absent', 'capture_complete', 'stop_signal_sent',
                'stdout_eof', 'stderr_eof'))
            or transport.get('input_bytes') != 0 or transport.get('input_stages') != []
            or 'first_prompt_offset' in transport):
        return None
    if (not raw.endswith(b'\n' + serial.STARTUP_FAILURE + b'\n')
            or any(marker in raw for marker in (serial.PROMPT, b'AETHER NATIVE BLOCK PASS',
                                                b'NATIVE init halted', b'AETHER DEVELOPMENT OWNER'))
            or raw.count(b'AETHER PANIC:') != 1 or raw.count(b'NATIVE MEMORY admitted') != 1
            or raw.count(b'NATIVE terminal') != 1):
        return None
    admitted = re.search(rb'^NATIVE MEMORY admitted slot=0 generation=1 used=\d+ remaining=\d+\n', raw, re.M)
    exited = re.search(rb'^NATIVE terminal slot=0 generation=1 kind=1 detail=([1-9]\d{0,2})\n', raw, re.M)
    if not admitted or not exited or admitted.end() > exited.start():
        return None
    status = int(exited[1])
    return status if status <= 255 else None


def session(out, qemu, fds, hostname, mode):
    with tempfile.TemporaryDirectory(dir=out) as temp:
        variables = Path(temp) / 'vars.fd'
        shutil.copyfile(DEPS / 'firmware/vars.fd', variables)
        argv = command(out, qemu, variables, fds)
        roots.save_json(out / 'qemu.json', dict(argv=argv, qemu_sha256=roots.digest(qemu)))
        fixture = mode in FIXTURE_EXITS
        raw, transport = serial.capture(argv, file_limit=gpt.DISK_BYTES, failure=fixture,
                                        inputs=() if fixture else COMMANDS[mode], pass_fds=fds)
        roots.save_json(out / 'transport.json', transport)
        claim.write_new(out / 'uart.bin', raw)
        engine_exit = startup_exit(raw, transport, fixture=fixture)
        if engine_exit is not None:
            return engine_exit
        if fixture:
            raise ValueError('Missing installed fixture refusal')
        check(raw, transport, hostname, mode)


def run_locked(media, before, plan, hostname, stage_pin, qemu, esp_pin, *,
               mode='check', save_pin=None, prior_protected=None):
    path = media / 'blank.raw'
    if inventory.identity(path.lstat()) != before[:4]:
        raise ValueError('Target identity changed')
    out = media / ('installed-reboot' if mode == 'readback' else 'installed-run')
    # A close of ANY descriptor on this inode releases this process's record
    # lock. Keep both handles open until the guest is reaped and reconciled.
    with open(path, 'r+b', buffering=0, opener=inventory.open_direct) as disk, \
            open(path, 'rb', buffering=0, opener=inventory.open_direct) as probe:
        claim.lock_target(disk)
        if (inventory.identity(os.fstat(probe.fileno())) != before[:4]
                or inventory.observe([disk])[0] != before):
            raise ValueError('Stopped backing differs from staging')
        partition.verify_metadata(disk, plan)
        verify_esp(disk, esp_pin)
        protected = partition.protected_digest(disk)
        if mode == 'readback' and (protected != prior_protected or not save_pin):
            raise ValueError('Protected bytes differ from prior export')
        out.mkdir(mode=0o700)
        claim.write_new(out / 'plan.bin', plan)
        claim.write_new(out / 'snapshot.bin', plan[8:120])
        result = dict(stage_receipt_sha256=stage_pin, before=before, protected_sha256=protected,
                      plan_sha256=hashlib.sha256(plan).hexdigest(),
                      generation=int.from_bytes(plan[16:24], 'little'))
        if mode != 'check':
            result['mode'] = mode
        if mode == 'readback':
            result['save_receipt_sha256'] = save_pin
        stage.save(out / 'attempt.json', result)
        engine_exit = session(out, qemu, (disk.fileno(), probe.fileno()), hostname, mode)
        os.fsync(disk.fileno())
        after = inventory.observe([disk])[0]
        if after[:2] != before[:2]:
            raise ValueError('Disk identity changed')
        protected_after = partition.protected_digest(disk)
        if engine_exit is not None:
            failure = dict(schema='aether-installed-startup-failure-v1', plan_sha256=result['plan_sha256'],
                           engine_exit=engine_exit, export='unknown', after=after,
                           protected_after_sha256=protected_after)
            if mode in FIXTURE_EXITS:
                failure.update(installed.fixture_binding(mode))
                disk_ok = after == before if mode == 'unavailable' else after[4] != before[4]
                failure['expected_refusal'] = (engine_exit == FIXTURE_EXITS[mode]
                                               and disk_ok and protected_after == protected)
            stage.save(out / 'failure.json', failure)
            change = ' The protected bytes changed.' if protected_after != protected else ''
            reason = 'Installed filesystem startup failed'
            if mode == 'unavailable' and engine_exit == FIXTURE_EXITS[mode]:
                reason = 'Root pool import failed because the root device was unavailable'
                if after != before:
                    change += ' The disk changed unexpectedly.'
            raise StartupFailure(f'{reason} (engine exit {engine_exit}).'
                                 f'\n        QEMU stopped. Pool export is unknown.{change}')
        if protected_after != protected:
            raise ValueError('Protected bytes changed')
        if mode == 'save' and after[4] == before[4]:
            raise ValueError('Save left the disk unchanged')
        result.update(after=after, state='exported and stopped')
    stage.save(out / 'result.tmp', result)
    os.rename(out / 'result.tmp', out / 'result.json')
    return result


def launch(args):
    media = args.media.absolute()
    if (media.parent != ROOT / 'userland/build' or media.resolve(strict=True) != media
            or not media.is_dir() or media.stat().st_mode & 0o077 or media.stat().st_uid != os.getuid()
            or any(c in str(media) for c in ',\r\n')):
        raise ValueError('Expected a private direct media directory')
    save_pin = args.reboot_from_sha256
    fixture = getattr(args, 'fixture', None)
    mode = 'readback' if save_pin is not None else 'save' if args.save else fixture or 'check'
    before, plan, hostname, esp_pin, prior_protected = admit(
        media, args.stage_receipt_sha256, args.selection, args.installed_build, save_pin, fixture=fixture)
    verify()
    qemu = shutil.which('qemu-system-x86_64')
    if not qemu or subprocess.check_output([qemu, '--version'], text=True, timeout=5).splitlines()[0] != (
            'QEMU emulator version ' + LOCK['qemu']):
        raise ValueError('Unexpected QEMU version')
    print(f'[INFO] Booting disposable disk {before[0]} with writable OpenZFS.', file=sys.stderr)
    run_locked(media, before, plan, hostname, args.stage_receipt_sha256, qemu, esp_pin,
               mode=mode, save_pin=save_pin, prior_protected=prior_protected)
    directory = 'installed-reboot' if mode == 'readback' else 'installed-run'
    print(json.dumps(dict(schema='aether-installed-boot-v1',
                          result_sha256=roots.digest(media / directory / 'result.json'))))


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, '[ERROR] Check the required launch arguments.\n')


def main(argv):
    parser = Usage(description=__doc__, allow_abbrev=False,
                   epilog='Single use. See docs/NATIVE-INSTALLED-ENGINE.md for preparation and recovery.')
    parser.add_argument('--version', action='version', version='aether-installed-boot-v1')
    parser.add_argument('--media', type=Path, required=True, help='private staged QEMU media directory')
    parser.add_argument('--stage-receipt-sha256', required=True, help='reviewed esp-stage/result.json digest')
    parser.add_argument('--selection', type=Path, required=True, help='saved installed inspection JSON')
    parser.add_argument('--installed-build', type=Path, required=True, help='matching installed build directory')
    action = parser.add_mutually_exclusive_group()
    installed.fixture_options(action)
    action.add_argument('--save', action='store_true', help='write a home file and install bytecount')
    action.add_argument('--reboot-from-sha256', help='verify persistence using the reviewed save result digest')
    try:
        launch(parser.parse_args(argv))
    except InvalidSettings as error:
        print('[ERROR]', error, 'QEMU did not start. Check owner/first-boot.bin against the reviewed installation.',
              file=sys.stderr)
        return 1
    except StartupFailure as error:
        print('[ERROR]', error, file=sys.stderr)
        print('        Keep the disk detached. Do not retry. Review failure.json.\n'
              '        For local access, use the separate live ISO.', file=sys.stderr)
        return 1
    except (OSError, ValueError, KeyError, TypeError, IndexError, RuntimeError, subprocess.SubprocessError):
        print('[ERROR] Installed boot incomplete. Confirm QEMU stopped and reconcile the disk before reuse.',
              file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
