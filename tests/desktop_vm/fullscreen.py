# SPDX-License-Identifier: BSD-2-Clause
"""Decode the separate fullscreen diagnostic from the raised Slate client."""
from .diagnostic_strip import decode

STAGES = ('complete', 'baseline', 'selection', 'invalid index and enter',
          'root geometry', 'exit', 'geometry restoration', 'peer restoration', 'final')
REASONS = ('none', 'key', 'precondition', 'send', 'transport', 'timeout', 'mismatch')


def read_strip(pixel):
    return decode(pixel, bytes.fromhex('69b59e'), STAGES, REASONS,
                  ([1, 0, 0, 0, 1, 1], [1, 0, 0, 1, 1, 1]))
