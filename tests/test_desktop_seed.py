# SPDX-License-Identifier: BSD-2-Clause
"""Run the real seed supervisor against a checked native-trap transcript."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Seed(unittest.TestCase):
    def test_commit_and_cleanup(self):
        with tempfile.TemporaryDirectory() as name:
            work = Path(name)
            data = bytes(i % 251 for i in range(5003))
            values = ','.join(map(str, data))
            (work / 'seed-bytes.h').write_text(values)
            (work / 'program.h').write_text(
                'static const unsigned char program[] = {' + values + '};\n')
            executable = work / 'seed'
            subprocess.run([os.environ.get('CC', 'clang'), '-std=c11', '-Wall',
                            '-Wextra', '-Werror', '-I', str(work),
                            str(ROOT / 'tests/desktop_vm/seed_host.c'),
                            '-o', str(executable)], check=True, timeout=60)
            for mode in range(6):
                with self.subTest(mode=mode):
                    subprocess.run([str(executable), str(mode)], check=True,
                                   timeout=5)


if __name__ == '__main__':
    unittest.main()
