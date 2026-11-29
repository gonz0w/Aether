/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-hash-env.h"
#include <assert.h>
#include <string.h>
int main(void)
{
    char *arguments[] = {"dirname", "mk/verify-metadata.sh", NULL};
    char *environment[] = {"SHLVL=1",     "PWD=/pkg",           "LOGNAME=",
                           "OLDPWD=/pkg", "_=/pkg/bin/dirname", "HOME=/pkg",
                           "LC_ALL=C",    "PATH=/pkg/bin",      NULL};
    unsigned char output[272], before[272];
    memset(output, 0xa5, sizeof output);
    assert(aefd_hash_arguments(output, "/pkg/bin/dirname", arguments,
                               environment));
    assert(output[0] == 2 && output[8] == 4);
    for (unsigned i = 0; i < 4; ++i)
        assert(!strcmp((char *)output + 144 + i * 32,
                       (const char *[]){"PATH=/pkg/bin", "LC_ALL=C",
                                        "HOME=/pkg", "PWD=/pkg"}[i]));
    for (unsigned index = 0; index < 8; ++index) {
        char *saved = environment[index];
        for (unsigned which = 0; which < 2; ++which) {
            environment[index] = which ? "PATH=/pkg/bin" : "UNADMITTED=value";
            if (which && index == 7)
                continue;
            memcpy(before, output, sizeof before);
            assert(!aefd_hash_arguments(output, "/pkg/bin/dirname", arguments,
                                        environment));
            assert(!memcmp(output, before, sizeof output));
        }
        environment[index] = saved;
    }
    const char *bad[] = {"SHLVL=x", "SHLVL=", "SHLVL=-1"};
    for (unsigned i = 0; i < 3; ++i) {
        environment[0] = (char *)bad[i];
        assert(!aefd_hash_arguments(output, "/pkg/bin/dirname", arguments,
                                    environment));
    }
    environment[0] = "SHLVL=1";
    environment[1] = "PWD=/outside";
    assert(!aefd_hash_arguments(output, "/pkg/bin/dirname", arguments,
                                environment));
    environment[1] = "PWD=/pkg/mk";
    assert(aefd_hash_arguments(output, "/pkg/bin/dirname", arguments,
                               environment));
    environment[4] = "_=/pkg/bin/sha256sum";
    assert(!aefd_hash_arguments(output, "/pkg/bin/dirname", arguments,
                                environment));
    char *sha[] = {"sha256sum", "/pkg/input", NULL};
    assert(aefd_hash_arguments(output, "/pkg/bin/sha256sum", sha, environment));
    return 0;
}
