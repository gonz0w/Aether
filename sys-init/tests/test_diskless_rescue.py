# SPDX-License-Identifier: BSD-2-Clause
"""Disk-free rescue host selection, serial proof and private-session controls."""
from contextlib import ExitStack
import hashlib
import importlib
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
development = importlib.import_module('run-development')


def host(inputs=None):
    inputs = development.DISKLESS_INPUTS if inputs is None else inputs
    return dict(status='complete', terminal='halt', stdout_eof=True, stderr_eof=True,
                host_stop_confirmed=True, group_absent=True, capture_complete=True,
                input_bytes=sum(map(len, inputs)), input_stages=[
                    dict(input_bytes=len(command), accepted_bytes=len(command)) for command in inputs])


def uart():
    raw = (b'AETHER DISKLESS RESCUE v=1\n'
           b'NATIVE MEMORY admitted slot=1 generation=1 used=100 remaining=540\n')
    for command, expected in development.DISKLESS_STEPS:
        raw += development.RESCUE_PROMPT + command[:-1] + b'\n' + expected + b'\n'
    raw += development.RESCUE_PROMPT + b'exit 0\n'
    raw += b'NATIVE terminal slot=1 generation=1 kind=1 detail=0\n'
    for phase in range(1, 8):
        raw += (f'NATIVE CLEANUP v=1 slot=1 generation=1 phase={phase} '
                f'selected={1 if phase == 1 else 10} pages=640 reclaimed={int(phase == 7)}\n').encode()
    return (raw + b'AETHER DEVELOPMENT OWNER v=1 requests=0 descendants=0 root_status=0 '
            b'pipe_cleanup=0 mode_cleanup=0\n'
            b'NATIVE init halted ticks=30 idle=2 reclaimed=1\nAETHER NATIVE BLOCK PASS\n')


def tools_uart(steps=development.TOOLS_STEPS, paths=False, pages=development.PATH_PAGES):
    def retirement(slot, generation, status, count):
        raw = f'NATIVE terminal slot={slot} generation={generation} kind=1 detail={status}\n'.encode()
        for phase in range(1, 8):
            raw += (f'NATIVE CLEANUP v=1 slot={slot} generation={generation} phase={phase} '
                    f'selected={slot if phase == 1 else 10} pages=640 '
                    f'reclaimed={count if phase == 7 else count-1}\n').encode()
        return raw
    raw = (b'AETHER DISKLESS RESCUE v=1\nAETHER RESCUE TOOLS v=1\n'
           b'NATIVE MEMORY admitted slot=1 generation=1 used=100 remaining=540\n')
    if paths:
        raw = (b'NATIVE MEMORY admitted slot=0 generation=1 used=1338 remaining=6854\n'
               b'AETHER STORAGE RESCUE v=1\nAETHER RESCUE SET v=1\nAETHER PATH RESCUE v=1\n'
               b'NATIVE MEMORY admitted slot=1 generation=1 used=323 remaining=317\n')
    index = 0
    for command, expected, status in steps:
        raw += development.RESCUE_PROMPT + command[:-1] + b'\n'
        if status is None:
            raw += expected + b'\n'
            continue
        index += 1
        if status != 126:
            used = pages[command[5:].split()[0]] if paths else 68
            raw += (f'NATIVE MEMORY admitted slot=2 generation={index} used={used} remaining={640-used}\n'
                    'AETHER RESCUE EXEC v=1\n').encode()
        lines = expected.splitlines()
        raw += b''.join(line + b'\n' for line in lines[:-1])
        raw += retirement(2, index, status, index) + lines[-1] + b'\n'
    raw += development.RESCUE_PROMPT + b'exit 0\n' + retirement(1, 1, 0, index + 1)
    if paths:
        raw += retirement(0, 1, 0, index + 2).replace(b'pages=640', b'pages=8192')
    return raw + (f'AETHER DEVELOPMENT OWNER v=1 requests=50 descendants={index} root_status=0 '
                  'pipe_cleanup=0 mode_cleanup=0\n'
                  f'NATIVE init halted ticks=30 idle=2 reclaimed={index+1+paths}\nAETHER NATIVE BLOCK PASS\n').encode()


class DisklessRescue(unittest.TestCase):
    def test_user_selected_names(self):
        self.check_selected(development.NAME_MODES, development.NAME_ROLE, development.NAME_ISO)

    def test_inspect_selected_files(self):
        d = development
        self.check_selected(d.INSPECT_MODES, d.INSPECT_ROLE, d.INSPECT_ISO)
        for mode in d.INSPECT_MODES:
            lines = d.step_inputs(d.name_steps(mode, ['a'*16, 'b'*16, 'c'*16]))
            self.assertLessEqual(max(map(len, lines)), 64)

    def test_transform_selected_files(self):
        d = development
        self.check_selected(d.TRANSFORM_MODES, d.TRANSFORM_ROLE, d.TRANSFORM_ISO)
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'), names=['a'*16, 'bak', 'b'*16])
        with self.assertRaisesRegex(ValueError, 'canonical TTY line'):
            d.selection(args, d.TRANSFORM_SEED)

    def test_directory_modes(self):
        d = development
        self.check_selected(d.DIRS_MODES, d.DIRS_ROLE, d.DIRS_ISO)
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'), names=['a'*16])
        with self.assertRaisesRegex(ValueError, 'canonical TTY line'):
            d.selection(args, d.DIRS_SEED)

    def test_directory_backup(self):
        d = development
        self.check_selected(d.BACKUP_MODES, d.BACKUP_ROLE, d.BACKUP_ISO)
        with self.assertRaisesRegex(ValueError, '16 bytes'):
            d.name_steps(d.BACKUP_SEED, ['src', 'd', 'a'*15])
        d.name_steps(d.BACKUP_SEED, ['src', 'd', 'a'*14])

    def test_selective_recovery(self):
        d = development
        self.check_selected(d.SELECT_MODES, d.SELECT_ROLE, d.SELECT_ISO)
        for bad in (['a'*15, 'b', 'd'], ['a', 'b'*15, 'd']):
            with self.assertRaisesRegex(ValueError, '16 bytes'):
                d.name_steps(d.SELECT_SEED, bad)
        steps = d.name_steps(d.SELECT_SEED, ['z', 'a', 'd'])
        self.assertIn((b'/bin/ls -1 /home/d; echo $?\r', b'a\nz\n0', 0), steps)

    def test_pause_requires_unframed_rescue_and_exact_read(self):
        d = development
        for inputs, marker in [(d.RESCUE_PAUSE, d.PROMPT),
                               (d.RESCUE_PAUSE[1:], d.RESCUE_PROMPT),
                               (d.RESCUE_PAUSE * 2, d.RESCUE_PROMPT),
                               (d.RESCUE_PAUSE + (b'\x04',), d.RESCUE_PROMPT)]:
            with self.assertRaisesRegex(ValueError, 'invalid rescue pause'):
                d.capture([], file_limit=4096, inputs=inputs, ready_marker=marker)

    def test_interrupted_recovery(self):
        d = development
        self.check_selected(d.INTERRUPT_MODES, d.MOVE_ROLE, d.MOVE_ISO)
        names = ['one', 'two', 'live']
        args = SimpleNamespace(names=names, with_make=False, fixture=None, checkpoint=['seed', 'a'*64])
        self.assertEqual(d.selection(args, d.DAMAGE_CHECK), d.MOVE_ROLE)
        for field, value in [('names', None), ('fixture', 'other'), ('checkpoint', None),
                             ('checkpoint', ['seed', 'bad']), ('with_make', True)]:
            with patch.object(args, field, value), self.assertRaises(ValueError):
                d.selection(args, d.DAMAGE_CHECK)

    def test_move_recovery(self):
        d = development
        self.check_selected(d.MOVE_MODES, d.MOVE_ROLE, d.MOVE_ISO)
        for bad in (['a'*15, 'b', 'd'], ['a', 'b'*15, 'd'], ['a', 'b', 'old'], ['a', 'b', 'new']):
            with self.assertRaises(ValueError):
                d.name_steps(d.MOVE_SEED, bad)

    def check_selected(self, modes, role, pin):
        d = development
        interrupted = modes == d.INTERRUPT_MODES
        moving = interrupted or modes == d.MOVE_MODES
        selecting = moving or modes == d.SELECT_MODES
        backing_up = selecting or modes == d.BACKUP_MODES
        transforming = modes == d.TRANSFORM_MODES
        directories = modes == d.DIRS_MODES
        names = ['one', 'two', 'live'] if moving else ['alpha', 'beta', 'safe'] if selecting else ['src', 'safe', 'copy'] if backing_up else ['work'] if directories else ['src', 'bak', 'out'] if transforming else ['app-A.conf', '_SAFE_1234567890', 'old.2']
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'), names=names)
        for bad in ('', '.', '.hidden', '-f', 'a..b', 'a/b', '../pkg', 'x;exit', 'x y',
                    'x$0', '*', 'x\n', 'é', 'a'*17, '..' if directories else names[1]):
            with patch.object(args, 'names', [bad, *names[1:]]), self.assertRaises(ValueError):
                d.selection(args, modes[0])
        with self.assertRaises(ValueError):
            d.selection(args, d.PATH_SEED)
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder).resolve()
            disk = session / 'native-namespace.raw'
            disk.write_bytes(b'fixture')
            for n, mode in enumerate(modes, 1):
                self.assertEqual(d.selection(args, mode), role)
                args.fixture = None
                if n > 1:
                    with patch.object(d.boot, 'written_native_media_snapshot') as snapshot:
                        d.file_continuity(session, mode, disk, 'qemu', names)
                        snapshot.assert_called_once_with(disk, 'b'*64)
                        with self.assertRaises(ValueError):
                            d.file_continuity(session, mode, disk, 'qemu', ['other'] if directories else names[::-1])
                steps = d.name_steps(mode, names)
                inspecting = mode in d.INSPECT_MODES
                pages = d.INSPECT_PAGES if inspecting else d.PATH_PAGES
                marker = b'AETHER NAME RESCUE v=1\n'
                if inspecting:
                    marker += b'AETHER INSPECT RESCUE v=1\n'
                if transforming or directories or backing_up:
                    pages = d.TRANSFORM_PAGES
                    marker += b'AETHER INSPECT RESCUE v=1\nAETHER TRANSFORM RESCUE v=1\n'
                if directories or backing_up:
                    pages = d.DIRS_PAGES
                    marker += b'AETHER DIRS RESCUE v=1\n'
                if backing_up:
                    pages = d.BACKUP_PAGES
                    marker += b'AETHER BACKUP RESCUE v=1\n'
                if selecting:
                    marker += b'AETHER SELECT RESCUE v=1\n'
                if moving:
                    marker += b'AETHER MOVE RESCUE v=1\n'
                raw = tools_uart(steps, paths=True, pages=pages).replace(
                    b'PATH RESCUE v=1\n', b'PATH RESCUE v=1\n' + marker)
                proof = host(d.step_inputs(steps))
                cursor = 0
                if interrupted and n == 1:
                    raw = raw.replace(b'\nWAIT\n\x03\n', b'\r\nWAIT\r\n\x03')
                for stage, line in zip(proof['input_stages'], d.step_inputs(steps)):
                    marker = b'\r\nWAIT\r\n' if line == b'\x03' else d.RESCUE_PROMPT
                    start = raw.index(marker, cursor)
                    cursor = start + len(marker)
                    stage.update(prompt_offset=start, uart_offset=cursor)
                observed = d.check(raw, mode, proof, names=names)
                self.assertEqual(observed['denied'], 5 if n == 1 and not interrupted else 0)
                path = names[0].encode()
                if interrupted:
                    self.assertEqual(observed['phase'], ('interrupted', 'rolled-back', 'recovered')[n-1])
                    changes = [(hashlib.sha256(b'mode=new\n').hexdigest().encode(), b'0'*64)]
                    if n == 1:
                        changes.extend([(b'\x03', b'X'), (b'130', b'131'), (b'WAIT\r\n', b'FAIL\r\n')])
                        control = proof['input_stages'][d.step_inputs(steps).index(b'\x03')]
                        for key in ('uart_offset', 'prompt_offset', 'accepted_bytes'):
                            with patch.dict(control, {key: 0}), self.assertRaises(ValueError):
                                d.check(raw, mode, proof, names=names)
                    if n == 2:
                        changes.extend([(b'File exists', b'Other error'), (b'No such file', b'Wrong error')])
                elif moving:
                    self.assertEqual(observed['phase'], ('saved', 'rolled-back', 'recovered')[n-1])
                    digest = hashlib.sha256(b'mode=new\n').hexdigest().encode()
                    changes = [(digest, b'0'*64), (b'MOVE RESCUE', b'MOVE BROKEN'),
                               (b'\nlive\n', b'\ngone\n')]
                    if n == 1:
                        changes.append((b'File exists', b'Permission denied'))
                    if n == 2:
                        changes.append((b'No such file or directory', b'File exists'))
                elif selecting:
                    self.assertEqual(observed['backups_remaining'], 3 - n)
                    self.assertEqual(observed['restored'], n > 1)
                    digest = hashlib.sha256(b'keep=other\n').hexdigest().encode()
                    changes = [(digest, b'0'*64), (b'SELECT RESCUE', b'SELECT BROKEN'),
                               (b'\nbeta\n', b'\nzeta\n')]
                    if n < 3:
                        changes.append((b'alpha\nbeta\n', b'beta\nalpha\n'))
                elif backing_up:
                    self.assertEqual(observed['restored'], n > 1)
                    digest = hashlib.sha256(b'mode=safe\n').hexdigest().encode()
                    changes = [(digest, b'0'*64), (b'BACKUP RESCUE', b'BACKUP BROKEN')]
                    if n == 1:
                        changes.append((b'Directory not empty', b'Permission denied'))
                    else:
                        changes.append((b'EXISTS 1', b'EXISTS 0'))
                elif directories:
                    self.assertEqual(observed['directory_mode'], '0755' if n == 1 else 'absent')
                    changes = [(b'DIRS RESCUE', b'FAKE RESCUE'), (b'-perm 0700', b'-perm 0755'),
                               (b'/home/work\n', b'/home/fake\n')]
                elif transforming:
                    self.assertEqual(observed['restored'], n > 1)
                    digest = hashlib.sha256(b'z3a1b2').hexdigest().encode()
                    changes = [(digest, b'0'*64), (b'TRANSFORM RESCUE', b'TRANSFORM BROKEN')]
                    if n == 1:
                        changes.extend([(b'a 1\nb 2\nz 3\n', b'b 2\na 1\nz 3\n'),
                                        (b'z\na\nb\n', b'a\nb\nz\n')])
                elif inspecting:
                    changes = [(b'Aether new', b'Aether old')]
                else:
                    changes = [(b'mode=safe', b'mode=evil')]
                for before, after in [*changes, (b'NAME RESCUE', b'FAKE RESCUE'), (path, b'X'*len(path))]:
                    with self.assertRaises(ValueError):
                        d.check(raw.replace(before, after), mode, proof, names=names)
                if inspecting:
                    self.assertEqual(observed['cold'], n == 2)
                    for before, after in [(b'differ: char 1', b'differ: char 2'),
                                          (b'INSPECT RESCUE', b'INVALID RESCUE'),
                                          (b'kind=1 detail=1\n', b'kind=1 detail=0\n')]:
                        with self.assertRaises(ValueError):
                            d.check(raw.replace(before, after), mode, proof, names=names)
                if n == 1 and not interrupted:
                    with self.assertRaises(ValueError):
                        d.check(raw.replace(b'126', b'127'), mode, proof, names=names)
                stage = session / f'boot-{n}'
                stage.mkdir()
                (stage / 'uart.bin').write_bytes(raw)
                receipt = dict(mode=mode, names=names, status='passed', role=role, iso=pin,
                               qemu='qemu', disk=d.boot.identity(disk), after='b'*64,
                               observed=observed, transport=proof)
                (stage / 'result.json').write_text(json.dumps(receipt))

    def test_pathname_cold_recovery(self):
        d = development
        args = SimpleNamespace(with_make=False, fixture=Path('fixture'))
        with tempfile.TemporaryDirectory() as folder:
            session = Path(folder).resolve()
            disk = session / 'native-namespace.raw'
            disk.write_bytes(b'fixture')
            for number, mode in enumerate(d.PATH_STEPS, 1):
                self.assertEqual(d.selection(args, mode), d.PATH_ROLE)
                with patch.object(args, 'fixture', None if number == 1 else disk), self.assertRaises(ValueError):
                    d.selection(args, mode)
                args.fixture = None
                if number > 1:
                    with patch.object(d.boot, 'written_native_media_snapshot') as snapshot:
                        d.file_continuity(session, mode, disk, 'qemu')
                        snapshot.assert_called_once_with(disk, 'a' * 64)
                        for bad in (dict(iso=d.STORAGE_ISO), dict(status='failed'), dict(role='development-rescue'),
                                    dict(observed={}), dict(mode=mode), dict(disk=[1, 2])):
                            receipt.write_text(json.dumps(previous | bad))
                            with self.assertRaises(ValueError):
                                d.file_continuity(session, mode, disk, 'qemu')
                        receipt.write_text(json.dumps(previous))
                raw = tools_uart(d.PATH_STEPS[mode], paths=True)
                proof = host(d.PATH_INPUTS[mode])
                cursor = 0
                for stage in proof['input_stages']:
                    start = raw.index(d.RESCUE_PROMPT, cursor)
                    cursor = start + len(d.RESCUE_PROMPT)
                    stage.update(prompt_offset=start, uart_offset=cursor)
                observed = d.check(raw, mode, proof)
                self.assertEqual(observed['reclaims'], (7, 8, 5)[number - 1])
                for old, new in [(b'PATH RESCUE', b'FAKE RESCUE'), (b'RC 0', b'RC 1'),
                                 (b'EXISTS 1', b'EXISTS 0'), (b'phase=7', b'phase=6'),
                                 (d.file_hash(b'mode=safe\n'), d.file_hash(b'damaged\n'))]:
                    with self.assertRaises(ValueError):
                        d.check(raw.replace(old, new), mode, proof)
                stage = session / f'boot-{number}'
                stage.mkdir()
                (stage / 'uart.bin').write_bytes(raw)
                receipt = stage / 'result.json'
                previous = dict(mode=mode, status='passed', role=d.PATH_ROLE, iso=d.PATH_ISO,
                                qemu='qemu', disk=d.boot.identity(disk), after='a' * 64,
                                observed=observed, transport=proof)
                receipt.write_text(json.dumps(previous))

    def test_storage_streams(self):
        d = development
        steps = d.STORAGE_STEPS
        raw = tools_uart(steps[:1] + steps[2:])
        raw = raw.replace(b'AETHER DISKLESS RESCUE v=1\nAETHER RESCUE TOOLS v=1\n',
            b'NATIVE MEMORY admitted slot=0 generation=1 used=1338 remaining=6854\n'
            b'AETHER STORAGE RESCUE v=1\nAETHER RESCUE SET v=1\n')
        start = raw.index(d.RESCUE_PROMPT + steps[2][0][:-1])
        raw = raw[:start] + d.RESCUE_PROMPT + steps[1][0][:-1] + b'\n0\n' + raw[start:]
        for gen, (_, used, _) in enumerate(d.STORAGE_CASES, 1):
            raw = raw.replace(b'generation=%d used=68 remaining=572' % gen,
                              b'generation=%d used=%d remaining=%d' % (gen, used, 640-used))
        engine = b'NATIVE terminal slot=0 generation=1 kind=1 detail=0\n'
        for phase in range(1, 8):
            engine += (b'NATIVE CLEANUP v=1 slot=0 generation=1 phase=%d selected=%d '
                       b'pages=8192 reclaimed=%d\n' % (phase, 0 if phase == 1 else 10, 15 + (phase == 7)))
        raw = raw.replace(b'AETHER DEVELOPMENT OWNER', engine + b'AETHER DEVELOPMENT OWNER')
        raw = raw.replace(b'idle=2 reclaimed=15', b'idle=2 reclaimed=16')
        proof = host(d.STORAGE_INPUTS)
        cursor = 0
        for stage in proof['input_stages']:
            start = raw.index(d.RESCUE_PROMPT, cursor)
            cursor = start + len(d.RESCUE_PROMPT)
            stage.update(prompt_offset=start, uart_offset=cursor)
        self.assertLessEqual(max(map(len, d.STORAGE_INPUTS)), 64)
        result = d.check(raw, d.STORAGE_CHECK, proof)
        self.assertEqual((result['tools'], len(result['utilities']), result['reclaims']), (14, 9, 16))
        for old, new in [(b'8192', b'8191'), (b'STORAGE', b'OFFLINE'), (b'RC 0', b'RC 1'),
                         (d.file_hash(d.STORAGE_GOOD), d.file_hash(b'bad')), (b'phase=7', b'phase=6')]:
            with self.assertRaises(ValueError):
                d.check(raw.replace(old, new), d.STORAGE_CHECK, proof)
        proof['input_stages'][-1]['uart_offset'] -= 1
        with self.assertRaises(ValueError):
            d.check(raw, d.STORAGE_CHECK, proof)

    def test_storage_selection(self):
        d = development
        with tempfile.TemporaryDirectory() as folder:
            args = SimpleNamespace(image=Path(folder).resolve(), with_make=False, fixture=None)
            report = dict(role='development-rescue-storage', status='prepared', iso_sha256=d.STORAGE_ISO)
            path = args.image / 'image.json'
            path.write_text(json.dumps(report))
            with self.assertRaises(ValueError):
                d.verified_selection(args, d.STORAGE_CHECK)
            args.fixture = args.image
            self.assertEqual(d.verified_selection(args, d.STORAGE_CHECK)[3], report['role'])
            with patch.object(d, 'STORAGE_INPUTS', (b'x' * 64 + b'\r',)):
                with self.assertRaisesRegex(ValueError, 'canonical TTY'):
                    d.selection(args, d.STORAGE_CHECK)
            for change in (dict(role='development-rescue-set'), dict(iso_sha256=d.COMPLETE_ISO)):
                path.write_text(json.dumps({**report, **change}))
                with self.assertRaises(ValueError):
                    d.verified_selection(args, d.STORAGE_CHECK)

    def test_set_checks_each_child_and_input(self):
        d = development
        raw = tools_uart(d.SET_STEPS).replace(b'RESCUE TOOLS', b'RESCUE SET')
        outputs = [
            b"chmod: cannot access '/missing': Permission denied",
            b'cmp: /missing: Permission denied', b"cp: cannot stat '/missing': Permission denied",
            "find: ‘/missing’: Permission denied".encode(), b"ls: cannot access '/missing': Permission denied",
            b"mv: cannot stat '/missing': Permission denied", b"rm: cannot remove '/missing': Permission denied",
            b"stty: 'standard input': Permission denied", b'A b\tC\r\n 7 z\r\nAbC7z',
            b'old old\r\nnew new', b'abc\r\nedeaaff3f1774ad2888673770c6d64097e391bc362d7d6fb34982ddf0efd18cb  -',
            b'a\r\nb\r\nc\r\nb\r\nc', b'No\r\nAether yes\r\nAether yes',
            b'z\r\na\r\nz\r\na\r\nz\r\nz', b'Alpha beta\r\nAlpha']
        pages = [59, 64, 70, 129, 85, 71, 60, 60, 55, 91, 58, 63, 112, 82, 108]
        for index, (used, output) in enumerate(zip(pages, outputs), 1):
            prefix = b'generation=%d used=' % index
            raw = raw.replace(prefix + b'68 remaining=572\n' + d.TR_EXEC,
                              prefix + b'%d remaining=%d\n' % (used, 640-used) + d.TR_EXEC +
                              output + (b'' if index == 9 else b'\r\n'))
        def proof(data, inputs=d.RESCUE_SET):
            transport = host(inputs)
            last = 0
            for row, item in zip(transport['input_stages'], inputs):
                marker = d.TR_EXEC if item.endswith(b'\x04') else d.RESCUE_PROMPT
                start = data.index(marker, last)
                last = start + len(marker)
                row.update(prompt_offset=start, uart_offset=last)
            return transport
        result = d.check(raw, 'rescue-set', proof(raw))
        self.assertEqual((result['reclaims'], result['tools']), (16, 15))
        combined = tools_uart(d.COMPLETE_STEPS).replace(b'RESCUE TOOLS', b'RESCUE SET')
        start = d.RESCUE_PROMPT + b'/bin/true'
        combined = raw[:raw.index(d.RESCUE_PROMPT + b'exit 0')] + combined[combined.index(start):]
        def check_complete(data):
            return d.check(data, 'rescue-complete', proof(data, d.RESCUE_COMPLETE))
        result = check_complete(combined)
        self.assertEqual((result['reclaims'], result['tools'], len(result['statuses'])), (32, 31, 31))
        self.assertEqual(result['statuses']['['], 0)
        self.assertEqual(result['statuses']['mktemp'], 1)
        for old, new in [(b'TOOL:ok:7', b'TOOL:ok:8'), (b'MKTEMP 1', b'MKTEMP 0'),
                         (b'generation=31', b'generation=30'), (b'reclaimed=32', b'reclaimed=31'),
                         (b'68 remaining=572', b'69 remaining=571'), (b'BRACKET 0', b'BRACKET 1')]:
            self.assertIn(old, combined)
            with self.subTest(old=old), self.assertRaises(ValueError):
                check_complete(combined.replace(old, new, 1))
        with self.assertRaises(ValueError):
            d.check(raw, 'rescue-complete', proof(raw))
        for old, new in [(b"'/missing'", b"'/other'"), (b'Permission denied', b'Unknown error'),
                         (b"'standard input'", b"'standard output'"),
                         (b"'standard input': Permission denied", b"'standard input': Not a tty"),
                         (b"ls: cannot access", b"ls: cannot remove"),
                         ("‘/missing’".encode(), "‘/absent’".encode()),
                         (b'new new', b'old new'), (b'AbC7z', b'AbC7z\n'), (b'Alpha\r\nNATIVE', b'NATIVE'),
                         (b'59 remaining=581', b'58 remaining=582'), (b'detail=2', b'detail=1'),
                         (b'cmp 2', b'cmp 0'), (b'phase=7', b'phase=6'), (b'reclaimed=16', b'reclaimed=15')]:
            self.assertIn(old, raw)
            changed = raw.replace(old, new, 1)
            with self.subTest(old=old), self.assertRaises(ValueError):
                d.check(changed, 'rescue-set', proof(changed))
        failed = raw.replace("find: ‘/missing’: Permission denied".encode(),
                             "find: ‘/missing’: Permission denied\r\nfind: extra error".encode())
        failed = failed.replace(b"ls: cannot access '/missing': Permission denied",
                                b"ls: cannot access '/missing': Not supported")
        failed = failed.replace(b"'standard input': Permission denied",
                                b"'standard input': Bad file descriptor")
        with self.assertRaisesRegex(ValueError, 'output differs for find, ls, stty$'):
            d.check(failed, 'rescue-set', proof(failed))
        failed = failed.replace(b'phase=7', b'phase=6', 1)
        with self.assertRaisesRegex(ValueError, 'cleanup phase'):
            d.check(failed, 'rescue-set', proof(failed))
        for field in ('accepted_bytes', 'uart_offset', 'prompt_offset'):
            transport = proof(raw)
            transport['input_stages'][-2][field] -= 1
            with self.assertRaises(ValueError):
                d.check(raw, 'rescue-set', transport)

    def test_tr_buffered_output_and_eof_before_retirement(self):
        inputs = development.RESCUE_TR
        raw = tools_uart(development.TR_STEPS).replace(b'RESCUE TOOLS', b'RESCUE TR')
        raw = raw.replace(b'68 remaining=572', b'55 remaining=585')
        raw = raw.replace(b'NATIVE terminal slot=2', b'A b\tC\r\n 7 z\r\nAbC7zNATIVE terminal slot=2')
        transport = host(inputs)
        last = 0
        for row, marker in zip(transport['input_stages'], (
                development.RESCUE_PROMPT, development.RESCUE_PROMPT, b'AETHER RESCUE EXEC v=1\n',
                b'A b\tC\r\n 7 z\r\n', development.RESCUE_PROMPT)):
            start = raw.index(marker, last)
            last = start + len(marker)
            row.update(prompt_offset=start, uart_offset=last)
        self.assertEqual(development.check(raw, 'rescue-tr', transport)['reclaims'], 2)
        for old, new in [(b'AbC7z', b''), (b'AbC7z', b'AbC 7z'), (b'AbC7z', b'AbC7z\n'),
                         (b'AbC7z', b'AbC7zAbC7z'), (b'A b\tC', b'A b C'), (b'TR 0', b'TR 1'),
                         (b'detail=0', b'detail=1'), (b'phase=7', b'phase=6'),
                         (b'RESCUE TR', b'RESCUE TOOLS'), (b'55 remaining=585', b'68 remaining=572')]:
            self.assertIn(old, raw)
            with self.subTest(old=old), self.assertRaises(ValueError):
                development.check(raw.replace(old, new, 1), 'rescue-tr', transport)
        for key, delta in [('uart_offset', 1), ('accepted_bytes', -1), ('prompt_offset', -1)]:
            row = transport['input_stages'][3]
            row[key] += delta
            with self.assertRaises(ValueError):
                development.check(raw, 'rescue-tr', transport)
            row[key] -= delta

    def test_complete_requires_combined_iso(self):
        d = development
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder).resolve()
            args = SimpleNamespace(image=image, with_make=False, fixture=None)
            for pin, mode in [(d.SET_ISO, d.COMPLETE_CHECK), (d.COMPLETE_ISO, d.SET_CHECK),
                              (d.COMPLETE_ISO, d.COMPLETE_CHECK)]:
                report = dict(role='development-rescue-set', status='prepared', iso_sha256=pin)
                (image / 'image.json').write_text(json.dumps(report))
                if mode == d.COMPLETE_CHECK and pin == d.COMPLETE_ISO:
                    self.assertEqual(d.verified_selection(args, mode)[3], report['role'])
                else:
                    with self.assertRaises(ValueError):
                        d.verified_selection(args, mode)
            args.fixture = image
            with self.assertRaises(ValueError):
                d.selection(args, d.COMPLETE_CHECK)

    def test_explicit_selection_excludes_fixture_and_every_other_profile(self):
        args = SimpleNamespace(with_make=False, fixture=None)
        self.assertEqual(development.selection(args, 'rescue-diskless'), 'development-rescue-diskless')
        for key, value in [('fixture', Path('fixture')), ('with_make', True), ('with_cc', True),
                           ('with_terminal', True), ('with_package_disk', True), ('with_make_choices', True),
                           ('package_disk', Path('disk')), ('make_choice', 'lean'),
                           ('checkpoint', ['seed', 'hash']), ('zlib_archive', Path('source'))]:
            with self.subTest(key=key), patch.object(args, key, value, create=True), self.assertRaises(ValueError):
                development.selection(args, 'rescue-diskless')

    def test_tools_selection_is_exclusive_and_uses_no_media(self):
        args = SimpleNamespace(with_make=False, fixture=None)
        self.assertEqual(development.selection(args, 'rescue-tools'), 'development-rescue-tools')
        for key, value in [('fixture', Path('fixture')), ('with_make', True), ('with_cc', True),
                           ('with_terminal', True), ('with_package_disk', True), ('with_make_choices', True),
                           ('package_disk', Path('disk')), ('make_choice', 'lean'),
                           ('checkpoint', ['seed', 'hash']), ('zlib_archive', Path('source'))]:
            with self.subTest(key=key), patch.object(args, key, value, create=True), self.assertRaises(ValueError):
                development.selection(args, 'rescue-tools')

    def test_applet_outcomes_require_exec_output_status_and_retirement(self):
        steps = development.APPLETS_STEPS
        inputs = development.APPLETS_INPUTS
        self.assertEqual([cmd.split()[0].rstrip(b';') for cmd in inputs[1:-1]],
                         b'/bin/[ /bin/pwd /bin/basename /bin/dirname /bin/test /bin/cat '
                         b'/bin/head /bin/wc /bin/mkdir /bin/rmdir /bin/ln /bin/mktemp'.split())
        self.assertEqual([status for _, _, status in steps[1:]], [0]*4 + [1]*8)
        raw = tools_uart(steps)
        self.assertEqual(development.check(raw, 'rescue-applets', host(inputs)),
                         dict(shell='sh', interactive=True, descendants=12, reclaims=13,
                              clean_halt=True, storage=False, tools=12))
        for old, new in [(b'cat: /missing: Permission denied\n', b''),
                         (b'HEAD 1', b'HEAD 0'), (b'WC 1', b'0 /missing\nWC 1'),
                         (b'Function not implemented', b'Permission denied'),
                         (b'MKTEMP 1', b'/tmp/r123456\nMKTEMP 1'),
                         (b'generation=12 kind=1 detail=1', b'generation=12 kind=1 detail=0'),
                         (b'used=68 remaining=572', b'used=69 remaining=571'),
                         (b'AETHER RESCUE EXEC v=1\n/\n', b'/\nAETHER RESCUE EXEC v=1\n'),
                         (b'AETHER RESCUE EXEC v=1\n', b''), (b'reclaimed=13', b'reclaimed=12')]:
            self.assertIn(old, raw)
            with self.subTest(old=old), self.assertRaises(ValueError):
                development.check(raw.replace(old, new, 1), 'rescue-applets', host(inputs))
        with self.assertRaises(ValueError):
            development.check(tools_uart(), 'rescue-applets', host(inputs))
        with self.assertRaises(ValueError):
            development.selection(SimpleNamespace(with_make=False, fixture=Path('fixture')), 'rescue-applets')

    def test_tools_workload_and_full_retirement(self):
        self.assertEqual([expected for _, expected, _ in development.TOOLS_STEPS],
                         [b'sh|5.9.2|is||||', b'TRUE 0', b'FALSE 1', b'TOOL:ok:7\nPRINTF 0',
                          b'TOOLS ok\nECHO 0', b'zsh: permission denied: /bin/toybox\nDENIED 126'])
        self.assertEqual([command.split()[0].rstrip(b';') for command in development.TOOLS_INPUTS],
                         [b'echo', b'/bin/true', b'/bin/false', b'/bin/printf', b'/bin/echo',
                          b'/bin/toybox', b'exit'])
        for command in development.TOOLS_INPUTS:
            self.assertTrue(command.endswith(b'\r'))
            self.assertLessEqual(len(command), 64)
        expected = dict(shell='sh', interactive=True, descendants=5, reclaims=6,
                        clean_halt=True, storage=False, tools=4, refused_status=126)
        raw = tools_uart()
        self.assertEqual(development.check(raw, 'rescue-tools', host(development.TOOLS_INPUTS)), expected)
        self.assertEqual(development.check(raw.replace(b'\n', b'\r\n'), 'rescue-tools',
                                          host(development.TOOLS_INPUTS)), expected)
        for raw, mode, inputs in [(raw, 'rescue-diskless', development.DISKLESS_INPUTS),
                                  (uart(), 'rescue-tools', development.TOOLS_INPUTS)]:
            with self.assertRaises(ValueError):
                development.check(raw, mode, host(inputs))

    def test_tools_rejects_missing_outputs_foreign_or_incomplete_retirement(self):
        raw = tools_uart()
        changed = []
        for old, new in [(b'FALSE 1', b'FALSE 0'), (b'DENIED 126', b'DENIED 127'),
                         (b'TOOL:ok:7\n', b''), (b'TOOLS ok\n', b''),
                         (b'zsh: permission denied: /bin/toybox\n', b''),
                         (b'descendants=5', b'descendants=4'), (b'pages=640', b'pages=8192'),
                         (b'kind=1 detail=1', b'kind=1 detail=0'),
                         (b'kind=1 detail=126', b'kind=1 detail=0'),
                         (b'AETHER RESCUE TOOLS v=1\n', b''), (b'reclaimed=6', b'reclaimed=5'),
                         (b'slot=2 generation=2', b'slot=2 generation=1'),
                         (b'AETHER DEVELOPMENT OWNER', b'echo AETHER DEVELOPMENT OWNER')]:
            changed.append(raw.replace(old, new))
        for line in raw.splitlines(keepends=True):
            if line.startswith((b'NATIVE ', b'AETHER RESCUE EXEC')):
                changed.extend([raw.replace(line, b'', 1), raw.replace(line, line * 2, 1)])
        changed += [raw + b'AETHER PANIC: failed\n', raw + b'NATIVE fault wrong\n',
                    raw.replace(b'DENIED 126\n', b'DENIED 126\nEXTRA\n'),
                    raw.replace(b'zsh: permission denied: /bin/toybox\n',
                        b'NATIVE MEMORY admitted slot=2 generation=5 used=1 remaining=639\n'
                        b'zsh: permission denied: /bin/toybox\n')]
        # A true-looking status before reclamation cannot claim a settled child.
        line = b'NATIVE CLEANUP v=1 slot=2 generation=1 phase=7 selected=10 pages=640 reclaimed=1\n'
        changed.append(raw.replace(line + b'TRUE 0\n', b'TRUE 0\n' + line))
        for mutation in changed:
            with self.subTest(raw=mutation), self.assertRaises(ValueError):
                development.check(mutation, 'rescue-tools', host(development.TOOLS_INPUTS))
        for key, value in [('status', 'failed'), ('stdout_eof', False), ('stderr_eof', False),
                           ('host_stop_confirmed', False), ('group_absent', False),
                           ('capture_complete', False), ('input_bytes', 0), ('hangup_sent', True),
                           ('input_stages', []), ('terminal', 'deadline')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                development.check(raw, 'rescue-tools', host(development.TOOLS_INPUTS) | {key: value})

    def test_commands_check_seven_builtins_and_fit_canonical_input(self):
        expected = {b'printf', b'test', b'[', b'true', b'false', b'echo', b'pwd'}
        commands = development.DISKLESS_INPUTS
        self.assertTrue(expected <= {command.split()[0].rstrip(b';') for command in commands})
        self.assertEqual(commands[-1], b'exit 0\r')
        self.assertEqual([expected for _, expected in development.DISKLESS_STEPS],
                         [b'sh|5.9.2|is||||', b'PRINTF:ok:7', b'TEST 0', b'BRACKET 0',
                          b'TRUE 0', b'FALSE 1', b'ECHO ok', b'/\nPWD 0', b'HOME 1', b'PKG 1'])
        self.assertIn(b'test -e /home; echo "HOME $?"\r', commands)
        self.assertIn(b'test -e /pkg; echo "PKG $?"\r', commands)
        for command in commands:
            self.assertTrue(command.endswith(b'\r'))
            self.assertNotIn(b'\n', command)
            self.assertLessEqual(len(command), 64)

    def test_complete_diskless_proof_allows_zero_requests(self):
        observed = development.check(uart(), 'rescue-diskless', host())
        self.assertEqual(observed, dict(shell='sh', interactive=True, descendants=0, reclaims=1,
                                      clean_halt=True, storage=False, builtins=7, cwd='/'))
        padded = uart().replace(development.RESCUE_PROMPT,
                                b'%' + b' ' * 78 + b'\r \r' + development.RESCUE_PROMPT)
        self.assertEqual(development.check(padded, 'rescue-diskless', host()), observed)
        self.assertEqual(development.check(uart().replace(b'requests=0', b'requests=9'),
                                          'rescue-diskless', host()), observed)

    def test_rejects_wrong_outputs_echo_only_and_extra_response_lines(self):
        raw = uart()
        for _, expected in development.DISKLESS_STEPS:
            needle = b'\n' + expected + b'\n'
            for replacement in (b'\n', b'\nWRONG\n', needle + b'extra\n', needle * 2):
                with self.subTest(expected=expected, replacement=replacement), self.assertRaises(ValueError):
                    development.check(raw.replace(needle, replacement), 'rescue-diskless', host())
        for before, after in [(b'sh|', b'zsh|'), (b'is|', b'ims|'), (b'HOME 1', b'HOME 0'),
                              (b'PKG 1', b'PKG 0'), (b'FALSE 1', b'FALSE 0'), (b'\n/\n', b'\n/home\n'),
                              (b'exit 0\n', b'exit 1\n'),
                              (b'AETHER DEVELOPMENT OWNER', b'echo AETHER DEVELOPMENT OWNER')]:
            with self.subTest(before=before), self.assertRaises(ValueError):
                development.check(raw.replace(before, after), 'rescue-diskless', host())

    def test_rejects_engine_extra_generation_bad_cleanup_and_reordered_receipts(self):
        raw = uart()
        mutations = [raw + b'NATIVE MEMORY admitted slot=0 generation=1 used=1 remaining=8191\n',
                     raw.replace(b'slot=1 generation=1', b'slot=1 generation=2'),
                     raw.replace(b'pages=640', b'pages=8192'),
                     raw.replace(b'reclaimed=1', b'reclaimed=2'),
                     raw.replace(b'descendants=0', b'descendants=1'),
                     raw.replace(b'root_status=0', b'root_status=1'),
                     raw.replace(b'AETHER DISKLESS RESCUE v=1\n', b''),
                     raw.replace(b'AETHER DISKLESS RESCUE v=1\n', b'AETHER DISKLESS RESCUE v=1\n' * 2),
                     raw.replace(b'AETHER NATIVE BLOCK PASS\n', b''),
                     raw.replace(b'AETHER NATIVE BLOCK PASS\n', b'AETHER NATIVE BLOCK PASS\nextra\n'),
                     raw + b'AETHER PANIC: wrong\n', raw + b'NATIVE fault wrong\n',
                     b'AETHER RESCUE TOOLS v=1\n' + raw, b'AETHER RESCUE EXEC v=1\n' + raw]
        cleanup = [line for line in raw.splitlines(keepends=True) if line.startswith(b'NATIVE CLEANUP')]
        for line in cleanup:
            mutations.extend([raw.replace(line, b''), raw.replace(line, line * 2)])
        mutations.append(raw.replace(cleanup[0] + cleanup[1], cleanup[1] + cleanup[0]))
        banner = b'AETHER DISKLESS RESCUE v=1\n'
        mutations.append(raw.replace(banner, b'').replace(b'NATIVE terminal ', banner + b'NATIVE terminal '))
        for changed in mutations:
            with self.subTest(raw=changed), self.assertRaises(ValueError):
                development.check(changed, 'rescue-diskless', host())

    def test_transport_requires_exact_input_and_confirmed_cleanup(self):
        for key, value in [('status', 'failed'), ('terminal', 'deadline'), ('stdout_eof', False),
                           ('stderr_eof', False), ('host_stop_confirmed', False), ('group_absent', False),
                           ('capture_complete', False), ('input_bytes', 0), ('hangup_sent', True),
                           ('input_stages', [])]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                development.check(uart(), 'rescue-diskless', host() | {key: value})
        changed = host()
        changed['input_stages'][0]['accepted_bytes'] -= 1
        with self.assertRaises(ValueError):
            development.check(uart(), 'rescue-diskless', changed)

    def test_command_omits_only_the_data_disk_when_none(self):
        absent = development.boot.command('qemu', 'iso', 'code', 'vars', None)
        present = development.boot.command('qemu', 'iso', 'code', 'vars', 'disk')
        self.assertEqual(present, absent + ['-drive', 'if=none,id=work,format=raw,cache=writeback,file=disk',
                                          '-device', 'virtio-blk-pci,drive=work,disable-modern=on'])
        self.assertEqual(absent.count('-drive'), 2)
        self.assertEqual(absent[absent.index('-nic') + 1], 'none')
        self.assertNotIn('None', ' '.join(absent))

    def test_prepared_role_and_image_verifier_precede_session_creation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            image = root / 'image'
            image.mkdir()
            args = SimpleNamespace(image=image, session=root / 'session', fixture=None, with_make=False,
                                   check='rescue-diskless')
            verifier = SimpleNamespace(verify_image=lambda *_: None)
            for role, status, valid in [('development-rescue-diskless', 'prepared', True),
                                        ('development-rescue', 'prepared', False),
                                        ('development', 'prepared', False),
                                        ('development-rescue-diskless', 'built', False)]:
                (image / 'image.json').write_text(json.dumps(dict(role=role, status=status)))
                with patch.dict(sys.modules, serial_boot=verifier):
                    if valid:
                        self.assertEqual(development.verified_selection(args, args.check)[3], role)
                    else:
                        with self.assertRaises(ValueError):
                            development.verified_selection(args, args.check)
                self.assertFalse(args.session.exists())

    def test_run_creates_no_disk_or_export_and_retains_failed_results(self):
        for mode, inputs, raw in [('rescue-diskless', development.DISKLESS_INPUTS, uart()),
                                  ('rescue-tools', development.TOOLS_INPUTS, tools_uart()),
                                  ('rescue-applets', development.APPLETS_INPUTS, tools_uart(development.APPLETS_STEPS))]:
            for failed in (False, True, 'capture', 'host_stop_confirmed', 'group_absent'):
                with self.subTest(failed=failed), tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
                    root = Path(folder).resolve()
                    image = root / 'image'
                    image.mkdir()
                    role = 'development-rescue-tools' if mode == 'rescue-applets' else 'development-' + mode
                    report = dict(role=role, status='prepared', iso_sha256='a' * 64)
                    (image / 'image.json').write_text(json.dumps(report))
                    qemu, template = root / 'qemu', root / 'vars.fd'
                    qemu.write_bytes(b'tool')
                    template.write_bytes(b'firmware')
                    args = SimpleNamespace(image=image, session=root / 'session', fixture=None,
                                           with_make=False, check=mode, qemu=qemu)
                    stack.enter_context(patch.dict(sys.modules, serial_boot=SimpleNamespace(verify_image=lambda *_: None)))
                    checked = stack.enter_context(patch.object(development.boot, 'checked',
                        side_effect=lambda path, pin: template if path.name == 'vars.fd' else path))
                    for name in ('prepare_native_fixture', 'failure_disk', 'written_native_media_snapshot', 'identity'):
                        stack.enter_context(patch.object(development.boot, name, side_effect=AssertionError('media touched')))
                    version = development.boot.read_json(development.ROOT / 'boot/dependencies.json')['qemu']
                    stack.enter_context(patch.object(development.subprocess, 'check_output',
                        return_value=('QEMU emulator version ' + version).encode()))
                    transport = host(inputs)
                    if failed in ('host_stop_confirmed', 'group_absent'):
                        transport[failed] = False
                    captured = stack.enter_context(patch.object(development, 'capture',
                        side_effect=RuntimeError('capture broke') if failed == 'capture' else None,
                        return_value=(b'' if failed else raw, transport)))
                    if failed:
                        with self.assertRaises((ValueError, RuntimeError)):
                            development.run(args)
                    else:
                        development.run(args)
                    stage = args.session / 'boot-1'
                    receipt = json.loads((stage / 'result.json').read_text())
                    self.assertEqual(receipt['status'], 'failed' if failed else 'passed')
                    self.assertEqual(receipt['role'], report['role'])
                    self.assertEqual(set(receipt) & {'disk', 'before', 'after'}, set())
                    self.assertFalse((args.session / 'native-namespace.raw').exists())
                    self.assertFalse((args.session / 'export.json').exists())
                    self.assertEqual((stage / 'vars.fd').exists(), isinstance(failed, str))
                    self.assertNotIn('virtio-blk', ' '.join(receipt['command']))
                    self.assertEqual(captured.call_args.kwargs['inputs'], inputs)
                    self.assertEqual(captured.call_args.kwargs['ready_marker'], development.RESCUE_PROMPT)
                    self.assertEqual(checked.call_count, 3)
                    if failed:
                        self.assertIn('error', receipt)
                    else:
                        self.assertEqual((stage / 'uart.bin').read_bytes(), raw)
                    with self.assertRaises(FileExistsError):
                        development.run(args)
                    self.assertEqual(captured.call_count, 1)



if __name__ == '__main__':
    unittest.main()
