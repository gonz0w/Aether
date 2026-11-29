/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_HASH_ENV_H
#define AETHER_FD_HASH_ENV_H
#include <stddef.h>
/* Closed tool record only. Bounded actual C vectors, no native effects. Invalid
 * input leaves output untouched. The Owner independently checks the four core
 * values against its actual held CWD before filesystem/exec effects. */
int aefd_hash_arguments(unsigned char[272], const char *, char *const[],
                        char *const[]);
#endif
