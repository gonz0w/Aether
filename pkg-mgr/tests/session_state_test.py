# SPDX-License-Identifier: BSD-2-Clause
"""Synthetic package registration controls for the selected session runtime."""
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / 'mk'))
import session_state as state
from session_package import runner


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class SessionState(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        (REPO / 'work').mkdir(exist_ok=True)

    def test_init_imports_only_exact_sdk(self):
        with tempfile.TemporaryDirectory(dir=REPO / 'work', prefix='session-state-') as folder:
            work = Path(folder)
            bundle = work / 'bundle'
            bundle.mkdir()
            calls = []

            def run(label, argv):
                calls.append((label, list(map(str, argv))))
                if 'sdk-import' in argv:
                    record = work / 'root/state/packages/aether-musl-sdk.tsv'
                    record.parent.mkdir(parents=True)
                    record.write_bytes(b'fixed SDK record\n')
                return b''

            with patch.object(state, 'SDK_RECORD', hashlib.sha256(b'fixed SDK record\n').hexdigest()):
                root = state.init_sdk(work, bundle, run)
            self.assertEqual(root, work / 'root')
            self.assertEqual(root.stat().st_mode & 0o777, 0o700)
            self.assertIn(state.SDK_DESCRIPTOR, calls[2][1])
            self.assertIn(state.SDK_TARGET, calls[2][1])
            self.assertEqual(calls[2][1][2], 'sdk-import')
            with self.assertRaises(FileExistsError):
                state.init_sdk(work, bundle, run)
            self.assertEqual(len(calls), 4)

    def test_init_rejects_changed_record(self):
        with tempfile.TemporaryDirectory(dir=REPO / 'work', prefix='session-state-') as folder:
            work = Path(folder)
            def run(label, argv):
                if 'sdk-import' in argv:
                    record = work / 'root/state/packages/aether-musl-sdk.tsv'
                    record.parent.mkdir(parents=True)
                    record.write_bytes(b'wrong\n')
                return b''
            with self.assertRaisesRegex(ValueError, 'SDK record'):
                state.init_sdk(work, work, run)

    def test_registration_and_consumption(self):
        with tempfile.TemporaryDirectory(dir=REPO / 'work', prefix='session-state-') as folder:
            work = Path(folder)
            root = work / 'root'
            root.mkdir(mode=0o700)
            calls = []
            run = runner(work, calls)
            run('fixture-root', ['/usr/bin/make', '-s', '-f', 'mk/pkg.mk', f'ROOT={root}', 'init-root'])
            run('fixture-state', ['/bin/sh', 'mk/state.sh', 'init', root])
            sdk = root / 'stage/aether-musl-sdk'
            sdk.mkdir(parents=True)
            (sdk / 'sdk-data').write_bytes(b'unchanged SDK\n')
            evidence = work / 'sdk-evidence'
            evidence.mkdir()
            manifest = evidence / 'manifest.tsv'
            run('fixture-manifest', ['/bin/sh', 'mk/verify-metadata.sh', 'manifest', sdk, manifest])
            rows = (REPO / 'fixtures/metadata-boundary/build-input.kv').read_text()
            rows = rows.replace('package_name=hello-local', 'package_name=aether-musl-sdk')
            rows = rows.replace('manifest_ref=manifests/hello-local.hashed-manifest',
                                f'manifest_ref={manifest.relative_to(REPO)}')
            (evidence / 'input.kv').write_text(rows)
            run('fixture-evidence', ['/bin/sh', 'mk/verify-metadata.sh', 'build-record',
                                     evidence / 'input.kv', evidence / 'build.kv'])
            (evidence / 'dependencies').write_bytes(b'')
            run('fixture-register', ['/bin/sh', 'mk/state.sh', 'register', root, manifest,
                                     evidence / 'build.kv', evidence / 'dependencies'])
            sdk_record = root / 'state/packages/aether-musl-sdk.tsv'
            sdk_before = sdk_record.read_bytes()
            stage = root / 'stage/aether-session-runtime'
            meta = stage / state.METADATA
            meta.mkdir(parents=True)
            (meta / 'inputs.json').write_bytes(b'{"profile":"AENMX009/ABI24"}\n')
            obj = stage / state.ARTIFACT
            obj.parent.mkdir(parents=True)
            obj.write_bytes(b'synthetic object data\n')
            (work / 'candidate.tar.gz').write_bytes(b'synthetic sealed material\n')
            with patch.object(state, 'SDK_RECORD', digest(sdk_record)):
                pin = state.register(work, run)
                state.verify(root, pin, run)
                self.assertEqual(sdk_record.read_bytes(), sdk_before)
                self.assertEqual(run('fixture-deps', ['/bin/sh', 'mk/state.sh', 'deps', root,
                                                       'aether-session-runtime']), b'aether-musl-sdk\n')
                with self.assertRaisesRegex(ValueError, 'runtime record'):
                    state.verify(root, '0' * 64, run)
                obj.write_bytes(b'drift\n')
                with self.assertRaises(ValueError):
                    state.verify(root, pin, run)
                obj.write_bytes(b'synthetic object data\n')
                binding = meta / 'sdk-binding.kv'
                binding.write_bytes(binding.read_bytes().replace(state.SDK_RECORD.encode(), b'0' * 64))
                changed = work / 'changed-evidence'
                changed.mkdir()
                changed_manifest = changed / 'manifest.tsv'
                run('changed-manifest', ['/bin/sh', 'mk/verify-metadata.sh', 'manifest',
                                         stage, changed_manifest])
                source = work / 'state-evidence/input.kv'
                rows = source.read_text().replace(
                    str((work / 'state-evidence/manifest.tsv').relative_to(REPO)),
                    str(changed_manifest.relative_to(REPO)))
                (changed / 'input.kv').write_text(rows)
                run('changed-build-record', ['/bin/sh', 'mk/verify-metadata.sh', 'build-record',
                                             changed / 'input.kv', changed / 'build.kv'])
                # This is a disposable synthetic record, deliberately replaced
                # to prove a self-consistent package cannot hide a stale binding.
                runtime_record = root / 'state/packages/aether-session-runtime.tsv'
                runtime_record.unlink()
                run('changed-register', ['/bin/sh', 'mk/state.sh', 'register', root,
                                         changed_manifest, changed / 'build.kv',
                                         work / 'state-evidence/dependencies'])
                changed_pin = digest(runtime_record)
                with self.assertRaisesRegex(ValueError, 'stale or malformed SDK binding'):
                    state.verify(root, changed_pin, run)
                sdk_record.write_bytes(sdk_before + b'changed\n')
                with self.assertRaisesRegex(ValueError, 'SDK record'):
                    state.verify(root, pin, run)
            self.assertEqual(len(calls), len({row['label'] for row in calls}))

    def test_work_and_file_boundaries(self):
        with tempfile.TemporaryDirectory(dir=REPO / 'work', prefix='session-state-') as folder:
            work = Path(folder)
            regular = work / 'regular'
            regular.write_bytes(b'content')
            link = work / 'link'
            link.symlink_to(regular)
            with self.assertRaises(ValueError):
                state.digest(link)
            with self.assertRaises(ValueError):
                state.init_sdk(Path('/tmp'), work, lambda *args: None)


if __name__ == '__main__':
    unittest.main()
