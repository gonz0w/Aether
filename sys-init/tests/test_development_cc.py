# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic compiler selection, handoff and serial controls."""
import codecs
import importlib
import os
from pathlib import Path
import struct
import sys
from types import SimpleNamespace
import unittest
import zlib
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'sys-init/scripts'), str(ROOT / 'pkg-mgr')]
import development_bundle as bundle

image = importlib.import_module('build-persistent-zsh')
runner = importlib.import_module('run-development')


def frame(tag, notice):
    return bundle.HEADER.pack(tag, 64, notice, 1, 1, 1, 1) + bytes(64 + notice + 4)


class Compiler(unittest.TestCase):
    def test_closed_frame(self):
        # The synthetic frame contains no actual licensed material or executable.
        notice = bytes(26428)
        prefix = frame(b'AEDEV001', 1286) + frame(b'AEDEVWC1', 666)
        make = frame(b'AEDEVMA1', 35151)
        members = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o'}
        elf = b'\x7fELF\x02\x01\x01' + bytes(9) + struct.pack('<HHI', 2, 62, 1) + bytes(40)
        app = elf + bytes(65536)
        sdk = dict(sdk_receipt_sha256='ab' * 32, sdk_stage_sha256='cd' * 32)
        fit = dict(sdk, profile='development-cc', source_sha256=bundle.CC_SOURCE,
                   compiler_sha256=bundle._digest(elf), runner_sha256=bundle._digest(app),
                   tools_sha256='ef' * 32, slot_offset=64, data_delta=65536)

        def record(selected):
            return bundle.cc_frame(elf, notice, app, fit['tools_sha256'], selected, sdk)

        with self.assertRaises(ValueError):
            record(fit)
        with patch.object(bundle, 'CC_LICENSE', bundle._digest(notice)):
            for key in fit:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    record({**fit, key: 65 if key == 'slot_offset' else ''})
            for delta in (0, 32768, 65537, 65536 * 16):
                with self.assertRaises(ValueError):
                    record(dict(fit, data_delta=delta))
            cc = record(fit)
            members['boot-data.bin'] = prefix + cc + make
            self.assertEqual(image.pack_envelope('development-cc', b'e', members, None)[:8], b'AENFS018')
            for role in ('development', 'development-make', 'development-disk'):
                with self.assertRaises(ValueError):
                    image.pack_envelope(role, b'e', members, None)
            for offset in (0, 8, 12, 16, 20, 24, 28, 32, 63, -73, -72, -68, -64):
                bad = bytearray(cc)
                bad[offset] ^= 1
                with self.subTest(offset=offset), self.assertRaises(ValueError):
                    bundle.development_rows(prefix + bad + make, True, cc=True)
            for bad in (frame(b'AEDEVGC1', 18652), cc[:-1], cc + b'x'):
                with self.assertRaises(ValueError):
                    bundle.development_rows(prefix + bad + make, True, cc=True)

    def test_package_transfer(self):
        lines = runner.package_inputs()
        self.assertEqual(lines[0], b"src=''\r")
        body = bytearray()
        for line in lines[1:]:
            self.assertTrue(line.startswith(b"src+=$'") and line.endswith(b"'\r"))
            self.assertTrue(len(line) <= 71 and all(32 <= c < 127 for c in line[:-1]))
            body.extend(codecs.escape_decode(line[7:-2])[0])
        self.assertEqual(body, (ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c').read_bytes())
        with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
            runner.package_inputs()

    def test_stats_transfer_and_file_sizes(self):
        received = {}
        for mode, parts in runner.STATS_PARTS.items():
            lines = runner.example_inputs(mode)
            self.assertLess(sum(map(len, lines + runner.CC_INPUTS[mode])), 1900)
            for line in lines:
                self.assertTrue(line.endswith(b'\r') and len(line) <= 71)
                self.assertTrue(all(32 <= byte < 127 for byte in line[:-1]))
            for name, part in parts:
                self.assertEqual(lines[0], b"src=''\r")
                lines = lines[1:]
                body = bytearray()
                while lines[0].startswith(b"src+=$'"):
                    body.extend(codecs.escape_decode(lines[0][7:-2])[0])
                    lines = lines[1:]
                operator = b' >> ' if name in received else b' > '
                self.assertIn(operator + name.encode() + b';', lines[0])
                received.setdefault(name, bytearray()).extend(body)
                lines = lines[1:]
            self.assertFalse(lines)
        self.assertEqual(set(received), set(runner.STATS))
        for name, body in received.items():
            self.assertEqual(body, (ROOT / 'sys-init/examples/stats' / name).read_bytes())
        with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
            runner.example_inputs('object-main')
        text = (b'\nLINK 0\nSAVE 0\nRUN 0\n1 4 11 9\nOUTPUT 0\nMEASURE 0\n4386\nOBJECT 0\n'
                b'PROGRAM 0\n4200\nBYTES 0\nREFUSED 126\nINVALID 2\nEMPTY 0\n')
        runner.check_cc(text, 'object-link', 7)
        for field in (b'4386', b'4200'):
            for bad in (b'4096', b'16385', b''):
                with self.assertRaises(ValueError):
                    runner.check_cc(text.replace(field, bad), 'object-link', 7)

    def test_library_transfer_and_recipes(self):
        parts = []
        for mode in runner.LIBRARY_STAGES[1:4]:
            lines = runner.example_inputs(mode)
            self.assertLess(sum(map(len, lines + runner.CC_INPUTS[mode])), 1900)
            for line in lines:
                self.assertLessEqual(len(line), 71)
                self.assertTrue(line.endswith(b'\r') and all(32 <= b < 127 for b in line[:-1]))
                if line == b"src=''\r":
                    parts.append(bytearray())
                elif line.startswith(b"src+=$'"):
                    parts[-1].extend(codecs.escape_decode(line[7:-2])[0])
        self.assertEqual(parts[:-2], [(ROOT / 'sys-init/examples/recase' / name).read_bytes()
                                     for name in runner.RECASE])
        self.assertEqual(parts[-2] + parts[-1], (ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c').read_bytes())
        with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
            runner.example_inputs('library-last')

    def test_local_transfers(self):
        parts = []
        for mode in runner.LOCAL_STAGES[1:5]:
            lines = runner.example_inputs(mode)
            self.assertLess(sum(map(len, lines + runner.CC_INPUTS[mode])), 1900)
            for line in lines:
                self.assertLessEqual(len(line), 71)
                self.assertTrue(line.endswith(b'\r') and all(32 <= c < 127 for c in line[:-1]))
                if line == b"src=''\r":
                    parts.append(bytearray())
                elif line.startswith(b"src+=$'"):
                    parts[-1].extend(codecs.escape_decode(line[7:-2])[0])
            with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
                runner.example_inputs(mode)
        self.assertEqual(parts[:-2], [(ROOT / 'sys-init/examples/freq' / name).read_bytes()
                                     for name in runner.FREQ])
        self.assertEqual(parts[-2] + parts[-1], (ROOT / 'pkg-mgr/recipes/bytecount/bytecount.c').read_bytes())

    def test_project_transfer(self):
        contents = []
        for mode in runner.PROJECT_STAGES[1:3]:
            lines = runner.example_inputs(mode)
            self.assertLess(sum(map(len, lines + runner.CC_INPUTS[mode])), 1900)
            for line in lines:
                self.assertLessEqual(len(line), 71)
                self.assertTrue(line.endswith(b'\r') and all(32 <= c < 127 for c in line[:-1]))
                if line == b"src=''\r":
                    contents.append(bytearray())
                elif line.startswith(b"src+=$'"):
                    contents[-1].extend(codecs.escape_decode(line[7:-2])[0])
            with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
                runner.example_inputs(mode)
        self.assertEqual(contents, [(ROOT / 'sys-init/examples/lines' / name).read_bytes()
                                    for name in runner.LINES])

    def test_comm_transfer(self):
        self.check_port_transfer('comm', runner.COMM_PARTS)

    def test_xxd_transfer(self):
        self.check_port_transfer('xxd', runner.XXD_PARTS)

    def check_port_transfer(self, program, stages):
        received = {}
        for mode, parts in stages.items():
            lines = runner.example_inputs(mode)
            self.assertLess(sum(map(len, lines + runner.CC_INPUTS[mode])), 1900)
            for line in lines:
                self.assertTrue(len(line) <= 71 and line.endswith(b'\r'))
                self.assertTrue(all(32 <= c < 127 for c in line[:-1]))
            for name, _ in parts:
                self.assertEqual(lines[0], b"src=''\r")
                lines = lines[1:]
                append = name in received
                data = received.setdefault(name, bytearray())
                while lines[0].startswith(b"src+=$'"):
                    data.extend(codecs.escape_decode(lines[0][7:-2])[0])
                    lines = lines[1:]
                self.assertIn((b' >> ' if append else b' > ') + name.encode() + b';', lines[0])
                lines = lines[1:]
            self.assertFalse(lines)
            with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
                runner.example_inputs(mode)
        self.assertEqual(set(received), {program + '.c', 'Makefile', 'LICENSE'})
        for name, data in received.items():
            self.assertEqual(data, (ROOT / 'pkg-mgr/recipes' / program / name).read_bytes())
        self.assertEqual(bundle._digest(received['LICENSE']), bundle.WC_LICENSE)

    def test_zpipe_transfer(self):
        helper = runner.copy_inputs()
        self.assertLess(sum(map(len, helper + runner.CC_INPUTS['zpipe-seed'])), 1900)
        self.assertLess(sum(map(len, runner.CC_INPUTS['zpipe-source'])), 1900)
        self.assertEqual(len(runner.ZPIPE_COPIES), 13)
        for i, (name, size) in enumerate(bundle.ZPIPE_MEMBERS):
            self.assertEqual(runner.ZPIPE_COPIES[i],
                             f'/bin/run copy {size} < /src/{name} > {name}; print "SRC {i} $?"\r'.encode())
        first, last, short = [codecs.escape_decode(line.split(b"'")[1])[0]
                              for line in runner.CC_INPUTS['zpipe-source'] if line.startswith(b'printf ')]
        self.assertEqual(zlib.decompress(first + last), b'Aether Aether Aether\n')
        with self.assertRaises(zlib.error):
            zlib.decompress(short)

    def test_puff_transfer(self):
        lines = runner.puff_inputs()
        self.assertLess(sum(map(len, lines + runner.CC_INPUTS['puff-prepare'])), 1900)
        received = []
        for line in lines:
            self.assertTrue(line.endswith(b'\r') and len(line) <= 71)
            self.assertTrue(all(32 <= b < 127 for b in line[:-1]))
            if line == b"src=''\r":
                received.append(bytearray())
            elif line.startswith(b"src+=$'"):
                received[-1].extend(codecs.escape_decode(line[7:-2])[0])
        self.assertEqual(received, [(ROOT / path).read_bytes() for path in
                                   ('pkg-mgr/recipes/puff/Makefile', 'sys-init/examples/puff/copy.c')])
        with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
            runner.puff_inputs()
        good, short = [codecs.escape_decode(line.split(b"'")[1])[0]
                       for line in runner.CC_INPUTS['puff-source'] if line.startswith(b'printf ')]
        self.assertEqual(zlib.decompress(good, -15), b'Aether Aether Aether\n')
        self.assertEqual(short, good[:1])
        with self.assertRaises(zlib.error):
            zlib.decompress(short, -15)

    def test_writer_pins_and_selection(self):
        args = SimpleNamespace(with_make=False, with_cc=True, zlib_archive=None)
        with self.assertRaises(ValueError):
            runner.selection(args, 'writer-source')
        args.zlib_archive = Path(__file__)
        self.assertEqual(runner.selection(args, 'writer-source'), 'development-cc')
        for mode in ('manual', 'writer-build', 'writer-cold', 'project-source'):
            with self.assertRaises(ValueError):
                runner.selection(args, mode)
        with self.assertRaisesRegex(ValueError, 'unexpected zlib archive'):
            runner.writer_inputs(args.zlib_archive)

    @unittest.skipUnless(os.environ.get('AETHER_ZLIB_ARCHIVE'), 'requires the pinned zlib archive')
    def test_writer_transfer(self):
        archive = Path(os.environ['AETHER_ZLIB_ARCHIVE'])
        lines = runner.writer_inputs(archive)
        self.assertLess(sum(map(len, lines + runner.CC_INPUTS['writer-source'])), 1900)
        received = []
        for line in lines:
            self.assertTrue(line.endswith(b'\r') and len(line) <= 71)
            self.assertTrue(all(32 <= b < 127 for b in line[:-1]))
            if line == b"src=''\r":
                received.append(bytearray())
            elif line.startswith(b"src+=$'"):
                received[-1].extend(codecs.escape_decode(line[7:-2])[0])
        rules, source = received
        self.assertEqual(rules, (ROOT / 'pkg-mgr/recipes/bin-writer/Makefile').read_bytes())
        self.assertEqual(bundle._digest(source),
                         '3e425db304213f97b268a5372b606224e3ea72f3728d277e640bdc1ec5315cd8')
        with patch.object(Path, 'read_bytes', return_value=b'changed'), self.assertRaises(ValueError):
            runner.writer_inputs(archive)

    def test_selection_and_evidence(self):
        project = (b'/bin/cc -c src/lines.c inc/lines.h -o build/lines.o\n'
                   b'/bin/cc -ar build/lines.o -o build/liblines.a\n'
                   b'/bin/cc build/main.o build/liblines.a -o lines\n')
        rebuild = (b'/bin/cc -c map.c mode.h -o map.o\n/bin/cc -ar map.o -o libcase.a\n'
                   b'/bin/cc main.o libcase.a -o recase\n')
        split = b'L\nant\nbee\nyak\nLEFT 0\nR\ncat\nhen\nRIGHT 0\nC\nbee\nfox\nBOTH 0\n'
        tail = b'00000400: 0000 0000 0043 ff5a 21                   .....C.Z!\n'
        checksum = (b'/bin/cc -c adler32.c zutil.h config.h -o adler32.o\n'
                    b'/bin/cc -ar inflate.o inftrees.o inffast.o adler32.o -o libinflate.a\n'
                    b'/bin/cc zpipe.o libinflate.a -o zpipe\n'
                    b"BUILD 0\nmake: 'zpipe' is up to date.\nSKIP 0\nRUN 0\nAether Aether Aether\nTEXT 0\n")
        checks = [
            ('zpipe-seed', 1, b'\nHELPER 0 597\ninstalled make 4.4.1\nMADD 0\nCOPY 0\n'),
            ('zpipe-source', 13, b'\n' + b''.join(b'SRC %d 0\n' % i for i in range(13)) + b'BAD 0\n'),
            ('zpipe-build', 10, b'\n/bin/cc -c zpipe.c zutil.h -o zpipe.o\n'
             b'/bin/cc -c inflate.c zutil.h inftrees.h inflate.h inffast.h -o inflate.o\n'
             b'/bin/cc -c inftrees.c zutil.h inftrees.h inflate.h inffixed.h -o inftrees.o\n'
             b'/bin/cc -c inffast.c zutil.h inftrees.h inflate.h inffast.h -o inffast.o\n' + checksum),
            ('zpipe-config', 6, b'\nCONFIG 0\n' + checksum + b'installed zpipe local\nADD 0\nREMOVE 0\n'),
            ('zpipe-cold', 2, b'\nGONE 0\nverified zpipe local\nVERIFY 0\nRUN 0\n'
             b'Aether Aether Aether\nTEXT 0\nzpipe: invalid input or I/O failure\nINVALID 1\n'),
            ('xxd-seed', 0, b'\nFILE Makefile 0 69\nFILE LICENSE 0 666\ninstalled make 4.4.1\n'
             b'MADD 0\nPATCH 0\nINPUT 0\nBAD 0\n'),
            ('xxd-first', 0, b'\nFILE xxd.c 0 1390\n'),
            ('xxd-next', 0, b'\nFILE xxd.c 0 1390\n'),
            ('xxd-last', 0, b'\nFILE xxd.c 0 1387\n'),
            ('xxd-build', 5, b'\n/bin/cc xxd.c -o xxd\nBUILD 0\n'
             b"make: 'xxd' is up to date.\nSKIP 0\nHOME 0\n" + tail +
             b'SEEK 0\ninstalled xxd local\nADD 0\nREMOVE 0\n'),
            ('xxd-cold', 7, b'\nGONE 0\nverified xxd local\nVERIFY 0\nDUMP 0\n'
             b'REVERSE 0\nCOPY\nAether\nTEXT 0\nxxd: cannot read h\nDENIED 1\n'
             b'xxd: cannot create q\nNOOUT 1\nABSENT 0\nxxd: cannot create out\nEXISTS 1\n'
             b'xxd: invalid data or I/O failure\nINVALID 1\n' + tail + b'SAVED 0\n'),
            ('comm-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\nDIR 0\n'),
            ('comm-first', 0, b'\nFILE Makefile 0 71\nFILE comm.c 0 1180\n'),
            ('comm-next', 0, b'\nFILE comm.c 0 1280\n'),
            ('comm-last', 0, b'\nFILE comm.c 0 593\nFILE LICENSE 0 666\nLEFT 0\nRIGHT 0\n'),
            ('comm-build', 4, b'\n/bin/cc comm.c -o comm\nBUILD 0\n'
             b"make: 'comm' is up to date.\nSKIP 0\nHOME 0\n" + split +
             b'installed comm local\nADD 0\nREMOVE 0\n'),
            ('comm-cold', 6, b'\nGONE 0\nverified comm local\nVERIFY 0\n'
             b'OLD\nant\nbee\nyak\ncat\nhen\nbee\nfox\nSAVED 0\nRUN 0\nFILTER 0\n'
             b'S\nbee\nfox\nTEXT 0\ncomm: cannot read b\nDENIED 1\ncomm: cannot read lost\n'
             b'MISSING 1\ncomm: cannot create q\nNOOUT 1\ncomm: cannot create x\n'
             b'EXISTS 1\nABSENT 0\n' + split),
            ('puff-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\nDIR 0\n'),
            ('puff-prepare', 1, b'\nRULES 0 176\nHELPER 0 597\nCOPY 0\n'),
            ('puff-source', 3, b'\nCORE 0\nHEADER 0\nCLI 0\nINPUT 0\nSHORT 0\n'),
            ('puff-build', 6, b'\n/bin/cc -c pufftest.c puff.h -o pufftest.o\n'
             b'/bin/cc -c puff.c puff.h -o puff.o\n/bin/cc pufftest.o puff.o -o puff\n'
             b"BUILD 0\nmake: 'puff' is up to date.\nSKIP 0\n"
             b'puff() succeeded uncompressing 21 bytes\nHOME 0\nAether Aether Aether\nTEXT 0\n'
             b'installed puff local\nADD 0\nREMOVE 0\n'),
            ('puff-cold', 5, b'\nGONE 0\nverified puff local\nVERIFY 0\n'
             b'puff() succeeded uncompressing 21 bytes\nRUN 0\nAether Aether Aether\nCOLD 0\n'
             b'could not read data/in, or it was empty\nDENIED 3\n'
             b'could not read data/in, or it was empty\nOTHER 3\n'
             b'could not read data/lost, or it was empty\nMISSING 3\n'
             b'puff() failed with return code 2\nTRUNCATED 2\n'),
            ('writer-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\nDIR 0\n'),
            ('writer-source', 0, b'\nRULES 0 87\nSRC 0 748\nverified make 4.4.1\nMV 0\n'),
            ('writer-build', 4, b'\n/bin/cc src/bin-writer.c -o bin-writer\nBUILD 0\n'
             b"make: 'bin-writer' is up to date.\nSKIP 0\nINPUT 0\nHOME 0\nAether\nTEXT 0\n"
             b'installed bin-writer local\nADD 0\nREMOVE 0\n'),
            ('writer-cold', 3, b'\nGONE 0\nverified bin-writer local\nVERIFY 0\nRUN 0\nAether\nCOPY 0\n'
             b'PAIRS 0\nBINARY 0\nOPEN 0\nNUL 0\nEOF 1\nBYTES 0\nCLOSE 0\nEMPTY 0\nZERO 0\nSIZE 0\n'),
            ('project-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\nDIRS 0\nREADY 0\n'),
            ('project-source', 0, b'\nFILE Makefile 0 278\nFILE inc/lines.h 0 90\nFILE src/main.c 0 576\n'
             b'verified make 4.4.1\nMV 0\n'),
            ('project-data', 0, b'\nFILE src/lines.c 0 616\nsrc/lines.c\nsrc/main.c\nSOURCES 0\n'
             b'DEEP 1\nABSENT 0\nINPUT 0\n'),
            ('project-build', 10, b'\n/bin/cc -c src/main.c inc/lines.h -o build/main.o\n' + project +
             b'BUILD 0\nOBJ 0\n49893\nOBJECT 0\nLIB 0\n49962\nARCHIVE 0\nEXE 0\n49927\nPROGRAM 0\nRUN 0\n'
             b"0 1\n3 2\n4 1\nOUTPUT 0\nmake: 'lines' is up to date.\nSKIP 0\n"),
            ('project-rebuild', 4, b'\nEDIT 0\nSTALE 0\n' + project +
             b'REBUILD 0\ninstalled lines local\nADD 0\nREMOVE 0\n'),
            ('project-cold', 1, b'\nCOLD 0\nverified lines local\nVERIFY 0\nRUN 0\n0 1\n3 2\n4 1\nOUTPUT 0\n'),
            ('local-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\n'),
            ('local-source', 0, b'\nverified make 4.4.1\nMV 0\nFILE Makefile 0 261\nFILE freq.c 0 698\n'
             b'FILE words.h 0 108\n'),
            ('local-words', 0, b'\nFILE words.c 0 965\n'),
            ('local-first', 0, b'\nFIRST 0 1144\n'),
            ('local-last', 0, b'\nLAST 0 1144\n'),
            ('local-build', 8, b'\n/bin/cc -c freq.c words.h -o freq.o\n/bin/cc -c words.c words.h -o words.o\n'
             b'/bin/cc -ar words.o -o libwords.a\n/bin/cc freq.o libwords.a -o freq\n/bin/cc bytecount.c -o bc\n'
             b'BUILD 0\nMEASURE 0\n25673\nBYTES 0\nFREQ 0\n  3 red\n  2 blue\n  1 green\nWORDS 0\n'),
            ('local-install', 0, b'\ninstalled freq local\nADD 0\ninstalled bc local\nSECOND 0\n'
             b'DUP 1\nBAD 1\nBUILTIN 1\nverified freq local\nCHECK 0\nREMOVE 0\nGONE 0\n'),
            ('local-cold', 3, b'\nGONE 0\nmake 4.4.1\nbc local\nfreq local\nLIST 0\nverified freq local\nFV 0\n'
             b'verified bc local\nBV 0\nRUN 0\n  3 red\n  2 blue\nFILTER 0\nBC 0\n17\nCOUNT 0\nUSAGE 64\n'),
            ('local-withdraw', 0, b'\nBUILTIN 1\nLIVE 1\nCUT 0 pending\nmake 4.4.1\nbc local\nfreq pending\nLIST 0\n'),
            ('local-recover', 1, b'\nmake 4.4.1\nfreq pending\nbc local\nLIST 0\nRELINK 0\nBLOCK 1\n'
             b'removed freq local\nRECOVER 0\nAGAIN 1\ninstalled freq local\nREINSTALL 0\nremoved freq local\nREMOVE 0\n'),
            ('local-absent', 3, b'\nmake 4.4.1\nbc local\nLIST 0\nABSENT 1\nDENIED 127\nverified bc local\nBV 0\n'
             b'BC 0\n28\nCOUNT 0\nHOME 0\n  3 red\n  2 blue\nWORDS 0\n'),
            ('library-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\n'),
            ('library-source', 0, b'\nverified make 4.4.1\nMV 0\nFILE Makefile 0 248\nFILE main.c 0 403\n'
             b'FILE map.c 0 210\nFILE mode.h 0 64\n'),
            ('library-first', 0, b'\nFIRST 0 1144\n'),
            ('library-last', 0, b'\nLAST 0 1144\n'),
            ('library-build', 8, b'\n/bin/cc -c main.c -o main.o\n' + rebuild +
             b'/bin/cc bytecount.c -o bc\nBUILD 0\nCASE 0\nAETHER 42\nUPPER 0\nBC 0\n10\nCOUNT 0\n'),
            ('library-rebuild', 8, b"\nmake: 'recase' is up to date.\nSKIP 0\nSTALE 0\n" + rebuild +
             b'REBUILD 0\nPROTECT 2\nINVALID 2\nRUN 0\naether 42\nLOWER 0\n'),
            ('object-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\n'),
            ('object-prepare', 0, b'\nverified make 4.4.1\nMV 0\nFILE Makefile 0 201\nFILE main.c 0 682\n'
             b'FILE stats.h 0 165\nFILE tabs.h 0 64\n'),
            ('object-main', 2, b'\nFILE main.c 0 1201\nMAIN 0\nFIRST 0\n'),
            ('object-build', 2, b'\nFILE scan.c 0 1025\nSCAN 0\nSECOND 0\n'),
            ('object-link', 7, b'\nLINK 0\nSAVE 0\nRUN 0\n1 4 11 9\nOUTPUT 0\nMEASURE 0\n4386\nOBJECT 0\n'
             b'PROGRAM 0\n4200\nBYTES 0\nREFUSED 126\nINVALID 2\nEMPTY 0\n'),
            ('object-rebuild', 8, b"\nCOLD 0\n1 4 11 9\nRESET 0\nmake: 'stats' is up to date.\nSKIP 0\n"
             b'STALE 0\nREBUILD 0\nREPLACE 0\nRELINK 0\nCHANGED 0\n1 4 11 7\nUPDATED 0\n'
             b'SAVED 0\n1 4 11 9\nORIGINAL 0\n'),
            ('link-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\napp: main.c plus.c api.h\n'
             b'\t@/bin/cc main.c plus.c api.h\nbc: bc.c\n\t@/bin/cc bc.c\nRULES 0\n'),
            ('link-build', 3, b'\nverified make 4.4.1\nMV 0\nBUILD 0\nSAVE 0\nRUN 42\n'),
            ('link-rebuild', 8, b"\nSAVED 42\nmake: 'app' is up to date.\nSKIP 0\nSTALE 0\nBUILD 0\n"
             b'CHANGED 43\nMISSING 2\nEMPTY 0\nREFUSED 126\nORIGINAL 42\n'),
            ('link-package', 3, b'\nSOURCE 0 2288\nBC 0\nCOUNT 0\n6\nVALUE 0\n'),
            ('cc-seed', 0, b'\ninstalled make 4.4.1\nMADD 0\napp: main.c\n\t@/bin/cc\nRULES 0\n'
             b'int main(void) { return 6 * 7; }\nSOURCE 0\n'),
            ('cc-build', 3, b'\nverified make 4.4.1\nMV 0\nBUILD 0\nSAVE 0\nRUN 42\n'),
            ('cc-rebuild', 8, b"\nSAVED 42\nmake: 'app' is up to date.\nSKIP 0\nBUILD 0\n"
             b'CHANGED 43\nINVALID 2\nEMPTY 0\nREFUSED 126\nORIGINAL 42\n'),
        ]
        args = SimpleNamespace(with_make=False, with_cc=True)
        for mode, children, text in checks:
            args.zlib_archive = Path('zlib-1.3.2.tar.gz') if mode == 'writer-source' else None
            self.assertTrue(all(c.endswith(b'\r') and len(c) <= 71 for c in runner.CC_INPUTS[mode]))
            self.assertEqual(runner.selection(args, mode), 'development-cc')
            with self.assertRaises(ValueError):
                runner.selection(SimpleNamespace(with_make=True), mode)
            runner.check_cc(text, mode, children)
            with self.assertRaises(ValueError):
                runner.check_cc(text, mode, children + 1)
            failures = {
                'zpipe-source': [(b'SRC 12 0', b'SRC 12 1')],
                'zpipe-build': [(b'inffixed.h', b'inffast.h'), (b'SKIP 0', b'/bin/cc x.c\nSKIP 0')],
                'zpipe-config': [(b'CONFIG 0', b'CONFIG 1'), (b'config.h', b'other.h'),
                                 (b'CONFIG 0', b'CONFIG 0\n/bin/cc -c inflate.c -o inflate.o')],
                'zpipe-cold': [(b'GONE 0', b'GONE 1'), (b'INVALID 1', b'INVALID 0')],
                'xxd-seed': [(b'666', b'665'), (b'PATCH 0', b'PATCH 1')],
                'xxd-last': [(b'FILE xxd.c', b'FILE x.c')],
                'xxd-build': [(b'xxd.c -o xxd', b'a.c -o xxd'), (b'REMOVE 0', b'REMOVE 1'),
                              (b'0043 ff5a', b'0041 425a'), (b'00000400:', b'00000000:')],
                'xxd-cold': [(b'GONE 0', b'GONE 1'), (b'INVALID 1', b'INVALID 0'),
                             (b'Aether', b'ether'), (b'ff5a', b'ff00'), (b'ABSENT 0', b'ABSENT 1'),
                             (b'EXISTS 1', b'EXISTS 0'), (b'DENIED 1', b'DENIED 0')],
                'comm-last': [(b'666', b'665')],
                'comm-build': [(b'comm.c -o comm', b'a.c -o comm'), (b'REMOVE 0', b'REMOVE 1'),
                               (b'bee\nyak', b'yak'), (b'cat\nhen', b'cat\nhen\nextra')],
                'comm-cold': [(b'GONE 0', b'GONE 1'), (b'EXISTS 1', b'EXISTS 0'),
                              (b'SAVED 0', b'SAVED 1'), (b'DENIED 1', b'DENIED 0'),
                              (b'MISSING 1', b'MISSING 0'), (b'NOOUT 1', b'NOOUT 0'),
                              (b'ABSENT 0', b'ABSENT 1'), (b'bee\nfox', b'bee\nhen')],
                'puff-prepare': [(b'597', b'596')],
                'puff-source': [(b'CORE 0', b'CORE 1')],
                'puff-build': [(b'pufftest.o', b'puff.o'), (b'SKIP 0', b'/bin/cc x.c\nSKIP 0'),
                               (b'REMOVE 0', b'REMOVE 1')],
                'puff-cold': [(b'DENIED 3', b'DENIED 0'), (b'OTHER 3', b'OTHER 0'),
                              (b'read data/in', b'read data/bad'), (b'MISSING 3', b'MISSING 0'),
                              (b'TRUNCATED 2', b'TRUNCATED 3'), (b'Aether Aether', b'Aether')],
                'writer-source': [(b'748', b'747')],
                'writer-build': [(b'src/bin-writer.c', b'other.c'), (b'REMOVE 0', b'REMOVE 1')],
                'writer-cold': [(b'NUL 0', b'NUL 1'), (b'EOF 1', b'EOF 0'), (b'BYTES 0', b'BYTES 1'),
                                (b'GONE 0', b'GONE 1'), (b'SIZE 0', b'SIZE 1')],
                'project-data': [(b'DEEP 1', b'DEEP 0')],
                'project-build': [(b'49893', b'32768'), (b'49962', b'65537'), (b'49927', b'0'),
                                  (b'build/main.o', b'main.o')],
                'project-rebuild': [(project, project * 2), (b'REMOVE 0', b'REMOVE 1')],
                'local-build': [(b'25673', b'16384'), (b'25673', b'32769'), (b'-ar', b'-c')],
                'local-install': [(label + b' 1', label + b' 0') for label in (b'DUP', b'BUILTIN', b'BAD')],
                'local-withdraw': [(b'CUT 0 pending', b'CUT 0 removed'), (b'LIVE 1', b'LIVE 0')],
                'local-recover': [(b'freq pending', b'freq local'), (b'BLOCK 1', b'BLOCK 0'),
                                  (b'AGAIN 1', b'AGAIN 0'), (b'RECOVER 0', b'RECOVER 1')],
                'local-absent': [(b'bc local', b'freq local'), (b'DENIED 127', b'DENIED 0'),
                                 (b'28\n', b'29\n'), (b'HOME 0', b'HOME 1')],
                'local-cold': [(b'bc local\nfreq local', b'freq local\nfreq local'), (b'GONE 0', b'GONE 1')],
            }
            for field, bad in failures.get(mode, ()):
                with self.assertRaises(ValueError):
                    runner.check_cc(text.replace(field, bad), mode, children)
            if mode in ('library-build', 'library-rebuild'):
                for bad in (text.replace(rebuild, b''), text + b'/bin/cc main.c -o extra\n'):
                    with self.assertRaises(ValueError):
                        runner.check_cc(bad, mode, children)
            for bad in (text * 2, text[:-2], text + b'clock skew\n'):
                with self.assertRaises(ValueError):
                    runner.check_cc(bad, mode, children)
        for marker in (b'CHANGED 43', b'REFUSED 126', b'INVALID 2', b'EMPTY 0'):
            with self.assertRaises(ValueError):
                runner.check_cc(text.replace(marker, b'wrong'), mode, children)
        for mode in ('first', 'make-install', 'recipe-seed'):
            with self.assertRaises(ValueError):
                runner.selection(args, mode)


if __name__ == '__main__':
    unittest.main()
