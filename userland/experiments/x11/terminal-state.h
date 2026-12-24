/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_TERMINAL_STATE_H
#define AETHER_TERMINAL_STATE_H
#include <string.h>
#define TERM_COLS 120
#define TERM_ROWS 50
struct terminal {
    unsigned cols, rows, x, y, caps;
    unsigned pending;
    unsigned char keys[64];
    unsigned char cells[TERM_ROWS][TERM_COLS], dirty[TERM_ROWS][TERM_COLS];
};
static int terminal_enqueue(struct terminal *t, unsigned key)
{
    if (!key)
        return 1;
    if (t->pending == sizeof t->keys)
        return 0;
    t->keys[t->pending++] = key - 1;
    return 1;
}
static unsigned terminal_front(const struct terminal *t)
{
    return t->pending ? t->keys[0] + 1u : 0;
}
static void terminal_ack(struct terminal *t)
{
    if (t->pending) {
        memmove(t->keys, t->keys + 1, --t->pending);
        t->keys[t->pending] = 0;
    }
}
static void terminal_size(struct terminal *t, unsigned cols, unsigned rows)
{
    if (!cols)
        cols = 1;
    if (!rows)
        rows = 1;
    if (cols > TERM_COLS)
        cols = TERM_COLS;
    if (rows > TERM_ROWS)
        rows = TERM_ROWS;
    /* Retain the visible intersection. Retire clipped text on shrink. */
    for (unsigned y = 0; y < TERM_ROWS; ++y)
        for (unsigned x = 0; x < TERM_COLS; ++x)
            if (y >= rows || x >= cols || y >= t->rows || x >= t->cols)
                t->cells[y][x] = ' ';
    t->cols = cols;
    t->rows = rows;
    if (t->x >= cols)
        t->x = cols - 1;
    if (t->y >= rows)
        t->y = rows - 1;
    memset(t->dirty, 1, sizeof t->dirty);
}
static void terminal_line(struct terminal *t)
{
    if (++t->y < t->rows)
        return;
    memmove(t->cells, t->cells + 1, (t->rows - 1) * TERM_COLS);
    memset(t->cells[t->rows - 1], ' ', TERM_COLS);
    t->y = t->rows - 1;
    memset(t->dirty, 1, sizeof t->dirty);
}
static void terminal_byte(struct terminal *t, unsigned char b)
{
    t->dirty[t->y][t->x] = 1;
    if (b == '\r')
        t->x = 0;
    else if (b == '\n')
        terminal_line(t);
    else if (b == '\b') {
        if (t->x)
            --t->x;
    } else if (b == '\t') {
        unsigned spaces = 8 - t->x % 8;
        while (spaces--)
            terminal_byte(t, ' ');
    } else if (b >= 32) {
        t->cells[t->y][t->x] = b < 127 ? b : '?';
        if (++t->x == t->cols) {
            t->x = 0;
            terminal_line(t);
        }
    }
    t->dirty[t->y][t->x] = 1;
}
/* X.Org's development keymap maps set-1 scan codes to scan+8.
 * Fixed US layout, ASCII only, no terminal escape-key claims. */
static unsigned terminal_key(struct terminal *t, unsigned key, unsigned state)
{
    static const char plain[] = "\0\0331234567890-=\177\tqwertyuiop[]"
                                "\r\0asdfghjkl;'`\0\\zxcvbnm,./\0*\0 ";
    static const char shifted[] = "\0\033!@#$%^&*()_+\177\tQWERTYUIOP{}"
                                  "\r\0ASDFGHJKL:\"~\0|ZXCVBNM<>?\0*\0 ";
    if (key == 66) {
        t->caps ^= 1;
        return 0;
    }
    if (key < 8 || key - 8 >= sizeof plain - 1)
        return 0;
    unsigned scan = key - 8, b = (state & 1 ? shifted : plain)[scan];
    if (b >= 'a' && b <= 'z' && t->caps)
        b -= 32;
    else if (b >= 'A' && b <= 'Z' && t->caps)
        b += 32;
    if (state & 4) {
        if (b >= 'a' && b <= 'z')
            b -= 32;
        if (b >= '@' && b <= '_')
            return b - '@' + 1;
        if (b == ' ')
            return 1;
        return 0;
    }
    return b ? b + 1 : 0;
}
#endif
