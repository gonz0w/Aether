# SPDX-License-Identifier: BSD-2-Clause
"""Evidence for one in-place FVWM Restart and a final normal Quit."""


def check_strip(bits, after):
    """Eight checks before and eight after. The phase marker is read separately."""
    if (len(bits) != 16 or any(type(bit) is not bool for bit in bits)
            or bits != [True] * 8 + [after] * 8):
        raise ValueError(f'incomplete Restart observation after={after} bits={bits}')


def check_admissions(data):
    """The same-generation exec reloads the manager image before publication."""
    import re
    rows = list(re.finditer(rb'^NATIVE MEMORY admitted slot=(\d+) generation=(\d+) '
                            rb'used=(\d+) remaining=\d+\n', data, re.MULTILINE))
    if len(rows) != 13 or data.count(b'NATIVE MEMORY admitted') != len(rows):
        raise ValueError('missing or malformed image admission')
    old = b'NATIVE CLEANUP v=1 slot=2 generation=1 phase=7 selected=6 '
    published = b'NATIVE handoff published '
    if (data.count(old) != 1 or data.count(published) != 1
            or not rows[10].start() < data.index(old) < rows[11].start()
            < data.index(published) < rows[12].start()
            or rows[11].groups() != rows[2].groups()
            or rows[11].groups() != (b'1', b'1', b'1003')):
        raise ValueError('missing or misplaced pinned manager reload')
    admissions = [(int(r[1]), int(r[2])) for r in rows]
    _check_load_order(admissions)
    return admissions


def _check_load_order(admissions):
    initial = [(i, 1) for i in (0, 1, 1, 8, 3, 2, 4, 5, 7, 2, 3)]
    if admissions != initial + [(1, 1), (2, 2)]:
        raise ValueError('unexpected load or missing manager/module renewal')


def check_lifecycle(admissions, exits, clean):
    """Only the module is reclaimed and admitted again before Quit."""
    _check_load_order(admissions)

    # The old module leaves voluntarily. The replacement may drain on
    # manager exit or be terminated by the owner during normal Quit.
    expected = [(4, 1, 1, 0), (2, 1, 1, 0), (1, 1, 1, 0)]
    expected += [(i, 1, 3, 143) for i in (5, 7, 8, 3, 2, 3)]
    expected += [(1, 1, 1, 0), (0, 1, 1, 0)]
    rest = list(exits)
    if (2, 2, 1, 0) in rest:
        rest.remove((2, 2, 1, 0))
    elif rest[5:6] == [(2, 2, 3, 143)]:
        rest.pop(5)
    else:
        raise ValueError('missing replacement module exit')
    if rest != expected:
        raise ValueError('unexpected exit during Restart or Quit')

    peers = [(2, 1), (4, 1), (5, 1), (7, 1), (1, 1), (2, 2), (8, 1), (3, 1)]
    expected = [(i, g, 6, n) for n, (i, g) in enumerate(peers, 1)]
    expected += [(i, 1, 10, n) for n, i in enumerate((2, 3, 1, 0), 1)]
    if clean != expected:
        raise ValueError('incorrect generation or incomplete reclamation')


def read_xids(pixel, after):
    """Decode one upper-client row from the doubled Slate scanout."""
    def cell(index):
        x, y = 8 + 4 * index, 174 + 8 * after
        values = {pixel(x + dx, y + dy) for dx in range(4) for dy in range(4)}
        if len(values) != 1:
            raise ValueError('incomplete XID cell')
        return values.pop()

    ids = []
    for i in range(0, 12, 2):
        high, low = cell(i), cell(i + 1)
        if len(high) != 3 or len(low) != 3 or low != low[:1] * 3:
            raise ValueError('invalid XID encoding')
        ids.append(int.from_bytes(high + low[:1], 'big'))
    return dict(mapped=ids[:2], published=ids[2:4], stack=ids[4:], counts=list(cell(12)))


def check_xids(row, previous=None):
    mapped = row['mapped']
    if (row['counts'] != [2, 2, 2] or not all(mapped) or len(set(mapped)) != 2
            or row['published'] != mapped or row['stack'] != mapped[::-1]
            or (previous is not None and row != previous)):
        raise ValueError(f'inconsistent client order {row}')


def xid_row_ready(pixel, after):
    """Wait for the last drawn cell, then validate the full row separately."""
    # The phase strip precedes the numeric rectangles. During the first
    # paint the final cell can still be client background. The unused
    # second row is explicitly black until the second observation.
    pending = (bytes.fromhex('211e19'), bytes(3))
    y = 174 + 8 * after
    counts = pixel(56, y)
    return counts is not None and counts not in pending and all(
        pixel(56 + dx, y + dy) == counts for dx in range(4) for dy in range(4))


def focus_ready(pixel, after):
    """Upper client reports server focus, lower client explicitly lacks it."""
    def solid(x, y, color):
        return all(pixel(x + dx, y + dy) == color
                   for dx in range(4) for dy in range(4))

    # The lower client's first diagnostic would mean it received F8.
    if solid(28, 202, bytes.fromhex('9546ef')):
        raise ValueError('F8 reached the lower terminal')
    return (solid(204, 162, bytes.fromhex('63b7bb' if after else '36ce71'))
            and solid(224, 202, bytes.fromhex('e03576')))


def check_spending(data):
    """Reconcile each closed interval against the nonrenewable counter."""
    import re
    windows = {}
    balances = {}
    for line in data.splitlines():
        if b'NATIVE spend ' not in line:
            continue
        match = re.fullmatch(rb'NATIVE spend stage=([0-3]) slot=([0123457]) kind=([0-5]) '
                             rb'cost=([1-9][0-9]{0,5}) left=([0-9]{1,6}) tick=([0-9]+)', line)
        if not match:
            raise ValueError('malformed spending row')
        stage, slot, kind, cost, left, _ = map(int, match.groups())
        rows = windows.setdefault(stage, {})
        if (stage != max(windows) or (slot, kind) in rows or (slot == 0) != (kind == 5)
                or balances.setdefault(stage, left) != left):
            raise ValueError('inconsistent spending row')
        rows[slot, kind] = cost
    if list(windows) not in ([0, 1, 2, 3], [0, 1, 3]):
        raise ValueError('missing spending interval')
    previous = 1_000_000
    for stage, rows in windows.items():
        if sum(rows.values()) != previous - balances[stage]:
            raise ValueError('unreconciled spending')
        previous = balances[stage]
    return windows
