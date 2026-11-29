/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_QUERY_NATIVE_H
#define AETHER_FD_QUERY_NATIVE_H
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>
int aefd_query_openat(int, const char *, int, mode_t);
int aefd_query_accessat(int, const char *, int, int);
long aefd_query_raw_getdents(int, void *, size_t);
int64_t aefd_query_getfl(int);
#endif
