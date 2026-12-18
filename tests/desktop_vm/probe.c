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
    reader = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    reply = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    check(reader > 0 && reply > 0, 241);
    long child =
        call(0x23006, 0xa001, (u64)parent, 2, 1, (u64)reader, (u64)reply + 1)
            .value;
    check(child == 0xb0000103, 242);
    wait_frozen((u64)parent, 2);
    wait_frozen((u64)child, 1);
    emit(202);
    check(call(0x23005, (u64)parent, 2, 0, 0, 0, 0).value == 0, 247);
    check(call(0x23005, (u64)child, 1, 0, 0, 0, 0).value == 0, 248);
    collect((u64)parent);
    collect((u64)child);
    emit(201);
    call(0x20006, 100, 0, 0, 0, 0, 0);
    fail(246);
}
#else
static long mem(u64 op, u64 cap, u64 a, u64 b)
{
    return call(op, cap, a, b, 0, 0, 0).value;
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
    /* Owner copies only after this thread has actually parked. */
    struct reply fork = call(0x23003, 0, 0, 0, 0, 0, 0);
    int child = fork.value == 0;
    check(child || fork.value == 10, 237);
    if (child) {
        cap = fork.cap;
        check(cap != 0 && cap != 0x40000102, 238);
    }
    check(map[0] == 0x55 && map[4096] == 0, 239);
    map[0] = child ? 0xa2 : 0xa1;
    map[4096] = child ? 0xb2 : 0xb1;
    emit(child ? 115 : 105);
    check(call(0x23003, 0, 0, 0, 0, 0, 0).value == -11, 249);
    check(map[0] == (child ? 0xa2 : 0xa1) && map[4096] == (child ? 0xb2 : 0xb1),
          250);
    check(*top == 0x5a && *low == 0x6b, 251);
    if (child) {
        /* Protect a reservation whose physical page was never committed. */
        check(call(0x22002, cap, (u64)map + 8192, 4096, 0, 0, 0).value == 0,
              252);
        emit(116);
        (void)map[8192];
    } else {
        emit(106);
        (void)*(volatile u8 *)0x0780ffff;
    }
    fail(236);
}
#endif
