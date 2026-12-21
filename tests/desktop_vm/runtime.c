/* SPDX-License-Identifier: BSD-2-Clause */
/* Diskless AFSRPC07 service, parked exec target and their supervisor. */
#include "vm_abi.h"

#ifndef SUPERVISOR
static u64 capability(u64 *entry, u64 tag)
{
    u64 *aux = entry + entry[0] + 2;
    while (*aux)
        ++aux;
    for (++aux; *aux; aux += 2)
        if (*aux == tag && aux[1])
            return aux[1];
    fail(221);
    return 0;
}
static long available(u64 cap)
{
    return call(0x22000, cap, 0, 0, 0, 0, 0).value;
}
static void park(void)
{
    check(call(0x23003, 0, 0, 0, 0, 0, 0).value == -11, 222);
}
#endif
#if defined(HELPER)
void run(u64 *entry)
{
    u64 memory = capability(entry, 0xa000);
    volatile u64 cookie = 0x71a5;
    park();
    /* The failed replacement must resume this exact image and stack. */
    check(cookie == 0x71a5 && available(memory) == 0, 223);
    check(call(0x22001, memory, 4096, 3, 0, 0, 0).value == -12, 224);
    emit(153);
    park();
    fail(225);
}
#elif defined(SUPERVISOR)
#include "helper.h"
#include "supervisor.h"
extern long stage_file(u64 reader, u64 writer);
static void collect(u64 handle)
{
    struct reply state;
    do {
        state = call(0x20001, handle, 0, 0, 0, 0, 0);
        if (!state.value)
            call(0x1fffe, 0, 0, 0, 0, 0, 0);
    } while (!state.value);
    check(state.kind == 1 && state.value == 1, 228);
    check(call(0x20002, handle, 0, 0, 0, 0, 0).value == 0, 229);
}
static u64 channel(void)
{
    long result = call(0x24000, 0xd001, 0, 0, 0, 0, 0).value;
    check(result > 0, 230);
    return (u64)result;
}
static void revoke(u64 grant)
{
    check(call(0x2300f, 0xa001, grant, 0, 0, 0, 0).value == 0, 231);
}
void run(u64 *entry)
{
    (void)entry;
    u8 args[512] = {1, 0, 0, 0, 2, 0, 1};
    args[128] = 's';
    u64 request = channel(), response = channel();
    long server =
        call(0x23002, 0xa001, 0xc001, 1, (u64)args, request, response + 1)
            .value;
    check(server == 0xb0000102, 232);
    /* Only the tiny parking image comes from the supervisor. */
    long stub = call(0x2300c, 0xa001, sizeof(helper_bytes), 0, 0, 0, 0).value;
    check(stub > 0, 233);
    check(!call(0x2300d, 0xa001, stub, (u64)helper_bytes, sizeof(helper_bytes),
                0, 0)
               .value,
          234);
    check(!call(0x2300e, 0xa001, stub, 0, 0, 0, 0).value, 235);
    u64 in = channel(), out = channel();
    args[128] = 'p';
    long target = call(0x23002, 0xa001, stub, 0, (u64)args, in, out + 1).value;
    check(target == 0xb0000103, 236);
    revoke(stub);
    close_pair(in, out);
    wait_frozen(target, 1);
    long grant = stage_file(response, request + 1);
    check(grant > 0 && grant != stub, 238);
    wait_frozen(server, 1);
    emit(211);
    args[4] = 7;
    for (unsigned i = 0; i < 6; ++i)
        args[128 + i] = "thread"[i];
    check(call(0x23007, 0xa001, target, grant, 1, (u64)args, 0).value == -12,
          239);
    struct reply receipt = call(0x23008, 0xa001, target, 0, 0, 0, 0);
    check(!receipt.value && !receipt.kind && !receipt.image, 240);
    wait_frozen(target, 1);
    emit(212);
    thaw(target, 1);
    wait_frozen(target, 2);
    thaw(server, 1);
    collect(server);
    emit(213);
    check(!call(0x23007, 0xa001, target, grant, 2, (u64)args, 0).value, 241);
    receipt = call(0x23008, 0xa001, target, 0, 0, 0, 0);
    check(receipt.value == 2 && receipt.kind == 1 &&
              receipt.image == (u64)grant,
          242);
    revoke(grant);
    emit(214);
    check(!call(0x23009, 0xa001, target, 2, 0, 0, 0).value, 243);
    collect(target);
    emit(215);
    call(0x20006, 101, 0, 0, 0, 0, 0);
    fail(244);
}
#else
#include "archive.h"
#include "archive_file.h"

static void transfer(u64 endpoint, u64 *frame, int write)
{
    unsigned done = 0;
    while (done < 64) {
        long amount = call(write ? 0x24002 : 0x24001, endpoint,
                           (u64)frame + done, 64 - done, 0, 0, 0)
                          .value;
        if (amount == -11) {
            check(!call(0x24004, endpoint, 0, 0, 0, 0, 0).value, 245);
            continue;
        }
        check(amount > 0 && amount <= 64 - done, 246);
        done += (unsigned)amount;
    }
}
/* A single retained file in an immutable mount. No write or alias RPC. */
static void serve(u64 reader, u64 writer)
{
    const u64 magic = 0x3730435052534641UL; /* AFSRPC07 */
    u64 greeting[8] = {magic, 0, 1, 1, 1};
    transfer(writer, greeting, 1);
    struct file file = {0};
    u64 offset = 0;
    int closed = 0;
    for (unsigned rpc = 0; rpc < 1290; ++rpc) {
        u64 req[8], reply[8] = {magic, 0, 1};
        transfer(reader, req, 0);
        check(req[0] == magic && req[2] == 1 && !req[6] && !req[7], 247);
        if (req[1] == 1) {
            u64 name[8];
            check(!file.data && req[3] == 1 && req[4] == 2 && req[5] <= 64,
                  248);
            transfer(reader, name, 0);
            check(lookup(archive, sizeof(archive), (const u8 *)name, req[5],
                         &file),
                  249);
        } else if (req[1] == 4) {
            check(closed && !req[3] && !req[4] && !req[5], 250);
            transfer(writer, reply, 1);
            check(!call(0x24003, reader, 0, 0, 0, 0, 0).value, 251);
            check(!call(0x24003, writer, 0, 0, 0, 0, 0).value, 251);
            return;
        } else {
            check(file.data && !closed && req[3] == 2, 252);
        }
        if (req[1] == 1 || req[1] == 6) {
            reply[3] = 2;
            reply[4] = 2;
            reply[5] = file.size;
        } else if (req[1] == 2) {
            check(req[4] == offset && req[5] && req[5] <= 4096, 253);
            reply[5] = file.size - offset;
            if (reply[5] > req[5])
                reply[5] = req[5];
        } else {
            check(req[1] == 3 && offset == file.size, 254);
            closed = 1;
        }
        transfer(writer, reply, 1);
        for (u64 sent = 0; req[1] == 2 && sent < reply[5]; sent += 64) {
            u64 frame[8] = {0};
            for (unsigned i = 0; i < 64 && sent + i < reply[5]; ++i)
                ((u8 *)frame)[i] = file.data[offset++];
            transfer(writer, frame, 1);
        }
    }
    fail(255);
}
void run(u64 *entry)
{
    u64 cap = capability(entry, 0xa000);
    serve(capability(entry, 0xa001), capability(entry, 0xa002));
    emit(150);
    long free = available(cap);
    check(free > 0, 221);
    u64 size = (u64)free * 4096;
    long base = call(0x22001, cap, size, 3, 0, 0, 0).value;
    check(base == 0x10000000 && available(cap) == 0, 222);
    volatile u8 *map = (volatile u8 *)base;
    for (long i = 0; i < free; ++i) {
        check(!map[i * 4096], 223);
        map[i * 4096] = (u8)(i % 251 + 1);
    }
    emit(152);
    park();
    for (long i = 0; i < free; ++i)
        check(map[i * 4096] == (u8)(i % 251 + 1), 224);
    check(!call(0x22003, cap, (u64)base, size, 0, 0, 0).value, 225);
    check(available(cap) == free, 226);
    emit(154);
    call(0x1003c, 0, 0, 0, 0, 0, 0);
    fail(227);
}
#endif
