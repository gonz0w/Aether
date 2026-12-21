/* SPDX-License-Identifier: BSD-2-Clause */
/* Freestanding callers for the existing int 0x81 native experiment ABI. */
typedef unsigned long u64;
typedef unsigned char u8;
struct reply {
    long value;
    u64 kind;
    u64 cap;
};
static struct reply call(u64 op, u64 a, u64 b, u64 c, u64 d, u64 e, u64 f)
{
    register u64 r10 __asm__("r10") = d;
    register u64 r8 __asm__("r8") = e;
    register u64 r9 __asm__("r9") = f;
    __asm__ volatile("int $0x81"
                     : "+a"(op), "+D"(a), "+S"(b), "+d"(c), "+r"(r10), "+r"(r8),
                       "+r"(r9)
                     :
                     : "memory", "cc", "rcx");
    return (struct reply){(long)op, r8, a};
}
static void emit(u8 stage)
{
    u8 bytes[8] = {stage, 0, 0, 0, 0, 0, 0, 0};
    if (call(0x10001, 1, (u64)bytes, 8, 0, 0, 0).value != 8)
        __asm__ volatile("ud2");
}
static void fail(u8 stage)
{
    emit(stage);
    __asm__ volatile("ud2");
    __builtin_unreachable();
}
static void check(int ok, u8 stage)
{
    if (!ok)
        fail(stage);
}
__asm__(".text\n.global _start\n_start:\nmov %rsp,%rdi\nand $-16,%rsp\ncall "
        "run\nud2\n");
#if defined(HELPER)
struct control {
    u64 cap;
    volatile unsigned flag;
    volatile unsigned seen;
    volatile unsigned clear;
    unsigned parent;
    unsigned status;
};
static void worker(struct control *c)
{
    long id = call(0x28007, c->cap, 0, 0, 0, 0, 0).value;
    check(id > 0, 220);
    c->seen = (unsigned)id;
    c->clear = (unsigned)id;
    while (!c->flag)
        call(0x1fffe, 0, 0, 0, 0, 0, 0);
    call(0x28001, c->cap, c->status, 0, 0, 0, 0);
    fail(220);
}
static long start_thread(u64 cap, u64 region, struct control *c)
{
    u64 descriptor[12] = {
        1UL | (96UL << 32), (u64)worker,   region + 4096,   4096,
        region + 8192 - 8,  region + 8192, (u64)&c->clear,  (u64)c,
        region + 8192,      4096,          (u64)&c->parent, 0};
    return call(0x28006, cap, (u64)descriptor, 0, 0, 0, 0).value;
}
static void finish_thread(u64 cap, long id, struct control *c)
{
    long state;
    do {
        state = call(0x2800b, cap, (u64)id, 0, 0, 0, 0).value;
        if (!state)
            call(0x1fffe, 0, 0, 0, 0, 0, 0);
    } while (!state);
    check(state == (long)c->status + 1 && c->seen == (unsigned)id &&
              c->parent == (unsigned)id && c->clear == 0,
          220);
    check(call(0x2800a, cap, (u64)id, 0, 0, 0, 0).value == 0, 220);
}
void run(u64 *entry)
{
    check(call(0x2300c, 0xa001, 4096, 0, 0, 0, 0).value == -13, 220);
    if (*(const u8 *)entry[1] == 'h') {
        check(call(0x23003, 0, 0, 0, 0, 0, 0).value == -11, 220);
        call(0x1003c, 0, 0, 0, 0, 0, 0);
        fail(220);
    }
    check(*(const u8 *)entry[1] == 't', 220);
    u64 *aux = entry + 1 + entry[0] + 1;
    while (*aux)
        ++aux;
    ++aux;
    u64 cap = 0, memory = 0;
    for (; aux[0]; aux += 2) {
        if (aux[0] == 0xa006)
            cap = aux[1];
        if (aux[0] == 0xa000)
            memory = aux[1];
    }
    check(cap && memory, 220);
    struct control controls[2] = {{cap, 0, 0, 0, 0, 7}, {cap, 0, 0, 0, 0, 8}};
    u64 regions[2];
    long ids[2];
    for (unsigned i = 0; i < 2; ++i) {
        long r = call(0x22001, memory, 3 * 4096, 3, 0, 0, 0).value;
        check(r == (long)(0x10000000UL + i * 3 * 4096), 220);
        regions[i] = (u64)r;
        check(call(0x22002, memory, (u64)r, 4096, 0, 0, 0).value == 0, 220);
        *(volatile u8 *)((u64)r + 4096) = 0;
        *(volatile u8 *)((u64)r + 8192) = 0;
        ids[i] = start_thread(cap, (u64)r, &controls[i]);
        check(ids[i] > 0, 220);
    }
    check(ids[0] != ids[1], 220);
    while (!controls[0].seen || !controls[1].seen)
        call(0x1fffe, 0, 0, 0, 0, 0, 0);
    for (unsigned i = 0; i < 2; ++i) {
        check(call(0x22002, memory, regions[i], 4096, 3, 0, 0).value == -13,
              220);
        check(call(0x22003, memory, regions[i], 4096, 0, 0, 0).value == -13,
              220);
        check(call(0x22002, memory, regions[i] + 4096, 4096, 1, 0, 0).value ==
                  -13,
              220);
        check(call(0x22003, memory, regions[i] + 4096, 4096, 0, 0, 0).value ==
                  -13,
              220);
    }
    check(call(0x23003, 0, 0, 0, 0, 0, 0).value == -16, 220);
    controls[0].flag = controls[1].flag = 1;
    finish_thread(cap, ids[0], &controls[0]);
    finish_thread(cap, ids[1], &controls[1]);
    check(call(0x2800b, cap, (u64)ids[0], 0, 0, 0, 0).value < 0, 220);
    controls[0] = (struct control){cap, 0, 0, 0, 0, 9};
    long reused = start_thread(cap, regions[0], &controls[0]);
    check(reused > 0 && reused != ids[0] && reused != ids[1], 220);
    check(call(0x2800b, cap, (u64)ids[0], 0, 0, 0, 0).value == -9, 220);
    controls[0].flag = 1;
    finish_thread(cap, reused, &controls[0]);
    for (unsigned i = 0; i < 2; ++i)
        check(call(0x22003, memory, regions[i], 3 * 4096, 0, 0, 0).value == 0,
              220);
    emit(141);
    call(0x1003c, 0, 0, 0, 0, 0, 0);
    fail(220);
}
#elif defined(SUPERVISOR)
#include "helper.h"

static void wait_frozen(u64 handle, long token)
{
    long value;
    do {
        value = call(0x23004, handle, 0, 0, 0, 0, 0).value;
        check(value == 0 || value == token, 240);
        if (!value)
            call(0x1fffe, 0, 0, 0, 0, 0, 0);
    } while (!value);
}
static void collect(u64 handle)
{
    struct reply state;
    do {
        state = call(0x20001, handle, 0, 0, 0, 0, 0);
        if (!state.value)
            call(0x1fffe, 0, 0, 0, 0, 0, 0);
    } while (!state.value);
    check(state.value == 143 && state.kind == 2, 243);
    check(call(0x20002, handle, 0, 0, 0, 0, 0).value == 0, 244);
    check(call(0x20001, handle, 0, 0, 0, 0, 0).value == -9, 245);
}
static void close_pair(long reader, long reply);
static long copy_child(u64 parent, long token)
{
    long reader = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    long reply = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    check(reader > 0 && reply > 0, 241);
    long result = call(0x23006, 0xa001, parent, 0, (u64)token, (u64)reader,
                       (u64)reply + 1)
                      .value;
    close_pair(reader, reply);
    return result;
}
static void thaw(u64 handle, long token)
{
    check(call(0x23005, handle, (u64)token, 0, 0, 0, 0).value == 0, 247);
}
static void close_pair(long reader, long reply)
{
    check(call(0x24003, (u64)reader + 1, 0, 0, 0, 0, 0).value == 0, 220);
    check(call(0x24003, (u64)reply, 0, 0, 0, 0, 0).value == 0, 220);
}
static void runtime_helpers(u8 *args)
{
    const u8 invalid[64] = {0};
    long grant = call(0x2300c, 0xa001, sizeof(invalid), 0, 0, 0, 0).value;
    check(grant > 0, 220);
    check(call(0x2300d, 0xa001, (u64)grant, (u64)invalid, 32, 1, 0).value ==
              -22,
          220);
    check(call(0x2300d, 0xa001, (u64)grant, (u64)invalid, sizeof(invalid), 0, 0)
                  .value == 0,
          220);
    check(call(0x2300e, 0xa001, (u64)grant, 0, 0, 0, 0).value == -8, 220);
    check(call(0x2300f, 0xa001, (u64)grant, 0, 0, 0, 0).value == 0, 220);
    check(call(0x2300e, 0xa001, (u64)grant, 0, 0, 0, 0).value == -9, 220);
    grant = call(0x2300c, 0xa001, sizeof(helper_bytes), 0, 0, 0, 0).value;
    check(grant > 0, 220);
    const u64 half = sizeof(helper_bytes) / 2;
    check(call(0x2300d, 0xa001, (u64)grant, (u64)helper_bytes, half, 0, 0)
                  .value == 0,
          220);
    check(call(0x2300d, 0xa001, (u64)grant, (u64)helper_bytes + half,
               sizeof(helper_bytes) - half, half, 0)
                  .value == 0,
          220);
    check(call(0x2300e, 0xa001, (u64)grant, 0, 0, 0, 0).value == 0, 220);
    emit(207);
    long handles[6];
    const u64 expected[6] = {0xb0000303, 0xb0000204, 0xb0000105,
                             0xb0000106, 0xb0000108, 0xb0000109};
    args[128] = 'h';
    for (unsigned i = 0; i < 6; ++i) {
        long reader = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
        long reply = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
        check(reader > 0 && reply > 0, 220);
        handles[i] = call(0x23002, 0xa001, (u64)grant, 0, (u64)args,
                          (u64)reader, (u64)reply + 1)
                         .value;
        check((u64)handles[i] == expected[i], 220);
        close_pair(reader, reply);
    }
    for (unsigned i = 0; i < 6; ++i)
        wait_frozen((u64)handles[i], 1);
    emit(208);
    args[128] = 't';
    check(call(0x23007, 0xa001, (u64)handles[0], (u64)grant, 1, (u64)args, 0)
                  .value == 0,
          220);
    check(call(0x2300f, 0xa001, (u64)grant, 0, 0, 0, 0).value == 0, 220);
    check(call(0x2300e, 0xa001, (u64)grant, 0, 0, 0, 0).value == -9, 220);
    emit(209);
    check(call(0x23009, 0xa001, (u64)handles[0], 1, 0, 0, 0).value == 0, 220);
    for (unsigned i = 1; i < 6; ++i)
        thaw((u64)handles[i], 1);
    for (unsigned i = 0; i < 6; ++i) {
        struct reply state;
        do {
            state = call(0x20001, (u64)handles[i], 0, 0, 0, 0, 0);
            if (!state.value)
                call(0x1fffe, 0, 0, 0, 0, 0, 0);
        } while (!state.value);
        check(state.value == 1 && state.kind == 1, 220);
        check(call(0x20002, (u64)handles[i], 0, 0, 0, 0, 0).value == 0, 220);
        check(call(0x20001, (u64)handles[i], 0, 0, 0, 0, 0).value == -9, 220);
    }
    emit(210);
}
void run(u64 *entry)
{
    (void)entry;
    u8 args[512] = {0};
    args[0] = 1;
    args[4] = 2;
    args[6] = 1;
    args[128] = 'p';
    long reader = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    long reply = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    check(reader > 0 && reply > 0, 241);
    long parent =
        call(0x23002, 0xa001, 0xc001, 1, (u64)args, (u64)reader, (u64)reply + 1)
            .value;
    check(parent == 0xb0000102, 242);
    close_pair(reader, reply);
    wait_frozen((u64)parent, 1);
    long first = copy_child((u64)parent, 1);
    check(first == 0xb0000103, 242);
    wait_frozen((u64)parent, 2);
    wait_frozen((u64)first, 1);
    long second = copy_child((u64)parent, 2);
    check(second == 0xb0000104, 242);
    wait_frozen((u64)parent, 3);
    wait_frozen((u64)second, 1);
    emit(202);
    thaw((u64)first, 1);
    collect((u64)first);
    long third = copy_child((u64)parent, 3);
    check(third == 0xb0000203, 242);
    check(call(0x20001, (u64)first, 0, 0, 0, 0, 0).value == -9, 245);
    wait_frozen((u64)parent, 4);
    wait_frozen((u64)third, 1);
    emit(203);
    thaw((u64)parent, 4);
    thaw((u64)second, 1);
    thaw((u64)third, 1);
    collect((u64)parent);
    collect((u64)second);
    collect((u64)third);
    emit(201);
    runtime_helpers(args);
    call(0x20006, 100, 0, 0, 0, 0, 0);
    fail(246);
}
#else
static long mem(u64 op, u64 cap, u64 a, u64 b)
{
    return call(op, cap, a, b, 0, 0, 0).value;
}
static void child_run(u64 cap, volatile u8 *map, u8 before_a, u8 before_b,
                      u8 after_a, u8 after_b, u8 written, u8 verified)
{
    check(cap && cap != 0x40000102, 238);
    check(map[0] == before_a && map[4096] == before_b, 239);
    map[0] = after_a;
    map[4096] = after_b;
    emit(written);
    check(call(0x23003, 0, 0, 0, 0, 0, 0).value == -11, 249);
    check(map[0] == after_a && map[4096] == after_b, 250);
    check(*(volatile u8 *)0x07ffffff == 0x5a &&
              *(volatile u8 *)0x07810000 == 0x6b,
          251);
    check(call(0x22002, cap, (u64)map + 8192, 4096, 0, 0, 0).value == 0, 252);
    emit(verified);
    (void)map[8192];
    fail(236);
}
void run(u64 *entry)
{
    u64 *aux = entry + 1 + entry[0] + 1;
    while (*aux)
        ++aux;
    ++aux;
    u64 cap = 0;
    for (; aux[0]; aux += 2)
        if (aux[0] == 0xa000)
            cap = aux[1];
    check(cap != 0, 221);
    volatile u8 *top = (volatile u8 *)0x07ffffff;
    volatile u8 *low = (volatile u8 *)0x07810000;
    check(*top == 0 && *low == 0, 222);
    *top = 0x5a;
    *low = 0x6b;
    check(*top == 0x5a && *low == 0x6b, 223);
    emit(101);
    long free = mem(0x22000, cap, 0, 0);
    check(free > 2048, 224);
    if (free > 43520) {
        const u64 size = 161UL * 1024 * 1024;
        long large = mem(0x22001, cap, size, 3);
        check(large == 0x10000000, 253);
        volatile u8 *last = (volatile u8 *)((u64)large + size - 4096);
        check(*last == 0, 254);
        *last = 0x77;
        check(*last == 0x77 && mem(0x22000, cap, 0, 0) == free - 41216, 255);
        check(mem(0x22003, cap, (u64)large, size) == 0, 253);
        check(mem(0x22000, cap, 0, 0) == free, 254);
        emit(108);
    }
    long address = mem(0x22001, cap, 2048UL * 4096, 3);
    check(address == 0x10000000, 225);
    volatile u8 *map = (volatile u8 *)(u64)address;
    long remain = mem(0x22000, cap, 0, 0);
    check(remain == free - 2048, 228);
    check(map[0] == 0 && map[2047 * 4096] == 0, 226);
    map[0] = 0x55;
    map[2047 * 4096] = 0x66;
    check(map[0] == 0x55 && map[2047 * 4096] == 0x66, 227);
    check(mem(0x22000, cap, 0, 0) == remain, 228);
    emit(102);
    check(mem(0x22001, cap, ((u64)remain + 1) * 4096, 3) == -12, 229);
    check(mem(0x22000, cap, 0, 0) == remain, 230);
    emit(103);
    check(mem(0x22003, cap, (u64)address, 2048UL * 4096) == 0, 231);
    check(mem(0x22000, cap, 0, 0) == free, 232);
    long again = mem(0x22001, cap, 2048UL * 4096, 3);
    check(again == 0x10000000, 233);
    map = (volatile u8 *)(u64)again;
    check(map[0] == 0, 234);
    map[0] = 0x55;
    check(*top == 0x5a && *low == 0x6b, 235);
    emit(104);
    /* Each Owner copy resumes this exact parked frame in both processes. */
    struct reply fork = call(0x23003, 0, 0, 0, 0, 0, 0);
    if (!fork.value)
        child_run(fork.cap, map, 0x55, 0, 0xa2, 0xb2, 115, 116);
    check(fork.value == 10 && map[0] == 0x55 && map[4096] == 0, 237);
    map[0] = 0xa1;
    map[4096] = 0xb1;
    emit(105);
    fork = call(0x23003, 0, 0, 0, 0, 0, 0);
    if (!fork.value)
        child_run(fork.cap, map, 0xa1, 0xb1, 0xa3, 0xb3, 125, 126);
    check(fork.value == 11 && map[0] == 0xa1 && map[4096] == 0xb1, 237);
    map[0] = 0xa4;
    map[4096] = 0xb4;
    emit(107);
    fork = call(0x23003, 0, 0, 0, 0, 0, 0);
    if (!fork.value)
        child_run(fork.cap, map, 0xa4, 0xb4, 0xa5, 0xb5, 135, 136);
    check(fork.value == 17 && map[0] == 0xa4 && map[4096] == 0xb4, 237);
    map[0] = 0xa6;
    map[4096] = 0xb6;
    emit(109);
    check(call(0x23003, 0, 0, 0, 0, 0, 0).value == -11, 249);
    check(map[0] == 0xa6 && map[4096] == 0xb6 && *top == 0x5a && *low == 0x6b,
          250);
    emit(110);
    (void)*(volatile u8 *)0x0780ffff;
    fail(236);
}
#endif
