# SPDX-License-Identifier: BSD-2-Clause
"""Input guard for the pinned 320x240, two-window FVWM session."""

PROMPT = 'AETHER-ZSH>'
WORKDIR_PROMPT = '[/home] Zsh>'
# Stay on exposed client strips, clear of both prompts and the overlap.
POINTS = ((200, 30), (200, 208))


def raised(rgb, lower):
    """Require a visible FVWM bevel and the opposite edge obscured."""
    if len(rgb) != 800 * 600 * 3:
        raise ValueError('incomplete visible frame')
    # Upper bottom and lower top overlap the other client. A cleared
    # client or a partially repainted border cannot establish stacking.
    bevel = bytes.fromhex('5f5f5f ffffff ffffff bebebe')
    background = bytes.fromhex('211e19') * 4
    for y, visible in ((40, lower), (183, not lower)):
        for x in (140, 170, 230):
            offset = 3 * ((60 + 2 * y) * 800 + 80 + 2 * x)
            strip = b''.join(rgb[i:i + 3] for i in range(offset, offset + 4 * 4800, 4800))
            if strip != (bevel if visible else background):
                return False
    return True


def cursor_row(rgb, lower, typed, prompt=PROMPT):
    # Include the trailing space. Require the live underline at the
    # prompt end so an older command cannot unlock input.
    x = (29 if lower else 9) + 6 * (len(prompt) + 1 + typed)
    for y in range(65 if lower else 25, 216 if lower else 176, 9):
        offset = 3 * ((60 + 2 * (y + 7)) * 800 + 80 + 2 * x)
        if rgb[offset:offset + 30] == b'\xd9\xbf\x73' * 10:
            return y
    return None


def enter(lower, line, *, click, wait_frame, keys, locate, prompt=PROMPT):
    """Never send a command tail or Return until the target echoed its prefix."""
    click(*POINTS[lower])
    x = 29 if lower else 9

    def ready(rgb):
        y = cursor_row(rgb, lower, 0, prompt)
        return y is not None and raised(rgb, lower) and locate(rgb, prompt, lower, (x, y))

    pos = wait_frame('raised', ready)
    keys(line[0])

    def echoed(rgb):
        return (raised(rgb, lower) and cursor_row(rgb, lower, 1, prompt) == pos[1]
                and locate(rgb, prompt + ' ' + line[0], lower, pos))

    wait_frame('first key', echoed)
    keys(line[1:] + '\n')
