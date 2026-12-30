/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <unistd.h>
#include <string.h>

int main(void)
{
    char b[4096];
    int i, j, n;
    n = fread(b, 1, 4096, stdin);
    if (n == 14 && !memcmp(b, "keep my notes\n", 14)) {
        if (!feof(stdin) || ferror(stdin)) return 11;
        for (i = 0; i < 16; i++) {
            memset(b, i + 1, 4096);
            if (fwrite(b, 1, 4096, stdout) != 4096) return 12;
        }
        if (fflush(stdout) || ferror(stdout)) return 13;
        if (write(1, b, 1) != -1) return 14;
        return 0;
    }
    for (i = 0; i < 16; i++) {
        if (i) n = fread(b, 1, 4096, stdin);
        if (n != 4096) return 21;
        for (j = 0; j < 4096; j++)
            if (b[j] != i + 1) return 22;
    }
    if (fgetc(stdin) != EOF || !feof(stdin) || ferror(stdin)) return 23;
    return puts("EXACT") < 0;
}
