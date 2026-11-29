/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual old/new command routines with controlled filesystem and exec leaves.
 */
#include <assert.h>
#include <errno.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#undef PATH_MAX
#define PATH_MAX 4096
#define MAXCMDLEN (PATH_MAX * 4)
#define HASHED 1
#define HASHCMDS 0
#define HASHDIRS 1
#define PATHDIRS 2
#define isset(option) options[option]
#define unset(option) (!options[option])
#define mod_export
typedef void *LinkList;
typedef struct command *Cmdnam;
struct command {
    struct {
        int flags;
        char *nam;
    } node;
    union {
        char *cmd;
        char **name;
    } u;
};
struct table {
    Cmdnam (*getnode)(struct table *, char *);
    void (*addnode)(struct table *, char *, Cmdnam);
};
static int options[3], nested, recurse, errors, hashdirs, missing_handler;
static char **path, **pathchecked, *accepted, *default_result;
static Cmdnam cached;
static void *allocations[32], *copies[32];
static size_t sizes[32], live, peak, copy_count;
static unsigned probes, executions, execute_success;
static uint64_t trace;
static int exit_status;
static jmp_buf exiting;
char *findcmd(char *, int, int);
Cmdnam hashcmd(char *, char **);
static void record(const char *text)
{
    for (; *text; ++text)
        trace = (trace ^ (unsigned char)*text) * UINT64_C(1099511628211);
    trace = (trace ^ 255) * UINT64_C(1099511628211);
}
static __attribute__((unused)) void *zalloc(size_t size)
{
    for (unsigned i = 0; i < 32; ++i)
        if (!allocations[i]) {
            void *p = malloc(size);
            assert(p);
            allocations[i] = p;
            sizes[i] = size;
            live += size;
            if (live > peak)
                peak = live;
            errno = ENOBUFS;
            return p;
        }
    abort();
}
static __attribute__((unused)) void zfree(void *pointer, int size)
{
    for (unsigned i = 0; i < 32; ++i)
        if (allocations[i] == pointer) {
            assert(sizes[i] == (size_t)size && live >= sizes[i]);
            live -= sizes[i];
            memset(pointer, 0xdd, sizes[i]);
            free(pointer);
            allocations[i] = NULL;
            errno = ERANGE;
            return;
        }
    abort();
}
static char *copy(const char *text)
{
    assert(copy_count < 32);
    char *p = malloc(strlen(text) + 1);
    assert(p);
    strcpy(p, text);
    copies[copy_count++] = p;
    return p;
}
static char *dupstring(char *text) { return copy(text); }
static char *ztrdup(char *text) { return copy(text); }
static void *zshcalloc(size_t size) { return calloc(1, size); }
static size_t ztrlen(char *text) { return strlen(text); }
static void struncpy(char **out, char *text, size_t size)
{
    size_t n = strlen(text);
    if (n > size)
        n = size;
    memcpy(*out, text, n);
    *out += n;
    **out = 0;
}
static Cmdnam getnode(struct table *table, char *name)
{
    (void)table;
    return cached && !strcmp(cached->node.nam, name) ? cached : NULL;
}
static void addnode(struct table *table, char *name, Cmdnam command)
{
    (void)table;
    assert(!cached);
    command->node.nam = name;
    cached = command;
}
static struct table command_table = {getnode, addnode},
                    *cmdnamtab = &command_table;
static int iscom(char *name)
{
    ++probes;
    record(name);
    if (nested && !recurse) {
        recurse = 1;
        char *inner = findcmd("inner", 1, 1);
        assert(inner && !strcmp(inner, "/pkg/bin/inner"));
        recurse = 0;
    }
    errno = accepted && !strcmp(name, accepted) ? EALREADY : ENOENT;
    return accepted && !strcmp(name, accepted);
}
static void hashdir(char **entry)
{
    assert(entry);
    ++hashdirs;
}
static char *search_defpath(char *name, char *out, size_t size)
{
    const char *value = recurse ? "/pkg/bin/inner" : default_result;
    (void)name;
    if (!value || strlen(value) >= size)
        return NULL;
    strcpy(out, value);
    return out;
}
static int commandnotfound(char *name, LinkList args)
{
    (void)name;
    (void)args;
    errno = EINTR;
    return missing_handler;
}
static int isgooderr(int error, char *directory)
{
    assert(directory);
    return error != ENOENT;
}
static void zerr(const char *format, ...)
{
    assert(format);
    ++errors;
    errno = EDOM;
}
static _Noreturn void test_exit(int status)
{
    exit_status = status;
    longjmp(exiting, 1);
}
static _Noreturn void _realexit(void) { test_exit(70); }
static int zexecve(char *name, char **argv, char **environment)
{
    (void)environment;
    assert(argv && !strcmp(argv[0], "sha256sum") &&
           !strcmp(argv[1], "/pkg/input"));
    ++executions;
    record(name);
    if (execute_success && executions == execute_success)
        test_exit(
            777); /* Native exec replaces this complete old address space. */
    errno = EACCES;
    return executions == 1 ? ENOENT : EACCES;
}
#define _exit test_exit
#define RET_IF_COM(X)                                                          \
    {                                                                          \
        if (iscom(X))                                                          \
            return docopy ? dupstring(X) : arg0;                               \
    }
#include "command-derived.inc"
#undef _exit

static void reset(char **paths)
{
    assert(!live);
    free(cached);
    cached = NULL;
    for (size_t i = 0; i < copy_count; ++i)
        free(copies[i]);
    copy_count = 0;
    memset(options, 0, sizeof options);
    path = pathchecked = paths;
    accepted = default_result = NULL;
    nested = recurse = errors = hashdirs = 0;
    missing_handler = 1;
    probes = executions = execute_success = 0;
    trace = UINT64_C(1469598103934665603);
    errno = EBUSY;
}
static void lookup(const char *label, char *name, int docopy, int default_path)
{
    char *result = findcmd(name, docopy, default_path);
    assert(!live);
    if (result && docopy)
        assert(result != name &&
               !strcmp(result, accepted ? accepted : default_result));
    if (result && !docopy)
        assert(result == name);
    printf("%s found=%d errno=%d probes=%u trace=%llu dirs=%d\n", label,
           !!result, errno, probes, (unsigned long long)trace, hashdirs);
}
static void direct_hash(const char *label, char *name)
{
    Cmdnam result = hashcmd(name, path);
    assert(!live);
    if (result)
        assert(result->u.name && !strcmp(*result->u.name, "/pkg/bin"));
    printf("%s found=%d errno=%d probes=%u trace=%llu\n", label, !!result,
           errno, probes, (unsigned long long)trace);
}
static void execution(const char *label, int default_path)
{
    char *args[] = {"sha256sum", "/pkg/input", NULL};
    if (!setjmp(exiting)) {
        execute_path(NULL, default_path, args[0], args, NULL);
        abort();
    }
    if (exit_status == 777) {
#ifdef NEW_COMMAND_SCRATCH
        assert(live == 2 * MAXCMDLEN);
#else
        assert(!live);
#endif
        for (unsigned i = 0; i < 32; ++i)
            if (allocations[i]) {
                free(allocations[i]);
                allocations[i] = NULL;
            }
        live = 0; /* Model disposal by successful native replacement, not a
                     return. */
    } else
        assert(!live);
    printf("%s status=%d errno=%d execs=%u trace=%llu errors=%d\n", label,
           exit_status, errno, executions, (unsigned long long)trace, errors);
}
int main(void)
{
    char *paths[] = {"relative", "/missing", "/pkg/bin", NULL};
    char *absolute[] = {"/pkg/bin", NULL};
    char *empty[] = {NULL};
    char *long_name = malloc(MAXCMDLEN + 2), *long_path = malloc(MAXCMDLEN + 2);
    assert(long_name && long_path);
    memset(long_name, 'x', MAXCMDLEN + 1);
    long_name[MAXCMDLEN + 1] = 0;
    memset(long_path, '/', MAXCMDLEN + 1);
    long_path[MAXCMDLEN + 1] = 0;
    char *oversized[] = {long_path, NULL};
    for (int docopy = 0; docopy < 2; ++docopy) {
        reset(paths);
        options[HASHCMDS] = options[HASHDIRS] = 1;
        accepted = "/pkg/bin/sha256sum";
        lookup(docopy ? "nested-copy" : "nested-borrow", "sha256sum", docopy,
               0);
        reset(paths);
        accepted = "relative/sha256sum";
        lookup(docopy ? "relative-copy" : "relative-borrow", "sha256sum",
               docopy, 0);
        reset(empty);
        default_result = "/pkg/bin/sha256sum";
        lookup(docopy ? "default-copy" : "default-borrow", "sha256sum", docopy,
               1);
    }
    reset(paths);
    options[HASHCMDS] = 1;
    nested = 1;
    accepted = "/pkg/bin/sha256sum";
    lookup("reentrant", "sha256sum", 1, 0);
    reset(paths);
    lookup("missing", "missing", 1, 0);
    reset(paths);
    lookup("invalid-absolute", "/missing", 1, 0);
    reset(paths);
    lookup("invalid-dot", "./missing", 1, 0);
    reset(paths);
    lookup("invalid-parent", "../missing", 1, 0);
    reset(paths);
    lookup("long-command", long_name, 1, 0);
    reset(oversized);
    lookup("long-path", "sha256sum", 1, 0);
    long_name[PATH_MAX - 1] = 0;
    reset(paths);
    lookup("pathmax-minus-one", long_name, 0, 0);
    long_name[PATH_MAX - 1] = 'x';
    long_name[PATH_MAX] = 0;
    reset(paths);
    lookup("pathmax", long_name, 0, 0);
    long_name[PATH_MAX] = 'x';
    reset(paths);
    direct_hash("hash-absolute", "/pkg/bin/sha256sum");
    reset(paths);
    direct_hash("hash-dot", "./sha256sum");
    reset(paths);
    direct_hash("hash-parent", "../sha256sum");
    reset(paths);
    direct_hash("hash-too-long", long_name);
    reset(paths);
    direct_hash("hash-missing", "missing");
    reset(paths);
    accepted = "/pkg/bin/sha256sum";
    direct_hash("hash-success", "sha256sum");
    reset(empty);
    lookup("default-missing", "missing", 1, 1);
    reset(paths);
    cached = zshcalloc(sizeof *cached);
    cached->node.nam = "sha256sum";
    cached->node.flags = HASHED;
    cached->u.cmd = "/pkg/bin/sha256sum";
    accepted = cached->u.cmd;
    lookup("hashed-copy", "sha256sum", 1, 0);
    reset(paths);
    cached = zshcalloc(sizeof *cached);
    cached->node.nam = "sha256sum";
    cached->node.flags = HASHED;
    cached->u.cmd = long_path;
    lookup("hashed-overlong", "sha256sum", 1, 0);
    reset(absolute);
    execution("exec-refused", 0);
    reset(paths);
    execute_success = 3;
    execution("exec-fallback-commit", 0);
    reset(paths);
    execution("exec-fallback-refused", 0);
    reset(paths);
    cached = zshcalloc(sizeof *cached);
    cached->node.nam = "sha256sum";
    cached->u.name = path + 2;
    execution("exec-cached-relative", 0);
    reset(paths);
    cached = zshcalloc(sizeof *cached);
    cached->node.nam = "sha256sum";
    cached->node.flags = HASHED;
    cached->u.cmd = "/pkg/bin/sha256sum";
    execution("exec-hashed-refused", 0);
    reset(paths);
    cached = zshcalloc(sizeof *cached);
    cached->node.nam = "sha256sum";
    cached->node.flags = HASHED;
    cached->u.cmd = "/pkg/bin/sha256sum";
    execute_success = 1;
    execution("exec-hashed-commit", 0);
    reset(absolute);
    cached = zshcalloc(sizeof *cached);
    cached->node.nam = "sha256sum";
    cached->node.flags = HASHED;
    cached->u.cmd = long_path;
    execution("exec-hashed-overlong", 0);
    reset(empty);
    execution("exec-missing", 0);
    reset(empty);
    missing_handler = 0;
    execution("exec-handler", 0);
    reset(empty);
    execution("exec-default-missing", 1);
    reset(empty);
    missing_handler = 0;
    execution("exec-default-handler", 1);
    reset(empty);
    default_result = "/pkg/bin/sha256sum";
    execution("exec-default-refused", 1);
    reset(paths);
    default_result = "/missing/sha256sum";
    execution("exec-default-fallback", 1);
    reset(empty);
    default_result = "/pkg/bin/sha256sum";
    execute_success = 1;
    execution("exec-default-commit", 1);
    reset(empty);
    free(long_name);
    free(long_path);
    fprintf(stderr, "ACTUAL_COMMAND_SCRATCH_PASS peak=%zu live=%zu\n", peak,
            live);
}
