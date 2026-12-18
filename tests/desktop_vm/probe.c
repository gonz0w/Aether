/* SPDX-License-Identifier: BSD-2-Clause */
/* Freestanding callers for the existing int 0x81 native experiment ABI. */
typedef unsigned long u64;
typedef unsigned char u8;
struct reply {
    long value;
    u64 kind;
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
    return (struct reply){(long)op, r8};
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
    long child =
        call(0x23002, 0xa001, 0xc001, 1, (u64)args, (u64)reader, (u64)reply + 1)
            .value;
    check(child == 0xb0000102, 242);
    struct reply state;
    do {
        state = call(0x20001, (u64)child, 0, 0, 0, 0, 0);
        if (state.value == 0)
            call(0x1fffe, 0, 0, 0, 0, 0, 0);
    } while (state.value == 0);
    check(state.value == 143 && state.kind == 2, 243);
    check(call(0x20002, (u64)child, 0, 0, 0, 0, 0).value == 0, 244);
    check(call(0x20001, (u64)child, 0, 0, 0, 0, 0).value == -9, 245);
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
    /* Walk argc/argv, envp and the actual loader-produced auxv. */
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
    check(address >= 0x10000000, 225);
    volatile u8 *map = (volatile u8 *)(u64)address;
    for (u64 i = 0; i < 2048; ++i) {
        check(map[i * 4096] == 0, 226);
        map[i * 4096] = (u8)(i | 1);
    }
    for (u64 i = 0; i < 2048; ++i)
        check(map[i * 4096] == (u8)(i | 1), 227);
    emit(102);
    long remain = mem(0x22000, cap, 0, 0);
    check(remain == free - 2048, 228);
    check(mem(0x22001, cap, ((u64)remain + 1) * 4096, 3) == -12, 229);
    check(mem(0x22000, cap, 0, 0) == remain, 230);
    emit(103);
    check(mem(0x22003, cap, (u64)address, 2048UL * 4096) == 0, 231);
    check(mem(0x22000, cap, 0, 0) == free, 232);
    long again = mem(0x22001, cap, 2048UL * 4096, 3);
    check(again >= 0x10000000, 233);
    map = (volatile u8 *)(u64)again;
    for (u64 i = 0; i < 2048; ++i)
        check(map[i * 4096] == 0, 234);
    check(*top == 0x5a && *low == 0x6b, 235);
    emit(104);
    /* Leave the second allocation live for terminal reclamation. */
    (void)*(volatile u8 *)0x0780ffff;
    fail(236);
}
#endif
