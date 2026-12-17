# SPDX-License-Identifier: BSD-2-Clause
"""Home truncation session results and exact stopped writer continuity."""
import copy
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
development = importlib.import_module('run-development')
HOST = dict(status='complete', terminal='halt', host_stop_confirmed=True,
            group_absent=True, capture_complete=True)


def uart(mode):
    lines = [b'NATIVE MEMORY admitted slot=0 generation=1 used=1 remaining=1\n',
             b'NATIVE MEMORY admitted slot=1 generation=1 used=1 remaining=1\n']
    output = [b'LONG[xyz] 0', b'EMPTY[] 0', b'HELD[kept] 0', b'AFTER[works] 0']
    if mode == 'truncate':
        output = [b'TSEED 0', b'TSHORT 0', b'TAPPEND 0', b'TESEED 0', b'TEMPTY 0', b'THOLD 0',
                  b'TDENY 1', b'TCLOSE 0', b'THEALTH 0', *output, b'TDONE 0']
    else:
        output.append(b'TCOLD 0')
    lines.extend(b'\n' + line + b'\n' for line in output)
    lines.extend([b'NATIVE terminal slot=1 generation=1 kind=1 detail=0\n',
                  b'NATIVE CLEANUP v=1 slot=1 generation=1 phase=7 selected=10 pages=640 reclaimed=1\n',
                  b'NATIVE terminal slot=0 generation=1 kind=1 detail=0\n',
                  b'NATIVE CLEANUP v=1 slot=0 generation=1 phase=7 selected=10 pages=8192 reclaimed=2\n',
                  b'AETHER DEVELOPMENT OWNER v=1 requests=90 descendants=0 root_status=0 pipe_cleanup=0 mode_cleanup=0\n',
                  b'NATIVE init halted ticks=30 idle=2 reclaimed=2\nAETHER NATIVE BLOCK PASS\n'])
    return b''.join(lines)


class DevelopmentTruncate(unittest.TestCase):
    def test_profile_and_fixture_selection_preserve_existing_images(self):
        args = SimpleNamespace(with_make=False, fixture=Path('fresh'))
        self.assertEqual(development.selection(args, 'truncate'), 'development')
        args.fixture = None
        self.assertEqual(development.selection(args, 'truncate-cold'), 'development')
        for changed in ({'with_terminal': True}, {'with_make': True}, {'with_cc': True},
                        {'package_disk': Path('disk')}, {'with_package_disk': True},
                        {'with_make_choices': True}, {'fixture': Path('another-fixture')}):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                development.selection(SimpleNamespace(**(vars(args) | changed)), 'truncate-cold')
        with self.assertRaises(ValueError):
            development.selection(args, 'truncate')
        self.assertTrue(all(0 < len(line) <= 71 and line.endswith(b'\r')
                            for sequence in development.TRUNCATE_INPUTS.values() for line in sequence))

    def test_configured_plan_rejects_before_session_allocation(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder).resolve()
            (image / 'image.json').write_text(json.dumps(dict(role='development', status='prepared')))
            args = SimpleNamespace(image=image, with_make=False, fixture=image / 'fixture', session=image / 'new')
            verifier = SimpleNamespace(verify_image=lambda *_: 0)
            with patch.dict(sys.modules, serial_boot=verifier), self.assertRaisesRegex(ValueError, 'unconfigured'):
                development.verified_selection(args, 'truncate')
            self.assertFalse(args.session.exists())

    def test_writer_and_cold_require_exact_bytes_and_statuses(self):
        for mode in development.TRUNCATE_INPUTS:
            raw = uart(mode)
            result = development.check(raw, mode, HOST)
            self.assertEqual(result['contents'], dict(long='xyz', empty='', held='kept', after='works'))
            for old, new in [(b'LONG[xyz]', b'LONG[xyzdefghijkl]'), (b'EMPTY[]', b'EMPTY[nonempty]'),
                             (b'HELD[kept]', b'HELD[lost]'), (b'AFTER[works]', b'AFTER[]'),
                             (b'kind=1 detail=0', b'kind=3 detail=143'), (b'phase=7', b'phase=6'),
                             (b'descendants=0', b'descendants=1'), (b'reclaimed=2\nAETHER', b'reclaimed=1\nAETHER')]:
                with self.subTest(mode=mode, old=old), self.assertRaises(ValueError):
                    development.check(raw.replace(old, new), mode, HOST)
            with self.assertRaises(ValueError):
                development.check(raw, mode, HOST | {'host_stop_confirmed': False})
        for old, new in [(b'TDENY 1', b'TDENY 0'), (b'TEMPTY 0', b'TEMPTY 1')]:
            with self.assertRaises(ValueError):
                development.check(uart('truncate').replace(old, new), 'truncate', HOST)
        with self.assertRaises(ValueError):
            development.check(uart('truncate-cold'), 'truncate', HOST)

    def test_missing_duplicate_or_reordered_writer_evidence_fails(self):
        raw = uart('truncate')
        for bad in (raw.replace(b'\nTSEED 0\n', b''),
                    raw.replace(b'\nTHOLD 0\n', b'\nTHOLD 0\nTHOLD 0\n'),
                    raw.replace(b'TSEED 0', b'TEMP').replace(b'TSHORT 0', b'TSEED 0').replace(b'TEMP', b'TSHORT 0'),
                    raw.replace(b'\nTDENY 1\n', b'') + b'\nTDENY 1\n',
                    raw.replace(b'\nLONG[xyz] 0\n', b'\nprint LONG[xyz] 0\n')):
            with self.subTest(bad=bad[:80]), self.assertRaises(ValueError):
                development.check(bad, 'truncate', HOST)

    def test_cold_binds_writer_result_disk_iso_and_export_hash(self):
        with tempfile.TemporaryDirectory() as folder:
            disk = Path(folder).resolve() / 'disk'
            disk.write_bytes(b'private disk')
            report = dict(iso_sha256='a' * 64)
            previous = dict(mode='truncate', status='passed', iso=report['iso_sha256'],
                            disk=development.boot.identity(disk), after='b' * 64,
                            observed=development.check(uart('truncate'), 'truncate', HOST), transport=HOST)
            with patch.object(development.boot, 'written_native_media_snapshot', return_value={'sha256': 'b' * 64}) as snapshot:
                self.assertEqual(development.truncate_continuity(previous, report, disk), {'sha256': 'b' * 64})
                snapshot.assert_called_once_with(disk, 'b' * 64)
            for key, value in [('mode', 'first'), ('status', 'failed'), ('iso', 'c' * 64),
                               ('disk', {}), ('observed', {}), ('transport', HOST | {'capture_complete': False})]:
                bad = copy.deepcopy(previous)
                bad[key] = value
                with patch.object(development.boot, 'written_native_media_snapshot') as snapshot, self.assertRaises(ValueError):
                    development.truncate_continuity(bad, report, disk)
                snapshot.assert_not_called()
            with patch.object(development.boot, 'written_native_media_snapshot', side_effect=ValueError('disk changed')):
                with self.assertRaisesRegex(ValueError, 'disk changed'):
                    development.truncate_continuity(previous, report, disk)


if __name__ == '__main__':
    unittest.main()
