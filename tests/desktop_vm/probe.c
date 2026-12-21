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
#ifdef SUPERVISOR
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
static long copy_child(u64 parent, long token)
{
    long reader = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    long reply = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    check(reader > 0 && reply > 0, 241);
    return call(0x23006, 0xa001, parent, 0, (u64)token, (u64)reader,
                (u64)reply + 1)
        .value;
}
static void thaw(u64 handle, long token)
{
    check(call(0x23005, handle, (u64)token, 0, 0, 0, 0).value == 0, 247);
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
