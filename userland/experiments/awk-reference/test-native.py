#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Focused producer controls; no source build or target execution."""
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('native_mawk',HERE / 'build-native.py')
producer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(producer)


def elf(kind=1):
    data = bytearray(64)
    data[:6] = b'\x7fELF\x02\x01'
    struct.pack_into('<HH',data,16,kind,62)
    return data


class ProducerControls(unittest.TestCase):
    def test_provider_order_and_target_rejection(self):
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            paths = [work / name for name in ('second.o','_Fork.o','first.o')]
            for path in paths:
                path.write_bytes(elf())
            binding = dict(objects=paths)
            self.assertEqual(producer.ordered_providers(binding,work),[path.resolve() for path in paths])
            for invalid in ([],paths + paths[:1],paths[:1]):
                with self.assertRaises(ValueError):
                    producer.ordered_providers(dict(objects=invalid),work)
            paths[0].write_bytes(b'\xcf\xfa\xed\xfe' + bytes(60))
            with self.assertRaisesRegex(ValueError,'ELF64'):
                producer.ordered_providers(binding,work)
            paths[0].write_bytes(elf(2))
            with self.assertRaisesRegex(ValueError,'relocatable'):
                producer.ordered_providers(binding,work)
            with self.assertRaisesRegex(ValueError,'outside'):
                producer.ordered_providers(dict(objects=[HERE / 'math-probe.c']),work)

    def test_mawk_order_is_not_a_glob(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'Makefile'
            path.write_text('OBJS = parse$o scan$o \\\n main$o\n')
            self.assertEqual([p.name for p in producer.ordered_mawk_objects(path)],
                             ['parse.o','scan.o','main.o'])
            for value in ('', 'OBJS = parse$o parse$o\n', 'OBJS = $(OTHER)\n'):
                path.write_text(value)
                with self.assertRaises(ValueError):
                    producer.ordered_mawk_objects(path)

    def test_static_elf_summary_has_no_intake_override(self):
        data = elf(2)
        struct.pack_into('<Q',data,32,64)
        struct.pack_into('<HH',data,54,56,2)
        data += struct.pack('<IIQQQQQQ',1,5,0,0x200000,0x200000,1,0x40000,4096)
        data += struct.pack('<IIQQQQQQ',0x6474e551,6,0,0,0,0,0,0)
        self.assertEqual(producer.elf_summary(data)[0]['pages'],64)
        for field,value in ((64,3),(68,7),(124,7)):
            broken = bytearray(data)
            struct.pack_into('<I',broken,field,value)
            with self.assertRaises(ValueError):
                producer.elf_summary(broken)
        with self.assertRaises(ValueError):
            producer.elf_summary(data[:32])

    def test_wrapper_routes_real_argument_vectors(self):
        with tempfile.TemporaryDirectory(prefix='mawk wrapper ') as temporary:
            work = Path(temporary)
            recorder = work / 'compiler'
            recorder.write_text('#!' + sys.executable + '\nimport json,os,sys\n'
                                'open(os.environ["RECORDED"],"w").write(json.dumps(sys.argv[1:]))\n')
            recorder.chmod(0o700)
            script = work / 'targetcc'
            script.write_text(producer.wrapper([str(recorder),'--target=x86_64-linux-musl'],
                                               ['-nostdlib','crt1.o'],['second.o','_Fork.o','libc.a']))
            script.chmod(0o700)
            recorded = work / 'args.json'
            env = dict(PATH='/usr/bin:/bin',RECORDED=str(recorded))
            for args,expected in ((['-c','file with spaces.c'],['-c','file with spaces.c']),
                                  (['--version'],['--version']),
                                  (['file with spaces.c','-o','result'],
                                   ['-nostdlib','crt1.o','file with spaces.c','-o','result',
                                    'second.o','_Fork.o','libc.a'])):
                subprocess.run([str(script),*args],env=env,check=True,timeout=15)
                self.assertEqual(json.loads(recorded.read_text()),['--target=x86_64-linux-musl',*expected])

    def test_stable_ids_choose_specific_roots_first(self):
        self.assertEqual(producer.identifiers('-I/repo/sdk/include -I/repo/build/native',
                         {'/repo':'$ROOT','/repo/sdk':'$SDK','/repo/build/native':'$OUT'}),
                         '-I$SDK/include -I$OUT')

    def test_bad_archive_stops_before_output_or_tools(self):
        with tempfile.TemporaryDirectory(prefix='mawk-native-check-',dir=producer.ROOT / 'userland/build') as temporary:
            work = Path(temporary)
            archive = work / 'wrong.tgz'
            archive.write_bytes(b'wrong source')
            output = work / 'out'
            result = subprocess.run([sys.executable,'-B',str(HERE / 'build-native.py'),
                                    '--archive',str(archive),'--sdk',str(work / 'absent-sdk'),
                                    '--tools-lock',str(work / 'absent-lock'),'--out-dir',str(output)],
                                    env=dict(PATH='/usr/bin:/bin'),capture_output=True,timeout=15)
            self.assertNotEqual(result.returncode,0)
            self.assertIn(b'differs from source.lock.json',result.stderr)
            self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
