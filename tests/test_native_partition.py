# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the native register adapter, caller lookup and checked user copies."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_native_cleanup import block
from test_storage_partition import partition, sample_inputs

ROOT = Path(__file__).resolve().parents[1]


class NativePartition(unittest.TestCase):
    def test_dispatch(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        functions = ('byte', 'readUserBytes', 'copy', 'handle', 'lookup',
                     'storageCaller', 'partitionOperation')
        adapter = '\n'.join(block(native, 'fn ' + name + '(') for name in functions)
        memory = block(native, 'const MetadataMemory = struct') + ';'
        records, guids = sample_inputs()
        with tempfile.TemporaryDirectory(prefix='aether-partition-') as temp:
            path = Path(temp)
            (path / 'plan.bin').write_bytes(partition.make_plan(records, 42, guids))
            host = path / 'dispatch.zig'
            fixture = ROOT / 'tests/fixtures/native_partition.zig'
            host.write_text('\n'.join([fixture.read_text(), adapter, memory]))
            command = ['zig', 'test', '-fstrip', '--dep', 'partition', '-Mroot=' + str(host),
                       '-Mpartition=kernel/native_partition.zig', '--cache-dir', str(path / 'cache'),
                       '--global-cache-dir', str(path / 'global')]
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)
