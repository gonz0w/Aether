# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for the personal Slate evidence boundary."""
import copy
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import audit_desktop as audit
import desktop_notices as notices


class Audit(unittest.TestCase):
    def setUp(self):
        self.ledger, _ = audit.PKG['load'](audit.FIXTURES / 'personal-slate-audit.json', audit.AUDIT_PIN)
        self.boots = self.ledger['boots']
        self.roles = self.ledger['network']
        self.offline = {str(i): {'owner': 'a', 'mode': '0644'} for i in range(131)}
        self.network = copy.deepcopy(self.offline)
        for name, sha in self.roles.items():
            self.network['usr/libexec/aether/' + name] = dict(owner='aether-private-network',
                input='network/' + name, mode='0755', sha256=sha)

    def test_order_is_a_separate_manager_only_plan(self):
        fixed, _ = audit.PKG['load'](audit.FIXTURES / 'installed-visible-personal-r1-defaults.json',
                                     audit.OFFLINE_SLATE_DEFAULTS[1])
        files = fixed['files'].copy()
        files['installed/fvwm3'] = '141d033e36dce8c7028551136bc42877e175be80fe631f9f745b56bd8739bf01'
        desktop = dict(commit='08e239042b8877de7c508edef0785f48858a0e5c',
                       plan_sha256='9d4cc15282a9a12fa932cd069bd0cf9c023db14f850b68f3e5424c6da92ab60d')
        original = audit.personal_plan()
        plan = audit.startup_plan(audit.OFFLINE_SLATE_ORDER, desktop, files)
        self.assertEqual(plan['argv'], original['argv'])
        self.assertEqual(plan['files']['/usr/local/bin/fvwm3']['sha256'], files['installed/fvwm3'])
        old = dict(commit=original['commit'], plan_sha256=audit.PLAN_SHA)
        for pair in (audit.PLANNED_NETWORK, audit.PLANNED_OFFLINE):
            self.assertEqual(audit.startup_plan(pair, old, fixed['files']), original)
            with self.assertRaises(ValueError):
                audit.startup_plan(pair, desktop, files)
        with self.assertRaises(ValueError):
            audit.startup_plan((audit.OFFLINE_SLATE_ORDER[0], audit.PLANNED_NETWORK[1]), desktop, files)
        for name in ('installed/FvwmCommand', 'installed/aether-display', 'installed/fvwm3', 'extra'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                audit.startup_plan(audit.OFFLINE_SLATE_ORDER, desktop, {**files, name: '0' * 64})
        with self.assertRaises(ValueError):
            audit.startup_plan(audit.OFFLINE_SLATE_ORDER, old, files)

    def test_exact_delta(self):
        audit.delta(self.offline, self.network, self.roles)
        for path, key in [('0', 'mode'), ('1', 'owner'), ('usr/libexec/aether/netdrv', 'sha256')]:
            changed = copy.deepcopy(self.network)
            changed[path][key] = 'wrong'
            with self.assertRaises(ValueError):
                audit.delta(self.offline, changed, self.roles)
        self.network['extra'] = {}
        with self.assertRaises(ValueError):
            audit.delta(self.offline, self.network, self.roles)

    def test_exact_trace_requires_original_workers(self):
        from unittest.mock import patch
        def relink(argv, **kwargs):
            outputs = argv[-1].removeprefix('--emit=link=').split(',llvm-ir=')
            Path(outputs[0]).write_bytes(b'wrong executable')
            Path(outputs[1]).write_text('!DIFile(filename: "/library/core/src/lib.rs")')
        with patch.object(notices.subprocess, 'run', relink), self.assertRaisesRegex(
                ValueError, 'traced link changed netdrv'):
            notices.trace_workers(Path('.'), self.roles)

    def test_malformed_keymap_and_changed_glyphs(self):
        from unittest.mock import patch
        with self.assertRaisesRegex(ValueError, 'keymap'):
            audit.check_assets(b'bad map', b'bad font')
        marker = b'\x0fmkx\x16\x08\xff\x07'
        fake = dict(OUTPUT_PIN=audit.digest(marker), check_xkm=lambda data: None)
        with patch.object(audit.runpy, 'run_path', return_value=fake), self.assertRaisesRegex(
                ValueError, 'glyphs'):
            audit.check_assets(marker, bytes(665))

    def test_reject_output_inside_stage_before_loading_tools(self):
        from argparse import Namespace
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp).resolve()
            args = Namespace(offline=stage, network=stage, output=stage / 'companion')
            with self.assertRaisesRegex(ValueError, 'inside package'):
                audit.audit(args)
            self.assertFalse(args.output.exists())

    def test_no_cross_profile_or_extra_boot_credit(self):
        for change in ('receipt', 'previous', 'serial', 'count', 'export', 'snapshot'):
            records = copy.deepcopy(self.boots)
            entry = records['603']
            if change == 'count':
                entry['boots'] *= 2
            elif change in ('previous', 'serial'):
                entry['boots'][0][change] = ''
            else:
                entry[change] = records['602'][change]
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'historical|chain|export|snapshot'):
                audit.history(records, {}, audit.OFFLINE_SNAPSHOT, self.boots['603']['snapshot'], {}, self.roles)

    def test_local_source_pins(self):
        for path, pin in self.ledger['local_inputs'].items():
            with self.subTest(path=path):
                self.assertEqual(audit.digest(audit.regular(audit.ROOT / path)), pin)

    def test_offline_requires_exact_snapshot_and_two_generations(self):
        for source, field in [('600', 'receipt'), ('602', 'snapshot'), ('603', 'snapshot')]:
            records = copy.deepcopy(self.boots)
            records['iso29'][field] = records[source][field]
            with self.subTest(source=source), self.assertRaisesRegex(ValueError, 'historical|snapshot'):
                audit.history(records, {}, audit.OFFLINE_SNAPSHOT, self.boots['603']['snapshot'], {}, self.roles)
        records = copy.deepcopy(self.boots)
        records['iso29']['boots'].pop()
        with self.assertRaisesRegex(ValueError, 'boot count'):
            audit.history(records, {}, audit.OFFLINE_SNAPSHOT, self.boots['603']['snapshot'], {}, self.roles)

    def test_network_reopen_needs_two_distinct_transcripts_on_the_planned_snapshot(self):
        for change in ('snapshot', 'receipt', 'one boot', 'missing', 'duplicate', 'chain'):
            records = copy.deepcopy(self.boots)
            entry = records['netiso246']
            first, second = entry['boots']
            if change in ('snapshot', 'receipt'):
                entry[change] = records['597'][change]
            elif change == 'one boot':
                entry['boots'].pop()
            elif change == 'missing':
                del second['qemu']
            elif change == 'duplicate':
                second['qemu'] = first['qemu']
            else:
                second['previous'] = entry['install']
            with self.subTest(change=change), self.assertRaisesRegex(
                    ValueError, 'historical|snapshot|transcript|chain'):
                audit.history(records, {}, audit.OFFLINE_SNAPSHOT, self.boots['603']['snapshot'], {}, self.roles)

    def test_ledger_and_startup_pins(self):
        self.assertEqual(len(audit.personal_plan()['files']), 8)
        self.assertEqual(set(self.roles), set(audit.NAMES))
        for key, (pins, n) in audit.HISTORY.items():
            entry = self.boots[key]
            self.assertEqual((entry['manifest'], entry['receipt']), pins)
            self.assertEqual(len(entry['boots']), n)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'record'
            path.write_bytes(audit.encode(self.ledger) + b' ')
            with self.assertRaises(ValueError):
                audit.PKG['load'](path, audit.AUDIT_PIN)

    def test_elf_rejects_dynamic_interpreter_arch_and_truncation(self):
        raw = bytearray(176)
        raw[:6] = b'\x7fELF\x02\x01'
        struct.pack_into('<HH', raw, 16, 2, 62)
        struct.pack_into('<Q', raw, 32, 64)
        struct.pack_into('<HH', raw, 54, 56, 2)
        struct.pack_into('<I', raw, 64, 1)
        audit.static_elf(raw)
        for kind in (2, 3):
            struct.pack_into('<I', raw, 120, kind)
            with self.assertRaises(ValueError):
                audit.static_elf(raw)
        with self.assertRaises(ValueError):
            audit.static_elf(raw[:100])
        raw[18] = 3
        with self.assertRaises(ValueError):
            audit.static_elf(raw)

    def test_source_tree_requires_exact_paths_and_bytes(self):
        import subprocess
        git = ['git', '--no-replace-objects']
        names = subprocess.check_output([*git, 'ls-tree', '-r', '--name-only', 'HEAD:boot'],
                                        cwd=audit.ROOT, text=True).splitlines()
        sources = {name: audit.digest(subprocess.check_output(
            [*git, 'show', 'HEAD:boot/' + name], cwd=audit.ROOT)) for name in names}
        audit.check_source_tree('HEAD:boot', sources)
        with self.assertRaisesRegex(ValueError, 'inventory'):
            audit.check_source_tree('HEAD:boot', dict(sources, extra='unexpected'))
        sources[names[0]] = audit.digest(b'changed')
        with self.assertRaisesRegex(ValueError, 'source drift'):
            audit.check_source_tree('HEAD:boot', sources)
        del sources[names[0]]
        with self.assertRaisesRegex(ValueError, 'inventory'):
            audit.check_source_tree('HEAD:boot', sources)

    def test_offline_baseline_checks_each_artifact_before_source_replay(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            kit = dict(inputs={})
            paths = []
            for stage, role, payload in [('seed', 'package-seed', 'seed'), ('cold', 'visible', 'system')]:
                files = {}
                for name in ('install/aether.iso', 'install/bin/aether', 'native-c.bin', 'code.fd', 'vars-seed.fd'):
                    path = root / stage / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes((stage + name).encode())
                    files[name] = audit.digest(path.read_bytes())
                    paths.append(path)
                kit['inputs'][payload] = files['native-c.bin']
                record = audit.encode(dict(role=role, files=files, sources={'example': 'pin'}))
                path = root / stage / 'candidate.json'
                path.write_bytes(record)
                paths.append(path)
                kit[stage] = audit.digest(record)
            owner = root / 'cold/owner.bin'
            owner.write_bytes(b'owner')
            kit['inputs']['peer'] = audit.digest(owner.read_bytes())
            manifest = root / 'kit.json'
            manifest.write_bytes(audit.encode(kit))
            with patch.object(audit, 'BASELINE_KIT', audit.digest(manifest.read_bytes())), \
                    patch.object(audit, 'check_source_tree') as replay:
                audit.verify_offline_baseline(root)
                replay.assert_called_once_with(audit.BASELINE_COMMIT, {'example': 'pin'})
                replay.reset_mock()
                for path in [*paths, owner, manifest]:
                    original = path.read_bytes()
                    path.write_bytes(b'changed')
                    with self.subTest(path=path), self.assertRaises(ValueError):
                        audit.verify_offline_baseline(root)
                    path.write_bytes(original)
                replay.assert_not_called()

    def test_repack_rejects_changed_contents_and_unstable_container(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            files = {}
            for role in ('seed', 'cold'):
                boot = root / role / 'install/boot'
                boot.mkdir(parents=True)
                for name in audit.BOOT_MODULES:
                    (boot / name).write_bytes(name.encode())
                    files['boot/' + name] = audit.digest(name.encode())
            outputs = []

            def build(command, **kwargs):
                if command == ['xorriso', '-version']:
                    version = json.loads((audit.ROOT / 'boot/dependencies.json').read_bytes())['xorriso']
                    return audit.subprocess.CompletedProcess(command, 0, 'xorriso version   :  ' + version)
                self.assertEqual(kwargs['env']['AETHER_R1_SOURCE_IMAGE'], '1')
                self.assertEqual(kwargs['umask'], 0o077)
                output = command[4]
                self.assertFalse(output.exists())
                outputs.append(output)
                output.write_bytes(b'different' if unstable and len(outputs) == 2 else b'fixed')

            with patch.object(audit, 'verify_offline_baseline') as verify, \
                    patch.object(audit.subprocess, 'run', build), \
                    patch.object(audit, 'image_contents', return_value=files) as contents:
                unstable = False
                self.assertEqual(audit.repack_offline_baseline(root),
                                 dict(seed=audit.digest(b'fixed'), cold=audit.digest(b'fixed')))
                verify.assert_called_once_with(root)
                self.assertEqual(len(set(outputs)), 4)
                self.assertTrue(all(not path.exists() for path in outputs))
                outputs.clear()
                unstable = True
                with self.assertRaisesRegex(ValueError, 'unstable ISO'):
                    audit.repack_offline_baseline(root)
                self.assertTrue(all(not path.exists() for path in outputs))
                contents.side_effect = [files, dict(files, extra='unexpected')]
                with self.assertRaisesRegex(ValueError, 'changed ISO contents'):
                    audit.repack_offline_baseline(root)
                contents.side_effect = None
                (root / 'seed/install/boot/display.bin').write_bytes(b'changed')
                with self.assertRaisesRegex(ValueError, 'changed module'):
                    audit.repack_offline_baseline(root)

    def test_kernel_rebuild_permits_only_repacked_iso_digests(self):
        from unittest.mock import patch
        images = {}
        with tempfile.TemporaryDirectory() as tmp:
            original, rebuilt = (Path(tmp).resolve() / name for name in ('original', 'rebuilt'))
            for root in (original, rebuilt):
                kit = dict(inputs=dict(peer=audit.digest(b'owner')))
                for stage in ('seed', 'cold'):
                    directory = root / stage
                    (directory / 'install/boot').mkdir(parents=True)
                    (directory / 'install/bin').mkdir()
                    for name in audit.BOOT_MODULES:
                        (directory / 'install/boot' / name).write_bytes(name.encode())
                    files = {}
                    for name in ('install/aether.iso', 'install/bin/aether', 'native-c.bin'):
                        data = (stage + name).encode()
                        if name.endswith('.iso') and root == rebuilt:
                            data += b'fixed-date'
                            images[stage] = audit.digest(data)
                        (directory / name).write_bytes(data)
                        files[name] = audit.digest(data)
                    record = (json.dumps(dict(files=files), sort_keys=True, separators=(',', ':')) + '\n').encode()
                    (directory / 'candidate.json').write_bytes(record)
                    kit[stage] = audit.digest(record)
                (root / 'cold/owner.bin').write_bytes(b'owner')
                (root / 'kit.json').write_text(json.dumps(kit, sort_keys=True, separators=(',', ':')) + '\n')
            with patch.object(audit, 'BASELINE_KIT', audit.digest((original / 'kit.json').read_bytes())), \
                    patch.object(audit, 'repack_offline_baseline', return_value=images):
                self.assertEqual(audit.verify_kernel_rebuild(original, rebuilt),
                                 audit.digest((rebuilt / 'kit.json').read_bytes()))
                with self.assertRaisesRegex(ValueError, 'separate'):
                    audit.verify_kernel_rebuild(original, original)
                for path in rebuilt.rglob('*'):
                    if path.is_file():
                        saved = path.read_bytes()
                        path.write_bytes(b'changed')
                        with self.subTest(path=path), self.assertRaisesRegex(ValueError, 'rebuilt'):
                            audit.verify_kernel_rebuild(original, rebuilt)
                        path.write_bytes(saved)

    def test_program_rebuild_binds_both_runs_receipt_and_plan(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            installed = root / 'visible-bundle/installed'
            installed.mkdir(parents=True)
            plan = audit.personal_plan()
            files = {}
            for run in ('a', 'b'):
                (root / run).mkdir()
                (root / run / 'terminal.a').write_bytes(b'archive')
            for path in ('/usr/libexec/aether/aether-display', '/usr/local/bin/aether-terminal'):
                name = Path(path).name
                raw = name.encode()
                for folder in (installed, root / 'a', root / 'b'):
                    (folder / name).write_bytes(raw)
                files['installed/' + name] = plan['files'][path]['sha256'] = audit.digest(raw)
            receipt = audit.encode(dict(files=files, manifest_sha256=audit.ORIGINS))
            (root / 'payloads.json').write_bytes(receipt)
            with (patch.object(audit, 'PAYLOADS', audit.digest(receipt)),
                  patch.object(audit, 'TERMINAL_ARCHIVE', audit.digest(b'archive')),
                  patch.object(audit, 'personal_plan', return_value=plan),
                  patch.object(audit, 'static_elf') as elf,
                  patch.object(audit, 'check_terminal_font') as font):
                audit.verify_program_rebuild(root, root)
                self.assertEqual(elf.call_count, 2)
                font.assert_called_once_with(b'aether-terminal')
                for path in (root / 'a/aether-display', root / 'b/aether-terminal',
                             installed / 'aether-terminal', root / 'b/terminal.a'):
                    original = path.read_bytes()
                    path.write_bytes(b'changed')
                    with self.subTest(path=path), self.assertRaises(ValueError):
                        audit.verify_program_rebuild(root, root)
                    path.write_bytes(original)
                entry = plan['files']['/usr/local/bin/aether-terminal']
                entry['sha256'] = audit.digest(b'changed')
                with self.assertRaises(ValueError):
                    audit.verify_program_rebuild(root, root)
                for folder in (installed, root / 'a', root / 'b'):
                    (folder / 'aether-terminal').write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    audit.verify_program_rebuild(root, root)

    def test_command_report_only_relocates_build_paths(self):
        from unittest.mock import patch

        def fixture(tmp, root):
            go = [tmp + '/go/bin/go', 'tool', 'compile', '-trimpath', tmp + '=>aether']
            zig = ['zig', 'test', '-Mroot=' + root + '/userland/experiments/go-runtime/admission.zig',
                   '-Mnative_elf=' + root + '/kernel/native_elf.zig']
            return dict(checks=[[go.copy(), 0] for _ in range(13)] + [[zig, 0]], loader='passed')

        def read(data):
            return audit.command_report(json.dumps(data, indent=2).encode())

        expected = fixture('$TMP', '$ROOT')
        with patch.object(audit, 'COMMAND_REPORT', audit.digest(audit.encode(expected))):
            for run in ('a', 'b'):
                report = fixture('/tmp/fvwmcommand-' + run, '/source/' + run)
                self.assertEqual(read(report), expected)
            for index, arg, changed in ((0, 2, 'link'), (1, 0, '/other/go/bin/go'),
                                        (2, 4, '/other=>aether'), (-1, 2, '-Mroot=/other'),
                                        (3, 0, '$TMP/go/bin/go'), (4, 4, '$TMP=>aether')):
                altered = copy.deepcopy(report)
                altered['checks'][index][0][arg] = changed
                with self.assertRaises(ValueError):
                    read(altered)
            report['checks'][0][1] = 1
            with self.assertRaises(ValueError):
                read(report)
            report['checks'][0][1] = 0
            report['command_faults'] = True
            with self.assertRaises(ValueError):
                read(report)

    def test_command_rebuild_requires_both_binaries_and_ledger(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            installed = root / 'visible-bundle/installed'
            installed.mkdir(parents=True)
            raw = b'command'
            sha = audit.digest(raw)
            (installed / 'FvwmCommand').write_bytes(raw)
            receipt = audit.encode(dict(files={'installed/FvwmCommand': sha},
                                        manifest_sha256=audit.ORIGINS))
            (root / 'payloads.json').write_bytes(receipt)
            for run in ('a', 'b'):
                (root / run).mkdir()
                (root / run / 'FvwmCommand').write_bytes(raw)
                (root / run / 'FvwmCommand.json').write_bytes(b'report')
            plan = audit.personal_plan()
            plan['files']['/usr/local/bin/FvwmCommand']['sha256'] = sha
            self.ledger['command']['sha256'] = sha
            ledger = audit.encode(self.ledger)
            (root / 'personal-slate-audit.json').write_bytes(ledger)
            report = dict(self.ledger['command'], bytes=len(raw))
            with (patch.object(audit, 'FIXTURES', root),
                  patch.object(audit, 'AUDIT_PIN', audit.digest(ledger)),
                  patch.object(audit, 'PAYLOADS', audit.digest(receipt)),
                  patch.object(audit, 'personal_plan', return_value=plan),
                  patch.object(audit, 'static_elf'),
                  patch.object(audit, 'command_report', return_value=report) as check):
                self.assertEqual(audit.verify_command_rebuild(root, root), sha)
                self.assertEqual(check.call_count, 2)
                for run in ('a', 'b'):
                    path = root / run / 'FvwmCommand'
                    path.write_bytes(b'changed')
                    with self.assertRaises(ValueError):
                        audit.verify_command_rebuild(root, root)
                    path.write_bytes(raw)
                report['module'] = 'changed'
                with self.assertRaises(ValueError):
                    audit.verify_command_rebuild(root, root)

    def test_xvfb_checks_both_output_sets_and_local_maps(self):
        from unittest.mock import patch

        def record(raw):
            return dict(bytes=len(raw), sha256=audit.digest(raw))

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            installed = root / 'visible-bundle/installed'
            installed.mkdir(parents=True)
            files = {'Xvfb.elf': b'server', 'libxvfb-server.a': b'archive'}
            outputs = {k: record(v) for k, v in files.items()}
            (installed / 'Xvfb').write_bytes(files['Xvfb.elf'])
            sha = outputs['Xvfb.elf']['sha256']
            plan = audit.personal_plan()
            plan['files']['/usr/libexec/aether/Xvfb']['sha256'] = sha
            receipt = audit.encode(dict(files={'installed/Xvfb': sha}, manifest_sha256=audit.ORIGINS))
            (root / 'payloads.json').write_bytes(receipt)
            for run in ('a', 'b'):
                server = root / run / 'server'
                server.mkdir(parents=True)
                (server.parent / 'descriptor.a').write_bytes(b'descriptor')
                for name, data in files.items():
                    (server / name).write_bytes(data)
                (server / 'Xvfb.map').write_bytes(run.encode())
                report = dict(display_service=True, five_worker_server=False,
                              launch_abi='aether-installed-af-unix-v1',
                              runtime=dict(profile='desktop-runtime-v1'), compile_failures=[],
                              checks=[dict(status=0) for _ in range(568)],
                              outputs={**outputs, 'Xvfb.map': record(run.encode())})
                (server.parent / 'server.json').write_bytes(audit.encode(report))
            with (patch.object(audit, 'PAYLOADS', audit.digest(receipt)),
                  patch.object(audit, 'personal_plan', return_value=plan),
                  patch.object(audit, 'static_elf'), patch.object(audit, 'check_keymap') as keymap,
                  patch.object(audit, 'XVFB_OUTPUTS', audit.digest(audit.encode(outputs))),
                  patch.object(audit, 'XVFB_DESCRIPTOR', audit.digest(b'descriptor'))):
                self.assertEqual(audit.verify_xvfb_rebuild(root, root)['server'], sha)
                keymap.assert_called_once_with(b'server')
                for name in ('a/server/Xvfb.elf', 'b/descriptor.a', 'b/server/Xvfb.map'):
                    path = root / name
                    saved = path.read_bytes()
                    path.write_bytes(b'drift')
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        audit.verify_xvfb_rebuild(root, root)
                    path.write_bytes(saved)
                for change in (dict(display_service=False), dict(compile_failures=['unit']),
                               dict(checks=[]), dict(checks=[dict(status=1)] * 568)):
                    (root / 'b/server.json').write_bytes(audit.encode({**report, **change}))
                    with self.assertRaises(ValueError):
                        audit.xvfb_outputs(root / 'b')
                (server / 'libxvfb-server.a').write_bytes(b'drift')
                report['outputs']['libxvfb-server.a'] = record(b'drift')
                (root / 'b/server.json').write_bytes(audit.encode(report))
                with self.assertRaisesRegex(ValueError, 'changed Xvfb outputs'):
                    audit.xvfb_outputs(root / 'b')

    def test_owner_rebuild_requires_both_outputs_and_exact_roles(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp).resolve()
            (work / 'cold').mkdir()
            owner = b'graphical supervisor'
            for name in ('cold/owner.bin', 'a.bin', 'b.bin'):
                (work / name).write_bytes(owner)
            pin = audit.digest(owner)
            manifest = audit.encode(dict(inputs=dict(peer=pin)))
            (work / 'kit.json').write_bytes(manifest)
            programs = {key: key.encode() for key in
                        ('manager', 'module', 'xserver', 'goclient', 'display', 'terminal')}
            roles = {k: dict(bytes=len(v), sha256=audit.digest(v)) for k, v in programs.items()}
            report = dict(raw_sha256=pin, installed=roles, entry='joint', native_executed=False,
                          code_bytes=len(owner), code_budget=65536, runtime_bytes=2408,
                          stack=dict(entry_stack_bytes=16120, usable_stack_bytes=65528, status='pass'))

            def save(record):
                for name in ('a.json', 'b.json'):
                    (work / name).write_bytes(audit.encode(record))

            with patch.object(audit, 'BASELINE_KIT', audit.digest(manifest)), \
                    patch.dict(audit.PKG, installed_programs=lambda *args: programs):
                save(report)
                self.assertEqual(audit.verify_owner_rebuild(work, work), pin)
                for name in ('a.bin', 'b.bin', 'cold/owner.bin', 'b.json'):
                    path = work / name
                    original = path.read_bytes()
                    path.write_bytes(b'changed')
                    with self.subTest(name=name), self.assertRaises(ValueError):
                        audit.verify_owner_rebuild(work, work)
                    path.write_bytes(original)
                for key, value in [('installed', dict(roles, manager=roles['module'])),
                                   ('installed', dict(roles, netdrv=roles['display'])),
                                   ('native_executed', True), ('raw_sha256', 'changed'),
                                   ('code_budget', 65537), ('runtime_bytes', 4097),
                                   ('stack', dict(report['stack'], entry_stack_bytes=65529)),
                                   ('stack', dict(report['stack'], status='failed'))]:
                    save({**report, key: value})
                    with self.subTest(field=key), self.assertRaises(ValueError):
                        audit.verify_owner_rebuild(work, work)

    def saved_companion(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        entries = {}
        for i in range(12):
            path = root / f'notice-{i}.txt'
            path.write_bytes(path.name.encode())
            entries[path.name] = audit.digest(path.read_bytes())
        report = audit.encode(dict(scope='personal Slate host audit', companion=entries))
        (root / 'audit.json').write_bytes(report)
        return root, audit.digest(report)

    def test_companion_requires_original_report_and_notice_bytes(self):
        root, pin = self.saved_companion()
        audit.verify_companion(root, pin)
        notice = root / 'notice-0.txt'
        notice.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed companion notice'):
            audit.verify_companion(root, pin)
        path = root / 'audit.json'
        report = json.loads(path.read_bytes())
        report['companion'][notice.name] = audit.digest(notice.read_bytes())
        path.write_bytes(audit.encode(report))
        with self.assertRaisesRegex(ValueError, 'digest mismatch'):
            audit.verify_companion(root, pin)

    def test_companion_requires_exact_inventory(self):
        root, pin = self.saved_companion()
        extra = root / 'extra'
        extra.mkdir()
        with self.assertRaisesRegex(ValueError, 'inventory mismatch'):
            audit.verify_companion(root, pin)
        extra.rmdir()
        (root / 'notice-0.txt').unlink()
        with self.assertRaisesRegex(ValueError, 'inventory mismatch'):
            audit.verify_companion(root, pin)

    def test_companion_rejects_linked_notice_with_matching_bytes(self):
        root, pin = self.saved_companion()
        with tempfile.TemporaryDirectory() as other:
            notice = root / 'notice-0.txt'
            source = notice.rename(Path(other).resolve() / 'original')
            notice.symlink_to(source)
            with self.assertRaisesRegex(ValueError, 'symlink'):
                audit.verify_companion(root, pin)
            notice.unlink()
            notice.hardlink_to(source)
            with self.assertRaisesRegex(ValueError, 'non-private'):
                audit.verify_companion(root, pin)

    def iso_inputs(self, key):
        network = key == 'netiso246'
        row = copy.deepcopy(self.boots[key])
        selection = dict(pins=[row['manifest'], row['receipt']], snapshot=row['snapshot'])
        visible = dict(origins=row['manifest'], receipt=row['receipt'], snapshot=row['snapshot'],
                       desktop_personal=True, desktop_network=network)
        installer, system = audit.ISO_PAIRS[key]
        boot = {'install/aether.iso': system, 'code.fd': 'code', 'vars-seed.fd': 'vars'}
        cold = dict(role='visible', files={**boot, 'native-c.bin': 'system'})
        seed = dict(role='package-seed', files={'install/aether.iso': installer, 'native-c.bin': 'seed'})
        kit = dict(inputs=dict(seed='seed', system='system'))
        if network:
            kit['private_peer'] = boot['private_peer'] = 'peer'
        row['kit'] = audit.digest((json.dumps(kit, sort_keys=True, separators=(',', ':')) + '\n').encode())
        base = 'userland/build/' + ('netiso246/combined-kit' if network else 'iso29/serial-kit')
        receipt = dict(kit=kit, pin=row['kit'], boot=boot, files={
            base + '/seed/install/aether.iso': installer, base + '/cold/install/aether.iso': system})
        state = dict(kit=row['kit'], generation=2, disk=row['export'], boot=boot.copy())
        return dict(key=key, selection=selection, row=row, visible=visible, receipt=receipt,
                    seed=seed, cold=cold, state=state)

    def test_companion_matches_only_its_recorded_iso_profiles(self):
        offline = self.iso_inputs('iso29')
        network = self.iso_inputs('netiso246')
        audit.check_iso_receipt(**offline)
        audit.check_iso_receipt(**network)
        for field in ('selection', 'visible', 'receipt', 'seed', 'cold', 'state'):
            with self.subTest(field=field), self.assertRaises(ValueError):
                audit.check_iso_receipt(**{**offline, field: network[field]})

    def test_iso_receipt_drift(self):
        for path in ('selection/snapshot', 'receipt/kit/inputs/system', 'seed/files/native-c.bin',
                     'cold/files/native-c.bin', 'state/boot/private_peer', 'state/disk', 'state/generation'):
            inputs = self.iso_inputs('netiso246')
            parts = path.split('/')
            obj = inputs
            for part in parts[:-1]:
                obj = obj[part]
            obj[parts[-1]] = 'changed'
            with self.subTest(path=path), self.assertRaises(ValueError):
                audit.check_iso_receipt(**inputs)

    def test_iso_hashes_must_match_published_pair(self):
        guide = (audit.ROOT / 'docs/DESKTOP-AUDIT.md').read_text()
        for key, section in [('iso29', 'offline'), ('netiso246', 'private network')]:
            table = guide.split('### Audited ' + section + ' ISO')[1].split('###')[0]
            for role, label, pin in zip(('seed', 'cold'), ('Installer', 'Cold'), audit.ISO_PAIRS[key]):
                self.assertIn(f'| {label} ISO | `{pin}` |', table)
                inputs = self.iso_inputs(key)
                inputs[role]['files']['install/aether.iso'] = 'changed'
                files = inputs['receipt']['files']
                files[next(name for name in files if '/' + role + '/' in name)] = 'changed'
                with self.assertRaisesRegex(ValueError, 'ISO input'):
                    audit.check_iso_receipt(**inputs)

    def test_boot_readback_requires_independent_image_pin(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp).resolve() / 'candidate.iso'
            image.write_bytes(b'cold')
            with patch.object(notices.subprocess, 'run') as run:
                with self.assertRaisesRegex(ValueError, 'unexpected ISO'):
                    notices.verify_boot_assets(image, audit.digest(b'installer'))
                run.assert_not_called()

    def test_boot_readback_requires_both_notices_and_uefi_files(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            image = root / 'candidate.iso'
            image.write_bytes(b'installer')
            pin = audit.digest(image.read_bytes())
            (root / 'LICENSE').write_bytes(b'Aether')
            (root / 'boot').mkdir()
            (root / 'boot/dependencies.json').write_text('{"xorriso":"test"}')
            lock = root / 'sys-init/scripts/r1-combined-lock.json'
            lock.parent.mkdir(parents=True)
            inputs = {'limine/' + name: audit.digest(name.encode())
                      for name in ('LICENSE', 'limine-uefi-cd.bin', 'BOOTX64.EFI')}
            lock.write_text(json.dumps(dict(inputs=inputs)))
            files = {'/boot/LICENSE-Aether.txt': b'Aether', '/boot/LICENSE-Limine.txt': b'LICENSE',
                     '/boot/limine-uefi-cd.bin': b'limine-uefi-cd.bin', '/EFI/BOOT/BOOTX64.EFI': b'BOOTX64.EFI'}

            def extract(command, **kwargs):
                if command == ['xorriso', '-version']:
                    return notices.subprocess.CompletedProcess(command, 0, 'xorriso version   :  test')
                self.assertEqual(command[:5], ['xorriso', '-osirrox', 'on', '-indev', image])
                self.assertEqual(set(command[6::3]), set(files))
                for option, name, target in zip(command[5::3], command[6::3], command[7::3]):
                    self.assertEqual(option, '-extract_single')
                    if name != missing:
                        target.write_bytes(files[name] if name != changed else b'changed')
                if changed == 'image':
                    image.write_bytes(b'replaced')

            with patch.object(notices, 'ROOT', root), patch.object(notices.subprocess, 'run', extract):
                missing = changed = None
                notices.verify_boot_assets(image, pin)
                missing = '/boot/LICENSE-Limine.txt'
                with self.assertRaises(FileNotFoundError):
                    notices.verify_boot_assets(image, pin)
                missing = None
                for changed in (*files, 'image'):
                    with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, 'changed'):
                        notices.verify_boot_assets(image, pin)

    def test_source_notice_members(self):
        import io
        import tarfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'fixture.tar'

            def pack(names):
                with tarfile.open(path, 'w') as archive:
                    for name in names:
                        info = tarfile.TarInfo('pkg/LICENSE')
                        if name == 'link':
                            info.type = tarfile.SYMTYPE
                            info.linkname = 'other'
                        else:
                            info.size = 1024 * 1024 + 1 if name == 'large' else 4
                        archive.addfile(info, io.BytesIO(b'text' if name == 'file' else bytes(info.size)))
                return audit.digest(path.read_bytes())

            pin = pack(['file'])
            read = audit.notice_members
            self.assertEqual(read(path, pin, {'pkg/LICENSE'}), {'pkg/LICENSE': b'text'})
            with self.assertRaisesRegex(ValueError, 'archive'):
                read(path, '0' * 64, {'pkg/LICENSE'})
            for files in ([], ['file', 'file'], ['link'], ['large']):
                with self.subTest(files=files), self.assertRaisesRegex(ValueError, 'member'):
                    read(path, pack(files), {'pkg/LICENSE'})

    def test_notice_source_and_bundle_must_both_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            path = root / 'COPYING'
            path.write_bytes(b'text')
            expected = {'COPYING': audit.digest(b'text')}
            audit.compare_notices(root, expected, {'COPYING': b'text'})
            for sources in ({}, {'COPYING': b'changed'}, {'COPYING': b'text', 'extra': b'x'}):
                with self.assertRaises(ValueError):
                    audit.compare_notices(root, expected, sources)
            path.write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'bundle'):
                audit.compare_notices(root, expected, {'COPYING': b'text'})

    def test_notice_lock_and_modified_archive(self):
        crates = notices.locked_crates()
        self.assertEqual(len(crates), 8)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp).resolve() / 'changed.crate'
            path.write_bytes(b'changed archive')
            with self.assertRaisesRegex(ValueError, 'changed archive'):
                notices.crate_notice(path, 'managed-0.8.0', crates['managed-0.8.0'])

    def test_unmapped_notice_and_unknown_program(self):
        rows = json.loads((audit.FIXTURES / 'personal-slate-plan.json').read_bytes())['files']
        for role in audit.NAMES:
            rows[role] = dict(mode='0755')
        for row in rows.values():
            row['input'] = 'installed/app'
        rows['license'] = dict(mode='0644', input='notices/aether/LICENSE')
        audit.notice_map(rows)
        rows['gap'] = dict(mode='0644', input='notices/unknown/text')
        with self.assertRaisesRegex(ValueError, 'unmapped'):
            audit.notice_map(rows)
        rows['gap']['mode'] = '0755'
        with self.assertRaisesRegex(ValueError, 'unclassified'):
            audit.notice_map(rows)

    def test_desktop_tools_cannot_borrow_serial_results(self):
        outputs = audit.serial_tools()
        desktop = {key: '0' * 64 for key in outputs}
        for key in ('bytecount', 'runner'):
            desktop[key] = outputs[key]
        self.assertEqual(audit.compare_tools(desktop, outputs), ['bytecount', 'runner'])
        for key in outputs:
            changed = dict(desktop)
            changed[key] = '1' * 64 if key in ('bytecount', 'runner') else outputs[key]
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'tool overlap'):
                audit.compare_tools(changed, outputs)

    def test_reject_wrong_desktop_reference_or_shell(self):
        with self.assertRaisesRegex(ValueError, 'owner reference'):
            audit.check_desktop_reference(bytes(913618))
        with self.assertRaisesRegex(ValueError, 'desktop shell'):
            audit.check_desktop_shell(b'shell')
