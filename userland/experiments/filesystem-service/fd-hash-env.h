/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_HASH_ENV_H
#define AETHER_FD_HASH_ENV_H
#include <stddef.h>
/* Closed tool record only. Bounded actual C vectors, no native effects. Invalid
 * input leaves output untouched. The Owner independently checks the four core
 * values against its actual held CWD before filesystem/exec effects. */
#ifdef AEFD_PACKAGE_QUERY
#define AEFD_TOOL_ARG_COUNT 20U
#elif defined(AEFD_PACKAGE_MAWK)
#define AEFD_TOOL_ARG_COUNT 8U
#else
#define AEFD_TOOL_ARG_COUNT 4U
#endif
#ifdef AEFD_PACKAGE_QUERY
#define AEFD_TOOL_ARG_BYTES 512U
int aefd_query_arguments_valid(const unsigned char[AEFD_TOOL_ARG_BYTES]);
#else
#define AEFD_TOOL_ARG_BYTES (16U + 32U * (AEFD_TOOL_ARG_COUNT + 4U))
#endif
int aefd_hash_arguments(unsigned char[AEFD_TOOL_ARG_BYTES], const char *, char *const[],
                        char *const[]);
#endif
