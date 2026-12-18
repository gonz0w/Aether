/* SPDX-License-Identifier: BSD-2-Clause */
/* Independent of the package client. Request only notes and draft. */
#include <stdio.h>

static int same(const char *path, const char *expected)
{
    FILE *f = fopen(path, "rb");
    if (!f)
        return 0;
    while (*expected && fgetc(f) == *expected)
        expected++;
    int ok = !*expected && fgetc(f) == EOF && feof(f) && !ferror(f);
    return fclose(f) == 0 && ok;
}

int main(void)
{
    if (!same("notes", "keep my notes\n"))
        return 41;
    if (!same("draft", "chapter two"))
        return 42;
    return 0;
}
