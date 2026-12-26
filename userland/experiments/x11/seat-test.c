/* SPDX-License-Identifier: BSD-2-Clause */
/* Host peer for the Rust display test. Use the real X.Org publication and
 * input routines, with shared words supplied by the test instead of a grant. */
#include <assert.h>
#include "display-producer.h"

static struct aether_producer producer;
static struct aether_input input;
static uint32_t image[240][321];

static void event(void *context, int kind, int a, int b)
{
    unsigned *count = context;
    const int expected[][3] = {{1, 38, 1}, {1, 38, 0}, {2, 3, 4}};
    assert(*count < 3);
    assert(kind == expected[*count][0] && a == expected[*count][1] &&
           b == expected[*count][2]);
    ++*count;
}

int seat_exchange(_Atomic uint32_t *out, _Atomic uint32_t *pixels,
                  const _Atomic uint32_t *response, uint32_t color)
{
    if (!producer.generation && aether_producer_init(&producer, out))
        return -1;
    unsigned events = 0;
    if (aether_producer_input(&producer, out, response, &input, event,
                              &events) < 0)
        return -1;
    image[239][319] = color;
    int result =
        aether_producer_present(&producer, out, pixels, response,
                                (const unsigned char *)image, sizeof image[0]);
    return result < 0 ? result : result + 10 * (int)events;
}
