/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_SOCKET_WIRE_H
#define AETHER_SOCKET_WIRE_H
#include "socket-libc.h"
/* One outstanding synchronous request. On ambiguous completion poison the
 * transport and stop all use until the owner confirms process termination. */
struct aesp_wire {
    void *channel;
    int (*exchange)(void *, unsigned char[32]);
    unsigned poisoned;
};
int aesp_wire_call(void *, const struct aesp_request *, struct aesp_reply *);
#endif
