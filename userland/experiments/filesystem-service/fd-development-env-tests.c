/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-hash-env.h"
#include <assert.h>
#include <string.h>

int main(void)
{
    char *arguments[] = {"/pkg/bytecount", "--decimal", NULL};
    char *environment[] = {
        "PATH=/pkg",    "LC_ALL=C",   "HOME=/home",   "PWD=/home", "ROOT=/pkg",
        "TMPDIR=/home", "TERM=vt100", "ZDOTDIR=/dev", "SHLVL=1",   NULL};
    unsigned char output[AEFD_TOOL_ARG_BYTES], before[AEFD_TOOL_ARG_BYTES];
    memset(output, 0xa5, sizeof output);
    assert(
        aefd_hash_arguments(output, "/pkg/bytecount", arguments, environment));
    assert(aefd_query_arguments_valid(output));
    assert(output[0] == 2 && output[2] == 6);
    char *make[] = {"/pkg/make", "--version", NULL, NULL};
#ifdef AEFD_DEVELOPMENT_MAKE
    assert(aefd_hash_arguments(output, "/pkg/make", make, environment));
    assert(output[0] == 2 && output[2] == 6);
    make[2] = "target";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[2] = NULL;
    make[1] = "-f";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[1] = "-f/home/Makefile";
    assert(aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[2] = "count-files";
    assert(aefd_hash_arguments(output, "/pkg/make", make, environment));
    assert(output[0] == 3);
    make[2] = "main.o";
#ifdef AEFD_DEVELOPMENT_CC
    assert(aefd_hash_arguments(output, "/pkg/make", make, environment));
#else
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
#endif
    make[2] = "libscan.a";
#ifdef AEFD_DEVELOPMENT_CC
    assert(aefd_hash_arguments(output, "/pkg/make", make, environment));
#else
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
#endif
    make[2] = "main.c";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[2] = "../main.o";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[2] = "X=changed";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[2] = "-j8";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    make[2] = NULL;
    make[1] = "--version";
    environment[6] = "MAKEFLAGS=-f/tmp/untrusted";
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
    environment[6] = "TERM=vt100";
#else
    assert(!aefd_hash_arguments(output, "/pkg/make", make, environment));
#endif
    char *wc[] = {"wc", "-l", NULL, NULL};
    assert(aefd_hash_arguments(output, "/pkg/wc", wc, environment));
    wc[0] = "/pkg/wc";
    assert(aefd_hash_arguments(output, "/pkg/wc", wc, environment));
    assert(!aefd_hash_arguments(output, "/pkg/bytecount", wc, environment));
    wc[2] = "/home/input";
    assert(!aefd_hash_arguments(output, "/pkg/wc", wc, environment));
    wc[2] = NULL;
    wc[1] = "-c";
    assert(!aefd_hash_arguments(output, "/pkg/wc", wc, environment));
    wc[1] = NULL;
    assert(!aefd_hash_arguments(output, "/pkg/wc", wc, environment));
    char *cc[] = {"/bin/cc", NULL, NULL};
    char *run[] = {"/bin/run", NULL, NULL};
#ifdef AEFD_DEVELOPMENT_CC
    assert(aefd_hash_arguments(output, "/bin/cc", cc, environment));
    assert(output[0] == 1 && output[2] == 6);
#else
    assert(!aefd_hash_arguments(output, "/bin/cc", cc, environment));
#endif
#if defined(AEFD_DEVELOPMENT_CC) && !defined(AEFD_MAKE_RECIPES)
    assert(aefd_hash_arguments(output, "/bin/run", run, environment));
#else
    assert(!aefd_hash_arguments(output, "/bin/run", run, environment));
#endif
    assert(!aefd_hash_arguments(output, "/bin/cc", run, environment));
    assert(!aefd_hash_arguments(output, "/bin/run", cc, environment));
    cc[1] = "-run";
    run[1] = "../app";
    assert(!aefd_hash_arguments(output, "/bin/cc", cc, environment));
    assert(!aefd_hash_arguments(output, "/bin/run", run, environment));
    char *units[] = {"/bin/cc", "main.c", "more.c", "api.h", NULL};
    char *named[] = {"/bin/run", "app", "--decimal", NULL};
#ifdef AEFD_DEVELOPMENT_CC
    assert(aefd_hash_arguments(output, "/bin/cc", units, environment));
    assert(output[0] == 4 && output[2] == 6);
    char *compile[] = {"/bin/cc", "-c", "main.c", "api.h", NULL};
    char *link[] = {"/bin/cc", "main.o", "more.o", NULL};
    assert(aefd_hash_arguments(output, "/bin/cc", compile, environment));
    assert(aefd_hash_arguments(output, "/bin/cc", link, environment));
    char *archive[] = {"/bin/cc", "-ar", "one.o", "two.o", "-o", "lib.a", NULL};
    char *app[] = {"/bin/cc", "main.o", "lib.a", "-o", "app", NULL};
    assert(aefd_hash_arguments(output, "/bin/cc", archive, environment));
    assert(aefd_hash_arguments(output, "/bin/cc", app, environment));
    char *project[] = {"/bin/cc", "-c", "src/main.c", "inc/api.h", "-o", "build/main.o", NULL};
    assert(aefd_hash_arguments(output, "/bin/cc", project, environment));
    project[5] = "build/../main.o";
    assert(!aefd_hash_arguments(output, "/bin/cc", project, environment));
    archive[2] = "one.a";
    assert(!aefd_hash_arguments(output, "/bin/cc", archive, environment));
    archive[2] = "12345678901234.o";
    assert(!aefd_hash_arguments(output, "/bin/cc", archive, environment));
    archive[1] = "-c";
    archive[2] = "main.c";
    archive[3] = "api.h";
    assert(!aefd_hash_arguments(output, "/bin/cc", archive, environment));
    archive[5] = "main.o";
    assert(aefd_hash_arguments(output, "/bin/cc", archive, environment));
    const char *denied_outputs[] = {"Makefile", ".config", "a.c", "a.h", "a.o", "a.a", "-o", "../app", "obj/Makefile", "obj/.file", "a/b/c", ""};
    for (unsigned i = 0; i < sizeof denied_outputs / sizeof *denied_outputs; ++i) {
        app[4] = (char *)denied_outputs[i];
        assert(!aefd_hash_arguments(output, "/bin/cc", app, environment));
    }
    app[4] = "app";
    app[1] = "one.a";
    assert(!aefd_hash_arguments(output, "/bin/cc", app, environment));
    app[1] = "main.c";
    assert(!aefd_hash_arguments(output, "/bin/cc", app, environment));
    compile[3] = "two.c";
    assert(!aefd_hash_arguments(output, "/bin/cc", compile, environment));
    compile[2] = "a.o";
    compile[3] = NULL;
    assert(!aefd_hash_arguments(output, "/bin/cc", compile, environment));
    link[2] = "main.o";
    assert(!aefd_hash_arguments(output, "/bin/cc", link, environment));
    const char *bad[] = {"", "/home/more.c", "dir/sub/x.c", "dir//x.c", "dir/../x.c", "main.c", "a..c", ".b.c", "-b.c", "foo.o"};
    for (unsigned i = 0; i < sizeof bad / sizeof *bad; ++i) {
        units[2] = (char *)bad[i];
        assert(!aefd_hash_arguments(output, "/bin/cc", units, environment));
    }
#else
    assert(!aefd_hash_arguments(output, "/bin/cc", units, environment));
#endif
#if defined(AEFD_DEVELOPMENT_CC) && !defined(AEFD_MAKE_RECIPES)
    assert(aefd_hash_arguments(output, "/bin/run", named, environment));
    named[1] = "@freq-1";
    assert(aefd_hash_arguments(output, "/bin/run", named, environment));
    named[1] = "@../freq";
    assert(!aefd_hash_arguments(output, "/bin/run", named, environment));
    named[1] = "@";
    assert(!aefd_hash_arguments(output, "/bin/run", named, environment));
#else
    assert(!aefd_hash_arguments(output, "/bin/run", named, environment));
#endif
    char *read_run[] = {"/bin/run", "--read", "data/input.deflate", "@puff", "data/input.deflate", NULL};
#if defined(AEFD_DEVELOPMENT_CC) && !defined(AEFD_MAKE_RECIPES)
    assert(aefd_hash_arguments(output, "/bin/run", read_run, environment));
    assert(output[0] == 5 && output[2] == 6);
    read_run[3] = "build/puff";
    assert(aefd_hash_arguments(output, "/bin/run", read_run, environment));
    const char *bad_reads[] = {"", "/home/input", "/dev/pkg/list", "../input", "./input", "a/b/c", "a//b", "a/../b", ".hidden", "-input"};
    for (unsigned i = 0; i < sizeof bad_reads / sizeof *bad_reads; ++i) {
        read_run[2] = (char *)bad_reads[i];
        assert(!aefd_hash_arguments(output, "/bin/run", read_run, environment));
    }
    read_run[2] = "Makefile";
    assert(aefd_hash_arguments(output, "/bin/run", read_run, environment));
    read_run[3] = "@../puff";
    assert(!aefd_hash_arguments(output, "/bin/run", read_run, environment));
    read_run[3] = NULL;
    assert(!aefd_hash_arguments(output, "/bin/run", read_run, environment));
    read_run[2] = NULL;
    assert(!aefd_hash_arguments(output, "/bin/run", read_run, environment));
    char *limit[] = {"/bin/run", "--read", "input", "puff", "1", "2", "3", "4", "5", NULL, NULL};
    assert(aefd_hash_arguments(output, "/bin/run", limit, environment));
    limit[9] = "6";
    assert(!aefd_hash_arguments(output, "/bin/run", limit, environment));
    limit[9] = NULL;
    limit[4] = "";
    assert(!aefd_hash_arguments(output, "/bin/run", limit, environment));
    char *multi[] = {"/bin/run", "--read=left,right", "--create=only-left,only-right,common", "@comm", "left", "right", "only-left", "only-right", "common", NULL};
    assert(aefd_hash_arguments(output, "/bin/run", multi, environment));
    assert(output[0] == 9 && output[2] == 6);
    const char *bad_lists[] = {"--read=", "--read=left,", "--read=,right", "--read=left,,right", "--read=left,right,third", "--read=left,left", "--read=../left", "--read=/home/left", "--read=a/b/c", "--read=.left"};
    for (unsigned i = 0; i < sizeof bad_lists / sizeof *bad_lists; ++i) {
        multi[1] = (char *)bad_lists[i];
        assert(!aefd_hash_arguments(output, "/bin/run", multi, environment));
    }
    multi[1] = "--read=left,right";
    const char *bad_creates[] = {"--create=", "--create=a,", "--create=a,,b", "--create=a,b,c,d", "--create=a,a", "--create=left", "--create=a,right", "--read=other", "--create=../out"};
    for (unsigned i = 0; i < sizeof bad_creates / sizeof *bad_creates; ++i) {
        multi[2] = (char *)bad_creates[i];
        assert(!aefd_hash_arguments(output, "/bin/run", multi, environment));
    }
    multi[1] = "--create=out"; multi[2] = "--read=left";
    assert(!aefd_hash_arguments(output, "/bin/run", multi, environment));
    char *read_only[] = {"/bin/run", "--read=src/left,src/right", "comm", "--create=arg", NULL};
    char *create_only[] = {"/bin/run", "--create=out/left,out/right,out/common", "@comm", NULL};
    assert(aefd_hash_arguments(output, "/bin/run", read_only, environment));
    assert(aefd_hash_arguments(output, "/bin/run", create_only, environment));
    read_only[2] = NULL;
    assert(!aefd_hash_arguments(output, "/bin/run", read_only, environment));
    named[1] = "app";
    named[2] = "--read";
    assert(aefd_hash_arguments(output, "/bin/run", named, environment));
    named[2] = "";
    assert(aefd_hash_arguments(output, "/bin/run", named, environment));
    named[1] = "";
    assert(!aefd_hash_arguments(output, "/bin/run", named, environment));
#else
    assert(!aefd_hash_arguments(output, "/bin/run", read_run, environment));
#endif
    char *cut[] = {"cut", "-f3", NULL, NULL};
#ifdef AEFD_DEVELOPMENT_CC
    assert(!aefd_hash_arguments(output, "/pkg/cut", cut, environment));
#else
    assert(aefd_hash_arguments(output, "/pkg/cut", cut, environment));
    cut[0] = "/pkg/cut";
    assert(aefd_hash_arguments(output, "/pkg/cut", cut, environment));
    assert(!aefd_hash_arguments(output, "/pkg/grep", cut, environment));
    cut[2] = "/home/input";
    assert(!aefd_hash_arguments(output, "/pkg/cut", cut, environment));
    cut[2] = NULL;
    cut[1] = "-f2";
    assert(!aefd_hash_arguments(output, "/pkg/cut", cut, environment));
    char *grep[] = {"grep", "GENERATE_STDIO_H_FALSE\"]=\"\"", NULL, NULL};
    assert(aefd_hash_arguments(output, "/pkg/grep", grep, environment));
    grep[0] = "/pkg/grep";
    assert(aefd_hash_arguments(output, "/pkg/grep", grep, environment));
    grep[0] = "cut";
    assert(!aefd_hash_arguments(output, "/pkg/grep", grep, environment));
    grep[0] = "grep";
    grep[1] = "-q";
    assert(!aefd_hash_arguments(output, "/pkg/grep", grep, environment));
    grep[1] = "GENERATE_STDIO_H_FALSE\"]=\"\"";
    grep[2] = "/home/input";
    assert(!aefd_hash_arguments(output, "/pkg/grep", grep, environment));
#endif
    memcpy(before, output, sizeof output);
    const char *denied[] = {"/home/bytecount", "/pm/bin/sh", "/pkg/candidate",
                            "/pkg/../bytecount"};
    for (unsigned i = 0; i < sizeof denied / sizeof *denied; ++i) {
        assert(!aefd_hash_arguments(output, denied[i], arguments, environment));
        assert(!memcmp(output, before, sizeof output));
    }
    arguments[1] = "--unknown";
    assert(
        !aefd_hash_arguments(output, "/pkg/bytecount", arguments, environment));
    arguments[1] = "--decimal";
    arguments[0] = "bytecount";
    assert(
        aefd_hash_arguments(output, "/pkg/bytecount", arguments, environment));
    for (unsigned i = 0; i < 6; ++i) {
        char *saved = environment[i];
        environment[i] = "UNRELATED=value";
        assert(!aefd_hash_arguments(output, "/pkg/bytecount", arguments,
                                    environment));
        environment[i] = saved;
    }
    environment[6] = "PATH=/pkg";
    assert(
        !aefd_hash_arguments(output, "/pkg/bytecount", arguments, environment));
    environment[6] = "TERM=vt100";
    environment[3] = "PWD=/pkg";
    assert(
        !aefd_hash_arguments(output, "/pkg/bytecount", arguments, environment));
    return 0;
}
