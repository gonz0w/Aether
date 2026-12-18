# SPDX-License-Identifier: BSD-2-Clause
"""The independent reader accepts only the selected frozen candidate inputs."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location(
    'removal_observer', ROOT/'scripts/build-package-removal-observer.py')
observer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(observer)


class FrozenObserver(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.build = self.root/'build'
        self.base = self.build/'combined/engine'
        self.sdk = self.build/'sdk/stage/usr'
        self.support = self.build/'support'
        runtime = self.build/'runtime'
        for folder in (self.base, self.sdk, self.support, runtime):
            folder.mkdir(parents=True, exist_ok=True)
        selected = json.loads((ROOT/observer.FROZEN_OUTPUTS).read_bytes())
        artifacts = {}
        for name in selected['artifacts']:
            path = self.build/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode())
            artifacts[name] = observer.digest(path)
        self.operation = artifacts['combined/iso/image/aether.iso']
        record = self.root/observer.FROZEN_OUTPUTS
        record.parent.mkdir(parents=True)
        record.write_text(json.dumps(dict(artifacts=artifacts)))
        self.pin = observer.digest(record)
        self.args = SimpleNamespace(frozen_candidate=True, development=True,
                                    runtime=runtime, operation=self.operation)
        self.addCleanup(patch.stopall)
        patch.object(observer, 'ROOT', self.root).start()
        patch.object(observer, 'FROZEN_OUTPUTS_SHA256', self.pin).start()

    def check(self):
        return observer.verify_inputs(self.args, self.sdk, self.support, self.base)

    def test_selected_inputs(self):
        self.assertEqual(self.check(), self.pin)

    def test_published_record_has_the_production_pin(self):
        spec = importlib.util.spec_from_file_location(
            'production_observer', ROOT/'scripts/build-package-removal-observer.py')
        production = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(production)
        self.assertEqual(production.digest(ROOT/production.FROZEN_OUTPUTS),
                         production.FROZEN_OUTPUTS_SHA256)

    def test_changed_record(self):
        (self.root/observer.FROZEN_OUTPUTS).write_text('{}')
        with self.assertRaisesRegex(ValueError, 'output record'):
            self.check()

    def test_changed_artifacts(self):
        for name in json.loads((self.root/observer.FROZEN_OUTPUTS).read_bytes())['artifacts']:
            path = self.build/name
            original = path.read_bytes()
            with self.subTest(name=name):
                path.write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'artifact differs'):
                    self.check()
                path.write_bytes(original)

    def test_symlink_artifact(self):
        path = self.sdk/'lib/libc.a'
        other = self.root/'libc.a'
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaisesRegex(ValueError, 'artifact differs'):
            self.check()

    def test_other_operation(self):
        self.args.operation = 'a'*64
        with self.assertRaisesRegex(ValueError, 'operation differs'):
            self.check()

    def test_requires_development_and_runtime(self):
        for field, value in [('development', False), ('runtime', None)]:
            old = getattr(self.args, field)
            with self.subTest(field=field):
                setattr(self.args, field, value)
                with self.assertRaisesRegex(ValueError, 'development and runtime'):
                    self.check()
                setattr(self.args, field, old)

    def test_mixed_input_layout(self):
        for field in ('base', 'sdk', 'support'):
            old = getattr(self, field)
            with self.subTest(field=field):
                setattr(self, field, self.root/'other')
                with self.assertRaisesRegex(ValueError, 'layout differs'):
                    self.check()
                setattr(self, field, old)
        self.args.runtime = self.root
        with self.assertRaisesRegex(ValueError, 'layout differs'):
            self.check()

    def test_legacy_pins_still_required(self):
        self.args.frozen_candidate = False
        pins = dict(SDK_SHA=observer.digest(self.sdk/'lib/libc.a'),
                    SUPPORT_SHA=observer.digest(self.support/'support.json'))
        with patch('runpy.run_path', return_value=pins):
            self.assertIsNone(self.check())
            for name in ('SDK_SHA', 'SUPPORT_SHA'):
                old = pins[name]
                pins[name] = 'a'*64
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'pin mismatch'):
                    self.check()
                pins[name] = old


if __name__ == '__main__':
    unittest.main()
