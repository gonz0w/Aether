/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <string.h>
#include "words.h"

struct word { char text[WIDTH]; unsigned hits; };
/* One-based indices reserve zero for a missing entry. */
static struct {
    unsigned next;
    struct word items[1025];
} table = {1};

int count(const char *word)
{
    unsigned i = 1;
    while (i < table.next && strcmp(table.items[i].text, word)) ++i;
    if (i == table.next) {
        if (i == 1025) return 1;
        strcpy(table.items[i].text, word);
        ++table.next;
    }
    return ++table.items[i].hits == 0;
}

int report(unsigned min)
{
    for (unsigned i = 1; i < table.next; ++i) {
        struct word *w = &table.items[i];
        if (w->hits < min) continue;
        char line[40];
        int n = snprintf(line, sizeof line, "%3u %s", w->hits, w->text);
        if (n < 0 || (size_t)n >= sizeof line || printf("%s\n", line) < 0)
            return 1;
    }
    return fflush(stdout);
}
