# SPDX-License-Identifier: BSD-2-Clause
"""Input guard for the pinned 320x240, two-window FVWM session."""

PROMPT = 'AETHER-ZSH>'
WORKDIR_PROMPT = '[/home] Zsh>'
# Stay on exposed client strips, clear of both prompts and the overlap.
POINTS = ((200, 30), (200, 208))


# Fixed 6x13 glyphs of "Aether Terminal 2" in the installed FVWM title
# bar. The shorter label uses the first 15 cells, centered six pixels
# farther right. Include blank margins so a partial suffix cannot match.
TITLE_INK = (
    '..#...............#.......................#####......................................##..........###..',
    '.#.#.........#....#.........................#.......................#.................#.........#...#.',
    '#...#........#....#.........................#.........................................#.........#...#.',
    '#...#..###..####..#.##...###..#.##..........#....###..#.##..##.#...##...#.##...###....#.............#.',
    '#...#.#...#..#....##..#.#...#.##..#.........#...#...#.##..#.#.#.#...#...##..#.....#...#............#..',
    '#####.#####..#....#...#.#####.#.............#...#####.#.....#.#.#...#...#...#..####...#...........#...',
    '#...#.#......#....#...#.#.....#.............#...#.....#.....#.#.#...#...#...#.#...#...#..........#....',
    '#...#.#...#..#..#.#...#.#...#.#.............#...#...#.#.....#.#.#...#...#...#.#..##...#.........#.....',
    '#...#..###....##..#...#..###..#.............#....###..#.....#...#..###..#...#..##.#..###........#####.',
)
TITLE_SLOTS = {'Aether Terminal': 5, 'Aether Terminal 2': 7}


def title_slot(rgb, lower, dx=0):
    """Identify the visible title even when the other window is obscured."""
    if len(rgb) != 800 * 600 * 3:
        raise ValueError('incomplete visible frame')
    x, y = (102 + dx, 50) if lower else (82, 10)
    start = 3 * ((60 + 2 * y) * 800 + 80 + 2 * x)
    for title, slot in TITLE_SLOTS.items():
        width = 6 * len(title)
        for dy, ink in enumerate(TITLE_INK):
            row = ink[:width].center(110, '.')
            pixels = b''.join((b'\0' if c == '#' else b'\xbe') * 6 for c in row)
            offset = start + dy * 4800
            if any(rgb[i:i + len(pixels)] != pixels for i in (offset, offset + 2400)):
                break
        else:
            return slot
    return None


def terminal_order(rgb, dx=0):
    """Bind lower then upper before the first key, independently of input."""
    order = (title_slot(rgb, True, dx), title_slot(rgb, False))
    return order if set(order) == {5, 7} else None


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


def moved_lower(before, after):
    """Measure the horizontal move from the title and check both exposed surfaces."""
    order = terminal_order(before)
    if not order or not raised(before, True) or not raised(after, True):
        return None

    def solid(rgb, x, y, width, height, color):
        start = 3 * ((60 + 2 * y) * 800 + 80 + 2 * x)
        line = bytes.fromhex(color) * (2 * width)
        return all(rgb.startswith(line, start + row * 2400) for row in range(2 * height))

    # The original frame spans [20, 294). Require movement beyond its
    # seven-pixel border while keeping a strip of root clear for Quit.
    for dx in range(10, 21):
        if terminal_order(after, dx) != order:
            continue
        if (solid(before, 20, 70, 1, 130, '5f5f5f')
                and solid(before, 294, 90, dx - 7, 60, '000000')
                and solid(after, 20, 46, dx, 120, '211e19')
                and solid(after, 20, 193, dx, 24, '000000')
                and solid(after, 294, 90, dx - 7, 60, '211e19')
                and solid(after, 20 + dx, 70, 1, 130, '5f5f5f')):
            return dx
    return None


def cursor_row(rgb, lower, typed, prompt=PROMPT, dx=0):
    # Include the trailing space. Require the live underline at the
    # prompt end so an older command cannot unlock input.
    x = (29 + dx if lower else 9) + 6 * (len(prompt) + 1 + typed)
    for y in range(65 if lower else 25, 216 if lower else 176, 9):
        offset = 3 * ((60 + 2 * (y + 7)) * 800 + 80 + 2 * x)
        if rgb[offset:offset + 30] == b'\xd9\xbf\x73' * 10:
            return y
    return None


def enter(lower, line, *, click, wait_frame, keys, locate, prompt=PROMPT, slot=None, dx=0):
    """Never send a command tail or Return until the target echoed its prefix."""
    def target(rgb):
        return raised(rgb, lower) and (slot is None or title_slot(rgb, lower, dx) == slot)

    click(*POINTS[lower])
    x = 29 + dx if lower else 9

    def ready(rgb):
        y = cursor_row(rgb, lower, 0, prompt, dx)
        return y is not None and target(rgb) and locate(rgb, prompt, lower, (x, y))

    pos = wait_frame('raised', ready)
    keys(line[0])

    def echoed(rgb):
        return (target(rgb) and cursor_row(rgb, lower, 1, prompt, dx) == pos[1]
                and locate(rgb, prompt + ' ' + line[0], lower, pos))

    wait_frame('first key', echoed)
    keys(line[1:] + '\n')


# Ink rows of "5. Quit Fvwm" in the installed X server's built-in fixed
# 6x13 font. Exclude blank margins and the separate mnemonic underline.
QUIT_INK = (
    '#####..............###..........................#####...................',
    '#.................#...#.........#....#..........#.......................',
    '#.................#...#..............#..........#.......................',
    '#.##..............#...#.#...#..##...####........#.....#...#.#...#.##.#..',
    '##..#.............#...#.#...#...#....#..........####..#...#.#...#.#.#.#.',
    '....#.............#...#.#...#...#....#..........#.....#...#.#.#.#.#.#.#.',
    '....#.............#...#.#...#...#....#..........#......#.#..#.#.#.#.#.#.',
    '#...#...#.........#.#.#.#..##...#....#..#.......#......#.#..#.#.#.#.#.#.',
    '.###...###.........###...##.#..###....##........#.......#....#.#..#...#.',
    '........#.............#.................................................',
)


def ready_for_menu(rgb):
    """Check both lower corners and the middle of the last painted bevel."""
    if not raised(rgb, True):
        return False
    for x in (27, 145, 284):
        offset = 3 * ((60 + 2 * 223) * 800 + 80 + 2 * x)
        strip = b''.join(rgb[i:i + 3] for i in range(offset, offset + 4 * 4800, 4800))
        if strip != bytes.fromhex('5f5f5f ffffff ffffff bebebe'):
            return False
    return True


def quit_item(rgb):
    """Locate the entire Quit label in the doubled 320x240 scanout."""
    if len(rgb) != 800 * 600 * 3:
        raise ValueError('incomplete visible frame')
    # The monochrome menu uses black ink on a light background. Find
    # candidate top rows cheaply, then check every doubled RGB pixel.
    ink = bytes(ord('#') if value < 96 else ord('.') for value in range(256))
    top = QUIT_INK[0].encode()
    for y in range(241 - len(QUIT_INK)):
        start = 3 * ((60 + 2 * y) * 800 + 80)
        row = rgb[start:start + 320 * 6:6].translate(ink)
        x = row.find(top)
        while x >= 0:
            at = start + 6 * x
            fg, bg = rgb[at:at + 3], rgb[at + 30:at + 33]
            for dy, mask in enumerate(QUIT_INK):
                line = b''.join((fg if c == '#' else bg) * 2 for c in mask)
                offset = at + dy * 4800
                if not (rgb.startswith(line, offset) and rgb.startswith(line, offset + 2400)):
                    break
            else:
                return x, y
            x = row.find(top, x + 1)
    return None


def activate_quit(wait_frame, stroke):
    """Require the same rendered item on consecutive captures before typing."""
    previous = None
    ready = False

    def stable(rgb):
        nonlocal previous, ready
        found = quit_item(rgb)
        ready = found is not None and found == previous
        previous = found
        return ready

    wait_frame('rendered FVWM Quit item', stable)
    if not ready:
        raise ValueError('Quit item not confirmed')
    stroke('5')
