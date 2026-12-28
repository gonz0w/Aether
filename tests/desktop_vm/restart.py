# SPDX-License-Identifier: BSD-2-Clause
"""Evidence for one in-place FVWM Restart and a final normal Quit."""


def check_strip(bits, after):
    """Eight checks before and eight after. The phase marker is read separately."""
    if (len(bits) != 16 or any(type(bit) is not bool for bit in bits)
            or bits != [True] * 8 + [after] * 8):
        raise ValueError(f'incomplete Restart observation after={after} bits={bits}')


def check_lifecycle(admissions, exits, clean):
    """Only the module is reclaimed and admitted again before Quit."""
    initial = [(i, 1) for i in (0, 1, 1, 8, 3, 2, 4, 5, 7, 2, 3)]
    if admissions != initial + [(2, 2)]:
        raise ValueError('unexpected launch or missing FvwmMFL renewal')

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
