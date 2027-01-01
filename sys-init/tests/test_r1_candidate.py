# SPDX-License-Identifier: BSD-2-Clause
"""Local controls for the fixed R1 reproduction selection. No native execution."""
import contextlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import r1_candidate as rc
import r1_notices


class Reproduction(unittest.TestCase):
    def test_selection(self):
        lock = json.loads(rc.LOCK.read_bytes())
        self.assertEqual(set(lock['archive_origins']), set(r1_notices.ARCHIVES))
        self.assertEqual(len(lock['inputs']), 25)
        self.assertEqual(len(rc.ARTIFACTS), len(set(rc.ARTIFACTS)))
        self.assertEqual(len(rc.ARTIFACTS), 18)
        for helper, pin in lock['review_tools'].items():
            rc.checked(rc.HERE / helper, pin)
        for name in r1_notices.ARCHIVES:
            self.assertEqual(sum(Path(p).name == name for p in lock['inputs']), 1)
        self.assertNotIn('source-inputs/toybox-0.8.14.tar.gz', lock['inputs'])
        self.assertEqual(len(lock['notices_sha256']), 64)

    def test_frozen_output_record(self):
        path = rc.HERE.parent / 'docs/r1-combined-outputs.json'
        record = json.loads(path.read_bytes())
        self.assertEqual(path.read_bytes(), rc.encode(record))
        self.assertEqual(record['profile'], 'development-cc-terminal')
        self.assertEqual(record['lock_sha256'], rc.sha(rc.LOCK))
        self.assertEqual(record['notices_sha256'], json.loads(rc.LOCK.read_bytes())['notices_sha256'])
        self.assertEqual(set(record['artifacts']), set(rc.ARTIFACTS))
        for digest in record['artifacts'].values():
            self.assertRegex(digest, '^[0-9a-f]{64}$')

    def test_host_29_preserves_frozen_inputs_and_records_differences(self):
        docs = rc.HERE.parent / 'docs'
        folder = docs / 'r1-host-29'
        lock_path = folder / 'r1-combined-lock.json'
        rc.checked(lock_path, '87be2e2316aaa23195b53d6011bed0309aea31003b01ddcb410ebe2e3689a610')
        frozen = json.loads(rc.LOCK.read_bytes())
        current = json.loads(lock_path.read_bytes())
        self.assertNotEqual(frozen.pop('source'), current.pop('source'))
        self.assertNotEqual(frozen['inputs'].pop('source-tools.json'),
                            current['inputs'].pop('source-tools.json'))
        for name in ('patch', 'xcrun', 'sh', 'bash', 'dash'):
            self.assertNotEqual(frozen['host']['helpers'].pop(name), current['host']['helpers'].pop(name))
        self.assertEqual(frozen, current)

        original = json.loads((docs / 'r1-combined-outputs.json').read_bytes())
        rc.checked(folder / 'outputs.json', 'c2b55b6fa6de105564eb3b85780b14a2aaa75f7f1bedff6b755e293787bf4609')
        data = (folder / 'outputs.json').read_bytes()
        result = json.loads(data)
        self.assertEqual(data, rc.encode(result))
        self.assertEqual(result['lock_sha256'], rc.sha(lock_path))
        self.assertEqual(result['profile'], original['profile'])
        self.assertEqual(result['notices_sha256'], current['notices_sha256'])
        self.assertEqual(set(result['artifacts']), set(rc.ARTIFACTS))
        changed = {key for key, value in result['artifacts'].items() if original['artifacts'][key] != value}
        self.assertEqual(changed, {
            'sdk/sdk.json', 'combined/owner/owner.bin', 'combined/owner/boot-data.bin',
            'combined/inputs/artifacts.json', 'combined/iso/envelope.bin', 'combined/iso/image/aether.iso',
        })

    def test_archive_tool_or_lock_drift_stops_before_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'input'
            data.write_bytes(b'original')
            seal = rc.sha(data)
            data.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                rc.checked(data, seal)
            with patch.object(sys, 'argv', ['rc', 'build', tmp, '--inputs', tmp,
                                            '--lock-sha256', '0' * 64]), patch.object(rc, 'build') as run:
                with self.assertRaises(ValueError):
                    rc.main()
                run.assert_not_called()

    def test_inventory_binds_additions_removals_modes_names_and_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            file = folder / 'input'
            extra = folder / 'extra'
            with self.assertRaises(ValueError):
                rc.inventory(folder)
            file.write_bytes(b'original')
            original = rc.inventory(folder)
            extra.write_bytes(b'original')
            self.assertNotEqual(original, rc.inventory(folder))
            file.unlink()
            self.assertNotEqual(original, rc.inventory(folder))
            extra.rename(file)
            file.chmod(0o755)
            self.assertNotEqual(original, rc.inventory(folder))
            file.chmod(0o644)
            self.assertEqual(original, rc.inventory(folder))
            for target in (file, folder):
                extra.symlink_to(target)
                with self.assertRaises(ValueError):
                    rc.inventory(folder)
                extra.unlink()

    def test_remeasure_every_binary_and_check_image_role(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve(strict=True)
            for name in rc.ARTIFACTS:
                path = work / name
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(name.encode())
            data = dict(role='development-cc-terminal', status='prepared',
                        iso_sha256=rc.sha(work / rc.ARTIFACTS[-1]),
                        kernel_sha256=rc.sha(work / rc.ARTIFACTS[-2]),
                        envelope_sha256=rc.sha(work / rc.ARTIFACTS[-3]))
            report = work / 'combined/iso/image.json'
            report.write_bytes(rc.encode(data))
            left = dict(artifacts=rc.products(work), notices_sha256='a' * 64)
            rc.compare(left, dict(left))
            with self.assertRaises(ValueError):
                rc.compare(left, dict(left, notices_sha256='b' * 64))
            (work / rc.ARTIFACTS[1]).write_bytes(b'different')
            with self.assertRaisesRegex(ValueError, 'libc.a'):
                rc.compare(left, dict(left, artifacts=rc.products(work)))
            report.write_bytes(rc.encode(dict(data, role='development-cc')))
            with self.assertRaises(ValueError):
                rc.products(work)
            report.write_bytes(rc.encode(data))
            (work / rc.ARTIFACTS[-1]).write_bytes(b'different')
            with self.assertRaises(ValueError):
                rc.products(work)
            (work / rc.ARTIFACTS[0]).unlink()
            with self.assertRaises(FileNotFoundError):
                rc.products(work)

    def test_only_compare_accepts_two_checkouts(self):
        for args in (['compare', '.'], ['build', '.', '--other', '.']):
            with patch.object(sys, 'argv', ['rc', *args, '--inputs', '.', '--lock-sha256', 'unused']), \
                    contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                rc.main()
            self.assertEqual(error.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
