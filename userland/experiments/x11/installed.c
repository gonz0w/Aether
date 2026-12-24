/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "embedded-keymap.h"
int dix_main(int, char **, char **);
int aether_runtime_init(void);
extern char **environ;
static _Thread_local volatile unsigned installed_tls = 17;
/* Xtrans checks _SC_OPEN_MAX before binding. Installed desktop sockets
 * occupy descriptors 16..31. The target has no process rlimit syscall. */
long __real_sysconf(int);
long __wrap_sysconf(int name)
{
    return name == _SC_OPEN_MAX ? 32 : __real_sysconf(name);
}
/* Source instrumentation has no additional device or diagnostic authority. */
void aether_stage(unsigned stage)
{
    (void)stage;
    if (installed_tls != 17) __builtin_trap();
}
/* Only the installed server uses these nonzero AbortServer statuses. */
int aether_fatal_status(const char *format)
{
    if (!strcmp(format, "Failed to establish all listening sockets")) return 151;
    if (!strcmp(format, "Cannot establish any listening sockets - Make sure an X server isn't already running")) return 152;
    if (!strcmp(format, "Couldn't add screen %d")) return 153;
    if (!strcmp(format, "failed to allocate poll structure")) return 154;
    if (!strcmp(format, "could not open default font")) return 155;
    if (!strcmp(format, "could not open default cursor font")) return 156;
    if (!strcmp(format, "Could not allocate event queue.\n")) return 157;
    if (!strcmp(format, "Could not allocate event store.\n")) return 158;
    if (!strcmp(format, "Not enough memory for screen %d\n")) return 159;
    if (strstr(format, "Out of memory")) return 160;
    if (strstr(format, "virtual core")) return 161;
    if (strstr(format, "XTest")) return 162;
    if (strstr(format, "server client")) return 163;
    return 1;
}
FILE *aether_open_keymap(void)
{
    return fmemopen((void *)aether_keymap, sizeof aether_keymap, "rb");
}
int main(void)
{
    if (aether_runtime_init()) return 143;
    char *argv[] = {"/usr/libexec/aether/Xvfb", ":0", "-screen", "0", "320x240x24",
        "-fp", "built-ins", "-nolisten", "tcp", "-listen", "unix", "-ac",
        "-maxclients", "64", "-noreset", "-audit", "0", NULL};
    char *env[] = {"HOME=/", "XKB_CONFIG_ROOT=/usr/share/X11/xkb", NULL};
    environ = env;
    return dix_main((int)(sizeof argv / sizeof argv[0]) - 1, argv, env);
}
