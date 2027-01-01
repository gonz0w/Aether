# SPDX-License-Identifier: BSD-2-Clause
"""Focused host envelope/metadata controls for the development image."""
import hashlib
import copy
import importlib.util
import importlib
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import tarfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('development_bundle', ROOT / 'development_bundle.py')
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)


def executable():
    raw = bytearray(64)
    raw[:7] = b'\x7fELF\x02\x01\x01'
    struct.pack_into('<HHI', raw, 16, 2, 62, 1)
    return bytes(raw)


class DevelopmentBundleTests(unittest.TestCase):
    def test_binds_existing_metadata_formats(self):
        raw = bundle.pack(executable(), 'a' * 64)
        header = bundle.HEADER.unpack(raw[:64])
        self.assertEqual(header[0], b'AEDEV001')
        self.assertEqual(raw[32:64], bytes(32))
        self.assertEqual(64 + sum(header[1:]), len(raw))
        at = 64
        members = []
        for length in header[1:]:
            members.append(raw[at:at + length])
            at += length
        binary, license_bytes, descriptor, record, target, modes = members
        self.assertEqual(binary, executable())
        self.assertEqual(hashlib.sha256(license_bytes).hexdigest(), bundle.LICENSE_SHA256)
        fields = dict(line.split('=', 1) for line in descriptor.decode().splitlines())
        for name, member in [('record', record), ('target', target), ('modes', modes), ('dependencies', b'')]:
            self.assertEqual(fields[name + '_sha256'], hashlib.sha256(member).hexdigest())
        self.assertEqual(fields['service_activation'], 'unsupported')
        self.assertIn(b'tools_sha256=' + b'a' * 64 + b'\n', target)
        rows = [line.split(b'\t') for line in record.splitlines()]
        manifest = b''.join(b'\t'.join(row[1:4]) + b'\n' for row in rows if row[0] == b'file')
        build = b''.join(row[1] + b'=' + row[2] + b'\n' for row in rows if row[0] == b'evidence')
        self.assertEqual(rows[2][1], hashlib.sha256(build).hexdigest().encode())
        self.assertIn([b'evidence', b'manifest_hash', b'sha256:' + hashlib.sha256(manifest).hexdigest().encode()], rows)
        with tempfile.TemporaryDirectory(prefix='aether-development-bundle-') as temporary:
            path = Path(temporary) / 'package.tsv'
            path.write_bytes(record)
            subprocess.run(['/usr/bin/awk', '-v', 'mode=record', '-v', 'expected=bytecount',
                            '-f', str(ROOT / 'mk/state-schema.awk'), str(path)], check=True)

    def test_wc_record_is_distinct_and_checks_input(self):
        notice = (ROOT / 'recipes/wc/LICENSE').read_bytes()
        binary = executable() + b'wc'
        members = bundle._wc_members(binary, 'a' * 64, notice)
        self.assertEqual(members[:2], (binary, notice))
        self.assertIn(b'package\twc\t0.8.14\n', members[3])
        self.assertNotIn(b'bytecount', b''.join(members[2:]))
        self.assertIn(b'usr/local/bin/wc\t0755\n', members[3])
        self.assertIn(bundle.WC_SOURCE.encode(), members[4])
        self.assertIn(b'authenticity=not-proven\n', members[2])
        with tempfile.TemporaryDirectory() as temporary:
            record = Path(temporary) / 'wc.tsv'
            record.write_bytes(members[3])
            subprocess.run(['/usr/bin/awk', '-v', 'mode=record', '-v', 'expected=wc',
                            '-f', str(ROOT / 'mk/state-schema.awk'), str(record)], check=True)
        for args in [(binary, 'a' * 64, notice[:-1]), (b'x', 'a' * 64, notice),
                     (binary, 'invalid', notice)]:
            with self.assertRaises(ValueError):
                bundle._wc_members(*args)

    def test_wc_fit_binds_the_exact_candidate(self):
        binary = executable() + b'wc'
        tools = 'b' * 64
        row = dict(effective_table='APPLET(wc)', undefined_symbols=[], syscall_instruction_sites=0,
                   stripped=dict(bytes=len(binary), sha256=hashlib.sha256(binary).hexdigest()))
        recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
        fit = dict(provider_profile='development-wc', source=dict(sha256=bundle.WC_SOURCE, patches=[]),
                   builder_sha256=hashlib.sha256(recipe.read_bytes()).hexdigest(),
                   tools_sha256=tools, candidates={'wc': row})
        members = bundle.wc_fit_members(binary, tools, fit)
        self.assertEqual(members[0], binary)
        first = bundle.pack(executable(), tools)
        pair = bundle.pack_pair(executable(), binary, tools, fit)
        self.assertEqual(pair[:len(first)], first)
        self.assertEqual(pair[len(first):len(first)+8], b'AEDEVWC1')
        self.assertEqual(pair[len(first)+64:], b''.join(members))
        with self.assertRaises(ValueError):
            bundle.pack_pair(binary, binary, tools, fit)
        overhead = len(pair) - len(first) - len(binary)
        # The larger file size adds three digits to the record size field.
        for extra in [0, 1]:
            sized = binary.ljust(100 * 1024 - overhead - 3 + extra, b'x')
            new_row = dict(row, stripped=dict(bytes=len(sized), sha256=hashlib.sha256(sized).hexdigest()))
            changed = dict(fit, candidates={'wc': new_row})
            if extra:
                with self.assertRaises(ValueError):
                    bundle.pack_pair(executable(), sized, tools, changed)
            else:
                self.assertEqual(len(bundle.pack_pair(executable(), sized, tools, changed)),
                                 len(first) + 100 * 1024)
        for field, value in [('provider_profile', 'state-import'), ('source', {}),
                             ('tools_sha256', 'a' * 64), ('builder_sha256', '0' * 64),
                             ('candidates', {'wc': row, 'cat': row}),
                             ('candidates', {'wc': dict(row, effective_table='APPLET(cat)')})]:
            with self.assertRaises(ValueError):
                bundle.wc_fit_members(binary, tools, {**fit, field: value})
        with self.assertRaises(ValueError):
            bundle.wc_fit_members(executable() + b'xx', tools, fit)


    def test_candidate_wc_is_explicit_and_binds_material_identity(self):
        import json
        binary = executable() + b'candidate-wc'
        tools = 'b' * 64
        recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
        source = json.loads((ROOT.parent / 'userland/experiments/toybox-reference/candidate.lock.json').read_text())
        fit = dict(provider_profile='development-wc', source=source,
                   builder_sha256=hashlib.sha256(recipe.read_bytes()).hexdigest(),
                   tools_sha256=tools, candidates={'wc': dict(
                       effective_table='APPLET(wc)', undefined_symbols=[], syscall_instruction_sites=0,
                       stripped=dict(bytes=len(binary), sha256=hashlib.sha256(binary).hexdigest()))})
        members = bundle.wc_fit_members(binary, tools, fit, candidate_wc=True)
        self.assertIn(b'package\twc\t0.8.15\n', members[3])
        for field in [bundle.WC_CANDIDATE_SOURCE.encode(), b'candidate.lock.json',
                      b'toybox_0.8.15+dfsg.orig.tar.xz']:
            self.assertIn(field, members[3])
        pair = bundle.pack_pair(executable(), binary, tools, fit, candidate_wc=True)
        first = bundle.pack(executable(), tools)
        self.assertEqual(pair[:len(first)], first)
        self.assertEqual(pair[len(first) + bundle.HEADER.size:], b''.join(members))
        with self.assertRaises(ValueError):
            bundle.wc_fit_members(binary, tools, fit)
        with self.assertRaises(ValueError):
            bundle.pack_pair(executable(), binary, tools, fit)
        for field, value in [('sha256', bundle.WC_SOURCE), ('patches', ['unreviewed']),
                             ('version', '0.8.14'), ('archive', 'other.tar.xz')]:
            changed = dict(fit, source={**source, field: value})
            with self.assertRaises(ValueError):
                bundle.wc_fit_members(binary, tools, changed, candidate_wc=True)
        legacy = dict(fit, source=dict(sha256=bundle.WC_SOURCE, patches=[]))
        with self.assertRaises(ValueError):
            bundle.wc_fit_members(binary, tools, legacy, candidate_wc=True)

    def pair_fit(self, binary, tools):
        recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
        config = 'c' * 64
        row = dict(effective_table='APPLET(toybox)\nAPPLET(cut)\nAPPLET(grep)',
                   config_sha256=config, active_config=bundle.PAIR_CONFIG,
                   undefined_symbols=[], syscall_instruction_sites=0,
                   stripped=dict(bytes=len(binary), sha256=hashlib.sha256(binary).hexdigest()),
                   geometry=dict(backing_pages=67, segments=4, stack_bytes=65536))
        return dict(provider_profile='development-grep-cut',
                    source=dict(sha256=bundle.WC_SOURCE, patches=[bundle.PAIR_PATCH]),
                    builder_sha256=hashlib.sha256(recipe.read_bytes()).hexdigest(),
                    tools_sha256=tools, candidates={'grep-cut': row},
                    line_read_patch=dict(sha256=bundle.PAIR_PATCH,
                                         tool_sha256=bundle.PAIR_PATCH_TOOL,
                                         before_after=bundle.PAIR_PATCH_SOURCES),
                    miniconfig_sha256=bundle.PAIR_MINICONFIG,
                    selection=dict(active_config=bundle.PAIR_CONFIG,
                                   effective_table=row['effective_table'], config_sha256=config),
                    sdk_receipt_sha256='d' * 64, sdk_stage_sha256='e' * 64,
                    commands=[dict(status='passed')],
                    status='linked; command grants and native checks required')

    def wc_fit(self, binary, tools):
        recipe = ROOT.parent / 'userland/experiments/package-hash-fit/build.py'
        return dict(provider_profile='development-wc',
                    source=dict(sha256=bundle.WC_SOURCE, patches=[]),
                    builder_sha256=hashlib.sha256(recipe.read_bytes()).hexdigest(),
                    tools_sha256=tools, candidates={'wc': dict(
                        effective_table='APPLET(wc)', undefined_symbols=[], syscall_instruction_sites=0,
                        stripped=dict(bytes=len(binary), sha256=hashlib.sha256(binary).hexdigest()))})

    def test_visible_fit_binds_config_and_commands_across_scratch(self):
        base = ROOT.parent / 'userland/build'
        base.mkdir(exist_ok=True)
        results = []
        for day in (' 1', '12'):
            with tempfile.TemporaryDirectory(dir=base) as folder:
                work = Path(folder).resolve()
                config = work / 'grep-cut/toybox-0.8.14/.config'
                config.parent.mkdir(parents=True)
                config.write_bytes(f'# Fri Dec {day} 12:34:56 2026\nCONFIG_CUT=y\n'.encode())
                fit = self.pair_fit(executable(), 'a' * 64)
                for row in (fit['selection'], fit['candidates']['grep-cut']):
                    row['config_sha256'] = hashlib.sha256(config.read_bytes()).hexdigest()
                fit['commands'] = [dict(cwd=str(work), status='passed',
                                        argv=['cc', '-I' + str(work / 'include'), '-O2'])]
                fit['provider_flags'] = [f'-ffile-prefix-map={work}=/build/aether']
                original = copy.deepcopy(fit)
                results.append(bundle.visible_pair_fit(fit, work))
                self.assertEqual(fit, original)
                fit['commands'][0]['argv'][-1] = '-O3'
                self.assertNotEqual(results[-1], bundle.visible_pair_fit(fit, work))
                with self.assertRaises(ValueError):
                    bundle.visible_pair_fit(fit, work.parent)
                config.write_bytes(config.read_bytes() + b'CONFIG_EXTRA=y\n')
                with self.assertRaises(ValueError):
                    bundle.visible_pair_fit(fit, work)
        self.assertEqual(*results)

    def test_rescue_cache_rejects_dispatch_drift_and_binary_substitution(self):
        tools, binary, wc = 'a' * 64, executable() + b'rescue', executable() + b'wc'
        fit = self.pair_fit(binary, tools)
        row = fit['candidates']['grep-cut']
        recipe = ROOT.parent / 'userland/experiments/package-hash-fit'
        digest = lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        fit['source']['patches'] = []
        fit['miniconfig_sha256'] = digest(recipe / 'miniconfig-rescue-tools')
        row['entry_sha256'] = digest(recipe.parent / 'filesystem-service/fd-zsh-helper-entry.c')
        row['allowlist_sha256'] = digest(recipe / 'rescue-names.h')
        row['rescue_tools'] = fit['rescue_tools'] = bundle.RESCUE_NAMES
        table = '\n'.join(f'APPLET({n})' for n in ['toybox', ':', *bundle.RESCUE_NAMES])
        row['effective_table'] = fit['selection']['effective_table'] = table

        def pack(image):
            return bundle.pack_rescue_tools(executable(), wc, tools, self.wc_fit(wc, tools), image, fit)

        with patch.object(bundle, 'RESCUE_ELF', hashlib.sha256(binary).hexdigest()):
            self.assertEqual(bundle.development_rows(pack(binary), False)[2][1], len(binary))
            with self.assertRaises(ValueError):
                pack(binary + b'x')
            for bad in (table + '\nAPPLET(sh)', table.split('\nAPPLET(wc)')[0]):
                row['effective_table'] = bad
                with self.assertRaises(ValueError):
                    pack(binary)

    def test_pair_frame_has_one_elf_and_four_logical_files(self):
        tools = 'a' * 64
        binary = executable() + b'pair'
        fit = self.pair_fit(binary, tools)
        wc = executable() + b'wc'
        wc_fit = self.wc_fit(wc, tools)
        prefix = bundle.pack_pair(executable(), wc, tools, wc_fit)
        raw = bundle.pack_development(executable(), wc, tools, wc_fit, binary, fit)
        self.assertEqual(raw[:len(prefix)], prefix)
        third = raw[len(prefix):]
        header = bundle.HEADER.unpack(third[:64])
        self.assertEqual(header[0], b'AEDEVGC1')
        self.assertEqual(third[32:64], bytes(32))
        self.assertEqual(64 + sum(header[1:]), len(third))
        self.assertLessEqual(len(third), 196 * 1024)
        at = 64
        members = []
        for n in header[1:]:
            self.assertGreater(n, 0)
            members.append(third[at:at+n])
            at += n
        image, notice, descriptor, record, target, modes = members
        self.assertEqual(image, binary)
        self.assertEqual(len(notice), 18652)
        self.assertEqual(hashlib.sha256(notice[:666]).hexdigest(), bundle.WC_LICENSE)
        self.assertEqual(hashlib.sha256(notice[666:]).hexdigest(), bundle.PAIR_GPL)
        rows = [row.split(b'\t') for row in record.splitlines()]
        files = [row for row in rows if row[0] == b'file']
        self.assertEqual([r[3] for r in files], [b'usr/bin/cut', b'usr/bin/grep',
            b'usr/share/licenses/toybox-dev/gpl-2.0.txt', b'usr/share/licenses/toybox-dev/license.txt'])
        self.assertEqual(files[0][1:3], files[1][1:3])
        self.assertEqual([r[4] for r in files], [b'0555', b'0555', b'0600', b'0600'])
        self.assertEqual(modes, b''.join(r[4] + b'\t' + r[3] + b'\n' for r in files))
        manifest = b''.join(b'\t'.join(r[1:4]) + b'\n' for r in files)
        self.assertIn([b'evidence', b'manifest_hash',
                       b'sha256:' + hashlib.sha256(manifest).hexdigest().encode()], rows)
        fields = dict(row.split('=', 1) for row in descriptor.decode().splitlines())
        for name, member in [('record', record), ('target', target), ('modes', modes)]:
            self.assertEqual(fields[name + '_sha256'], hashlib.sha256(member).hexdigest())
        for value in [bundle.PAIR_PATCH, fit['selection']['config_sha256'],
                      fit['sdk_receipt_sha256'], fit['sdk_stage_sha256'], tools]:
            self.assertIn(value.encode(), target)
        self.assertIn(b'argument_grep=GENERATE_STDIO_H_FALSE"]=""\n', target)
        self.assertIn(b'argument_cut=-f3\n', target)
        self.assertIn(b'stdin=checked-home-file\n', target)
        fit_hash = hashlib.sha256(bundle.json.dumps(fit, sort_keys=True,
            separators=(',', ':')).encode('ascii')).hexdigest().encode()
        self.assertIn(b'fit_sha256=' + fit_hash + b'\n', target)
        # At these sizes, decimal size fields have the same width.
        reference = binary.ljust(177152, b'x')
        measured = bundle.pack_development(executable(), wc, tools, wc_fit,
                                          reference, self.pair_fit(reference, tools))
        overhead = len(measured) - len(prefix) - len(reference)
        for extra in (0, 1):
            candidate = binary.ljust(196*1024-overhead+extra, b'x')
            if extra:
                with self.assertRaises(ValueError):
                    bundle.pack_development(executable(), wc, tools, wc_fit,
                                            candidate, self.pair_fit(candidate, tools))
            else:
                packed = bundle.pack_development(executable(), wc, tools, wc_fit,
                                                 candidate, self.pair_fit(candidate, tools))
                self.assertEqual(len(packed)-len(prefix), 196*1024)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'package.tsv'
            path.write_bytes(record)
            subprocess.run(['/usr/bin/awk', '-v', 'mode=record', '-v', 'expected=toybox-dev',
                            '-f', str(ROOT / 'mk/state-schema.awk'), str(path)], check=True)

    def test_pair_rejects_drift_and_wrong_program(self):
        tools = 'a' * 64
        binary = executable() + b'pair'
        good = self.pair_fit(binary, tools)
        changes = [
            ('provider_profile', 'development-wc'), ('source', {}),
            ('source', dict(sha256=bundle.WC_SOURCE, patches=[])),
            ('tools_sha256', 'b' * 64), ('builder_sha256', 'b' * 64),
            ('miniconfig_sha256', 'b' * 64), ('line_read_patch', {}),
            ('commands', []), ('commands', [dict(status='failed')]),
            ('status', 'failed'), ('sdk_stage_sha256', 'wrong'),
        ]
        for field, value in changes:
            with self.subTest(field=field), self.assertRaises(ValueError):
                bundle.pair_fit_members(binary, tools, dict(good, **{field:value}))
        for where, field, value in [
                ('selection', 'effective_table', 'APPLET(grep)'),
                ('selection', 'active_config', []),
                ('selection', 'config_sha256', 'b' * 64),
                ('line_read_patch', 'before_after', {}),
                ('candidates', 'extra', {}),
                ('candidate', 'effective_table', 'APPLET(cut)'),
                ('candidate', 'undefined_symbols', ['missing']),
                ('candidate', 'syscall_instruction_sites', 1)]:
            changed = copy.deepcopy(good)
            (changed['candidates']['grep-cut'] if where=='candidate' else changed[where])[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                bundle.pair_fit_members(binary, tools, changed)
        with self.assertRaises(ValueError):
            bundle.pair_fit_members(binary + b'x', tools, good)
        too_big = binary.ljust(176 * 1024 + 1, b'x')
        with self.assertRaises(ValueError):
            bundle.pair_fit_members(too_big, tools, self.pair_fit(too_big, tools))
        wc = executable() + b'wc'
        with self.assertRaises(ValueError):
            bundle.pack_development(executable(), wc, tools, self.wc_fit(wc, tools),
                                    wc, self.pair_fit(wc, tools))
        for members in [(b'x',)*5, (b'x',)*5+(b'',), (b'x',)*7]:
            with patch.object(bundle, 'pair_fit_members', return_value=members):
                with self.assertRaises(ValueError):
                    bundle.pack_development(executable(), wc, tools, self.wc_fit(wc, tools), binary, good)
        with patch.object(bundle, 'pack_pair', return_value=b'x' * (344*1024)):
            with self.assertRaises(ValueError):
                bundle.pack_development(executable(), wc, tools, self.wc_fit(wc, tools), binary, good)
        original = Path.read_bytes
        def altered(path):
            data = original(path)
            return data[:-1] if path.name == 'gpl-2.0.txt' else data
        with patch.object(Path, 'read_bytes', altered):
            with self.assertRaisesRegex(ValueError, 'notices'):
                bundle.pair_fit_members(binary, tools, good)
        with patch.object(bundle, 'pair_fit_members', return_value=(b'x' * (196*1024),) * 6):
            with self.assertRaises(ValueError):
                bundle.pack_development(executable(), wc, tools, self.wc_fit(wc, tools), binary, good)

    def test_rejects_wrong_identity_and_size(self):
        for tools in ['', 'A' * 64, 'a' * 63, 'x' * 64, None]:
            with self.assertRaises(ValueError):
                bundle.pack(executable(), tools)
        for binary in [b'', bytes(64), executable()[:63], executable() + bytes(49152)]:
            with self.assertRaises(ValueError):
                bundle.pack(binary, 'a' * 64)
        changed = bytearray(executable())
        struct.pack_into('<H', changed, 18, 183)
        with self.assertRaises(ValueError):
            bundle.pack(bytes(changed), 'a' * 64)
        with self.assertRaises(ValueError):
            bundle.pack(executable() + bytes(46000), 'a' * 64)

    def test_make_is_opt_in_and_binds_fit(self):
        first = executable()
        wc, pair, make = first + b'wc', first + b'pair', first + b'make'
        tools = 'a' * 64
        prefix = bundle.pack_development(first, wc, tools, self.wc_fit(wc, tools),
                                         pair, self.pair_fit(pair, tools))
        sdk = dict(sdk_receipt_sha256='b' * 64, sdk_stage_sha256='c' * 64)
        recipe = ROOT.parent / 'sys-init/scripts/build-development-make.py'
        notice = bytes(35151)
        fit = dict(sdk, profile='development-make', version='4.4.1', source_sha256=bundle.MAKE_SOURCE,
                   license_sha256=bundle._digest(notice), tools_sha256=tools, patches=[],
                   recipe_sha256=bundle._digest(recipe.read_bytes()), elf_sha256=bundle._digest(make),
                   elf_bytes=len(make))
        with patch.object(bundle, 'MAKE_LICENSE', fit['license_sha256']):
            raw = bundle.pack_make(prefix, make, notice, tools, fit, sdk)
            self.assertTrue(raw.startswith(prefix + b'AEDEVMA1'))
            self.assertIn(b'package\tmake\t4.4.1\n', raw)
            self.assertIn(b'0644\tusr/local/share/licenses/make/LICENSE\n', raw)
            self.assertEqual(len(bundle.development_rows(raw, True)), 4)
            self.assertEqual(len(bundle.development_rows(prefix, False)), 3)
            for delta in (dict(patches=['x']), dict(source_sha256=''), dict(elf_bytes=0),
                          dict(recipe_sha256=''), dict(sdk_stage_sha256='d' * 64)):
                with self.assertRaises(ValueError):
                    bundle.pack_make(prefix, make, notice, tools, dict(fit, **delta), sdk)
            for elf, data in ((make + b'X', notice), (make, notice[:-1]), (make, b'x' + notice[1:])):
                with self.assertRaises(ValueError):
                    bundle.pack_make(prefix, elf, data, tools, fit, sdk)
            for candidate, enabled in [(prefix, True), (raw, False), (raw[:-1], True),
                                       (raw + b'x', True), (raw[:32] + b'!' + raw[33:], True),
                                       (raw.replace(b'AEDEVMA1', b'AEDEVGC1'), True)]:
                with self.assertRaises(ValueError):
                    bundle.development_rows(candidate, enabled)


class PuffSourceTests(unittest.TestCase):
    def sources(self):
        return b''.join(bytes([i + 1]) * n for i, (_, n) in enumerate(bundle.PUFF_MEMBERS))

    def archive(self, *, changed=None, duplicate=False, link=False, missing=False, short=False):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode='w:gz') as archive:
            for i, (name, size) in enumerate(bundle.PUFF_MEMBERS):
                if missing and i == 0:
                    continue
                if short and i == 0:
                    size -= 1
                member = tarfile.TarInfo('zlib-1.3.2/contrib/puff/' + name)
                member.size = size
                if link and i == 0:
                    member.type = tarfile.SYMTYPE
                    member.linkname = 'elsewhere'
                data = bytes([i + 1]) * size
                if changed == i:
                    data = b'x' + data[1:]
                archive.addfile(member, io.BytesIO(data))
                if duplicate and i == 0:
                    archive.addfile(member, io.BytesIO(data))
        return out.getvalue()

    def compiler_reference(self, saturated=False):
        rows = []
        for tag, notice in [(b'AEDEV001', 1286), (b'AEDEVWC1', 666),
                            (b'AEDEVCC4', 26428), (b'AEDEVMA1', 35151)]:
            members = [executable(), bytes(notice), b'x', b'x', b'x', b'x']
            if tag == b'AEDEVCC4':
                members[2:] = [bytes(65536 + 64), struct.pack('<II', 64, 65536),
                               bytes.fromhex(bundle.CC_SOURCE), bytes(32)]
            if saturated:
                capacity = [48, 100, 460, 352][len(rows)] * 1024
                if tag == b'AEDEVCC4':
                    members[2] = bytes(131072)
                    members[0] = executable().ljust(capacity - 64 - sum(map(len, members[1:])), b'x')
                else:
                    members[-1] += bytes(capacity - 64 - sum(map(len, members)))
            rows.append(bundle.HEADER.pack(tag, *map(len, members)) + b''.join(members))
        return b''.join(rows)

    def test_exact_archive_members_and_source_identity(self):
        archive = self.archive()
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / 'zlib-1.3.2.tar.gz'
            path.write_bytes(archive)
            with patch.object(bundle, 'PUFF_ARCHIVE_SHA256', bundle._digest(archive)), \
                    patch.object(bundle, 'PUFF_ARCHIVE_BYTES', len(archive)), \
                    patch.object(bundle, 'PUFF_SHA256', bundle._digest(self.sources())):
                self.assertEqual(bundle.puff_sources(path), self.sources())
                path.write_bytes(archive + b'x')
                with self.assertRaisesRegex(ValueError, 'archive'):
                    bundle.puff_sources(path)
            for options in [dict(changed=0), dict(duplicate=True), dict(link=True),
                            dict(missing=True), dict(short=True)]:
                changed = self.archive(**options)
                path.write_bytes(changed)
                with patch.object(bundle, 'PUFF_ARCHIVE_SHA256', bundle._digest(changed)), \
                        patch.object(bundle, 'PUFF_ARCHIVE_BYTES', len(changed)), \
                        patch.object(bundle, 'PUFF_SHA256', bundle._digest(self.sources())):
                    with self.subTest(options=options), self.assertRaises(ValueError):
                        bundle.puff_sources(path)

    def test_opt_in_flags_reject_excluded_profiles_before_building(self):
        script = ROOT.parent / 'sys-init/scripts/build-development.py'
        for flag in ([], ['--with-make'], ['--with-package-disk'],
                     ['--with-make-choices', 'missing', '--make-choices-sha256', '0' * 64]):
            result = subprocess.run([sys.executable, '-B', str(script), 'unused',
                                     '--tools-lock', 'missing', '--sources', 'missing',
                                     '--base', 'missing', '--with-puff', *flag],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn('--with-puff requires --with-cc', result.stderr)

    def test_decoder_source_selection(self):
        source = bytes(bundle.ZPIPE_BYTES)
        prefix = self.compiler_reference()
        with patch.object(bundle, 'CC_LICENSE', bundle._digest(bytes(26428))), \
                patch.object(bundle, 'ZPIPE_SHA256', bundle._digest(source)), \
                patch.object(bundle, 'zpipe_sources', return_value=source):
            rows = bundle.development_rows(prefix, True, cc=True)
            raw = bundle.pack_zpipe(prefix, Path('unused'))
            self.assertEqual(raw, prefix + source)
            self.assertEqual(bundle.development_rows(raw, True, cc=True), rows)
            for bad in (raw[:-1], raw + b'x', raw[:-1] + b'x', raw + self.sources()):
                with self.assertRaises(ValueError):
                    bundle.development_rows(bad, True, cc=True)
            with self.assertRaises(ValueError):
                bundle.pack_zpipe(raw, Path('unused'))
            with self.assertRaises(ValueError):
                bundle.development_rows(raw, True)
            with self.assertRaisesRegex(ValueError, 'overflow'):
                bundle.pack_zpipe(self.compiler_reference(saturated=True), Path('unused'))

    def test_decoder_is_compiler_only_and_excludes_puff(self):
        script = ROOT.parent / 'sys-init/scripts/build-development.py'
        for flags in ([], ['--with-make'], ['--with-cc', '--with-puff']):
            result = subprocess.run([sys.executable, '-B', str(script), 'unused',
                                     '--tools-lock', 'missing', '--sources', 'missing',
                                     '--base', 'missing', '--with-zpipe', *flags],
                                    capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 2)
            self.assertIn('--with-zpipe', result.stderr)

    def test_outer_image_admits_validated_suffix_only_on_compiler(self):
        sys.path.insert(0, str(ROOT.parent / 'sys-init/scripts'))
        image = importlib.import_module('build-persistent-zsh')
        prefix = self.compiler_reference()
        sources = self.sources()
        members = {'zsh.elf': b'z', 'helper.elf': b'z', 'owner.bin': b'o',
                   'boot-data.bin': prefix + sources}
        with patch.object(bundle, 'CC_LICENSE', bundle._digest(bytes(26428))), \
                patch.object(bundle, 'PUFF_SHA256', bundle._digest(sources)), \
                patch.dict(sys.modules, development_bundle=bundle):
            self.assertEqual(image.pack_envelope('development-cc', b'e', members, None)[:8], b'AENFS018')
            for role in ('development', 'development-make', 'development-disk'):
                with self.assertRaises(ValueError):
                    image.pack_envelope(role, b'e', members, None)
            members['boot-data.bin'] = prefix + sources[:-1] + b'x'
            with self.assertRaises(ValueError):
                image.pack_envelope('development-cc', b'e', members, None)

    def test_tail_is_fixed_compiler_only_and_preserves_rows(self):
        prefix = self.compiler_reference()
        sources = self.sources()
        with patch.object(bundle, 'CC_LICENSE', bundle._digest(bytes(26428))), \
                patch.object(bundle, 'PUFF_SHA256', bundle._digest(sources)), \
                patch.object(bundle, 'puff_sources', return_value=sources):
            rows = bundle.development_rows(prefix, True, cc=True)
            raw = bundle.pack_puff(prefix, Path('unused'))
            self.assertEqual(raw, prefix + sources)
            self.assertEqual(bundle.development_rows(raw, True, cc=True), rows)
            for candidate in [raw[:-1], raw + b'x', prefix + b'x' + sources[1:],
                              prefix + sources[::-1]]:
                with self.assertRaises(ValueError):
                    bundle.development_rows(candidate, True, cc=True)
            for make, cc in [(False, False), (True, False), (False, True)]:
                with self.assertRaises(ValueError):
                    bundle.development_rows(raw, make, cc=cc)
            with self.assertRaises(ValueError):
                bundle.pack_puff(raw, Path('unused'))
            saturated = self.compiler_reference(saturated=True)
            self.assertEqual(len(saturated), 960 * 1024)
            bundle.development_rows(saturated, True, cc=True)
            with self.assertRaisesRegex(ValueError, 'overflow'):
                bundle.pack_puff(saturated, Path('unused'))


if __name__ == '__main__':
    unittest.main()
