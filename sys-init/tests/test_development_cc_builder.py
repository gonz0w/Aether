# SPDX-License-Identifier: BSD-2-Clause
"""Compiler framing controls and runner slot admission, without executing code."""
import hashlib
import importlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
builder = importlib.import_module('build-development-cc')


def image():
    raw = bytearray(24576)
    raw[:8] = b'\x7fELF\x02\x01\x01\0'
    struct.pack_into('<HHI', raw, 16, 2, 62, 1)
    struct.pack_into('<Q', raw, 32, 64)
    struct.pack_into('<HH', raw, 54, 56, 1)
    struct.pack_into('<IIQQQQQQ', raw, 64, 1, 5, 4096, 0x202000, 0x202000, 20480, 20480, 4096)
    return raw


def record(raw):
    if raw[:8] != b'AETC0003' or len(raw) < 25:
        raise ValueError('missing compiler record')
    length, main, expected = struct.unpack_from('<HHI', raw, 8)
    text, data, bss, delta = struct.unpack_from('<HHHH', raw, 16)
    if (length != 8 + text + data or not delta or data + bss > 16384 or main >= text
            or len(raw) != 16 + length or len(raw) > 16384):
        raise ValueError('invalid compiler extent')
    value = 2166136261
    for byte in raw[8:12] + raw[16:]:
        value = ((value ^ byte) * 16777619) & 0xffffffff
    if value != expected:
        raise ValueError('compiler checksum mismatch')
    return main, raw[24:]


class DevelopmentCCBuilder(unittest.TestCase):
    def test_runner_data_requires_non_executable_zero_fill(self):
        raw = image()
        struct.pack_into('<H', raw, 56, 2)
        symbols = ['aether_cc_data B 212000 4000']
        struct.pack_into('<IIQQQQQQ', raw, 120, 1, 6, 0, 0x212000, 0, 0, 16384, 4096)
        self.assertEqual(builder.runner_data(raw, 0x202000, symbols), 65536)
        for offset, value in [(124, 7), (124, 4), (152, 1), (160, 16383)]:
            bad = raw.copy()
            struct.pack_into('<I', bad, offset, value)
            with self.assertRaises(ValueError):
                builder.runner_data(bad, 0x202000, symbols)
        for rows in ([], symbols * 2, ['aether_cc_data B 212001 4000'], ['aether_cc_data B 212000 1000']):
            with self.assertRaises(ValueError):
                builder.runner_data(raw, 0x202000, rows)

    def test_libc_jump_targets_and_order(self):
        names = ('read write close __errno_location strcmp strncmp strlen memcpy memmove '
                 'memset memcmp strchr getenv puts putchar').split()
        raw = image()
        symbols = [f'aether_cc_enter T {0x206000 + len(names) * 8:x}']
        for index, name in enumerate(names):
            target = 0x201000 + 16 * index
            symbols.append(f'{name} T {target:x}')
            struct.pack_into('<Bi', raw, 20480 + 8 * index, 0xe9, target - (0x206005 + 8 * index))
        self.assertEqual(builder.check_exports(raw, 4096, 0x202000, symbols), names)
        for at in (20480, 20481, 20480 + 8 * (len(names) - 1) + 4):
            bad = raw.copy()
            bad[at] ^= 1
            with self.assertRaises(ValueError):
                builder.check_exports(bad, 4096, 0x202000, symbols)
        for missing in (symbols[1:], symbols[:-1]):
            with self.assertRaises(ValueError):
                builder.check_exports(raw, 4096, 0x202000, missing)

    def test_runner_slot_requires_one_complete_zero_rx_extent(self):
        raw = image()
        self.assertEqual(builder.runner_slot(raw, 0x202100, 16384), 4352)
        for address, size in [(0x201fff, 16384), (0x203001, 16384), (0x202100, 4096)]:
            with self.assertRaises(ValueError):
                builder.runner_slot(raw, address, size)
        for mutation in ('rw', 'partial', 'nonzero', 'duplicate'):
            bad = image()
            if mutation == 'rw':
                struct.pack_into('<I', bad, 68, 6)
            elif mutation == 'partial':
                struct.pack_into('<Q', bad, 96, 4096)
            elif mutation == 'nonzero':
                bad[4352 + 16383] = 1
            else:
                struct.pack_into('<H', bad, 56, 2)
                bad[120:176] = bad[64:120]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                builder.runner_slot(bad, 0x202100, 16384)

    def test_runner_slot_rejects_malformed_elf_headers(self):
        for size in (0, 7, 63):
            with self.assertRaises(ValueError):
                builder.runner_slot(bytes(size), 0x202100, 16384)
        for position, value in [(4, 1), (5, 2), (16, 3), (18, 3), (54, 55), (56, 0)]:
            raw = image()
            raw[position] = value
            with self.subTest(position=position), self.assertRaises(ValueError):
                builder.runner_slot(raw, 0x202100, 16384)
        raw = image()
        struct.pack_into('<Q', raw, 32, len(raw) - 16)
        with self.assertRaises(ValueError):
            builder.runner_slot(raw, 0x202100, 16384)

    def test_source_pin_rejects_missing_changed_or_linked_archives_first(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            archive = root / 'source.tar.bz2'
            for data in (None, b'wrong', bytes(builder.ARCHIVE_BYTES)):
                if data is not None:
                    archive.write_bytes(data)
                with self.assertRaisesRegex(ValueError, 'source archive'):
                    builder.inputs(root / 'sdk', archive, root / 'tools.json')
            linked = root / 'link.tar.bz2'
            linked.symlink_to(archive)
            with self.assertRaisesRegex(ValueError, 'source archive'):
                builder.inputs(root / 'sdk', linked, root / 'tools.json')


@unittest.skipUnless(os.environ.get('AETHER_CC_HOST_COMPILER'), 'requires the separately built host compiler control')
class DevelopmentCompiler(unittest.TestCase):
    def compile(self, source, *args, cwd=None):
        binary = Path(os.environ['AETHER_CC_HOST_COMPILER']).absolute()
        return subprocess.run([binary, *args], input=source, cwd=cwd,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False)

    def test_persistent_objects_and_large_writable_program(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for path in (ROOT / 'sys-init/examples/stats').iterdir():
                (root / path.name).write_bytes(path.read_bytes())
            for name, headers in [('main', ['stats.h']), ('scan', ['stats.h', 'tabs.h'])]:
                result = self.compile(b'', '-c', name + '.c', *headers, cwd=root)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout[:8], b'AETO0001')
                (root / (name + '.o')).write_bytes(result.stdout)
            for source in root.glob('*.[ch]'):
                source.unlink()
            linked = self.compile(b'', 'main.o', 'scan.o', cwd=root)
            self.assertEqual(linked.returncode, 0, linked.stderr)
            record(linked.stdout)
            self.assertGreater(len(linked.stdout), 4096)
            _, data, bss, _ = struct.unpack_from('<HHHH', linked.stdout, 16)
            self.assertGreater(data, 0)
            self.assertGreaterEqual(bss, 8192)
            copy = (root / 'scan.o').read_bytes()
            (root / 'again.o').write_bytes(copy)
            for args in [('main.o',), ('scan.o',), ('main.o', 'scan.o', 'again.o'),
                         ('main.o', 'scan.o', 'scan.o'), ('-c', 'main.o'), ('../main.o',)]:
                result = self.compile(b'', *args, cwd=root)
                self.assertEqual((result.returncode, result.stdout), (2, b''), args)
            for bad in [copy[:-1], copy + b'x', copy[:30] + b'\0\0' + copy[32:],
                        linked.stdout, b'x' * 16385]:
                (root / 'scan.o').write_bytes(bad)
                result = self.compile(b'', 'main.o', 'scan.o', cwd=root)
                self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_link_separate_units_with_only_declared_headers(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            args = ('main.c', 'plus.c', 'api.h')
            (root / 'main.c').write_text('#include "api.h"\n#include <string.h>\n'
                                         'static int local(void){return strlen("aether");}\n'
                                         'int main(void){return plus(local());}')
            (root / 'plus.c').write_text('#include "api.h"\nstatic int local(void){return STEP;}\n'
                                         'int plus(int n){return n*7+local();}')
            records = []
            for step in (0, 1):
                (root / 'api.h').write_text(f'#define STEP {step}\nint plus(int);\n')
                result = self.compile(b'', *args, cwd=root)
                self.assertEqual(result.returncode, 0, result.stderr)
                records.append(record(result.stdout))
            self.assertNotEqual(*records)
            (root / 'other.c').write_text('int plus(int n){return 0;}')
            for names in (args[:2], args + ('other.c',), args + ('main.c',),
                          args + ('../other.c',), ('main.c', 'api.h'), ('api.h',)):
                with self.subTest(names=names):
                    result = self.compile(b'', *names, cwd=root)
                    self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_unchanged_package_links_from_named_source(self):
        package = ROOT / 'pkg-mgr/recipes/bytecount'
        result = self.compile(b'', 'bytecount.c', cwd=package)
        self.assertEqual(result.returncode, 0, result.stderr)
        record(result.stdout)
        self.assertEqual(result.stdout, self.compile((package / 'bytecount.c').read_bytes()).stdout)

    def test_real_compiler_emits_source_dependent_text_and_main_offset(self):
        first = self.compile(b'int main(void) { return 42; }')
        second = self.compile(b'int helper(void) { return 1; } int main(void) { return 43; }')
        self.assertEqual((first.returncode, second.returncode), (0, 0))
        first_main, first_code = record(first.stdout)
        second_main, second_code = record(second.stdout)
        self.assertEqual(first_main, 0)
        self.assertGreater(second_main, 0)
        self.assertNotEqual(first_code, second_code)
        self.assertNotEqual(hashlib.sha256(first.stdout).digest(), hashlib.sha256(second.stdout).digest())
        maximum = self.compile(b'int main(void) { return 42; }'.ljust(16384))
        self.assertEqual((maximum.returncode, maximum.stdout), (0, first.stdout))

    def test_rejected_source_never_publishes_a_record(self):
        for source in [b'', b'\0', b'int main(void){return 42;}\0x', b' ' * 16385,
                       b'int main( {', b'int f(void) {return 1;}',
                       b'int main;', b'int main(void);', b'char a[16385]; int main(void){return a[0];}',
                       b'extern int external(void); int main(void){return external();}',
                       b'#include "-"\nint main(void){return 0;}',
                       b'#include "../stdint.h"\nint main(void){return 0;}',
                       b'#include <missing-aether-header.h>\nint main(void){return 0;}']:
            with self.subTest(source=source[:60]):
                result = self.compile(source)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b'')
        result = self.compile(b'int main(void){return 42;}', '-run')
        self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_calendar_preprocessing_has_no_clock_fallback(self):
        for macro in (b'__DATE__', b'__TIME__'):
            result = self.compile(b'int main(void) {return ' + macro + b'[0];}')
            self.assertEqual((result.returncode, result.stdout), (2, b''))
            self.assertIn(b'calendar macros are unsupported', result.stderr)


if __name__ == '__main__':
    unittest.main()
