/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <stdatomic.h>
#include <stdio.h>
#include <string.h>
#include "display-producer.h"
static _Atomic uint32_t out[1024], pixels[320 * 240], response[1024];
static uint32_t source[240][324];
static struct aether_input input;
static unsigned events;
static void emit(void *ctx, int kind, int a, int b)
{
    (void)ctx;
    assert(kind == 1 && a == 38 && b == (events % 2 == 0));
    events++;
}
static void mouse_emit(void *ctx, int kind, int a, int b)
{
    (void)ctx;
    assert(kind == 2 && a == 3 && b == 4);
    events++;
}
static struct aether_producer reset(void)
{
    memset(&input, 0, sizeof input);
    events = 0;
    for (unsigned i = 0; i < 1024; ++i) {
        atomic_store(&out[i], 0);
        atomic_store(&response[i], 0);
    }
    for (unsigned i = 0; i < 320 * 240; ++i)
        atomic_store(&pixels[i], 0);
    struct aether_producer p = {0};
    atomic_store_explicit(out + 1, 1, memory_order_release);
    assert(aether_producer_init(&p, out) == 0);
    return p;
}
static int present(struct aether_producer *p)
{
    return aether_producer_present(p, out, pixels, response,
                                   (const unsigned char *)source,
                                   sizeof source[0]);
}
static int receive(struct aether_producer *p)
{
    return aether_producer_input(p, out, response, &input, emit, NULL);
}
int main(void)
{
    struct aether_producer p = reset();
    const uint32_t header[] = {0,1,320,240,1280,0x34325258,307200,0};
    for (unsigned i = 0; i < 8; ++i) assert(atomic_load(out+i)==header[i]);
    source[0][0]=0xff123456;
    source[239][319]=0xffabcdef;
    assert(receive(&p)==0 && events==0);
    assert(present(&p)==1 && atomic_load(out)==1);
    assert(atomic_load(pixels)==0x123456);
    assert(atomic_load(pixels+320*240-1)==0xabcdef);
    source[0][0]=42;
    assert(present(&p)==0 && atomic_load(out)==1 && atomic_load(pixels)==0x123456);
    atomic_store(response+1,1);
    atomic_store(response,1);
    assert(present(&p)==1 && atomic_load(out)==2 && atomic_load(pixels)==42);
    assert(aether_producer_present(&p,out,pixels,response,(void *)source,1279)==-1);
    assert(aether_producer_present(&p,out,pixels,response,((unsigned char *)source)+1,1296)==-1);

    /* A complete ring, wrapping storage twice, retains monotonic counters. */
    for (unsigned batch = 0; batch < 2; ++batch) {
        for (unsigned i=0;i<64;++i)
            atomic_store(response+16+i,i%2?0x19e:0x11e);
        atomic_store_explicit(response+2,(batch+1)*64,memory_order_release);
        assert(receive(&p)==1);
        assert(events==(batch+1)*64 && atomic_load(out+7)==(batch+1)*64);
    }
    atomic_store(response+2,127);
    assert(receive(&p)==-1); /* producer counter regression */
    atomic_store(response+2,193);
    assert(receive(&p)==-1); /* ring overrun */
    atomic_store(response+2,130);
    atomic_store(response+16,0x11e);
    atomic_store(response+17,0x300);
    assert(receive(&p)==-1 && events==128 && atomic_load(out+7)==128);
    atomic_store(response+17,0);
    assert(receive(&p)==-1 && events==128);

    p=reset();
    atomic_store(response+1,1);
    atomic_store(response+16,0x228);
    atomic_store(response+17,0x203);
    atomic_store(response+18,0x2fc);
    atomic_store_explicit(response+2,3,memory_order_release);
    assert(aether_producer_input(&p,out,response,&input,mouse_emit,NULL)==1);
    assert(events==1 && atomic_load(out+7)==3);
    p=reset();
    atomic_store(response+2,1);
    assert(receive(&p)==-1); /* input before generation */
    p=reset();
    atomic_store(response+1,2);
    assert(present(&p)==-1);
    p=reset();
    atomic_store(response+1,1);
    assert(receive(&p)==1);
    atomic_store(response+1,0);
    assert(receive(&p)==-1); /* generation retirement */
    p=reset();
    atomic_store(response+1,1);
    atomic_store(response,1);
    assert(present(&p)==-1); /* ack ahead */
    p=reset();
    assert(present(&p)==1);
    atomic_store(response+1,1);
    atomic_store(response,1);
    assert(present(&p)==1);
    atomic_store(response,0);
    assert(present(&p)==-1); /* ack regression */
    p=reset();
    p.sequence=p.acknowledged=UINT32_MAX;
    atomic_store(response+1,1);
    atomic_store(response,UINT32_MAX);
    assert(present(&p)==-1 && atomic_load(out)==0);
    p=reset();
    p.consumed=p.produced=UINT32_MAX-1;
    atomic_store(response+1,1);
    atomic_store(response+16+62,0x11e);
    atomic_store(response+2,UINT32_MAX);
    assert(receive(&p)==1 && atomic_load(out+7)==UINT32_MAX);
    atomic_store(response+2,0);
    assert(receive(&p)==-1);
    /* Kernel-seeded epochs are captured once. A new process starts with
     * zero private state and an isolated input decoder and shared mapping. */
    for (uint32_t invalid = 0; invalid <= 9; invalid += 9) {
        p = (struct aether_producer){0};
        atomic_store(out + 1, invalid);
        atomic_store(out, 99);
        assert(aether_producer_init(&p, out) == -1);
        assert(p.generation == 0 && atomic_load(out) == 99);
    }
    p = reset();
    p = (struct aether_producer){0};
    atomic_store_explicit(out + 1, 2, memory_order_release);
    assert(aether_producer_init(&p, out) == 0);
    assert(p.generation == 2 && atomic_load(out + 1) == 2);
    assert(aether_producer_init(&p, out) == -1);
    assert(receive(&p) == 0);
    assert(present(&p) == 1); /* first submission before service readiness */
    atomic_store(response + 16, 0x11e);
    atomic_store(response + 2, 1);
    atomic_store_explicit(response + 1, 1, memory_order_release);
    assert(receive(&p) == -1 && events == 0 && atomic_load(out + 7) == 0);
    assert(present(&p) == -1 && atomic_load(out) == 1);
    atomic_store_explicit(response + 1, 2, memory_order_release);
    assert(receive(&p) == 1 && events == 1 && atomic_load(out + 7) == 1);
    atomic_store_explicit(response, 1, memory_order_release);
    assert(present(&p) == 1 && atomic_load(out) == 2);
    atomic_store_explicit(response + 1, 1, memory_order_release);
    assert(receive(&p) == -1); /* old-session reply after current readiness */
    atomic_store(response + 1, 0);
    assert(present(&p) == -1); /* retirement cannot reopen initialization */
    p = (struct aether_producer){0};
    assert(receive(&p) == -1); /* no frame or input before epoch capture */
    for (uint32_t active = 1; active <= 8; ++active) {
        p = reset();
        p = (struct aether_producer){0};
        atomic_store_explicit(out + 1, active, memory_order_release);
        assert(aether_producer_init(&p, out) == 0);
        assert(p.generation == active && atomic_load(out + 1) == active);
        assert(present(&p) == 1);
        atomic_store(response + 16, 0x11e);
        atomic_store(response + 2, 1);
        atomic_store(response, 1);
        for (uint32_t other = 1; other <= 9; ++other) {
            if (other == active)
                continue;
            atomic_store_explicit(response + 1, other, memory_order_release);
            assert(receive(&p) == -1 && events == 0 && atomic_load(out + 7) == 0);
            assert(present(&p) == -1 && atomic_load(out) == 1);
        }
        atomic_store_explicit(response + 1, active, memory_order_release);
        assert(receive(&p) == 1 && events == 1 && atomic_load(out + 7) == 1);
        assert(present(&p) == 1 && atomic_load(out) == 2);
        atomic_store_explicit(response + 1, 0, memory_order_release);
        assert(receive(&p) == -1 && present(&p) == -1);
    }
    p = (struct aether_producer){0};
    atomic_store(out + 1, UINT32_MAX);
    assert(aether_producer_init(&p, out) == -1);
    p.generation = 9;
    assert(receive(&p) == -1 && present(&p) == -1);
    puts("PASS frame ownership, busy defer, latest pixels, ring bounds and eight session epochs");
}
