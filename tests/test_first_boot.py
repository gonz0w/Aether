# SPDX-License-Identifier: BSD-2-Clause
"""Installer input is data. No value may become a diagnostic or a command."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
import first_boot


class FirstBoot(unittest.TestCase):
    def test_frontend_and_wire(self):
        plan = first_boot.capabilities()['defaults']
        self.assertEqual(plan['hostname'], 'aether')
        self.assertEqual(plan['system']['startup']['console'], 'serial')
        for name in ('a', '9', 'a-b', 'a' * 63):
            plan['hostname'] = name
            self.assertEqual(first_boot.hostname(first_boot.encode(plan)), name.encode())
            self.assertEqual(first_boot.encode(plan),
                             b'AEBT0001' + bytes([1] * 4 + [0] * 4) +
                             name.encode().ljust(64, b'\0'))
        self.assertEqual(first_boot.capabilities()['defaults']['hostname'], 'aether')

    def test_wire_requires_canonical_profile_hostname_and_padding(self):
        raw = first_boot.encode(first_boot.capabilities()['defaults'])
        for index in range(16):
            with self.subTest(index=index), self.assertRaises(ValueError):
                first_boot.hostname(raw[:index] + bytes([raw[index] ^ 1]) + raw[index + 1:])
        for field in (b'', b'never-echo\xff', b'bad\0padding', b'bad-', b'A', b'x' * 64):
            with self.subTest(field=field), self.assertRaises(ValueError) as error:
                first_boot.hostname(raw[:16] + field.ljust(64, b'\0'))
            self.assertNotIn('never-echo', str(error.exception))
        for data in (raw[:-1], raw + b'\0'):
            with self.assertRaises(ValueError):
                first_boot.hostname(data)

    def test_exact_set_and_no_secrets_in_errors(self):
        for name in (None, 1, '', '-a', 'a-', 'a' * 64, 'A', 'é', 'a.b', 'a\n', 'x\0', '$(x)'):
            plan = first_boot.capabilities()['defaults']
            plan['hostname'] = name
            with self.assertRaises(ValueError):
                first_boot.encode(plan)
        for key, invalid in [('network', {'mode': 'dhcp'}), ('timezone', 'local'),
                             ('root', 'simulate'), ('users', ['admin']), ('console', 'text'),
                             ('services', ['time-sync']), ('keyboard', 'us'), ('locale', 'en_US.UTF-8')]:
            plan = first_boot.capabilities()['defaults']
            system = plan['system']
            table = system if key in system else system['startup']
            table[key] = invalid
            with self.assertRaises(ValueError):
                first_boot.encode(plan)
            del table[key]
            with self.assertRaises(ValueError):
                first_boot.encode(plan)
        plan = first_boot.capabilities()['defaults']
        plan['system']['network']['credential'] = 'never-echo'
        with self.assertRaises(ValueError) as error:
            first_boot.encode(plan)
        self.assertNotIn('never-echo', str(error.exception))

    def test_bounded_private_input(self):
        plan = first_boot.capabilities()['defaults']
        raw = json.dumps(plan).encode()
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / 'settings'
            with self.assertRaises(ValueError):
                first_boot.read(src)
            src.write_bytes(raw)
            self.assertEqual(first_boot.read(src), first_boot.encode(plan))
            link = Path(tmp) / 'link'
            link.symlink_to(src)
            with self.assertRaises(ValueError):
                first_boot.read(link)
            for data in (raw[:-1], b'{}', b'null', b'\xff', raw + b' ' * 2048,
                         b'{"hostname":"never-echo",' + raw[1:],
                         raw.replace(b'"mode":', b'"mode":"never-echo","mode":'),
                         raw.replace(b'"users": []', b'"users": [NaN]')):
                src.write_bytes(data)
                with self.assertRaises(ValueError) as error:
                    first_boot.read(src)
                self.assertNotIn('never-echo', str(error.exception))


if __name__ == '__main__':
    unittest.main()
