# SPDX-License-Identifier: BSD-2-Clause
"""Focused tests of the offline ESP adapter and native sector comparison."""
import json
import struct
from pathlib import Path
from types import SimpleNamespace
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import uefi_bundle as esp
from fixtures.uefi_reader import check

GUIDS = 'f4a7b428e7de59478d5927710243c3ee12b272e3897d5243b588d45f1cf746b8e956f6dcda1aeb45906b3be7e440e86c'
INSTALL = dict(manifest_sha256='a' * 64, first_boot_sha256='b' * 64,
               record_sha256='c' * 64, payload_bytes=4096)


def preview():
    payload = [bytes([n + 1]) * (513 + n) for n in range(10)]
    return esp.selection(GUIDS, 21, 22, INSTALL, 'd' * 64, payload)


class UefiBundle(unittest.TestCase):
    def test_selection_requires_exact_target_installation_and_order(self):
        original = preview()
        pin = esp.digest(original[-1])
        esp.authorize(original, pin, INSTALL['record_sha256'])
        with self.assertRaises(ValueError):
            esp.authorize(original, pin, 'e' * 64)
        for ids in [(GUIDS, 0, 22), (GUIDS, 1 << 64, 22), (GUIDS, 21, 21),
                    ('00' * 48, 21, 22), (GUIDS[:32] * 3, 21, 22)]:
            with self.assertRaises(ValueError):
                esp.selection(*ids, INSTALL, 'd' * 64, original[:-1])
        swapped = original[:-1].copy()
        swapped[3], swapped[4] = swapped[4], swapped[3]
        with self.assertRaises(ValueError):
            esp.authorize([*swapped, original[-1]], pin, INSTALL['record_sha256'])
        with self.assertRaises(ValueError):
            esp.selection(GUIDS, 21, 22, INSTALL, 'd' * 64, swapped[:-1])
        for changed in (esp.selection(GUIDS, 21, 23, INSTALL, 'd' * 64, original[:-1]),
                        esp.selection(GUIDS, 21, 22, INSTALL, 'd' * 64, swapped),
                        esp.selection(GUIDS, 21, 22, dict(INSTALL, first_boot_sha256='e' * 64),
                                      'd' * 64, original[:-1])):
            with self.assertRaises(ValueError):
                esp.authorize(changed, pin, INSTALL['record_sha256'])

    def test_installed_pair_and_target_are_indivisible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            args = SimpleNamespace(installed_build=root, installed_backing=77,
                                   gpt_guids=GUIDS, pool_guid=21, leaf_guid=22)
            engine, supervisor = b'installed engine', b'installed owner'
            shell, settings = b'shell', bytes(80)
            # Installed sessions carry only the three original package rows.
            def row(tag, notice):
                return struct.pack('<8s6I32x', tag, 64, notice, 1, 1, 1, 1) + bytes(64 + notice + 4)
            data = row(b'AEDEV001', 1286) + row(b'AEDEVWC1', 666) + row(b'AEDEVGC1', 18652)
            items = [b'live engine', b'live owner', shell, data, settings, b'record']
            identity = dict(INSTALL, first_boot_sha256=esp.digest(settings))
            members = {'filesystem.elf': engine, 'owner.bin': supervisor, 'zsh.elf': shell,
                       'helper.elf': shell, 'boot-data.bin': data}
            native = esp.installed_session.envelope(members)
            self.assertEqual(native[:8], b'AENFS015')
            for invalid in (b'AEDEV001' + bytes(184), data + row(b'AEDEVMA1', 35151)):
                with self.assertRaises(ValueError):
                    esp.installed_session.envelope({**members, 'boot-data.bin': invalid})
            pins = esp.installed_partition.selection(77, bytes.fromhex(GUIDS), 21, 22, native)
            kernel = b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\x00' + pins
            target = dict(backing=77, gpt=GUIDS, envelope_sha256=esp.digest(native),
                          target_sha256=pins[32:].hex(), kernel_sha256=esp.digest(kernel))
            session = dict(profile='installed', kernel=target, owner_bytes=len(supervisor),
                           members={k: esp.digest(v) for k, v in members.items()})
            report = dict(role='installed', bytes=len(engine), engine_sha256=esp.digest(engine),
                          installed=dict(identity, pool_guid=21, leaf_guid=22, dataset='rpool/ROOT/home'),
                          session=session)
            fit = dict(role='installed', owner_sha256=esp.digest(supervisor),
                       first_boot_sha256=esp.digest(settings), reference_sha256=esp.digest(data))
            sources = {'bin/aether': kernel, 'filesystem.elf': engine, 'owner/owner.bin': supervisor,
                       'owner/first-boot.bin': settings, 'owner/owner.json': json.dumps(fit).encode(),
                       'engine.json': json.dumps(report).encode(), 'envelope.bin': native}
            for name, content in sources.items():
                (root / name).parent.mkdir(exist_ok=True)
                (root / name).write_bytes(content)
            args.installed_receipt_sha256 = esp.digest(sources['engine.json'])
            result = esp.installed_payload(args, identity, items, b'live')
            self.assertEqual(result[:2], (kernel, native))
            for case in ('missing', 'corrupt', 'unavailable'):
                key = 'root_import_fixture' if case == 'unavailable' else 'settings_fixture'
                raw = json.dumps({**report, key: case}).encode()
                (root / 'engine.json').write_bytes(raw)
                test = SimpleNamespace(**vars(args))
                test.installed_receipt_sha256 = esp.digest(raw)
                with self.assertRaisesRegex(ValueError, 'fixture'):
                    esp.installed_payload(test, identity, items, b'live')
                test.fixture = case
                bound = esp.installed_payload(test, identity, items, b'live')[2]
                self.assertEqual(bound[key], case)
            (root / 'engine.json').write_bytes(sources['engine.json'])
            original = preview()
            payload = original[:-1]
            payload[2], payload[7] = kernel, native
            selected = esp.selection(GUIDS, 21, 22, identity, 'd' * 64, payload, installed=result[2])
            self.assertEqual(json.loads(selected[-1])['runtime'], 'installed')
            self.assertLessEqual(len(selected[-1]), 4096)
            with self.assertRaises(esp.PreviewError):
                esp.authorize(original, esp.digest(selected[-1]), INSTALL['record_sha256'])
            with self.assertRaises(ValueError):
                esp.installed_payload(args, identity, items, kernel)
            for change in (dict(installed_backing=78), dict(pool_guid=23), dict(leaf_guid=24),
                           dict(gpt_guids=GUIDS[32:] + GUIDS[:32]), dict(installed_receipt_sha256='f' * 64)):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    esp.installed_payload(SimpleNamespace(**{**vars(args), **change}), identity, items, b'live')
            for key in ('record_sha256', 'first_boot_sha256', 'manifest_sha256'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    esp.installed_payload(args, {**identity, key: 'f' * 64}, items, b'live')
            for name, content in sources.items():
                (root / name).write_bytes(content[:-1] + bytes([content[-1] ^ 1]))
                with self.subTest(member=name), self.assertRaises(ValueError):
                    esp.installed_payload(args, identity, items, b'live')
                (root / name).write_bytes(content)
            (root / 'bin/aether').unlink()
            with self.assertRaises(FileNotFoundError):
                esp.installed_payload(args, identity, items, b'live')

    def test_full_readback_and_refusals(self):
        files = preview()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            tool = esp.compile_tool(root)
            bundle = root / 'esp.fat'
            esp.prepare(tool, files, bundle)
            check(bundle, dict(zip(esp.NAMES, files, strict=True)))
            with self.assertRaises(FileExistsError):
                esp.prepare(tool, files, bundle)
            link = root / 'linked.fat'
            link.symlink_to(bundle)
            with self.assertRaises((ValueError, OSError)):
                esp.verify(tool, files, link)
            with bundle.open('r+b') as stream:
                for offset in (510, 32 * 512 + 8, esp.SIZE - 1):
                    stream.seek(offset)
                    old = stream.read(1)
                    stream.seek(offset)
                    stream.write(bytes([old[0] ^ 1]))
                    stream.flush()
                    with self.assertRaises(ValueError):
                        esp.verify(tool, files, bundle)
                    stream.seek(offset)
                    stream.write(old)
                stream.truncate(esp.SIZE - 1)
            with self.assertRaises(ValueError):
                esp.verify(tool, files, bundle)


if __name__ == '__main__':
    unittest.main()
