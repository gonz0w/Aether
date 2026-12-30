# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for the isolated candidate. No guest or installed media."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import native_candidate as candidate


class Candidate(unittest.TestCase):
    def setUp(self):
        scratch = candidate.ROOT / 'zig-out'
        scratch.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    def test_native_preflight(self):
        candidate.candidate_runtime.build(self.work / 'runtime', host=True)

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
