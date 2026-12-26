/* SPDX-License-Identifier: BSD-2-Clause */
#include "socket-libc.h"
#include <assert.h>
#include <errno.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
static int called;
int __real_socket(int d, int t, int p)
{
    assert(d == AF_UNIX && (t & SOCK_NONBLOCK) && !p);
    ++called;
    return 3;
}
int __real_bind(int fd, const struct sockaddr *a, socklen_t n)
{
    const struct sockaddr_un *u = (const void *)a;
    assert(fd == 3 && n == sizeof *u && !strcmp(u->sun_path, "x11"));
    ++called;
    return 0;
}
int __real_listen(int fd, int n)
{
    assert(fd == 3 && n == 1);
    return 0;
}
int __real_accept(int fd, struct sockaddr *a, socklen_t *n)
{
    assert(fd == 3 && !a && !n);
    return 4;
}
int __real_close(int fd)
{
    assert(fd == 3 || fd == 4);
    return 0;
}
int __real_poll(struct pollfd *f, nfds_t n, int t)
{
    (void)f;
    (void)n;
    assert(t == 100);
    return 0;
}
int aesp_readable_bytes(int fd)
{
    assert(fd == 4);
    return 3;
}
int fcntl(int fd, int op, ...)
{
    assert((fd == 3 || fd == 4) && op == F_GETFD);
    return 0;
}
extern int __wrap_socket(int, int, int);
extern int __wrap_bind(int, const struct sockaddr *, socklen_t);
extern int __wrap_listen(int, int);
extern int __wrap_accept(int, struct sockaddr *, socklen_t *);
extern int __wrap_close(int);
extern int __wrap_poll(struct pollfd *, nfds_t, int);
extern int __wrap_ioctl(int, unsigned long, ...);
extern int __wrap_stat(const char *, struct stat *);
extern int __wrap_unlink(const char *);
int main(void)
{
    assert(__wrap_socket(AF_INET, SOCK_STREAM, 0) == -1 &&
           errno == EAFNOSUPPORT && called == 0);
    assert(__wrap_socket(AF_UNIX, SOCK_STREAM, 0) == 3);
    struct sockaddr_un u = {.sun_family = AF_UNIX,
                            .sun_path = "/tmp/.X11-unix/X1"};
    assert(__wrap_bind(3, (void *)&u, sizeof u) == -1 && errno == EACCES &&
           called == 1);
    strcpy(u.sun_path, "/tmp/.X11-unix/X0");
    assert(__wrap_bind(3, (void *)&u, sizeof u) == 0 && called == 2);
    assert(__wrap_listen(3, 128) == 0);
    struct sockaddr_un a;
    socklen_t n = sizeof a;
    assert(__wrap_accept(3, (void *)&a, &n) == 4 && a.sun_family == AF_UNIX &&
           !strcmp(a.sun_path, u.sun_path));
    int bytes = 0;
    assert(__wrap_ioctl(4, FIONREAD, &bytes) == 0 && bytes == 3);
    struct stat s;
    assert(__wrap_stat("/tmp/.X11-unix", &s) == 0 && S_ISDIR(s.st_mode));
    assert(__wrap_stat(u.sun_path, &s) == 0 && S_ISSOCK(s.st_mode));
    assert(__wrap_stat("/foreign", &s) == -1 && errno == ENOENT);
    assert(__wrap_unlink(u.sun_path) == -1 && errno == EBUSY);
    assert(__wrap_poll(NULL, 0, -1) == 0);
    assert(__wrap_close(3) == 0);
    assert(__wrap_stat(u.sun_path, &s) == -1 && errno == ENOENT);
    return 0;
}
