# SPDX-License-Identifier: BSD-2-Clause
"""Pure ABI 9 input and serial checks for the shared checkpoint. No runner."""
import hashlib
import os
import struct

from fit import check


def envelope(parent, backend, child, broker, reviewed):
    """Take the four independently frozen artifacts in native slot order."""
    parts = (parent, backend, child, broker)
    names = ('parent', 'backend', 'child', 'broker')
    for name, data in zip(names, parts):
        limit = 8192 if name == 'broker' else 1024 * 1024
        check(type(data) is bytes and 0 < len(data) <= limit, 'invalid ' + name)
    check({name: hashlib.sha256(data).hexdigest() for name, data in zip(names, parts)}
          == reviewed, 'file witness identity drift')
    header = struct.pack('<8s6I', b'AENMX001', *map(len, parts), 0, 0)
    return header + os.urandom(48) + b''.join(parts)


def check_serial(lines):
    expected = [f'NATIVE terminal slot={slot} generation={g} kind=1 detail={detail}'
                for g in (1, 2) for slot, detail in ((2, 29), (0, 29), (1, 17))]
    expected += ['NATIVE supervisor result=100 reclaimed=6', 'AETHER NATIVE CONNECTIONS PASS']
    observed = []
    for line in lines:
        check('panic' not in line.lower(), 'guest panic')
        if line.startswith(('NATIVE terminal', 'NATIVE supervisor', 'AETHER NATIVE')):
            observed.append(line)
    check(observed == expected, 'incomplete or contradictory file witness')
