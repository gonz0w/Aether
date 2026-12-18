# SPDX-License-Identifier: BSD-2-Clause
"""Standalone reader evidence is distinct from a successful writer export."""
import importlib
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
reader = importlib.import_module('run-package-readback')


class Readback(unittest.TestCase):
    def setUp(self):
        self.transport = dict(status='complete', terminal='halt', group_absent=True,
                              host_stop_confirmed=True, stdout_eof=True, stderr_eof=True,
                              capture_complete=True, input_bytes=0)
        lines = []
        for n in range(1, 4):
            for i, byte in enumerate(range(32) if n == 1 else b'BNR'):
                lines.append(f'NATIVE observation slot=0 generation={n} offset={8*i} byte={byte}')
            lines.append(f'NATIVE terminal slot=0 generation={n} kind=1 detail=0')
            lines.append(f'NATIVE CLEANUP v=1 slot=0 generation={n} phase=7 selected=6 pages=8192 reclaimed={n}')
        lines.extend(['NATIVE supervisor result=100 reclaimed=3', 'AETHER NATIVE BLOCK PASS', ''])
        self.raw = '\n'.join(lines).encode()

    def test_development_parent_requires_matching_stopped_export(self):
        identity = [3, 41]
        result = dict(mode='local-withdraw', disk=identity, after='a'*64,
                      status='passed', observed=dict(export='confirmed'),
                      transport=self.transport | dict(input_bytes=92))
        reader.development_parent(result, 'local-withdraw', identity)
        for key, value in [('mode','local-cold'), ('disk',[3,42]),
                           ('status','failed'), ('observed',dict(export='unknown'))]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                reader.development_parent(result | {key:value}, 'local-withdraw', identity)
        for key in ('host_stop_confirmed','group_absent','capture_complete',
                    'stdout_eof','stderr_eof'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                reader.development_parent(result | dict(transport=result['transport'] | {key:False}),
                                          'local-withdraw', identity)
        for key, value in [('status','incomplete'), ('terminal','timeout')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                reader.development_parent(result | dict(transport=result['transport'] | {key:value}),
                                          'local-withdraw', identity)

    def test_complete_readback(self):
        self.assertEqual(reader.observe(self.raw, self.transport), bytes(range(32)).hex())

    def test_malformed_or_incomplete_does_not_establish_readback(self):
        for before, after in [(b'offset=248', b'offset=240'), (b'byte=78', b'byte=82'),
                              (b'detail=0', b'detail=5'), (b'phase=7', b'phase=6'),
                              (b'result=100', b'result=401'), (b'BLOCK PASS', b'BLOCK FAIL')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                reader.observe(self.raw.replace(before, after, 1), self.transport)
        for key in ('group_absent', 'host_stop_confirmed', 'capture_complete', 'stdout_eof', 'stderr_eof'):
            with self.subTest(field=key), self.assertRaises(ValueError):
                reader.observe(self.raw, dict(self.transport, **{key: False}))


if __name__ == '__main__':
    unittest.main()
