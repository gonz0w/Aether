# SPDX-License-Identifier: BSD-2-Clause
"""Check installed service selection without a toolchain, device or guest."""
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
import runpy
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / name) for name in ('scripts', 'pkg-mgr/tests', 'pkg-mgr')]
import r1_openzfs_engine as engine
import first_boot
import installed_session
import base_install
import offline_base_test as fixture


class InstalledEngine(unittest.TestCase):
    def test_personal_slate_plan_and_pins(self):
        from desktop_selection import PLANNED_OFFLINE, PLANNED_NETWORK, offline_slate, network_slate
        from stage_desktop_network import personal_plan
        plan = personal_plan()
        self.assertEqual(len(plan['argv']), 9)
        self.assertIn('ClickToFocus', plan['argv'][6])
        fixed = ROOT / 'pkg-mgr/fixtures/desktop-development/installed-visible-personal-r1-defaults.json'
        files = json.loads(fixed.read_bytes())['files']
        self.assertEqual(sorted(item['sha256'] for item in plan['files'].values()),
                         sorted(v for k, v in files.items() if k.startswith('installed/')))
        for select, pins, net in [(offline_slate, PLANNED_OFFLINE, False),
                                  (network_slate, PLANNED_NETWORK, True)]:
            self.assertTrue(select(pins, net))
            for bad, mode in [(pins, not net), (pins[:1], net), (pins[1:], net),
                              ((PLANNED_NETWORK[0], PLANNED_OFFLINE[1]), net)]:
                with self.assertRaises(ValueError):
                    select(bad, mode)

    def test_client_order_matches_the_frozen_offline_receipt(self):
        from desktop_selection import OFFLINE_SLATE_ORDER, offline_slate, network_slate
        from stage_desktop_network import encode
        # Desktop #699 replaced just the manager and bound a new personal plan.
        fixture = ROOT / 'pkg-mgr/fixtures/desktop-development/installed-visible-personal-r1-defaults.json'
        receipt = json.loads(fixture.read_bytes())
        receipt['files']['installed/fvwm3'] = '141d033e36dce8c7028551136bc42877e175be80fe631f9f745b56bd8739bf01'
        origins = '9004a7cd533348b6fb97c7000ac779139c9e98b7e5ac7e7cf495addab8888025'
        receipt['manifest_sha256'] = origins
        pins = (origins, hashlib.sha256(encode(receipt)).hexdigest())
        self.assertEqual(pins, OFFLINE_SLATE_ORDER)
        self.assertTrue(offline_slate(list(pins), False))
        self.assertFalse(network_slate(pins, False))

    def test_client_order_refuses_network_and_mixed_pins_before_capture(self):
        from desktop_selection import (OFFLINE_SLATE_ORDER, OFFLINE_SLATE_DEFAULTS,
                                       PLANNED_OFFLINE, PLANNED_NETWORK)
        pins = OFFLINE_SLATE_ORDER
        invalid = [pins[:1], pins[1:], pins[::-1], pins + ('extra',)]
        for other in (OFFLINE_SLATE_DEFAULTS, PLANNED_OFFLINE, PLANNED_NETWORK):
            invalid.extend([(pins[0], other[1]), (other[0], pins[1])])
        for network in (False, True):
            for pair in invalid + ([pins] if network else []):
                with self.subTest(pair=pair, network=network), self.assertRaisesRegex(
                        ValueError, 'Slate.*requires'):
                    engine.visible_inputs(None, pair, desktop_network=network)

    def test_personal_delta_checks_bytes_modes_and_exact_membership(self):
        from stage_desktop_network import verify_delta
        offline = {'usr/' + str(i): (0o644, b'x') for i in range(131)}
        roles = {'usr/libexec/aether/' + name: (0o755, name.encode())
                 for name in ('netdrv', 'netstack', 'netcheck')}
        network = offline | roles
        verify_delta(offline, network, roles)
        for change in [{'usr/1': (0o755, b'x')}, {'usr/1': (0o644, b'y')},
                       {'usr/extra': (0o644, b'x')}, {'usr/libexec/aether/netdrv': (0o755, b'x')}]:
            with self.assertRaises(ValueError):
                verify_delta(offline, network | change, roles)
        for path in ('usr/2', 'usr/libexec/aether/netcheck'):
            with self.assertRaises(ValueError):
                verify_delta(offline, {k: v for k, v in network.items() if k != path}, roles)

    def test_offline_r1_changes_only_the_seat_and_refuses_network(self):
        from desktop_selection import OFFLINE_SLATE_R1, offline_slate
        fixtures = ROOT / 'pkg-mgr/fixtures/desktop-development'
        stock = json.loads((fixtures / 'installed-visible-personal-r1.json').read_bytes())
        raw = (fixtures / 'installed-visible-personal-r1-interactive.json').read_bytes()
        actual = json.loads(raw)
        pins = (actual['manifest_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(pins, OFFLINE_SLATE_R1)
        stock['files']['installed/aether-display'] = (
            'fb5431c57c0ccc13917151b9096ebea09ee994bcdf21808e689995235e7e0e7d')
        self.assertEqual(actual, stock)
        self.assertTrue(offline_slate(pins, False))
        self.assertFalse(offline_slate((pins[0], 'previous'), False))
        for pair, network in ((pins, True), (pins[::-1], False), (pins[1:], False)):
            with self.assertRaises(ValueError):
                offline_slate(pair, network)

    def test_offline_defaults_replaces_only_the_matched_pair(self):
        from desktop_selection import OFFLINE_SLATE_DEFAULTS, offline_slate
        fixtures = ROOT / 'pkg-mgr/fixtures/desktop-development'
        old = json.loads((fixtures / 'installed-visible-personal-r1-interactive.json').read_bytes())
        raw = (fixtures / 'installed-visible-personal-r1-defaults.json').read_bytes()
        new = json.loads(raw)
        for key in ('installed/fvwm3', 'installed/FvwmMFL'):
            self.assertNotEqual(old['files'].pop(key), new['files'].pop(key))
        self.assertEqual(old, new)
        pins = (new['manifest_sha256'], hashlib.sha256(raw).hexdigest())
        self.assertEqual(pins, OFFLINE_SLATE_DEFAULTS)
        self.assertTrue(offline_slate(pins, False))
        for pair, network in ((pins, True), (pins[::-1], False), (pins[1:], False)):
            with self.assertRaises(ValueError):
                offline_slate(pair, network)

    def test_each_slate_receipt_selects_its_own_network_package(self):
        from desktop_selection import network_slate
        from stage_desktop_network import SLATE_PAYLOADS
        fixtures = ROOT / 'pkg-mgr/fixtures/desktop-development'
        expected = {
            'personal': '2ad6e091545f4f367702e860647248329e6411b627ec5bad3f263c738bff0cee',
            'personal-r1': '595d2fd5fe023cefbbe9f379112c59cdd4c01695e86e8496db985d05aec95cb4',
        }
        missing = ROOT / 'does-not-exist-personal-network-input'
        self.assertEqual(len(SLATE_PAYLOADS), len(expected))
        for name, receipt in expected.items():
            data = (fixtures / f'installed-visible-{name}.json').read_bytes()
            source = hashlib.sha256(data).hexdigest()
            manifest, payload = SLATE_PAYLOADS[source]
            self.assertEqual(payload, receipt)
            self.assertTrue(network_slate((manifest, payload), True))
            for pins, network in [((manifest, payload), False), ((manifest,), True),
                                  ((manifest, source), True),
                                  ((json.loads(data)['manifest_sha256'], payload), True)]:
                with self.subTest(pins=pins, network=network), self.assertRaisesRegex(
                        ValueError, 'matching pins and networking'):
                    engine.visible_inputs(missing, pins, desktop_network=network)

    def test_network_roles_are_bound_to_authenticated_snapshot(self):
        pkg = runpy.run_path(str(ROOT / 'pkg-mgr/tools/desktop-development.py'))
        paths = dict(pkg['PROGRAMS'], goclient='usr/local/bin/FvwmCommand') | pkg['VISIBLE_PROGRAMS']
        network = {name: 'usr/libexec/aether/' + name for name in ('netdrv', 'netstack', 'netcheck')}
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory).resolve()
            bundle = base / 'bundle'; bundle.mkdir()
            manifest, receipt, stage = base / 'origins.json', base / 'receipt.json', base / 'stage'
            stage.mkdir()
            for extra_count in range(4):
                selected = paths | dict(list(network.items())[:extra_count])
                items, hashes = [], {}
                for role, path in selected.items():
                    data = b'\x7fELF\x02\x01\x01' + bytes(11) + b'\x3e\0' + role.encode()
                    (bundle / role).write_bytes(data)
                    items.append(dict(input=role, path=path, mode='0755'))
                    hashes[role] = pkg['digest'](data)
                argv = 'installed/aether-visible-manager.argv'
                (bundle / 'installed').mkdir(exist_ok=True)
                (bundle / argv).write_bytes(pkg['VISIBLE_ARGV_V1'])
                items.append(dict(input=argv, path=pkg['MANAGER_ARGV'], mode='0644'))
                hashes[argv] = pkg['digest']((bundle / argv).read_bytes())
                manifest.write_text(json.dumps(dict(schema='aether-desktop-development-v1',
                    launch_abi='aether-installed-af-unix-v1', inputs=[], remaining=[], packages=[
                    dict(name='desktop', version='1.0', depends=[], files=items)])))
                origin_pin = pkg['digest'](manifest.read_bytes())
                receipt.write_text(json.dumps(dict(schema='aether-desktop-payloads-v1',
                    manifest_sha256=origin_pin, files=hashes)))
                receipt_pin = pkg['digest'](receipt.read_bytes())
                root = stage / str(extra_count)
                pkg['stage'](manifest, origin_pin, receipt, receipt_pin, bundle, root)
                small, identity = engine.visible_inputs(root, (origin_pin, receipt_pin))
                self.assertEqual((len(small), small[:16]), (352, b'AEDSK003' + bytes(8)))
                if extra_count != 3:
                    with self.assertRaisesRegex(ValueError, 'missing from authenticated'):
                        engine.visible_inputs(root, (origin_pin, receipt_pin), desktop_network=True)
                    continue
                full, actual_identity = engine.visible_inputs(root, (origin_pin, receipt_pin), desktop_network=True)
                self.assertEqual((len(full), full[:16], actual_identity), (520, b'AEDSK005' + bytes(8), identity))
                self.assertEqual(full[16:352], small[16:])
                for i, role in enumerate(network):
                    offset = 352 + i * 56
                    self.assertEqual(full[offset:offset+8], role.encode().ljust(8, b'\0'))
                    self.assertEqual(full[offset+16:offset+48], bytes.fromhex(hashes[role]))
                    self.assertEqual(full[offset+48:offset+56], bytes(8))
                data = root / 'stage/desktop/usr/libexec/aether/netcheck'
                data.write_bytes(data.read_bytes() + b'changed')
                with self.assertRaises(ValueError):
                    engine.visible_inputs(root, (origin_pin, receipt_pin), desktop_network=True)


    def test_closed_profile_before_build(self):
        source = fixture.OfflineBase()
        self.addCleanup(source.doCleanups)
        source.setUp()
        config = source.root / 'settings.json'
        config.write_text(json.dumps(first_boot.capabilities()['defaults']))
        args = dict(role='installed', install_base=source.root, install_lock_sha256=source.pin,
                    first_boot_settings=config, install_record_sha256='a' * 64,
                    pool_guid=42, leaf_guid=43, work=source.root / 'work',
                    runtime=ROOT, support=ROOT, sdk=ROOT, toolchain=ROOT)
        for change in (dict(install_base=None), dict(install_lock_sha256=None),
                       dict(first_boot_settings=None), dict(install_record_sha256=None),
                       dict(install_record_sha256='!'), dict(pool_guid=0), dict(leaf_guid=42),
                       dict(leaf_guid=1 << 64), dict(role='root-read'), dict(role='development'),
                       dict(fixture='missing'), dict(fixture='corrupt', role='root-create'),
                       dict(fixture='unavailable'), dict(fixture='unavailable', role='root-read')):
            with self.subTest(change=change), self.assertRaises(ValueError):
                engine.build(SimpleNamespace(**{**args, **change}))
        self.assertFalse(args['work'].exists())

    def test_early_pair_rejects_changed_members_and_live_profiles(self):
        digest = base_install.digest
        files = {'filesystem.elf': b'live engine', 'owner.bin': b'live owner',
                 'boot-data.bin': b'bundle', 'zsh.elf': b'shell', 'helper.elf': b'shell'}
        settings = first_boot.encode(first_boot.capabilities()['defaults'])
        result = dict(role='installed', engine_sha256=digest(b'engine'),
                      installed=dict(first_boot_sha256=digest(settings)))
        owner = dict(role='installed', owner_sha256=digest(b'owner'),
                     first_boot_sha256=digest(settings), reference_sha256=digest(b'bundle'))
        pair = dict(engine=b'engine', supervisor=b'owner', files=files, settings=settings,
                    result=result, fit=owner)
        expected = {**files, 'filesystem.elf': b'engine', 'owner.bin': b'owner'}
        self.assertEqual(installed_session.checked_members(**pair), expected)
        for change in (dict(engine=b'other'), dict(supervisor=b'other'), dict(settings=bytes(80)),
                       dict(files={**files, 'boot-data.bin': b'other'}),
                       dict(result=dict(result, role='development')),
                       dict(fit=dict(owner, role='development')),
                       dict(fit=dict(owner, first_boot_sha256='0' * 64)),
                       dict(engine=b'live engine', result=dict(result, engine_sha256=digest(b'live engine'))),
                       dict(supervisor=b'live owner', fit=dict(owner, owner_sha256=digest(b'live owner')))):
            with self.subTest(change=change), self.assertRaises(ValueError):
                installed_session.checked_members(**{**pair, **change})

    def test_hash_only_index_requires_matching_settings_and_record(self):
        source = fixture.OfflineBase()
        self.addCleanup(source.doCleanups)
        source.setUp()
        settings = first_boot.capabilities()['defaults']
        raw = first_boot.encode(settings)
        identity, items = base_install.installation(source.root, source.pin, settings=raw)
        pin = identity['record_sha256']
        work = source.root / 'engine'
        work.mkdir()
        for data, reviewed in ((None, pin), (raw, 'f' * 64),
                               (first_boot.encode(dict(settings, hostname='other')), pin)):
            with self.assertRaisesRegex(ValueError, 'reviewed v2'):
                engine.installed_index(base_install, source.root, source.pin, data, reviewed, work)
        self.assertEqual(list(work.iterdir()), [])
        result = engine.installed_index(base_install, source.root, source.pin, raw, pin, work)
        self.assertEqual(result, identity)
        index = work / 'base-index.inc'
        self.assertEqual(list(work.iterdir()), [index])
        rows = index.read_text().splitlines()[1:-1]
        self.assertEqual(len(rows), 6)
        for row, content in zip(rows, items, strict=True):
            size, first, digest = row.strip(' {},').split(', ', 2)
            self.assertEqual((int(size), int(first)), (len(content), 0))
            self.assertEqual(bytes(map(int, digest.strip('{}').split(','))),
                             hashlib.sha256(content).digest())
