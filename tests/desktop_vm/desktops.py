# SPDX-License-Identifier: BSD-2-Clause
"""Decode the separate desktop-count diagnostic from the raised Slate client."""

STAGES = ('complete', 'baseline', 'grow', 'select new', 'current shrink and return',
          'move peer', 'occupied shrink and return', 'empty shrink', 'final')
REASONS = ('none', 'key', 'precondition', 'send', 'transport', 'timeout', 'mismatch')


def read_strip(pixel):
    """Read complete cells only, including both numeric rows after the marker."""
    def cell(x, y, size):
        value = pixel(x, y)
        if value is not None and all(pixel(x + dx, y + dy) == value
                                     for dx in range(size) for dy in range(size)):
            return value
        return None

    if cell(8, 162, 8) != bytes.fromhex('9546ef') or cell(188, 162, 8) != bytes.fromhex('63b7bb'):
        return None
    green, red = bytes.fromhex('36ce71'), bytes.fromhex('e03576')
    bits = 0
    for i in range(17):
        value = cell(18 + i * 10, 162, 8)
        if value not in (green, red):
            return None
        if value == green:
            bits |= 1 << i
    rows = []
    for y in (174, 182):
        row = []
        for i in range(6):
            color = cell(8 + 4 * i, y, 4)
            if not color or len(color) != 3 or color != color[:1] * 3:
                return None
            row.append(color[0])
        rows.append(row)
    initial, final = rows
    count, current, own, peer, viewports, workareas = initial
    valid = (0 < count < 16 and current < count and own == peer == current and
             viewports == 2 * count and workareas == 4 * count)
    stage, reason = bits >> 8 & 15, bits >> 12 & 15
    passed = bits == 0x100ff and valid and initial == final
    return dict(outcome='pass' if passed else 'diagnostic mismatch',
                progress=bits & 255, restored=bool(bits & 65536),
                stage=STAGES[stage] if stage < len(STAGES) else 'unknown',
                reason=REASONS[reason] if reason < len(REASONS) else 'unknown',
                initial=initial, final=final)
