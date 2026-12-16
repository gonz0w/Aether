# SPDX-License-Identifier: BSD-2-Clause
"""Offline development controls. No toolchain, image, guest or upstream execution."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

PKG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PKG))
import development_bundle as bundle
import origins_make as intake
import development_disk as disk
from development_bundle_test import executable


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Intake(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / 'root'
        self.root.mkdir(mode=0o700)
        subprocess.run(['make', '-s', '-f', 'mk/pkg.mk', 'ROOT=' + str(self.root), 'init-root'],
                       cwd=PKG, check=True)
        self.state('init')
        self.archive = self.base / 'archive'
        self.archive.write_bytes(b'archive')
        self.record = self.base / 'source.kv'
        raw = ('record_type=source\nsource_uri=file:fixture\nsource_kind=release-archive\n'
               'source_hash_alg=sha256\nsource_hash=' + sha(b'archive') + '\nsource_size=7\n'
               'verification_result=defer\nresult_label=source-authenticity-not-proven\n').encode()
        self.record.write_bytes(raw)
        self.pin = sha(raw)
        self.elf, self.notice = executable().ljust(disk.LENGTHS[0], b"\0"), bytes(35151)
        self.sdk = dict(sdk_receipt_sha256='b' * 64, sdk_stage_sha256='c' * 64)
        self.fit = dict(self.sdk, profile='development-make', version='4.4.1', patches=[],
                        tools_sha256='a' * 64, source_sha256=bundle.MAKE_SOURCE,
                        recipe_sha256=sha(intake.BUILDER.read_bytes()),
                        license_sha256=sha(self.notice), elf_sha256=sha(self.elf),
                        elf_bytes=len(self.elf))
        for obj, name, value in [(bundle, 'MAKE_LICENSE', sha(self.notice)),
                                 (intake, 'SDK', self.sdk), (intake, 'TOOLS', 'a' * 64)]:
            change = patch.object(obj, name, value)
            change.start()
            self.addCleanup(change.stop)
        self.parts = bundle.make_fit_members(self.elf, self.notice, 'a' * 64, self.fit, self.sdk)
        for name, value in [('DESCRIPTOR', sha(self.parts[2])), ('TARGET', sha(self.parts[4]))]:
            change = patch.object(intake, name, value)
            change.start()
            self.addCleanup(change.stop)

    def state(self, action, check=True):
        return subprocess.run(['sh', PKG / 'mk/state.sh', action, self.root], check=check,
                              capture_output=True, timeout=15)

    def snapshot(self):
        return [(p.relative_to(self.root), p.lstat().st_mode,
                 p.read_bytes() if p.is_file() else None) for p in sorted(self.root.rglob('*'))]

    def test_source_before_build(self):
        with patch.object(bundle, 'MAKE_SOURCE', sha(b'archive')):
            intake.source(self.record, self.pin, self.archive, self.base / 'one')
            for i, change in enumerate(('tamper', 'redirect', 'changed-pin', 'bad-record')):
                record, pin = self.record, self.pin
                if change == 'tamper':
                    self.archive.write_bytes(b'Archive')
                else:
                    self.archive.write_bytes(b'archive')
                if change == 'redirect':
                    record = self.base / 'link'
                    record.symlink_to(self.record)
                if change == 'changed-pin':
                    pin = '0' * 64
                if change == 'bad-record':
                    record.write_bytes(record.read_bytes() + b'patch_hash=' + b'0' * 64 + b'\n')
                    pin = sha(record.read_bytes())
                with self.assertRaises(ValueError):
                    intake.source(record, pin, self.archive, self.base / str(i))

    def test_register_reopen_and_drift(self):
        intake.install(self.root, self.parts)
        self.assertIn(b'make\t4.4.1\t', self.state('list').stdout)
        self.state('verify')
        self.assertEqual((self.root / 'state/packages/make.tsv').read_bytes(), self.parts[3])
        self.assertEqual((self.root / 'state/world').read_bytes(), b'')
        old = self.snapshot()
        with self.assertRaises(ValueError):
            intake.install(self.root, self.parts)
        self.assertEqual(self.snapshot(), old)
        binary = self.root / 'stage/make/usr/local/bin/make'
        self.assertEqual(binary.read_bytes(), self.elf)
        binary.chmod(0o644)
        self.assertIn(b'mode-mismatch', self.state('verify', False).stdout)
        binary.write_bytes(b'X' + self.elf[1:])
        self.assertIn(b'content-mismatch', self.state('verify', False).stdout)

    def test_changed_members_and_occupied_stage(self):
        old = self.snapshot()
        for i, part in enumerate(self.parts):
            changed = list(self.parts)
            changed[i] = part[:-1] + bytes([part[-1] ^ 1])
            with self.subTest(member=i), self.assertRaises(ValueError):
                intake.install(self.root, changed)
            self.assertEqual(self.snapshot(), old)
        (self.root / 'stage').mkdir()
        (self.root / 'stage/make').symlink_to(self.base)
        old = self.snapshot()
        with self.assertRaises(ValueError):
            intake.install(self.root, self.parts)
        self.assertEqual(self.snapshot(), old)

    def test_conflict_preserves_other_package(self):
        # A different, registered package already owns the command path.
        stage = self.root / 'stage/other'
        command = stage / 'usr/local/bin/make'
        command.parent.mkdir(parents=True)
        command.write_bytes(b'previous')
        manifest = self.base / 'manifest'
        manifest.write_text(sha(b'previous') + '\t8\tusr/local/bin/make\n')
        build = self.base / 'build'
        fields = dict(row.split(b'\t')[1:] for row in self.parts[3].splitlines()
                      if row.startswith(b'evidence\t'))
        fields[b'package_name'] = b'other'
        fields[b'manifest_hash'] = b'sha256:' + sha(manifest.read_bytes()).encode()
        build.write_bytes(b''.join(k + b'=' + v + b'\n' for k, v in fields.items()))
        deps = self.base / 'deps'
        deps.touch()
        intake.command(intake.STATE, 'register', self.root, manifest, build, deps)
        self.state('verify')
        old = self.snapshot()
        with self.assertRaises(subprocess.CalledProcessError):
            intake.install(self.root, self.parts)
        self.assertEqual(self.snapshot(), old)
        command.write_bytes(b'changed!')
        old = self.snapshot()
        with self.assertRaises(subprocess.CalledProcessError):
            intake.install(self.root, self.parts)
        self.assertEqual(self.snapshot(), old)

    def test_disk_requires_a_verified_stage_and_fresh_destination(self):
        intake.install(self.root, self.parts)
        fit = self.base / 'fit.json'
        fit.write_text(json.dumps(self.fit))
        lengths = tuple(map(len, self.parts))
        frame = bundle.HEADER.pack(b'AEDEVMA1', *lengths) + b''.join(self.parts)
        raw = frame + bytes(651 * 512 - len(frame))
        output = self.base / 'make.raw'
        before = self.snapshot()
        with patch.multiple(disk, LENGTHS=lengths, SDK=self.sdk, TOOLS=intake.TOOLS,
                            DESCRIPTOR=intake.DESCRIPTOR, TARGET=intake.TARGET, DISK_SHA256=sha(raw)):
            # Independent test pins, with the real state verifier and member builder.
            self.assertEqual(disk.pack(self.root, fit), raw)
            disk.publish(output, raw, self.root)
            self.assertEqual(output.stat().st_mode & 0o777, 0o400)
            self.assertEqual(output.read_bytes(), raw)
            with self.assertRaises(FileExistsError):
                disk.publish(output, raw, self.root)
            for target in (self.root / 'new', self.base / 'alias/new'):
                if target.parent != self.root:
                    target.parent.symlink_to(self.root)
                with self.assertRaises(ValueError):
                    disk.publish(target, raw, self.root)
            for bad in (raw[:-1], raw + b'x', raw[:-1] + b'x'):
                with self.assertRaises(ValueError):
                    disk.publish(self.base / 'changed', bad, self.root)
            self.assertFalse((self.base / 'changed').exists())
            self.assertEqual(self.snapshot(), before)
            with patch.object(disk, 'DESCRIPTOR', '0' * 64), self.assertRaises(ValueError):
                disk.pack(self.root, fit)
            link = self.base / 'fit.link'
            link.symlink_to(fit)
            with self.assertRaises(ValueError):
                disk.pack(self.root, link)
            binary = self.root / 'stage/make/usr/local/bin/make'
            binary.chmod(0o644)
            with self.assertRaises(subprocess.CalledProcessError):
                disk.pack(self.root, fit)

    def test_reject_source_mismatch_and_links(self):
        with patch.object(bundle, 'MAKE_SOURCE', sha(b'archive')):
            duplicate = self.record.read_bytes() + b'source_size=7\n'
            wrong = duplicate.replace(b'source_size=7\n', b'', 1).replace(
                sha(b'archive').encode(), b'0' * 64)
            for i, raw in enumerate([duplicate, wrong]):
                self.record.write_bytes(raw)
                with self.assertRaises(subprocess.CalledProcessError):
                    intake.source(self.record, sha(raw), self.archive, self.base / str(i))
            (self.base / 'linked').hardlink_to(self.archive)
            with self.assertRaises(ValueError):
                intake.source(self.record, sha(wrong), self.archive, self.base / 'linked-build')


if __name__ == '__main__':
    unittest.main()
