# SPDX-License-Identifier: BSD-2-Clause
"""Closed input selection for the separate, bounded panel readback probe."""
import hashlib
import re

from . import persistent

ROLES = ('package-seed', 'stock-services')
# Bind the full AENFS020 envelopes, including the filesystem and supervisor.
PINS = {
    'package-seed': '015147c6f12db5172e51fa90e70f589b9b43b4880117e3d4e66cbd05e921dd75',
    'stock-services': '4112c38c220fbf0154e26dd6cb7f82c0eda95a4a196e6f5e662f5f7307ff4c6c',
}


def read(path, limit):
    if (path.parent.is_symlink() or path.is_symlink() or not path.is_file() or
            path.stat().st_nlink != 1 or not 0 < path.stat().st_size <= limit):
        raise ValueError('expected bounded private stock input')
    return path.read_bytes()


def check(role, raw):
    if hashlib.sha256(raw).hexdigest() != PINS[role]:
        raise ValueError('stock payload differs from reviewed pair')


def assemble(root):
    result = {}
    for role, name, budget in zip(ROLES, ('writer', 'reader'), (49152, 65536)):
        engine = read(root / (name + '-engine.bin'), 8 * 1024**2)
        owner = read(root / (name + '-owner.bin'), budget)
        raw = persistent.payload(engine, owner)
        check(role, raw)
        result[role] = raw
    return result


def prepare(directory, deps, root):
    for role, raw in assemble(root).items():
        stage = directory / role
        stage.mkdir()
        (stage / 'native-c.bin').write_bytes(raw)
    archive = deps / 'native-current' / persistent.FIXTURE.relative_to(persistent.CURRENT)
    initial = persistent.prepare_native_fixture(directory, archive=archive)
    return dict(installed='stock-pair-v1', payloads=PINS.copy(), pristine=initial['sha256'])


def validate(directory, pair):
    if (set(pair) != {'installed', 'payloads', 'pristine', *ROLES} or
            pair['installed'] != 'stock-pair-v1' or pair['payloads'] != PINS):
        raise ValueError('invalid stock pair selection')
    pins = [pair[key] for key in ('pristine', *ROLES)]
    if (not all(isinstance(pin, str) and re.fullmatch('[0-9a-f]{64}', pin) for pin in pins)
            or len(set(pins)) != len(pins)):
        raise ValueError('invalid stock candidate pins')
    for role in ROLES:
        check(role, read(directory / role / 'native-c.bin', 9 * 1024**2))
