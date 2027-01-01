/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AEFD_RESCUE_TR_ENTRY_H
#define AEFD_RESCUE_TR_ENTRY_H
static int aefd_rescue_tr_word(const char *a, const char *b)
{
    if (!a) return 0;
    while (*a && *a == *b) { ++a; ++b; }
    return !*a && !*b;
}
static int aefd_rescue_tr_arguments(int argc, char **argv, char **envp)
{
    return argc == 3 && argv && envp && !envp[0] && !argv[3]
        && aefd_rescue_tr_word(argv[0], "tr")
        && aefd_rescue_tr_word(argv[1], "-d")
        && aefd_rescue_tr_word(argv[2], "[:space:]");
}
#endif
