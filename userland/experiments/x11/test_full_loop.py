# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the actual private-display resolver and bounded poll adapter."""
from pathlib import Path
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
source = (HERE / 'full-loop-glue.c').read_text()
resolver = source[source.index('static xcb_connection_t *connect_display'):]
poll = source[source.index('int __wrap_poll('):source.index('int __wrap_clock_gettime(')]
preamble = r'''
#include <assert.h>
#include <errno.h>
#include <poll.h>
#include <stddef.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#ifndef SOCK_NONBLOCK
#define SOCK_NONBLOCK 0x800 /* Target flag for host stub calls only. */
#endif
typedef struct { int error; } xcb_connection_t;
typedef struct { int unused; } xcb_auth_info_t;
static xcb_connection_t error_connection = {1}, connection = {0};
static int sockets, connects, closes, socket_failure, connect_failure;
static int mock_socket(int family, int type, int protocol)
{ assert(family == AF_UNIX && type == (SOCK_STREAM | SOCK_NONBLOCK) && !protocol); ++sockets; return socket_failure ? -1 : 7; }
static int mock_connect(int fd, const struct sockaddr *raw, socklen_t length)
{ const struct sockaddr_un *a = (const void *)raw;
  assert(fd == 7 && length == sizeof *a && a->sun_family == AF_UNIX && !strcmp(a->sun_path, "x11")); ++connects; return connect_failure ? -1 : 0; }
static int mock_close(int fd) { assert(fd == 7); ++closes; return 0; }
static xcb_connection_t *xcb_connect_to_fd(int fd, xcb_auth_info_t *auth)
{ assert(!auth && (fd == -1 || fd == 7)); return fd < 0 ? &error_connection : &connection; }
#define socket mock_socket
#define connect mock_connect
#define close mock_close
static int polls, after = 3, failure;
static int __real_poll(struct pollfd *fds, nfds_t count, int timeout)
{ assert(!fds && !count && timeout >= 0 && timeout <= 100); ++polls; return failure ? -1 : polls == after; }
'''
checks = r'''
int main(void) {
 int screen = -1;
 assert(__wrap_xcb_connect(":1", &screen) == &error_connection && !sockets && screen == -1);
 assert(__wrap_xcb_connect(NULL, &screen) == &error_connection && !sockets);
 xcb_auth_info_t auth = {0};
 assert(__wrap_xcb_connect_to_display_with_auth_info(":0", &auth, &screen) == &error_connection && !sockets);
 assert(__wrap_xcb_connect(":0", &screen) == &connection && sockets == 1 && connects == 1 && !screen);
 socket_failure = 1;
 assert(__wrap_xcb_connect(":0", NULL) == &error_connection && connects == 1 && !closes);
 socket_failure = 0; connect_failure = 1;
 assert(__wrap_xcb_connect(":0", NULL) == &error_connection && closes == 1);
 assert(__wrap_poll(NULL, 0, 0) == 0 && polls == 1);
 polls = 0;
 assert(__wrap_poll(NULL, 0, 250) == 1 && polls == 3);
 polls = 0; after = 99;
 assert(__wrap_poll(NULL, 0, 250) == 0 && polls == 3);
 polls = 0; after = 3;
 assert(__wrap_poll(NULL, 0, -1) == 1 && polls == 3);
 failure = 1;
 assert(__wrap_poll(NULL, 0, 10) == -1);
 assert(__wrap_poll(NULL, 0, -2) == -1 && errno == EINVAL);
}
'''
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    (root / 'test.c').write_text(preamble + resolver + poll + checks)
    subprocess.run([shutil.which('clang'), '-std=c11', '-Wall', '-Wextra',
                    '-Werror', root / 'test.c', '-o', root / 'test'],
                   check=True, timeout=180)
    subprocess.run([root / 'test'], check=True, timeout=180)
print('Private display admission, real refusal and poll slicing controls passed')
