/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DESKTOP_SOCKET_H
#define AETHER_DESKTOP_SOCKET_H
#include <stddef.h>
#include <sys/types.h>
/* FDs 16 through 31 belong to the desktop socket adapter. */
ssize_t aether_desktop_socket_read(int, void *, size_t);
ssize_t aether_desktop_socket_write(int, const void *, size_t);
int aether_desktop_socket_close(int);
int aether_desktop_socket_fcntl(int, int, int);
int aether_desktop_socket_restore(void);
void aether_ipc_mark(unsigned char);
#endif
