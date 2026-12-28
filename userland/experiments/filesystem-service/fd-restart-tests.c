/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-fork-stage.h"
#include <assert.h>
#include <limits.h>
#include <setjmp.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

void aether_restart_progress(unsigned);
int aether_restart_reserve(void);
int aether_restart_write(const void *, size_t);
int aether_restart_read(void *, size_t);
int aether_restart_ready(void);
_Noreturn void aether_restart_replace(void);

static struct aefd_fork fork_state;
static unsigned char data[4096], sent[32], received[4098];
static unsigned enters, leaves, controls, finishes, freezes, waits, exits;
static unsigned write_at, read_at, data_size, read_chunk, live, finish_live;
static unsigned write_calls, write_chunk;
static int enter_error, control_error, status_override, corrupt_byte;
static int finish_error, wait_error, freeze_replaced, freeze_result, write_fault, exit_status;
static unsigned corrupt_call, extra_eof;
static size_t sent_count;
static char events[AEFD_IO_BUDGET * 2 + 32];
static size_t event_count;
static jmp_buf stopped;

static void event(char c)
{
    assert(event_count + 1 < sizeof events);
    events[event_count++] = c;
    events[event_count] = 0;
}
static uint32_t word(const unsigned char *raw, unsigned at)
{
    uint32_t value;
    memcpy(&value, raw + at, sizeof value);
    return value;
}
static int64_t native_call(void *context, uint64_t op, uint64_t a,
                           uint64_t b, uint64_t c, uint64_t d)
{
    if (op == 0x1fffe) {
        assert(context == &fork_state && a == 0x4656 && !c && !d);
        assert(fork_state.boot.context.native.active && (b == 1 || b == 20));
        event('M');
        return -5;
    }
    assert(context == &fork_state && op == 0x23003 && !a && !b && !c && !d);
    assert(sent_count == sizeof sent && controls == 0 && leaves == 0);
    assert(word(sent, 0) == 0x5253 && word(sent, 4) == 4);
    for (unsigned i = 8; i < sizeof sent; ++i)
        assert(sent[i] == 0);
    ++freezes;
    event('F');
    if (freeze_replaced)
        longjmp(stopped, 2);
    return freeze_result;
}
struct aefd_fork *aefd_shell_fork_context(void) { return &fork_state; }
int64_t aefd_native_enter(struct aefd_native *native)
{
    assert(native == &fork_state.boot.context.native);
    ++enters;
    event('E');
    if (enter_error)
        return enter_error;
    assert(!native->active);
    native->active = 1;
    return 0;
}
void aefd_native_leave(struct aefd_native *native)
{
    assert(native == &fork_state.boot.context.native && native->active);
    native->active = 0;
    ++leaves;
    event('U');
}
int64_t aefd_native_control(struct aefd_native *native,
                            const unsigned char frame[32], unsigned char reply[32])
{
    assert(native == &fork_state.boot.context.native && native->active);
    assert(word(frame, 0) == 0x5253);
    unsigned op = word(frame, 4), offset = word(frame, 8), count = word(frame, 12);
    assert(count <= 16 && op != 4);
    ++controls;
    event('C');
    memset(reply, 0, 32);
    if (op == 1 || op == 6) {
        assert(!offset && !count);
    } else if (op == 2) {
        assert(offset == write_at && count && offset + count <= data_size);
        assert(!memcmp(frame + 16, data + offset, count));
        write_at += count;
    } else if (op == 3) {
        assert(offset == data_size && !count && write_at == data_size);
    } else {
        assert(op == 5 && offset == read_at && count == 16);
        unsigned n = data_size - read_at;
        if (!n && extra_eof) n = 1;
        if (n > read_chunk)
            n = read_chunk;
        memcpy(reply, &n, sizeof n);
        if (n <= 16 && read_at + n <= sizeof data)
            memcpy(reply + 16, data + read_at, n);
        read_at += n;
    }
    for (unsigned i = 16 + (op == 2 ? count : 0); i < 32; ++i)
        assert(frame[i] == 0);
    if (status_override != INT_MIN)
        memcpy(reply, &status_override, sizeof status_override);
    if (corrupt_byte >= 0 && (!corrupt_call || corrupt_call == controls))
        reply[corrupt_byte] ^= 1;
    return control_error;
}
static int64_t send_frame(void *context, const unsigned char *bytes, size_t size)
{
    assert(context == &fork_state && size && size <= 16);
    assert(fork_state.boot.context.native.active);
    ++write_calls;
    event('W');
    if (write_fault == 1 || (write_fault == 2 && write_calls == 1))
        return -11;
    if (write_fault == 3)
        return -5;
    if (write_fault == 4)
        return 0;
    if (write_fault == 5)
        return (int64_t)size + 1;
    size_t n = size < write_chunk ? size : write_chunk;
    assert(sent_count + n <= sizeof sent);
    memcpy(sent + sent_count, bytes, n);
    sent_count += n;
    return (int64_t)n;
}
static int wait_frame(void *context, int writing)
{
    assert(context == &fork_state && writing == 1);
    ++waits;
    event('P');
    return wait_error;
}
struct aefd_io aefd_native_io(struct aefd_native *native)
{
    assert(native == &fork_state.boot.context.native && native->active);
    return (struct aefd_io){&fork_state, NULL, send_frame, wait_frame, NULL};
}
unsigned aether_runtime_live(void) { event('L'); return live; }
int aether_runtime_finish(void)
{
    ++finishes;
    event('Q');
    live = finish_live;
    return finish_error;
}
_Noreturn void _exit(int status)
{
    ++exits;
    exit_status = status;
    event('X');
    longjmp(stopped, 1);
}
static void reset(void)
{
    memset(&fork_state, 0, sizeof fork_state);
    fork_state.boot.phase = 2;
    fork_state.boot.identity.slot = 1;
    fork_state.boot.context.state = 1;
    fork_state.boot.context.client.live = 1;
    fork_state.boot.context.native.call = native_call;
    fork_state.boot.context.native.context = &fork_state;
    for (unsigned i = 0; i < sizeof data; ++i)
        data[i] = (unsigned char)i;
    memset(sent, 0, sizeof sent);
    memset(received, 0xa5, sizeof received);
    enters = leaves = controls = finishes = freezes = waits = exits = 0;
    write_at = read_at = data_size = live = finish_live = write_calls = 0;
    read_chunk = write_chunk = 16;
    enter_error = control_error = finish_error = wait_error = freeze_replaced = write_fault = 0;
    freeze_result = -5;
    corrupt_call = extra_eof = 0;
    status_override = INT_MIN;
    corrupt_byte = -1;
    exit_status = 0;
    sent_count = event_count = 0;
    events[0] = 0;
}
static int replace(void)
{
    int outcome = setjmp(stopped);
    if (!outcome)
        aether_restart_replace();
    return outcome;
}
static void ordinary_requests(void)
{
    reset();
    aether_restart_progress(0);
    aether_restart_progress(21);
    fork_state.boot.identity.slot = 2;
    aether_restart_progress(1);
    assert(!enters);
    fork_state.boot.identity.slot = 1;
    aether_restart_progress(1);
    aether_restart_progress(20);
    assert(enters == 2 && leaves == 2 && !controls && !sent_count);
    assert(!fork_state.boot.context.native.active);
    enter_error = -11;
    aether_restart_progress(1);
    assert(enters == 3 && leaves == 2);

    for (unsigned size = 1; size <= sizeof data; size += size < 17 ? 1 : 127) {
        reset();
        data_size = size;
        assert(!aether_restart_reserve());
        assert(!aether_restart_write(data, size));
        assert(!aether_restart_ready());
        assert(write_at == size && controls == (size + 15) / 16 + 3);
        assert(enters == controls && leaves == controls);
        assert(!fork_state.boot.context.native.active);
    }
    reset();
    data_size = sizeof data;
    assert(!aether_restart_write(data, sizeof data));
    assert(write_at == sizeof data && controls == 257);
    for (unsigned width = 1; width <= 16; ++width) {
        reset();
        data_size = sizeof data;
        read_chunk = width;
        assert(aether_restart_read(received + 1, sizeof data) == sizeof data);
        assert(!memcmp(received + 1, data, sizeof data));
        assert(received[0] == 0xa5 && received[4097] == 0xa5);
        assert(enters == controls && leaves == controls);
    }
    reset();
    assert(aether_restart_read(received, sizeof received) == 0 && controls == 1);
}
static void malformed_replies_and_arguments(void)
{
    reset();
    assert(aether_restart_write(NULL, 1) == -1);
    assert(aether_restart_write(data, 0) == -1);
    assert(aether_restart_write(data, sizeof data + 1) == -1);
    assert(aether_restart_read(NULL, sizeof data) == -1);
    assert(aether_restart_read(received, sizeof data - 1) == -1);
    assert(!enters && !controls);
    for (unsigned which = 0; which < 4; ++which) {
        reset();
        if (which == 0) fork_state.boot.phase = 1;
        if (which == 1) fork_state.boot.identity.slot = 2;
        if (which == 2) fork_state.boot.context.state = 0;
        if (which == 3) fork_state.boot.context.client.live = 0;
        assert(aether_restart_reserve() == -1 && !enters && !controls);
    }
    reset();
    enter_error = -5;
    assert(aether_restart_reserve() == -1 && enters == 1 && !leaves && !controls);
    for (int at = 4; at < 32; ++at) {
        reset();
        corrupt_byte = at;
        assert(aether_restart_reserve() == -1 && controls == 1 && leaves == 1);
    }
    for (int code = -1; code <= 1; code += 2) {
        reset();
        status_override = code;
        assert(aether_restart_ready() == -1 && leaves == 1);
    }
    reset();
    control_error = -1;
    assert(aether_restart_reserve() == -1 && leaves == 1);
    reset();
    data_size = 17;
    corrupt_byte = 4;
    assert(aether_restart_write(data, data_size) == -1 && controls == 1 && write_at == 16);
    for (int at = 4; at < 32; ++at) {
        reset();
        data_size = read_chunk = 3;
        if (at >= 16 && at < 19) continue;
        corrupt_byte = at;
        assert(aether_restart_read(received + 1, sizeof data) == -1);
        for (unsigned i = 0; i < sizeof received; ++i) assert(received[i] == 0xa5);
    }
    reset();
    data_size = 1;
    corrupt_byte = 4;
    corrupt_call = 2;
    assert(aether_restart_write(data, data_size) == -1 && controls == 2);
    reset();
    data_size = sizeof data;
    extra_eof = 1;
    assert(aether_restart_read(received + 1, sizeof data) == -1);
    assert(!memcmp(received + 1, data, sizeof data));
    assert(received[0] == 0xa5 && received[4097] == 0xa5);
    reset();
    data_size = 17;
    corrupt_byte = 4;
    corrupt_call = 2;
    assert(aether_restart_read(received + 1, sizeof data) == -1);
    assert(!memcmp(received + 1, data, 16) && received[17] == 0xa5);
    for (int code = -1; code <= 17; code += 18) {
        reset();
        status_override = code;
        assert(aether_restart_read(received + 1, sizeof data) == -1);
        assert(received[0] == 0xa5 && received[4097] == 0xa5);
    }
}
static void replacement_progression(void)
{
    reset();
    assert(replace() == 1 && exits == 1 && exit_status == 143);
    assert(!strcmp(events, "LEWWFX"));
    assert(freezes == 1 && !controls && !leaves && fork_state.boot.context.native.active);
    reset();
    freeze_result = 0;
    assert(replace() == 1 && freezes == 1 && exit_status == 143);
    reset();
    live = 1;
    assert(replace() == 1 && finishes == 1 && freezes == 1);
    assert(!strcmp(events, "LQLEWWFX"));
    reset();
    freeze_replaced = 1;
    assert(replace() == 2 && freezes == 1 && !exits && !leaves);
    reset();
    live = 2;
    finish_live = 2;
    finish_error = 16;
    assert(replace() == 1 && finishes == 1 && !enters && !write_calls && !freezes);
    assert(!strcmp(events, "LQX"));
    reset();
    live = 1;
    finish_live = 1;
    assert(replace() == 1 && !enters && !freezes);
    reset();
    live = 1;
    finish_error = 5;
    assert(replace() == 1 && !enters && !freezes);
    reset();
    enter_error = -5;
    assert(replace() == 1 && !write_calls && !freezes && !leaves);
    for (unsigned width = 1; width <= 16; ++width) {
        reset();
        write_chunk = width;
        write_fault = 2;
        assert(replace() == 1 && freezes == 1 && waits == 1 && !controls && !leaves);
    }
    for (int fault = 1; fault <= 5; ++fault) {
        if (fault == 2) continue;
        reset();
        write_fault = fault;
        assert(replace() == 1 && !freezes && !leaves && !controls);
        assert(write_calls == (fault == 1 ? AEFD_IO_BUDGET : 1));
    }
    reset();
    write_fault = 1;
    wait_error = -5;
    assert(replace() == 1 && write_calls == 1 && waits == 1 && !freezes);
}
int main(void)
{
    ordinary_requests();
    malformed_replies_and_arguments();
    replacement_progression();
    puts("pinned Restart native client wire and failure checks pass");
    return 0;
}
