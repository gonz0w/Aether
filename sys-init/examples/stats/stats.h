/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef STATS_H
#define STATS_H
#include <stdint.h>
extern uint64_t lines, words, bytes, longest;
int scan(void);
#endif
