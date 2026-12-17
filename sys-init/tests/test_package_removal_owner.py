# SPDX-License-Identifier: BSD-2-Clause
"""Check the explicit request binding before building a removal-only Owner."""
import argparse
import hashlib
import json
from pathlib import Path
import runpy
import sys
import shutil
import subprocess
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
OWNER = runpy.run_path(str(SCRIPTS / 'build-r1-zsh-owner.py'))
import removal_request


class RemovalOwner(unittest.TestCase):
    def test_request_cannot_select_an_ordinary_role_or_partial_option(self):
        for role, path, pin in [('import-run', Path('/missing'), 'a'*64),
                                ('import', Path('/missing'), None), ('import', None, 'a'*64)]:
            args = argparse.Namespace(role=role, removal_request=path, removal_request_sha256=pin)
            with self.assertRaisesRegex(ValueError, 'both request inputs'):
                OWNER['removal_input'](args)

    def test_request_binds_exact_record_and_bundle_pins(self):
        data = b'AERM0001' + bytes.fromhex(removal_request.RECORD) + b'a'*32 + bytes(32) + b'\0\1'
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            path = root / 'request'
            path.write_bytes(data)
            args = argparse.Namespace(role='import', removal_request=path,
                removal_request_sha256=hashlib.sha256(data).hexdigest(), import_inputs=root,
                import_descriptor_sha256=removal_request.DESCRIPTOR,
                import_target_sha256=removal_request.TARGET)
            # Supply just the pure packer's observed member vector, preserving
            # the independently pinned installed-record check in this function.
            from unittest.mock import patch
            members = [b''] * 19
            with patch.object(OWNER['package_import'], 'read_inputs', return_value=members):
                with self.assertRaisesRegex(ValueError, 'reviewed bytecount'):
                    OWNER['removal_input'](args)
            args.removal_request_sha256 = '0'*64
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                OWNER['removal_input'](args)

    def test_actual_removal_frames(self):
        source = SCRIPTS.parent / 'prototypes/native-filesystem-session/removal_client.rs'
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            harness = root / 'frames.rs'
            harness.write_text('extern crate self as filesystem_service;\n'
                'pub mod channel { pub const POLLS: usize = 100000; '
                'pub trait Io { fn transfer(&mut self, writing: bool, bytes: &mut [u8]) -> i64; '
                'fn wait(&mut self, writing: bool) -> i64; fn close(&mut self) -> [i64;2]; }}\n'
                '#[path = ' + json.dumps(str(source)) + '] mod removal_client;\n')
            compiler = shutil.which('rustc')
            self.assertIsNotNone(compiler, 'required Rust compiler unavailable')
            for command in ([compiler, '--edition=2024', '-Dwarnings', '--test', str(harness), '-o', str(root/'frames')],
                            [str(root/'frames')]):
                result = subprocess.run(command, capture_output=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr.decode()+result.stdout.decode())

    def test_removal_image_binds_request_and_keeps_the_ordinary_envelope(self):
        from test_package_import_image import members, envelope, digest
        from unittest.mock import patch
        image = runpy.run_path(str(SCRIPTS / 'build-persistent-zsh.py'))
        inputs = members()
        request = b'R' * 106
        owner = request + bytes.fromhex(digest(request))
        pins = (digest(inputs[11]), digest(inputs[13]))
        reference = OWNER['package_import'].pack('import', inputs, pins=pins)[0]
        expected = envelope(reference, owner=owner, engine=owner)
        with tempfile.TemporaryDirectory() as temp, patch.multiple(removal_request,
                RECORD=digest(inputs[12]), DESCRIPTOR=pins[0], TARGET=pins[1]):
            root = Path(temp).resolve()
            files = dict(zip(OWNER['package_import'].NAMES, inputs), **{
                'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': owner,
                'filesystem.elf': owner, 'removal-request.bin': request})
            for name, raw in files.items():
                (root / name).write_bytes(raw)
            lock = dict(schema='aether-r1-source-zsh-v1', roles={'import': dict(
                mode='native-package-removal-v1', removal_request_sha256=digest(request),
                envelope=digest(expected), members={name:digest(raw) for name,raw in files.items()})})
            lock_raw=json.dumps(lock).encode()
            (root/'artifacts.json').write_bytes(lock_raw)
            report={}
            self.assertEqual(image['source_envelope']('import', root, lock_sha256=digest(lock_raw),
                import_pins=pins, removal=request, report=report), (expected,digest(lock_raw)))
            self.assertEqual(report['role'],'removal')
            self.assertEqual(report['mode'],'native-package-removal-v1')
            for name in ('filesystem.elf', 'owner.bin'):
                with self.subTest(member=name):
                    (root/name).write_bytes(request)
                    row = lock['roles']['import']['members']
                    row[name] = digest(request)
                    raw = json.dumps(lock).encode()
                    (root/'artifacts.json').write_bytes(raw)
                    with self.assertRaisesRegex(ValueError, 'reviewed package'):
                        image['source_envelope']('import', root, lock_sha256=digest(raw),
                            import_pins=pins, removal=request)
                    (root/name).write_bytes(owner)
                    row[name] = digest(owner)

    def test_source_manifest_requires_removal_mode_and_explicit_request(self):
        image = runpy.run_path(str(SCRIPTS / 'build-persistent-zsh.py'))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            manifest = dict(schema='aether-r1-source-zsh-v1', roles={'import': dict(
                    mode='native-package-removal-v1', removal_request_sha256='0'*64)})
            raw = json.dumps(manifest).encode()
            (root / 'artifacts.json').write_bytes(raw)
            pin = hashlib.sha256(raw).hexdigest()
            with self.assertRaisesRegex(ValueError, 'explicit selection'):
                image['source_envelope']('import', root, lock_sha256=pin)
            with self.assertRaisesRegex(ValueError, 'mode or request differs'):
                image['source_envelope']('import', root, lock_sha256=pin, removal=b'other')


if __name__ == '__main__':
    unittest.main()
