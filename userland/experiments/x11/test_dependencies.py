# SPDX-License-Identifier: BSD-2-Clause
"""Refuse a bad server dependency before extracting any upstream source."""
import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('dependencies', Path(__file__).with_name('dependencies.py'))
xvfb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(xvfb)


class Inputs(unittest.TestCase):
    def test_missing_and_changed_sources(self):
        original = xvfb.PINS
        try:
            for name, pin in original.items():
                xvfb.PINS = {name: pin}
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    work = root / 'work'
                    for data in (None, b'changed archive'):
                        if data is not None:
                            (root / (name + '.tar.xz')).write_bytes(data)
                        with self.assertRaisesRegex(ValueError, 'missing or mismatched'):
                            xvfb.sources(root, work)
                        self.assertFalse(work.exists())
        finally:
            xvfb.PINS = original
