# SPDX-License-Identifier: BSD-2-Clause
"""Read the two-row Slate terminal diagnostics with a profile-specific marker."""


def decode(pixel, marker, stages, reasons, expected):
    """Read complete cells only, including both numeric rows after the marker."""
    def cell(x, y, size):
        value = pixel(x, y)
        if value is not None and all(pixel(x + dx, y + dy) == value
                                     for dx in range(size) for dy in range(size)):
            return value
        return None

    if cell(8, 162, 8) != bytes.fromhex('9546ef') or cell(188, 162, 8) != marker:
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
    valid = (initial, final) == expected
    stage, reason = bits >> 8 & 15, bits >> 12 & 15
    passed = bits == 0x100ff and valid
    return dict(outcome='pass' if passed else 'diagnostic mismatch',
                progress=bits & 255, restored=bool(bits & 65536),
                stage=stages[stage] if stage < len(stages) else 'unknown',
                reason=reasons[reason] if reason < len(reasons) else 'unknown',
                initial=initial, final=final)
