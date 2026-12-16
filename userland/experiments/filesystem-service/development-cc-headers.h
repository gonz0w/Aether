/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_DEVELOPMENT_CC_HEADERS_H
#define AETHER_DEVELOPMENT_CC_HEADERS_H
#include <errno.h>
#include <fcntl.h>
#include <stddef.h>
#include <string.h>
#include <unistd.h>

/* These declarations describe the x86-64 LP64 subset exported by the sealed
 * Aether runner. Includes are read through this private memory table. */
struct aether_cc_header { const char *name, *bytes; size_t size; };
#define AECC_HEADER(name, text) {name, text, sizeof(text) - 1}
static const struct aether_cc_header aether_cc_headers[] = {
    AECC_HEADER("stddef.h", "#ifndef _AECC_STDDEF_H\n#define _AECC_STDDEF_H\ntypedef unsigned long size_t;\ntypedef long ptrdiff_t;\n#define NULL ((void *)0)\n#define offsetof(t,m) __builtin_offsetof(t,m)\n#endif\n"),
    AECC_HEADER("stdint.h", "#ifndef _AECC_STDINT_H\n#define _AECC_STDINT_H\ntypedef signed char int8_t;\ntypedef unsigned char uint8_t;\ntypedef short int16_t;\ntypedef unsigned short uint16_t;\ntypedef int int32_t;\ntypedef unsigned int uint32_t;\ntypedef long int64_t;\ntypedef unsigned long uint64_t;\ntypedef long intptr_t;\ntypedef unsigned long uintptr_t;\n#define INT8_MAX 127\n#define UINT8_MAX 255U\n#define INT16_MAX 32767\n#define UINT16_MAX 65535U\n#define INT32_MAX 2147483647\n#define UINT32_MAX 4294967295U\n#define INT64_MAX 9223372036854775807L\n#define UINT64_MAX 18446744073709551615UL\n#define SIZE_MAX UINT64_MAX\n#define INT64_C(x) x##L\n#define UINT64_C(x) x##UL\n#define INT32_C(x) x\n#define UINT32_C(x) x##U\n#endif\n"),
    AECC_HEADER("stdbool.h", "#ifndef _AECC_STDBOOL_H\n#define _AECC_STDBOOL_H\n#define bool _Bool\n#define true 1\n#define false 0\n#define __bool_true_false_are_defined 1\n#endif\n"),
    AECC_HEADER("limits.h", "#ifndef _AECC_LIMITS_H\n#define _AECC_LIMITS_H\n#define CHAR_BIT 8\n#define SCHAR_MIN (-128)\n#define SCHAR_MAX 127\n#define UCHAR_MAX 255\n#define CHAR_MIN SCHAR_MIN\n#define CHAR_MAX SCHAR_MAX\n#define SHRT_MIN (-32767-1)\n#define SHRT_MAX 32767\n#define USHRT_MAX 65535\n#define INT_MIN (-2147483647-1)\n#define INT_MAX 2147483647\n#define UINT_MAX 4294967295U\n#define LONG_MIN (-9223372036854775807L-1)\n#define LONG_MAX 9223372036854775807L\n#define ULONG_MAX 18446744073709551615UL\n#define LLONG_MIN (-9223372036854775807LL-1)\n#define LLONG_MAX 9223372036854775807LL\n#define ULLONG_MAX 18446744073709551615ULL\n#endif\n"),
    AECC_HEADER("errno.h", "#ifndef _AECC_ERRNO_H\n#define _AECC_ERRNO_H\nint *__errno_location(void);\n#define errno (*__errno_location())\n#define EPERM 1\n#define ENOENT 2\n#define EINTR 4\n#define EIO 5\n#define EBADF 9\n#define ENOMEM 12\n#define EACCES 13\n#define EINVAL 22\n#define ERANGE 34\n#endif\n"),
    AECC_HEADER("unistd.h", "#ifndef _AECC_UNISTD_H\n#define _AECC_UNISTD_H\n#include <stddef.h>\ntypedef long ssize_t;\n#define STDIN_FILENO 0\n#define STDOUT_FILENO 1\n#define STDERR_FILENO 2\nssize_t read(int,void *,size_t);\nssize_t write(int,const void *,size_t);\nint close(int);\n#endif\n"),
    AECC_HEADER("stdlib.h", "#ifndef _AECC_STDLIB_H\n#define _AECC_STDLIB_H\n#include <stddef.h>\n#define EXIT_SUCCESS 0\n#define EXIT_FAILURE 1\nchar *getenv(const char *);\nvoid *malloc(size_t);\nvoid free(void *);\nvoid *calloc(size_t,size_t);\nvoid *realloc(void *,size_t);\nint atoi(const char *);\nlong strtol(const char *,char **,int);\n#endif\n"),
    AECC_HEADER("string.h", "#ifndef _AECC_STRING_H\n#define _AECC_STRING_H\n#include <stddef.h>\nint strcmp(const char *,const char *);\nint strncmp(const char *,const char *,size_t);\nsize_t strlen(const char *);\nvoid *memcpy(void *,const void *,size_t);\nvoid *memmove(void *,const void *,size_t);\nvoid *memset(void *,int,size_t);\nint memcmp(const void *,const void *,size_t);\nchar *strchr(const char *,int);\nvoid *memchr(const void *,int,size_t);\nchar *strrchr(const char *,int);\nchar *strstr(const char *,const char *);\nchar *strcpy(char *,const char *);\nchar *strncpy(char *,const char *,size_t);\n#endif\n"),
    AECC_HEADER("stdio.h", "#ifndef _AECC_STDIO_H\n#define _AECC_STDIO_H\n#include <stddef.h>\n#define EOF (-1)\nint puts(const char *);\nint putchar(int);\nint getchar(void);\ntypedef struct _IO_FILE FILE;\nFILE *__aether_stdin(void);\nFILE *__aether_stdout(void);\nFILE *__aether_stderr(void);\n#define stdin (__aether_stdin())\n#define stdout (__aether_stdout())\n#define stderr (__aether_stderr())\nsize_t fread(void *,size_t,size_t,FILE *);\nsize_t fwrite(const void *,size_t,size_t,FILE *);\nFILE *fopen(const char *,const char *);\nint fclose(FILE *);\n#define SEEK_SET 0\n#define SEEK_CUR 1\n#define SEEK_END 2\nint fseek(FILE *,long,int);\nlong ftell(FILE *);\ntypedef long ssize_t;\nssize_t getline(char **,size_t *,FILE *);\nint ferror(FILE *);\nint feof(FILE *);\nint fflush(FILE *);\nint fgetc(FILE *);\nint fputc(int,FILE *);\nchar *fgets(char *,int,FILE *);\nint fputs(const char *,FILE *);\nint printf(const char *,...);\nint fprintf(FILE *,const char *,...);\nint snprintf(char *,size_t,const char *,...);\nint sscanf(const char *,const char *,...);\n#endif\n"),
    AECC_HEADER("setjmp.h", "#ifndef _AECC_SETJMP_H\n#define _AECC_SETJMP_H\ntypedef struct __jmp_buf_tag { unsigned long __jb[8]; unsigned long __fl; unsigned long __ss[16]; } jmp_buf[1];\nint setjmp(jmp_buf) __attribute__((returns_twice));\n_Noreturn void longjmp(jmp_buf,int);\n#define setjmp setjmp\n#endif\n"),
    AECC_HEADER("ctype.h", "#ifndef _AECC_CTYPE_H\n#define _AECC_CTYPE_H\nint isalnum(int);\nint isalpha(int);\nint isblank(int);\nint iscntrl(int);\nint isdigit(int);\nint isgraph(int);\nint islower(int);\nint isprint(int);\nint ispunct(int);\nint isspace(int);\nint isupper(int);\nint isxdigit(int);\nint tolower(int);\nint toupper(int);\n#endif\n"),
};
#undef AECC_HEADER

#define AETHER_CC_SOURCES 8U
struct aether_cc_source { char name[64]; const char *bytes; size_t size; };
static struct aether_cc_source aether_cc_sources[AETHER_CC_SOURCES];
static unsigned aether_cc_source_count;
struct aether_cc_include { const char *bytes; size_t size, at; };
static struct aether_cc_include aether_cc_includes[16];

#include "development-cc-arguments.h"

static int aether_cc_include_open(const char *path, int flags, ...)
{
    if (flags != O_RDONLY) { errno = EACCES; return -1; }
    const char *name = path;
    static const char prefix[] = "/aether/include/";
    if (!strncmp(path, prefix, sizeof prefix - 1)) name += sizeof prefix - 1;
    if (!aecc_leaf(name, strlen(name))) { errno = EACCES; return -1; }
    const char *bytes = NULL;
    size_t size = 0;
    for (unsigned i = 0; i < sizeof aether_cc_headers / sizeof *aether_cc_headers; ++i)
        if (!strcmp(name, aether_cc_headers[i].name)) {
            bytes = aether_cc_headers[i].bytes; size = aether_cc_headers[i].size; break;
        }
    if (!bytes) for (unsigned i = 0; i < aether_cc_source_count; ++i)
        if (!strcmp(name, aether_cc_sources[i].name) && name[strlen(name) - 1] == 'h') {
            bytes = aether_cc_sources[i].bytes; size = aether_cc_sources[i].size; break;
        }
    if (!bytes) { errno = ENOENT; return -1; }
    for (unsigned i = 0; i < sizeof aether_cc_includes / sizeof *aether_cc_includes; ++i)
        if (!aether_cc_includes[i].bytes) {
            aether_cc_includes[i] = (struct aether_cc_include){bytes, size, 0};
            return 1000 + (int)i;
        }
    errno = EMFILE;
    return -1;
}

static ssize_t aether_cc_include_read(int fd, void *out, size_t size)
{
    if (fd < 1000 || fd >= 1016 || !aether_cc_includes[fd - 1000].bytes) {
        /* TinyCC special-cases the filename "-" as descriptor zero. Fail its
         * active compilation instead of treating an unknown input as EOF. */
        _tcc_error("include input is not in the source set");
    }
    struct aether_cc_include *input = &aether_cc_includes[fd - 1000];
    size_t available = input->size - input->at;
    if (size > available) size = available;
    memcpy(out, input->bytes + input->at, size);
    input->at += size;
    return (ssize_t)size;
}

static int aether_cc_include_close(int fd)
{
    if (fd < 1000 || fd >= 1016 || !aether_cc_includes[fd - 1000].bytes) {
        errno = EBADF; return -1;
    }
    aether_cc_includes[fd - 1000] = (struct aether_cc_include){0};
    return 0;
}
#endif
