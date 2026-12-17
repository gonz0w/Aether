# SPDX-License-Identifier: BSD-2-Clause
"""Check sealed removal evidence and single-use stopped-disk continuation."""
import hashlib
import io
import json
from pathlib import Path
import runpy
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from test_package_import_run import HOST, image
import openzfs_namespace as namespace
import removal_request

RUN = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/run-package-removal.py'))
recipe = RUN['trial'].recipe
PIN = 'b' * 64


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def request(start, end):
    return (b'AERM0001' + bytes.fromhex(removal_request.RECORD) + b'a' * 32
            + (bytes.fromhex(PIN) if start else bytes(32)) + bytes([start, end]))


def sealed(raw):
    return dict(image('import'), role='removal', mode='native-package-removal-v1',
                removal_request_sha256=digest(raw), removal_from=raw[-2], removal_to=raw[-1])


def uart(raw):
    return (b'NATIVE terminal slot=0 generation=1 kind=1 detail=0\n'
            b'NATIVE CLEANUP v=1 slot=0 generation=1 phase=7 reclaimed=1\n'
            + f'AETHER REMOVAL v=1 request={digest(raw)} pin={PIN} checkpoint={raw[-1]} requests=230\n'.encode()
            + b'NATIVE init halted ticks=42 idle=2 reclaimed=1\nAETHER NATIVE BLOCK PASS\n')


class RemovalRun(unittest.TestCase):
    def observe(self, raw, *, changed=None, transport=HOST, stage='remove-01'):
        req = request(*RUN['transition'](stage))
        return RUN['observe'](raw, transport, 'removal', image_record=changed or sealed(req), request=req, stage=stage)

    def test_unconfirmed_guest_result_warns_against_replay(self):
        argv = ['run-package-removal.py', 'remove-01', 'session', '--image', 'image',
                '--image-report-sha256', PIN, '--qemu', 'qemu', '--firmware', 'firmware',
                '--request', 'request', '--request-sha256', PIN]
        with patch('sys.argv', argv), patch('sys.stderr', new_callable=io.StringIO) as err, \
                patch('sys.stdout', new_callable=io.StringIO) as out, \
                patch.object(removal_request, 'read', return_value=request(0, 1)), \
                patch.object(RUN['trial'], 'run', side_effect=ValueError('lost\nreply')), \
                self.assertRaises(SystemExit) as stopped:
            RUN['main']()
        self.assertEqual(stopped.exception.code, 1)
        self.assertEqual(out.getvalue(), '')
        self.assertIn(r'lost\nreply', err.getvalue())
        self.assertIn('are unknown. Preserve the disk', err.getvalue())
        self.assertIn('Do not retry.', err.getvalue())

    def test_all_checkpoints_require_exact_sealed_request_and_result(self):
        for stage in RUN['STAGES']:
            req = request(*RUN['transition'](stage))
            result = self.observe(uart(req), stage=stage)
            self.assertEqual(result['checkpoint'], req[-1])
            self.assertEqual(result['intent_sha256'], PIN)
            for changed in (dict(sealed(req), role='import'), dict(sealed(req), mode='other'),
                            dict(sealed(req), removal_request_sha256='f'*64),
                            dict(sealed(req), removal_from=False)):
                with self.assertRaises(ValueError):
                    self.observe(uart(req), changed=changed, stage=stage)

    def test_rejects_wrong_pin_request_cleanup_and_ordering(self):
        raw = uart(request(0, 1))
        row = raw.splitlines(keepends=True)[2]
        for bad in (raw + row, raw.replace(PIN.encode(), b'0'*64),
                    raw.replace(b'checkpoint=1', b'checkpoint=2'),
                    raw.replace(b'requests=230', b'requests=8193'),
                    raw.replace(b'generation=1 kind=1', b'generation=2 kind=1'),
                    raw.replace(b'reclaimed=1', b'reclaimed=2'),
                    row + raw.replace(row, b''), raw + b'AETHER IMPORT OWNER\n'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.observe(bad)
        with self.assertRaises(ValueError):
            self.observe(raw, transport=dict(HOST, group_absent=False))
        req = request(1, 2)
        with self.assertRaises(ValueError):
            self.observe(uart(req).replace(PIN.encode(), b'c'*64), stage='remove-02')

    def setup_session(self, root):
        disk = root / 'native-namespace.raw'
        disk.write_bytes(bytes([165])*4096 + b'installed state' + bytes([165])*4096)
        previous = root / 'reboot-import-run'
        previous.mkdir()
        receipt = dict(status='passed', role='import-run', transport=HOST,
                       disk_identity=recipe.identity(disk), disk_after=dict(sha256=digest(disk.read_bytes())),
                       observed=dict(role='import-run', export='confirmed',
                           input_set_sha256=image('import')['package_import']['input_set_sha256']))
        (previous / 'result.json').write_text(json.dumps(receipt))
        return disk

    def prepare(self, root, name):
        req = request(*RUN['transition'](name))
        path = root / ('sealed-' + name)
        path.write_bytes(req)
        stage = root / name
        stage.mkdir()
        args = SimpleNamespace(request=path, request_sha256=digest(req), stage=name)
        return RUN['prepare_media'](args, root, stage, sealed(req))

    def test_complete_chain_survives_build_output_removal_and_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(namespace, 'FIXTURE_BYTES', len(b'installed state')):
            root = Path(temp).resolve()
            disk = self.setup_session(root)
            for name in RUN['STAGES']:
                target, before = self.prepare(root, name)
                self.assertEqual(target, disk)
                req = request(*RUN['transition'](name))
                observed = self.observe(uart(req), stage=name)
                result = dict(status='passed', role='removal', transport=HOST, observed=observed,
                              disk_identity=recipe.identity(disk), disk_before=before,
                              disk_after=dict(sha256=digest(disk.read_bytes())))
                (root / name / 'result.json').write_text(json.dumps(result))
                (root / ('sealed-' + name)).unlink()
            with self.assertRaises(FileExistsError):
                self.prepare(root, 'remove-01')

    def test_initial_admission_rejects_changed_media_failed_stop_and_later_attempt(self):
        for kind in ('changed-media', 'failed-stop', 'later-attempt'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp, \
                    patch.object(namespace, 'FIXTURE_BYTES', len(b'installed state')):
                root = Path(temp).resolve()
                disk = self.setup_session(root)
                path = root / 'reboot-import-run/result.json'
                if kind == 'changed-media':
                    disk.write_bytes(disk.read_bytes().replace(b'installed', b'corrupted'))
                elif kind == 'failed-stop':
                    previous = json.loads(path.read_text())
                    previous['transport'] = dict(HOST, host_stop_confirmed=False)
                    path.write_text(json.dumps(previous))
                else:
                    (root / 'remove-02').mkdir()
                with self.assertRaises(ValueError):
                    self.prepare(root, 'remove-01')

    def test_recovery_refuses_missing_failed_changed_or_different_operation(self):
        for kind in ('missing', 'failed', 'parent', 'request', 'operation'):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp, \
                    patch.object(namespace, 'FIXTURE_BYTES', len(b'installed state')):
                root = Path(temp).resolve()
                disk = self.setup_session(root)
                _, before = self.prepare(root, 'remove-01')
                observed = self.observe(uart(request(0, 1)))
                result = dict(status='passed', role='removal', transport=HOST, observed=observed,
                              disk_identity=recipe.identity(disk), disk_before=before,
                              disk_after=dict(sha256=digest(disk.read_bytes())))
                if kind == 'failed':
                    result['status'] = 'failed'
                elif kind == 'parent':
                    result['disk_before']['parent_result_sha256'] = 'c'*64
                elif kind == 'operation':
                    result['observed']['operation'] = 'c'*64
                elif kind == 'request':
                    (root / 'remove-01/request.bin').write_bytes(request(0, 1).replace(b'a'*32, b'c'*32))
                if kind != 'missing':
                    (root / 'remove-01/result.json').write_text(json.dumps(result))
                with self.assertRaises((ValueError, OSError)):
                    self.prepare(root, 'remove-02')


if __name__ == '__main__':
    unittest.main()
