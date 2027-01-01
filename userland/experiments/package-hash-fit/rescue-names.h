/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AEFD_RESCUE_NAMES_H
#define AEFD_RESCUE_NAMES_H
static int aefd_rescue_name(const char *name)
{
    static const char *const allowed[] = {
        "[",
        "basename",
        "cat",
        "dirname",
        "echo",
        "false",
        "head",
        "ln",
        "mkdir",
        "mktemp",
        "printf",
        "pwd",
        "rmdir",
        "test",
        "true",
        "wc",
    };
    if (!name) return 0;
    for (unsigned i = 0; i < sizeof allowed / sizeof allowed[0]; ++i) {
        const char *a = name, *b = allowed[i];
        while (*a && *a == *b) { ++a; ++b; }
        if (!*a && !*b) return 1;
    }
    return 0;
}
#endif
