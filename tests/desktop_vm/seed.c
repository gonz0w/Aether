/* SPDX-License-Identifier: BSD-2-Clause */
/* Seed a small ELF or check the files provisioned by the desktop writer.
 * Every mutation is issued once. Any uncertain completion terminates this
 * supervisor, preserving the disposable pool for diagnosis. */
#include "program.h"
#ifndef SEED_HOST_TEST
#include "vm_abi.h"
#endif

#ifdef DESKTOP_STOCK_SEED
#if !defined(DESKTOP_INSTALLED) || !defined(MANAGER_BYTES) || !defined(XSERVER_BYTES) || \
    !defined(PANEL_BYTES) || \
    !defined(WORKER_BYTES) || defined(MODULE_BYTES) || defined(GOCLIENT_BYTES) || \
    defined(DISPLAY_BYTES) || defined(TERMINAL_BYTES) || defined(DESKTOP_PACKAGE_COLD)
#error "stock seed requires only the four development programs"
#endif
#elif defined(PANEL_BYTES) || defined(WORKER_BYTES)
#error "stock sizes require the stock seed"
#endif

#ifdef DESKTOP_PACKAGE_COLD
#if !defined(DESKTOP_INSTALLED) || !defined(XSERVER_BYTES) || !defined(GOCLIENT_BYTES)
#error "cold package verification requires the installed four-program selection"
#endif
#define FIRST_MARKER 219
#else
#define FIRST_MARKER 216
#endif

#define MAGIC 0x3730435052534641UL
#define STEPS 1000000UL
#ifndef DESKTOP_INSTALLED
_Static_assert(sizeof(program) > 0 && sizeof(program) <= 40960,
               "seed executable exceeds supervisor code budget");
#endif

static void transfer(u64 endpoint, void *bytes, unsigned count, int writing)
{
    unsigned offset = 0;
    for (u64 step = 0; step < STEPS && offset < count; ++step) {
        long result = call(writing ? 0x24002 : 0x24001, endpoint,
                           (u64)bytes + offset, count - offset, 0, 0, 0)
                          .value;
        if (result == -11) {
            check(!call(0x24004, endpoint, 0, 0, 0, 0, 0).value, 231);
            continue;
        }
        check(result > 0 && (u64)result <= count - offset, 232);
        offset += (unsigned)result;
    }
    check(offset == count, 233);
}
static void response(u64 reader, u64 epoch, u64 *reply)
{
    transfer(reader, reply, 64, 0);
    check(reply[0] == MAGIC && !reply[1] && reply[2] == epoch && !reply[7],
          234);
}
static void empty_reply(u64 *reply)
{
    check(!reply[3] && !reply[4] && !reply[5] && !reply[6], 235);
}
#ifndef DESKTOP_INSTALLED
static void commit_reply(u64 *reply, u64 bytes, u64 *previous)
{
    check(!reply[3] && reply[4] && reply[4] >= *previous && reply[5] == bytes &&
              reply[6] == 2,
          236);
    *previous = reply[4];
}
static void send_name(u64 writer, u64 epoch, u64 opcode, u64 rights)
{
    u64 request[8] = {MAGIC, opcode, epoch, 1, rights, 6};
    u8 name[64] = {'t', 'h', 'r', 'e', 'a', 'd'};
    transfer(writer, request, sizeof(request), 1);
    transfer(writer, name, sizeof(name), 1);
}
#else
static void check_installed(u64 writer, u64 reader, u64 epoch)
{
#if defined(DISPLAY_BYTES) != defined(TERMINAL_BYTES)
#error "visible session needs the display and terminal together"
#endif
#ifdef DESKTOP_STOCK_SEED
    u8 names[][64] = {"fvwm3", "FvwmDesktop", "Xvfb", "fvwm-desktop-worker"};
    const u64 sizes[] = {MANAGER_BYTES, PANEL_BYTES, XSERVER_BYTES, WORKER_BYTES};
#else
    u8 names[][64] = {"fvwm3", "FvwmMFL",
#ifdef XSERVER_BYTES
                      "Xvfb",
#ifdef DISPLAY_BYTES
                      "FvwmCommand",
#else
                      "go-command-client",
#endif
#ifdef DISPLAY_BYTES
                      "aether-display", "aether-terminal",
#endif
#endif
    };
    const u64 sizes[] = {MANAGER_BYTES, MODULE_BYTES,
#ifdef XSERVER_BYTES
                         XSERVER_BYTES, GOCLIENT_BYTES,
#ifdef DISPLAY_BYTES
                         DISPLAY_BYTES, TERMINAL_BYTES,
#endif
#endif
    };
#endif
    for (unsigned i = 0; i < sizeof(sizes) / sizeof(sizes[0]); ++i) {
        unsigned length = 0;
        while (names[i][length]) ++length;
        u64 frame[8], lookup[8] = {MAGIC, 1, epoch, 1, 2, length};
        transfer(writer, lookup, sizeof(lookup), 1);
        transfer(writer, names[i], sizeof(names[i]), 1);
        response(reader, epoch, frame);
        check(frame[3] == 2 + i && frame[4] == 2 && frame[5] == sizes[i] &&
                  !frame[6], 245);
        u64 close[8] = {MAGIC, 3, epoch, frame[3]};
        transfer(writer, close, sizeof(close), 1);
        response(reader, epoch, frame);
        empty_reply(frame);
    }
}
#endif
static void close_endpoint(u64 endpoint)
{
    check(!call(0x24003, endpoint, 0, 0, 0, 0, 0).value, 237);
}
static u64 pair(void)
{
    struct reply result = call(0x24000, 0xd002, 0, 0, 0, 0, 0);
    check(result.value > 0 && result.image == (u64)result.value + 1, 238);
    return (u64)result.value;
}
void run(u64 *entry)
{
    (void)entry;
    u64 request = pair(), reply = pair();
    long engine = call(0x20008, 0xa001, 0, request, reply + 1, 0, 0).value;
    check(engine == 0xb0000101, 239);
    u64 region[3] = {8, 2097152, 7};
    check(
        !call(0x27005, 0xf101, engine, (u64)region, sizeof(region), 0, 0).value,
        240);
    int ready = 0;
    for (u64 step = 0; step < STEPS && !ready; ++step) {
        struct reply state = call(0x20001, engine, 0, 0, 0, 0, 0);
        check(!state.value && state.image <= 1, 241);
        ready = state.image == 1;
        if (!ready)
            check(!call(0x1fffe, 0, 0, 0, 0, 0, 0).value, 242);
    }
    check(ready, 243);
    u64 frame[8];
    transfer(reply, frame, sizeof(frame), 0);
    /* Service epoch is the authenticated inherited reader endpoint. */
    u64 epoch = frame[2];
    check(frame[0] == MAGIC && !frame[1] && epoch == request && frame[3] == 1 &&
              frame[4] == 1 && !frame[6] && !frame[7],
          244);
    emit(FIRST_MARKER);
#ifdef DESKTOP_INSTALLED
    check_installed(request + 1, reply, epoch);
    emit(FIRST_MARKER + 1);
#else
    u64 last_txg = 0;
    send_name(request + 1, epoch, 7, 0); /* exclusive CREATE */
    response(reply, epoch, frame);
    commit_reply(frame, 0, &last_txg);
    send_name(request + 1, epoch, 1, 6); /* READ2 | WRITE4 */
    response(reply, epoch, frame);
    check(frame[3] == 2 && frame[4] == 2 && !frame[5] && !frame[6], 245);
    for (u64 offset = 0; offset < sizeof(program); offset += 4096) {
        u64 length = sizeof(program) - offset;
        if (length > 4096)
            length = 4096;
        u64 header[8] = {MAGIC, 5, epoch, 2, offset, length};
        transfer(request + 1, header, sizeof(header), 1);
        for (u64 sent = 0; sent < length; sent += 64) {
            u8 body[64] = {0};
            for (unsigned i = 0; i < 64 && sent + i < length; ++i)
                body[i] = program[offset + sent + i];
            transfer(request + 1, body, sizeof(body), 1);
        }
        response(reply, epoch, frame);
        commit_reply(frame, length, &last_txg);
    }
    u64 stat[8] = {MAGIC, 6, epoch, 2};
    transfer(request + 1, stat, sizeof(stat), 1);
    response(reply, epoch, frame);
    check(frame[3] == 2 && frame[4] == 2 && frame[5] == sizeof(program) &&
              !frame[6],
          246);
    for (u64 offset = 0; offset < sizeof(program); offset += 4096) {
        u64 length = sizeof(program) - offset;
        if (length > 4096)
            length = 4096;
        u64 header[8] = {MAGIC, 2, epoch, 2, offset, length};
        transfer(request + 1, header, sizeof(header), 1);
        response(reply, epoch, frame);
        check(!frame[3] && !frame[4] && frame[5] == length && !frame[6], 247);
        for (u64 received = 0; received < length; received += 64) {
            u8 body[64];
            transfer(reply, body, sizeof(body), 0);
            for (unsigned i = 0; i < 64; ++i)
                check(body[i] == (received + i < length
                                      ? program[offset + received + i]
                                      : 0),
                      248);
        }
    }
    emit(FIRST_MARKER + 1);
    u64 close[8] = {MAGIC, 3, epoch, 2};
    transfer(request + 1, close, sizeof(close), 1);
    response(reply, epoch, frame);
    empty_reply(frame);
#endif
    u64 disconnect[8] = {MAGIC, 4, epoch};
    transfer(request + 1, disconnect, sizeof(disconnect), 1);
    response(reply, epoch, frame);
    empty_reply(frame);
    int exited = 0;
    for (u64 step = 0; step < STEPS && !exited; ++step) {
        struct reply state = call(0x20001, engine, 0, 0, 0, 0, 0);
        check(state.value == 0 || (state.value == 1 && state.kind == 1), 249);
        exited = state.value == 1;
        if (!exited)
            check(!call(0x1fffe, 0, 0, 0, 0, 0, 0).value, 250);
    }
    check(exited, 251);
    u8 byte = 0;
    check(!call(0x24001, reply, (u64)&byte, 1, 0, 0, 0).value, 252);
    check(call(0x24002, request + 1, (u64)&byte, 1, 0, 0, 0).value == -32, 253);
    close_endpoint(reply);
    close_endpoint(request + 1);
    check(!call(0x20002, engine, 0, 0, 0, 0, 0).value, 254);
    emit(FIRST_MARKER + 2);
    check(!call(0x26002, 0xf001, 0, 0, 0, 0, 0).value, 255);
    call(0x2a002, 0xf002, 0, 0, 0, 0, 0);
    fail(255);
}
