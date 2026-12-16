# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the native register adapter, caller lookup and checked user copies."""
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_native_cleanup import block
from test_storage_partition import partition, sample_inputs
import installed_partition as installed

ROOT = Path(__file__).resolve().parents[1]


class NativePartition(unittest.TestCase):
    def test_installed_selection(self):
        records, guids = sample_inputs()
        envelope = b'AENFS015paired'
        disk = [*records[2][:4], 'b' * 64]
        pins = installed.selection(disk[0], guids, 41, 42, envelope)
        for tag in (b'AENFS014', b'AENFS016', b'AENFS017'):
            with self.subTest(tag=tag), self.assertRaisesRegex(ValueError, 'installed envelope'):
                installed.selection(disk[0], guids, 41, 42, tag + envelope[8:])
        fields = dict(record=disk, generation=7, guids=guids, pool=41, leaf=42, envelope=envelope, pins=pins)
        for change in (dict(record=records[2]), dict(record=[9, *disk[1:]]), dict(generation=0),
                       dict(guids=guids[16:] + guids[:16]), dict(pool=40), dict(leaf=43),
                       dict(envelope=b'AENFS014paired'), dict(envelope=envelope + b'x')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                installed.launch_plan(**{**fields, **change})
        first = installed.launch_plan(**fields)
        second = installed.launch_plan(**{**fields, 'generation': 8, 'record': [*disk[:4], 'c' * 64]})
        self.assertNotEqual(first[16:24], second[16:24])
        self.assertNotEqual(first[40:72], second[40:72])
        self.assertEqual(first[72:], second[72:])

    def test_dispatch(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        functions = ('byte', 'readUserBytes', 'copy', 'handle', 'lookup',
                     'storageCaller', 'partitionOperation')
        adapter = '\n'.join(block(native, 'fn ' + name + '(') for name in functions)
        memory = block(native, 'const MetadataMemory = struct') + ';'
        halt = block(native, 'fn sustainedOperation(')
        gate = halt[halt.index('        const storage_busy'):halt.index('        var busy =')]
        adapter += '\nfn storageBusy() bool {\n' + gate + 'return storage_busy;\n}'
        records, guids = sample_inputs()
        with tempfile.TemporaryDirectory(prefix='aether-partition-') as temp:
            path = Path(temp)
            (path / 'plan.bin').write_bytes(partition.make_plan(records, 42, guids))
            envelope = b'AENFS015paired'
            disk = [*records[2][:4], 'a' * 64]
            pins = installed.selection(disk[0], guids, 41, 42, envelope)
            plan = installed.launch_plan(disk, 11, guids, 41, 42, envelope, pins)
            (path / 'pins.bin').write_bytes(pins)
            (path / 'installed.bin').write_bytes(plan)
            host = path / 'dispatch.zig'
            fixture = ROOT / 'tests/fixtures/native_partition.zig'
            host.write_text('\n'.join([fixture.read_text(), adapter, memory]))
            command = ['zig', 'test', '-fstrip', '--dep', 'partition', '-Mroot=' + str(host),
                       '-Mpartition=kernel/native_partition.zig', '--cache-dir', str(path / 'cache'),
                       '--global-cache-dir', str(path / 'global')]
            result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)
