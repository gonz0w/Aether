/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual C result consumer; no filesystem/runtime execution. */
#include "home-native.h"
#include <assert.h>
static struct aether_fs_home_result healthy(void)
{
    struct aether_fs_home_result h = {0};
    h.version = 1;
    h.bytes = 320;
    h.flags = 61;
    h.service.ready = 1;
    h.service.requests = 200;
#ifndef AETHER_FS_PACKAGE_HASH_COLD
    h.flags |= 2;
    h.mkdir = (struct aether_fs_bootstrap_receipt){.provider = 1,
                                                   .returned = 1,
                                                   .returned_txg = 800,
                                                   .returned_state = 2,
                                                   .provider_txg = 800,
                                                   .provider_state = 2};
    h.mutation_attempts = AETHER_PACKAGE_HASH_SEED_MUTATIONS;
    h.service.txg = 900;
    h.service.state = 2;
    h.service.bytes_staged = 6;
#endif
    return h;
}
static int valid(struct aether_fs_home_result h)
{
    int protocol = 0;
    int order = aether_fs_home_order_required(&h, &protocol);
    assert(order || !protocol);
    return !protocol;
}
int main(void)
{
    struct aether_fs_home_result h = healthy();
    assert(valid(h));
    for (unsigned r = 0; r < 2; ++r) {
        for (unsigned byte = 0; byte < sizeof(h.mkdir); ++byte) {
            h = healthy();
            unsigned char *p = (unsigned char *)(r ? &h.create : &h.mkdir);
            p[byte] ^= 1;
            assert(!valid(h));
        }
    }
    const unsigned facts[] = {0, 1, 96, 97, 255, 256, 257};
    for (unsigned i = 0; i < sizeof(facts) / sizeof(facts[0]); ++i) {
        h = healthy();
        h.service.requests = facts[i];
        assert(valid(h) ==
               (facts[i] > 0 && facts[i] <= 256 &&
                h.mutation_attempts <= (h.mkdir.provider != 0) + facts[i]));
    }
    for (unsigned which = 0; which < 13; ++which) {
        h = healthy();
        switch (which) {
        case 0:
            h.version = 2;
            break;
        case 1:
            h.bytes = 319;
            break;
        case 2:
            h.flags ^= 2;
            break;
        case 3:
            h.flags |= 64;
            break;
        case 4:
            h.flags &= ~UINT64_C(16);
            break;
        case 5:
            h.flags &= ~UINT64_C(8);
            break;
        case 6:
            h.flags &= ~UINT64_C(32);
            break;
        case 7:
            h.service.state = 3;
            break;
        case 8:
            h.service.ready = 0;
            break;
        case 9:
            h.service.txg = 0;
            h.service.state = 2;
            break;
        case 10:
            h.service.bytes_staged = 4097;
            break;
        case 11:
            h.mutation_attempts = 68;
            break;
        case 12:
            h.phase = 10;
            break;
        }
        assert(!valid(h));
    }
#ifdef AETHER_FS_PACKAGE_HASH_COLD
    const unsigned phases[] = {2, 3, 5, 7, 8};
    for (unsigned i = 0; i < sizeof(phases) / sizeof(phases[0]); ++i) {
        h = (struct aether_fs_home_result){.version = 1,
                                           .bytes = 320,
                                           .flags = 60,
                                           .phase = phases[i],
                                           .error_kind = 10,
                                           .error_value = 5};
        assert(valid(h));
    }
    for (unsigned i = 0; i < 8; ++i) {
        int protocol = 0;
        h = healthy();
        switch (i) {
        case 0:
            h.mutation_attempts = 1;
            break;
        case 1:
            h.service.txg = 800;
            break;
        case 2:
            h.service.bytes_staged = 1;
            break;
        case 3:
            h.service.state = 2;
            break;
        case 4:
            h.service.reader_close = -5;
            break;
        case 5:
            h.service.writer_close = -5;
            break;
        case 6:
            h.service.error = -5;
            break;
        case 7:
            h.service.stop = 2;
            break;
        }
        /* Dirty/failure facts never select the healthy no-order exception. */
        assert(aether_fs_home_order_required(&h, &protocol));
        assert(protocol);
    }
#endif
    return 0;
}
