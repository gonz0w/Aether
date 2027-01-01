/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-zsh-external.h"
#include "fd-libc.h"
#include "fd-exec.h"
#ifdef AEFD_PACKAGE_HASH
#include "fd-hash-native.h"
#endif
#if !defined(AEFD_ZSH_PROCESS_BINDINGS) || !defined(AEFD_ZSH_HELPER_ENTRY) ||  \
    defined(AEFD_ZSH_DIAGNOSTIC)
#error                                                                         \
    "helper requires its fresh selected process entry without parent diagnostic"
#endif
#if defined(AEFD_RESCUE_TR) || defined(AEFD_RESCUE_SET)
#include <stdlib.h>
extern char **environ;
#endif
#ifdef AEFD_RESCUE_SET
#include "rescue-set.h"
#include <string.h>
#ifndef AEFD_RESCUE_NAME
#error "rescue set helper requires its own selected name"
#endif
#endif
#ifdef AEFD_RESCUE_TR
#include <stdlib.h>
#include "../package-hash-fit/rescue-tr-entry.h"
extern char **environ;
#endif
#ifdef AEFD_RESCUE_TOOLS
#include "../package-hash-fit/rescue-names.h"
#endif
#ifdef AEFD_MAKE_ENTRY
extern int __real_main(int, char **, char **);
#else
extern int __real_main(int, char **);
#endif
_Noreturn void __real__exit(int);
#ifdef AEFD_PACKAGE_BYTECOUNT
extern int64_t aefd_shell_bytecount_stdio(void);
#endif
#ifdef AEFD_MAKE_ENTRY
int __wrap_main(int argc, char **argv, char **envp)
#else
int __wrap_main(int argc, char **argv)
#endif
{
#ifdef AEFD_RESCUE_SET
    if (argc < 1 || argc > 20 || !argv || argv[argc] || !environ || environ[0]
        || !argv[0] || strcmp(argv[0], AEFD_RESCUE_NAME)
        || !aefd_rescue_set_arguments(NULL, argv))
        __real__exit(126);
#endif
#ifdef AEFD_RESCUE_TR
    if (!aefd_rescue_tr_arguments(argc, argv, environ))
        __real__exit(126);
#endif
#ifdef AEFD_RESCUE_TOOLS
    if (argc < 1 || !argv || !aefd_rescue_name(argv[0]))
        __real__exit(126);
#endif
    if (aefd_shell_start() ||
#ifdef AEFD_PACKAGE_HASH
        aefd_shell_role() < 2 || aefd_shell_role() > AEFD_PEER_COUNT ||
        (aefd_shell_hash_role() != 2
#ifdef AEFD_PACKAGE_IMPORT
         && aefd_shell_hash_role() != 3
#endif
        ) ||
#else
        aefd_shell_role() != 2 ||
#endif
#ifdef AEFD_PACKAGE_BYTECOUNT
        aefd_shell_bytecount_stdio() ||
#endif
        aefd_shell_ready())
        __real__exit(143);
    /* CRT arguments/environment come from the exact committed exec record. */
#if defined(AEFD_RESCUE_TR) || defined(AEFD_RESCUE_SET)
    /* Run registered finalizers before musl calls the wrapped _Exit. */
    exit(__real_main(argc, argv));
#elif defined(AEFD_MAKE_ENTRY)
    __wrap__exit(__real_main(argc, argv, envp));
#else
    __wrap__exit(__real_main(argc, argv));
#endif
}
