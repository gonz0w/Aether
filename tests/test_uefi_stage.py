# SPDX-License-Identifier: BSD-2-Clause
"""Bounded EFI writes and failure handling over disposable host files."""
import contextlib
import fcntl
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import uefi_reconcile as recovery
import uefi_stage as stage

START = 1024
SIZE = 4096
DISK_BYTES = 7168
CHUNK = 1024


class FaultStream:
    """Forward file operations while recording or damaging one host operation."""
    def __init__(self, stream, fault=None):
        self.stream = stream
        self.fault = fault
        self.writes = []
        self.read_fault = False

    def seek(self, offset, whence=0):
        return self.stream.seek(offset, whence)

    def read(self, count=-1):
        data = self.stream.read(count)
        if not self.read_fault and data:
            if self.fault == 'short-read' or self.fault == 'readback' and self.writes:
                self.read_fault = True
                return data[:-1] if self.fault == 'short-read' else bytes([data[0] ^ 1]) + data[1:]
        return data

    def write(self, data):
        at = self.stream.seek(0, 1)
        self.writes.append((at, len(data)))
        if self.fault == 'interrupt' and len(self.writes) == 2:
            raise OSError('Interrupted host write')
        if self.fault == 'short-write':
            return self.stream.write(data[:-1])
        result = self.stream.write(data)
        if self.fault == 'protected-change' and len(self.writes) == 1:
            end = self.stream.seek(0, 1)
            self.stream.seek(0)
            self.stream.write(b'X')
            self.stream.seek(end)
        return result

    def flush(self):
        return self.stream.flush()

    def fileno(self):
        return self.stream.fileno()


class UefiStage(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(stage, START=START, SIZE=SIZE,
                                        DISK_BYTES=DISK_BYTES, CHUNK=CHUNK))
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.before = b'G' * START + bytes(SIZE) + b'Z' * (DISK_BYTES - START - SIZE)
        self.payload = bytes(n % 251 + 1 for n in range(SIZE))
        self.pin = hashlib.sha256(self.payload).hexdigest()
        self.disk_path = self.root / 'disk'
        self.preview_path = self.root / 'preview'
        self.disk_path.write_bytes(self.before)
        self.preview_path.write_bytes(self.payload)

    def streams(self, disk_fault=None, preview_fault=None):
        disk = self.enterContext(self.disk_path.open('r+b', buffering=0))
        preview = self.enterContext(self.preview_path.open('rb', buffering=0))
        return FaultStream(disk, disk_fault), FaultStream(preview, preview_fault)

    def assert_partition_writes(self, disk):
        for at, length in disk.writes:
            self.assertGreaterEqual(at, START)
            self.assertGreater(length, 0)
            self.assertLessEqual(at + length, START + SIZE)

    def test_complete_readback_preserves_every_protected_byte_and_rejects_replay(self):
        disk, preview = self.streams()
        protected = stage.apply(disk, preview, self.pin)
        self.assertEqual(protected, hashlib.sha256(self.before[:START] + self.before[START + SIZE:]).hexdigest())
        self.assertEqual(self.disk_path.read_bytes(),
                         self.before[:START] + self.payload + self.before[START + SIZE:])
        self.assert_partition_writes(disk)
        self.assertEqual(disk.writes[-1], (START, 512))
        self.assertTrue(all(at >= START + 512 for at, _ in disk.writes[:-1]))
        writes = disk.writes.copy()
        with self.assertRaises(ValueError):
            stage.apply(disk, preview, self.pin)
        self.assertEqual(disk.writes, writes)

    def test_wrong_digest_and_nonblank_partition_never_write(self):
        for nonblank in (False, True):
            with self.subTest(nonblank=nonblank):
                self.disk_path.write_bytes(self.before if not nonblank else
                                           self.before[:START] + b'X' + self.before[START + 1:])
                original = self.disk_path.read_bytes()
                disk, preview = self.streams()
                with self.assertRaises(ValueError):
                    stage.apply(disk, preview, self.pin if nonblank else '0' * 64)
                self.assertFalse(disk.writes)
                self.assertEqual(self.disk_path.read_bytes(), original)

    def test_short_input_reads_never_write(self):
        for which in ('disk', 'preview'):
            with self.subTest(which=which):
                disk, preview = self.streams('short-read' if which == 'disk' else None,
                                             'short-read' if which == 'preview' else None)
                with self.assertRaises((ValueError, OSError)):
                    stage.apply(disk, preview, self.pin)
                self.assertFalse(disk.writes)
                self.assertEqual(self.disk_path.read_bytes(), self.before)

    def test_short_or_interrupted_write_leaves_primary_sector_blank(self):
        for fault in ('short-write', 'interrupt'):
            with self.subTest(fault=fault):
                self.disk_path.write_bytes(self.before)
                disk, preview = self.streams(fault)
                with self.assertRaises((ValueError, OSError)):
                    stage.apply(disk, preview, self.pin)
                self.assert_partition_writes(disk)
                after = self.disk_path.read_bytes()
                self.assertEqual(after[:START + 512], self.before[:START + 512])
                self.assertEqual(after[START + SIZE:], self.before[START + SIZE:])

    def test_readback_damage_and_protected_changes_cannot_succeed(self):
        for fault in ('readback', 'protected-change'):
            with self.subTest(fault=fault):
                self.disk_path.write_bytes(self.before)
                disk, preview = self.streams(fault)
                with self.assertRaises((ValueError, OSError)):
                    stage.apply(disk, preview, self.pin)
                self.assertTrue(disk.writes)
                self.assert_partition_writes(disk)

    def test_failed_flush_cannot_succeed(self):
        disk, preview = self.streams()
        with patch.object(stage.os, 'fsync', side_effect=OSError('Flush failed')) as sync:
            with self.assertRaises(OSError):
                stage.apply(disk, preview, self.pin)
        self.assertTrue(sync.called)
        self.assertTrue(disk.writes)
        self.assert_partition_writes(disk)


class StoppedMedia(unittest.TestCase):
    def chain(self, root, records, guids):
        for folder in ('run', 'cold-run'):
            (root / folder).mkdir()
            stage.save(root / folder / 'stop.json', dict(stopped=True, qemu_exit=0))

        def save(name, data):
            path = root / name
            stage.save(path, data)
            return stage.roots.digest(path)

        plan = stage.partition.make_plan(records, 71, guids, readonly=True)
        (root / 'cold-plan.bin').write_bytes(plan)
        plan_pin = hashlib.sha256(plan).hexdigest()
        installation = dict(record_sha256='3' * 64, manifest_sha256='4' * 64,
                            first_boot_sha256='5' * 64, payload_bytes=500)
        common = dict(gpt_guids=guids.hex(), pool_guid=73, leaf_guid=74, installation=installation)
        selected = dict(common, installed=dict(backing=records[2][0]), esp_first_lba=2048,
                        esp_bytes=stage.SIZE, runtime='installed', schema='aether-esp-installed-v1')
        creation = dict(common, success=True, role='root-create', cleanup_phases=7, after=records,
                        installation_state='published', first_boot_state='staged')
        exported = dict(stopped=True, state='protected media unchanged; launch stopped',
                        after=records, protected_sha256='6' * 64)
        review = dict(creation_receipt_sha256=save('run/result.json', creation),
                      reconciliation_sha256=save('run/reconcile.json', exported),
                      role='root-read', iso_sha256=records[0][4], installation=installation,
                      plan_sha256=plan_pin, records=records)
        final = dict(stopped=True, state='all media unchanged; launch stopped',
                     after=records, before=records, plan_sha256=plan_pin)
        save('cold-run/reconcile.json', final)
        cold = dict(common, success=True, role='root-read', cleanup_phases=7, after=records,
                    installation_state='verified', first_boot_state='prepared', plan_sha256=plan_pin,
                    iso_sha256=records[0][4], review_sha256=save('cold-review.json', review))
        pin = save('cold-run/result.json', cold)
        return pin, selected, plan

    def test_exact_receipt_chain_and_denials(self):
        from test_storage_partition import sample_inputs
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        records, guids = sample_inputs()
        pin, selected, plan = self.chain(root, records, guids)
        installation = selected['installation']
        self.assertEqual(stage.admission(root, pin, selected), (records[2], plan))
        for change in (dict(runtime='development'), dict(installed=dict(backing=34)),
                       dict(pool_guid=99), dict(leaf_guid=99), dict(esp_first_lba=2047),
                       dict(installation={**installation, 'record_sha256': '0' * 64})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                stage.admission(root, pin, {**selected, **change})
        with self.assertRaises(ValueError):
            stage.admission(root, '0' * 64, selected)
        (root / 'cold-run/stop.json').write_text(json.dumps(dict(stopped=False, qemu_exit=0)))
        with self.assertRaises(ValueError):
            stage.admission(root, pin, selected)

    def interrupted(self, fault):
        from test_storage_partition import sample_inputs
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(stage, 'ROOT', root))
        media = root / 'userland/build/media'
        media.mkdir(mode=0o700, parents=True)
        records, guids = sample_inputs()
        path = media / 'blank.raw'
        with path.open('x+b') as disk:
            disk.truncate(stage.DISK_BYTES)
            metadata = stage.gpt.metadata(guids)
            for i, lba in enumerate(stage.gpt.WRITE_LBAS):
                disk.seek(lba * 512)
                disk.write(metadata[i * 512:i * 512 + 512])
            disk.seek(stage.START + stage.SIZE)
            disk.write(b'protected root bytes')
            disk.flush()
            records[2] = stage.inventory.observe([disk])[0]
        pin, selected, _ = self.chain(media, records, guids)
        raw = (json.dumps(selected, sort_keys=True, separators=(',', ':')) + '\n').encode()
        selection = hashlib.sha256(raw).hexdigest()
        stage.save(media / 'inspection.json', dict(selection=selected, selection_sha256=selection))
        preview = root / 'preview'
        with preview.open('xb') as stream:
            stream.truncate(stage.SIZE)
            stream.write(b'primary')
            stream.seek(512)
            stream.write(b'body')
        digest = stage.roots.digest(preview)
        args = (media, pin, selected, selection, preview, digest)
        write = stage.write_at

        def interrupt(stream, offset, data):
            if fault == 'blank' or offset == 0:
                raise InterruptedError('Interrupted stage')
            write(stream, offset, data)

        failure = (patch.object(stage.os, 'rename', side_effect=InterruptedError('Lost publication'))
                   if fault == 'complete' else patch.object(stage, 'write_at', side_effect=interrupt))
        with failure, self.assertRaises(InterruptedError):
            stage.stage(*args)
        return args

    def test_interrupted_before_first_write(self):
        self.check_interruption('blank', 'blank')

    def test_interrupted_before_primary_sector(self):
        self.check_interruption('body', 'partial or different')

    def test_interrupted_before_publication(self):
        self.check_interruption('complete', 'matches preview')

    def check_interruption(self, fault, state):
        args = self.interrupted(fault)
        media, cold, _, selection, preview, digest = args
        disk = media / 'blank.raw'
        before = stage.roots.digest(disk)
        attempt = media / 'esp-stage/attempt.json'
        original = attempt.read_bytes()
        with disk.open('rb') as stream:
            stream.seek(stage.START)
            self.assertEqual(stream.read(7), b'primary' if fault == 'complete' else bytes(7))
            stream.seek(stage.START + 512)
            self.assertEqual(stream.read(4), bytes(4) if fault == 'blank' else b'body')
        with self.assertRaises((FileExistsError, ValueError)):
            stage.stage(*args)
        preview.unlink()
        output, errors = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(errors):
            status = recovery.main(['--media', str(media), '--cold-receipt-sha256', cold,
                                    '--selection-sha256', selection, '--preview-sha256', digest])
        self.assertEqual(status, 0, errors.getvalue())
        report = json.loads(output.getvalue())
        self.assertEqual(report['efi'], state)
        self.assertEqual(report['disk_sha256'], before)
        self.assertFalse(report['boot_allowed'])
        self.assertFalse(report['retry_allowed'])
        self.assertIn('detached', errors.getvalue())
        self.assertEqual(attempt.read_bytes(), original)
        self.assertFalse((media / 'esp-stage/result.json').exists())
        self.assertEqual(stage.roots.digest(disk), before)

    def test_reconcile_requires_exact_evidence_and_unchanged_protected_bytes(self):
        media, cold, _, selection, _, digest = self.interrupted('blank')
        for pins in [('0' * 64, selection, digest), (cold, '0' * 64, digest), (cold, selection, '0' * 64)]:
            with self.subTest(pins=pins), self.assertRaises(ValueError):
                recovery.inspect(media, *pins)
        disk = media / 'blank.raw'

        def inspect():
            return recovery.inspect(media, cold, selection, digest)

        with disk.open('r+b') as stream:
            stream.seek(stage.START + stage.SIZE)
            stream.write(b'X')
            stream.flush()
            with self.assertRaisesRegex(ValueError, 'outside'):
                inspect()
            stream.seek(stage.START + stage.SIZE)
            stream.write(b'p')
            stream.seek(0)
            stream.write(b'X')
            stream.flush()
            with self.assertRaisesRegex(ValueError, 'GPT'):
                inspect()
            stream.seek(0)
            stream.write(bytes(1))
        disk.rename(media / 'retired')
        with disk.open('xb') as replacement:
            replacement.truncate(stage.DISK_BYTES)
        with self.assertRaisesRegex(recovery.Blocked, 'backing'):
            inspect()
        disk.unlink()
        (media / 'retired').rename(disk)
        result = media / 'esp-stage/result.json'
        result.touch()
        with self.assertRaisesRegex(recovery.Blocked, 'published result'):
            inspect()
        result.unlink()
        (media / 'installed-run').mkdir()
        with self.assertRaisesRegex(recovery.Blocked, 'installed boot'):
            inspect()
        (media / 'installed-run').rmdir()
        attempt = media / 'esp-stage/attempt.json'
        attempt.unlink()
        with self.assertRaises(FileNotFoundError):
            inspect()
        attempt.write_text('{}')
        with self.assertRaisesRegex(recovery.Blocked, 'attempt differs'):
            inspect()

    def test_reconcile_refuses_change_during_scan(self):
        media, cold, _, selection, _, digest = self.interrupted('blank')
        scan = recovery.scan

        def replace_after_scan(*args):
            report = scan(*args)
            (media / 'blank.raw').rename(media / 'retired')
            (media / 'blank.raw').touch()
            return report

        with patch.object(recovery, 'scan', replace_after_scan):
            with self.assertRaisesRegex(recovery.Blocked, 'changed during'):
                recovery.inspect(media, cold, selection, digest)

    def test_reconcile_refuses_a_live_writer(self):
        media, cold, _, selection, _, digest = self.interrupted('blank')
        with (media / 'blank.raw').open('r+b') as disk:
            fcntl.lockf(disk, fcntl.LOCK_EX | fcntl.LOCK_NB, 1)
            result = subprocess.run([sys.executable, '-B', '-c',
                'import sys; from pathlib import Path; import uefi_stage, uefi_reconcile; '
                'uefi_stage.ROOT = Path(sys.argv[1]); raise SystemExit(uefi_reconcile.main(sys.argv[2:]))',
                str(stage.ROOT), '--media', str(media), '--cold-receipt-sha256', cold,
                '--selection-sha256', selection, '--preview-sha256', digest],
                cwd=ROOT / 'scripts', capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(b'busy', result.stderr)
        self.assertEqual(result.stdout, b'')

    def test_failed_attempt_consumes_grant_even_if_disk_is_unchanged(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        media = root / 'userland/build/media'
        media.mkdir(parents=True, mode=0o700)
        (media / 'blank.raw').write_bytes(bytes(4096))
        preview = root / 'preview'
        preview.write_bytes(b'test')
        with (media / 'blank.raw').open('rb') as stream:
            before = stage.inventory.observe([stream])[0]
        with patch.object(stage, 'ROOT', root), patch.object(stage, 'admission', return_value=(before, b'')), \
                patch.object(stage.partition, 'verify_metadata'), \
                patch.object(stage, 'apply', side_effect=OSError('Lost write completion')) as apply:
            args = (media, 'cold', {}, 'selection', preview, 'preview')
            with self.assertRaisesRegex(OSError, 'Lost write completion'):
                stage.stage(*args)
            with self.assertRaises(FileExistsError):
                stage.stage(*args)
            apply.assert_called_once()
            self.assertFalse((media / 'esp-stage/result.json').exists())


if __name__ == '__main__':
    unittest.main()
