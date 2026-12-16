# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic compiler selection, handoff and serial controls."""
import codecs
import importlib
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'sys-init/scripts'), str(ROOT / 'pkg-mgr')]
import development_bundle as bundle

image = importlib.import_module('build-persistent-zsh')
runner = importlib.import_module('run-development')


def frame(tag, notice):
    return bundle.HEADER.pack(tag, 64, notice, 1, 1, 1, 1) + bytes(64 + notice + 4)


class Compiler(unittest.TestCase):
    def test_closed_frame(self):
        # The synthetic frame contains no actual licensed material or executable.
        notice = bytes(26428)
        prefix = frame(b'AEDEV001', 1286) + frame(b'AEDEVWC1', 666)
        make = frame(b'AEDEVMA1', 35151)
        members = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o'}
        elf = b'\x7fELF\x02\x01\x01' + bytes(9) + struct.pack('<HHI', 2, 62, 1) + bytes(40)
        app = elf + bytes(4096)
        sdk = dict(sdk_receipt_sha256='ab' * 32, sdk_stage_sha256='cd' * 32)
        fit = dict(sdk, profile='development-cc', source_sha256=bundle.CC_SOURCE,
                   compiler_sha256=bundle._digest(elf), runner_sha256=bundle._digest(app),
                   tools_sha256='ef' * 32, slot_offset=64)

        def record(selected):
            return bundle.cc_frame(elf, notice, app, fit['tools_sha256'], selected, sdk)

        with self.assertRaises(ValueError):
            record(fit)
        with patch.object(bundle, 'CC_LICENSE', bundle._digest(notice)):
            for key in fit:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    record({**fit, key: 65 if key == 'slot_offset' else ''})
            cc = record(fit)
            members['boot-data.bin'] = prefix + cc + make
            self.assertEqual(image.pack_envelope('development-cc', b'e', members, None)[:8], b'AENFS018')
            for role in ('development', 'development-make', 'development-disk'):
                with self.assertRaises(ValueError):
                    image.pack_envelope(role, b'e', members, None)
            for offset in (0, 8, 12, 16, 20, 24, 28, 32, 63, -69, -68, -64):
                bad = bytearray(cc)
                bad[offset] ^= 1
                with self.subTest(offset=offset), self.assertRaises(ValueError):
                    bundle.development_rows(prefix + bad + make, True, cc=True)
            for bad in (frame(b'AEDEVGC1', 18652), cc[:-1], cc + b'x'):
                with self.assertRaises(ValueError):
                    bundle.development_rows(prefix + bad + make, True, cc=True)

    def test_package_transfer(self):
        lines = runner.package_inputs()
        self.assertEqual(lines[0], b"src=''\r")
        body = bytearray()
        for line in lines[1:]:
            self.assertTrue(line.startswith(b"src+=$'") and line.endswith(b"'\r"))
            self.assertTrue(len(line) <= 71 and all(32 <= c < 127 for c in line[:-1]))
            body.extend(codecs.escape_decode(line[7:-2])[0])
        self.assertEqual(body, (ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c').read_bytes())
        with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
            runner.package_inputs()

    def test_selection_and_evidence(self):
        checks = [
            ('link-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\napp: main.c plus.c api.h\n'
             b'\t@/bin/cc main.c plus.c api.h\nbc: bc.c\n\t@/bin/cc bc.c\nRULES 0\n'),
            ('link-build', 3, b'\nverified make 4.4.1\nMV 0\nBUILD 0\nSAVE 0\nRUN 42\n'),
            ('link-rebuild', 8, b"\nSAVED 42\nmake: 'app' is up to date.\nSKIP 0\nSTALE 0\nBUILD 0\n"
             b'CHANGED 43\nMISSING 2\nEMPTY 0\nREFUSED 126\nORIGINAL 42\n'),
            ('link-package', 3, b'\nSOURCE 0 2288\nBC 0\nCOUNT 0\n6\nVALUE 0\n'),
            ('cc-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\napp: main.c\n\t@/bin/cc\nRULES 0\n'
             b'int main(void) { return 6 * 7; }\nSOURCE 0\n'),
            ('cc-build', 3, b'\nverified make 4.4.1\nMV 0\nBUILD 0\nSAVE 0\nRUN 42\n'),
            ('cc-rebuild', 8, b"\nSAVED 42\nmake: 'app' is up to date.\nSKIP 0\nBUILD 0\n"
             b'CHANGED 43\nINVALID 2\nEMPTY 0\nREFUSED 126\nORIGINAL 42\n'),
        ]
        args = SimpleNamespace(with_make=False, with_cc=True)
        for mode, children, text in checks:
            self.assertTrue(all(c.endswith(b'\r') and len(c) <= 71 for c in runner.CC_INPUTS[mode]))
            self.assertEqual(runner.selection(args, mode), 'development-cc')
            with self.assertRaises(ValueError):
                runner.selection(SimpleNamespace(with_make=True), mode)
            runner.check_cc(text, mode, children)
            with self.assertRaises(ValueError):
                runner.check_cc(text, mode, children + 1)
            for bad in (text * 2, text[:-2], text + b'clock skew\n'):
                with self.assertRaises(ValueError):
                    runner.check_cc(bad, mode, children)
        for marker in (b'CHANGED 43', b'REFUSED 126', b'INVALID 2', b'EMPTY 0'):
            with self.assertRaises(ValueError):
                runner.check_cc(text.replace(marker, b'wrong'), mode, children)
        for mode in ('first', 'make-install', 'recipe-seed'):
            with self.assertRaises(ValueError):
                runner.selection(args, mode)


if __name__ == '__main__':
    unittest.main()
