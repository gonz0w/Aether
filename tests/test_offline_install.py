# SPDX-License-Identifier: BSD-2-Clause
"""Same-target offline handoffs with synthetic boot media and guest doubles."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import offline_install as install
import storage_inventory as inventory
import storage_gpt as gpt
import storage_roots as roots


class OfflineInstall(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        self.media = Path(temp).resolve() / 'media'
        self.pin = 'b' * 64
        seed = b'seed'
        self.enterContext(patch.object(inventory, 'FIXTURE_BYTES', len(seed)))
        self.enterContext(patch.object(inventory, 'FIXTURE_IMAGE_SHA256', hashlib.sha256(seed).hexdigest()))
        self.enterContext(patch.object(inventory, 'prepare_fixture',
                                      lambda out, archive: (out / 'namespace-pool.img').write_bytes(seed)))

        def build(out, **options):
            (out / 'image').mkdir(parents=True)
            (out / 'image/aether.iso').write_bytes((b'G' if options.get('gpt') else b'I') * 2048)

        self.enterContext(patch.object(install.native, 'prepare', side_effect=build))
        self.boot = self.enterContext(patch.object(install.native, 'boot', side_effect=self.guest))
        iso = Path(temp) / 'aether.iso'
        iso.write_bytes(b'R' * 2048)
        roots.save_json(iso.parent / 'root.json', dict(
            role='root-create', pool_guid=0, leaf_guid=0, iso_sha256=roots.digest(iso),
            installation=dict(record_sha256=self.pin, manifest_sha256='a' * 64,
                              payload_bytes=7000000, first_boot_sha256='c' * 64)))
        install.prepare(self.media, iso, self.pin)
        self.review = roots.digest(self.media / 'review-install.json')
        self.disk = self.media / 'blank.raw'
        self.target = f'{inventory.identity(self.disk.stat())[0]:016x}'

    def guest(self, expected, live, *, out, iso, media, fds, **options):
        self.assertFalse(live)
        self.assertEqual(roots.digest(iso), expected)
        acts = ['inventory', 'cancel']
        if 'gpt' in options:
            acts = ['inspect', 'preview', 'apply', 'inspect', 'close']
            with self.disk.open('r+b') as disk:
                for i, lba in enumerate(gpt.WRITE_LBAS):
                    disk.seek(lba * 512)
                    disk.write(options['gpt'][168 + i * 512:168 + (i + 1) * 512])
        else:
            self.assertFalse(any('claim' in arg for arg in media))
        roots.save_json(out / 'stop.json', dict(qemu_exit=0, iso_sha256=expected,
                                                actions=list(enumerate(acts))))
        (out / 'serial.log').write_bytes(b'checked by guest double')

    def observe(self):
        install.observe(self.media, self.review)
        return roots.digest(self.media / 'observed.json')

    def test_unknown_schemas_never_authorize_a_guest(self):
        review = self.media / 'review-install.json'
        original = review.read_bytes()
        review.chmod(0o600)
        review.write_bytes(original.replace(install.REVIEW.encode(), b'wrong-version'))
        with self.assertRaisesRegex(ValueError, 'review'):
            install.observe(self.media, roots.digest(review))
        self.boot.assert_not_called()
        review.write_bytes(original)
        self.observe()
        observed = self.media / 'observed.json'
        observed.chmod(0o600)
        observed.write_bytes(observed.read_bytes().replace(install.OBSERVED.encode(), b'wrong-version'))
        with self.assertRaisesRegex(ValueError, 'observation'):
            install.apply(self.media, roots.digest(observed), self.target)
        self.assertEqual(self.boot.call_count, 1)

    def test_same_target_through_creation_plan_and_no_replay(self):
        original = self.disk.stat().st_ino
        receipt = self.observe()
        with self.assertRaises(FileExistsError):
            self.observe()
        for target, pin in [('0' * 16, receipt), (self.target, 'a' * 64)]:
            with self.assertRaises(ValueError):
                install.apply(self.media, pin, target)
        self.assertEqual(self.boot.call_count, 1)
        install.apply(self.media, receipt, self.target)
        with self.assertRaises((ValueError, FileExistsError)):
            install.apply(self.media, receipt, self.target)
        self.assertEqual(self.boot.call_count, 2)
        self.assertEqual(original, self.disk.stat().st_ino)
        self.assertEqual((self.media / 'plan.bin').read_bytes()[120:168],
                         (self.media / 'gpt/guids.bin').read_bytes())
        planned = roots.checked_json(self.media / 'review.json')
        self.assertEqual(planned['records'][2][0], int(self.target, 16))
        self.assertEqual(planned['installation']['record_sha256'], self.pin)

    def test_cannot_skip_inventory_or_confirm_protected_backing(self):
        with self.assertRaises((OSError, ValueError)):
            install.apply(self.media, self.review, self.target)
        self.boot.assert_not_called()
        receipt = self.observe()
        for p in ('namespace-pool.img', 'inventory/image/aether.iso', 'gpt/image/aether.iso'):
            key = inventory.identity((self.media / p).stat())[0]
            with self.assertRaises(ValueError):
                install.apply(self.media, receipt, f'{key:016x}')
        self.assertEqual(self.boot.call_count, 1)
        self.assertFalse((self.media / 'gpt/run').exists())

    def test_stale_blank_replacement_never_reaches_guest(self):
        receipt = self.observe()
        self.disk.rename(self.media / 'reviewed')
        with self.disk.open('xb') as disk:
            disk.truncate(gpt.DISK_BYTES)
        with self.assertRaises(ValueError):
            install.apply(self.media, receipt, self.target)
        self.assertEqual(self.boot.call_count, 1)
        self.assertFalse((self.media / 'review.json').exists())

    def test_no_eligible_disk(self):
        with self.disk.open('r+b') as disk:
            disk.write(b'occupied')
        with self.assertRaises(ValueError):
            self.observe()
        self.boot.assert_not_called()
        self.assertFalse((self.media / 'observed.json').exists())

    def test_altered_transcript_or_launch_inputs_deny_writes(self):
        receipt = self.observe()
        for name in ('inventory/forward/serial.log', 'gpt/plan.bin', 'image/root.json'):
            path = self.media / name
            original = path.read_bytes()
            path.chmod(0o600)
            path.write_bytes(original + b'!')
            with self.subTest(name=name), self.assertRaises(ValueError):
                install.apply(self.media, receipt, self.target)
            path.write_bytes(original)
        self.assertEqual(self.boot.call_count, 1)
        self.assertFalse((self.media / 'gpt/run').exists())

    def test_replaced_after_gpt_cannot_enter_creation_plan(self):
        receipt = self.observe()
        view = roots.view

        def replaced(root, **kwargs):
            records = view(root, **kwargs)
            records[2][0] ^= 1
            return records

        with patch.object(roots, 'view', side_effect=replaced), self.assertRaisesRegex(ValueError, 'handoff'):
            install.apply(self.media, receipt, self.target)
        self.assertFalse((self.media / 'review.json').exists())

    def test_denied_claim_cannot_replay(self):
        receipt = self.observe()
        with patch.object(gpt.claim, 'lock_target', side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                install.apply(self.media, receipt, self.target)
        with self.assertRaises(FileExistsError):
            install.apply(self.media, receipt, self.target)
        self.assertEqual(self.boot.call_count, 1)
        self.assertFalse((self.media / 'guids.bin').exists())

    def test_interrupted_gpt_even_with_exact_bytes_cannot_publish_root_plan(self):
        receipt = self.observe()

        def lost(*args, **kwargs):
            self.guest(*args, **kwargs)
            raise RuntimeError('lost completion')

        self.boot.side_effect = lost
        with self.assertRaisesRegex(RuntimeError, 'lost completion'):
            install.apply(self.media, receipt, self.target)
        self.assertFalse((self.media / 'review.json').exists())
        self.assertFalse((self.media / 'guids.bin').exists())
        with self.assertRaises((FileExistsError, ValueError)):
            install.apply(self.media, receipt, self.target)
        self.assertEqual(self.boot.call_count, 2)
