# SPDX-License-Identifier: BSD-2-Clause
"""Closed, offline installer input. The fixed wire profile is owned by sys-init."""
import json
import os
import re
import stat

LABEL = r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?'
LIMIT = 2048


def capabilities():
    """Return a fresh JSON-compatible description for the installer frontend."""
    return {
        'defaults': {
            'hostname': 'aether',
            'system': {
                'network': {'mode': 'offline'}, 'timezone': 'UTC',
                'root': 'locked', 'users': [],
                'startup': {'console': 'serial', 'keyboard': None, 'locale': 'C', 'services': []},
            },
        },
        'hostname_pattern': LABEL,
        'required': ['openzfs', 'sys-init', 'zsh'],
        'fixed_reasons': {
            'network': 'The installed profile has no network grants.',
            'timezone': 'Only UTC is available without a zone database.',
            'root': 'No trusted credential enrollment is available.',
            'users': 'Account provisioning is unavailable.',
            'console': 'The first session requires serial VT100.',
            'keyboard': 'The serial peer supplies characters. No local keymap is loaded.',
            'locale': 'Only the C locale is available.',
            'services': 'Optional services have no startup grants.',
        },
    }


def encode(plan):
    """Validate the whole selection. Never interpolate rejected data."""
    if type(plan) is not dict or set(plan) != {'hostname', 'system'}:
        raise ValueError('Supply only hostname and system settings')
    name = plan['hostname']
    if type(name) is not str or re.fullmatch(LABEL, name) is None:
        raise ValueError('Use one lowercase DNS label of 1 to 63 characters')
    if plan['system'] != capabilities()['defaults']['system']:
        raise ValueError('Unsupported first-boot settings. Use the offline serial profile')
    # VT100, C, UTC, essential startup. No networking, keymap, users or extras.
    return b'AEBT0001' + bytes([1] * 4 + [0] * 4) + name.encode('ascii').ljust(64, b'\0')


def hostname(record):
    """Accept only the complete wire encoding of a supported selection."""
    name = record[16:].rstrip(b'\0')
    try:
        plan = capabilities()['defaults']
        plan['hostname'] = name.decode('ascii')
        expected = encode(plan)
    except ValueError:
        raise ValueError('Invalid first-boot settings') from None
    if record != expected:
        raise ValueError('Invalid first-boot settings')
    return name


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('Duplicate settings field')
    return result


def read(path):
    """Read a regular file once from the private build directory."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= LIMIT:
                raise ValueError
            data = stream.read(LIMIT + 1)
            if len(data) != info.st_size:
                raise ValueError
        plan = json.loads(data.decode('utf-8'), object_pairs_hook=_unique)
    except (OSError, ValueError, RecursionError):
        raise ValueError('First-boot settings need a regular UTF-8 JSON file up to 2048 bytes') from None
    return encode(plan)
