/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <stdlib.h>

void map(unsigned char *, size_t);

int main(void)
{
    unsigned char *buf = malloc(512);
    if (!buf) return 1;
    size_t n;
    while ((n = fread(buf, 1, 512, stdin))) {
        map(buf, n);
        if (fwrite(buf, 1, n, stdout) != n) break;
    }
    free(buf);
    return n || ferror(stdin) || fflush(stdout);
}
