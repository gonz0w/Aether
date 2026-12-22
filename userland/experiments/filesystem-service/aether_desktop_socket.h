/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DESKTOP_SOCKET_H
#define AETHER_DESKTOP_SOCKET_H
#include <stddef.h>
#include <sys/types.h>

/* Private local stream handles. Never pass these to the FD table. */
int aether_socket_listen(const char *name);
int aether_socket_connect(const char *name);
int aether_socket_accept(int listener);
ssize_t aether_socket_send(int handle, const void *data, size_t len);
ssize_t aether_socket_recv(int handle, void *data, size_t len);
int aether_socket_close(int handle);
void aether_ipc_mark(unsigned char mark);
#endif
