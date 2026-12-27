# SPDX-License-Identifier: BSD-2-Clause
"""Serial and sealed candidate controls. These tests never launch a guest."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check_desktop_vm as vm
from desktop_vm import visible_focus as focus


def trace(pages=12288, reverse=False):
    lines = [f'NATIVE VM pool pages={pages} ranges=2',
             f'NATIVE VM limits processes={8 if pages <= 43520 else 16} threads=2']
    offsets = {}

    def emit(slot, generation, value):
        key = (slot, generation)
        offset = offsets.get(key, 0)
        lines.append(f'NATIVE observation slot={slot} generation={generation} offset={offset} byte={value}')
        offsets[key] = offset + 8

    def fault(slot, page):
        lines.append(f'NATIVE VM fault slot={slot} page={page:x}')

    def cow(slot, generation, page):
        lines.append(f'NATIVE VM cow slot={slot} generation={generation} page={page:x}')

    def terminal(slot, generation, stage, free):
        emit(slot, generation, stage)
        address = 0x780ffff if slot == 1 else 0x10002000
        lines.extend([f'NATIVE VM denied slot={slot} address={address:x}',
                      'NATIVE fault vector=14 rip=20132d error=4',
                      f'NATIVE VM release slot={slot} free={free}'])

    fault(1, 0x7fff000); fault(1, 0x7810000); emit(1, 1, 101)
    if pages > 43520:
        fault(1, 0x1a0ff000); emit(1, 1, 108)
    fault(1, 0x10000000); fault(1, 0x107ff000); emit(1, 1, 102)
    emit(1, 1, 103); fault(1, 0x10000000); emit(1, 1, 104)
    for phase, (slot, generation) in enumerate(vm.CHILDREN, 1):
        resident, reserved = (21, 2047) if phase == 1 else (22, 2046)
        lines.append(f'NATIVE VM fork slot={slot} generation={generation} shared={resident} reserved={reserved}')
        participants = [(1, 1, (105, 107, 109)[phase - 1]),
                        (slot, generation, (115, 125, 135)[phase - 1])]
        if reverse:
            participants.reverse()
        for who, gen, stage in participants:
            cow(who, gen, 0x10000000)
            if phase == 1:
                fault(who, 0x10001000)
            else:
                cow(who, gen, 0x10001000)
            emit(who, gen, stage)
        if phase == 2:
            emit(6, 0, 202)
            terminal(2, 1, 116, pages - 24)
    emit(6, 0, 203)
    final = [(1, 1, 110), (3, 1, 126), (2, 2, 136)]
    if reverse:
        final.reverse()
    for i, (slot, generation, stage) in enumerate(final):
        terminal(slot, generation, stage, pages if i == 2 else pages - (2 - i) * 20)
    emit(6, 0, 201)
    emit(6, 0, 207)
    for slot, generation in vm.RUNTIME_LAUNCHES:
        lines.append(f'NATIVE VM launch slot={slot} generation={generation}')
    emit(6, 0, 208)
    lines.append(f'NATIVE VM release slot=2 free={pages - 120}')
    lines.append('NATIVE VM exec slot=2 generation=3')
    emit(6, 0, 209)
    for page in vm.HELPER_TOUCHES[:2]:
        fault(2, page)
    lines.append('NATIVE VM thread slot=2 tid=31')
    for page in vm.HELPER_TOUCHES[2:]:
        fault(2, page)
    lines.append('NATIVE VM thread slot=2 tid=32')
    lines.append('NATIVE VM thread slot=2 tid=33')
    emit(2, 3, 141)
    final = list(vm.RUNTIME_LAUNCHES)
    if reverse:
        final.reverse()
    for i, (slot, generation) in enumerate(final):
        lines.append(f'NATIVE terminal slot={slot} generation={generation} kind=1 detail=0')
        free = pages if i == 5 else pages - (5 - i) * 20
        lines.append(f'NATIVE VM release slot={slot} free={free}')
    emit(6, 0, 210)
    lines.append('AETHER DESKTOP VM PASS')
    return ('\n'.join(lines) + '\n').encode()


def runtime_trace(pages=12288):
    lines = [
        f'NATIVE VM pool pages={pages} ranges=2',
        f'NATIVE VM limits processes={8 if pages < 20000 else 16} threads=3',
        f'NATIVE MEMORY admitted slot=1 generation=1 used=32 remaining={pages - 32}',
        f'NATIVE MEMORY admitted slot=2 generation=1 used=18 remaining={pages - 50}',
        'NATIVE VM launch slot=2 generation=1',
        'NATIVE observation slot=1 generation=1 offset=0 byte=150',
        'NATIVE observation slot=1 generation=1 offset=8 byte=152',
        'NATIVE observation slot=6 generation=0 offset=0 byte=211',
        'NATIVE VM pressure free=0 deferred=0 copies=0',
        'NATIVE observation slot=6 generation=0 offset=8 byte=212',
        'NATIVE observation slot=2 generation=1 offset=0 byte=153',
        'NATIVE observation slot=1 generation=1 offset=16 byte=154',
        'NATIVE terminal slot=1 generation=1 kind=1 detail=0',
        f'NATIVE VM release slot=1 free={pages - 18}',
        'NATIVE observation slot=6 generation=0 offset=16 byte=213',
        f'NATIVE VM release slot=2 free={pages}',
        f'NATIVE MEMORY admitted slot=2 generation=1 used=80 remaining={pages - 80}',
        'NATIVE VM exec slot=2 generation=1',
        'NATIVE observation slot=6 generation=0 offset=24 byte=214',
        'NATIVE VM fault slot=2 page=10000000',
        'NATIVE VM thread slot=2 tid=31',
        'NATIVE VM thread slot=2 tid=32',
        *(f'NATIVE VM thread slot=2 tid={i}' for i in range(33, 38)),
        'NATIVE observation slot=2 generation=1 offset=8 byte=151',
        'NATIVE terminal slot=2 generation=1 kind=1 detail=0',
        f'NATIVE VM release slot=2 free={pages}',
        'NATIVE observation slot=6 generation=0 offset=32 byte=215',
        'AETHER DESKTOP RUNTIME PASS',
    ]
    return ('\n'.join(lines) + '\n').encode()


TRACE = trace()


def candidate(root, ram_mib, pages, runtime=False, workers=2):
    root.mkdir()
    files = {}
    for name in vm.ARTIFACTS:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(name.encode())
        files[name] = vm.digest(path)
    record = {'version': 2, 'ram_mib': ram_mib, 'files': files,
              'sources': {'source': 'same'}, 'tools': {'zig': 'same'}, 'runtime': runtime}
    raw = vm.packed(record)
    (root / 'candidate.json').write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()
    (root / 'attempt.json').write_text(json.dumps({'sha256': sha}))
    serial = root / 'serial.log'
    data = runtime_trace(pages) if runtime else trace(pages)
    serial.write_bytes(data.replace(b'threads=2', f'threads={workers}'.encode()))
    (root / 'result.json').write_text(json.dumps({'outcome': 'pass', 'ram_mib': ram_mib,
        'sha256': sha, 'serial_sha256': vm.digest(serial)}))


class VisibleFocus(unittest.TestCase):
    @staticmethod
    def frame(lower, typed, row):
        rgb = bytearray(800 * 600 * 3)
        for x in (140, 170, 230):
            for y in (40, 183):
                visible = (y == 40) == lower
                for dy, color in enumerate(('5f5f5f', 'ffffff', 'ffffff', 'bebebe')):
                    offset = 3 * ((60 + 2 * (y + dy)) * 800 + 80 + 2 * x)
                    rgb[offset:offset + 3] = bytes.fromhex(color if visible else '211e19')
        x = (29 if lower else 9) + 72 + 6 * typed
        offset = 3 * ((60 + 2 * (row + 7)) * 800 + 80 + 2 * x)
        rgb[offset:offset + 30] = bytes.fromhex('d9bf73') * 10
        return rgb

    @staticmethod
    def paint_title(rgb, lower, slot, dx=0):
        x, y = (102 + dx, 50) if lower else (82, 10)
        for dy, row in enumerate(focus.TITLE_INK):
            ink = row if slot == 7 else row[:90]
            pixels = b''.join(bytes([0 if c == '#' else 190]) * 6 for c in ink.center(110, '.'))
            offset = 3 * ((60 + 2 * (y + dy)) * 800 + 80 + 2 * x)
            for i in (offset, offset + 2400):
                rgb[i:i + len(pixels)] = pixels

    def test_rendered_titles_bind_distinct_ptys_in_either_order(self):
        for lower, upper in ((7, 5), (5, 7)):
            rgb = self.frame(True, 0, 65)
            self.paint_title(rgb, True, lower)
            self.assertIsNone(focus.terminal_order(rgb))
            self.paint_title(rgb, False, lower)
            self.assertIsNone(focus.terminal_order(rgb))
            self.paint_title(rgb, False, upper)
            self.assertEqual(focus.terminal_order(rgb), (lower, upper))
            # Damage just one doubled scanline in the suffix cell.
            x, y = (202, 50) if lower == 7 else (182, 10)
            rgb[3 * ((61 + 2 * y) * 800 + 80 + 2 * x)] ^= 255
            self.assertIsNone(focus.terminal_order(rgb))
        with self.assertRaises(ValueError):
            focus.terminal_order(rgb[:-1])

    def test_drag_requires_matching_titles_and_complete_repaint(self):
        def frame(dx):
            rgb = self.frame(True, 0, 65)
            self.paint_title(rgb, True, 7, dx)
            self.paint_title(rgb, False, 5)
            for x, y, w, h, color in ((20, 46, dx, 120, '211e19'),
                                      (20 + dx, 70, 1, 130, '5f5f5f'),
                                      (294, 90, max(0, dx - 7), 60, '211e19')):
                for row in range(2 * h):
                    i = 3 * ((60 + 2 * y + row) * 800 + 80 + 2 * x)
                    rgb[i:i + 6 * w] = bytes.fromhex(color) * (2 * w)
            return rgb

        before, after = frame(0), frame(16)
        self.assertEqual(focus.moved_lower(before, after), 16)
        self.assertIsNone(focus.moved_lower(before, before))
        for x, y in ((20, 65), (26, 210), (295, 120), (36, 70)):
            damaged = after.copy()
            damaged[3 * ((61 + 2 * y) * 800 + 81 + 2 * x)] ^= 255
            self.assertIsNone(focus.moved_lower(before, damaged))
        self.paint_title(after, True, 5, 16)
        self.paint_title(after, False, 7)
        self.assertIsNone(focus.moved_lower(before, after))

    def test_changed_title_blocks_prefix_and_command_tail(self):
        sent = []

        def wait(label, predicate):
            rgb = self.frame(True, len(sent), 65)
            self.paint_title(rgb, True, 5)
            self.assertFalse(predicate(rgb))
            self.paint_title(rgb, True, 7)
            return predicate(rgb)

        focus.enter(True, 'echo blue', slot=7, click=lambda x, y: None,
                    wait_frame=wait, keys=sent.append, locate=lambda *args: args[-1])
        self.assertEqual(sent, ['e', 'cho blue\n'])

    def test_only_current_target_echo_releases_tail_and_return(self):
        for lower, row, other in [(False, 25, 65), (True, 83, 43)]:
            sent = []
            target = (29 if lower else 9, row)

            def locate(rgb, word, pane, at):
                self.assertEqual((pane, at), (lower, target))
                self.assertEqual(word, 'AETHER-ZSH> p' if sent else 'AETHER-ZSH>')
                return at

            def wait_frame(label, predicate):
                self.assertEqual(sent, [] if label == 'raised' else ['p'])
                self.assertFalse(predicate(self.frame(not lower, len(sent), other)))
                if sent:
                    self.assertFalse(predicate(self.frame(lower, 1, row + 9)))
                    self.assertFalse(predicate(self.frame(lower, 0, row)))
                return predicate(self.frame(lower, len(sent), row))

            focus.enter(lower, 'print ok', click=lambda x, y: self.assertEqual(
                (x, y), (200, 208 if lower else 30)), wait_frame=wait_frame,
                keys=sent.append, locate=locate)
            self.assertEqual(sent, ['p', 'rint ok\n'])

    def test_workdir_prompt_requires_its_own_cursor_and_first_key(self):
        for lower, row in [(False, 25), (True, 65)]:
            sent = []
            target = (29 if lower else 9, row)

            def locate(rgb, word, pane, at):
                self.assertEqual((pane, at), (lower, target))
                self.assertEqual(word, '[/home] Zsh> /' if sent else '[/home] Zsh>')
                return at

            def wait_frame(label, predicate):
                self.assertFalse(predicate(self.frame(lower, len(sent), row)))
                return predicate(self.frame(lower, 1 + len(sent), row))

            focus.enter(lower, '/pkg/bytecount', click=lambda x, y: None,
                        wait_frame=wait_frame, keys=sent.append, locate=locate,
                        prompt=focus.WORKDIR_PROMPT)
            self.assertEqual(sent, ['/', 'pkg/bytecount\n'])

    def test_menu_waits_for_both_lower_corners(self):
        frame = self.frame(True, 0, 65)
        self.assertFalse(focus.ready_for_menu(frame))
        for x in (145, 27, 284):
            self.assertFalse(focus.ready_for_menu(frame))
            for dy, color in enumerate(('5f5f5f', 'ffffff', 'ffffff', 'bebebe')):
                offset = 3 * ((60 + 2 * (223 + dy)) * 800 + 80 + 2 * x)
                frame[offset:offset + 3] = bytes.fromhex(color)
        self.assertTrue(focus.ready_for_menu(frame))

    def test_quit_requires_all_letters_and_a_second_matching_frame(self):
        def frame_at(x, y):
            rgb = bytearray(bytes.fromhex('bebebe') * (800 * 600))
            for dy, row in enumerate(focus.QUIT_INK):
                line = b''.join((b'\0' if c == '#' else b'\xbe') * 6 for c in row)
                for sub in (0, 1):
                    start = 3 * ((60 + 2 * (y + dy) + sub) * 800 + 80 + 2 * x)
                    rgb[start:start + len(line)] = line
            return rgb

        pos = (173, 142)
        full = frame_at(*pos)
        self.assertEqual(focus.quit_item(full), pos)
        partial = full.copy()
        # Preserve the number and Quit but remove Fvwm.
        for y in range(142, 152):
            offset = 3 * ((60 + 2 * y) * 800 + 80 + 2 * (173 + 48))
            partial[offset:offset + 144] = b'\xbe' * 144
        self.assertIsNone(focus.quit_item(partial))
        self.assertIsNone(focus.quit_item(self.frame(True, 0, 65)))
        self.assertIsNone(focus.quit_item(bytes(1440000)))
        with self.assertRaises(ValueError):
            focus.quit_item(full[:-1])

        frames = iter([partial, full, partial, frame_at(170, 142), full, full])
        sent = []

        def wait(label, predicate):
            for rgb in frames:
                self.assertFalse(sent)
                if predicate(rgb):
                    return rgb
            self.fail('no stable Quit label')

        with self.assertRaises(ValueError):
            focus.activate_quit(lambda label, predicate: predicate(partial), sent.append)
        focus.activate_quit(wait, sent.append)
        self.assertEqual(sent, ['5'])
        self.assertEqual(list(frames), [])

    def test_partial_repaint_is_not_a_raise(self):
        cleared = bytes.fromhex('211e19') * (800 * 600)
        for lower in (False, True):
            self.assertFalse(focus.raised(cleared, lower))
            frame = self.frame(lower, 0, 65 if lower else 25)
            self.assertTrue(focus.raised(frame, lower))
            self.assertFalse(focus.raised(frame, not lower))
            y = 40 if lower else 183
            offset = 3 * ((60 + 2 * y) * 800 + 80 + 2 * 170)
            frame[offset:offset + 3] = bytes.fromhex('211e19')
            self.assertFalse(focus.raised(frame, lower))

    def test_unknown_frame_never_confirms_either_window(self):
        for lower in (False, True):
            self.assertFalse(focus.raised(bytes(1440000), lower))
            with self.assertRaises(ValueError):
                focus.raised(b'', lower)


class DesktopVm(unittest.TestCase):
    def test_completion_requires_every_stage(self):
        self.assertTrue(vm.observe(TRACE, complete=True))
        lines = TRACE.splitlines(keepends=True)
        for index, line in enumerate(lines):
            with self.subTest(line=line):
                self.assertFalse(vm.observe(b''.join(lines[:index])))
                with self.assertRaises(RuntimeError):
                    vm.observe(b''.join(lines[:index] + lines[index + 1:]), complete=True)
                with self.assertRaises(RuntimeError):
                    vm.observe(b''.join(lines[:index] + [line] + lines[index:]), complete=True)

    def test_live_workers_may_interleave(self):
        self.assertTrue(vm.observe(trace(reverse=True), complete=True))
        self.assertTrue(vm.observe(trace(65536, reverse=True), complete=True))
        # Ordinary stack stores can trigger COW on any current live generation.
        before = b'NATIVE VM cow slot=3 generation=1 page=10000000'
        extra = b'NATIVE VM cow slot=3 generation=1 page=800b000\n'
        self.assertTrue(vm.observe(TRACE.replace(before, extra + before), complete=True))
        with self.assertRaisesRegex(RuntimeError, 'duplicate COW'):
            vm.observe(TRACE.replace(before, extra * 2 + before), complete=True)

    def test_helpers_can_exit_while_thread_checks_are_running(self):
        lines = TRACE.splitlines(keepends=True)
        at = lines.index(b'NATIVE terminal slot=3 generation=2 kind=1 detail=0\n')
        pair = lines[at:at + 2]
        del lines[at:at + 2]
        before = lines.index(b'NATIVE observation slot=6 generation=0 offset=40 byte=209\n') + 1
        lines[before:before] = pair
        self.assertTrue(vm.observe(b''.join(lines), complete=True))
        # A replacement release is distinct from a normal terminal reclaim.
        at = lines.index(b'NATIVE VM exec slot=2 generation=3\n')
        premature = lines.pop(at)
        before = lines.index(b'NATIVE observation slot=6 generation=0 offset=32 byte=208\n')
        lines.insert(before, premature)
        with self.assertRaisesRegex(RuntimeError, 'replacement outside'):
            vm.observe(b''.join(lines), complete=True)

    def test_wrong_fault_copy_reclaim_and_failure_markers(self):
        for before, after in [(b'page=7810000', b'page=780f000'),
                              (b'byte=103', b'byte=229'),
                              (b'error=4', b'error=5'),
                              (b'free=12288', b'free=12287'),
                              (b'reserved=2047', b'reserved=2048'),
                              (b'shared=21', b'shared=20'),
                              (b'ranges=2', b'ranges=1'),
                              (b'fork slot=2 generation=2', b'fork slot=2 generation=1'),
                              (b'cow slot=2 generation=2', b'cow slot=2 generation=1'),
                              (b'slot=6 generation=0', b'slot=6 generation=1'),
                              (b'processes=8', b'processes=6'),
                              (b'threads=2', b'threads=1'),
                              (b'launch slot=2 generation=3', b'launch slot=2 generation=2'),
                              (b'exec slot=2 generation=3', b'exec slot=2 generation=2'),
                              (b'tid=32', b'tid=31'),
                              (b'page=10005000', b'page=10006000'),
                              (b'kind=1 detail=0', b'kind=1 detail=1'),
                              (b'PASS', b'PASS\nPANIC')]:
            with self.subTest(after=after), self.assertRaises(RuntimeError):
                vm.observe(TRACE.replace(before, after), complete=True)

    def test_compare_requires_capacity_growth_and_matching_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            small, large = Path(directory) / 'small', Path(directory) / 'large'
            candidate(small, 256, 12288)
            candidate(large, 512, 65536)
            vm.compare(small, large)
            more_workers = Path(directory) / 'more-workers'
            candidate(more_workers, 256, 12288, workers=19)
            with self.assertRaisesRegex(ValueError, 'worker budget'):
                vm.compare(more_workers, large)
            # A valid sealed run with no capacity increase still fails comparison.
            same = Path(directory) / 'same'
            candidate(same, 512, 12288)
            with self.assertRaisesRegex(ValueError, 'former memory ceiling'):
                vm.compare(small, same)
            same_small = Path(directory) / 'same-small'
            same_large = Path(directory) / 'same-large'
            candidate(same_small, 256, 65536)
            candidate(same_large, 512, 65536)
            with self.assertRaisesRegex(ValueError, 'process budget'):
                vm.compare(same_small, same_large)
            (large / 'native-c.bin').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'artifact changed'):
                vm.compare(small, large)

    def test_compare_rejects_tampered_or_unconsumed_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'candidate'
            candidate(root, 256, 12288)
            vm.read_result(root, 256)
            with self.assertRaises(ValueError):
                vm.read_result(root, 512)
            (root / 'serial.log').write_bytes(TRACE + b'extra')
            with self.assertRaisesRegex(ValueError, 'serial evidence changed'):
                vm.read_result(root, 256)
            (root / 'attempt.json').write_text('{"sha256":"different"}')
            with self.assertRaisesRegex(ValueError, 'successful sealed'):
                vm.read_result(root, 256)

    def test_cli_requires_ram_only_during_preparation(self):
        for args in (['--prepare', 'out'], ['--boot', 'out', '--sha256', '0' * 64, '--ram-mib', '256'],
                     ['--compare', 'small', 'large', '--ram-mib', '512']):
            with self.subTest(args=args), patch('sys.argv', ['vm'] + args), \
                 patch('sys.stderr'), self.assertRaises(SystemExit):
                vm.main()
        with patch('sys.argv', ['vm', '--prepare', 'out', '--ram-mib', '512']), \
             patch.object(vm, 'prepare') as prepare:
            vm.main()
            prepare.assert_called_once_with(Path('out'), 512)


class DesktopRuntimeVm(unittest.TestCase):
    def test_runtime_requires_all_observations_and_ordered_ownership(self):
        data = runtime_trace()
        self.assertTrue(vm.observe_runtime(data, complete=True))
        lines = data.splitlines(keepends=True)
        for index, line in enumerate(lines):
            with self.subTest(line=line):
                self.assertFalse(vm.observe_runtime(b''.join(lines[:index])))
                with self.assertRaises(RuntimeError):
                    vm.observe_runtime(b''.join(lines[:index] + lines[index + 1:]), complete=True)
                if not line.startswith(b'NATIVE VM fault '):
                    with self.assertRaises(RuntimeError):
                        vm.observe_runtime(b''.join(lines[:index] + [line] + lines[index:]), complete=True)

    def test_runtime_rejects_stale_failed_and_incomplete_evidence(self):
        data = runtime_trace()
        for before, after in [
            (b'free=0 deferred=0', b'free=1 deferred=0'),
            (b'copies=0', b'copies=1'),
            (b'kind=1 detail=0', b'kind=1 detail=1'),
            (b'free=12270', b'free=12269'),
            (b'free=12288', b'free=12287'),
            (b'tid=32', b'tid=31'),
            (b'page=10000000', b'page=800b000'),
            (b'slot=2 generation=1', b'slot=2 generation=2'),
            (b'byte=153', b'byte=151'),
            (b'byte=151', b'byte=220'),
            (b'RUNTIME PASS', b'VM PASS'),
            (b'RUNTIME PASS', b'RUNTIME PASS\nPANIC'),
        ]:
            with self.subTest(after=after), self.assertRaises(RuntimeError):
                vm.observe_runtime(data.replace(before, after), complete=True)

    def test_runtime_permits_repeated_faults_for_reused_anonymous_memory(self):
        data = runtime_trace()
        fault = b'NATIVE VM fault slot=2 page=10000000\n'
        self.assertTrue(vm.observe_runtime(data.replace(fault, fault * 2), complete=True))

    def test_runtime_seal_and_comparison_refuse_mixed_modes(self):
        with tempfile.TemporaryDirectory() as directory:
            small, large, old = (Path(directory) / name for name in ('small', 'large', 'old'))
            candidate(small, 256, 12288, runtime=True)
            candidate(large, 512, 32768, runtime=True)
            candidate(old, 512, 65536)
            # Runtime mode has no historical frame threshold.
            vm.compare(small, large)
            with self.assertRaisesRegex(ValueError, 'runtime modes'):
                vm.compare(small, old)
            vm.read_result(small, 256)

    def test_runtime_sdk_is_preparation_only(self):
        for args in (['--boot', 'out', '--sha256', '0' * 64, '--runtime-sdk', 'sdk'],
                     ['--compare', 'small', 'large', '--runtime-sdk', 'sdk']):
            with self.subTest(args=args), patch('sys.argv', ['vm'] + args), \
                 patch('sys.stderr'), self.assertRaises(SystemExit):
                vm.main()
        with patch('sys.argv', ['vm', '--prepare', 'out', '--ram-mib', '256',
                               '--runtime-sdk', 'sdk']), patch.object(vm, 'prepare') as prepare:
            vm.main()
            prepare.assert_called_once_with(Path('out'), 256, Path('sdk'))


    def test_preparation_seals_runtime_and_passes_sdk_to_builder(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / 'candidate'
            sdk = Path(directory) / 'sdk'
            sdk.mkdir()
            def fake_digest(path):
                if path.name == 'code.fd':
                    return vm.LOCK['firmware']['code']['unpacked_sha256']
                if path.name == 'vars-seed.fd':
                    return vm.LOCK['firmware']['vars']['unpacked_sha256']
                return 'a' * 64
            with patch.object(vm, 'verify'), patch.object(vm, 'versions', return_value={}), \
                 patch.object(vm, 'source_hashes', return_value={}), \
                 patch.object(vm, 'run_build') as run_build, \
                 patch.object(vm.shutil, 'copyfile'), patch.object(vm, 'digest', side_effect=fake_digest):
                vm.prepare(root, 256, sdk)
            record = json.loads((root / 'candidate.json').read_text())
            self.assertIs(record['runtime'], True)
            probe, kernel = run_build.call_args_list
            self.assertEqual(probe.args[0][-2:], ['--runtime-sdk', str(sdk.resolve())])
            self.assertIn('-Dnative-desktop-runtime-probe=true', kernel.args[0])
