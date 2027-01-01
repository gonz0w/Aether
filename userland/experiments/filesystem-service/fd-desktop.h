/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_DESKTOP_H
#define AETHER_FD_DESKTOP_H
#ifdef AEFD_DESKTOP_STOCK
#define AEFD_DESKTOP_NAME "FvwmDesktop"
#else
#define AEFD_DESKTOP_NAME "FvwmMFL"
#endif
#define AEFD_DESKTOP_MODULE "/usr/local/libexec/fvwm3/1.1.6/" AEFD_DESKTOP_NAME
/* Borrowed, terminated C strings. Publish compact only after full validation.
 * The filesystem Owner independently checks inherited endpoint authority and
 * supplies the module environment; caller environment is never forwarded. */
int aefd_desktop_arguments(const char *, char *const[], char *[5]);
#endif
