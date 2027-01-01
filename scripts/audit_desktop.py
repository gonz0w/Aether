# SPDX-License-Identifier: BSD-2-Clause
"""Audit two staged personal Slate profiles without booting or modifying them."""
import argparse
import io
import json
import os
from pathlib import Path
import re
import runpy
import struct
import subprocess
import sys
import tarfile
import tempfile

from desktop_notices import companion, locked_crates, trace_workers
from desktop_selection import (NETWORK_SLATE_R1, OFFLINE_SLATE_DEFAULTS, OFFLINE_SLATE_R1,
                               OFFLINE_SLATE_ORDER, PLANNED_NETWORK, PLANNED_OFFLINE)
from stage_desktop_network import NAMES, ORIGINS, PAYLOADS, PKG, PLAN_SHA, ROOT, encode, personal_plan

FIXTURES = ROOT / 'pkg-mgr/fixtures/desktop-development'
AUDIT_PIN = 'a57e81089ab5e91f81cb2e170db9fc2ec0f0ba81c05856a6f4a2312ada8adbd6'
OFFLINE_SNAPSHOT = '539f8ade31abe3e5eff5ea8cf07374537fd1787a62b6860f135a7f874482a485'
SNAP = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-snapshot.py'))
require, regular, digest = PKG['require'], PKG['regular'], PKG['digest']
HISTORY = {
    '597': (NETWORK_SLATE_R1, 2),
    '600': (OFFLINE_SLATE_R1, 2),
    '602': (OFFLINE_SLATE_DEFAULTS, 1),
    '603': (PLANNED_NETWORK, 1),
    'iso29': (PLANNED_OFFLINE, 2),
    'netiso246': (PLANNED_NETWORK, 2),
}


def static_elf(raw):
    require(raw[:6] == b'\x7fELF\x02\x01' and len(raw) >= 64 and
            struct.unpack_from('<HH', raw, 16) == (2, 62), 'expected x86_64 executable')
    offset = struct.unpack_from('<Q', raw, 32)[0]
    size, count = struct.unpack_from('<HH', raw, 54)
    require(size == 56 and count and offset + count * size <= len(raw), 'invalid program headers')
    types = {struct.unpack_from('<I', raw, offset + i * size)[0] for i in range(count)}
    require(1 in types and not types.intersection({2, 3}), 'dynamic or missing load segment')


def check_assets(xserver, terminal):
    return dict(keymap=check_keymap(xserver), terminal_font=check_terminal_font(terminal))


def check_keymap(xserver):
    sources = ROOT / 'userland/experiments/x11'
    keymap = runpy.run_path(str(sources / 'keymap.py'))
    pos = xserver.find(b'\x0fmkx\x16\x08\xff\x07')
    xkm = xserver[pos:pos + 12224]
    require(digest(xkm) == keymap['OUTPUT_PIN'], 'embedded keymap changed')
    keymap['check_xkm'](xkm)
    return digest(xkm)


def check_terminal_font(terminal):
    sources = ROOT / 'userland/experiments/x11'
    rows = re.findall(r'= \{([0-9, ]+)\}', (sources / 'terminal-font.h').read_text())
    font = bytes(7) + bytes(int(v) for row in rows for v in row.split(','))
    require(len(font) == 95 * 7 and font in terminal, 'embedded terminal glyphs changed')
    return digest(font)


def startup_plan(pins, desktop, files):
    require(pins in (PLANNED_OFFLINE, PLANNED_NETWORK, OFFLINE_SLATE_ORDER),
            'unknown selection')
    plan = personal_plan()
    expected = PLAN_SHA
    if pins == OFFLINE_SLATE_ORDER:
        # Only the manager changed. Never attribute either original boot to this stage.
        fixed, _ = PKG['load'](FIXTURES / 'installed-visible-personal-r1-defaults.json',
                               OFFLINE_SLATE_DEFAULTS[1])
        manager = 'installed/fvwm3'
        require(files.keys() == fixed['files'].keys() and
                {k for k in files if files[k] != fixed['files'][k]} == {manager},
                'unexpected order payload delta')
        plan['commit'] = desktop['commit']
        plan['files']['/usr/local/bin/fvwm3']['sha256'] = files[manager]
        expected = '9d4cc15282a9a12fa932cd069bd0cf9c023db14f850b68f3e5424c6da92ab60d'
    require(digest(encode(plan)) == expected and
            desktop == dict(commit=plan['commit'], plan_sha256=expected), 'wrong startup plan')
    return plan


def order_providers(root):
    rows, manifest, snapshot, assets = capture(root, OFFLINE_SLATE_ORDER)
    require(len(rows) == 131 and
            snapshot == '268c91d8b950a8d7699a20276a4887dd22386f6e063fa21bfde22d5d154fd114',
            'unexpected order snapshot')
    ledger, _ = PKG['load'](FIXTURES / 'personal-slate-audit.json', AUDIT_PIN)
    sources(ledger, manifest, {row['input']: row['sha256'] for row in rows.values()})
    return dict(snapshot=snapshot, embedded=assets, command=rows['usr/local/bin/FvwmCommand'],
                display=rows['usr/libexec/aether/aether-display'])


def capture(root, pins):
    evidence = root / 'desktop-evidence'
    manifest, _ = PKG['load'](evidence / 'origins.json', pins[0])
    receipt, _ = PKG['load'](evidence / 'payloads.json', pins[1])
    plan = startup_plan(pins, manifest['desktop'], receipt['files'])
    files, _ = SNAP['capture'](root, *pins)
    rows = {}
    for package in manifest['packages']:
        for item in package['files']:
            path = item['path']
            mode, raw = files[path]
            staged_mode = (root / 'stage' / package['name'] / path).lstat().st_mode & 0o7777
            require(path not in rows and staged_mode == mode == int(item['mode'], 8),
                    'unexpected mode or duplicate path')
            require(digest(raw) == receipt['files'][item['input']], 'payload mismatch')
            if mode == 0o755:
                static_elf(raw)
            rows[path] = dict(owner=package['name'], version=package['version'],
                              depends=package['depends'], input=item['input'], mode=item['mode'],
                              sha256=digest(raw), bytes=len(raw))
    require(set(rows) == {k for k in files if k.startswith('usr/')}, 'package membership')
    plan_files = {'/' + path: {key: row[key] for key in ('owner', 'sha256', 'mode')}
                  for path, row in rows.items() if row['input'].startswith('installed/')}
    require(plan_files == plan['files'], 'startup inventory changed')
    assets = check_assets(files['usr/libexec/aether/Xvfb'][1], files['usr/local/bin/aether-terminal'][1])
    return rows, manifest, SNAP['identity'](files), assets


def delta(offline, network, pins):
    added = {'usr/libexec/aether/' + key for key in NAMES}
    require(len(offline) == 131 and len(network) == 134 and network.keys() - offline.keys() == added
            and all(network.get(k) == v for k, v in offline.items()), 'changed personal payloads')
    for path in added:
        role = Path(path).name
        row = network[path]
        require(row['input'] == 'network/' + role and row['owner'] == 'aether-private-network'
                and row['mode'] == '0755' and row['sha256'] == pins[role], 'network role mismatch')


def replay(root, records):
    """Recheck the private receipts when available. Publish no host paths or raw logs."""
    for issue, directory in [('597', '246awake'), ('600', '29offline'),
                             ('602', 'defaults246'), ('603', 'plan246'),
                             ('iso29', 'iso29'), ('netiso246', 'netiso246')]:
        base = root / directory
        def read(name):
            return json.loads(regular(base / name))

        row = records[issue]
        pins = read('pins.json')
        seed = read('create/result.json')
        state = read('export.json' if issue == '597' else 'state.json')
        require((pins['manifest'], pins['receipt']) == HISTORY[issue][0] and
                regular(base / 'seed.log').decode().split()[0] == row['snapshot'] and
                seed['outcome'] == 'pass' and seed['seconds'] < 1500 and seed['disk'] == row['install']
                and state['kit'] == read('receipt.json')['pin'] == row['kit']
                and state['generation'] == len(row['boots']) and state['disk'] == row['export'],
                'install or final export drift ' + issue)
        for number, boot in enumerate(row['boots'], 1):
            phase = ('first', 'second')[number - 1]
            attempt = read(phase + '/attempt.json')
            result = read(phase + '/result.json')
            serial = regular(base / phase / 'serial.log')
            require(attempt['previous'] == boot['previous'] and attempt['kit'] == row['kit']
                    and attempt['identity'] == state['identity']
                    and attempt['generation'] == result['generation'] == number
                    and result['outcome'] == 'pass' and result['seconds'] < 180
                    and digest(serial) == result['serial'] == boot['serial']
                    and result['disk'] == boot['disk'], 'boot evidence drift ' + issue)
            if issue == 'netiso246':
                log = regular(base / phase / 'qemu.log')
                require(digest(log) == boot['qemu'] and
                        log.splitlines().count(b'[VM] Private network dialogue verified') == 1 and
                        b'UDP PASS during TCP' in log and b'TCP PEER PASS' in log and
                        log.splitlines()[-1] == f"[VM] Clean stop {number}. Disk SHA-256 {boot['disk']}".encode(),
                        'private network evidence drift')
                lines = serial.splitlines()
                require(lines.count(b'verified bytecount 0.1') == 2 and
                        lines.count(b'installed bytecount 0.1') == (1 if number == 1 else 0) and
                        b'workdir' in lines and b'cobalt' in lines and
                        lines.count(b'Colorset 2 fg #e5edf0, bg #883366') == 2,
                        'network persistence evidence drift')
            if issue in ('600', 'iso29'):
                require(b'ABSENT 1' in serial and (number == 2 or b'removed new local' in serial),
                        'missing package removal evidence')
            if issue == 'iso29':
                lines = serial.splitlines()
                expected = ([b'installed new local', b'new local', b'verified new local',
                             b'COK', b'RUN 6', b'removed new local', b'ABSENT 1'] if number == 1
                            else [b'ABSENT 1', b'DENIED 126'])
                require([line for line in lines if line in expected] == expected and
                        (number == 1 or b'COK' not in lines), 'offline lifecycle evidence drift')


def history(records, files, offline_id, network_id, network_manifest, roles):
    require(records.keys() == HISTORY.keys(), 'unexpected boot history')
    for issue, (pins, generations) in HISTORY.items():
        record = records[issue]
        require((record['manifest'], record['receipt']) == pins and
                len(record['boots']) == generations, 'wrong historical selection or boot count')
        if issue == 'netiso246':
            logs = [boot.get('qemu', '') for boot in record['boots']]
            require(all(PKG['sha'](log) for log in logs) and len(set(logs)) == generations,
                    'missing or repeated network transcript')
        disk = record['install']
        for boot in record['boots']:
            require(boot['previous'] == disk and disk != boot['disk'] and PKG['sha'](boot['serial']),
                    'broken stopped-disk chain')
            disk = boot['disk']
        require(record['export'] == disk, 'wrong export')
    require(network_id == records['603']['snapshot'] == records['netiso246']['snapshot'] and
            offline_id == OFFLINE_SNAPSHOT == records['iso29']['snapshot'] and
            all(r['snapshot'] != offline_id for key, r in records.items() if key != 'iso29'),
            'wrong snapshot coverage')
    fixed, _ = PKG['load'](FIXTURES / 'installed-visible-personal-r1-defaults.json',
                           OFFLINE_SLATE_DEFAULTS[1])
    old, _ = PKG['load'](FIXTURES / 'installed-visible-personal-r1-interactive.json',
                         OFFLINE_SLATE_R1[1])
    require(files == fixed['files'] and files.keys() == old['files'].keys() and
            {k for k in files if files[k] != old['files'][k]} ==
            {'installed/fvwm3', 'installed/FvwmMFL'}, 'unexpected historical payload change')

    # Reconstruct #597 from #600, excluding the subsequent #603 plan binding.
    earlier = {k: v for k, v in network_manifest.items() if k != 'desktop'}
    old['manifest_sha256'] = digest(encode(earlier))
    old['files'].update({'network/' + k: v for k, v in roles.items()})
    require((old['manifest_sha256'], digest(encode(old))) == NETWORK_SLATE_R1,
            'wrong historical network payloads')


def sources(ledger, manifest, files):
    for path, pin in ledger['local_inputs'].items():
        require(digest(regular(ROOT / path)) == pin, 'local source drift ' + path)
    client = ledger['command']
    go = ROOT / 'userland/experiments/go-runtime'
    require(client['sha256'] == files['installed/FvwmCommand'] and
            client['compiler_archive'] == manifest['host_compiler']['sha256'] and
            digest(regular(go / 'fvwmcommand/readonly.patch')) == client['patch'], 'Go selection drift')
    for name, pin in client['sources'].items():
        require(digest(regular(go / name)) == pin, 'Go source drift ' + name)
    notices = {k: v for k, v in files.items() if k.startswith('notices/')}
    require(len(notices) == 123 and len(set(notices.values())) == 74, 'notice inventory')
    groups = {}
    for group, archives in [('xvfb', [item['archive'] for item in manifest['inputs']]),
                            ('fvwm', ledger['desktop_sources'])]:
        for archive in archives:
            prefix = 'notices/' + group + '/' + archive.rsplit('.tar.', 1)[0] + '/'
            matches = sorted(k for k in notices if k.startswith(prefix))
            require(matches, 'uncovered source ' + archive)
            groups[group + '/' + archive] = matches
    require('notices/fvwm/freetype-2.14.3/docs/GPLv2.TXT' in notices and
            notices['notices/aether/LICENSE'] == digest(regular(ROOT / 'LICENSE')),
            'missing selected terms')
    return groups


def notice_members(path, pin, names):
    """Read only the requested regular files from the exact pinned archive."""
    raw = regular(path)
    require(digest(raw) == pin, 'changed archive ' + path.name)
    found = {}
    with tarfile.open(fileobj=io.BytesIO(raw)) as archive:
        for item in archive:
            if item.name in names:
                require(item.name not in found and item.isfile() and item.size <= 1024 * 1024,
                        'invalid notice member ' + item.name)
                found[item.name] = archive.extractfile(item).read()
    require(names and found.keys() == names, 'missing notice member in ' + path.name)
    return found


def compare_notices(bundle, expected, sources):
    require(sources.keys() == expected.keys(), 'notice source inventory changed')
    for name, pin in expected.items():
        require(digest(sources[name]) == pin, 'notice source changed ' + name)
        require(regular(bundle / name) == sources[name], 'notice bundle changed ' + name)


def verify_notice_sources(base, desktop, x11, clients, libraries, compiler_rt, musl, go):
    """Check the shared #574 notice files against the personal Slate inventory."""
    manifest, _ = PKG['load'](base / 'manifest.json', ORIGINS)
    ledger, _ = PKG['load'](FIXTURES / 'personal-slate-audit.json', AUDIT_PIN)
    fixed, _ = PKG['load'](FIXTURES / 'installed-visible-personal-r1-defaults.json',
                           OFFLINE_SLATE_DEFAULTS[1])
    expected = {k: v for k, v in fixed['files'].items() if k.startswith('notices/')}
    texts = {}
    server = {row['archive']: row['sha256'] for row in manifest['inputs']}
    for group, archives in [('xvfb', server), ('fvwm', ledger['desktop_sources'])]:
        prefix = 'notices/' + group + '/'
        for name, pin in archives.items():
            root = x11
            if group == 'fvwm':
                root = clients if (clients / name).exists() else libraries
            directory = name.rsplit('.tar.', 1)[0] + '/'
            members = {k[len(prefix):] for k in expected if k.startswith(prefix + directory)}
            for key, raw in notice_members(root / name, pin, members).items():
                texts[prefix + key] = raw

    def single(path, pin, key):
        return notice_members(path, pin, {key})[key]

    def blob(commit, name):
        return subprocess.check_output(['git', '--no-replace-objects', '-C', desktop, 'cat-file',
                                        'blob', commit + ':' + name], timeout=15,
                                       env=dict(os.environ, GIT_NO_LAZY_FETCH='1'))

    manager = personal_plan()['commit']
    package = 'notices/fvwm/aether-desktop/'
    for name in ('COPYING', 'THIRD_PARTY_NOTICES.md', 'libs/queue.h'):
        texts[package + Path(name).name] = blob(manager, name)
    header, end, _ = blob(manager, 'libs/cJSON.c').partition(b'*/')
    require(header.startswith(b'/*') and end, 'missing cJSON header')
    texts['notices/aether/cJSON-LICENSE.txt'] = header + end + b'\n'
    texts['notices/aether/LICENSE'] = regular(ROOT / 'LICENSE')
    texts['notices/aether/compiler-rt-LICENSE.TXT'] = single(
        compiler_rt, ledger['manager']['compiler_rt'], 'compiler-rt-21.1.8.src/LICENSE.TXT')
    copyright_musl = single(musl, 'd585fd3b613c66151fc3249e8ed44f77020cb5e6c1e635a616d3f9f82460512a',
                            'musl-1.2.6/COPYRIGHT')
    texts[package + 'COPYRIGHT.musl'] = texts['notices/aether/COPYRIGHT.musl'] = copyright_musl
    command = ledger['command']
    texts['notices/go-command-client/COPYING.desktop'] = blob(command['desktop'], 'COPYING')
    texts['notices/go-command-client/LICENSE.go'] = single(go, command['compiler_archive'], 'go/LICENSE')
    compare_notices(base / 'visible-bundle', expected, texts)
    return dict(paths=len(expected), distinct=len(set(expected.values())))


def notice_map(rows):
    # Conservative build families. Archive membership is not proof that every
    # member survived static linking. Include shared notices across package owners.
    prefixes = {
        'Xvfb': ('xvfb/', 'aether/'),
        'fvwm3': ('fvwm/', 'aether/'),
        'FvwmMFL': ('fvwm/', 'aether/'),
        'FvwmCommand': ('go-command-client/', 'aether/LICENSE'),
        'aether-terminal': ('aether/', 'xvfb/', 'fvwm/'),
        'aether-display': ('aether/',),
        **{role: ('aether/LICENSE',) for role in NAMES},
    }
    paths = {r['input'].removeprefix('notices/'): path for path, r in rows.items()
             if r['input'].startswith('notices/')}
    programs = {Path(path).name for path, r in rows.items() if r['mode'] == '0755'}
    require(programs == prefixes.keys(), 'unclassified executable')
    result = {name: sorted(path for key, path in paths.items() if key.startswith(prefix))
              for name, prefix in prefixes.items()}
    require(all(result.values()) and set().union(*result.values()) == set(paths.values()),
            'unmapped notices')
    return result


BASELINE_KIT = 'b2edd27cb9b370e478f0a370dbc05a2d680c2798908c0a5bf293a1a2ea1222d6'
BASELINE_COMMIT = 'ee97b178958ba0fdebbfacf064c4676ab4d83000'


def check_source_tree(commit, sources):
    """Compare the recorded path and byte inventory without a checkout or archive."""
    git = ['git', '--no-replace-objects', '--no-lazy-fetch']
    listing = subprocess.check_output([*git, 'ls-tree', '-rz', commit], cwd=ROOT, timeout=30)
    blobs = {}
    for entry in listing.split(b'\0')[:-1]:
        meta, path = entry.split(b'\t', 1)
        mode, kind, oid = meta.split()
        require(kind == b'blob' and mode in (b'100644', b'100755'), 'unexpected source type')
        blobs[path.decode()] = oid
    require(blobs.keys() == sources.keys(), 'source path inventory mismatch')
    # The frozen baseline has about 40 MB of source. Read the blobs in one Git call.
    data = subprocess.check_output([*git, 'cat-file', '--batch'], cwd=ROOT, timeout=30,
                                   input=b'\n'.join(blobs.values()) + b'\n')
    stream = io.BytesIO(data)
    for path, oid in blobs.items():
        actual, kind, length = stream.readline().split()
        require(actual == oid and kind == b'blob', 'unexpected source object')
        raw = stream.read(int(length))
        require(stream.read(1) == b'\n' and digest(raw) == sources[path], 'source drift ' + path)
    require(not stream.read(1), 'unexpected trailing Git output')


def verify_offline_baseline(root):
    """Replay the #583 offline kit against the public #589 source, without booting."""
    kit, _ = PKG['load'](root / 'kit.json', BASELINE_KIT)
    sources = None
    for stage, role, payload in [('seed', 'package-seed', 'seed'), ('cold', 'visible', 'system')]:
        directory = root / stage
        record, _ = PKG['load'](directory / 'candidate.json', kit[stage])
        require(record['role'] == role and record['files']['native-c.bin'] == kit['inputs'][payload],
                'wrong baseline role or payload')
        for name in ('install/aether.iso', 'install/bin/aether', 'native-c.bin', 'code.fd', 'vars-seed.fd'):
            require(digest(regular(directory / name)) == record['files'][name],
                    'baseline artifact drift ' + stage + '/' + name)
        if stage == 'seed':
            sources = record['sources']
        else:
            require(record['sources'] == sources, 'different baseline source maps')
    require(digest(regular(root / 'cold/owner.bin')) == kit['inputs']['peer'], 'baseline owner drift')
    check_source_tree(BASELINE_COMMIT, sources)


BOOT_MODULES = ('protection.bin', 'display.bin', 'lifecycle.bin', 'smp-supervisor.bin')


def image_contents(image):
    """Hash the original ISO payloads, leaving the generated boot catalog out."""
    with tempfile.TemporaryDirectory() as temp:
        tree = Path(temp).resolve() / 'tree'
        subprocess.run(['xorriso', '-osirrox', 'on', '-indev', image, '-extract', '/', tree],
                       check=True, capture_output=True, timeout=30)
        files = {path.relative_to(tree).as_posix(): digest(regular(path))
                 for path in tree.rglob('*') if path.is_symlink() or not path.is_dir()}
    files.pop('boot.catalog', None)
    expected = {'boot/aether', 'boot/native-c.bin', 'boot/LICENSE-Aether.txt',
                'boot/LICENSE-Limine.txt', 'boot/limine-uefi-cd.bin', 'EFI/BOOT/BOOTX64.EFI',
                'limine.conf', *('boot/' + name for name in BOOT_MODULES)}
    require(files.keys() == expected, 'unexpected desktop ISO inventory')
    return files


def repack_offline_baseline(root):
    """Check repeatable assembly from retained binaries. Never launch a guest."""
    verify_offline_baseline(root)
    version = json.loads(regular(ROOT / 'boot/dependencies.json'))['xorriso']
    tool = subprocess.run(['xorriso', '-version'], capture_output=True, text=True,
                          check=True, timeout=10)
    require(f'xorriso version   :  {version}' in tool.stdout.splitlines(), 'wrong xorriso version')
    results = {}
    for stage in ('seed', 'cold'):
        base = root.absolute() / stage
        install = base / 'install'
        original = image_contents(install / 'aether.iso')
        modules = [install / 'boot' / name for name in BOOT_MODULES]
        for path in modules:
            require(digest(regular(path)) == original['boot/' + path.name], 'changed module ' + path.name)
        for _ in range(2):
            with tempfile.TemporaryDirectory() as temp:
                output = Path(temp).resolve() / 'aether.iso'
                subprocess.run([sys.executable, '-B', ROOT / 'scripts/image.py', install / 'bin/aether',
                                output, *modules, base / 'native-c.bin'], cwd=ROOT, check=True,
                               env=dict(os.environ, AETHER_R1_SOURCE_IMAGE='1'), timeout=60,
                               umask=0o077,  # Match personal_vm.py even under a different shell mask.
                               capture_output=True)
                require(image_contents(output) == original, 'changed ISO contents ' + stage)
                pin = digest(regular(output))
                require(results.setdefault(stage, pin) == pin, 'unstable ISO assembly ' + stage)
    return results


def verify_kernel_rebuild(original, rebuilt):
    """Require the original kit records with only fixed-date ISO hashes substituted."""
    require(original.resolve() != rebuilt.resolve(), 'expected a separate rebuilt kit')
    images = repack_offline_baseline(original)
    kit, _ = PKG['load'](original / 'kit.json', BASELINE_KIT)

    def packed(record):
        return (json.dumps(record, sort_keys=True, separators=(',', ':')) + '\n').encode()

    for stage in ('seed', 'cold'):
        record, _ = PKG['load'](original / stage / 'candidate.json', kit[stage])
        record['files']['install/aether.iso'] = images[stage]
        expected = packed(record)
        require(regular(rebuilt / stage / 'candidate.json') == expected, 'rebuilt candidate drift ' + stage)
        kit[stage] = digest(expected)
        for name, pin in record['files'].items():
            require(digest(regular(rebuilt / stage / name)) == pin, 'rebuilt file drift ' + stage + '/' + name)
        for name in BOOT_MODULES:
            path = Path(stage) / 'install/boot' / name
            require(regular(original / path) == regular(rebuilt / path), 'rebuilt module drift ' + str(path))
    require(digest(regular(rebuilt / 'cold/owner.bin')) == kit['inputs']['peer'], 'rebuilt owner drift')
    require(regular(rebuilt / 'kit.json') == packed(kit), 'rebuilt kit drift')
    return digest(packed(kit))


TERMINAL_ARCHIVE = '3a0caf62b3a90f0ce5565dbdd599a3e5a57e3e0e91053ad31b902da6419bc9b9'


# The #629 owner recipe was replayed for #642 with the same system envelope.
DESKTOP_REFERENCE = 'cca42bf00343a7836ae08621254bcb0d92d805f0b6f4801726bde4b0e2003ce6'
SERIAL_OUTPUTS = 'c2b55b6fa6de105564eb3b85780b14a2aaa75f7f1bedff6b755e293787bf4609'


def serial_tools():
    report, _ = PKG['load'](ROOT / 'sys-init/docs/r1-host-29/outputs.json', SERIAL_OUTPUTS)
    paths = dict(bytecount='shell/development-bytecount.elf', runner='cc-fit/runner.stripped.elf',
                 cc='cc-fit/cc.stripped.elf', make='make-fit/make.stripped.elf',
                 wc='wc-fit/wc/wc.stripped.elf', zsh='shell/development-zsh.elf',
                 reference='owner/boot-data.bin')
    return {name: report['artifacts']['combined/' + path] for name, path in paths.items()}


def compare_tools(desktop, serial):
    shared = sorted(name for name in desktop if desktop[name] == serial[name])
    require(desktop.keys() == serial.keys() and shared == ['bytecount', 'runner'],
            'unexpected desktop and serial tool overlap')
    return shared


def check_desktop_reference(raw):
    require(len(raw) == 913618 and digest(raw) == DESKTOP_REFERENCE, 'desktop owner reference')


def check_desktop_shell(raw):
    import audit_capacity
    record, _ = PKG['load'](audit_capacity.RECORD, audit_capacity.PIN)
    require(digest(raw) == record['iso29']['shell'], 'desktop shell')


def desktop_encoder(work):
    """Stage only the #629 encoder and its fixed recipe inputs from local Git."""
    import audit_capacity
    for path in ('pkg-mgr/development_bundle.py', 'pkg-mgr/fixtures/native-bytecount-state/package.tsv',
                 'pkg-mgr/recipes/bytecount/bytecount.c', 'pkg-mgr/recipes/bytecount/source.kv',
                 'pkg-mgr/recipes/bytecount/LICENSE', 'pkg-mgr/recipes/wc/LICENSE',
                 'userland/experiments/package-hash-fit/build.py', 'sys-init/scripts/build-development-make.py'):
        data = subprocess.check_output(['git', '--no-replace-objects', '--no-lazy-fetch', 'show',
                                        audit_capacity.DESKTOP['iso29'] + ':' + path], cwd=ROOT, timeout=10)
        target = work / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    encoder = work / 'pkg-mgr/development_bundle.py'
    require(digest(regular(encoder)) == '6127f7aa15d54a6bf7efef56bb15a4bba1fa9025c705ce4415e01ceae837d565',
            'desktop encoder drift')
    return runpy.run_path(str(encoder))


def verify_desktop_tools(build, tools_lock):
    base = build / 'cc453'
    wc = base / 'combined/wc-fit-corrected'
    cc = base / 'cc-fit'
    make = base / 'combined/make-fit-corrected'
    shell = build / 'cc453shell'
    tools = digest(regular(tools_lock))
    fit, _ = PKG['load'](wc / 'receipt.json', 'aa89577e0391be1707f8e2381d5f767ab6aa6ad14ff0250bef12fcb42efbbce8')
    compiler, _ = PKG['load'](cc / 'receipt.json', 'e5e65d221352654906d6c2551d01c92ebc382edae9b67bc4057a5d1fa731194f')
    gnu, _ = PKG['load'](make / 'receipt.json', '38bee9f3d2df5887e7721ef60bfbaaed68ba714dca68af6b10faf5952fdf2be7')
    inputs = dict(bytecount=regular(shell / 'development-bytecount.elf'), wc=regular(wc / 'wc/wc.stripped.elf'),
                  cc=regular(cc / 'cc.stripped.elf'), runner=regular(cc / 'runner.stripped.elf'),
                  make=regular(make / 'make.stripped.elf'), zsh=regular(shell / 'development-zsh.elf'))
    check_desktop_shell(inputs['zsh'])
    with tempfile.TemporaryDirectory() as directory:
        bundle = desktop_encoder(Path(directory).resolve())
        pair = bundle['pack_pair'](inputs['bytecount'], inputs['wc'], tools, fit)
        frame = bundle['cc_frame'](inputs['cc'], regular(cc / 'COPYING'), inputs['runner'], tools, compiler, fit)
        inputs['reference'] = bundle['pack_make'](pair + frame, inputs['make'], regular(make / 'COPYING'),
                                                  tools, gnu, fit, cc=True)
    check_desktop_reference(inputs['reference'])
    desktop = {key: digest(raw) for key, raw in inputs.items()}
    return dict(iso29=desktop, shared=compare_tools(desktop, serial_tools()))


def verify_program_rebuild(base, work):
    receipt, _ = PKG['load'](base / 'payloads.json', PAYLOADS)
    require(receipt['manifest_sha256'] == ORIGINS, 'wrong package origins')
    plan = personal_plan()['files']
    for run in ('a', 'b'):
        require(digest(regular(work / run / 'terminal.a')) == TERMINAL_ARCHIVE,
                'terminal descriptor archive changed')
    results = {}
    for path in ('/usr/libexec/aether/aether-display', '/usr/local/bin/aether-terminal'):
        name = Path(path).name
        source = 'installed/' + name
        raw = regular(work / 'a' / name)
        require(raw == regular(work / 'b' / name) == regular(base / 'visible-bundle' / source),
                f'{name} rebuild differs')
        sha = digest(raw)
        require(receipt['files'][source] == sha and
                plan[path] == dict(owner=name, mode='0755', sha256=sha),
                f'{name} package mismatch')
        static_elf(raw)
        results[name] = sha
        if name == 'aether-terminal':
            results['terminal_font'] = check_terminal_font(raw)
    return results


COMMAND_REPORT = '193e915c4aa6057183f3f1f15dc3c8ca9a61375d4beef7fb22562614447ab42e'


def command_report(raw):
    report = json.loads(raw)
    require(json.dumps(report, indent=2).encode() == raw, 'unexpected command receipt encoding')
    checks = report['checks']
    require(len(checks) == 14, 'incomplete command checks')
    go = checks[0][0][0]
    scratch = go.removesuffix('/go/bin/go')
    root_arg = checks[-1][0][-1]
    kernel = '/kernel/native_elf.zig'
    root = root_arg.removeprefix('-Mnative_elf=').removesuffix(kernel)
    require(go == scratch + '/go/bin/go' and Path(scratch).is_absolute() and
            Path(scratch).name.startswith('fvwmcommand-') and Path(root).is_absolute() and
            root_arg == '-Mnative_elf=' + root + kernel, 'unknown command build paths')
    # Replace only complete path-bearing arguments, keeping flags and inputs pinned.
    admission = '/userland/experiments/go-runtime/admission.zig'
    paths = {go: '$TMP/go/bin/go', scratch + '=>aether': '$TMP=>aether',
             '-Mroot=' + root + admission: '-Mroot=$ROOT' + admission,
             root_arg: '-Mnative_elf=$ROOT' + kernel}
    for argv, status in checks:
        require(status == 0, 'failed command check')
        require(not any(arg in paths.values() for arg in argv), 'pre-normalized command path')
        argv[:] = [paths.get(arg, arg) for arg in argv]
    require(digest(encode(report)) == COMMAND_REPORT, 'changed command report')
    return report


def verify_command_rebuild(base, work):
    ledger, _ = PKG['load'](FIXTURES / 'personal-slate-audit.json', AUDIT_PIN)
    client = ledger['command']
    receipt, _ = PKG['load'](base / 'payloads.json', PAYLOADS)
    source = 'installed/FvwmCommand'
    original = regular(base / 'visible-bundle' / source)
    sha = digest(original)
    require(receipt['manifest_sha256'] == ORIGINS and
            receipt['files'][source] == sha == client['sha256'] and
            personal_plan()['files']['/usr/local/bin/FvwmCommand'] ==
            dict(owner='go-command-client', mode='0755', sha256=sha), 'command package mismatch')
    static_elf(original)
    for run in ('a', 'b'):
        require(regular(work / run / 'FvwmCommand') == original, 'command rebuild differs')
        report = command_report(regular(work / run / 'FvwmCommand.json'))
        require(report['bytes'] == len(original) and all(report[k] == v for k, v in client.items()),
                'command ledger mismatch')
    return sha


XVFB_OUTPUTS = '14dfb2f0da0cdf16a9d7c66d36fec539a96e8fa2026b563fb1638b92bb6eaef0'
XVFB_DESCRIPTOR = 'b3045914e07fe8a014cee7c0c9cfdbe4d6450a423c89f26f0cadaa1206a2e0a8'


def xvfb_outputs(run):
    report = json.loads(regular(run / 'server.json'))
    require(report['display_service'] is True and report['five_worker_server'] is False and
            report['launch_abi'] == 'aether-installed-af-unix-v1' and
            report['runtime']['profile'] == 'desktop-runtime-v1' and
            report['compile_failures'] == [] and len(report['checks']) == 568 and
            all(check['status'] == 0 for check in report['checks']), 'wrong Xvfb build profile or checks')
    require(digest(regular(run / 'descriptor.a')) == XVFB_DESCRIPTOR, 'changed Xvfb descriptor')
    outputs = {}
    for path in (run / 'server').iterdir():
        raw = regular(path)
        outputs[path.name] = dict(bytes=len(raw), sha256=digest(raw))
    require(outputs == report['outputs'], 'Xvfb receipt differs from files')
    # The link map includes absolute paths to the recipe's temporary directory.
    require(outputs.pop('Xvfb.map', {}).get('bytes'), 'missing Xvfb link map')
    require(digest(encode(outputs)) == XVFB_OUTPUTS, 'changed Xvfb outputs')
    return outputs


def verify_xvfb_rebuild(base, work):
    receipt, _ = PKG['load'](base / 'payloads.json', PAYLOADS)
    source = 'installed/Xvfb'
    original = regular(base / 'visible-bundle' / source)
    sha = digest(original)
    require(receipt['manifest_sha256'] == ORIGINS and receipt['files'][source] == sha and
            personal_plan()['files']['/usr/libexec/aether/Xvfb'] ==
            dict(owner='xvfb-aether', mode='0755', sha256=sha), 'Xvfb package mismatch')
    static_elf(original)
    for run in ('a', 'b'):
        outputs = xvfb_outputs(work / run)
        require(regular(work / run / 'server/Xvfb.elf') == original, 'Xvfb rebuild differs')
    return dict(server=sha, archive=outputs['libxvfb-server.a']['sha256'], keymap=check_keymap(original))


def verify_owner_rebuild(kit_root, work):
    """Compare the two #574 cross-links to the supervisor retained in the #583 kit."""
    kit, _ = PKG['load'](kit_root / 'kit.json', BASELINE_KIT)
    owner = regular(kit_root / 'cold/owner.bin')
    require(digest(owner) == kit['inputs']['peer'], 'wrong baseline supervisor')
    programs = PKG['installed_programs'](work / 'stage', ORIGINS, PAYLOADS)
    require(set(programs) == {'manager', 'module', 'xserver', 'goclient', 'display', 'terminal'},
            'wrong desktop roles')
    expected = {role: dict(bytes=len(raw), sha256=digest(raw)) for role, raw in programs.items()}
    first = regular(work / 'a.json')
    require(first == regular(work / 'b.json'), 'different supervisor reports')
    for name in ('a.bin', 'b.bin'):
        require(regular(work / name) == owner, 'different supervisor binary ' + name)
    report = json.loads(first)
    require(report['raw_sha256'] == kit['inputs']['peer'] and report['installed'] == expected and
            report['entry'] == 'joint' and report['native_executed'] is False, 'wrong supervisor selection')
    stack = report['stack']
    require(0 < len(owner) == report['code_bytes'] <= report['code_budget'] == 65536 and
            0 < report['runtime_bytes'] <= 4096 and stack['status'] == 'pass' and
            0 < stack['entry_stack_bytes'] <= stack['usable_stack_bytes'] == 65528,
            'supervisor measurement outside limits')
    return report['raw_sha256']


def verify_companion(root, report_sha256):
    """Read back the exact Slate notice set against a separately held report pin."""
    report, _ = PKG['load'](root / 'audit.json', report_sha256)
    notices = report['companion']
    require(report['scope'] == 'personal Slate host audit' and
            isinstance(notices, dict) and len(notices) == 12 and 'audit.json' not in notices,
            'expected the Slate report and twelve notices')
    require({path.name for path in root.iterdir()} == {'audit.json', *notices},
            'companion inventory mismatch')
    for name, expected in notices.items():
        require(digest(regular(root / name)) == expected, 'changed companion notice ' + name)
    return report


# Published installer and cold ISO identities in docs/DESKTOP-AUDIT.md.
ISO_PAIRS = {
    'iso29': ('750115395922e3db361ecb1a6e2c2d76cc06b3f8c7786ed523995564dcc96782',
              'a8f33f4d2ea602bb5553e40c1d27a35d7c88710849870dd15aedd9cdabe50386'),
    'netiso246': ('2877fc4bbd8e86b29201d8948766c18a95f2387b7d52f27e706edd51cd1d8f3f',
                  'b6be7d65fd335298c83d2b5c0d2b6c78f9f49057e1451664d2749e7d003e8927'),
}


def check_iso_receipt(key, selection, row, visible, receipt, seed, cold, state):
    network = key == 'netiso246'
    pins = (row['manifest'], row['receipt'])
    require(tuple(selection['pins']) == pins == HISTORY[key][0] ==
            (visible['origins'], visible['receipt']) and
            selection['snapshot'] == row['snapshot'] == visible['snapshot'] and
            visible['desktop_personal'] is True and visible['desktop_network'] is network,
            'companion selection mismatch ' + key)
    kit = receipt['kit']
    packed = (json.dumps(kit, sort_keys=True, separators=(',', ':')) + '\n').encode()
    require(digest(packed) == receipt['pin'] == row['kit'] == state['kit'] and
            ('private_peer' in kit) == network, 'kit mismatch ' + key)
    installer, system = ISO_PAIRS[key]
    folder = 'combined-kit' if network else 'serial-kit'
    base = f'userland/build/{key}/{folder}'
    require(seed['role'] == 'package-seed' and cold['role'] == 'visible' and
            seed['files']['native-c.bin'] == kit['inputs']['seed'] and
            cold['files']['native-c.bin'] == kit['inputs']['system'] and
            seed['files']['install/aether.iso'] == installer ==
            receipt['files'][base + '/seed/install/aether.iso'] and
            cold['files']['install/aether.iso'] == system ==
            receipt['files'][base + '/cold/install/aether.iso'], 'ISO input mismatch ' + key)
    boot = {name: cold['files'][name] for name in ('code.fd', 'vars-seed.fd', 'install/aether.iso')}
    if network:
        boot['private_peer'] = kit['private_peer']
    require(state['boot'] == receipt['boot'] == boot and state['disk'] == row['export']
            and state['generation'] == len(row['boots']), 'final boot mismatch ' + key)


def verify_iso_receipts(root, report_sha256, history_root):
    """Compare saved notices with both retained kit summaries, without opening images."""
    report = verify_companion(root, report_sha256)
    ledger, _ = PKG['load'](FIXTURES / 'personal-slate-audit.json', AUDIT_PIN)
    for key, profile in [('iso29', 'offline'), ('netiso246', 'network')]:
        def read(name):
            return json.loads(regular(history_root / key / name))

        check_iso_receipt(key, report[profile], ledger['boots'][key], read('engine.log')['visible'],
                          read('receipt.json'), read('seed-inputs.json'), read('cold-inputs.json'),
                          read('state.json'))


def audit(args):
    ledger, _ = PKG['load'](FIXTURES / 'personal-slate-audit.json', AUDIT_PIN)
    require(not args.output.exists() and not args.output.is_symlink(), 'fresh output required')
    for root in (args.offline, args.network):
        require(not args.output.resolve().is_relative_to(root.resolve()), 'output inside package')
    if args.history:
        replay(args.history, ledger['boots'])
    texts = companion(args.crates, args.rust_docs)
    trace = trace_workers(args.cargo_target, ledger['network'])
    offline, manifest, offline_id, assets = capture(args.offline, PLANNED_OFFLINE)
    network, network_manifest, network_id, _ = capture(args.network, PLANNED_NETWORK)
    delta(offline, network, ledger['network'])
    files = {row['input']: row['sha256'] for row in offline.values()}
    history(ledger['boots'], files, offline_id, network_id, network_manifest, ledger['network'])
    groups = sources(ledger, manifest, files)
    report = dict(embedded=assets, scope='personal Slate host audit', release_qualified=False,
                  offline=dict(pins=PLANNED_OFFLINE, snapshot=offline_id, payloads=131, exact_cold_boot='iso29',
                               identical_payloads_to=602),
                  network=dict(pins=PLANNED_NETWORK, snapshot=network_id, payloads=134, exact_cold_boot='netiso246'),
                  plan=personal_plan(), input_pins=ledger,
                  installed_notice_paths=notice_map(network),
                  freetype_manager_terms='GPL version 2 route (later versions offered)',
                  companion_for=[*NAMES, 'aether-display'], xvfb_sources=manifest['inputs'],
                  host_compiler=manifest['host_compiler'], source_notices=groups,
                  cargo_archives=locked_crates(), optimized_source_locations=trace,
                  companion={k: digest(v) for k, v in texts.items()}, inventory=network)
    args.output.mkdir(mode=0o700)
    for name, raw in texts.items():
        (args.output / name).write_bytes(raw)
    encoded = encode(report)
    (args.output / 'audit.json').write_bytes(encoded)
    verify_companion(args.output, digest(encoded))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--history', type=Path, help='also replay retained private boot receipts')
    for option in ('offline', 'network', 'crates', 'rust-docs', 'cargo-target', 'output'):
        parser.add_argument('--' + option, type=Path, required=True)
    audit(parser.parse_args())
