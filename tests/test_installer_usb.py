# SPDX-License-Identifier: BSD-2-Clause
"""Host controls for the removable UEFI installer path. No guest."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import native_installer as installer
import storage_gpt as gpt


class SataGptFixture(unittest.TestCase):
    def test_canonical_sata_metadata_and_both_array_checksums(self):
        path = Path(__file__).resolve().parents[1] / 'kernel/arch/x86_64/sata_gpt.hex'
        lines = path.read_text(encoding='ascii').splitlines()
        self.assertEqual(len(lines), len(gpt.WRITE_LBAS))
        sectors = [bytes.fromhex(line).ljust(512, bytes(1)) for line in lines]
        ids = b''.join(uuid.UUID(f'67200000-0000-4000-8000-{i:012}').bytes_le for i in (1, 2, 3))
        self.assertEqual(b''.join(sectors), gpt.metadata(ids))
        disk = dict(zip(gpt.WRITE_LBAS, sectors, strict=True))
        for header, table in ((1, 2), (1048575, 1048543)):
            actual, crc = gpt.decode_header(disk[header], header, ids)
            self.assertEqual(actual, table)
            entries = disk[table] + bytes(31 * 512)
            partitions = gpt.decode_entries(entries, crc, ids)
            self.assertEqual([(p['first_lba'], p['last_lba']) for p in partitions],
                             [(2048, 526335), (526336, 1046527)])
            with self.assertRaisesRegex(ValueError, 'array checksum'):
                gpt.decode_entries(entries[:-1] + bytes([1]), crc, ids)
            damaged = bytearray(disk[header])
            damaged[16] ^= 1
            with self.assertRaisesRegex(ValueError, 'header checksum'):
                gpt.decode_header(damaged, header, ids)


class RemovableBoot(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.iso = self.root / 'image/aether.iso'
        self.iso.parent.mkdir()
        self.iso.write_bytes(b'fixture')
        self.pin = hashlib.sha256(b'fixture').hexdigest()

    def launch(self):
        installer.boot_usb(self.pin, self.root)

    def test_only_reviewed_readonly_usb_and_framebuffer(self):
        def run(expected, live, *, out, iso, media, fds, usb):
            self.assertEqual((expected, live, out, iso, usb), (self.pin, False, self.root, self.iso, True))
            fd, = fds
            self.assertEqual(fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE, os.O_RDONLY)
            self.assertEqual(os.read(fd, 7), b'fixture')
            self.assertEqual(media, [
                '-add-fd', f'fd={fd},set=1',
                '-drive', 'if=none,id=stick,format=raw,readonly=on,file=/dev/fdset/1',
                '-device', 'qemu-xhci,id=xhci',
                '-device', 'usb-storage,bus=xhci.0,drive=stick,removable=on,bootindex=1'])
            (out / 'serial.log').write_bytes(
                b'FB width=800 height=600 pitch=3200 bpp=32 masks=16,8,0\nAETHER M1 PASS\n'
                + installer.BOUNDARY)
        with patch.object(installer, 'boot', side_effect=run):
            self.launch()
        receipt = json.loads((self.root / 'usb.json').read_bytes())
        self.assertEqual(receipt['before'], receipt['after'])
        self.assertTrue(receipt['passed'])
        with patch.object(installer, 'boot') as run, self.assertRaises(FileExistsError):
            self.launch()
        run.assert_not_called()

    def test_changed_or_linked_input_never_starts(self):
        with patch.object(installer, 'boot') as run:
            self.iso.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                self.launch()
            self.iso.write_bytes(b'fixture')
            os.link(self.iso, self.root / 'alias')
            with self.assertRaises(ValueError):
                self.launch()
            self.iso.unlink()
            self.iso.symlink_to(self.root / 'alias')
            with self.assertRaises(OSError):
                self.launch()
            run.assert_not_called()

    def test_replacement_fails_even_with_identical_bytes(self):
        def replace(*args, **kwargs):
            other = self.root / 'other'
            other.write_bytes(b'fixture')
            other.replace(self.iso)
        with patch.object(installer, 'boot', side_effect=replace), self.assertRaises(ValueError):
            self.launch()
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_missing_framebuffer_never_passes(self):
        (self.root / 'serial.log').write_bytes(installer.BOUNDARY)
        with patch.object(installer, 'boot'), self.assertRaises(RuntimeError):
            self.launch()
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_controllers_require_both_functions_and_no_storage_backend(self):
        rows = (b'STORAGE PCI 00:1f.2 ahci 8086:2922\n'
                b'STORAGE PCI 01:00.0 nvme 1b36:0010\n'
                b'STORAGE controllers=2 truncated=false\n')

        def run(expected, live, *, out, iso, media, fds, usb):
            self.assertTrue(usb)
            self.assertFalse(live)
            self.assertEqual(len(fds), 1)
            self.assertEqual(media.count('-drive'), 1)
            self.assertEqual(media[-4:], [
                '-device', 'pcie-root-port,id=storageport,addr=4.0,chassis=1',
                '-device', 'nvme,bus=storageport,addr=0.0,serial=AETHER662'])
            (out / 'serial.log').write_bytes(
                rows + b'FB width=800 height=600 pitch=3200 bpp=32 masks=16,8,0\nAETHER M1 PASS\n'
                + installer.BOUNDARY)
        with patch.object(installer, 'boot', side_effect=run):
            installer.boot_usb(self.pin, self.root, controllers=True)
        self.assertTrue(json.loads((self.root / 'usb.json').read_bytes())['passed'])
        for invalid in (b'', rows + rows, rows.replace(b'01:00', b'00:00'),
                        rows.replace(b'false', b'true'), rows.replace(b'2922', b'ffff')):
            with self.assertRaises(RuntimeError):
                installer.check_controllers(invalid)

    def sata(self, port=b'04', change=False, identity=None, sector=False, signatures=b'AHCI 00:1f.2 ata-signatures=0x04\n'):
        installer.prepare_sata(self.root, sector=sector)
        pin = installer.digest(self.root / 'sata-review.json')

        def run(expected, live, *, out, iso, media, fds, usb):
            stick, disk, probe = fds
            self.assertTrue(os.path.sameopenfile(disk, probe))
            self.assertEqual([fcntl.fcntl(fd, fcntl.F_GETFL) & os.O_ACCMODE for fd in fds],
                             [os.O_RDONLY, os.O_RDWR, os.O_RDONLY])
            self.assertEqual([media[i + 1] for i, arg in enumerate(media) if arg == '-add-fd'],
                             [f'fd={stick},set=1', f'fd={disk},set=2', f'fd={probe},set=2'])
            self.assertIn('if=none,id=probe,format=raw,file=/dev/fdset/2', media)
            self.assertEqual('-fw_cfg' in media, identity is not None)
            if sector:
                self.assertEqual(media[-2:], ['-fw_cfg', 'name=opt/org.aether/ata-sector,string=READ2048'])
                self.assertEqual(os.pread(disk, 514, 1048575), bytes(1) + (bytes(range(1, 252)) * 3)[:512] + bytes(1))
            elif identity is not None:
                self.assertEqual(media[-2:], ['-fw_cfg', 'name=opt/org.aether/ata-identify,string=Q35PORT2'])
            self.assertIn('-nodefaults', media)
            self.assertIn('ide-hd,bus=ide.2,drive=probe,serial=AETHER664', media)
            self.assertEqual(os.fstat(disk).st_size, 64 << 20)
            if change:
                os.pwrite(disk, b'x', 512)
            (out / 'serial.log').write_bytes(
                b'STORAGE PCI 00:1f.2 ahci 8086:2922\n'
                b'STORAGE PCI 01:00.0 nvme 1b36:0010\n'
                b'STORAGE controllers=2 truncated=false\n'
                b'AHCI 00:1f.2 active-ports=0x' + port + b'\n' + signatures + (identity or b'') +
                b'FB width=800 height=600 pitch=3200 bpp=32 masks=16,8,0\nAETHER M1 PASS\n'
                + installer.BOUNDARY)
        with patch.object(installer, 'boot', side_effect=run):
            installer.boot_usb(self.pin, self.root, sata=pin, identify=identity is not None, sector=sector)

    def test_sector_after_identify(self):
        self.sata(sector=True, identity=b'AHCI port=2 serial=AETHER664 sectors=131072 logical=512 stopped=1\n'
                                        b'AHCI port=2 lba=2048 bytes=512 match=1 stopped=1\n')
        self.assertTrue(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_sector_rejects_wrong_lba(self):
        with self.assertRaisesRegex(RuntimeError, 'verified sector'):
            self.sata(sector=True, identity=b'AHCI port=2 serial=AETHER664 sectors=131072 logical=512 stopped=1\n'
                                            b'AHCI port=2 lba=2049 bytes=512 match=1 stopped=1\n')
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_sector_rejects_blank_media_and_missing_identify(self):
        installer.prepare_sata(self.root)
        pin = installer.digest(self.root / 'sata-review.json')
        with patch.object(installer, 'boot') as run:
            for identify in (False, True):
                with self.assertRaises(ValueError):
                    installer.boot_usb(self.pin, self.root, sata=pin, identify=identify, sector=True)
            run.assert_not_called()

    def test_seeded_media_rejected_by_identify_only(self):
        installer.prepare_sata(self.root, sector=True)
        pin = installer.digest(self.root / 'sata-review.json')
        with patch.object(installer, 'boot') as run:
            with self.assertRaisesRegex(ValueError, 'fixture'):
                installer.boot_usb(self.pin, self.root, sata=pin, identify=True)
            run.assert_not_called()

    def test_identify_requires_reviewed_media(self):
        with self.assertRaisesRegex(ValueError, 'reviewed SATA'):
            installer.boot_usb(self.pin, self.root, identify=True)

    def test_identify_exact_result(self):
        self.sata(identity=b'AHCI port=2 serial=AETHER664 sectors=131072 logical=512 stopped=1\n')
        self.assertTrue(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_identify_missing_stop(self):
        with self.assertRaises(RuntimeError):
            self.sata(identity=b'AHCI port=2 serial=AETHER664 sectors=131072 logical=512 stopped=0\n')
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_sata_matches_one_active_port(self):
        self.sata()
        receipt = json.loads((self.root / 'usb.json').read_bytes())
        self.assertTrue(receipt['passed'])
        self.assertEqual(receipt['sata_before'], receipt['sata_after'])

    def test_sata_requires_exact_ata_signature(self):
        with self.assertRaisesRegex(RuntimeError, 'ATA signature'):
            self.sata(signatures=b'AHCI 00:1f.2 ata-signatures=0x00\n')
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_sata_rejects_extra_link(self):
        with self.assertRaisesRegex(RuntimeError, 'port 2'):
            self.sata(b'05')
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_sata_rejects_changed_content_after_guest(self):
        with self.assertRaisesRegex(ValueError, 'disk changed'):
            self.sata(change=True)
        self.assertFalse(json.loads((self.root / 'usb.json').read_bytes())['passed'])

    def test_sata_rejects_wrong_pin_and_same_size_replacement(self):
        installer.prepare_sata(self.root)
        pin = installer.digest(self.root / 'sata-review.json')
        with patch.object(installer, 'boot') as run:
            with self.assertRaises(ValueError):
                installer.boot_usb(self.pin, self.root, sata='0' * 64)
            other = self.root / 'other'
            with other.open('xb') as disk:
                disk.truncate(64 << 20)
            other.replace(self.root / 'sata.raw')
            with self.assertRaises(ValueError):
                installer.boot_usb(self.pin, self.root, sata=pin)
            run.assert_not_called()

    def test_sata_rejects_replacement_between_disk_and_probe_open(self):
        installer.prepare_sata(self.root)
        pin = installer.digest(self.root / 'sata-review.json')
        path = self.root / 'sata.raw'

        def swap_before_probe(file, mode, **kwargs):
            if file == path and mode == 'rb':
                path.rename(self.root / 'locked')
                with path.open('xb') as replacement:
                    replacement.truncate(64 << 20)
            return open(file, mode, **kwargs)

        with patch.object(installer, 'open', side_effect=swap_before_probe, create=True), \
                patch.object(installer, 'boot') as run:
            with self.assertRaisesRegex(ValueError, 'probe differs'):
                installer.boot_usb(self.pin, self.root, sata=pin)
            run.assert_not_called()
