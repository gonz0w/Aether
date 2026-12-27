# SPDX-License-Identifier: BSD-2-Clause
"""Offline controls. No compilers or upstream programs."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import origins_wc_headers as h


class Headers(unittest.TestCase):
    def test_dispatch(self):
        h.dispatch(b'\nAPPLET(wc)\n')
        for text in (b'', b'APPLET(cat)', b'APPLET(wc)\nAPPLET(wc)', b'APPLET(wc)\nAPPLET(alias)'):
            with self.assertRaises(ValueError):
                h.dispatch(text)

    def test_stop(self):
        h.completed(True, 2, h.STOP, 'build')
        for values in ((False, 2, h.STOP), (True, 0, h.STOP), (True, 2, b'failed'),
                       (True, 2, b'wrong ' + h.STOP)):
            with self.assertRaises(ValueError):
                h.completed(*values, 'build')

    def test_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            gen = Path(tmp).resolve()
            gen.chmod(0o700)
            header = gen / 'config.h'
            header.write_bytes(b'wc')
            with patch.object(h, 'HEADERS', {'config.h': h.sha(b'wc')}):
                h.headers(gen)
                extra = gen / 'extra.h'
                extra.touch()
                with self.assertRaises(ValueError):
                    h.headers(gen)
                extra.unlink()
                header.write_bytes(b'no')
                with self.assertRaises(ValueError):
                    h.headers(gen)
                header.unlink()
                with self.assertRaises(ValueError):
                    h.headers(gen)

    def test_generated_payload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            src = root / 'source'
            gen = src / 'generated'
            helpers = gen / 'unstripped'
            for directory in (src, gen, helpers, helpers / 'obj'):
                directory.mkdir(mode=0o700)
            for name in ('kconfig', 'mkflags'):
                (helpers / name).write_bytes(name.encode())
            config = b'# timestamp\nCONFIG_WC=y\n'
            info = {'config_sha256': h.sha(config)}
            (src / '.config').write_bytes(config)
            (gen / 'config.h').write_bytes(b'wc')
            with patch.object(h, 'HEADERS', {'config.h': h.sha(b'wc')}), patch.object(
                    h, 'CONFIG', h.sha(b'CONFIG_WC=y\n')):
                (helpers / 'obj/wc.o').touch()
                with self.assertRaises(ValueError):
                    h.publish(root, src, info)
                self.assertFalse((root / 'headers.json').exists())
                (helpers / 'obj/wc.o').unlink()
                (src / '.config').write_bytes(b'# timestamp\nCONFIG_CAT=y\n')
                with self.assertRaises(ValueError):
                    h.verify(src, info)
                (src / '.config').write_bytes(config)
                result = h.publish(root, src, info)
                self.assertEqual((root / 'headers.json').read_bytes(), result)
                self.assertIn(b'"status":"headers-only"', result)

    def test_stale_destination(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            root.chmod(0o700)
            out = root / 'existing'
            out.mkdir()
            with self.assertRaises(FileExistsError):
                h.wc.fresh(out)
            self.assertFalse((out / 'headers.json').exists())

    def test_sdk(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / 'sdk.json').write_bytes(b'{}')
            with self.assertRaises(ValueError):
                h.sdk_inputs(root)


if __name__ == '__main__':
    unittest.main()
