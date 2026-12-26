/* SPDX-License-Identifier: BSD-2-Clause */
/* Freestanding callers for the existing int 0x81 native experiment ABI. */
typedef unsigned long u64;
typedef unsigned char u8;
struct reply {
    long value;
    u64 kind;
    u64 cap;
    u64 image;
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
    return (struct reply){(long)op, r8, a, c};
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
