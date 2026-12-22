/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_SOCKET_LIBC_H
#define AETHER_SOCKET_LIBC_H
#include <stddef.h>
#include <stdint.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/uio.h>
#include <poll.h>
#include <sys/un.h>
/* Host tests exercise the target extension flags on hosts lacking them. */
#ifdef AESP_HOST_TEST
#ifndef SOCK_NONBLOCK
#define SOCK_NONBLOCK 0x800
#endif
#ifndef SOCK_CLOEXEC
#define SOCK_CLOEXEC 0x80000
#endif
#define socketpair aesp_test_socketpair
#define read aesp_test_read
#define write aesp_test_write
#define recv aesp_test_recv
#define send aesp_test_send
#define close aesp_test_close
#define dup aesp_test_dup
#define fcntl aesp_test_fcntl
#define writev aesp_test_writev
#define poll aesp_test_poll
#define socket aesp_test_socket
#define bind aesp_test_bind
#define listen aesp_test_listen
#define connect aesp_test_connect
#define accept aesp_test_accept
#endif
/* Local callback ABI only. No caller identity or serialized capability. */
enum aesp_operation {
    AESP_CREATE,
    AESP_READ,
    AESP_WRITE,
    AESP_CLOSE,
    AESP_DUP,
    AESP_GETFL,
    AESP_READY,
    AESP_SOCKET,
    AESP_BIND,
    AESP_LISTEN,
    AESP_CONNECT,
    AESP_ACCEPT,
    AESP_BYTES
};
enum aesp_result {
    AESP_OK,
    AESP_ACCESS,
    AESP_AGAIN,
    AESP_PIPE,
    AESP_FULL,
    AESP_BUSY,
    AESP_UNSUPPORTED
};
struct aesp_request {
    unsigned operation;
    uint64_t handle;
    void *bytes;
    size_t length;
};
struct aesp_reply {
    uint64_t handles[2];
    size_t count;
};
struct aesp_slot {
    uint64_t handle;
    unsigned cloexec;
};
/* Exclusively borrowed, stable process storage. Reserve every FD already used
 * by the containing runtime. Standard descriptors must always be reserved.
 * Reserved FDs are never served by this adapter or passed to the socket owner.
 * No fork/exec, threads or untrusted callbacks.
 */
struct aesp_context {
    struct aesp_slot slots[16];
    uint16_t reserved;
    void *transport;
    int (*call)(void *, const struct aesp_request *, struct aesp_reply *);
    /* Optional private monotonic read and cooperative yield, selected by
     * startup. now returns 0 and nanoseconds or a definite negative error. */
    int (*now)(uint64_t *);
    void (*yield)(void);
};
/* Provided by the selected process runtime, never by the application request.
 * Transport authenticates the connection and owner retains actual References.
 */
struct aesp_context *aesp_runtime(void);
int socketpair(int, int, int, int[2]);
ssize_t read(int, void *, size_t);
ssize_t write(int, const void *, size_t);
ssize_t recv(int, void *, size_t, int);
ssize_t send(int, const void *, size_t, int);
int close(int);
int dup(int);
int fcntl(int, int, ...);
ssize_t writev(int, const struct iovec *, int);
int poll(struct pollfd *, nfds_t, int);
int socket(int, int, int);
int bind(int, const struct sockaddr *, socklen_t);
int listen(int, int);
int connect(int, const struct sockaddr *, socklen_t);
int accept(int, struct sockaddr *, socklen_t *);
int aesp_readable_bytes(int);
int aesp_complete(void);
#endif
