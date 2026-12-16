/* SPDX-License-Identifier: BSD-2-Clause */
#include "home-native.h"
#include <assert.h>
int main(void)
{
#ifdef AETHER_FS_DEVELOPMENT_CC
    assert(AETHER_FS_HOME_REQUEST_LIMIT == 16384);
#else
    assert(AETHER_FS_HOME_REQUEST_LIMIT == 8192);
#endif
    struct aether_fs_home_result value = {0};
    value.version = 1;
    value.bytes = sizeof value;
    value.flags = 63;
    value.service.ready = 1;
    value.service.requests = AETHER_PACKAGE_HASH_SEED_MUTATIONS + 24;
    value.flags &= ~AETHER_FS_HOME_ORDER_REQUIRED;
    int zero = 0;
    assert(!aether_fs_home_order_required(&value, &zero) && !zero);
    value.service.reader_close = -5;
    assert(aether_fs_home_order_required(&value, &zero) && zero);
    value.service.reader_close = 0;
    value.flags |= AETHER_FS_HOME_ORDER_REQUIRED;
    unsigned counts[] = {1, 2, 17, AETHER_PACKAGE_HASH_SEED_MUTATIONS};
    for (unsigned i = 0; i < sizeof counts / sizeof counts[0]; ++i) {
        value.mutation_attempts = counts[i];
        int protocol = 0;
        assert(aether_fs_home_order_required(&value, &protocol) && !protocol);
    }
    value.mutation_attempts = AETHER_PACKAGE_HASH_SEED_MUTATIONS + 1;
    int invalid_protocol = 0;
    assert(aether_fs_home_order_required(&value, &invalid_protocol) && invalid_protocol);
    value.mutation_attempts = AETHER_PACKAGE_HASH_SEED_MUTATIONS;
    value.flags &= ~AETHER_FS_HOME_ORDER_REQUIRED;
    int protocol = 0;
    assert(aether_fs_home_order_required(&value, &protocol) && protocol);
    value.flags = 62;
    value.phase = 5;
    value.error_kind = 10;
    value.error_value = 5;
    value.mutation_attempts = 1;
    value.service = (struct aether_fs_service_result){0};
    protocol = 0;
    assert(aether_fs_home_order_required(&value, &protocol) && !protocol);
    return 0;
}
