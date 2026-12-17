# SPDX-License-Identifier: BSD-2-Clause
"""Test the serial plan at configuration, image construction and preflight."""
import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE / 'scripts'))
import serial_boot

builder = importlib.import_module('build-development')
image = builder.image
runner = importlib.import_module('run-development')


class SerialBoot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.plan = serial_boot.read_plan(BASE / 'examples/serial-boot.json')

    def test_closed_schema_and_integer_policy(self):
        self.assertEqual(serial_boot.validate(self.plan), 2)
        for part, key, value in (
                ('filesystem', 'storage', '/dev/disk0'),
                ('filesystem', 'sha256', 'A' * 64),
                ('zsh', 'terminal', 'network'),
                ('zsh', 'requires', 'filesystem.started'),
                ('zsh', 'restart', 'on-failure'),
                ('zsh', 'command', 'exit 0'),
                ('zsh', 'sha256', None)):
            changed = copy.deepcopy(self.plan)
            changed[part][key] = value
            with self.subTest(part=part, key=key), self.assertRaises(ValueError):
                serial_boot.validate(changed)
        for value in [False, True, 2.0, 1, 3, -1, '2', None]:
            self.plan['filesystem']['replacements_after_exit'] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                serial_boot.validate(self.plan)

    def test_example_requires_both_exact_service_images(self):
        members = {name + '.elf': self.plan[name]['sha256'] for name in ('filesystem', 'zsh')}
        self.assertEqual(serial_boot.validate(self.plan, members), 2)
        for name in members:
            for changed in ({**members, name: '0' * 64}, {k: v for k, v in members.items() if k != name}):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, name):
                    serial_boot.validate(self.plan, changed)

    def test_malformed_duplicate_and_large_inputs(self):
        path = self.root / 'plan'
        data = json.dumps(self.plan).encode()
        for raw in [data + b' ' * 4096, b'\xff', b'{}', b'[]', data[:-1],
                    b'{"zsh": {},' + data[1:],
                    data.replace(b'"serial"', b'"network", "terminal": "serial"')]:
            path.write_bytes(raw)
            with self.assertRaises(ValueError):
                serial_boot.read_plan(path)
        path.write_bytes(data)
        link = self.root / 'link'
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            serial_boot.read_plan(link)

    def assemble(self, retries, *, use_marker=True, drift=False):
        root = self.root / str(retries)
        root.mkdir()
        owner = serial_boot.START if use_marker else b'ordinary'
        if retries:
            owner += b'AETHER FS RESTART v=1\n'
        for name, data in [('filesystem.elf', b'fs'), ('development-zsh.elf', b'zsh'),
                           ('owner.bin', owner), ('boot-data.bin', b'data')]:
            (root / name).write_bytes(data)
        plan = self.plan
        plan['filesystem'].update(sha256=image.digest(b'fs'), replacements_after_exit=retries)
        plan['zsh']['sha256'] = image.digest(b'other' if drift else b'zsh')
        envelope = b'configured envelope'
        tools = dict(zig='zig', rustc='rustc', xorriso='xorriso')
        with patch.object(image, 'pack_envelope', return_value=envelope), \
                patch.object(builder.subprocess, 'run') as execute:
            builder.assemble(root, tools, root, root, root, engine_restart=bool(retries), services=plan)
            execute.assert_called_once()
            raw = (root / 'inputs/artifacts.json').read_bytes()
            report = dict(role='development', status='prepared', envelope_sha256=image.digest(envelope))
            _, pin = image.source_envelope('development', root / 'inputs',
                                           lock_sha256=image.digest(raw), report=report)
        report['source_artifact_lock_sha256'] = pin
        (root / serial_boot.LOCK).write_bytes(raw)
        (root / 'envelope.bin').write_bytes(envelope)
        (root / 'image.json').write_text(json.dumps(report))
        return root, report

    def test_configured_images_and_drift(self):
        from types import SimpleNamespace
        for retries in (0, 2):
            root, report = self.assemble(retries)
            self.assertEqual(serial_boot.verify_image(root, report), retries)
            args = SimpleNamespace(image=root, fixture=None, with_make=False)
            self.assertEqual(runner.verified_selection(args, 'failure')[2], retries)
            wrong = 'development' if retries else 'development-engine-restart'
            with self.assertRaises(ValueError):
                serial_boot.verify_image(root, dict(report, role=wrong))
            for name in ('envelope.bin', serial_boot.LOCK):
                path = root / name
                saved = path.read_bytes()
                path.write_bytes(saved + b' ')
                with self.assertRaises(ValueError):
                    serial_boot.verify_image(root, report)
                path.write_bytes(saved)
            (root / serial_boot.LOCK).unlink()
            with self.assertRaises(OSError):
                serial_boot.verify_image(root, report)

    def test_refuse_binary_mismatch_or_wrong_owner(self):
        with self.assertRaisesRegex(ValueError, 'zsh.elf'):
            self.assemble(0, drift=True)
        with self.assertRaisesRegex(ValueError, 'linked Owner'):
            self.assemble(2, use_marker=False)


if __name__ == '__main__':
    unittest.main()
