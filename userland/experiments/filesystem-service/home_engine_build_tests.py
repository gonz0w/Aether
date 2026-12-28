# SPDX-License-Identifier: BSD-2-Clause
"""Small structural denials for the actual AF09 native Rust builder."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest import mock

builder = runpy.run_path(str(Path(__file__).with_name('home_engine_build.py')))
PROFILE = tuple('fs_' + name for name in ('namespace', 'lifetimes', 'mixed', 'wait', 'bulk',
    'runtime', 'activation', 'names', 'directories', 'metadata', 'directory_contexts',
    'home', 'home_wire', 'home_native', 'home_activation', 'home_probe_three'))
SERVICE = '0000000000000000 T aether_fs_home_run\n'
LAUNCH = '0000000000000000 T main\n0000000000000010 T aether_fs_home_launch_serve\n'


class NativeBuildContract(unittest.TestCase):
    def test_desktop_network_roles_require_its_manifest_and_closed_profile(self):
        tags = [b'manager\0', b'module\0\0', b'xserver\0', b'goclient', b'display\0', b'terminal']
        def manifest(desktop_network):
            selected = tags + ([b'netdrv\0\0', b'netstack', b'netcheck'] if desktop_network else [])
            return (b'AEDSK005' if desktop_network else b'AEDSK003') + bytes(8) + b''.join(
                tag + (1).to_bytes(8, 'little') + bytes(32) + bytes(8) for tag in selected)
        with tempfile.TemporaryDirectory() as directory:
            pin = Path(directory) / 'roles'
            for desktop_network in (False, True):
                data = manifest(desktop_network)
                pin.write_bytes(data)
                self.assertEqual(builder['validate_visible_manifest'](pin, desktop_network=desktop_network), data)
                with self.assertRaises(ValueError):
                    builder['validate_visible_manifest'](pin, desktop_network=not desktop_network)
                for at in (0, 8, len(data) - 56, len(data) - 1):
                    changed = bytearray(data); changed[at] ^= 1; pin.write_bytes(changed)
                    with self.assertRaises(ValueError):
                        builder['validate_visible_manifest'](pin, desktop_network=desktop_network)
            pin.write_bytes(manifest(True))
            for options in ({}, dict(development=True), dict(development=True, development_make=True,
                            development_cc=True), dict(development=True, development_make=True,
                            development_cc=True, interactive=True, installed=True)):
                with self.assertRaisesRegex(ValueError, 'desktop network|installed root excludes'):
                    builder['build'](Path(directory), mock.Mock(), {}, 0, {},
                                     desktop_network=True, visible_manifest=pin, **options)


    def test_personal_engine_rejects_unselected_compiler_before_effects(self):
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            process = mock.Mock()
            for options in ({}, dict(development=True),
                            dict(development=True, development_make=True, development_cc=True,
                                 interactive=True)):
                with self.assertRaisesRegex(ValueError, 'personal desktop requires visible interactive compiler'):
                    builder['build'](work, process, {}, 0, {}, desktop_personal=True, **options)
            process.call.assert_not_called()
            self.assertEqual(list(work.iterdir()), [])

    def test_personal_compiler_accepts_offline_and_network_manifests_before_toolchain(self):
        tags = [b'manager\0', b'module\0\0', b'xserver\0', b'goclient', b'display\0', b'terminal']
        with tempfile.TemporaryDirectory() as directory:
            work = Path(directory)
            pin = work / 'roles'
            process = mock.Mock()
            for network in (False, True):
                selected = tags + ([b'netdrv\0\0', b'netstack', b'netcheck'] if network else [])
                pin.write_bytes((b'AEDSK005' if network else b'AEDSK003') + bytes(8) + b''.join(
                    tag + (1).to_bytes(8, 'little') + bytes(32) + bytes(8) for tag in selected))
                with self.subTest(network=network), self.assertRaisesRegex(
                        ValueError, 'development requires its source toolchain'):
                    builder['build'](work, process, {}, 0, {}, development=True,
                        development_make=True, development_cc=True, interactive=True,
                        desktop_network=network, desktop_personal=True, visible_manifest=pin)
            process.call.assert_not_called()
            self.assertEqual(list(work.iterdir()), [pin])

    def test_visible_compiler_requires_interactive_and_rejects_other_make_profiles(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'visible-roles.bin'
            manifest.write_bytes(bytes(352))
            process = mock.Mock()
            for options in (
                    dict(development_make=True),
                    dict(development_make=True, development_cc=True),
                    dict(development_make=True, development_disk=True, interactive=True)):
                with self.subTest(options=options), self.assertRaisesRegex(ValueError, 'visible roles require'):
                    builder['build'](Path(directory), process, {}, 0, {}, development=True,
                                     visible_manifest=manifest, **options)
            process.assert_not_called()
            self.assertEqual(list(Path(directory).iterdir()), [manifest])

    def test_installed_root_excludes_make_before_build(self):
        with tempfile.TemporaryDirectory() as directory:
            process = mock.Mock()
            with self.assertRaisesRegex(ValueError, 'installed root excludes development-make'):
                builder['build'](Path(directory), process, {}, 0, {}, development=True,
                                 development_make=True, installed=True)
            process.assert_not_called()
            self.assertFalse(list(Path(directory).iterdir()))

    def test_make_profile_is_explicit_and_rejects_mixed_or_missing_selection(self):
        original = builder['select_profile'](False, False, False, False, False, 0, development=True)
        selected = builder['select_profile'](False, False, False, False, False, 0,
                                             development=True, development_make=True)
        self.assertEqual(selected, (*original, 'fs_development_make'))
        self.assertEqual(builder['validate_profile'](selected, development=True, development_make=True), selected)
        for profile, options in [(selected, dict(development=True)),
                                 (original, dict(development=True, development_make=True)),
                                 (selected, dict(development_make=True))]:
            with self.assertRaises(ValueError):
                builder['validate_profile'](profile, **options)
        for invalid in (1, None, 'make'):
            with self.assertRaises(ValueError):
                builder['validate_profile'](selected, development=True, development_make=invalid)
        for extra in (dict(import_role='import'), dict(query_role='cold'), dict(hash_leaf='seed'),
                      dict(package='seed'), dict(cold_note=True), dict(drain_case='stream')):
            with self.assertRaises(ValueError):
                builder['validate_profile'](selected, development=True, development_make=True, **extra)

    def test_disk_profile_selects_its_own_utc_exclusion(self):
        args = (False, False, False, False, False, 0)
        make = builder['select_profile'](*args, development=True, development_make=True)
        disk = builder['select_profile'](*args, development=True, development_make=True,
                                         development_disk=True)
        self.assertEqual(disk, (*make, 'fs_development_disk'))
        self.assertEqual(builder['validate_profile'](disk, development=True,
                         development_make=True, development_disk=True), disk)
        for profile, options in [(disk, dict(development=True, development_make=True)),
                                 (make, dict(development=True, development_make=True, development_disk=True)),
                                 (disk, dict(development=True, development_disk=True))]:
            with self.assertRaises(ValueError):
                builder['validate_profile'](profile, **options)
        for invalid in (1, None, 'disk'):
            with self.assertRaises(ValueError):
                builder['validate_profile'](disk, development=True, development_make=True,
                                            development_disk=invalid)

    def test_import_request_limits_are_exact_and_keep_seed_and_run_unchanged(self):
        self.assertEqual(builder['IMPORT_REQUEST_LIMITS'], (256, 256, 256, 8192, 512, 512, 2048, 256))
        root = Path(__file__).resolve().parents[3]
        payload = runpy.run_path(str(root / 'sys-init/scripts/package_import_payload.py'))
        self.assertEqual(builder['IMPORT_REQUEST_LIMITS'], payload['REQUEST_LIMITS'])

    def test_import_roles_keep_seed_import_readonly_and_output_profiles_separate(self):
        for phase, role in enumerate(builder['IMPORT_ROLES'], 1):
            selected = builder['select_profile'](False, False, False, False, False, 0, import_role=role)
            self.assertEqual(builder['validate_profile'](selected, import_role=role), selected)
            self.assertEqual('fs_package_hash_cold' in selected, phase in (5, 6, 7))
            self.assertEqual('fs_package_import_later' in selected, phase != 1)
            for extra in (dict(query_role='cold'), dict(hash_leaf='seed'),
                          dict(package='seed'), dict(cold_note=True), dict(mawk=True)):
                with self.assertRaises(ValueError):
                    builder['validate_profile'](selected, import_role=role, **extra)

    def test_query_roles_preserve_two_bounded_stages_and_reject_mixed_selections(self):
        for role in ('seed1', 'seed2', 'cold'):
            profile = builder['select_profile'](False, False, False, False, False, 0, query_role=role)
            self.assertEqual(builder['validate_profile'](profile, query_role=role), profile)
            for extra in (dict(hash_leaf='seed'), dict(mawk=True), dict(package='cold'), dict(cold_note=True)):
                with self.assertRaises(ValueError):
                    builder['validate_profile'](profile, query_role=role, **extra)
        root = Path(__file__).resolve().parents[3]
        with tempfile.TemporaryDirectory() as directory:
            files = [Path(directory) / name for name in builder['QUERY_NAMES']]
            contents = [b'\x7fELF' + bytes(270260), b'pkg-mgr-fixture-v1\n', b'',
                (root / 'pkg-mgr/fixtures/native-bytecount-state/package.tsv').read_bytes(),
                b'\x7fELF' + bytes(208084)]
            contents.extend((root / 'pkg-mgr/mk' / name).read_bytes() for name in
                ('state.sh', 'check-root.sh', 'verify-metadata.sh', 'state-schema.awk', 'state-views.awk'))
            for path, data in zip(files, contents):
                path.write_bytes(data)
            for role, effects in [('seed1', 78), ('seed2', 75), ('cold', 75)]:
                self.assertEqual(builder['validate_query_inputs'](files, role)[2], effects)
            files[1].write_bytes(b'wrong-marker-bytes\n')
            with self.assertRaises(ValueError):
                builder['validate_query_inputs'](files, 'seed1')

    def test_mawk_profile_and_matched_ledger_are_funded_before_build_effects(self):
        for role, base in [('seed', builder['HASH_SEED_PROFILE']), ('cold', builder['HASH_COLD_PROFILE'])]:
            profile = (*base, 'fs_package_mawk')
            self.assertEqual(builder['validate_profile'](profile, hash_leaf=role, mawk=True), profile)
            with self.assertRaises(ValueError):
                builder['validate_profile'](base, hash_leaf=role, mawk=True)
        for sizes in ([221, 270264, 3101, 1757, 1208, 270], [512, 272*1024, 3101, 1757, 4096, 4096]):
            with tempfile.TemporaryDirectory() as directory:
                files = [Path(directory)/name for name in builder['MAWK_FILES']]
                for path, n in zip(files, sizes):
                    path.write_bytes(bytes(n))
                paths, actual, mutations = builder['validate_mawk_inputs'](files)
                self.assertEqual(paths, files)
                self.assertEqual(actual, sizes)
                ledger = builder['mawk_ledger'](actual)
                self.assertEqual(mutations, ledger['seed_mutations'])
                self.assertLessEqual(ledger['cold_expected_calls'], 256)
                self.assertEqual(ledger['shutdown_calls'], 7)
        ledger = builder['mawk_ledger']([221,270264,3101,1757,1208,270])
        self.assertEqual((ledger['seed_mutations'], ledger['seed_calls'], ledger['cold_expected_calls']), (78,90,248))

    def test_mawk_invalid_selection_and_inputs_fail_before_effects(self):
        for kwargs in (dict(mawk_inputs=[]), dict(hash_leaf='seed', mawk_inputs=[]),
                       dict(hash_leaf='cold', mawk_inputs=[], hash_tools=[])):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaises(ValueError):
                    builder['build'](Path(directory), process, {}, 0, {}, **kwargs)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.clean_env.assert_not_called()
                process.run.assert_not_called()
        with tempfile.TemporaryDirectory() as directory:
            files = [Path(directory)/name for name in builder['MAWK_FILES']]
            for path,n in zip(files,[221,270264,3101,1757,1208,270]): path.write_bytes(bytes(n))
            files[2].write_bytes(bytes(3100))
            with self.assertRaises(ValueError): builder['validate_mawk_inputs'](files)

    def test_hash_roles_and_final_tools_are_closed_before_effects(self):
        for role, profile in [('seed', builder['HASH_SEED_PROFILE']),
                              ('cold', builder['HASH_COLD_PROFILE'])]:
            self.assertEqual(builder['validate_profile'](profile, hash_leaf=role), profile)
            for extra in (dict(package='seed'), dict(cold_note=True),
                          dict(terminfo_nine=True), dict(drain_case='stream')):
                with self.subTest(role=role, extra=extra), self.assertRaises(ValueError):
                    builder['validate_profile'](profile, hash_leaf=role, **extra)
            for wrong in (profile[:-1], (*profile, profile[-1]), PROFILE):
                with self.assertRaises(ValueError):
                    builder['validate_profile'](wrong, hash_leaf=role)
        for kwargs in (dict(hash_leaf='other'), dict(hash_leaf=True),
                       dict(hash_leaf='seed'), dict(hash_leaf='cold', hash_tools=[]),
                       dict(hash_tools=[])):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaises(ValueError):
                    builder['build'](Path(directory), process, {}, 0, {}, **kwargs)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.clean_env.assert_not_called()
                process.run.assert_not_called()

    def test_package_roles_require_disjoint_closed_selections(self):
        seed = (*PROFILE[:-1], 'fs_package_bytecount')
        cold = (*seed, 'fs_package_bytecount_cold')
        for role, profile in [('seed', seed), ('cold', cold)]:
            self.assertEqual(builder['validate_profile'](profile, package=role), profile)
            for legacy in ('cold_note', 'terminfo_nine', 'terminfo_six'):
                with self.subTest(role=role, legacy=legacy), self.assertRaises(ValueError):
                    builder['validate_profile'](profile, package=role, **{legacy: True})
        for role, profile in [('cold', seed), ('seed', cold), ('writer', seed), (True, seed)]:
            with self.subTest(role=role), self.assertRaises(ValueError):
                builder['validate_profile'](profile, package=role)

    def test_terminfo_nine_is_closed_without_raising_the_mutation_ceiling(self):
        expected=(*PROFILE[:-1], 'fs_home_terminfo_nine')
        self.assertEqual(builder['TERMINFO_NINE_PROFILE'],expected)
        self.assertEqual(builder['validate_profile'](expected,terminfo_nine=True),expected)
        for other in ('terminfo_six','terminfo_seven','cold_reopen'):
            with self.subTest(other=other),self.assertRaises(ValueError):
                builder['validate_profile'](expected,terminfo_nine=True,**{other:True})
        for invalid in (1,None,'nine'):
            with self.subTest(invalid=invalid),self.assertRaises(ValueError):
                builder['validate_profile'](expected,terminfo_nine=invalid)
        for wrong in (PROFILE,expected[:-1],(*expected,expected[-1])):
            with self.subTest(wrong=wrong),self.assertRaises(ValueError):
                builder['validate_profile'](wrong,terminfo_nine=True)

    def test_drain_profile_replaces_only_the_three_count_selection(self):
        cases = ('file_prefix', 'exec_prefix', 'fork_prefix', 'stream', 'no_ack',
                 'partial_ack', 'exit_deadline', 'pending_fragment')
        expected = (*PROFILE[:-1], 'fs_af09_drain')
        self.assertEqual(builder['DRAIN_PROFILE'], expected)
        for case_id, case in enumerate(cases, 1):
            with self.subTest(case=case):
                self.assertEqual(builder['drain_selection'](case), case_id)
                self.assertEqual(builder['validate_profile'](expected, drain_case=case), expected)
                with self.assertRaisesRegex(ValueError, 'AF09 profile'):
                    builder['validate_profile'](PROFILE, drain_case=case)
        self.assertEqual(builder['drain_selection']('none'), 0)

    def test_invalid_case_rejects_before_owned_work_or_process_effects(self):
        for case in (None, '', 'FILE_PREFIX', 'none ', 1, True, [], 'unknown'):
            with self.subTest(case=case), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaisesRegex(ValueError, 'AF09 drain case'):
                    builder['build'](Path(directory), process, {}, 0, {}, drain_case=case)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.assert_not_called()
                process.clean_env.assert_not_called()
                process.run.assert_not_called()

    def test_drain_profile_missing_duplicate_and_mixed_flags_reject(self):
        selected = (*PROFILE[:-1], 'fs_af09_drain')
        values = [selected[:i] + selected[i + 1:] for i in range(len(selected))]
        values += [(*selected, 'fs_home_probe_three'), (*selected, 'fs_af09_drain')]
        for profile in values:
            with self.subTest(profile=profile), self.assertRaisesRegex(ValueError, 'AF09 profile'):
                builder['validate_profile'](profile, drain_case='stream')

    def test_terminfo_six_is_one_closed_replacement_and_never_mixed(self):
        expected = (*PROFILE[:-1], 'fs_home_terminfo_six')
        self.assertEqual(builder['TERMINFO_PROFILE'], expected)
        self.assertEqual(builder['validate_profile'](expected, terminfo_six=True), expected)
        for profile in (PROFILE, builder['DRAIN_PROFILE'], (*expected, 'fs_home_probe_three'),
                        (*expected, 'fs_af09_drain'), (*expected, expected[-1]), expected[:-1]):
            with self.subTest(profile=profile), self.assertRaisesRegex(ValueError, 'AF09 profile'):
                builder['validate_profile'](profile, terminfo_six=True)
        for option in (None, 0, 1, 'six', [], True):
            kwargs = dict(terminfo_six=option)
            if option is True:
                kwargs['drain_case'] = 'stream'
            with self.subTest(option=option), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaisesRegex(ValueError, 'closed non-drain'):
                    builder['build'](Path(directory), process, {}, 0, {}, **kwargs)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.clean_env.assert_not_called()
                process.run.assert_not_called()

    def test_terminfo_seven_is_one_closed_replacement_and_never_mixed(self):
        expected = (*PROFILE[:-1], 'fs_home_terminfo_seven')
        self.assertEqual(builder['TERMINFO_SEVEN_PROFILE'], expected)
        self.assertEqual(builder['validate_profile'](expected, terminfo_seven=True), expected)
        for profile in (PROFILE, builder['DRAIN_PROFILE'], builder['TERMINFO_PROFILE'],
                        (*expected, 'fs_home_probe_three'), (*expected, 'fs_af09_drain'),
                        (*expected, 'fs_home_terminfo_six'), (*expected, expected[-1]), expected[:-1]):
            with self.subTest(profile=profile), self.assertRaisesRegex(ValueError, 'AF09 profile'):
                builder['validate_profile'](profile, terminfo_seven=True)
        for option in (None, 0, 1, 'seven', [], True):
            kwargs = dict(terminfo_seven=option)
            if option is True:
                kwargs['drain_case'] = 'stream'
            with self.subTest(option=option), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaisesRegex(ValueError, 'closed non-drain'):
                    builder['build'](Path(directory), process, {}, 0, {}, **kwargs)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.clean_env.assert_not_called()
                process.run.assert_not_called()
        with tempfile.TemporaryDirectory() as directory:
            process = mock.Mock()
            with self.assertRaisesRegex(ValueError, 'closed non-drain'):
                builder['build'](Path(directory), process, {}, 0, {},
                                 terminfo_six=True, terminfo_seven=True)
            self.assertEqual(list(Path(directory).iterdir()), [])
            process.clean_env.assert_not_called()
            process.run.assert_not_called()

    def test_cold_reopen_is_closed_and_rejects_before_effects(self):
        expected = (*PROFILE[:-1], 'fs_home_cold_reopen')
        self.assertEqual(builder['COLD_REOPEN_PROFILE'], expected)
        self.assertEqual(builder['validate_profile'](expected, cold_reopen=True), expected)
        for profile in (PROFILE, builder['DRAIN_PROFILE'], builder['TERMINFO_PROFILE'],
                        builder['TERMINFO_SEVEN_PROFILE'], expected[:-1], (*expected, expected[-1])):
            with self.subTest(profile=profile), self.assertRaisesRegex(ValueError, 'AF09 profile'):
                builder['validate_profile'](profile, cold_reopen=True)
        for kwargs in (dict(cold_reopen=1), dict(cold_reopen=True, terminfo_six=True),
                       dict(cold_reopen=True, terminfo_seven=True),
                       dict(cold_reopen=True, drain_case='stream')):
            with self.subTest(kwargs=kwargs), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaisesRegex(ValueError, 'closed'):
                    builder['build'](Path(directory), process, {}, 0, {}, **kwargs)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.clean_env.assert_not_called()
                process.run.assert_not_called()

    def test_cold_note_is_closed_and_rejects_before_effects(self):
        expected = (*PROFILE[:-1], 'fs_home_cold_note')
        self.assertEqual(builder['COLD_NOTE_PROFILE'], expected)
        self.assertEqual(builder['validate_profile'](expected, cold_note=True), expected)
        with self.assertRaisesRegex(ValueError, 'AF09 profile'):
            builder['validate_profile'](builder['COLD_REOPEN_PROFILE'], cold_note=True)
        for extra in (dict(cold_note=1), *(
            dict(cold_note=True, **flags) for flags in (
                dict(cold_reopen=True), dict(terminfo_six=True), dict(terminfo_seven=True),
                dict(terminfo_nine=True), dict(drain_case='stream'),
            )
        )):
            with self.subTest(extra=extra), tempfile.TemporaryDirectory() as directory:
                process = mock.Mock()
                with self.assertRaisesRegex(ValueError, 'closed'):
                    builder['build'](Path(directory), process, {}, 0, {}, **extra)
                self.assertEqual(list(Path(directory).iterdir()), [])
                process.clean_env.assert_not_called()
                process.run.assert_not_called()

    def test_exact_profile_and_object_exports(self):
        self.assertEqual(builder['validate_profile'](PROFILE), PROFILE)
        builder['validate_symbols'](SERVICE, LAUNCH)

    def test_every_missing_profile_is_rejected(self):
        for index in range(len(PROFILE)):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, 'AF09 profile'):
                builder['validate_profile'](PROFILE[:index] + PROFILE[index + 1:])

    def test_duplicate_extra_and_old_profiles_reject(self):
        for values in ((*PROFILE, PROFILE[-1]), (*PROFILE, 'fs_cwd'), (*PROFILE[:-1], 'fs_metadata')):
            with self.subTest(values=values), self.assertRaisesRegex(ValueError, 'AF09 profile'):
                builder['validate_profile'](values)

    def test_missing_weak_duplicate_and_wrong_object_exports_reject(self):
        for service, launch in (('', LAUNCH), (SERVICE.replace(' T ', ' W '), LAUNCH),
                (SERVICE + SERVICE, LAUNCH), (SERVICE, ''), (SERVICE + LAUNCH, SERVICE),
                (SERVICE, LAUNCH + SERVICE)):
            with self.subTest(service=service, launch=launch), self.assertRaisesRegex(ValueError, 'AF09 strong'):
                builder['validate_symbols'](service, launch)

    def test_old_service_and_launch_symbols_reject(self):
        for name in ('aether_fs_metadata_run', 'aether_fs_service_run', 'aether_fs_engine_run',
                'aether_fs_launch_serve'):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'AF09 old'):
                builder['validate_symbols'](SERVICE + '0000000000000020 T ' + name + '\n', LAUNCH)


if __name__ == '__main__':
    unittest.main()
