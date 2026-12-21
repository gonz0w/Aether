/* SPDX-License-Identifier: BSD-2-Clause */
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
static void thaw(u64 handle, long token)
{
    check(call(0x23005, handle, (u64)token, 0, 0, 0, 0).value == 0, 247);
}
static void close_pair(long reader, long reply)
{
    check(call(0x24003, (u64)reader + 1, 0, 0, 0, 0, 0).value == 0, 220);
    check(call(0x24003, (u64)reply, 0, 0, 0, 0, 0).value == 0, 220);
}
