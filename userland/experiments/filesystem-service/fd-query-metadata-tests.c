/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual decoder/client and metadata() body; startup/session leaves are local.
 * Real import Namespace observations and its actual metadata encoder supply
 * the high-node records. No backend, native authority or target ABI claim. */
#define _GNU_SOURCE
#include "fd-startup.h"
#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <stdio.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#define st_atim st_atimespec
#define st_mtim st_mtimespec
#define st_ctim st_ctimespec
#endif
extern uint64_t aefd_import_metadata(unsigned char node, unsigned char out[112]);
static struct aefd_startup boot;
static unsigned char sent[320], incoming[192], body[128];
static size_t sent_bytes, received;
static unsigned closes, leaves, entries;
static uint64_t inode, body_bytes;
static int64_t remote_status;
static int bad_padding, header_fault, truncated;
static int64_t send_frame(void *unused, const unsigned char *bytes, size_t count)
{
    (void)unused;
    assert(count <= sizeof sent - sent_bytes);
    memcpy(sent + sent_bytes, bytes, count); sent_bytes += count;
    return (int64_t)count;
}
static int64_t receive_frame(void *unused, unsigned char *bytes, size_t count)
{
    (void)unused;
    if (truncated && received == 128) return 0;
    if (!received) {
        memset(incoming, 0, sizeof incoming);
        memcpy(incoming, AEFD_MAGIC, 8);
        aefd_put(incoming, 1, (uint64_t)remote_status);
        aefd_put(incoming, 2, aefd_word(sent, 2));
        aefd_put(incoming, 3, aefd_word(sent, 3));
        aefd_put(incoming, 4, inode);
        aefd_put(incoming, 5, body_bytes);
        memcpy(incoming + 64, body, sizeof body);
        if (bad_padding) incoming[191] = 1;
        if (header_fault == 1) incoming[0] ^= 1;
        if (header_fault == 2) aefd_put(incoming, 2, 6);
        if (header_fault == 3) aefd_put(incoming, 3, 2);
        if (header_fault == 4) aefd_put(incoming, 6, 1);
    }
    assert(count <= sizeof incoming - received);
    memcpy(bytes, incoming + received, count); received += count;
    return (int64_t)count;
}
static int wait_frame(void *unused, int writing)
{
    (void)unused; (void)writing; assert(!"unexpected retry"); return -5;
}
static struct aefd_close_result close_frame(void *unused)
{
    (void)unused; ++closes; return (struct aefd_close_result){0, 0};
}
static int result(int64_t status, int saved)
{
    if (status < 0) { errno = status >= -4095 ? (int)-status : EIO; return -1; }
    errno = saved; return (int)status;
}
static int64_t enter(struct aefd_startup **out)
{
    ++entries; *out = &boot; return 0;
}
void aefd_native_leave(struct aefd_native *native)
{
    assert(native == &boot.context.native); ++leaves;
}
int64_t aefd_session_binding(struct aefd_session *session, int fd,
                             struct aefd_binding *binding)
{
    assert(session == &boot.context.session);
#ifdef AEFD_RESCUE_INSPECT
    if (fd == STDOUT_FILENO || fd == 6) {
        binding->kind = fd == STDOUT_FILENO ? AEFD_BIND_TERMINAL : AEFD_BIND_NULL;
        return 0;
    }
#endif
    assert(fd == 7);
    *binding = (struct aefd_binding){AEFD_BIND_FILE, 4, 0, 0}; return 0;
}
#include "query-metadata-functions.inc"
static void setup(unsigned node)
{
    memset(&boot, 0, sizeof boot);
    memset(sent, 0, sizeof sent); memset(body, 0, sizeof body);
    sent_bytes = received = closes = leaves = entries = 0;
    remote_status = bad_padding = header_fault = truncated = 0; body_bytes = 112;
    inode = aefd_import_metadata((unsigned char)node, body);
    assert(inode == node + 1);
    assert(aefd_client_init(&boot.context.client,
        (struct aefd_io){NULL, receive_frame, send_frame, wait_frame, close_frame}, boot.context.workspace, 7));
    errno = ERANGE;
}
static void codec(unsigned opcode, uint64_t value, size_t bytes, int64_t status,
                    int accepted)
{
    unsigned char frame[64] = {0};
    memcpy(frame, AEFD_MAGIC, 8);
    aefd_put(frame, 1, (uint64_t)status); aefd_put(frame, 2, 7); aefd_put(frame, 3, 1);
    aefd_put(frame, 4, value); aefd_put(frame, 5, bytes);
    struct aefd_reply out, before;
    memset(&out, 0xa5, sizeof out); memcpy(&before, &out, sizeof out);
    int decoded = aefd_decode(frame, sizeof frame, 7, 1, opcode, 0, &out);
    if (decoded != accepted)
        fprintf(stderr, "opcode=%u inode=%llu body=%zu status=%lld expected=%d decoded=%d\n",
                opcode, (unsigned long long)value, bytes, (long long)status, accepted, decoded);
    assert(decoded == accepted);
    if (!accepted) assert(!memcmp(&out, &before, sizeof out));
    else assert(out.result == value && out.body == bytes && out.status == status);
}
static void publication(int path, int accepted, int retired)
{
    struct stat out, before;
    memset(&out, 0xa5, sizeof out); memcpy(&before, &out, sizeof out);
    int status = metadata(path ? "n035" : NULL, 7, &out, AT_FDCWD, 0);
    if (accepted) {
        assert(status == 0 && errno == ERANGE);
        assert(out.st_ino == inode && out.st_dev == 1 && out.st_size == 19);
        assert(out.st_mode == (S_IFREG | 0600) && out.st_nlink == 1);
        assert(out.st_uid == 1000 && out.st_gid == 1000);
    } else {
        assert(status == -1 && errno == (remote_status == -13 ? EACCES : EIO));
        assert(!memcmp(&out, &before, sizeof out));
    }
    assert(entries == 1 && leaves == 1 && !!closes == retired);
    assert(boot.context.client.live == !retired);
    assert(aefd_word(sent, 1) == (path ?
#ifdef AEFD_PACKAGE_QUERY
        21
#else
        10
#endif
        : 14));
    if (retired) for (size_t i = 0; i < sizeof boot.context.workspace; ++i)
        assert(!boot.context.workspace[i]);
}
int main(void)
{
#ifdef AEFD_RESCUE_INSPECT
    struct stat tty, sink, by_path;
    assert(!metadata(NULL, STDOUT_FILENO, &tty, AT_FDCWD, 0));
    assert(!metadata(NULL, 6, &sink, AT_FDCWD, 0));
    assert(!metadata("/dev/null", -1, &by_path, AT_FDCWD, 0));
    assert(S_ISCHR(tty.st_mode) && S_ISCHR(sink.st_mode) && S_ISCHR(by_path.st_mode));
    assert(tty.st_rdev != by_path.st_rdev && sink.st_rdev == by_path.st_rdev);
    assert(entries == 3 && leaves == 3 && !sent_bytes);
#endif
#ifdef AEFD_PACKAGE_IMPORT
    const unsigned maximum = 108;
#elif defined(AEFD_PACKAGE_QUERY)
    const unsigned maximum = 35;
#else
    const unsigned maximum = 8;
#endif
    const unsigned opcodes[] = {10, 14,
#ifdef AEFD_PACKAGE_QUERY
        21,
#endif
    };
    for (size_t i = 0; i < sizeof opcodes / sizeof *opcodes; ++i) {
        unsigned op = opcodes[i];
        codec(op, 1, 112, 0, 1); codec(op, maximum, 112, 0, 1);
        codec(op, 0, 112, 0, 0); codec(op, maximum + 1, 112, 0, 0);
        codec(op, UINT64_MAX, 112, 0, 0);
        codec(op, maximum, 0, 0, 0); codec(op, maximum, 111, 0, 0);
        codec(op, maximum, 113, 0, 0); codec(op, maximum, 128, 0, 0);
        codec(op, 0, 0, -13, 1); codec(op, 1, 0, -13, 0);
        codec(op, 0, 112, -13, 0); codec(op, 0, 0, 1, 0);
    }
    for (int path = 0; path <= 1; ++path) {
        setup(maximum - 1); publication(path, 1, 0);
        setup(35); publication(path, maximum >= 36, maximum < 36);
        setup(107); publication(path, maximum == 108, maximum != 108);
        setup(1); inode = 0; publication(path, 0, 1);
        setup(1); inode = maximum + 1; publication(path, 0, 1);
        setup(1); body_bytes = 111; publication(path, 0, 1);
        setup(1); bad_padding = 1; publication(path, 0, 1);
        setup(1); truncated = 1; publication(path, 0, 1);
        for (int fault = 1; fault <= 4; ++fault) {
            setup(1); header_fault = fault; publication(path, 0, 1);
        }
        setup(1); inode = body_bytes = 0; remote_status = -13; publication(path, 0, 0);
        const unsigned fields[] = {0, 1, 3, 4};
        for (size_t i = 0; i < sizeof fields / sizeof *fields; ++i) {
            setup(1);
            aefd_put(body, fields[i], fields[i] ? (uint64_t)UINT_MAX + 1 : (UINT64_C(1) << 63));
            publication(path, 0, 0);
        }
    }
    printf("metadata codec/client/publication controls pass: inode ceiling %u\n", maximum);
    return 0;
}
