/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual F_GETFL/F_SETFL dispatch with controlled description observations. */
#define _GNU_SOURCE
#include "fd-libc.h"
#include "fd-query-native.h"
#include <assert.h>
#include <errno.h>
static int64_t observed;
int64_t aefd_context_describe(struct aefd_context *context, int fd,
    struct aefd_binding *binding, unsigned *rights)
{
    (void)context;
    assert(fd == 4);
    *binding = (struct aefd_binding){AEFD_BIND_FILE, 0, 0, 0};
    *rights = 1;
    return 0;
}
int64_t aefd_query_getfl(int fd) { assert(fd == 4); return observed; }
int64_t aefd_context_flags(struct aefd_context *c, int fd)
{ (void)c; (void)fd; assert(0); return -ENOSYS; }
int64_t aefd_context_set_flags(struct aefd_context *c, int fd, int flag)
{ (void)c; (void)fd; (void)flag; assert(0); return -ENOSYS; }
int64_t aefd_context_dup(struct aefd_context *c, int fd, int minimum, int flag)
{ (void)c; (void)fd; (void)minimum; (void)flag; assert(0); return -ENOSYS; }
#include "query-fcntl-function.inc"
int main(void)
{
    struct aefd_context context = {0};
    observed = O_WRONLY | O_APPEND;
    assert(aefd_libc_fcntl(&context, 4, F_GETFL, 0) == observed);
    assert(aefd_libc_fcntl(&context, 4, F_SETFL, 0) == -EOPNOTSUPP);
    assert(aefd_libc_fcntl(&context, 4, F_SETFL, O_APPEND) == 0);
    assert(aefd_libc_fcntl(&context, 4, F_SETFL, O_APPEND | O_NONBLOCK) == -EOPNOTSUPP);
    observed = O_RDONLY | O_DIRECTORY;
    assert(aefd_libc_fcntl(&context, 4, F_GETFL, 0) == observed);
    assert(aefd_libc_fcntl(&context, 4, F_SETFL, 0) == 0);
    observed = -EBADF;
    assert(aefd_libc_fcntl(&context, 4, F_GETFL, 0) == -EBADF);
    return 0;
}
