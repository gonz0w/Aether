# SPDX-License-Identifier: BSD-2-Clause
"""Pinned native zlib decoder, source closure and Make dependency controls."""
import hashlib
import io
import os
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zlib

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / 'recipes/zpipe-native'
sys.path.insert(0, str(ROOT))
import development_bundle as bundle

ARCHIVE = os.environ.get('AETHER_ZLIB_ARCHIVE')
UPSTREAM = ('inflate.c', 'inftrees.c', 'inffast.c', 'adler32.c',
            'inftrees.h', 'inflate.h', 'inffast.h', 'inffixed.h')
LOCAL = ('zutil.h', 'config.h', 'zpipe.c', 'Makefile', 'LICENSE')
PREFIX = b'/* Aether port: select the checksum implementation. */\n#include "config.h"\n'
SOURCE_SHA = 'bb329a0a2cd0274d05519d61c667c062e06990d72e125ee2dfa8de64f0119d16'


def sources():
    with Path(ARCHIVE).open('rb') as stream:
        raw = stream.read(1502831)
    if len(raw) != 1502830 or hashlib.sha256(raw).hexdigest() != SOURCE_SHA:
        raise ValueError('requires pinned zlib 1.3.2')
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as archive:
        result = {}
        for name in UPSTREAM:
            with archive.extractfile('zlib-1.3.2/' + name) as member:
                result[name] = member.read()
        with archive.extractfile('zlib-1.3.2/zlib.h') as member:
            original_header = member.read()
        with archive.extractfile('zlib-1.3.2/examples/zpipe.c') as member:
            original_cli = member.read()
    result['adler32.c'] = PREFIX + result['adler32.c']
    result.update({name: (RECIPE / name).read_bytes() for name in LOCAL})
    return result, original_header, original_cli


@unittest.skipUnless(ARCHIVE, 'requires pinned zlib archive')
class Decoder(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temporary.cleanup)
        cls.work = Path(cls.temporary.name)
        cls.inputs, cls.header, cls.original_cli = sources()
        for name, data in cls.inputs.items():
            (cls.work / name).write_bytes(data)
        cls.binary = cls.work / 'host-zpipe'
        cls.build_host()

    @classmethod
    def build_host(cls):
        subprocess.run(['cc', '-std=c17', '-Wall', '-Wextra', '-Werror',
                        *[cls.work / name for name in ('zpipe.c', *UPSTREAM[:4])],
                        '-o', cls.binary], check=True, timeout=30)

    def decode(self, data, status=0, args=('-d',)):
        result = subprocess.run([self.binary, *args], input=data, capture_output=True,
                                timeout=5)
        self.assertEqual(result.returncode, status, result.stderr)
        self.assertEqual(bool(result.stderr), bool(status))
        return result.stdout

    def test_source_and_abi_provenance(self):
        notice = self.header[:self.header.index(b'#ifndef ZLIB_H')]
        self.assertEqual(self.inputs['LICENSE'], notice)
        structs = self.header[self.header.index(b'typedef struct z_stream_s'):
                              self.header.index(b'/*\n     The application must update')]
        self.assertIn(structs, self.inputs['zutil.h'])
        self.assertTrue(self.inputs['zpipe.c'].startswith(
            self.original_cli[:self.original_cli.index(b'/* Version history:')]))
        loop = self.original_cli[self.original_cli.index(b'        /* run inflate()'):
                                 self.original_cli.index(b'    /* clean up and return */')]
        changed = loop.replace(b'assert(ret != Z_STREAM_ERROR);',
                               b'if (ret == Z_STREAM_ERROR) {\n'
                               b'                (void)inflateEnd(&strm);\n'
                               b'                return ret;\n            }')
        self.assertIn(changed, self.inputs['zpipe.c'])
        self.assertTrue(all(0 < len(data) <= 65536 for data in self.inputs.values()))
        packed = bundle.zpipe_sources(Path(ARCHIVE))
        self.assertEqual(packed, b''.join(self.inputs[name] for name, _ in bundle.ZPIPE_MEMBERS))
        self.assertEqual(hashlib.sha256(packed).hexdigest(), bundle.ZPIPE_SHA256)

    def test_stored_fixed_and_dynamic_streams(self):
        for size in (0, 1, 1023, 1024, 1025, 4357, 65536):
            data = (bytes(range(256)) * ((size + 255) // 256))[:size]
            for level, strategy in ((0, zlib.Z_DEFAULT_STRATEGY),
                                    (6, zlib.Z_FIXED), (9, zlib.Z_DEFAULT_STRATEGY)):
                with self.subTest(size=size, level=level, strategy=strategy):
                    enc = zlib.compressobj(level=level, strategy=strategy)
                    encoded = enc.compress(data) + enc.flush()
                    self.assertEqual(self.decode(encoded), data)

    def test_malformed_truncated_trailing_and_usage(self):
        encoded = zlib.compress(b'Aether Aether Aether\n')
        for value in (b'', b'not deflate', encoded[:1], encoded[:-1],
                      encoded[:-1] + bytes([encoded[-1] ^ 1]), encoded + b'trailing'):
            with self.subTest(value=value):
                self.decode(value, status=1)
        for args in ((), ('-x',), ('-d', 'name')):
            self.decode(b'', status=2, args=args)

    def test_configured_checksum_preserves_decoder_result(self):
        config = self.work / 'config.h'
        config.write_bytes(b'#define NO_DIVIDE\n')
        try:
            self.build_host()
            data = b'checksum window ' * 2500
            self.assertEqual(self.decode(zlib.compress(data)), data)
        finally:
            config.write_bytes(self.inputs['config.h'])
            self.build_host()

    @unittest.skipUnless(os.environ.get('AETHER_CC_HOST_COMPILER'),
                         'requires separately built native compiler control')
    def test_native_archive_graph_and_selective_rebuild(self):
        cc = str(Path(os.environ['AETHER_CC_HOST_COMPILER']).resolve())
        with tempfile.TemporaryDirectory() as temp:
            work = Path(temp)
            for name, data in self.inputs.items():
                (work / name).write_bytes(data)
            rules = (work / 'Makefile').read_text().replace('/bin/cc', cc)
            (work / 'Build.mk').write_text(rules)
            def build():
                return subprocess.run(['make', '-r', '-f', 'Build.mk', 'zpipe'],
                                      cwd=work, capture_output=True, timeout=30, check=True)
            first = build()
            self.assertEqual(first.stderr, b'')
            commands = [row for row in first.stdout.decode().splitlines() if row.startswith(cc)]
            self.assertEqual(len(commands), 7)
            self.assertTrue(all(len(row.replace(cc, '/bin/cc')) < 159 for row in commands))
            for name in ('zpipe.o', 'inflate.o', 'inftrees.o', 'inffast.o',
                         'adler32.o', 'libinflate.a', 'zpipe'):
                self.assertLessEqual((work / name).stat().st_size, 65536)
            raw = (work / 'zpipe').read_bytes()
            self.assertEqual(raw[:8], b'AETC0003')
            self.assertGreater(len(raw), 16384)
            self.assertEqual(len(raw), 16 + struct.unpack_from('<H', raw, 8)[0])
            skipped = build()
            self.assertNotIn(cc.encode(), skipped.stdout)
            before = {p.name: p.read_bytes() for p in work.glob('*.o')}
            # Give all source/object times distinct integral seconds on old Make.
            for name in self.inputs:
                os.utime(work / name, (1000000000, 1000000000))
            for name in (*before, 'libinflate.a', 'zpipe'):
                os.utime(work / name, (1000000001, 1000000001))
            (work / 'config.h').write_bytes(b'#define NO_DIVIDE\n')
            rebuilt = build()
            selected = [row[len(cc)+1:] for row in rebuilt.stdout.decode().splitlines()
                        if row.startswith(cc)]
            self.assertEqual(selected, ['-c adler32.c zutil.h config.h -o adler32.o',
                                        '-ar inflate.o inftrees.o inffast.o adler32.o -o libinflate.a',
                                        'zpipe.o libinflate.a -o zpipe'])
            for name in before:
                self.assertEqual((work / name).read_bytes() == before[name], name != 'adler32.o')
            self.assertNotEqual((work / 'zpipe').read_bytes(), raw)
            preserved = (work / 'adler32.o').read_bytes()
            (work / 'config.h').unlink()
            refused = subprocess.run([cc, '-c', 'adler32.c', 'zutil.h', 'config.h',
                                      '-o', 'adler32.o'], cwd=work, capture_output=True, timeout=10)
            self.assertEqual((refused.returncode, refused.stdout), (2, b''))
            self.assertEqual((work / 'adler32.o').read_bytes(), preserved)


if __name__ == '__main__':
    unittest.main()
