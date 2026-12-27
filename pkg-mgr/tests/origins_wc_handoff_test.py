# SPDX-License-Identifier: BSD-2-Clause
"""No upstream code or compilation. Exercise receipt flow and a synthetic Make recipe."""
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import origins_wc_handoff as job


class Handoff(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.base.chmod(0o700)
        self.out = self.base / 'run'

    def test_recipe(self):
        archive = self.base / job.DIST
        archive.write_bytes(b'fixture')
        recipe = self.base / job.wc.RECIPE
        recipe.mkdir(parents=True)
        body = b"""PKGNAME := wc
PKGVERSION := 0.8.14
PREFIX := /usr
DISTNAME := toybox-0.8.14.tar.gz
SOURCE_METADATA = $(ORIGINS_PACKAGE_DIR)/source.kv
PHASE_SCRIPT = $(ORIGINS_PACKAGE_DIR)/phases.sh.in
"""
        for index, prefix in enumerate((b'/usr', b'/usr/local')):
            local = body.replace(b'/usr', prefix)
            (recipe / 'package.mk.in').write_bytes(local)
            with patch.dict(job.wc.FILES, {'package.mk.in': job.sha(local)}):
                if index:
                    with self.assertRaisesRegex(ValueError, 'bindings'):
                        job.bind(self.base, archive)
                    self.assertIn(b'/usr/local\n', (self.base / 'make.stdout').read_bytes())
                else:
                    job.bind(self.base, archive)
        with self.assertRaisesRegex(ValueError, 'digest'):
            job.bind(self.base, archive)

    def test_query_evidence(self):
        recipe = self.base / job.wc.RECIPE
        recipe.mkdir(parents=True)
        template = b'$(error synthetic-binding-diagnostic)\n'
        (recipe / 'package.mk.in').write_bytes(template)
        with patch.dict(job.wc.FILES, {'package.mk.in': job.sha(template)}):
            with self.assertRaises(subprocess.CalledProcessError):
                job.bind(self.base, self.base / job.DIST)
            self.assertIn(b'synthetic-binding-diagnostic', (self.base / 'make.stderr').read_bytes())
            self.assertNotEqual(json.loads((self.base / 'make.json').read_bytes())['status'], 0)
            timeout = subprocess.TimeoutExpired('make', 60, output=b'partial', stderr=b'slow')
            with patch.object(subprocess, 'run', side_effect=timeout), self.assertRaises(subprocess.TimeoutExpired):
                job.bind(self.base, self.base / job.DIST)
            self.assertEqual((self.base / 'make.stdout').read_bytes(), b'partial')
            self.assertEqual((self.base / 'make.stderr').read_bytes(), b'slow')
            self.assertEqual(json.loads((self.base / 'make.json').read_bytes())['status'], 'timeout')

    def test_occupied(self):
        self.out.mkdir()
        with self.assertRaises(FileExistsError):
            self.run_job()

    def run_job(self):
        return job.rehearse(self.base, self.base, self.base, self.base, self.out)

    def test_stop(self):
        with patch.object(job, 'freeze'), patch.object(job, 'bind'), patch.object(job.link.sdk_check, 'toolchain'), \
                patch.object(job.h, 'generate', side_effect=ValueError('wrong stop')), \
                patch.object(job.link, 'build') as build, patch.object(job.stage, 'register') as register:
            with self.assertRaisesRegex(ValueError, 'wrong stop'):
                self.run_job()
            build.assert_not_called()
            register.assert_not_called()
            self.assertFalse((self.out / 'handoff.json').exists())

    def test_chain(self):
        for change in ('none', 'headers', 'link', 'registration'):
            out = self.base / change
            out.mkdir()
            prior, trial = out / 'generation', out / 'native'
            prior.mkdir()
            trial.mkdir()
            header = b'fresh'
            (prior / 'headers.json').write_bytes(header)
            raw = job.wc.encode(dict(headers=job.sha(header)))
            (trial / 'link.json').write_bytes(raw)
            with patch.object(job.link, 'build', return_value=raw) as build, \
                    patch.object(job.stage, 'register', return_value={'status': 'private-registration-only'}) as reg:
                args = (out, self.base, self.base, job.sha(header))
                if change == 'none':
                    job.finish(*args)
                    self.assertEqual(build.call_args.args[0].pin, job.sha(header))
                    reg.assert_called_once_with(trial, job.sha(raw), out / 'root')
                    self.assertTrue((out / 'handoff.json').exists())
                    continue
                if change == 'registration':
                    reg.side_effect = ValueError('rejected')
                else:
                    (prior / 'headers.json' if change == 'headers' else trial / 'link.json').write_bytes(b'changed')
                with self.assertRaises(ValueError):
                    job.finish(*args)
                if change != 'registration':
                    reg.assert_not_called()
                self.assertFalse((out / 'handoff.json').exists())


if __name__ == '__main__':
    unittest.main()
