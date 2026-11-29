/* SPDX-License-Identifier: BSD-2-Clause */
/* Exact C handoff validation for a writer with no bootstrap mutation and cold. */
#include "home-native.h"
#include <assert.h>
int main(void)
{
    struct aether_fs_home_result value = {0};
    value.version = 1;
    value.bytes = sizeof value;
    value.flags = 61;
    value.service.ready = 1;
    value.service.requests = 100;
#ifdef AETHER_FS_PACKAGE_QUERY_SECOND
    value.flags |= AETHER_FS_HOME_ORDER_REQUIRED;
    value.mutation_attempts = AETHER_PACKAGE_HASH_SEED_MUTATIONS;
    value.service.txg = 7;
    value.service.state = 2;
    value.service.bytes_staged = 1757;
#endif
    int protocol = 0;
    int required = aether_fs_home_order_required(&value, &protocol);
    assert(!protocol);
#ifdef AETHER_FS_PACKAGE_QUERY_SECOND
    assert(required);
#else
    assert(!required);
#endif
    value.mkdir.provider = 1;
    protocol = 0;
    assert(aether_fs_home_order_required(&value, &protocol) && protocol);
    return 0;
}
