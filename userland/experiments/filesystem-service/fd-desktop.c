/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#include <string.h>

static int descriptor(const char *text)
{
    if (!text || text[0] < '0' || text[0] > '9')
        return -1;
    if (!text[1])
        return text[0] - '0';
    if (text[0] != '1' || text[1] < '0' || text[1] > '5' || text[2])
        return -1;
    return 10 + text[1] - '0';
}

static int hexadecimal(const char *text)
{
    if (!text || !text[0] || (text[0] == '0' && text[1]))
        return 0;
    unsigned length = 0;
    while (length < 16 && text[length]) {
        char digit = text[length];
        if (!((digit >= '0' && digit <= '9') || (digit >= 'a' && digit <= 'f')))
            return 0;
        ++length;
    }
    return !text[length];
}

int aefd_desktop_arguments(const char *path, char *const argv[],
                           char *compact[5])
{
    if (!path || !argv || !compact || strcmp(path, AEFD_DESKTOP_MODULE))
        return 0;
    for (unsigned i = 0; i < 6; ++i)
        if (!argv[i])
            return 0;
    if (argv[6] || strcmp(argv[0], path) || strcmp(argv[3], "none"))
        return 0;
    int write_fd = descriptor(argv[1]), read_fd = descriptor(argv[2]);
    if (write_fd < 0 || read_fd < 0 || write_fd == read_fd ||
        !hexadecimal(argv[4]) || !hexadecimal(argv[5]))
        return 0;
    compact[0] = argv[1];
    compact[1] = argv[2];
    compact[2] = argv[4];
    compact[3] = argv[5];
    compact[4] = 0;
    return 1;
}
