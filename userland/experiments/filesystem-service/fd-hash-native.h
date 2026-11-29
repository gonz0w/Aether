/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_HASH_NATIVE_H
#define AETHER_FD_HASH_NATIVE_H
#include <stddef.h>
#include <sys/types.h>
int aefd_hash_open(const char *, int, mode_t);
int aefd_hash_access(const char *, int);
int aefd_hash_chdir(const char *);
char *aefd_hash_getcwd(char *, size_t);
unsigned aefd_shell_hash_role(void);
#endif
