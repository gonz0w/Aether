# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for the boundary between #410 and installed Slate evidence."""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import audit_capacity as audit


class CapacityAudit(unittest.TestCase):
    def setUp(self):
        self.records = audit.read(audit.RECORD)
        self.outputs = audit.read(audit.OUTPUTS)
        self.ledger = audit.read(audit.LEDGER)

    def compare(self):
        audit.compare(self.records, self.outputs, self.ledger)

    def test_recorded_comparison(self):
        self.compare()

    def test_changed_desktop_source(self):
        original = audit.source

        def drift(commit, path):
            data = original(commit, path)
            if commit == audit.DESKTOP['netiso246'] and path == 'pkg-mgr/development_local.rs':
                return data.replace(b'LOCAL_COUNT: usize = 8;', b'LOCAL_COUNT: usize = 9;')
            return data

        with patch.object(audit, 'source', drift), self.assertRaisesRegex(ValueError, 'historical desktop source drift'):
            audit.check_sources()

    def test_current_drift_reports_all_changed_paths(self):
        paths = ('pkg-mgr/development_local.rs', 'pkg-mgr/development.rs')
        original = Path.read_bytes

        def desktop(path):
            name = path.relative_to(audit.ROOT).as_posix()
            if name == 'sys-init/tests/capacity-files.c':
                return original(path)
            return audit.source(audit.DESKTOP['iso29'], name)

        def changed(path):
            data = desktop(path)
            return data + b' ' if path.relative_to(audit.ROOT).as_posix() in paths else data

        with patch.object(Path, 'read_bytes', desktop):
            audit.check_sources()
        with patch.object(Path, 'read_bytes', changed), self.assertRaises(ValueError) as error:
            audit.check_sources()
        self.assertEqual(str(error.exception), 'current desktop source drift ' + ', '.join(paths))

    def test_wrong_stage(self):
        self.records['compiler'][2]['count'] = 7
        with self.assertRaisesRegex(ValueError, 'membership'):
            self.compare()

    def test_discontinuous_compiler_disk(self):
        self.records['compiler'][3]['before'] = self.records['compiler'][0]['after']
        with self.assertRaisesRegex(ValueError, 'compiler disk'):
            self.compare()

    def test_different_initial_disk(self):
        self.records['netiso246']['initial'] = self.ledger['boots']['netiso246']['install']
        with self.assertRaisesRegex(ValueError, 'initial disk'):
            self.compare()

    def test_mixed_profiles(self):
        self.records['iso29']['snapshot'] = self.records['netiso246']['snapshot']
        with self.assertRaisesRegex(ValueError, 'selection'):
            self.compare()

    def test_wrong_engine(self):
        self.records['iso29']['engine'] = self.outputs['artifacts']['combined/engine/filesystem.elf']
        with self.assertRaisesRegex(ValueError, 'shared engine'):
            self.compare()

    def test_home_limit(self):
        self.records['iso29']['limits']['home_file_bytes'] = 4095
        with self.assertRaisesRegex(ValueError, 'limits'):
            self.compare()

    def test_missing_is_not_empty(self):
        self.assertEqual(audit.listings(b'verified bytecount 0.1\n'), [])
        self.assertEqual(audit.listings(b'pkg list; print LIST $?\nLIST 0\n'), [[]])
        with self.assertRaises(ValueError):
            audit.listings(b'pkg list; print LIST $?\nLIST 1\n')
        self.records['netiso246']['boots'][0]['listings'] = [[]]
        with self.assertRaisesRegex(ValueError, 'package lists'):
            self.compare()

    def test_missing_post_removal_listing(self):
        self.records['iso29']['boots'][0]['listings'].pop()
        with self.assertRaisesRegex(ValueError, 'package lists'):
            self.compare()

    def test_wrong_cold_chain(self):
        self.ledger['boots']['iso29']['boots'][1]['previous'] = self.records['iso29']['initial']
        with self.assertRaisesRegex(ValueError, 'desktop disk'):
            self.compare()

    def test_wrong_serial(self):
        self.records['iso29']['boots'].reverse()
        with self.assertRaisesRegex(ValueError, 'serial identity'):
            self.compare()


if __name__ == '__main__':
    unittest.main()
