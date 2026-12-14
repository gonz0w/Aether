/* SPDX-License-Identifier: BSD-2-Clause */
/* Host-only second read controls. Never linked into target binaries. */
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

ssize_t checked_getdelim(char **line, size_t *size, int delim, FILE *stream)
{
    static unsigned calls;
    const char *mode = getenv("AETHER_LINE_FAULT");
    if (!mode)
        return getdelim(line, size, delim, stream);
    if (++calls == 1 && setvbuf(stream, NULL, _IONBF, 0))
        exit(90);
    if (calls != 2)
        return getdelim(line, size, delim, stream);
    if (!strcmp(mode, "EIO")) {
        fputs("line control: EIO\n", stderr);
        errno = EIO;
        return -1;
    }
    /* Leave the FILE valid but make its underlying descriptor write-only. */
    int ends[2];
    if (pipe(ends) || dup2(ends[1], fileno(stream)) < 0)
        exit(91);
    close(ends[0]);
    close(ends[1]);
    ssize_t result = getdelim(line, size, delim, stream);
    int saved = errno;
    if (result != -1 || !ferror(stream))
        exit(92);
    fputs("line control: stream\n", stderr);
    errno = saved;
    return result;
}
