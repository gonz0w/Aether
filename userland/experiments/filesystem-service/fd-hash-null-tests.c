/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-routing.h"
#include "fd-table.h"
#include "fd-write.h"
#include <assert.h>
#include <stdio.h>
int main(void)
{
    unsigned char workspace[AEFD_READ_MAX], output[3] = {7, 8, 9};
    struct aefd_client client = {
        .workspace = workspace, .generation = 13, .sequence = 1, .live = 1};
    struct aefd_bindings map = {.generation = 13};
    map.slots[0] = (struct aefd_binding){AEFD_BIND_NULL, 1, 0, 0};
    map.slots[1] = (struct aefd_binding){AEFD_BIND_NULL, 2, 0, 0};
    memset(workspace, 0x5a, sizeof workspace);
    assert(aefd_routed_read(&map, &client, NULL, 0, output, sizeof output) ==
           0);
    assert(output[0] == 7 && output[1] == 8 && output[2] == 9);
    assert(aefd_routed_read(&map, &client, NULL, 1, output, sizeof output) ==
           -9);
    assert(aefd_routed_write(&map, &client, NULL, 1, output, sizeof output) ==
           3);
    assert(aefd_routed_write(&map, &client, NULL, 0, output, sizeof output) ==
           -9);
    assert(aefd_mixed_dup(&map, &client, 0, 4, 1) == 4);
    assert(map.slots[4].kind == AEFD_BIND_NULL && map.slots[4].cloexec == 1);
    assert(aefd_mixed_close(&map, &client, NULL, 0) == 0);
    assert(aefd_routed_read(&map, &client, NULL, 4, output, sizeof output) ==
           0);
    assert(aefd_mixed_close(&map, &client, NULL, 4) == 0);
    assert(aefd_mixed_close(&map, &client, NULL, 1) == 0);
    assert(client.live && client.sequence == 1);
    for (unsigned i = 0; i < sizeof workspace; ++i)
        assert(!workspace[i]);
    puts("HASH_NULL_PASS");
}
