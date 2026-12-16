/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include "inc/lines.h"

#define LIMIT 12288
static struct {
    unsigned shortest, longest;
    unsigned hits[LIMIT];
} lengths = {LIMIT};

int count(unsigned n)
{
    if (n >= LIMIT) return 1;
    if (n < lengths.shortest) lengths.shortest = n;
    if (n > lengths.longest) lengths.longest = n;
    ++lengths.hits[n];
    return 0;
}

int report(void)
{
    for (unsigned i = lengths.shortest; i <= lengths.longest; ++i) {
        unsigned n = lengths.hits[i];
        if (n && printf("%u %u\n", i, n) < 0) return 1;
    }
    return fflush(stdout);
}
