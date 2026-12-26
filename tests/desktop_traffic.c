/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-desktop.h"
#include "fd-exec.h"
#include "fd-libc.h"
#include <assert.h>
#include <errno.h>
#include <setjmp.h>
#include <stdio.h>
#include <stdlib.h>

/* Host trap injection only. Generation establishes requests; only replay with
 * the real Rust Owner's replies qualifies the joined producer/consumer path. */
struct fixture {
    struct aefd_fork fork;
    struct aefd_startup_auxv aux;
    unsigned char replies[4096], requests[4096];
    size_t available, consumed, written;
    long pid, ppid;
    uint64_t mask;
    unsigned rebinds, execs, ready;
};
static struct fixture manager, child, module;
static jmp_buf replaced;
static const char *directory;
static int replay;

static void put32(unsigned char *p, unsigned offset, uint32_t value)
{
    for (unsigned i = 0; i < 4; ++i)
        p[offset + i] = (unsigned char)(value >> (i * 8));
}
static void bootstrap(unsigned char raw[304], unsigned slot,
                      unsigned generation, int inherited, int executed)
{
    memset(raw, 0, 304);
    memcpy(raw, AEFD_STARTUP_MAGIC, 8);
    put32(raw, 8, 1);
    put32(raw, 12, 304);
    memcpy(raw + 16, "AEFSH001", 8);
    put32(raw, 24, 29);
    put32(raw, 28, 7);
    put32(raw, 32, slot);
    put32(raw, 36, 1);
    put32(raw, 40, slot == 1 ? 7 : 9);
    put32(raw, 44, 1);
    memcpy(raw + 48, AEFD_MAP_MAGIC, 8);
    aefd_put(raw + 48, 1, generation);
    aefd_put(raw + 48, 2, 16);
    for (unsigned i = 0; i < 7; ++i) {
        if ((!inherited && i >= 3) || (executed && i != 3 && i != 6))
            continue;
        raw[112 + i * 4] = i < 3 ? 1 : 2;
        raw[113 + i * 4] = (unsigned char)i;
        raw[114 + i * 4] = executed ? 0 : 1;
        unsigned offset = 176 + i * 16;
        uint32_t reference =
            i < 3 ? UINT32_C(0x7a000001) + (i << 16)
                  : UINT32_C(0x79000101) + ((i - 3) / 2 << 16) + (i - 3) % 2;
        put32(raw, offset, reference);
        put32(raw, offset + 4, i);
        put32(raw, offset + 8, i == 0 || i == 3 || i == 5 ? 1 : 2);
        put32(raw, offset + 12, 16);
    }
    if (inherited) {
        put32(raw, 288, 1);
        put32(raw, 292, 1);
    }
    if (slot == 1)
        put32(raw, 296, UINT32_C(0x76050001));
}
static void append(struct fixture *f, const void *bytes, size_t length)
{
    assert(f->available + length <= sizeof f->replies);
    memcpy(f->replies + f->available, bytes, length);
    f->available += length;
}
static void response(struct fixture *f, int result, const char *body)
{
    unsigned char raw[32] = {0};
    put32(raw, 0, (uint32_t)result);
    if (body)
        memcpy(raw + 16, body, 4);
    append(f, raw, sizeof raw);
}
static void pipe_reply(struct fixture *f, unsigned object)
{
    unsigned char raw[32] = {0};
    put32(raw, 4, 1);
    put32(raw, 8, UINT32_C(0x79000101) + (object << 16));
    put32(raw, 12, UINT32_C(0x79000102) + (object << 16));
    put32(raw, 16, 3 + object * 2);
    put32(raw, 20, 4 + object * 2);
    put32(raw, 24, 256);
    put32(raw, 28, 16);
    append(f, raw, sizeof raw);
}
static size_t file_bytes(const char *name, void *data, size_t capacity,
                         int write)
{
    char path[4096];
    int n = snprintf(path, sizeof path, "%s/%s", directory, name);
    assert(n > 0 && (size_t)n < sizeof path);
    FILE *file = fopen(path, write ? "wb" : "rb");
    assert(file);
    size_t size = write ? fwrite(data, 1, capacity, file)
                        : fread(data, 1, capacity, file);
    assert(!ferror(file));
    if (!write)
        assert(fgetc(file) == EOF);
    assert(fclose(file) == 0);
    assert(!write || size == capacity);
    return size;
}
static int64_t trap(void *owner, uint64_t op, uint64_t cap, uint64_t a,
                    uint64_t b, uint64_t c)
{
    struct fixture *f = owner;
    if (op == 0x10027 || op == 0x1006e)
        return op == 0x10027 ? f->pid : f->ppid;
    if (op == 0x1000e) {
        assert(c == 8 && a);
        if (cap == 0) {
            assert(b && *(uint64_t *)(uintptr_t)a == UINT64_MAX);
            *(uint64_t *)(uintptr_t)b = f->mask;
            f->mask = UINT64_MAX;
        } else {
            assert(cap == 2 && !b);
            f->mask = *(uint64_t *)(uintptr_t)a;
        }
        return 0;
    }
    if (op == 0x20004) {
        assert(!cap && !a && !b && !c);
        ++f->ready;
        return 0;
    }
    if (op == 0x23003) {
        assert(f == &child && !cap && !a && !b && !c);
        ++f->execs;
        longjmp(replaced, 1);
    }
    assert((op == 0x24001 || op == 0x24002) && a && b && b <= 16 && !c);
    assert(cap == (op == 0x24001 ? f->aux.input : f->aux.output));
    /* Deliberately partial native channel transfers exercise continuation. */
    size_t count = b > 7 ? 7 : (size_t)b;
    if (op == 0x24001) {
        assert(f->consumed + count <= f->available);
        memcpy((void *)(uintptr_t)a, f->replies + f->consumed, count);
        f->consumed += count;
    } else {
        assert(f->written + count <= sizeof f->requests);
        memcpy(f->requests + f->written, (void *)(uintptr_t)a, count);
        f->written += count;
    }
    return (int64_t)count;
}
static void start_manager(struct fixture *f)
{
    f->pid = 9;
    f->ppid = 7;
    f->aux = (struct aefd_startup_auxv){UINT64_C(0x40000102), 71, 72};
    assert(aefd_startup_start(&f->fork.boot, trap, f, f->aux) == 0);
    for (int i = 0; i < 3; ++i)
        assert(aefd_libc_fcntl(&f->fork.boot.context, i, F_GETFD, 0) ==
               FD_CLOEXEC);
    for (int i = 0; i < 2; ++i) {
        int ends[2] = {-1, -1};
        assert(aefd_context_pipe(&f->fork.boot.context, ends, 0) == 0);
        assert(ends[0] == 3 + i * 2 && ends[1] == 4 + i * 2);
        for (int j = 0; j < 2; ++j)
            assert(aefd_libc_fcntl(&f->fork.boot.context, ends[j], F_SETFD,
                                   FD_CLOEXEC) == 0);
    }
    assert(aefd_fork_arm(&f->fork, f->aux) == 0);
}
static int rebind(void *owner, struct aefd_startup_auxv old,
                  struct aefd_startup_auxv next)
{
    struct fixture *f = owner;
    assert(f == &child && f->fork.phase == AEFD_FORK_CHILD);
    assert(old.memory == f->aux.memory && old.input == f->aux.input &&
           old.output == f->aux.output);
    f->aux = next;
    ++f->rebinds;
    return 1;
}
static void compare_requests(struct fixture *f, const char *name)
{
    if (replay) {
        unsigned char expected[4096];
        size_t size = file_bytes(name, expected, sizeof expected, 0);
        assert(size == f->written && !memcmp(expected, f->requests, size));
    } else {
        file_bytes(name, f->requests, f->written, 1);
    }
    assert(f->consumed == f->available);
}
int main(int argc, char **argv)
{
    assert(argc == 3 &&
           (!strcmp(argv[1], "generate") || !strcmp(argv[1], "replay")));
    directory = argv[2];
    replay = !strcmp(argv[1], "replay");
    unsigned char raw[304];
    bootstrap(raw, 1, 200, 0, 0);
    append(&manager, raw, 304);
    pipe_reply(&manager, 0);
    pipe_reply(&manager, 1);
    /* Child's independent pre-copy fixture reads the same manager prefix. */
    memcpy(child.replies, manager.replies, manager.available);
    child.available = manager.available;
    unsigned char receipt[32] = {0};
    memcpy(receipt, "AEFKR001", 8);
    aefd_put(receipt, 1, 1);
    aefd_put(receipt, 2, 10);
    append(&manager, receipt, 32);
    response(&manager, 0, NULL);
    response(&manager, 0, NULL);
    response(&manager, -11, NULL);
    response(&manager, 4, NULL);
    response(&manager, 4, "pong");
    if (replay) {
        manager.available = file_bytes("manager-replies.bin", manager.replies,
                                       sizeof manager.replies, 0);
        /* Replay identical manager startup/pipe receipts before native copy. */
        memcpy(child.replies, manager.replies, child.available);
    }
    start_manager(&manager);
    start_manager(&child);
    child.written = 0; /* pre-copy fixture is not a second producer */
    child.consumed = child.available = 0;
    bootstrap(raw, 2, 300, 1, 0);
    append(&child, raw, 304);
    response(&child, 0, NULL);
    response(&child, 0, NULL);
    if (replay)
        child.available = file_bytes("child-replies.bin", child.replies,
                                     sizeof child.replies, 0);
    child.pid = 10;
    child.ppid = 9;
    struct aefd_startup_auxv grants = {UINT64_C(0x40000103), 81, 82};
    assert(aefd_fork_child(&child.fork, grants, rebind, &child) == 0);
    assert(child.rebinds == 1 && child.fork.phase == AEFD_FORK_READY);
    assert(aefd_fork_parent(&manager.fork, 10) == 10);
    struct aefd_context *m = &manager.fork.boot.context;
    assert(aefd_libc_fcntl(m, 5, F_GETFL, 0) == (O_RDONLY | O_NONBLOCK));
    assert(aefd_libc_fcntl(m, 4, F_GETFL, 0) == (O_WRONLY | O_NONBLOCK));
    assert(aefd_libc_fcntl(m, 4, F_SETFL, O_WRONLY | O_NONBLOCK) == 0);
    assert(aefd_libc_fcntl(m, 5, F_SETFL, O_RDONLY | O_NONBLOCK) == 0);
    assert(aefd_libc_fcntl(m, 4, F_SETFL, O_WRONLY) == -EOPNOTSUPP);
    assert(aefd_libc_fcntl(m, 4, F_SETFL, O_WRONLY | O_NONBLOCK | O_APPEND) ==
           -EOPNOTSUPP);
    assert(aefd_libc_io(m, 3, 6, 0, 0) == 0);
    assert(aefd_libc_io(m, 3, 3, 0, 0) == 0);
    unsigned char bytes[4];
    assert(aefd_libc_io(m, 0, 5, (uintptr_t)bytes, 4) == -11);
    assert(aefd_libc_io(m, 1, 4, (uintptr_t)"ping", 4) == 4);
    struct aefd_context *ch = &child.fork.boot.context;
    assert(aefd_libc_io(ch, 3, 4, 0, 0) == 0);
    assert(aefd_libc_io(ch, 3, 5, 0, 0) == 0);
    assert(aefd_libc_fcntl(ch, 6, F_SETFD, 0) == 0);
    assert(aefd_libc_fcntl(ch, 3, F_SETFD, 0) == 0);
    char *arguments[] = {AEFD_DESKTOP_MODULE, "6", "3", "none", "0", "8", NULL};
    char *compact[5];
    assert(aefd_desktop_arguments(AEFD_DESKTOP_MODULE, arguments, compact));
    assert(!strcmp(compact[0], "6") && !strcmp(compact[1], "3") &&
           !strcmp(compact[2], "0") && !strcmp(compact[3], "8") && !compact[4]);
    char *environment[] = {NULL};
    if (!setjmp(replaced)) {
        (void)aefd_exec(&child.fork, child.aux, "FvwmMFL", compact,
                        environment);
        assert(!"successful exec returned");
    }
    assert(child.execs == 1);
    bootstrap(raw, 2, 301, 1, 1);
    append(&module, raw, 304);
    response(&module, 4, "ping");
    response(&module, 4, NULL);
    if (replay)
        module.available = file_bytes("module-replies.bin", module.replies,
                                      sizeof module.replies, 0);
    module.pid = 10;
    module.ppid = 9;
    module.aux = child.aux;
    assert(aefd_startup_start(&module.fork.boot, trap, &module, module.aux) ==
           0);
    assert(aefd_startup_ready(&module.fork.boot) == 0 && module.ready == 1);
    for (int i = 0; i < 3; ++i)
        assert(aefd_context_flags(&module.fork.boot.context, i) == -9);
    assert(aefd_libc_io(&module.fork.boot.context, 0, 3, (uintptr_t)bytes, 4) ==
               4 &&
           !memcmp(bytes, "ping", 4));
    assert(aefd_libc_io(&module.fork.boot.context, 1, 6, (uintptr_t)"pong",
                        4) == 4);
    assert(aefd_libc_io(m, 0, 5, (uintptr_t)bytes, 4) == 4 &&
           !memcmp(bytes, "pong", 4));
    compare_requests(&manager, "manager-requests.bin");
    compare_requests(&child, "child-requests.bin");
    compare_requests(&module, "module-requests.bin");
    if (!replay) {
        char steps[] = "parent\nparent\nparent\nparent\nparent\nparent\nparent"
                       "\nchild\nchild\nchild\nmodule\nmodule\nparent\n";
        file_bytes("steps.txt", steps, sizeof steps - 1, 1);
    }
    puts(replay ? "actual C / Rust Owner / C desktop traffic replay passes"
                : "C desktop traffic requests generated");
    return 0;
}
