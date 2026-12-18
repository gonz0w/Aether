# SPDX-License-Identifier: BSD-2-Clause
"""Offline R1 source review controls. No upstream tool or network required."""
import contextlib
import hashlib
import importlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
review = importlib.import_module('check-r1-sources')


class ReviewTests(unittest.TestCase):
    def test_release_never_borrows_development_success(self):
        with patch.object(review, 'verify') as verify, contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(review.main(['--purpose', 'release', '--sources', '/absent',
                                          '--signatures', '/absent', '--gpg', '/none',
                                          '--gpgv', '/none']), 2)
            verify.assert_not_called()
            self.assertIn('development only', err.getvalue())

    def test_conflicting_purposes_cannot_clear_the_block(self):
        argv = ['--purpose', 'release', '--purpose', 'development', '--sources', '.',
                '--signatures', '.', '--gpg', '/none', '--gpgv', '/none']
        with patch.object(review, 'verify') as verify, contextlib.redirect_stderr(io.StringIO()), \
                contextlib.redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as refused:
            review.main(argv)
        self.assertEqual(refused.exception.code, 64)
        verify.assert_not_called()

    def test_candidate_must_be_selected_explicitly_and_cannot_release(self):
        base = ['--sources', '.', '--signatures', '.', '--gpg', '/none', '--gpgv', '/none']
        with patch.object(review, 'verify') as verify, contextlib.redirect_stderr(io.StringIO()):
            for args in (['--purpose', 'candidate'],
                         ['--purpose', 'development', '--candidate-inputs', '.']):
                with self.assertRaises(SystemExit) as refused:
                    review.main(base + args)
                self.assertEqual(refused.exception.code, 64)
            self.assertEqual(review.main(base + ['--purpose', 'release', '--candidate-inputs', '.']), 2)
            verify.assert_not_called()

    def test_descriptor_requires_signed_archive_identity(self):
        data = b'Source: toybox\nVersion: 1\nChecksums-Sha256:\n abc 123 source.tar\n'
        self.assertEqual(review.descriptor_files(data, 'toybox', '1'), {'source.tar': ('abc', 123)})
        for invalid in (data.replace(b'toybox', b'musl'), data.replace(b': 1', b': 2'),
                        data + b' abc 123 source.tar\n', data.replace(b'Sha256', b'Sha1')):
            with self.assertRaises(ValueError):
                review.descriptor_files(invalid, 'toybox', '1')

    def test_debian_signature_binds_both_fingerprints_rsa_sha512_and_class(self):
        for entry in review.PINS['debian'].values():
            signer, primary = entry['signer'], entry['primary']
            good = f'[GNUPG:] GOODSIG {signer[-16:]} test\n'
            valid = f'[GNUPG:] VALIDSIG {signer} 2026-01-01 1 0 4 0 1 10 01 {primary}\n'
            row = good + valid
            review.check_status(row, primary, '10', signer)
            for invalid in (good, valid, row + row, row + good, row.replace(' 10 ', ' 2 '),
                            row.replace(' 01 ', ' 00 '), row.replace(' 1 10 ', ' 17 10 '),
                            row.replace(signer, primary), row.replace(primary, signer),
                            row + '[GNUPG:] EXPKEYSIG expired\n'):
                with self.assertRaises(ValueError):
                    review.check_status(invalid, primary, '10', signer)

    def test_invalid_usage(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as refusal:
            review.main(['--purpose', 'other'])
        self.assertEqual(refusal.exception.code, 64)

    def test_wrong_primary_digest_or_ambiguous_result(self):
        primary = 'A' * 40
        row = f'[GNUPG:] VALIDSIG {primary} 2026-01-01 1 0 4 0 1 8 00 {primary}\n'
        review.check_status(row, primary, '8')
        for invalid in ('', row[:-5], row + row, row.replace(' 8 ', ' 2 '),
                        row.replace(primary, 'B' * 40), row.replace(' 00 ', ' 01 '),
                        row + '[GNUPG:] BADSIG foreign\n', '[GNUPG:] REVKEYSIG key\n' + row):
            with self.subTest(status=invalid), self.assertRaises(ValueError):
                review.check_status(invalid, primary, '8')

    def test_changed_missing_or_linked_input(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'source'
            expected = hashlib.sha256(b'original').hexdigest()
            with self.assertRaises(FileNotFoundError):
                review.checked(path, expected)
            path.write_bytes(b'original')
            self.assertEqual(review.checked(path, expected), b'original')
            link = path.with_name('link')
            link.symlink_to(path)
            with self.assertRaises(ValueError):
                review.checked(link, expected)
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                review.checked(path, expected)

    def test_wrong_notice_or_duplicate_member(self):
        def archive(count):
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w:gz') as stream:
                for _ in range(count):
                    member = tarfile.TarInfo('pkg/LICENSE')
                    member.size = 4
                    stream.addfile(member, io.BytesIO(b'text'))
            return data.getvalue()

        pin = hashlib.sha256(b'text').hexdigest()
        review.notice(archive(1), 'pkg/LICENSE', pin)
        for count, expected in ((0, pin), (1, '0' * 64), (2, pin)):
            with self.assertRaises(ValueError):
                review.notice(archive(count), 'pkg/LICENSE', expected)

    def test_reviewed_set(self):
        self.assertEqual({row[0] for row in review.materials()},
                         {'musl-1.2.6.tar.gz', 'zsh-5.9.2.tar.xz',
                          'ncurses-6.6.tar.gz', 'toybox-0.8.14.tar.gz'})
        self.assertEqual(len(review.PINS['sidecars']), 6)
        self.assertEqual(len(review.PINS['local']), 34)
        self.assertEqual(set(review.PINS['debian']), {'musl', 'toybox'})
        for name, digest in review.PINS['local'].items():
            with self.subTest(name=name):
                review.checked(review.ROOT / name, digest)


if __name__ == '__main__':
    unittest.main()
