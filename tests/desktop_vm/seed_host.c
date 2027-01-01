/* SPDX-License-Identifier: BSD-2-Clause */
/* Deterministic native-trap transcript for the seed supervisor. */
#include <assert.h>
#include <setjmp.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long u64;
typedef unsigned char u8;
struct reply {
    long value;
    u64 kind, cap, image;
};
static jmp_buf end;
static unsigned mode, outcome, factory, phase, markers, mutations, closes;
static u8 queue[8192], incoming[64];
static unsigned queued, consumed, assembled;
static u64 command[8];
#ifndef DESKTOP_INSTALLED
static u64 written, body_offset, length;
#endif
static unsigned body;
static void emit(u8 stage)
{
#ifdef DESKTOP_PACKAGE_COLD
    assert(stage == 219 + markers++);
#else
    assert(stage == 216 + markers++);
#endif
}
static void fail(u8 stage)
{
    outcome = stage;
    longjmp(end, 1);
}
static void check(int ok, u8 stage)
{
    if (!ok)
        fail(stage);
}
static void push(const void *bytes, unsigned count)
{
    assert(queued + count <= sizeof(queue));
    memcpy(queue + queued, bytes, count);
    queued += count;
}
static void answer(u64 handle, u64 kind, u64 size, u64 txg, u64 state)
{
    u64 value[8] = {0x3730435052534641UL, 0, 100, handle, kind, size, state};
    if (txg)
        value[4] = txg;
    assert(queued == consumed);
    queued = consumed = 0;
    push(value, 64);
}
#ifdef DESKTOP_INSTALLED
static unsigned file_step;
#endif
static void frame(void)
{
#ifdef DESKTOP_INSTALLED
    if (body) {
#ifdef DESKTOP_STOCK_SEED
        const u8 names[][64] = {"fvwm3", "FvwmDesktop", "Xvfb", "fvwm-desktop-worker"};
        const u64 sizes[] = {MANAGER_BYTES, PANEL_BYTES, XSERVER_BYTES, WORKER_BYTES};
#else
        const u8 names[][64] = {"fvwm3", "FvwmMFL", "Xvfb",
#ifdef DISPLAY_BYTES
                                "FvwmCommand",
#else
                                "go-command-client",
#endif
                                "aether-display", "aether-terminal"};
        const u64 sizes[] = {MANAGER_BYTES, MODULE_BYTES,
#ifdef XSERVER_BYTES
                             XSERVER_BYTES, GOCLIENT_BYTES,
#ifdef DISPLAY_BYTES
                             DISPLAY_BYTES, TERMINAL_BYTES,
#endif
#endif
        };
#endif
        unsigned index = file_step / 2;
        assert(!(file_step % 2) && index < sizeof(sizes) / sizeof(sizes[0]));
        assert(!memcmp(incoming, names[index], 64));
        answer(mode == 1 ? 1 : 2 + index, 2,
               sizes[index] + (mode == 2 && index), 0, 0);
        ++file_step;
        body = 0;
        return;
    }
#else
    if (body == 1) {
        assert(!memcmp(incoming, "thread", 6));
        for (unsigned i = 6; i < 64; ++i)
            assert(!incoming[i]);
        if (command[1] == 7) {
            assert(phase == 0);
            phase = 1;
            ++mutations;
            answer(0, 0, 0, 1, 2);
        } else {
            assert(phase == 1 && command[1] == 1 && command[4] == 6);
            phase = 2;
            answer(2, 2, 0, 0, 0);
        }
        body = 0;
        return;
    }
    if (body == 2) {
        extern const unsigned char expected_program[];
        for (unsigned i = 0; i < 64; ++i) {
            unsigned char wanted =
                body_offset + i < length
                    ? expected_program[written + body_offset + i]
                    : 0;
            assert(incoming[i] == wanted);
        }
        body_offset += 64;
        if (body_offset >= length) {
            written += length;
            ++mutations;
            answer(0, 0, length, mode == 1 ? 0 : mutations, 2);
            body = 0;
        }
        return;
    }
#endif
    memcpy(command, incoming, 64);
    assert(command[0] == 0x3730435052534641UL && command[2] == 100);
    switch (command[1]) {
#ifdef DESKTOP_INSTALLED
    case 1:
        assert(command[3] == 1 && command[4] == 2);
#ifdef DESKTOP_STOCK_SEED
        assert(command[5] == ((unsigned[]){5, 11, 4, 19})[file_step / 2]);
#elif defined(DISPLAY_BYTES)
        assert(command[5] == ((unsigned[]){5, 7, 4, 11, 14, 15})[file_step / 2]);
#else
        assert(command[5] == ((unsigned[]){5, 7, 4, 17})[file_step / 2]);
#endif
        body = 1;
        break;
    case 3:
        assert(file_step % 2 && command[3] == 2 + file_step / 2);
        ++file_step;
#else
    case 7:
    case 1:
        assert(command[3] == 1 && command[5] == 6);
        body = 1;
        break;
    case 5:
        assert(phase == 2 && command[3] == 2 && command[4] == written);
        length = command[5];
        assert(length && length <= 4096);
        body_offset = 0;
        body = 2;
        break;
    case 6:
        assert(written == 5003);
        phase = 3;
        answer(2, 2, written, 0, 0);
        break;
    case 2: {
        extern const unsigned char expected_program[];
        assert(phase == 3 && command[3] == 2 && command[5] <= 4096);
        answer(0, 0, command[5], 0, 0);
        for (u64 n = 0; n < command[5]; n += 64) {
            unsigned char block[64] = {0};
            unsigned count = command[5] - n < 64 ? command[5] - n : 64;
            memcpy(block, expected_program + command[4] + n, count);
            if (mode == 2 && !n)
                block[0] ^= 1;
            push(block, 64);
        }
        break;
    }
    case 3:
        assert(phase == 3 && command[3] == 2);
        phase = 4;
#endif
        answer(mode == 3 ? 1 : 0, 0, 0, 0, 0);
        break;
    case 4:
#ifdef DESKTOP_INSTALLED
#ifdef DISPLAY_BYTES
        assert(file_step == 12);
#elif defined(XSERVER_BYTES)
        assert(file_step == 8);
#else
        assert(file_step == 4);
#endif
#else
        assert(phase == 4);
#endif
        phase = 5;
        answer(0, 0, 0, 0, 0);
        break;
    default:
        assert(0);
    }
}
static struct reply call(u64 op, u64 a, u64 b, u64 c, u64 d, u64 e, u64 f)
{
    (void)d;
    (void)e;
    (void)f;
    struct reply result = {0};
    switch (op) {
    case 0x24000:
        assert(a == 0xd002 && factory < 2);
        result.value = ++factory * 100;
        result.image = result.value + 1;
        break;
    case 0x20008:
        assert(a == 0xa001 && c == 100 && d == 201);
        result.value = 0xb0000101;
        break;
    case 0x27005: {
        const u64 *region = (void *)c;
        assert(a == 0xf101 && b == 0xb0000101 && region[0] == 8 &&
               region[1] == 2097152 && region[2] == 7);
        answer(1, 1, 0, 0, 0);
        break;
    }
    case 0x20001:
        result.image = 1;
        if (phase == 5) {
            result.value = mode == 4 ? 2 : 1;
            result.kind = 1;
        }
        break;
    case 0x24002:
        assert(a == 101);
        if (phase == 5) {
            result.value = -32;
            break;
        }
        result.value = c > 13 ? 13 : c; /* exercise partial transfers */
        for (long i = 0; i < result.value; ++i) {
            incoming[assembled++] = ((u8 *)b)[i];
            if (assembled == 64) {
                assembled = 0;
                frame();
            }
        }
        break;
    case 0x24001:
        assert(a == 200);
        if (consumed == queued && phase == 5) {
            result.value = mode == 5 ? 1 : 0;
            break;
        }
        assert(consumed < queued);
        result.value = c > 11 ? 11 : c;
        assert(consumed + result.value <= queued);
        memcpy((void *)b, queue + consumed, result.value);
        consumed += result.value;
        break;
    case 0x24003:
        ++closes;
        break;
    case 0x20002:
        assert(phase == 5 && closes == 2);
        phase = 6;
        break;
    case 0x26002:
        assert(phase == 6);
        phase = 7;
        break;
    case 0x2a002:
        assert(phase == 7 && markers == 3);
#ifdef DESKTOP_INSTALLED
        assert(mutations == 0);
#else
        assert(mutations == 3);
#endif
        longjmp(end, 1);
    default:
        assert(0);
    }
    return result;
}
#define SEED_HOST_TEST
#include "seed.c"
/* Duplicate array binding only in this harness for byte assertions above. */
const unsigned char expected_program[5003] = {
#include "seed-bytes.h"
};
int main(int argc, char **argv)
{
    assert(argc == 2);
    mode = (unsigned)atoi(argv[1]);
    if (!setjmp(end))
        run(0);
    if (!mode)
        assert(outcome == 0 && phase == 7);
    else
        assert(outcome && phase < 6);
    return 0;
}
