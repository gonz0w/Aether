# SPDX-License-Identifier: BSD-2-Clause
"""Exercise input selection, fingerprints and existing import packer denials."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location('import_inputs', SCRIPTS / 'build-package-import-inputs.py')
INPUTS = importlib.util.module_from_spec(spec)
spec.loader.exec_module(INPUTS)


class ImportInputs(unittest.TestCase):
    def test_record_uses_current_payload_and_matches_engine_fingerprints(self):
        data = INPUTS.record(b'new native payload', b'notice')
        rows = [line.split(b'\t') for line in data.splitlines()]
        files = [row for row in rows if row[0] == b'file']
        self.assertEqual(files[0][1:3], [INPUTS.sha(b'new native payload').encode(), b'18'])
        manifest = b''.join(b'\t'.join(row[1:4]) + b'\n' for row in files)
        evidence = {row[1]: row[2] for row in rows if row[0] == b'evidence'}
        self.assertEqual(evidence[b'manifest_hash'], b'sha256:' + INPUTS.sha(manifest).encode())
        build = b''.join(row[1] + b'=' + row[2] + b'\n' for row in rows if row[0] == b'evidence')
        self.assertEqual(rows[2], [b'build-record', INPUTS.sha(build).encode()])
        with tempfile.TemporaryDirectory() as temp:
            record = Path(temp) / 'record.tsv'
            record.write_bytes(data)
            result = subprocess.run(['awk', '-v', 'mode=record', '-v', 'expected=bytecount',
                    '-f', str(INPUTS.PKG / 'mk/state-schema.awk'), record], capture_output=True)
            self.assertEqual((result.returncode, result.stderr), (0, b''))

    def test_bad_pin_and_links_are_refused(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'input'
            path.write_bytes(b'input')
            with self.assertRaisesRegex(ValueError, 'pin mismatch'):
                INPUTS.checked(path, '0' * 64)
            link = Path(temp) / 'link'
            link.symlink_to(path)
            with self.assertRaisesRegex(ValueError, 'regular input'):
                INPUTS.checked(link, INPUTS.sha(b'input'))
            with self.assertRaisesRegex(ValueError, 'pin mismatch'):
                INPUTS.checked(path, INPUTS.sha(b'input'), maximum=3)

    def test_stage_refuses_wrong_inputs_before_creating_output(self):
        with tempfile.TemporaryDirectory() as temp:
            output = Path(temp) / 'inputs'
            with self.assertRaisesRegex(ValueError, 'sealed payload'):
                INPUTS.stage(output, b'\x7fELF', b'notice', b'awk', b'toybox')
            self.assertFalse(output.exists())

    def test_all_roles_pack_with_independent_pins_and_output_is_exclusive(self):
        executable = b'\x7fELF' + bytes(27628)
        mawk, toybox, notice = b'\x7fELFawk', b'\x7fELFtoybox', b'n' * 1286
        pins = dict(BYTECOUNT_PIN=INPUTS.sha(executable), MAWK_PIN=INPUTS.sha(mawk),
                    TOYBOX_PIN=INPUTS.sha(toybox), LICENSE_PIN=INPUTS.sha(notice))
        with tempfile.TemporaryDirectory() as temp, patch.multiple(INPUTS, **pins):
            output = Path(temp) / 'inputs'
            result = INPUTS.stage(output, executable, notice, mawk, toybox)
            self.assertEqual(set(p.name for p in output.iterdir()), set(INPUTS.payload.NAMES))
            members = INPUTS.payload.read_inputs(output)
            for role in INPUTS.payload.ROLES:
                raw, mutations = INPUTS.payload.pack(role, members,
                            pins=(result['descriptor_sha256'], result['target_sha256']))
                self.assertLessEqual(mutations, 80)
                self.assertEqual(len(raw), result['roles'][role]['reference_bytes'])
                with self.assertRaisesRegex(ValueError, 'pin mismatch'):
                    INPUTS.payload.pack(role, members, pins=('0' * 64, result['target_sha256']))
            with self.assertRaises(FileExistsError):
                INPUTS.stage(output, executable, notice, mawk, toybox)
            self.assertEqual((output / 'bytecount.elf').read_bytes(), executable)


if __name__ == '__main__':
    unittest.main()
