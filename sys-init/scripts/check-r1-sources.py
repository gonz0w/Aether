#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check the four reviewed R1 sources and their notices offline."""
import argparse
import hashlib
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import tarfile
import tempfile

from bounded_tools import run_tool

ROOT = Path(__file__).resolve().parents[2]
PINS = json.loads(Path(__file__).with_name('r1-source-review.json').read_bytes())
MUSL_PRIMARY = '836489290BB6B70F99FFDA0556BCDB593020450F'


def checked(path, digest):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= 8 * 1024 * 1024:
        raise ValueError('expected a bounded regular file: ' + path.name)
    with path.open('rb') as stream:
        data = stream.read(info.st_size + 1)
    if len(data) != info.st_size or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('reviewed bytes differ: ' + path.name)
    return data


def materials():
    def record(name):
        return json.loads(checked(ROOT / name, PINS['local'][name]))

    musl = record('userland/docs/research/musl-1.2.6-evidence.json')
    yield ('musl-1.2.6.tar.gz', musl['sha256'], 'musl-1.2.6/COPYRIGHT',
           'b870108ec5e7790e9f9919064f1b9421d62d5f9b0e6c230c6adf7ea2da62e97b',
           ('musl-key.asc', 'musl_1.2.6.orig.tar.gz.asc', MUSL_PRIMARY, '2'))
    for item in record('userland/docs/zsh-consumer-v1.json')['sources']:
        name = Path(item['archive']).name
        key, algorithm = {'zsh': ('zsh-keyring.asc', '8'),
                          'ncurses': ('dickey-rsa3072.asc', '10')}[item['name']]
        yield (name, item['sha256'], name.split('.tar.')[0] + '/' + item['licence'],
               item['licence_sha256'], (key, name + '.asc', item['primary_signer'], algorithm))
    toybox = record('userland/experiments/toybox-reference/source.lock.json')
    yield (Path(toybox['archive']).name, toybox['sha256'], 'toybox-0.8.14/LICENSE',
           PINS['local']['pkg-mgr/recipes/wc/LICENSE'], None)


def notice(data, name, digest):
    # Only called on an exact archive match. Never extract a tree or follow a link.
    with tarfile.open(fileobj=io.BytesIO(data), mode='r:*') as archive:
        rows = [entry for entry in archive if entry.name == name]
        if len(rows) != 1 or not rows[0].isfile() or rows[0].size > 65536:
            raise ValueError('missing or ambiguous notice: ' + name)
        with archive.extractfile(rows[0]) as stream:
            if hashlib.sha256(stream.read()).hexdigest() != digest:
                raise ValueError('notice differs: ' + name)


def check_status(status, primary, algorithm, signer=None):
    # Detached upstream signatures or a clearsigned Debian descriptor. Bind both actual and primary fingerprint,
    # the digest algorithm and the signature class for this exact release.
    rows = [line.split() for line in status.splitlines() if line.startswith('[GNUPG:] ')]
    allowed = {'NEWSIG', 'KEY_CONSIDERED', 'SIG_ID', 'GOODSIG', 'VALIDSIG', 'TRUST_UNDEFINED'}
    if any(len(row) < 2 or row[1] not in allowed for row in rows):
        raise ValueError('unexpected signature status')
    valid = [row for row in rows if row[1] == 'VALIDSIG']
    if (len(valid) != 1 or len(valid[0]) != 12 or valid[0][2] != (signer or primary)
            or valid[0][9:] != [algorithm, '01' if signer else '00', primary]):
        raise ValueError('wrong signer, digest or signature count')

    if signer:
        good = [row[2:3] for row in rows if row[1] == 'GOODSIG']
        if good != [[signer[-16:]]] or valid[0][8] != '1':
            raise ValueError('expected a single RSA signature from the selected Debian subkey')


def descriptor_files(data, package, version):
    # Only parse the two byte-pinned, verified descriptors. No general control-file parser.
    lines = data.decode('utf-8').splitlines()
    if ('Source: ' + package not in lines or 'Version: ' + version not in lines
            or lines.count('Checksums-Sha256:') != 1):
        raise ValueError('wrong Debian source identity')
    files = {}
    for line in lines[lines.index('Checksums-Sha256:') + 1:]:
        if not line.startswith(' '):
            break
        digest, size, name = line.split()
        if name in files:
            raise ValueError('duplicate Debian archive')
        files[name] = (digest, int(size))
    return files


def candidate_sources(args, work, env):
    folder = args.candidate_inputs
    for package, pin in PINS['debian'].items():
        name = package + '_' + pin['version'] + '.dsc'
        data = checked(folder / name, pin['descriptor_sha256'])
        descriptor = work / name
        descriptor.write_bytes(data)
        ring = work / pin['key']
        ring.write_bytes(checked(folder / ring.name, pin['key_sha256']))
        status = run_tool([args.gpgv.resolve(strict=True), '--homedir', work, '--keyring', ring,
                           '--status-fd', '1', descriptor], env, work / 'debian.log', timeout=10, cwd=work)
        check_status(status.decode('utf-8', 'replace'), pin['primary'], '10', pin['signer'])
        files = descriptor_files(data, package, pin['version'])
        lock = json.loads(checked(ROOT / pin['lock'], PINS['local'][pin['lock']]))
        archive = lock['archive']
        raw = checked(folder / archive, lock['sha256'])
        if files.get(archive) != (lock['sha256'], len(raw)):
            raise ValueError('archive differs from signed descriptor')
        if package == 'musl':
            original, digest, member, expected, _ = next(materials())
            raw = checked(args.sources / original, digest)
            if files.get('musl_1.2.6.orig.tar.gz') != (digest, len(raw)):
                raise ValueError('musl source differs from signed descriptor')
            notice(raw, member, expected)
        else:
            notice(raw, 'toybox-0.8.15/LICENSE', PINS['local']['pkg-mgr/recipes/wc/LICENSE'])


def verify(args):
    for name, pin in PINS['local'].items():
        checked(ROOT / name, pin)
    with tempfile.TemporaryDirectory(prefix='aether-r1-review-') as folder:
        work = Path(folder)
        env = {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C', 'TMPDIR': folder}

        def sidecar(name):
            path = work / name
            path.write_bytes(checked(args.signatures / name, PINS['sidecars'][name]))
            return path

        if args.candidate_inputs:
            candidate_sources(args, work, env)
        for name, digest, member, expected, signature in materials():
            if args.candidate_inputs and name in ('musl-1.2.6.tar.gz', 'toybox-0.8.14.tar.gz'):
                continue
            data = checked(args.sources / name, digest)
            if signature:
                key, detached, primary, algorithm = signature
                # gpgv sees the same private snapshot as the archive reader.
                archive = work / name
                archive.write_bytes(data)
                ring = work / (name + '.gpg')
                run_tool([args.gpg.resolve(strict=True), '--homedir', folder, '--no-options',
                          '--batch', '--no-autostart', '--dearmor', '--output', ring, sidecar(key)],
                         env, work / 'key.log', timeout=10, cwd=work)
                status = run_tool([args.gpgv.resolve(strict=True), '--homedir', folder,
                                   '--keyring', ring, '--status-fd', '1', sidecar(detached), archive],
                                  env, work / 'verify.log', timeout=10, cwd=work)
                check_status(status.decode('utf-8', 'replace'), primary, algorithm)
            notice(data, member, expected)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, '[FAILED] Invalid arguments. See --help.\n')


def main(argv=None):
    parser = Parser(description=__doc__, allow_abbrev=False,
                    epilog='Example: check-r1-sources.py --purpose development --sources inputs '
                           '--signatures signatures --gpg /usr/bin/gpg --gpgv /usr/bin/gpgv. '
                           'See sys-init/docs/R1-SOURCE-REVIEW.md for input names and limits.')
    parser.add_argument('--version', action='version', version='%(prog)s 1')
    parser.add_argument('--purpose', action='append', required=True, choices=('development', 'candidate', 'release'))
    parser.add_argument('--candidate-inputs', type=Path, help='approved Debian keys, descriptors and archives')
    parser.add_argument('--sources', required=True, type=Path, help='local archive directory')
    parser.add_argument('--signatures', required=True, type=Path, help='local signature and key directory')
    parser.add_argument('--gpg', required=True, type=Path, help='trusted GnuPG executable')
    parser.add_argument('--gpgv', required=True, type=Path, help='trusted signature verifier')
    args = parser.parse_args(argv)
    if len(args.purpose) != 1:
        parser.error('select one purpose')
    if args.purpose == ['release']:
        print('[BLOCKED] These pins are for development only. See R1-SOURCE-REVIEW.md.', file=sys.stderr)
        return 2
    if (args.purpose == ['candidate']) != bool(args.candidate_inputs):
        parser.error('candidate requires its own inputs')
    try:
        verify(args)
    except FileNotFoundError as error:
        print('[BLOCKED] Missing input or tool:', ascii(error.filename), file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError, subprocess.SubprocessError, tarfile.TarError) as error:
        print('[FAILED] Source review stopped:', ascii(str(error)), file=sys.stderr)
        return 1
    if args.candidate_inputs:
        print('Four combined candidate sources, notices and local changes matched. Release blocked.')
        return 0
    print('Four development sources, notices and local changes matched.')
    print('musl has a legacy SHA-1 signature. Toybox has only a byte pin. Release blocked.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
