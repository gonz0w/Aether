# SPDX-License-Identifier: BSD-2-Clause
"""Decode the offline XCB activation strip and retain stopped-disk evidence."""
import hashlib
import json


FAILURES = ('none', 'key guard', 'fixture or time', 'send protocol', 'transport',
            'focus', 'publication', 'convergence', 'stale changed')


def outcome(bits):
    if bits is None:
        return {'failure': 'unreadable marker'}
    if len(bits) != 19 or any(type(value) is not bool for value in bits):
        raise ValueError('invalid activation strip')
    code = sum(int(bit) << i for i, bit in enumerate(bits[15:]))
    return dict(checks=bits[:15], code=code,
                failure=FAILURES[code] if code < len(FAILURES) else 'unknown')


def result(lower, upper, recovered):
    # A recovery click can expose a hidden marker but cannot establish focus.
    expected = [True] * 15 + [False] * 4
    passed = lower == upper == expected and not recovered
    return dict(outcome='pass' if passed else 'diagnostic mismatch',
                lower=outcome(lower), upper=outcome(upper), recovered=recovered)


def finish_export(directory, pair, before, stopped):
    """Call after serial completion, VM stop and disk identity checks."""
    if before == stopped:
        raise ValueError('unchanged disk')
    raw = (directory / 'result.json').read_bytes()
    status = json.loads(raw)['outcome']
    receipt = dict(pair=pair, before=before, stopped=stopped,
                   result=hashlib.sha256(raw).hexdigest())
    with (directory / 'export.json').open('x') as stream:
        json.dump(receipt, stream, sort_keys=True, separators=(',', ':'))
        stream.write('\n')
    if status != 'pass':
        raise ValueError(status)
