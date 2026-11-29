/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual upstream input and capped C adapter; the FILE store is a host fixture.
 */
#include "fd-libc.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static struct aefd_context context;
static unsigned char *script;
static size_t length, offset, read_calls, store_calls, seek_calls, read_max,
    store_max;
static size_t short_limit, error_at;
static int interrupt_once, seekable, diagnostics;
static char buffer[8192], *shinbuffer = buffer, *shinbufptr, *shinbufendptr;
static int SHIN = 11, stdin_input;
#define SHINBUFSIZE 8192
#define SHINSTDIN 1
#define isset(option) ((void)(option), stdin_input)

int64_t aefd_context_read(struct aefd_context *c, int fd, unsigned char *out,
                          size_t count)
{
    assert(c == &context && fd == SHIN && count <= 4096);
    ++store_calls;
    if (count > store_max)
        store_max = count;
    if (interrupt_once) {
        interrupt_once = 0;
        return -EINTR;
    }
    if (offset >= error_at)
        return -EIO;
    if (count > length - offset)
        count = length - offset;
    if (short_limit && count > short_limit)
        count = short_limit;
    memcpy(out, script + offset, count);
    offset += count;
    return (int64_t)count;
}
int64_t aefd_context_write(struct aefd_context *c, int fd,
                           const unsigned char *in, size_t count)
{
    (void)c;
    (void)fd;
    (void)in;
    (void)count;
    abort();
}
int64_t aefd_context_close(struct aefd_context *c, int fd)
{
    (void)c;
    (void)fd;
    abort();
}
#include "input-libc.inc"

static ssize_t input_read(int fd, void *out, size_t count)
{
    ++read_calls;
    if (count > read_max)
        read_max = count;
    int64_t result =
        aefd_libc_io(&context, 0, (unsigned)fd, (uintptr_t)out, count);
    if (result < 0) {
        errno = (int)-result;
        return -1;
    }
    return (ssize_t)result;
}
#ifdef USE_LSEEK
static off_t input_seek(int fd, off_t delta, int whence)
{
    assert(fd == SHIN && whence == SEEK_CUR);
    ++seek_calls;
    if (!seekable) {
        errno = ESPIPE;
        return -1;
    }
    assert(delta <= 0 && (uint64_t)-delta <= offset);
    offset -= (size_t)-delta;
    return (off_t)offset;
}
static void input_error(const char *format, ...)
{
    (void)format;
    ++diagnostics;
}
#endif
#define read input_read
#define lseek input_seek
#define zerr input_error
#include "input-upstream.inc"
#undef read
#undef lseek
#undef zerr

static void reset(void)
{
    offset = read_calls = store_calls = seek_calls = read_max = store_max = 0;
    short_limit = 0;
    error_at = SIZE_MAX;
    interrupt_once = stdin_input = diagnostics = 0;
    seekable = 1;
    shinbufreset();
}
static size_t consume(void)
{
    size_t seen = 0;
    int value;
    while ((value = shingetchar()) >= 0) {
        assert(seen < length && value == script[seen]);
        ++seen;
    }
    assert(!diagnostics);
    return seen;
}
int main(int argc, char **argv)
{
    assert(argc == 2);
    FILE *file = fopen(argv[1], "rb");
    assert(file && !fseek(file, 0, SEEK_END));
    long size = ftell(file);
    assert(size == 41089 && !fseek(file, 0, SEEK_SET));
    length = (size_t)size;
    script = malloc(length);
    assert(script && fread(script, 1, length, file) == length && !fclose(file));
    reset();
    assert(consume() == length && !errno && offset == length);
    fprintf(stderr,
            "named script bytes=%zu reads=%zu requested=%zu capped=%zu\n",
            length, read_calls, read_max, store_max);
    assert(read_calls <= (EXPECT_BUFFERED ? 12U : length + 1));
    assert(read_max == (EXPECT_BUFFERED ? 8192U : 1U));
    assert(store_max == (EXPECT_BUFFERED ? 4096U : 1U));
    assert(!seek_calls && store_calls == read_calls);
    assert(shingetchar() == -1 && offset == length && !errno);

    reset();
    interrupt_once = 1;
    assert(consume() == length && !errno);
    assert(read_calls == (EXPECT_BUFFERED ? 13U : length + 2));

    reset();
    error_at = EXPECT_BUFFERED ? 8192U : 2U;
    assert(consume() == error_at && errno == EIO);
    /* Legacy returns its already-read line prefix before retrying the error. */
    assert(offset == error_at && read_calls == (EXPECT_BUFFERED ? 3U : 4U));

    reset();
    short_limit = 7;
    assert(consume() == length && !errno);
    assert(read_calls == (EXPECT_BUFFERED ? (length + 6) / 7 + 1 : length + 1));

    /* Nonseekable stdin retains upstream line-at-a-time, byte-read semantics.
     */
    reset();
    stdin_input = 1;
    seekable = 0;
    assert(shingetchar() == script[0]);
    size_t first_line =
        (size_t)((unsigned char *)memchr(script, '\n', length) - script) + 1;
    assert(offset == first_line && read_calls == first_line && read_max == 1);
#ifdef USE_LSEEK
    assert(seek_calls == 1);
    /* Inactive for the closed profile: exercise upstream seekable-stdin rewind.
     */
    reset();
    stdin_input = 1;
    assert(shingetchar() == script[0]);
    assert(offset == first_line && read_calls == 1 && seek_calls == 2);
    assert(read_max == 8192 && store_max == 4096 && !diagnostics);
#else
    assert(!seek_calls);
#endif
    free(script);
    puts("ACTUAL_ZSH_SCRIPT_INPUT_AND_CAPPED_ADAPTER_PASS");
}
