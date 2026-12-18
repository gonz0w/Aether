#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Offline correction controls using the pinned upstream and Debian archives."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest

from candidate_musl import LOCK_PATH, apply_corrections

UPSTREAM, PACKAGING = map(Path, sys.argv[1:3])
del sys.argv[1:3]
LOCK = json.loads(LOCK_PATH.read_text())


class CandidateTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[2] / "build"
        self.temp = tempfile.TemporaryDirectory(prefix="candidate-musl-test-", dir=root)
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name)
        self.source = self.output / "source"
        self.source.mkdir()
        self.assertEqual(hashlib.sha256(UPSTREAM.read_bytes()).hexdigest(),
                         "d585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a")
        with tarfile.open(UPSTREAM) as archive:
            for patch in LOCK["patches"]:
                for name, hashes in patch["files"].items():
                    if hashes["before_sha256"] is not None:
                        target = self.source / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(archive.extractfile("musl-1.2.6/" + name).read())

    def run_patch(self, label, command, cwd):
        result = subprocess.run(command, cwd=cwd, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout.decode())
        return result.stdout.decode()

    def test_exact_corrections_and_reapply_denial(self):
        evidence = apply_corrections(PACKAGING, self.source, self.output, self.run_patch)
        self.assertEqual(evidence["patches"], LOCK["patches"])
        self.assertFalse((self.source / "debian").exists())
        with self.assertRaisesRegex(RuntimeError, "preimage differs"):
            apply_corrections(PACKAGING, self.source, self.output, self.run_patch)

    def test_changed_archive(self):
        wrong = self.output / "wrong.tar.xz"
        wrong.write_bytes(PACKAGING.read_bytes() + b"changed")
        with self.assertRaisesRegex(RuntimeError, "archive differs"):
            apply_corrections(wrong, self.source, self.output, self.run_patch)

    def test_changed_source(self):
        (self.source / "src/locale/iconv.c").write_text("changed\n")
        with self.assertRaisesRegex(RuntimeError, "preimage differs"):
            apply_corrections(PACKAGING, self.source, self.output, self.run_patch)

    def test_wrong_patch_result(self):
        def unchanged(label, command, cwd):
            return ""
        with self.assertRaises((RuntimeError, FileNotFoundError)):
            apply_corrections(PACKAGING, self.source, self.output, unchanged)


if __name__ == "__main__":
    unittest.main()
