# SPDX-License-Identifier: BSD-2-Clause
"""Opt-in image controls, using synthetic frames and UART only."""
import importlib
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'sys-init/scripts'), str(ROOT / 'pkg-mgr')]
from development_bundle import HEADER

image = importlib.import_module('build-persistent-zsh')
runner = importlib.import_module('run-development')


def frame(tag, size):
    return HEADER.pack(tag, 64, size, 1, 1, 1, 1) + bytes(64 + size + 4)


class DevelopmentMake(unittest.TestCase):
    def test_recipe_checks_require_embedded_make_and_observe_real_results(self):
        seed = (b'\ninstalled wc 0.8.14\nWCADD 0\na.c\nz.c\nFILES 0\n'
                b'.PHONY: all bad\nall:\n\t@/pkg/wc -l\ncount: sources\n\t@/pkg/wc -l\n'
                b'bad:\n\t@/pkg/wc -c\nRULES 0\n')
        verify = b'\nverified make 4.4.1\nMV 0\nverified wc 0.8.14\nWV 0\n'
        build = (verify + b'installed make 4.4.1\nMADD 0\n' + runner.MAKE_VERSION
                 + b'MVERSION 0\nBUILD 0\n2\nRESULT 0\n')
        cold = (verify + b"2\nSAVED 0\nNEWER 0\nmake: 'count' is up to date.\nSKIP 0\n"
                b'STALE 0\nBUILD 0\n3\nRESULT 0\n'
                b'make: /pkg/wc: Permission denied\nBAD 2\n3\nAFTER 0\n')
        for mode, text, children in [('recipe-seed', seed, 0), ('recipe-build', build, 3),
                                     ('recipe-rebuild', cold, 5)]:
            args = SimpleNamespace(with_make=False, with_package_disk=True)
            with self.assertRaisesRegex(ValueError, 'require --with-make'):
                runner.selection(args, mode)
            self.assertTrue(all(len(c) <= 71 and c.endswith(b'\r') for c in runner.RECIPE_INPUTS[mode]))
            runner.check_recipe(text, mode, children)
            with self.assertRaises(ValueError):
                runner.check_recipe(text + b'installed other\n', mode, children)
            with self.assertRaises(ValueError):
                runner.check_recipe(text, mode, children + 1)
        for bad in [cold.replace(b'BAD 2', b'BAD 0'), cold.replace(b'3\nRESULT', b'2\nRESULT'),
                    cold.replace(b'SKIP 0', b'SKIP 1'), cold.replace(b'STALE 0', b'STALE 1'),
                    cold.replace(b'Permission denied', b'Argument list too long'),
                    cold + b'make: Current time: Timestamp out of range\n',
                    cold + b'make: warning: Clock skew detected.\n',
                    cold.replace(b'SAVED 0', b'SAVED 1'), cold + b'BUILD 0\n']:
            with self.assertRaises(ValueError):
                runner.check_recipe(bad, 'recipe-rebuild', 5)

    def test_guest_time_must_advance_within_launch_window(self):
        sample = b'\nUTC 1800000001\n'
        self.assertEqual(runner.check_time(sample, 1800000000, 1800000020, 1799999999), 1800000001)
        for bad in (b'', sample * 2, b'\nUTC 0\n', b'\nUTC 1791290040\n', b'\nUTC 1800000040\n'):
            with self.assertRaises(ValueError):
                runner.check_time(bad, 1800000000, 1800000020, None)
        with self.assertRaises(ValueError):
            runner.check_time(sample, 1800000000, 1800000020, 1800000001)

    def test_explicit_envelope(self):
        three = frame(b'AEDEV001', 1286) + frame(b'AEDEVWC1', 666) + frame(b'AEDEVGC1', 18652)
        four = three + frame(b'AEDEVMA1', 35151)
        members = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o'}
        for role, good, bad, tag in [('development', three, four, b'AENFS014'),
                                     ('development-make', four, three, b'AENFS017')]:
            members['boot-data.bin'] = good
            self.assertEqual(image.pack_envelope(role, b'e', members, None)[:8], tag)
            members['boot-data.bin'] = bad
            with self.assertRaises(ValueError):
                image.pack_envelope(role, b'e', members, None)

    def test_reject_superseded_image_even_with_matching_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            envelope = root / 'envelope.bin'
            for tag in (b'AENFS014', b'AENFS015', b'AENFS016'):
                envelope.write_bytes(tag)
                report = dict(envelope_sha256=runner.boot.digest(envelope))
                with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'rebuild'):
                    runner.check_embedded_make(root, report)
            envelope.write_bytes(b'AENFS017')
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                runner.check_embedded_make(root, report)
            runner.check_embedded_make(root, dict(envelope_sha256=runner.boot.digest(envelope)))

    def test_no_publish_or_launch_shortcuts(self):
        base = (b'\nbytecount 0.1\nwc 0.8.14\ntoybox-dev 0.8.14\nmake 4.4.1\nLIST 0\n'
                b'verified make 4.4.1\nMVERIFY 0\nMFLAG 1\n' + runner.MAKE_VERSION +
                b'NATIVE CLEANUP example\nMVERSION 0\n')
        install = b'\nMABSENT 1\ninstalled make 4.4.1\nMADD 0\nMDUP 1\n'
        cold = (b'\nabcdef SAVED 0\nverified bytecount 0.1\nVERIFY 0\n'
                b'verified wc 0.8.14\nWCVERIFY 0\nverified toybox-dev 0.8.14\nTV 0\n6\nRUN 0\n')
        for mode, prefix in [('make-install', install), ('make-cold', cold)]:
            good = prefix + base
            runner.check_make(good, mode)
            for bad in [good + install, good.replace(b'MVERSION 0', b'MVERSION 1'),
                        good.replace(b'MVERIFY 0', b'MVERIFY 1'), good.replace(b'MFLAG 1', b'MFLAG 0'),
                        good.replace(b'GNU Make 4.4.1', b'GNU Make 4.4'), good + runner.MAKE_VERSION]:
                with self.assertRaises(ValueError):
                    runner.check_make(bad, mode)
        for commands in runner.MAKE_INSTALL, runner.MAKE_COLD:
            self.assertTrue(all(len(command) <= 71 and command.endswith(b'\r') for command in commands))


if __name__ == '__main__':
    unittest.main()
