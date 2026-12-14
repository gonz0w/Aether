# SPDX-License-Identifier: BSD-2-Clause
"""Offline selection controls. No external tools, builds or guest runs."""
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from contextlib import redirect_stderr
from io import StringIO

import build


class GrepCutTests(unittest.TestCase):
    def setUp(self):
        self.config = Path(__file__).with_name('miniconfig-grep-cut').read_text()
        self.generated = ''.join(
            ('# ' + line[:-2] + ' is not set' if line.endswith('=n') else line)
            + '\n' for line in self.config.splitlines()
        ) + 'CONFIG_TOYBOX_FORK=y\nCONFIG_TOYBOX_UID_SYS=100\nCONFIG_TOYBOX_UID_USR=500\n'

    def test_selection(self):
        build.check_grep_cut(self.generated)
        self.assertEqual(build.GREP_CUT, ('cut', 'grep'))

    def test_reject_drift(self):
        for invalid in (
            self.generated.replace('CONFIG_CUT=y\n', ''),
            self.generated.replace('CONFIG_GREP=y\n', ''),
            self.generated.replace('UID_SYS=100', 'UID_SYS=0'),
            self.generated + 'CONFIG_CUT=y\n',
            self.generated + 'CONFIG_SH=y\n',
            self.generated + '# CONFIG_CUT is not set\n',
            self.generated + 'CONFIG_EXTRA=1\n',
            *(self.generated.replace(f'# CONFIG_{key} is not set', f'CONFIG_{key}=y')
              for key in ('EGREP', 'FGREP', 'TOYBOX_SUID', 'TOYBOX_LIBZ')),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                build.check_grep_cut(invalid)

    def test_read_comparison(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            candidate = root / 'candidate'
            candidate.write_bytes(b'wrong')
            run = Mock()
            with self.assertRaisesRegex(ValueError, 'patch input'):
                build.apply_line_patch(root, candidate, run)
            run.assert_not_called()
            with patch.object(build, 'sha', return_value='changed'):
                with self.assertRaisesRegex(ValueError, 'source'):
                    build.check_lines(root, patched=False)
                with self.assertRaisesRegex(ValueError, 'source'):
                    build.check_lines(root, patched=True)

    def test_wrong_profile(self):
        with patch('sys.argv', ['build.py', '--profile', 'development-wc',
                                 '--sdk', '.', '--work', '.', '--archive', '.',
                                 '--tools-lock', '.', '--line-read-patch', 'candidate']):
            message = StringIO()
            with redirect_stderr(message), self.assertRaisesRegex(SystemExit, '2'):
                build.main()
            self.assertIn('line-read comparison requires development-grep-cut', message.getvalue())

    def test_dispatch(self):
        table = 'APPLET(toybox)\nAPPLET(cut)\nAPPLET(grep)'
        build.check_table(table, ('toybox', *build.GREP_CUT))
        for bad in (table + '\nAPPLET(egrep)', table.split('\n', 1)[1],
                    table.replace('grep', 'cut'), table.replace('cut', 'wc')):
            with self.subTest(table=bad), self.assertRaises(ValueError):
                build.check_table(bad, ('toybox', *build.GREP_CUT))


if __name__ == '__main__':
    unittest.main()
