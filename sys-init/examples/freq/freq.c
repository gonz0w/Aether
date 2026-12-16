/* SPDX-License-Identifier: BSD-2-Clause */
#include <ctype.h>
#include <stdio.h>
#include "words.h"

int main(int argc, char **argv)
{
    unsigned min = 1;
    char extra, word[WIDTH];
    if (argc > 2 || (argc == 2 &&
        (sscanf(argv[1], "%1u%c", &min, &extra) != 1 || !min))) {
        fprintf(stderr, "usage: freq [1-9]\n");
        return 64;
    }
    int c, n = 0;
    do {
        c = getchar();
        if (isalpha(c)) {
            if (n == WIDTH - 1) return 1;
            word[n++] = tolower(c);
        } else if (n) {
            word[n] = 0;
            if (count(word)) return 1;
            n = 0;
        }
    } while (c != EOF);
    return ferror(stdin) || report(min);
}
