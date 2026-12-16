# SPDX-License-Identifier: BSD-2-Clause
"""Opt-in image controls, using synthetic frames and UART only."""
import importlib
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'sys-init/scripts'), str(ROOT / 'pkg-mgr')]
from development_bundle import HEADER

image = importlib.import_module('build-persistent-zsh')
runner = importlib.import_module('run-development')


def frame(tag, size):
    return HEADER.pack(tag, 64, size, 1, 1, 1, 1) + bytes(64 + size + 4)


class DevelopmentMake(unittest.TestCase):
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
