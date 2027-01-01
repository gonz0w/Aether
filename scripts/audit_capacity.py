# SPDX-License-Identifier: BSD-2-Clause
"""Compare recorded #410 and installed Slate capacity evidence without booting."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess

ROOT = Path(__file__).resolve().parents[1]
RECORD = ROOT / 'docs/capacity-evidence.json'
LEDGER = ROOT / 'pkg-mgr/fixtures/desktop-development/personal-slate-audit.json'
OUTPUTS = ROOT / 'sys-init/docs/r1-combined-outputs.json'
PIN = 'd7d31c33c989e442ba9e0b0071403d49cf8bac8c26c81c96f7287eb1a1f48b2b'
SYSTEM = '970cf280f694574f345a4163ec152c7a6f00346c'
DESKTOP = {'iso29': '78acb5107bfecb6ce8faff05a64ea3478724a4ee',
           'netiso246': '04cff1839c5f6d706f5022c4f58a8954001d2392'}
STAGES = ('seed', 'half', 'full', 'free', 'cold')
FS = 'userland/experiments/filesystem-service/'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def source(commit, path):
    return subprocess.run(['git', '--no-replace-objects', 'show', commit + ':' + path],
                          cwd=ROOT, check=True, timeout=10, stdout=subprocess.PIPE).stdout


def check_sources():
    shared = ('pkg-mgr/development_local.rs', 'pkg-mgr/development_name.rs',
              'scripts/openzfs_namespace.py')
    changed = ('pkg-mgr/development.rs', FS + 'development-store.rs',
               FS + 'development-engine-policy.rs')
    drift = []
    for path in shared + changed:
        reference = source(SYSTEM, path)
        offline, network = [source(commit, path) for commit in DESKTOP.values()]
        require(offline == network, 'historical desktop source drift ' + path)
        if offline != (ROOT / path).read_bytes():
            drift.append(path)
        require((reference == offline) == (path in shared), 'unexpected source comparison ' + path)
    local = source(SYSTEM, shared[0])
    require(all(token in local for token in (
        b'const HEADER: usize = 64;', b'const PROGRAM: usize = 65536;',
        b'const LOCAL_COUNT: usize = 8;', b'b"ALP1"', b'if count >= 16 {',
        b'if locals >= LOCAL_COUNT', b'b"purge-"', b'self.local_capacity(root)?')),
        'local package bounds')
    for commit in (SYSTEM, *DESKTOP.values()):
        policy = source(commit, FS + 'development-engine-policy.rs')
        store = source(commit, FS + 'development-store.rs')
        require(b'const HOME_BYTES: usize = if cfg!(fs_development_cc) { 65536 }' in policy
                and b'const LIMIT: usize = if cfg!(fs_development_cc) { 65536 }' in store,
                'ordinary home limit')
        if commit != SYSTEM:
            require(b'name == b"fvwm/config"' in store and b'{ 4095 } else { LIMIT }' in store,
                    'personal configuration exception')
        builder = source(commit, 'sys-init/scripts/build-persistent-zsh.py')
        require(b"PROFILES['development-cc'] = dict(magic=b'AENFS018'" in builder,
                'compiler envelope drift')
    require(digest((ROOT / 'sys-init/tests/capacity-files.c').read_bytes()) ==
            'fe358ccfda7b020fa6b25d47e6b055f5b8a0b37e2bf11b7ac00c38d7e0164335',
            'capacity probe drift')
    require(not drift, 'current desktop source drift ' + ', '.join(drift))


def listings(serial):
    lines = serial.splitlines()
    result = []
    for i, line in enumerate(lines):
        if b'pkg list; print LIST $?' in line:
            end = lines.index(b'LIST 0', i + 1)
            result.append([entry.decode('ascii') for entry in lines[i + 1:end] if entry])
    return result


def replay(compiler, desktop):
    """Project compact observations from retained, private, stopped-run receipts."""
    rows = []
    for stage in STAGES:
        path = compiler / ('capacity-' + stage)
        payload = path.with_suffix('.json').read_bytes()
        row = json.loads(payload)
        uart = path.with_suffix('.uart').read_bytes()
        lines = uart.splitlines()
        require(row['mode'] == path.name and row['status'] == 'passed'
                and row['observed']['export'] == 'confirmed' and row['observed']['clean_halt']
                and row['command'][row['command'].index('-m') + 1] == '256M'
                and b'READ 0' in lines, 'compiler boot ' + stage)
        if not rows:
            disk = row['disk']
            require(b'FILL 0' in lines, 'file boundary')
        if stage == 'full':
            require(b'FULL 1' in lines and any(line.endswith(
                b'no space left on device: /dev/pkg/install/slot9') for line in lines), 'refusal')
        require(row['disk'] == disk, 'compiler disk changed')
        rows.append(dict(before=row['before'], after=row['after'], iso=row['iso'],
                         receipt=digest(payload), serial=digest(uart), count=row['observed']['local_count']))
    result = {'compiler': rows}
    for key in DESKTOP:
        base = desktop / key
        kit = read(base / 'receipt.json')['kit']
        install = read(base / 'install.json')
        cold = read(base / 'cold-inputs.json')
        engine = read(base / 'engine.log')
        visible = engine['visible']
        pack = (base / ('pack-serial.py' if key == 'iso29' else 'pack-home.py')).read_bytes()
        shell = re.search(rb"assert image.digest\(shell\)=='([a-f0-9]{64})'", pack)
        require(shell and b"image.pack_envelope('development-cc'," in pack, 'compiler pack recipe')
        require(install['result']['sha256'] == kit['seed'] and install['result']['outcome'] == 'pass'
                and install['result']['ram_mib'] == cold['ram_mib'] == 512
                and cold['files']['native-c.bin'] == kit['inputs']['system']
                and engine['role'] == 'development-cc' and visible['desktop_personal']
                and visible['desktop_network'] == (key == 'netiso246'), 'profile ' + key)
        boots = []
        for phase in ('first', 'second'):
            serial = (base / phase / 'serial.log').read_bytes()
            require(b'verified bytecount 0.1' in serial.splitlines(), 'missing catalog verification')
            boots.append(dict(serial=digest(serial), listings=listings(serial)))
        packed = (json.dumps(kit, sort_keys=True, separators=(',', ':')) + '\n').encode()
        result[key] = dict(initial=install['initial'], kit=digest(packed), snapshot=visible['snapshot'],
                           manifest=visible['origins'], receipt=visible['receipt'], boots=boots,
                           iso=cold['files']['install/aether.iso'], envelope=kit['inputs']['system'],
                           engine=engine['engine_sha256'], shell=shell[1].decode(),
                           limits=engine['development'])
    return result


def compare(records, outputs, ledger):
    rows = records['compiler']
    require([r['count'] for r in rows] == [0, 4, 8, 8, 8], 'compiler membership')
    require(all(a['after'] == b['before'] for a, b in zip(rows, rows[1:])), 'compiler disk chain')
    require(rows[-1]['receipt'] == 'f64e59b3055279b80cdf9ed30a487ee5ba46659485f1bcf413dfa405fe702a76',
            'final export')
    artifacts = outputs['artifacts']
    iso = artifacts['combined/iso/image/aether.iso']
    require(all(r['iso'] == iso for r in rows), 'compiler ISO')
    for field, path in [('iso', 'iso/image/aether.iso'), ('engine', 'engine/filesystem.elf'),
                        ('envelope', 'iso/envelope.bin')]:
        require(len({artifacts['combined/' + path], *(records[k][field] for k in DESKTOP)}) == 3,
                'unexpected shared ' + field)
    require(records['iso29']['shell'] == records['netiso246']['shell']
            != artifacts['combined/shell/development-zsh.elf'], 'Zsh recipe identity')
    for key in DESKTOP:
        profile = records[key]
        history = ledger['boots'][key]
        require(profile['initial'] == rows[0]['before'], 'initial disk')
        require(all(profile[k] == history[k] for k in ('kit', 'snapshot', 'manifest', 'receipt')),
                'desktop selection ' + key)
        one, two = history['boots']
        require(history['install'] == one['previous'] and one['disk'] == two['previous']
                and two['disk'] == history['export'], 'desktop disk chain')
        require([b['serial'] for b in profile['boots']] == [one['serial'], two['serial']],
                'serial identity')
        limits = profile['limits']
        require(limits['home_file_bytes'] == 65536 and limits['package_file_bytes']['local'] == 65600
                and limits['interactive'] and limits['grants'] == ['/pkg', '/home'], 'engine limits')
        catalog = ['bytecount 0.1']
        expected = [[catalog + ['new local'], catalog], [catalog]] if key == 'iso29' else [[], []]
        require([b['listings'] for b in profile['boots']] == expected, 'observed package lists')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--replay', nargs=2, type=Path, metavar=('QUAL410', 'DESKTOP_RUNS'))
    args = parser.parse_args()
    data = RECORD.read_bytes()
    require(digest(data) == PIN, 'capacity evidence drift')
    records = json.loads(data)
    require(digest(OUTPUTS.read_bytes()) ==
            '2c75752f30058625142fa050b1e6bd08f1841a7be9609750dc2c0d228e7a7620', 'compiler pins')
    require(digest(LEDGER.read_bytes()) ==
            'a57e81089ab5e91f81cb2e170db9fc2ec0f0ba81c05856a6f4a2312ada8adbd6', 'Slate ledger')
    compare(records, read(OUTPUTS), read(LEDGER))
    check_sources()
    if args.replay:
        require(replay(*args.replay) == records, 'private replay differs')
        print('Private receipt replay passed.')
    print('Shared ALP1 code, eight local slots, 16-entry directory guard, 65536-byte ordinary home limit.')
    print('Same initial disk. Distinct engines, AENFS018 envelopes and ISOs.')
    print('Offline listed one local then none. Network has no local listing. Initial occupancy unknown.')
    print('These records alone cannot verify desktop capacity. See docs/DESKTOP-AUDIT.md for the separate offline run.')


if __name__ == '__main__':
    main()
