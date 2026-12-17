#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic provider selection controls for the private ABI24 package."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import package_link as linker


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


class PackageLink(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='session-package-link-')
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.source, self.sdk, self.objects, self.output = [self.root / name for name in
                                                          ('source', 'sdk', 'objects', 'output')]
        for directory in (self.source, self.sdk, self.objects, self.output):
            directory.mkdir()
        self.tool = self.root / 'clang'
        self.tool.write_bytes(b'fake tool, never executed\n')
        tools = {name: dict(path=str(self.tool), sha256=linker.sha(self.tool)) for name in ('clang', 'lld')}
        tools['make'] = dict(path='/absent/make', sha256='0' * 64)
        (self.source / 'input.c').write_bytes(b'pinned source\n')
        (self.sdk / 'crt1.o').write_bytes(b'pinned SDK\n')
        commands = []
        for name, obj in linker.RUNTIME.items():
            commands.append(dict(name=name, argv=[str(self.tool), '-c', '@bundle/input.c',
                                                  '-o', '@output/' + obj]))
        for name, obj in zip(linker.APPLICATION, ('parent-application.o', 'helper-application.o', 'helper-body.o')):
            commands.append(dict(name=name, argv=[str(self.tool), '-c', '@bundle/input.c',
                                                  '-o', '@output/' + obj]))
        for variant in ('parent', 'helper'):
            commands.append(dict(name=variant + '-link', argv=[str(self.tool),
                '@bundle/sdk/stage/usr/crt1.o', '@output/' + variant + '-runtime.o',
                '@output/' + variant + '-application.o', '-o', '@output/' + variant + '.elf']))
        self.recipe = dict(schema='aether-session-offline-rebuild-v1', profile=linker.PROFILE,
                           tools=tools, commands=commands)
        self.write_recipe()
        self.pins = patch.multiple(linker, RECIPE_SHA256=linker.sha(self.source / 'recipe.json'),
                                   SEAL_SHA256=linker.sha(self.source / 'SHA256SUMS'),
                                   ELF_SHA256={v: digest(v.encode() + b'.elf') for v in ('parent', 'helper')})
        self.pins.start()
        self.addCleanup(self.pins.stop)
        self.calls = []

    def write_recipe(self):
        (self.source / 'recipe.json').write_text(json.dumps(self.recipe))
        rows = {name: linker.sha(self.source / name) for name in ('recipe.json', 'input.c')}
        rows['sdk/stage/usr/crt1.o'] = linker.sha(self.sdk / 'crt1.o')
        (self.source / 'SHA256SUMS').write_text(''.join(f'{value}  {name}\n' for name, value in sorted(rows.items())))

    def worker(self, label, argv):
        self.calls.append((label, argv))
        destination = Path(argv[argv.index('-o') + 1])
        destination.write_bytes(destination.name.encode())
        return b''

    def build(self):
        return linker.build(self.source, self.sdk, self.objects, self.worker)

    def link(self, receipt):
        return linker.link(self.source, self.sdk, self.objects, self.output,
                           json.loads(json.dumps(receipt)), self.worker)

    def test_runtime_and_application_inputs_are_distinct(self):
        receipt = self.build()
        self.assertEqual(len(self.calls), 9)
        self.assertEqual(set(receipt['objects']), set(linker.RUNTIME.values()))
        self.assertEqual(set(receipt['inputs']['tools']), {'clang', 'lld'})
        linked = self.link(receipt)
        self.assertEqual(len(self.calls), 14)
        for variant, providers in linked['components'].items():
            paths = [entry['path'] for entry in providers]
            self.assertIn(str(self.objects / (variant + '-runtime.o')), paths)
            self.assertIn(str(self.output / (variant + '-application.o')), paths)
            self.assertIn(str(self.sdk / 'crt1.o'), paths)
        self.assertEqual(linked['elfs'], linker.ELF_SHA256)

    def test_missing_extra_changed_and_linked_runtime_refuse_before_commands(self):
        for mutation in ('missing', 'extra', 'changed', 'symlink'):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory(dir=self.root) as folder:
                objects = Path(folder).resolve()
                receipt = linker.build(self.source, self.sdk, objects, self.worker)
                target = objects / 'memory.o'
                if mutation == 'missing':
                    target.unlink()
                elif mutation == 'extra':
                    (objects / 'unlisted.o').write_bytes(b'extra')
                elif mutation == 'changed':
                    target.write_bytes(b'drift')
                else:
                    target.unlink()
                    target.symlink_to(self.sdk / 'crt1.o')
                count = len(self.calls)
                with self.assertRaises(ValueError):
                    linker.link(self.source, self.sdk, objects, self.output, receipt, self.worker)
                self.assertEqual(len(self.calls), count)

    def test_wrong_profile_recipe_and_sdk_drift_are_rejected(self):
        receipt = self.build()
        for kind in ('profile', 'recipe', 'sdk'):
            with self.subTest(kind=kind):
                if kind == 'profile':
                    bad = json.loads(json.dumps(receipt))
                    bad['inputs']['profile'] = 'AENMX008/ABI23'
                    with self.assertRaises(ValueError):
                        self.link(bad)
                else:
                    path = self.source / 'recipe.json' if kind == 'recipe' else self.sdk / 'crt1.o'
                    original = path.read_bytes()
                    path.write_bytes(original + b'drift')
                    with self.assertRaises(ValueError):
                        self.link(receipt)
                    path.write_bytes(original)
        self.assertEqual(len(self.calls), 9)

    def test_occupied_or_overlapping_output_and_wrong_tools_are_rejected(self):
        receipt = self.build()
        (self.output / 'keep').write_bytes(b'sentinel')
        with self.assertRaises(ValueError):
            self.link(receipt)
        self.assertEqual((self.output / 'keep').read_bytes(), b'sentinel')
        with self.assertRaises(ValueError):
            linker.link(self.source, self.sdk, self.objects, self.source, receipt, self.worker)
        (self.output / 'keep').unlink()
        self.tool.write_bytes(b'drift')
        with self.assertRaisesRegex(ValueError, 'tool mismatch'):
            self.link(receipt)
        self.assertEqual(len(self.calls), 9)

    def test_changed_output_or_runtime_during_consumption_is_rejected(self):
        receipt = self.build()
        def corrupt(label, argv):
            result = self.worker(label, argv)
            if label == 'consumer-parent-application-compile':
                (self.objects / 'memory.o').write_bytes(b'drift')
            return result
        with self.assertRaisesRegex(ValueError, 'changed before link'):
            linker.link(self.source, self.sdk, self.objects, self.output, receipt, corrupt)
        self.assertFalse((self.output / 'parent.elf').exists())

    def test_wrong_elf_hash_is_not_accepted(self):
        receipt = self.build()
        def wrong(label, argv):
            result = self.worker(label, argv)
            if label == 'consumer-helper-link':
                (self.output / 'helper.elf').write_bytes(b'wrong artifact')
            return result
        with self.assertRaisesRegex(ValueError, 'ELF differs'):
            linker.link(self.source, self.sdk, self.objects, self.output, receipt, wrong)


if __name__ == '__main__':
    unittest.main()
