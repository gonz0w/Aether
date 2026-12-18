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
    raw = bytearray(73728)
    raw[:8] = b'\x7fELF\x02\x01\x01\0'
    struct.pack_into('<HHI', raw, 16, 2, 62, 1)
    struct.pack_into('<Q', raw, 32, 64)
    struct.pack_into('<HH', raw, 54, 56, 1)
    struct.pack_into('<IIQQQQQQ', raw, 64, 1, 5, 4096, 0x202000, 0x202000, 69632, 69632, 4096)
    return raw


def record(raw):
    if raw[:8] != b'AETC0003' or len(raw) < 25:
        raise ValueError('missing compiler record')
    length, main, expected = struct.unpack_from('<HHI', raw, 8)
    text, data, bss, delta = struct.unpack_from('<HHHH', raw, 16)
    if (length != 8 + text + data or not delta or data + bss > 65536 or main >= text
            or len(raw) != 16 + length or len(raw) > 65536):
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
        symbols = ['aether_cc_data B 222000 10000']
        struct.pack_into('<IIQQQQQQ', raw, 120, 1, 6, 0, 0x222000, 0, 0, 65536, 4096)
        self.assertEqual(builder.runner_data(raw, 0x202000, symbols), 131072)
        for offset, value in [(124, 7), (124, 4), (152, 1), (160, 65535)]:
            bad = raw.copy()
            struct.pack_into('<I', bad, offset, value)
            with self.assertRaises(ValueError):
                builder.runner_data(bad, 0x202000, symbols)
        for rows in ([], symbols * 2, ['aether_cc_data B 222001 10000'], ['aether_cc_data B 222000 1000']):
            with self.assertRaises(ValueError):
                builder.runner_data(raw, 0x202000, rows)

    def test_libc_jump_targets_and_order(self):
        names = ('read write close __errno_location strcmp strncmp strlen memcpy memmove '
                 'memset memcmp strchr getenv puts putchar '
                 'malloc free calloc realloc atoi memchr strrchr strstr strcpy strncpy '
                 'isalnum isalpha isblank iscntrl isdigit isgraph islower isprint '
                 'ispunct isspace isupper isxdigit tolower toupper getchar fread fwrite '
                 'ferror feof fflush fgetc fputc fgets fputs '
                 '__aether_stdin __aether_stdout __aether_stderr printf fprintf snprintf sscanf strtol fopen fclose setjmp longjmp getline fseek ftell').split()
        raw = image()
        symbols = [f'aether_cc_enter T {0x212000 + len(names) * 8:x}']
        for index, name in enumerate(names):
            target = 0x201000 + 16 * index
            symbols.append(f'{"__wrap_fopen" if name == "fopen" else name} T {target:x}')
            struct.pack_into('<Bi', raw, 69632 + 8 * index, 0xe9, target - (0x212005 + 8 * index))
        self.assertEqual(builder.check_exports(raw, 4096, 0x202000, symbols), names)
        for at in (69632, 69633, 69632 + 8 * (len(names) - 1) + 4):
            bad = raw.copy()
            bad[at] ^= 1
            with self.assertRaises(ValueError):
                builder.check_exports(bad, 4096, 0x202000, symbols)
        unwrapped = [row.replace('__wrap_fopen T ', 'fopen T ') for row in symbols]
        with self.assertRaisesRegex(ValueError, 'incorrect runner export fopen'):
            builder.check_exports(raw, 4096, 0x202000, unwrapped)
        for missing in (symbols[1:], symbols[:-1]):
            with self.assertRaises(ValueError):
                builder.check_exports(raw, 4096, 0x202000, missing)

    def test_runner_read_option_modes_and_stdio_close_provider(self):
        # Execute hand-written runner glue against explicit provider doubles;
        # never execute compiler-generated application bytes on the host.
        source = r'''#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "development-cc-format.h"
static int fake_layout(const unsigned char *slot, uintptr_t delta,
                  struct aether_cc_layout *out) {
 (void)slot; (void)delta; *out=(struct aether_cc_layout){0}; return 1;
}
static int closed=-1, calls, opened, expected_argc;
static char **expected_argv;
static int provider_close(int fd) { closed=fd; return 0; }
#define aether_cc_layout(slot, delta, out) fake_layout(slot, delta, out)
#define close provider_close
#define main runner_main
#include "development-cc-runner.c"
#undef main
#undef close
const unsigned char aether_cc_slot[AETHER_CC_SLOT_BYTES]={0};
int aether_cc_enter(const unsigned char *code, int argc, char **argv) {
 (void)code; assert(argc==expected_argc && argv==expected_argv);
 assert(!argv[argc]); ++calls; return 7;
}
FILE *__real_fopen(const char *path, const char *mode) {
 assert(!strcmp(path,"input")); assert(!strcmp(mode,"r") || !strcmp(mode,"rb") || !strcmp(mode,"wx") || !strcmp(mode,"wbx"));
 ++opened; errno=ENOENT; return NULL;
}
int main(void) {
 char *plain[]={"/bin/run",NULL};
 char *named[]={"/bin/run","prog","arg",NULL};
 char *grant[]={"/bin/run","--read","input","@prog","a","b","c","d","e",NULL};
 char *missing[]={"/bin/run","--read","input",NULL};
 char *empty[]={"/bin/run","--read","","prog",NULL};
 char *empty_program[]={"/bin/run","--read","input","",NULL};
 char *too_many[]={"/bin/run","--read","input","prog","a","b","c","d","e","f",NULL};
 expected_argc=1; expected_argv=plain; assert(runner_main(1,plain)==7);
 expected_argc=2; expected_argv=named+1; assert(runner_main(3,named)==7);
 expected_argc=6; expected_argv=grant+3; assert(runner_main(9,grant)==7);
 assert(runner_main(3,missing)==126); assert(runner_main(4,empty)==126);
 assert(runner_main(4,empty_program)==126); assert(runner_main(10,too_many)==126);
 char *multi[]={"/bin/run","--read=left,right","--create=a,b,c","@comm","left","right","a","b","c",NULL};
 expected_argc=6; expected_argv=multi+3; assert(runner_main(9,multi)==7);
 char *create[]={"/bin/run","--create=a,b,c","comm","--read=argument",NULL};
 expected_argc=2; expected_argv=create+2; assert(runner_main(4,create)==7);
 char *read[]={"/bin/run","--read=left,right","comm",NULL};
 expected_argc=1; expected_argv=read+2; assert(runner_main(3,read)==7);
 const char *bad[]={"--read=", "--read=left,left", "--read=left,right,third", "--read=../left", "--create=a,a", "--create=a,b,c,d"};
 for(unsigned i=0;i<sizeof bad/sizeof *bad;++i) {
  read[1]=(char *)bad[i]; assert(runner_main(3,read)==126);
 }
 multi[2]="--create=left"; assert(runner_main(9,multi)==126);
 multi[1]="--create=a"; multi[2]="--read=left"; assert(runner_main(9,multi)==126);
 assert(calls==6);
 const char *modes[]={"", "w", "wb", "a", "r+", "rb+", "re", "rt", "w+x", "wxb", "ax", "wx+", NULL};
 for (unsigned i=0;i<sizeof modes/sizeof *modes;++i) {
  errno=0; assert(!__wrap_fopen("input",modes[i]) && errno==EACCES);
 }
 assert(!opened);
 assert(!__wrap_fopen("input","r") && errno==ENOENT);
 assert(!__wrap_fopen("input","rb") && errno==ENOENT);
 assert(!__wrap_fopen("input","wx") && errno==ENOENT);
 assert(!__wrap_fopen("input","wbx") && errno==ENOENT && opened==4);
 FILE *file=tmpfile(); assert(file);
 int fd=fileno(file); assert(!__stdio_close(file) && closed==fd);
 assert(!fclose(file));
 return 0;
}
'''
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'runner.c').write_text(source)
            build = subprocess.run(['cc', '-std=c17', '-Wall', '-Wextra', '-Werror',
                                    '-I', str(builder.SOURCE), str(root / 'runner.c'),
                                    '-o', str(root / 'runner')], capture_output=True, timeout=30)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([root / 'runner'], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_pkg_removal_requires_both_receipts(self):
        startup = (builder.SOURCE / 'development-cc.zshrc').read_text()
        with tempfile.TemporaryDirectory() as root:
            for action in ('remove', 'recover'):
                (Path(root) / action).mkdir()
            script = startup.replace('/dev/pkg/', root + '/') + '\npkg "$@"\n'

            def invoke(*args):
                return subprocess.run(['/bin/zsh', '-f', '-c', script, 'control', *args],
                                      capture_output=True, timeout=10)

            first = Path(root) / 'remove/freq'
            last = Path(root) / 'recover/freq'
            first.write_bytes(b'pending\n')
            self.assertNotEqual(invoke('remove', 'freq').returncode, 0)
            last.write_bytes(b'removed\n')
            for action in ('remove', 'recover'):
                result = invoke(action, 'freq')
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (0, b'removed freq local\n', b''))
                for names in [[], ['freq', 'other'], ['../freq'], [''], ['.hidden']]:
                    self.assertEqual(invoke(action, *names).returncode, 64)
            first.write_bytes(b'other\n')
            self.assertNotEqual(invoke('remove', 'freq').returncode, 0)
            last.write_bytes(b'pending\n')
            self.assertNotEqual(invoke('recover', 'freq').returncode, 0)

    def test_pkg_run_preserves_leading_grants_and_program_arguments(self):
        startup = (builder.SOURCE / 'development-cc.zshrc').read_text().replace('/bin/run', 'capture_run')
        source = startup + '\ncapture_run() { print -rl -- "$@"; }\npkg run "$@"\n'
        cases = [
            (['comm', 'left', '--read=argument'], ['@comm', 'left', '--read=argument']),
            (['--read', 'input', 'puff', 'input'], ['--read', 'input', '@puff', 'input']),
            (['--read=left,right', 'comm'], ['--read=left,right', '@comm']),
            (['--create=a,b,c', 'comm'], ['--create=a,b,c', '@comm']),
            (['--read=left,right', '--create=a,b,c', 'comm', 'left', 'right', 'a', 'b', 'c'],
             ['--read=left,right', '--create=a,b,c', '@comm', 'left', 'right', 'a', 'b', 'c']),
        ]
        for arguments, expected in cases:
            with self.subTest(arguments=arguments):
                result = subprocess.run(['/bin/zsh', '-f', '-c', source, 'control', *arguments],
                                        capture_output=True, timeout=10)
                self.assertEqual((result.returncode, result.stderr), (0, b''))
                self.assertEqual(result.stdout.decode().splitlines(), expected)
        for arguments in [[], ['--read'], ['--read', 'input'], ['--create=a'],
                          ['--read=left,right'], ['comm', *['arg'] * 8]]:
            result = subprocess.run(['/bin/zsh', '-f', '-c', source, 'control', *arguments],
                                    capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 64)

    def test_runner_slot_requires_one_complete_zero_rx_extent(self):
        raw = image()
        self.assertEqual(builder.runner_slot(raw, 0x202100, 65536), 4352)
        for address, size in [(0x201fff, 65536), (0x203001, 65536), (0x202100, 4096)]:
            with self.assertRaises(ValueError):
                builder.runner_slot(raw, address, size)
        for mutation in ('rw', 'partial', 'nonzero', 'duplicate'):
            bad = image()
            if mutation == 'rw':
                struct.pack_into('<I', bad, 68, 6)
            elif mutation == 'partial':
                struct.pack_into('<Q', bad, 96, 4096)
            elif mutation == 'nonzero':
                bad[4352 + 65535] = 1
            else:
                struct.pack_into('<H', bad, 56, 2)
                bad[120:176] = bad[64:120]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                builder.runner_slot(bad, 0x202100, 65536)

    def test_runner_slot_rejects_malformed_elf_headers(self):
        for size in (0, 7, 63):
            with self.assertRaises(ValueError):
                builder.runner_slot(bytes(size), 0x202100, 65536)
        for position, value in [(4, 1), (5, 2), (16, 3), (18, 3), (54, 55), (56, 0)]:
            raw = image()
            raw[position] = value
            with self.subTest(position=position), self.assertRaises(ValueError):
                builder.runner_slot(raw, 0x202100, 65536)
        raw = image()
        struct.pack_into('<Q', raw, 32, len(raw) - 16)
        with self.assertRaises(ValueError):
            builder.runner_slot(raw, 0x202100, 65536)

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
    def test_puff_libc_headers_and_exports(self):
        source = b"""#include <setjmp.h>
#include <stdio.h>
typedef char check_jump_size[sizeof(jmp_buf) == 200 ? 1 : -1];
jmp_buf state;
int main(void) {
 FILE *input = fopen("input", "rb");
 if (setjmp(state)) return input ? fclose(input) : 1;
 longjmp(state, 1);
}"""
        result = self.compile(source)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        record(result.stdout)

    def test_comm_getline_lp64_declaration_and_export(self):
        source = b"""#include <stdio.h>
#include <unistd.h>
typedef char check_ssize[sizeof(getline(NULL, NULL, stdin)) == sizeof(ssize_t) ? 1 : -1];
int main(void) {
 char *line = NULL; size_t length = 0;
 return getline(&line, &length, stdin) < 0;
}"""
        result = self.compile(source)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        record(result.stdout)

    def test_xxd_seek_declarations_and_exports(self):
        source = b"""#include <stdio.h>
typedef char check_long[sizeof(ftell(stdin)) == sizeof(long) ? 1 : -1];
typedef char check_origin[SEEK_SET == 0 && SEEK_CUR == 1 && SEEK_END == 2 ? 1 : -1];
int main(void) {
 FILE *input = fopen("input", "rb");
 if (!input) return 1;
 if (fseek(input, -2L, SEEK_END) || ftell(input) < 0) return 2;
 if (fseek(input, 0L, SEEK_CUR) || fseek(input, 0L, SEEK_SET)) return 3;
 return fclose(input);
}"""
        result = self.compile(source)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        record(result.stdout)
        for symbol in (b'fseek', b'ftell'):
            missing = self.compile(source.replace(symbol, b'unavailable_' + symbol))
            self.assertEqual((missing.returncode, missing.stdout), (2, b''))

    def compile(self, source, *args, cwd=None):
        binary = Path(os.environ['AETHER_CC_HOST_COMPILER']).absolute()
        return subprocess.run([binary, *args], input=source, cwd=cwd,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10, check=False)

    def test_strtol_is_declared_with_long_result_and_linked(self):
        source = b"""#include <stdlib.h>
typedef char check_long[sizeof(strtol("0", NULL, 10)) == sizeof(long) ? 1 : -1];
int main(void) {
 char *end;
 long value = strtol("100000000Z", &end, 16);
 return value != 4294967296L || *end != 'Z';
}"""
        result = self.compile(source)
        self.assertEqual((result.returncode, result.stderr), (0, b''))
        record(result.stdout)
        missing = self.compile(source.replace(b'strtol', b'unknown_strtol'))
        self.assertEqual((missing.returncode, missing.stdout), (2, b''))

    def test_formatted_calls_generate_checked_records(self):
        source = b"""#include <stdio.h>
#include <string.h>
int main(void){
 char out[80], word[9]; int n=0; unsigned hex=0;
 if(sscanf("word -12 ff","%8s %d %x",word,&n,&hex)!=3) return 1;
 if(snprintf(out,sizeof out,"%s %d %04x %.2f",word,n,hex,1.25)!=18) return 2;
 if(strcmp(out,"word -12 00ff 1.25")) return 3;
 if(fprintf(stderr,"%zu %ld %%\\n",sizeof out,12L)<0) return 4;
 return printf("%d %d %d %d %d %d %d %d\\n",1,2,3,4,5,6,7,8)<0;
}"""
        result = self.compile(source)
        self.assertEqual(result.returncode, 0, result.stderr)
        record(result.stdout)
        for function in (b'printf', b'fprintf', b'snprintf', b'sscanf'):
            omitted = self.compile(source.replace(function, b'unavailable_' + function))
            self.assertEqual((omitted.returncode, omitted.stdout), (2, b''))

    def test_large_object_archive_and_program(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'table.c').write_text('unsigned char table[48000]={1}; '
                                        'int value(void){return table[47999]+table[0];}')
            (root / 'main.c').write_text('extern int value(void); int main(void){return value();}')
            for name in ('main', 'table'):
                result = self.compile(b'', '-c', name + '.c', '-o', name + '.o', cwd=root)
                self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
            self.assertGreater((root / 'table.o').stat().st_size, 32768)
            result = self.compile(b'', '-ar', 'table.o', '-o', 'libtable.a', cwd=root)
            self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
            self.assertGreater((root / 'libtable.a').stat().st_size, 32768)
            result = self.compile(b'', 'main.o', 'libtable.a', '-o', 'app', cwd=root)
            self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
            raw = (root / 'app').read_bytes()
            record(raw)
            self.assertTrue(32768 < len(raw) <= 65536)
            result = self.compile(b'char data[65535]; int main(void){return ++data[65534];}')
            self.assertEqual(result.returncode, 0, result.stderr)
            record(result.stdout)
            self.assertEqual(struct.unpack_from('<H', result.stdout, 20)[0], 65535)
            result = self.compile(b'char data[65537]={1}; int main(void){return data[0];}')
            self.assertEqual((result.returncode, result.stdout), (2, b''))

    def test_scoped_project_build(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for directory in ('src', 'include', 'build'):
                (root / directory).mkdir()
            (root / 'src/main.c').write_text('#include "include/api.h"\nint main(void){return value();}')
            (root / 'include/api.h').write_text('int value(void);')
            (root / 'src/value.c').write_text('int value(void){return 7;}')
            for args in [('-c', 'src/main.c', 'include/api.h', '-o', 'build/main.o'),
                         ('-c', 'src/value.c', '-o', 'build/value.o'),
                         ('-ar', 'build/value.o', '-o', 'build/lib.a'),
                         ('build/main.o', 'build/lib.a', '-o', 'build/app')]:
                result = self.compile(b'', *args, cwd=root)
                self.assertEqual((result.returncode, result.stdout), (0, b''), (args, result.stderr))
            self.assertTrue((root / 'build/lib.a').read_bytes().startswith(b'!<arch>\nvalue.o/'))
            record((root / 'build/app').read_bytes())
            for args in [('src/main.c',), ('src//value.c',), ('./src/value.c',),
                         ('src/../src/value.c',), ('src/value.c', '-o', 'build/Makefile'),
                         ('src/value.c', '-o', 'build/../app')]:
                result = self.compile(b'', *args, cwd=root)
                self.assertEqual((result.returncode, result.stdout), (2, b''), args)
            self.assertFalse((root / 'app').exists())
            self.assertFalse((root / 'build/Makefile').exists())

    def test_named_outputs_and_lazy_archive(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)

            def build(*args):
                result = self.compile(b'', *args, cwd=root)
                self.assertEqual(result.returncode, 0, (args, result.stderr))
                self.assertEqual(result.stdout, b'')
                return (root / args[-1]).read_bytes()

            sources = {
                'main': 'extern int first(void); int main(void){return first();}',
                'first': 'extern int second(void); int first(void){return second();}',
                'second': 'int second(void){return 7;}',
                'unused': 'extern int missing(void); int main(void){return missing();}',
            }
            for name, source in sources.items():
                (root / (name + '.c')).write_text(source)
                build('-c', name + '.c', '-o', name + '.o')
            args = ('-ar', 'second.o', 'first.o', 'unused.o')
            archive = build(*args, '-o', 'lib.a')
            self.assertTrue(archive.startswith(b'!<arch>\nsecond.o/'))
            self.assertEqual(self.compile(b'', *args, cwd=root).stdout, archive)
            linked = build('main.o', 'lib.a', '-o', 'app')
            record(linked)
            self.assertEqual(linked, self.compile(b'', 'main.o', 'first.o', 'second.o', cwd=root).stdout)
            for bad in (archive[:-1], archive + b'x', archive[:8], archive.replace(b'first.o/', b'../st.o/'),
                        archive.replace(b'unused.o/', b'second.o/'), archive.replace(b'100644', b'100777'),
                        archive.replace(b'missing', b'invalid')):
                (root / 'lib.a').write_bytes(bad)
                failed = self.compile(b'', 'main.o', 'lib.a', '-o', 'app', cwd=root)
                self.assertEqual((failed.returncode, failed.stdout), (2, b''))
                self.assertEqual((root / 'app').read_bytes(), linked)
            for args in [('-ar', 'main.c'), ('-ar', 'second.o', '-o', 'main.o'),
                         ('-c', 'main.c', '-o', 'app'), ('main.c', '-o', 'Makefile'),
                         ('main.c', '-o', 'main.c'), ('main.o', '-o', '../outside'),
                         ('-o', 'app'), ('main.c', '-o'), ('main.c', '-o', 'app', 'main.o')]:
                failed = self.compile(b'', *args, cwd=root)
                self.assertEqual((failed.returncode, failed.stdout), (2, b''), args)
            self.assertEqual((root / 'main.c').read_text(), sources['main'])

    def test_recase_library_and_package_build(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for file in (ROOT / 'sys-init/examples/recase').iterdir():
                (root / file.name).write_bytes(file.read_bytes())
            (root / 'bytecount.c').write_bytes((ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c').read_bytes())
            for command in ('-c main.c -o main.o', '-c map.c mode.h -o map.o',
                            '-ar map.o -o libcase.a', 'main.o libcase.a -o recase', 'bytecount.c -o bc'):
                result = self.compile(b'', *command.split(), cwd=root)
                self.assertEqual((result.returncode, result.stdout), (0, b''), result.stderr)
            for program in ('recase', 'bc'):
                record((root / program).read_bytes())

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
                        linked.stdout, b'x' * 65537]:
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
        maximum = self.compile(b'int main(void) { return 42; }'.ljust(65536))
        self.assertEqual((maximum.returncode, maximum.stdout), (0, first.stdout))

    def test_rejected_source_never_publishes_a_record(self):
        for source in [b'', b'\0', b'int main(void){return 42;}\0x', b' ' * 65537,
                       b'int main( {', b'int f(void) {return 1;}',
                       b'int main;', b'int main(void);', b'char a[65536]; int main(void){return a[0];}', b'char a[65537]; int main(void){return a[0];}',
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
