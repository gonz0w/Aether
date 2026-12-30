/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <string.h>

int main(int n, char **v)
{
    char b[4096];
    FILE *f;
    int i, j, e = 0;
    if (n == 2 && !strcmp(v[1], "fill")) {
        f = fopen("limit", "wbx");
        if (!f) return 11;
        for (i = 0; i < 16 && !e; i++) {
            memset(b, i + 1, 4096);
            if (fwrite(b, 1, 4096, f) != 4096) e = 12;
        }
        if (!e && (fflush(f) || ferror(f))) e = 13;
        if (!e) {
            i = fputc(1, f);
            j = fflush(f);
            if ((i != EOF && j != EOF) || !ferror(f)) e = 14;
        }
        fclose(f);
        return e;
    }
    if (n != 1) return 64;
    f = fopen("limit", "rb");
    if (!f) return 21;
    for (i = 0; i < 16 && !e; i++) {
        if (fread(b, 1, 4096, f) != 4096) e = 22;
        for (j = 0; j < 4096 && !e; j++)
            if (b[j] != i + 1) e = 23;
    }
    if (!e && (fgetc(f) != EOF || !feof(f) || ferror(f))) e = 24;
    if (fclose(f) && !e) e = 25;
    if (e) return e;
    f = fopen("notes", "rb");
    if (!f) return 31;
    const char *s = "keep my notes\n";
    while (*s && fgetc(f) == *s) s++;
    e = *s || fgetc(f) != EOF || !feof(f) || ferror(f);
    return fclose(f) || e ? 32 : 0;
}
