# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for the isolated candidate. No guest or installed media."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import native_candidate as candidate


def check_drawing_history(failed, corrected):
    smoke = candidate.frozen.desktop_smoke
    events = [line for line in failed.splitlines() if line.startswith(
        (b'NATIVE terminal', b'NATIVE supervisor', b'AETHER NATIVE', b'AETHER PANIC:'))]
    candidate.require(events == [
        b'NATIVE terminal slot=0 generation=1 kind=1 detail=1',
        b'NATIVE supervisor result=2411 reclaimed=0',
        b'AETHER PANIC: native C profile rejected',
    ], 'unexpected original drawing outcome')
    smoke.verify_serial(corrected)


def replay_diskless(pair, first, replacement, second):
    """Check the two retained #246 attempts without changing #641 admission."""
    read = candidate.frozen.read
    original = json.loads(read(first / 'result.json', 65536,
        '7f285bdf4ba12466847819abcc64d7e329fa990bd96370ff42ccebd4637a3ad0'))
    correction = json.loads(read(second / 'result.json', 65536,
        'bcc61238351d4e5ef43c9425cf7727e84ccf0a11193618bf6c4566594cd93327'))
    before = json.loads(read(pair / 'receipt.json', 65536, original['receipt']))
    after = json.loads(read(replacement / 'receipt.json', 65536, correction['receipt']))
    drawing = after['drawing']
    candidate.require(after['previous_receipt'] == original['receipt']
                      and after['previous'] == before['profiles']['drawing']
                      and after['client'] == before['client']
                      and after['owner'] == candidate.frozen.DRAWING['desktop-owner.raw']
                      and after['control'] == candidate.frozen.DRAWING['Xvfb.elf']
                      and after['server'] != after['control']
                      and drawing['kernel'] == after['previous']['kernel']
                      and drawing['module'] != after['previous']['module']
                      and drawing['image'] == correction['hashes']['drawing/aether.iso'],
                      'drawing replacement history differs')
    for profile in ('files', 'drawing'):
        read(pair / (profile + '.iso'), 96 * 1024 * 1024, before['profiles'][profile]['image'])
    read(replacement / 'drawing.iso', 96 * 1024 * 1024, drawing['image'])
    files = 'files/native-serial.log'
    log = 'drawing/native-serial.log'
    raw = read(first / files, 65536, original['sha256'][files])
    candidate.frozen.fileio_batch.check_serial(raw.decode('ascii').splitlines())
    check_drawing_history(read(first / log, 65536, original['sha256'][log]),
                          read(second / log, 65536, correction['hashes'][log]))
    return before['profiles']['files']['image'], after['previous']['image'], drawing['image']


class Candidate(unittest.TestCase):
    def setUp(self):
        scratch = candidate.ROOT / 'zig-out'
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def test_native_preflight(self):
        candidate.candidate_runtime.build(self.work / 'runtime', host=True)

    def test_drawing_history_preserves_the_exact_failure_before_success(self):
        smoke = candidate.frozen.desktop_smoke
        passed = b'\n'.join((smoke.CLIENT, smoke.SERVER, smoke.RESULT, smoke.MARKER))
        failed = (b'NATIVE terminal slot=0 generation=1 kind=1 detail=1\n'
                  b'NATIVE supervisor result=2411 reclaimed=0\n'
                  b'AETHER PANIC: native C profile rejected\n')
        check_drawing_history(failed, passed)
        for wrong in (b'', passed, failed + smoke.MARKER, failed.replace(b'2411', b'100')):
            with self.subTest(original=wrong), self.assertRaisesRegex(ValueError, 'original drawing'):
                check_drawing_history(wrong, passed)
        with self.assertRaises(ValueError):
            check_drawing_history(failed, failed)

    def test_diskless_replay_rejects_an_unpinned_attempt(self):
        (self.work / 'result.json').write_bytes(b'{}')
        with self.assertRaisesRegex(ValueError, 'identity drift result'):
            replay_diskless(self.work, self.work, self.work, self.work)

    def test_pressure_through_owner(self):
        links = []
        for src in (candidate.SOCKET / 'socket-libc.c', candidate.SOCKET / 'wire.c',
                    candidate.ROOT / 'tests/candidate_client.c'):
            obj = self.work / (src.name + '.o')
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-DAESP_HOST_TEST', '-I', candidate.SOCKET, '-c', src, '-o', obj],
                           timeout=30, check=True)
            links.extend(['-C', 'link-arg=' + str(obj)])
        test = self.work / 'pair'
        subprocess.run(['rustc', '+1.98.0', '--edition=2024', candidate.SOCKET / 'bridge.rs',
                        *links, '-o', test], timeout=60, check=True)
        self.assertEqual(subprocess.check_output([test], timeout=10),
                         b'libc connected-pair host checks passed\n')

    def test_review_pin_rejects_swapped_or_replaced_images(self):
        files, drawing = self.work / 'files.iso', self.work / 'drawing.iso'
        files.write_bytes(b'file')
        drawing.write_bytes(b'draw')
        profiles = {p.stem: dict(image=candidate.frozen.peers.digest(p)) for p in (files, drawing)}
        receipt = self.work / 'receipt.json'
        receipt.write_text(json.dumps(dict(schema='r1-native-candidate-v1',
                            checkpoint=candidate.RECEIPT, guest='not-run',
                            qualified=False, profiles=profiles)))
        pin = candidate.frozen.peers.digest(receipt)
        candidate.verify(self.work, pin)
        files.write_bytes(b'draw')
        with self.assertRaisesRegex(ValueError, 'identity drift files'):
            candidate.verify(self.work, pin)
        receipt.write_text('{}')
        with self.assertRaisesRegex(ValueError, 'identity drift receipt'):
            candidate.verify(self.work, pin)

    def test_refuse_missing_checkpoint_and_occupied_output(self):
        with self.assertRaisesRegex(ValueError, 'regular file receipt'):
            candidate.inputs(self.work)
        occupied = self.work.with_name('native-r1-' + self.work.name)
        occupied.mkdir()
        self.addCleanup(occupied.rmdir)
        with self.assertRaises(FileExistsError):
            candidate.build(self.work, self.work, self.work, self.work, occupied)
