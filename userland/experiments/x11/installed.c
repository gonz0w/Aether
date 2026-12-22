/* SPDX-License-Identifier: BSD-2-Clause */
#include <stdio.h>
#include "embedded-keymap.h"
int dix_main(int, char **, char **);
int aether_runtime_init(void);
extern char **environ;
static _Thread_local volatile unsigned installed_tls = 17;
/* Source instrumentation has no additional device or diagnostic authority. */
void aether_stage(unsigned stage)
{
    (void)stage;
    if (installed_tls != 17) __builtin_trap();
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
