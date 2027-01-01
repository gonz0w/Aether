# SPDX-License-Identifier: BSD-2-Clause
"""Offline rescue selection checks without target or guest execution."""
from pathlib import Path
import unittest
import build


class RescueToolsTests(unittest.TestCase):
    def test_exact_names(self):
        self.assertEqual(build.RESCUE_TOOLS, ('[', 'basename', 'cat', 'dirname', 'echo', 'false',
            'head', 'ln', 'mkdir', 'mktemp', 'printf', 'pwd', 'rmdir', 'test', 'true', 'wc'))
        table = '\n'.join('APPLET(' + n + ')' for n in ('toybox', ':', *build.RESCUE_TOOLS))
        build.check_table(table, ('toybox', ':', *build.RESCUE_TOOLS))
        for bad in (table + '\nAPPLET([[)', table.replace('APPLET([)\n', ''),
                    table + '\nAPPLET(wc)', table.replace('APPLET(test)', 'APPLET(sh)')):
            with self.assertRaises(ValueError):
                build.check_table(bad, ('toybox', ':', *build.RESCUE_TOOLS))

    def test_config(self):
        text = Path(__file__).with_name('miniconfig-rescue-tools').read_text()
        generated = '\n'.join(('# ' + s[:-2] + ' is not set' if s.endswith('=n') else s)
                              for s in text.splitlines()) + '\nCONFIG_TEST_GLUE=y\nCONFIG_TOYBOX_FORK=y\n'
        build.check_rescue_tools(generated)
        for bad in (generated.replace('CONFIG_TEST=y\n', ''), generated + 'CONFIG_SH=y\n',
                    generated + 'CONFIG_TEST=y\n', generated.replace('CONFIG_TEST_GLUE=y\n', '')):
            with self.assertRaises(ValueError):
                build.check_rescue_tools(bad)


if __name__ == '__main__':
    unittest.main()
