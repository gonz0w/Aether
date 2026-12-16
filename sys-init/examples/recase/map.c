/* SPDX-License-Identifier: BSD-2-Clause */
#include <ctype.h>
#include <stddef.h>
#include "mode.h"

void map(unsigned char *buf, size_t n)
{
    for (size_t i = 0; i < n; ++i)
        buf[i] = MAP(buf[i]);
}
