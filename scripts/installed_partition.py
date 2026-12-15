# SPDX-License-Identifier: BSD-2-Clause
"""Encode the trusted inputs to one installed kernel. Never open a target."""
from hashlib import sha256
import re
import struct

import storage_gpt as gpt


def fixture_options(group):
    group.add_argument('--settings-fixture', dest='fixture', choices=('missing', 'corrupt'),
                       help='TEST ONLY: destructive settings case on a disposable disk')
    group.add_argument('--root-import-fixture', dest='fixture', action='store_const', const='unavailable',
                       help='TEST ONLY: make the root device unavailable during installed import')


def fixture_binding(fixture, record=None):
    """Match both the type and value, including absence on ordinary builds."""
    if fixture is None:
        expected = {}
    elif fixture == 'unavailable':
        expected = {'root_import_fixture': fixture}
    elif fixture in ('missing', 'corrupt'):
        expected = {'settings_fixture': fixture}
    else:
        raise ValueError('Unknown installed fixture')
    if record is not None:
        sealed = {k: record[k] for k in ('settings_fixture', 'root_import_fixture') if k in record}
        if sealed != expected:
            raise ValueError('Wrong installed fixture')
    return expected


def identity(value):
    if type(value) is not int or not 0 < value < 2**64:
        raise ValueError('Expected a nonzero unsigned 64-bit identity')
    return struct.pack('<Q', value)


def selection(backing, guids, pool, leaf, envelope):
    """Stable across exports and ESP staging on the same direct backing."""
    if pool == leaf or envelope[:8] != b'AENFS015':
        raise ValueError('Expected distinct pool and leaf and an installed envelope')
    target = identity(backing) + identity(gpt.DISK_BYTES)
    roots = identity(pool) + identity(leaf)
    table = guids + gpt.metadata(guids)
    payload = sha256(envelope).digest()
    return payload + sha256(target + roots + table).digest()


def launch_plan(record, generation, guids, pool, leaf, envelope, pins):
    """Caller holds the stopped disk, checks the receipt and supplies freshness."""
    backing, size, _, _, digest = record
    if (type(size) is not int or size != gpt.DISK_BYTES or not isinstance(digest, str)
            or not re.fullmatch('[0-9a-f]{64}', digest) or digest == '0' * 64
            or pins != selection(backing, guids, pool, leaf, envelope)):
        raise ValueError('Installed backing or session differs from selection')
    snapshot = (b'AEINS001' + identity(generation) + identity(backing) + identity(size)
                + bytes.fromhex(digest) + identity(pool) + identity(leaf) + pins[:32])
    return b'AEZFI001' + snapshot + guids + gpt.metadata(guids)
