# SPDX-License-Identifier: BSD-2-Clause
"""Personal VM contract checks. These tests do not boot QEMU."""
import hashlib
import json
import os
from pathlib import Path
import select
import signal
import socket
import subprocess
import sys
import tempfile
import termios
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import personal_vm as app

CLEAN = (b'\nNATIVE CLEANUP v=1 slot=0 generation=1 phase=7 selected=10 pages=16384 reclaimed=4\n'
         b'AETHER DEVELOPMENT OWNER v=1 requests=1 descendants=2 root_status=0 pipe_cleanup=0 mode_cleanup=0\n'
         b'NATIVE init halted ticks=21000 idle=100 reclaimed=4\nAETHER NATIVE BLOCK PASS\n')


class SlateSelection(unittest.TestCase):
    def test_slate_refuses_the_seat_without_recovery_notification(self):
        from desktop_selection import network_slate
        manifest = '7aa11cf9c8659e47ceb08b8373ba5217d2ac96da0aaa8b4c05cd694599cfcdea'
        failed = '306db737d34cffc2ccb28a65183c6b56ef7f322709c6b6b0e053730f97cf0cdf'
        with self.assertRaises(ValueError):
            network_slate((manifest, failed), True)
        corrected = '2ad6e091545f4f367702e860647248329e6411b627ec5bad3f263c738bff0cee'
        self.assertTrue(network_slate((manifest, corrected), True))

    def test_network_slate_requires_the_complete_package_and_peer(self):
        from desktop_selection import NETWORK_SLATE, network_slate
        from personal_vm_kit import network_flags
        manifest, receipt = NETWORK_SLATE
        self.assertTrue(network_slate(NETWORK_SLATE, True))
        for pins in [(manifest, 'other'), ('other', receipt), (receipt, manifest), (manifest,)]:
            with self.assertRaises(ValueError):
                network_slate(pins, True)
        with self.assertRaises(ValueError):
            network_slate(NETWORK_SLATE, False)
        self.assertFalse(network_slate(('old', 'pair'), True))
        self.assertFalse(network_slate(None, False))
        with self.assertRaises(ValueError):
            network_flags(None, True)
        self.assertEqual(network_flags(None, False), ())
        self.assertEqual(network_flags('pin', False), ('native-desktop-network',))
        self.assertEqual(network_flags('pin', True), ('native-desktop-network', 'native-network-slate'))


class PersonalVM(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / 'my VM'
        self.home.mkdir(mode=0o700)
        (self.home / 'install').mkdir()
        self.disk = self.home / app.DISK
        for name in (*app.BOOT, app.DISK):
            (self.home / name).write_bytes(name.encode())
        self.state = self.home / 'state.json'
        self.record = dict(version=1, generation=0, kit='1' * 64,
                           boot={p: app.vm.digest(self.home / p) for p in app.BOOT},
                           disk=app.vm.digest(self.disk), identity=app.identity(self.disk))
        self.state.write_bytes(app.vm.packed(self.record))
        self.args = SimpleNamespace(directory=self.home)

    def test_network_requires_matching_kit_and_live_binary_before_claim(self):
        import personal_vm_network as network
        peer = self.root / 'peer'
        peer.write_bytes(b'reviewed')
        pin = app.vm.digest(peer)
        self.args.private_peer_sha256 = pin
        with patch.object(network, 'PEER', peer), patch.object(app.pool, 'media'), \
                patch.object(app, 'spawn') as launch:
            with self.assertRaises(ValueError):
                app.reopen(self.args)
            self.record['boot']['private_peer'] = pin
            self.state.write_bytes(app.vm.packed(self.record))
            self.args.private_peer_sha256 = None
            with self.assertRaises(ValueError):
                app.reopen(self.args)
            network.verify_peer(self.record['boot'], pin)
            peer.write_bytes(b'different')
            self.args.private_peer_sha256 = pin
            with self.assertRaises(ValueError):
                app.reopen(self.args)
            launch.assert_not_called()
            self.assertTrue(self.state.exists())

    def test_private_link_has_one_inherited_backend_and_strict_receipts(self):
        import personal_vm_network as network
        base = app.command(self.home)
        command = network.connected(base, 9)
        self.assertEqual(command[-4:-1], ['-netdev', 'socket,id=private,fd=9', '-device'])
        self.assertEqual(command[command.index('-boot') + 1], 'order=d,strict=on')
        self.assertEqual(base[base.index('-boot') + 1], 'd')
        for bad in [base + ['-boot', 'n'], ['n' if a == 'd' else a for a in base]]:
            with self.assertRaises(ValueError):
                network.connected(bad, 9)
        self.assertNotIn('-nic', command)
        self.assertIn('-nic', base)
        for extra in [['-nic', 'user'], ['-netdev', 'user,id=x'], ['-device', 'virtio-net-pci']]:
            with self.assertRaises(ValueError):
                network.connected(base + extra, 9)
        rows = [b'UDP PASS during TCP, 23 received, 21 sent',
                b'TCP FIN acknowledged, 48 received, 24 sent, one loss recovered',
                b'TCP PEER PASS']
        network.validate_dialogue(rows)
        for bad in [rows[1:], rows[:-1], rows + rows, rows + [b'extra']]:
            with self.assertRaises(ValueError):
                network.validate_dialogue(bad)

    def test_peer_preserves_partial_frame_and_bounded_failure(self):
        import personal_vm_network as network
        notes = []
        def spawn(command, directory, inherited):
            self.backend = socket.socket(fileno=os.dup(inherited[0]))
            self.addCleanup(self.backend.close)
        frame = (128).to_bytes(4, 'big') + bytes(range(128))
        def listener(argv, stdin, stdout, stderr):
            self.assertEqual(stdin.recv(132), frame)
            stderr.write(b'bad packet\n\x1b' + b'x' * 5000)
            stderr.flush()
            return SimpleNamespace(poll=lambda: 17)
        with network.private_link(app.command(self.home), self.home, spawn, notes.append) as (_, observe), \
                patch.object(network.subprocess, 'Popen', side_effect=listener) as launch:
            self.backend.sendall(frame[:3])
            observe()
            self.backend.sendall(frame[3:19])
            observe()
            launch.assert_not_called()
            self.backend.sendall(frame[19:])
            observe()
            observe(final=True)
            launch.assert_called_once()
        self.assertIn(frame[4:].hex(), notes[0])
        self.assertIn('Private network check failed', notes[-1])
        self.assertIn('17', notes[-1])
        self.assertIn('bad packet', notes[-1])
        self.assertNotIn(chr(27), notes[-1])
        self.assertLess(len(notes[-1]), 4400)

    def test_unexpected_first_packet_cannot_skip_to_the_peer(self):
        import personal_vm_network as network
        notes = []
        def spawn(command, directory, inherited):
            self.backend = socket.socket(fileno=os.dup(inherited[0]))
            self.addCleanup(self.backend.close)
        with network.private_link(app.command(self.home), self.home, spawn, notes.append) as (_, observe), \
                patch.object(network.subprocess, 'Popen') as launch:
            self.backend.sendall((60).to_bytes(4, 'big') + bytes(60))
            observe()
            self.backend.sendall((128).to_bytes(4, 'big') + bytes(128))
            observe(final=True)
            launch.assert_not_called()
        self.assertIn('60', notes[0])
        self.assertIn('Private network check failed', notes[-1])

    def test_firmware_replay_and_strict_guest_handoff(self):
        import personal_vm_network as network
        # Both length-prefixed QEMU records from the same strict DVD boot.
        report = bytes.fromhex(
            '000000563333ff12345652540012345686dd600000000020000100000000'
            '000000000000000000000000ff0200000000000000000001ff1234563a00'
            '050200000100830017d300000000ff0200000000000000000001ff123456')
        solicitation = bytes.fromhex(
            '0000004e3333ff12345652540012345686dd6000000000183aff00000000'
            '000000000000000000000000ff0200000000000000000001ff1234568700'
            'c40200000000fe80000000000000505400fffe123456')
        guest = (128).to_bytes(4, 'big') + bytes(range(128))
        notes = []

        def spawn(command, directory, inherited):
            self.backend = socket.socket(fileno=os.dup(inherited[0]))
            self.addCleanup(self.backend.close)

        def listener(argv, stdin, stdout, stderr):
            self.assertEqual(stdin.recv(132), guest)
            return SimpleNamespace(poll=lambda: 17)

        def link():
            notes.clear()
            return network.private_link(app.command(self.home), self.home, spawn, notes.append)

        with link() as (_, observe), patch.object(network.subprocess, 'Popen', side_effect=listener) as launch:
            for chunk in (report[:2], report[2:22], report[22:] + solicitation + report):
                self.backend.sendall(chunk)
                observe(firmware=True)
            launch.assert_not_called()
            self.assertEqual(len(notes), 3)
            for frame, note in zip((report, solicitation, report), notes, strict=True):
                self.assertIn(frame[4:].hex(), note)
            self.backend.setblocking(False)
            with self.assertRaises(BlockingIOError):
                self.backend.recv(1)
            observe(firmware=False)
            self.backend.sendall(guest)
            observe(firmware=False)
            launch.assert_called_once()
            self.assertIn('status 17', notes[-1])

        for raw in (guest, bytes(4), (1515).to_bytes(4, 'big'), report[:-1],
                    report[:10] + b'X' + report[11:], report[:23] + b'X' + report[24:],
                    report * (network.FIRMWARE_LIMIT + 1)):
            with link() as (_, observe), patch.object(network.subprocess, 'Popen') as launch:
                self.backend.sendall(raw)
                observe(firmware=True)
                observe(firmware=False)
                launch.assert_not_called()
                self.assertIn('Private network check failed', notes[-1])

        for late in (report, solicitation):
            with link() as (_, observe), patch.object(network.subprocess, 'Popen') as launch:
                observe(firmware=False)
                self.backend.sendall(late)
                observe(firmware=False)
                launch.assert_not_called()
                self.assertIn('Private network check failed', notes[-1])

        with link() as (_, observe):
            observe(firmware=False)
            observe(firmware=True)
            self.assertIn('Private network check failed', notes[-1])

    def test_split_kernel_marker_permanently_ends_firmware_phase(self):
        receipt = self.home / 'halt'
        process = SimpleNamespace(stdout=9, poll=lambda: None)
        phases = []
        def observe(*, firmware, final=False):
            phases.append((firmware, final))
        def chunks(fd, limit):
            if len(phases) == 1:
                return b'UEFI DVD\r\nAETHER M1 P'
            if len(phases) == 2:
                return b'ASS\r\n' + b'x' * 5000
            receipt.write_bytes(b'S')
            return CLEAN
        with patch.object(app.selectors, 'DefaultSelector') as selector, \
                patch.object(app, 'raw_terminal'), patch.object(app.sys, 'stdout'), \
                patch.object(app.os, 'read', side_effect=chunks):
            events = selector.return_value.__enter__.return_value
            events.select.return_value = [(SimpleNamespace(fd=9), 1)]
            app.console(process, receipt, observe)
        self.assertEqual(phases, [(True, False), (True, False), (False, False),
                                  (False, False), (False, True)])

    def test_compiler_profile_is_separate_from_base_and_make(self):
        from personal_vm_kit import compiler_flags
        self.assertEqual(compiler_flags(b'AENFS014'), ())
        self.assertEqual(compiler_flags(b'AENFS018'),
                         ('native-development-make', 'native-development-cc'))
        for magic in (b'AENFS017', b'AENFS01', b''):
            with self.assertRaises(ValueError):
                compiler_flags(magic)

    def test_existing_target_never_replaced(self):
        with self.assertRaisesRegex(ValueError, 'already exists'):
            app.create(self.args)
        self.assertEqual(app.vm.digest(self.disk), self.record['disk'])

    def test_wrong_kit_cannot_create_or_boot(self):
        self.args.directory = self.root / 'new'
        self.args.kit = self.home
        self.args.sha256 = '0' * 64
        (self.home / 'kit.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'wrong kit digest'):
            app.create(self.args)
        self.assertFalse(self.args.directory.exists())

    def prepare_kit(self, kit):
        for base in (kit / 'seed', kit / 'cold'):
            (base / 'install/bin').mkdir(parents=True)
            for name in (*app.vm.ARTIFACTS, 'candidate.json'):
                (base / name).write_bytes(name.encode())

    def create_with_writer(self, target, writer):
        self.prepare_kit(self.home)
        def fixture(home, archive):
            (home / app.DISK).write_bytes(b'blank')
        args = SimpleNamespace(directory=target, kit=self.home, sha256='1' * 64)
        with patch.object(app, 'validate', return_value=('pin', self.record['boot'])), \
             patch.object(app.pool, 'prepare_native_fixture', fixture), \
             patch.object(app.vm, 'boot', writer), \
             patch.object(app.pool, 'media', side_effect=['a' * 64, 'b' * 64]):
            app.create(args)

    def assert_install_blocked(self, target, kit):
        def snapshot():
            return {p.relative_to(target): p.read_bytes() for p in target.rglob('*') if p.is_file()}

        before = snapshot()
        args = SimpleNamespace(directory=target, kit=kit, sha256='1' * 64)
        with patch.object(app.subprocess, 'check_output') as version, \
             patch.object(app, 'spawn') as spawn, patch.object(app.vm, 'boot') as boot:
            with self.assertRaisesRegex(ValueError, 'incomplete session'):
                app.reopen(args)
            with self.assertRaisesRegex(ValueError, 'already exists'):
                app.create(args)
            version.assert_not_called()
            spawn.assert_not_called()
            boot.assert_not_called()
        self.assertEqual(snapshot(), before)

    def test_interrupted_install_preserves_claim_and_refuses_reuse(self):
        target = self.root / 'new'
        disk = target / app.DISK
        claim = target / 'running.json'
        original = self.state.read_bytes()
        pending = None

        def interrupted(directory, expected, **kwargs):
            nonlocal pending
            pending = claim.read_bytes()
            self.assertEqual(json.loads(pending)['generation'], -1)
            disk.write_bytes(b'partial installation')
            (directory / 'serial.log').write_bytes(b'last writer output')
            raise InterruptedError('seed stopped')

        with self.assertRaisesRegex(InterruptedError, 'seed stopped'):
            self.create_with_writer(target, interrupted)
        self.assertEqual(claim.read_bytes(), pending)
        self.assertEqual(json.loads(pending)['identity'], app.identity(disk))
        self.assert_install_blocked(target, self.home)
        self.assertEqual(claim.read_bytes(), pending)
        self.assertEqual(disk.read_bytes(), b'partial installation')
        self.assertEqual((target / 'seed/serial.log').read_bytes(), b'last writer output')
        for name in ('install.json', 'next.json', 'state.json'):
            self.assertFalse((target / name).exists())
        self.assertEqual(self.state.read_bytes(), original)
        self.assertEqual(app.vm.digest(self.disk), self.record['disk'])

    def test_install_process_exit_blocks_reuse_at_each_publication_boundary(self):
        # Run the real create and publish paths without unwinding their lock.
        script = """
import os, stat, sys
from pathlib import Path
from types import SimpleNamespace
import personal_vm as a

kit, home = map(Path, sys.argv[1:3])
stage = sys.argv[3]
disk = home / a.DISK
sync, fsync = a.sync, os.fsync

def writer(directory, expected, **kwargs):
    (directory / 'serial.log').write_bytes(b'writer output')
    disk.write_bytes(b'partial')
    if stage == 'partial':
        os._exit(71)
    for name in ('attempt', 'command', 'result'):
        (directory / (name + '.json')).write_bytes(b'{}')
    disk.write_bytes(b'seeded')

def file_sync(path):
    sync(path)
    if stage == 'receipt' and path == home / 'install.json':
        os._exit(72)

def directory_sync(fd):
    fsync(fd)
    if stage == 'state' and stat.S_ISDIR(os.fstat(fd).st_mode) and (home / 'state.json').exists():
        os._exit(73)

a.validate = lambda *args: ('pin', {p: a.vm.digest(kit / 'cold' / p) for p in a.BOOT})
a.pool.prepare_native_fixture = lambda home, archive: disk.write_bytes(b'blank')
a.pool.media = lambda *args, **kwargs: a.vm.digest(disk)
a.vm.boot = writer
a.sync, os.fsync = file_sync, directory_sync
a.create(SimpleNamespace(directory=home, kit=kit, sha256='1' * 64))
"""
        kit = self.root / 'kit'
        self.prepare_kit(kit)
        original = self.state.read_bytes()
        for stage, code in [('partial', 71), ('receipt', 72), ('state', 73)]:
            with self.subTest(stage=stage):
                target = self.root / stage
                child = subprocess.run([sys.executable, '-B', '-c', script, kit, target, stage],
                                       cwd=app.vm.ROOT / 'scripts', capture_output=True, timeout=10)
                self.assertEqual(child.returncode, code, child.stderr)
                self.assertNotIn(b'Clean stop', child.stderr)
                disk = target / app.DISK
                self.assertEqual(disk.read_bytes(), b'partial' if stage == 'partial' else b'seeded')
                claim = json.loads((target / 'running.json').read_bytes())
                self.assertEqual(claim, dict(version=1, generation=-1, kit='1' * 64,
                                             boot=self.record['boot'], identity=app.identity(disk),
                                             disk=hashlib.sha256(b'blank').hexdigest()))
                self.assertFalse((target / 'next.json').exists())
                self.assertEqual((target / 'install.json').exists(), stage != 'partial')
                self.assertEqual((target / 'state.json').exists(), stage == 'state')
                if stage == 'state':
                    state = json.loads((target / 'state.json').read_bytes())
                    self.assertEqual(state, dict(claim, generation=0, disk=app.vm.digest(disk)))
                    self.assertFalse((target / 'seed').exists())
                else:
                    self.assertEqual((target / 'seed/serial.log').read_bytes(), b'writer output')
                if stage != 'partial':
                    receipt = json.loads((target / 'install.json').read_bytes())
                    self.assertEqual(receipt['initial'], claim['disk'])
                    self.assertEqual(receipt['tail'], 'writer output')
                self.assert_install_blocked(target, kit)
                self.assertEqual(self.state.read_bytes(), original)
                self.assertEqual(app.vm.digest(self.disk), self.record['disk'])

    def test_create_consumes_writer_and_preserves_receipt(self):
        target = self.root / 'new'
        def writer(directory, expected, **kwargs):
            self.assertEqual(expected, 'pin')
            self.assertTrue((target / 'running.json').exists())
            self.assertFalse((target / 'state.json').exists())
            for name in ('result', 'command', 'attempt'):
                (directory / (name + '.json')).write_bytes(b'{"outcome":"pass"}')
            (directory / 'serial.log').write_bytes(b'X' * 2000)
            (target / app.DISK).write_bytes(b'seeded')
        self.create_with_writer(target, writer)
        self.assertFalse((target / 'seed').exists())
        self.assertEqual((target / app.DISK).stat().st_mode & 0o777, 0o600)
        self.assertEqual(json.loads((target / 'state.json').read_bytes())['generation'], 0)
        receipt = json.loads((target / 'install.json').read_bytes())
        self.assertEqual(len(receipt['tail']), 1600)
        self.assertEqual(receipt['result']['outcome'], 'pass')

    def test_symlink_parent_and_option_injection(self):
        alias = self.root / 'link'
        alias.symlink_to(self.home)
        for path in (alias / 'new', self.root / 'x,format=raw', self.root / 'a\nb'):
            with self.assertRaises(ValueError):
                app.directory(path)

    def test_private_and_exclusive(self):
        with app.exclusive(self.home):
            with self.assertRaisesRegex(ValueError, 'already in use'):
                with app.exclusive(self.home):
                    self.fail()
        self.home.chmod(0o755)
        with self.assertRaisesRegex(ValueError, 'private'):
            app.reopen(self.args)

    def test_dirty_session_and_occupied_outputs(self):
        for name in ('running.json', 'next.json', 'vars.fd', 'display.sock', 'halt'):
            path = self.home / name
            path.symlink_to('missing')
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                app.reopen(self.args)
            path.unlink()

    def test_reject_linked_and_substituted_disk(self):
        prior = self.root / 'prior'
        os.link(self.disk, prior)
        with self.assertRaises(ValueError):
            app.stopped(self.home)
        self.disk.unlink()
        self.disk.write_bytes(prior.read_bytes())
        with self.assertRaisesRegex(ValueError, 'identity'):
            app.stopped(self.home)

    def test_ambiguous_state_refused_before_media_or_claim(self):
        raw = self.state.read_bytes()
        for bad in (
            b'{"generation":9,' + raw[1:],
            raw.replace(b'"boot":{', b'"boot":{"code.fd":"other",'),
            app.vm.packed(dict(self.record, version=True)),
            app.vm.packed(dict(self.record, version=1.0)),
            app.vm.packed(dict(self.record, identity=[float(self.record['identity'][0]),
                                                      self.record['identity'][1]])),
        ):
            with self.subTest(state=bad), patch.object(app.pool, 'media') as media, \
                    patch.object(app.subprocess, 'check_output') as version:
                self.state.write_bytes(bad)
                with self.assertRaisesRegex(ValueError, 'invalid VM state'):
                    app.reopen(self.args)
                media.assert_not_called()
                version.assert_not_called()
                self.assertEqual(self.state.read_bytes(), bad)
                self.assertFalse((self.home / 'running.json').exists())

    def test_changed_boot_material(self):
        (self.home / app.BOOT[0]).write_bytes(b'new')
        with self.assertRaisesRegex(ValueError, 'boot media'):
            app.stopped(self.home)

    def test_unsealed_disk_and_wrong_geometry(self):
        with self.assertRaises(ValueError):
            app.stopped(self.home)
        for bad in (None, '', 'f' * 63):
            self.state.write_text(json.dumps(dict(self.record, disk=bad)))
            with self.assertRaises((ValueError, TypeError)):
                app.stopped(self.home)

    def test_budget_uses_the_kernel_planner_without_touching_the_vm(self):
        before = self.state.read_bytes()
        result = subprocess.run([sys.executable, '-B', app.__file__, 'budget'],
                                cwd=self.root, check=True, capture_output=True, timeout=195)
        report = json.loads(result.stdout)
        self.assertEqual(report['requested'], dict(name='workstation', ram_mib=16384, vcpus=8,
                         width=2560, height=1440, terminals=16, editors=1, builds=2))
        self.assertEqual(report['host_admission'], 'pass')
        self.assertEqual(report['excess_terminal'], 'refused')
        self.assertFalse(report['guest_verified'])
        self.assertIsNone(report['workstation_online_cpus'])
        self.assertIsNone(report['workstation_usable_bytes'])
        self.assertEqual(report['permanent']['workers_per_process'], 32)
        self.assertEqual(report['permanent']['serial_reserved_pages'], 22528)
        self.assertEqual(report['application_pool_pages'], 873513)
        self.assertEqual(report['proposed_budget']['ptys'], 16)
        self.assertEqual(report['planned_including_services']['processes'], 44)
        self.assertEqual(report['proposed_budget']['pipes'], 32)
        self.assertEqual(report['terminal_pairs'], [
            dict(master=7 + 2 * i, shell=8 + 2 * i, first_channel=10 + 4 * i)
            for i in range(16)
        ])
        self.assertEqual(self.state.read_bytes(), before)
        self.assertFalse((self.home / 'running.json').exists())

    def test_budget_requires_the_pinned_zig_only_for_planning(self):
        with patch.object(app.shutil, 'which', return_value=None):
            with self.assertRaisesRegex(ValueError, 'install Zig'):
                app.workstation_budget()
            self.assertIn('512M', app.command(self.home))
        with patch.object(app.shutil, 'which', return_value='zig'), \
                patch.object(app.subprocess, 'check_output', return_value='wrong'):
            with self.assertRaisesRegex(ValueError, 'requires Zig'):
                app.workstation_budget()

    def test_local_console_policy(self):
        args = app.command(self.home)
        for key, expected in [('-nic', 'none'), ('-vnc', 'unix:display.sock'),
                              ('-serial', 'stdio'), ('-smp', '1'), ('-m', '512M'),
                              ('-monitor', 'none')]:
            self.assertEqual(args[args.index(key) + 1], expected)
        self.assertNotIn('clipboard', ' '.join(args))
        self.assertNotIn('seed', ' '.join(args))
        self.assertIn('isa-debugcon,iobase=0x505,chardev=export', args)

    def test_only_consistent_terminal_suffix(self):
        self.assertTrue(app.clean_tail(CLEAN))
        for token in (b'root_status=0', b'pipe_cleanup=0', b'mode_cleanup=0',
                      b'descendants=2', b'reclaimed=4', b'phase=7', b'BLOCK PASS'):
            self.assertFalse(app.clean_tail(CLEAN.replace(token, b'bad', 1)))
        self.assertFalse(app.clean_tail(CLEAN + b'extra output'))

    def test_failed_start_leaves_recovery_claim(self):
        with patch.object(app.pool, 'media', return_value=self.record['disk']), \
             patch.object(app.subprocess, 'check_output', return_value=(
                 'QEMU emulator version ' + app.vm.LOCK['qemu']).encode()), \
             patch.object(app, 'spawn', side_effect=OSError('refused')):
            with self.assertRaises(OSError):
                app.reopen(self.args)
        self.assertFalse(self.state.exists())
        self.assertTrue((self.home / 'running.json').exists())
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            app.reopen(self.args)

    def test_unchanged_media_never_published(self):
        self.state.rename(self.home / 'running.json')
        with app.exclusive(self.home) as fd, patch.object(app.pool, 'media',
                                                        return_value=self.record['disk']):
            with self.assertRaisesRegex(ValueError, 'no new disk'):
                app.publish(self.home, fd, self.record)
        self.assertFalse(self.state.exists())

    def begin_export(self):
        self.claim = self.state.rename(self.home / 'running.json')
        self.original = self.claim.read_bytes()
        self.pending = self.home / 'next.json'
        self.disk.write_bytes(b'changed export')
        self.export = dict(self.record, generation=1, disk=app.vm.digest(self.disk))

    def assert_reopen_blocked(self, disk_digest):
        with patch.object(app.subprocess, 'check_output') as version, \
             patch.object(app, 'spawn') as spawn:
            with self.assertRaisesRegex(ValueError, 'incomplete session'):
                app.reopen(self.args)
            version.assert_not_called()
            spawn.assert_not_called()
        self.assertEqual(self.claim.read_bytes(), self.original)
        self.assertEqual(app.vm.digest(self.disk), disk_digest)

    def interrupt_after_directory_sync(self, stage):
        # Exit without unwinding the launcher lock or running Python cleanup.
        script = """
import json, os, stat, sys
from pathlib import Path
from types import SimpleNamespace
import personal_vm as a

home = Path(sys.argv[1])
fsync = os.fsync
def interrupt(fd):
    fsync(fd)
    if stat.S_ISDIR(os.fstat(fd).st_mode):
        os._exit(71)

os.fsync = interrupt
a.pool.media = lambda home, expected, pristine: a.vm.digest(home / a.DISK)
if sys.argv[2] == 'claim':
    a.subprocess.check_output = lambda *args, **kwargs: ('QEMU emulator version ' + a.vm.LOCK['qemu']).encode()
    a.spawn = lambda *args: sys.exit('unexpected emulator launch')
    a.reopen(SimpleNamespace(directory=home))
else:
    with a.exclusive(home) as fd:
        a.publish(home, fd, json.loads((home / 'running.json').read_bytes()))
"""
        result = subprocess.run([sys.executable, '-B', '-c', script, str(self.home), stage],
                                cwd=app.vm.ROOT / 'scripts', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 71, result.stderr)
        self.assertNotIn(b'Clean stop', result.stderr)

    def test_process_exit_after_claim_blocks_restart(self):
        self.claim = self.home / 'running.json'
        self.original = self.state.read_bytes()
        self.interrupt_after_directory_sync('claim')
        self.assert_reopen_blocked(self.record['disk'])
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home / 'next.json').exists())
        self.assertFalse((self.home / 'vars.fd').exists())

    def test_process_exit_after_state_sync_blocks_restart(self):
        self.begin_export()
        self.interrupt_after_directory_sync('publish')
        self.assert_reopen_blocked(self.export['disk'])
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.state.read_bytes(), app.vm.packed(self.export))

    def test_failed_state_replace_preserves_pending_export(self):
        self.begin_export()
        with app.exclusive(self.home) as fd, \
             patch.object(app.pool, 'media', return_value=self.export['disk']), \
             patch.object(os, 'replace', side_effect=OSError('replace failed')) as replace:
            with self.assertRaisesRegex(OSError, 'replace failed'):
                app.publish(self.home, fd, self.record)
            replace.assert_called_once_with(self.pending, self.state)
        self.assert_reopen_blocked(self.export['disk'])
        self.assertFalse(self.state.exists())
        self.assertEqual(self.pending.read_bytes(), app.vm.packed(self.export))

    def test_failed_directory_sync_keeps_replaced_state_blocked(self):
        self.begin_export()
        fsync = os.fsync

        def fail_directory_sync(target):
            if target == fd:
                raise OSError('directory sync failed')
            fsync(target)

        with app.exclusive(self.home) as fd, \
             patch.object(app.pool, 'media', return_value=self.export['disk']), \
             patch.object(os, 'fsync', side_effect=fail_directory_sync):
            with self.assertRaisesRegex(OSError, 'directory sync failed'):
                app.publish(self.home, fd, self.record)
        self.assert_reopen_blocked(self.export['disk'])
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.state.read_bytes(), app.vm.packed(self.export))

    def test_successful_export_advances_once_and_releases_claim(self):
        self.begin_export()
        with app.exclusive(self.home) as fd, \
             patch.object(app.pool, 'media', return_value=self.export['disk']) as media:
            app.publish(self.home, fd, self.record)
            self.assertFalse(self.pending.exists())
            self.assertFalse(self.claim.exists())
            self.assertEqual(app.stopped(self.home), self.export)
            media.assert_called_with(self.home, self.export['disk'], pristine=False)

    def run_export(self, halt, stop_code=0, interrupt=None):
        # A child substitutes only the emulator. Use actual UART pipes, stop
        # handling and receipt publication. Fake media hashing for this tiny disk.
        script = """
import personal_vm as a, subprocess, sys
child = sys.argv[2]
a.pool.media = lambda home, expected, pristine: a.vm.digest(home / a.DISK)
a.subprocess.check_output = lambda *args, **kwargs: ('QEMU emulator version '+a.vm.LOCK['qemu']).encode()
a.spawn = lambda cmd, home: subprocess.Popen([sys.executable, '-c', child], cwd=home,
    stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
sys.argv = ['personal_vm.py', 'open', sys.argv[1]]
a.main()
"""
        self.claim = self.home / 'running.json'
        self.original = self.state.read_bytes()
        child = f"""
import os, signal, time
from pathlib import Path
signal.signal(signal.SIGTERM, lambda *_: os._exit({stop_code}))
os.write(1, b'AETHER-ZSH> ')
signal.alarm(10)
assert os.read(0, 1) == b'Z'
Path('{app.DISK}').write_bytes(b'changed')
os.write(1, {CLEAN!r})
halt = {halt!r}
if halt is not None:
    assert os.read(0, 1) == b'H'
    Path('halt').write_bytes(halt)
    time.sleep(8)
"""
        stdin = subprocess.PIPE
        if interrupt is not None:
            master, stdin = os.openpty()
            self.addCleanup(os.close, master)
            self.addCleanup(os.close, stdin)
            saved = termios.tcgetattr(stdin)
        with subprocess.Popen([sys.executable, '-B', '-c', script, str(self.home), child],
                              cwd=app.vm.ROOT / 'scripts', stdin=stdin,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
            if interrupt is None:
                proc.stdin.write(b'Z')
                proc.stdin.flush()
            else:
                # The prompt is forwarded only after the launcher enters raw mode.
                self.assertTrue(select.select([proc.stdout], [], [], 6)[0])
                self.assertFalse(termios.tcgetattr(stdin)[3] & (termios.ICANON | termios.ECHO))
                os.write(master, b'Z')
            # Make the launcher consume the complete suffix before the private
            # signal arrives, even when the two processes run at different speeds.
            output = b''
            while not output.endswith(CLEAN):
                self.assertTrue(select.select([proc.stdout], [], [], 6)[0])
                chunk = os.read(proc.stdout.fileno(), 8192)
                self.assertTrue(chunk)
                output += chunk
            if interrupt is not None:
                proc.send_signal(interrupt)
                code = proc.wait(timeout=6)
                self.assertEqual(termios.tcgetattr(stdin), saved)
                return code, proc.stderr.read()
            if halt is not None:
                proc.stdin.write(b'H')
                proc.stdin.flush()
            return proc.wait(timeout=6), proc.stderr.read()

    def assert_failed_export(self, code, error, reason):
        self.assertEqual(code, 1, error)
        self.assertIn(b"Keep incomplete media for recovery", error)
        self.assertRegex(error, reason)
        self.assertFalse(self.state.exists())
        self.assertFalse((self.home / 'next.json').exists())
        self.assert_reopen_blocked(hashlib.sha256(b'changed').hexdigest())

    def test_real_pipes_serial_alone_cannot_export(self):
        code, error = self.run_export(None)
        self.assert_failed_export(code, error, b'QEMU exited before confirmed export|serial connection closed')

    def test_real_pipes_malformed_halt_blocks_export(self):
        code, error = self.run_export(b'SS')
        self.assert_failed_export(code, error, b'invalid kernel halt signal')

    def test_real_pipes_failed_stop_blocks_export(self):
        code, error = self.run_export(b'S', stop_code=7)
        self.assert_failed_export(code, error, b'QEMU did not stop normally')

    def test_real_pipes_hangup_restores_terminal(self):
        code, error = self.run_export(b'S', interrupt=signal.SIGHUP)
        self.assert_failed_export(code, error, b'KeyboardInterrupt')

    def test_real_pipes_termination_restores_terminal(self):
        code, error = self.run_export(b'S', interrupt=signal.SIGTERM)
        self.assert_failed_export(code, error, b'KeyboardInterrupt')

    def test_real_pipes_clean_export(self):
        code, error = self.run_export(b'S')
        self.assertEqual(code, 0, error)
        state = json.loads(self.state.read_bytes())
        self.assertEqual(state, dict(self.record, generation=1, disk=app.vm.digest(self.disk)))
        self.assertFalse(self.claim.exists())


if __name__ == '__main__':
    unittest.main()
