# SPDX-License-Identifier: BSD-2-Clause
"""Installer launch pins and receipts with synthetic controls only."""
from contextlib import contextmanager, redirect_stdout
import json
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import storage_roots as roots
import storage_partition as partition

INSTALL = {'manifest_sha256': 'a' * 64, 'record_sha256': 'b' * 64,
           'payload_bytes': 6999000}
PIN = INSTALL['record_sha256']


def serial(cold=False, install=True):
    tag = (b'K' if cold else b'P') if install else (b'V' if cold else b'C')
    tags = b'BTI' + tag + (101).to_bytes(8, 'little') + (202).to_bytes(8, 'little') + b'R'
    lines = [f'NATIVE observation slot=0 generation=1 offset={i * 8} byte={value}'
             for i, value in enumerate(tags)]
    lines += ['NATIVE terminal slot=0 generation=1 kind=1 detail=0']
    lines += [f'NATIVE CLEANUP v=1 slot=0 generation=1 phase={phase} '
              f'selected={0 if phase == 1 else 2} pages=8192 reclaimed={1 if phase == 7 else 0}'
              for phase in range(1, 8)]
    return '\n'.join(lines + ['NATIVE supervisor result=100 reclaimed=1', roots.MARKER.decode()])


class Installation(unittest.TestCase):
    def test_explicit_pin_and_exact_metadata(self):
        build = {'installation': INSTALL}
        self.assertEqual(roots.installation(build, PIN), INSTALL)
        self.assertIsNone(roots.installation({}, None))
        for record, pin in ((build, None), ({}, PIN), (build, 'c' * 64),
                            ({'installation': None}, PIN)):
            with self.subTest(record=record, pin=pin), self.assertRaises(ValueError):
                roots.installation(record, pin)
        for key, value in [('manifest_sha256', 'A' * 64), ('record_sha256', 1),
                           ('payload_bytes', True), ('payload_bytes', 0),
                           ('payload_bytes', 8388609), ('unexpected', 'x')]:
            bad = {**INSTALL, key: value}
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                roots.installation({'installation': bad}, PIN)
        roots.installation({'installation': {**INSTALL, 'payload_bytes': 8388608}}, PIN)

    def test_cold_requires_matching_published_creation(self):
        build = {'installation': INSTALL}
        receipt = {'installation': INSTALL, 'installation_state': 'published'}
        roots.match_installation(build, receipt, PIN, published=True)
        for changed in ({}, {'installation': INSTALL},
                        {'installation': INSTALL, 'installation_state': 'verified'},
                        {'installation': {**INSTALL, 'manifest_sha256': 'c' * 64},
                         'installation_state': 'published'}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                roots.match_installation(build, changed, PIN, published=True)
        with self.assertRaises(ValueError):
            roots.match_installation({}, receipt, None, published=True)

    def test_prepare_and_plans_reject_missing_or_different_installation_pin(self):
        build = {'role': 'root-create', 'iso_sha256': 'd' * 64, 'installation': INSTALL}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pin in (None, 'c' * 64):
                destination = root / 'staged'
                with patch.object(roots, 'checked_json', return_value=build), \
                        patch.object(roots, 'digest', return_value='d' * 64):
                    with self.assertRaises(ValueError):
                        roots.stage_image(root / 'aether.iso', destination, 'root-create', pin)
                self.assertFalse(destination.exists())
            for cold in (False, True):
                args = SimpleNamespace(media=root, role='cold' if cold else 'create',
                                       iso=root / 'aether.iso' if cold else None,
                                       creation_receipt_sha256='f' * 64 if cold else None,
                                       install_record_sha256=None)
                with patch.object(roots, 'checked_json', return_value=build), \
                        patch.object(roots, 'stage_image', return_value=build), \
                        patch.object(roots, 'view') as view:
                    with self.assertRaises(ValueError):
                        roots.plan(args)
                    view.assert_not_called()

    def test_first_boot_requires_exact_publication_and_native_handoff(self):
        identity = {**INSTALL, 'first_boot_sha256': 'd' * 64}
        build = {'installation': identity}
        staged = {**build, 'installation_state': 'published', 'first_boot_state': 'staged'}
        self.assertEqual(roots.match_installation(build, staged, PIN, published=True), identity)
        for invalid in ({**build, 'installation_state': 'published'},
                        {**staged, 'first_boot_state': 'prepared'},
                        {**staged, 'installation': INSTALL},
                        {**staged, 'installation': {**identity, 'first_boot_sha256': 'e' * 64}}):
            with self.assertRaises(ValueError):
                roots.match_installation(build, invalid, PIN, published=True)
        with self.assertRaises(ValueError):
            roots.installation({'installation': {**INSTALL, 'first_boot_sha256': None}}, PIN)
        for legacy, pin in (({}, None), ({'installation': INSTALL}, PIN)):
            with self.assertRaises(ValueError):
                roots.installation({**legacy, 'first_boot_state': 'staged'}, pin)
        for cold, old, new in [(False, 'P', 'S'), (True, 'K', 'H')]:
            plain = serial(cold)
            handoff = plain.replace(f'offset=24 byte={ord(old)}', f'offset=24 byte={ord(new)}')
            roots.trace(handoff, cold, 101, 202, installation=True, settings=True)
            for bad in (plain, handoff.replace('result=100', 'result=401')):
                with self.assertRaises(ValueError):
                    roots.trace(bad, cold, 101, 202, installation=True, settings=True)
            with self.assertRaises(ValueError):
                roots.trace(handoff, cold, 101, 202, installation=True)

    def test_installer_and_proof_traces_cannot_substitute(self):
        for cold in (False, True):
            self.assertEqual(roots.trace(serial(cold), cold, 101, 202, installation=True)['pool_guid'], 101)
            with self.assertRaises(ValueError):
                roots.trace(serial(cold, install=False), cold, 101, 202, installation=True)
            with self.assertRaises(ValueError):
                roots.trace(serial(cold), cold, 101, 202)
        with self.assertRaises(ValueError):
            roots.trace(serial(True), True, 101, 203, installation=True)

    def test_launch_retains_identity_and_never_accepts_lost_completion(self):
        cases = [(cold, settings, failure) for cold in (False, True) for settings in (False, True)
                 for failure in (None, 'deadline', 'proof', 'reconciliation')]
        for cold, settings, failure in cases:
            with self.subTest(cold=cold, settings=settings, failure=failure), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                out = root / ('cold-run' if cold else 'run')
                out.mkdir()
                identity = {**INSTALL, 'first_boot_sha256': 'd' * 64} if settings else INSTALL
                build = dict(role='root-read' if cold else 'root-create', iso_sha256='i' * 64,
                             pool_guid=101 if cold else 0, leaf_guid=202 if cold else 0,
                             installation=identity)
                review = dict(role=build['role'], iso_sha256='i' * 64, build_sha256='d' * 64,
                              plan_sha256='e' * 64, records=[], installation=identity,
                              creation_receipt_sha256='f' * 64, reconciliation_sha256='0' * 64)
                creation = dict(pool_guid=101, leaf_guid=202, installation=identity,
                                installation_state='published')
                if settings:
                    creation['first_boot_state'] = 'staged'
                def record(path, pin=None):
                    name = str(path)
                    if name.endswith('root.json'):
                        return build
                    if name.endswith('review.json'):
                        return review
                    if name.endswith('run/result.json'):
                        return creation
                    return {'after': [], 'stopped': failure != 'reconciliation',
                            'state': 'all media unchanged; launch stopped' if cold else 'protected media unchanged; launch stopped'}
                bound = partition.Handoff([], ())
                @contextmanager
                def handoff(*args):
                    yield bound
                def boot(*args, **kwargs):
                    self.assertTrue(kwargs['installation'])
                    if failure == 'deadline':
                        raise TimeoutError('synthetic incomplete install')
                    if settings and failure != 'proof':
                        tag = ord('H' if cold else 'S')
                        return serial(cold).replace(f"offset=24 byte={ord('K' if cold else 'P')}",
                                                   f"offset=24 byte={tag}")
                    return serial(cold, install=failure != 'proof')
                args = SimpleNamespace(media=root, role='cold' if cold else 'create',
                                       review_sha256='r' * 64, iso_sha256='i' * 64,
                                       plan_sha256='e' * 64, install_record_sha256=PIN)
                with patch.object(roots, 'checked_json', side_effect=record), \
                        patch.object(roots.claim, 'read_fixed', return_value=bytes(partition.PLAN_BYTES)), \
                        patch.object(roots, 'digest', return_value='i' * 64), \
                        patch.object(roots.partition, 'handoff', side_effect=handoff), \
                        patch.object(roots.partition, 'cold_handoff', side_effect=handoff), \
                        patch.object(roots, 'boot', side_effect=boot), \
                        patch.object(roots, 'save_json') as save:
                    if failure:
                        with self.assertRaises(TimeoutError if failure == 'deadline' else ValueError):
                            roots.launch(args)
                        save.assert_not_called()
                    else:
                        with redirect_stdout(io.StringIO()):
                            roots.launch(args)
                        receipt = save.call_args.args[1]
                        self.assertEqual(receipt['installation'], identity)
                        if settings:
                            self.assertEqual(receipt['first_boot_state'], 'prepared' if cold else 'staged')
                        else:
                            self.assertNotIn('first_boot_state', receipt)
                        self.assertEqual(receipt['installation_state'], 'verified' if cold else 'published')

    def test_installer_deadline_keeps_offline_child_and_reap_contract(self):
        class Child:
            returncode = None
            terminated = False
            def poll(self):
                return self.returncode
            def terminate(self):
                self.terminated = True
            def wait(self, timeout):
                self.returncode = -15
                return self.returncode
        for failure in (False, True):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / 'firmware').mkdir()
                (root / 'firmware/vars.fd').write_bytes(b'firmware control')
                child = Child()
                bound = partition.Handoff([], (101, 102))
                def observe(process, path, deadline, **options):
                    self.assertEqual(deadline, 360)
                    path.write_text('installer trace')
                    if failure:
                        raise TimeoutError('synthetic install deadline')
                with patch.object(roots, 'DEPS', root), patch.object(roots, 'verify'), \
                        patch.object(roots.shutil, 'which', return_value='/qemu'), \
                        patch.object(roots.subprocess, 'check_output', return_value='QEMU emulator version ' + roots.LOCK['qemu']), \
                        patch.object(roots, 'digest', return_value='a' * 64), \
                        patch.object(roots.subprocess, 'Popen', return_value=child) as run, \
                        patch.object(roots, 'wait_for_boot', side_effect=observe):
                    if failure:
                        with self.assertRaises(TimeoutError):
                            roots.boot(root, bound, installation=True)
                    else:
                        self.assertEqual(roots.boot(root, bound, installation=True), 'installer trace')
                self.assertTrue(child.terminated and bound.stopped)
                self.assertEqual(json.loads((root / 'qemu.json').read_text())['deadline_seconds'], 360)
                self.assertEqual(json.loads((root / 'stop.json').read_text())['stopped'], True)
                argv = run.call_args.args[0]
                self.assertEqual(argv[argv.index('-nic') + 1], 'none')
                self.assertEqual(run.call_args.kwargs['pass_fds'], bound.fds)


if __name__ == '__main__':
    unittest.main()
