# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for the separate installed activation diagnostic."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from desktop_vm import activation


class Activation(unittest.TestCase):
    good = [True] * 15 + [False] * 4

    def test_code_order_and_completion(self):
        for code in range(16):
            strip = [True] * 15 + [bool(code & (1 << i)) for i in range(4)]
            result = activation.result(strip, self.good, [])
            self.assertEqual(result['lower']['code'], code)
            self.assertEqual(result['outcome'] == 'pass', code == 0)
        for i in range(15):
            strip = self.good.copy()
            strip[i] = False
            self.assertEqual(activation.result(self.good, strip, [])['outcome'],
                             'diagnostic mismatch')
        for bad in (self.good[:-1], self.good + [True], [1] * 19):
            with self.assertRaises(ValueError):
                activation.outcome(bad)
        self.assertNotEqual(activation.result(None, self.good, [])['outcome'], 'pass')
        self.assertNotEqual(activation.result(self.good, self.good, ['upper'])['outcome'], 'pass')

    def test_mismatch_retains_export_without_passing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            raw = json.dumps(activation.result(self.good, None, [])).encode()
            (root / 'result.json').write_bytes(raw)
            with self.assertRaisesRegex(ValueError, 'unchanged disk'):
                activation.finish_export(root, 'pair', 'before', 'before')
            self.assertFalse((root / 'export.json').exists())
            with self.assertRaisesRegex(ValueError, 'diagnostic mismatch'):
                activation.finish_export(root, 'pair', 'before', 'after')
            self.assertEqual(json.loads((root / 'export.json').read_bytes()),
                             dict(pair='pair', before='before', stopped='after',
                                  result=hashlib.sha256(raw).hexdigest()))
            with self.assertRaises(FileExistsError):
                activation.finish_export(root, 'pair', 'before', 'after')
