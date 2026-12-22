/* SPDX-License-Identifier: BSD-2-Clause */
#include "wire.h"
#include <string.h>
static void put(unsigned char *b, uint64_t value, unsigned n)
{
    for (unsigned i = 0; i < n; ++i)
        b[i] = (unsigned char)(value >> (8 * i));
}
static uint64_t get(const unsigned char *b, unsigned n)
{
    uint64_t value = 0;
    for (unsigned i = 0; i < n; ++i)
        value |= (uint64_t)b[i] << (8 * i);
    return value;
}
static int bad(struct aesp_wire *wire)
{
    wire->poisoned = 1;
    return -1;
}
int aesp_wire_call(void *raw, const struct aesp_request *req,
                   struct aesp_reply *out)
{
    struct aesp_wire *wire = raw;
    if (!wire || wire->poisoned || !wire->exchange)
        return -1;
    if (req->operation > AESP_BYTES || req->length > 16 ||
        (req->operation != AESP_READ && req->operation != AESP_WRITE &&
         req->operation != AESP_BIND && req->operation != AESP_CONNECT &&
         req->length) ||
        ((req->operation == AESP_CREATE || req->operation == AESP_SOCKET) &&
         req->handle) ||
        (req->length && !req->bytes))
        return AESP_UNSUPPORTED;
    unsigned char b[32] = {0};
    put(b, req->operation, 4);
    put(b + 4, req->length, 4);
    put(b + 8, req->handle, 8);
    if ((req->operation == AESP_WRITE || req->operation == AESP_BIND ||
         req->operation == AESP_CONNECT) &&
        req->length)
        memcpy(b + 16, req->bytes, req->length);
    if (!wire->exchange(wire->channel, b))
        return bad(wire);
    uint64_t status = get(b, 4), count = get(b + 4, 4);
    if (status > AESP_UNSUPPORTED)
        return bad(wire);
    if (status) {
        for (unsigned i = 4; i < 32; ++i)
            if (b[i])
                return bad(wire);
        return (int)status;
    }
    uint64_t a = get(b + 8, 8), second = 0;
    unsigned tail = 16;
    switch (req->operation) {
    case AESP_CREATE:
        second = get(b + 16, 8);
        tail = 24;
        if (count || !a || !second || a == second)
            return bad(wire);
        break;
    case AESP_SOCKET:
    case AESP_ACCEPT:
    case AESP_DUP:
        if (count || !a || a == req->handle)
            return bad(wire);
        break;
    case AESP_BYTES:
        if (count > 32 || a)
            return bad(wire);
        break;
    case AESP_READY:
        if (count > 7 || a)
            return bad(wire);
        break;
    case AESP_GETFL:
        if (count != 1 || a)
            return bad(wire);
        break;
    case AESP_READ:
        if (count > req->length || a)
            return bad(wire);
        tail = 16 + (unsigned)count;
        break;
    case AESP_WRITE:
        if (count > req->length || a)
            return bad(wire);
        break;
    case AESP_BIND:
    case AESP_LISTEN:
    case AESP_CONNECT:
    case AESP_CLOSE:
        if (count || a)
            return bad(wire);
        break;
    }
    for (unsigned i = tail; i < 32; ++i)
        if (b[i])
            return bad(wire);
    if (req->operation == AESP_READ && count)
        memcpy(req->bytes, b + 16, (size_t)count);
    *out = (struct aesp_reply){{a, second}, (size_t)count};
    return AESP_OK;
}
