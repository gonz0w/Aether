# SPDX-License-Identifier: BSD-2-Clause
"""Decode the separate focus and lifecycle diagnostic."""
from .diagnostic_strip import decode

STAGES = ('complete', 'baseline', 'peer focus', 'focus offer', 'iconify',
          'unmapped', 'remap', 'restore focus', 'final')
REASONS = ('none', 'key', 'precondition', 'send', 'transport', 'timeout', 'mismatch', 'event limit')


def read_strip(pixel):
    return decode(pixel, bytes.fromhex('57acd4'), STAGES, REASONS,
                  ([1, 0, 1, 1, 1, 1], [1, 0, 1, 1, 1, 1]))
