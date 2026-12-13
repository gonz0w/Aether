/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual package wrapper with controlled authenticated startup/ready leaves. */
#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <setjmp.h>
#include <stdio.h>
#include <string.h>
#ifndef AEFD_ENTRY_SOURCE
#define AEFD_ENTRY_SOURCE "fd-zsh-external.c"
#endif
#include AEFD_ENTRY_SOURCE
static jmp_buf returned;
static unsigned slot, role, admission_error, not_live, ready_error;
static unsigned admitted, ready_calls, main_calls, checked;
static int result;
static int64_t native_call(void *opaque, uint64_t op, uint64_t a, uint64_t b,
                           uint64_t c, uint64_t d)
{
    assert(!opaque && op == 0x20004 && !a && !b && !c && !d);
    ++ready_calls;
    return ready_error ? -5 : 0;
}
int64_t aefd_startup_native(struct aefd_startup *b)
{
    ++admitted;
    b->phase = 2;
    b->identity.slot = slot;
    b->hash_role = role;
    b->context.state = 1;
    b->context.session.initialized = 1;
    b->context.client.live = !not_live;
    b->context.native.call = native_call;
    return admission_error ? -5 : 0;
}
int64_t aefd_native_enter(struct aefd_native *n) { n->active = 1; return 0; }
void aefd_native_leave(struct aefd_native *n) { n->active = 0; }
void aefd_client_abort(struct aefd_client *c) { c->live = 0; }
int __real_main(int argc, char **argv)
{
    assert(argc > 0 && argv && ready_calls == 1 && !ready_error);
    ++main_calls;
    return 17;
}
_Noreturn void __real__exit(int status) { result = status; longjmp(returned, 1); }
_Noreturn void __wrap__exit(int status) { __real__exit(status); }
static void check(int argc, char **argv, int allow)
{
    memset(&process, 0, sizeof process);
    entry_fresh = 1;
    admitted = ready_calls = main_calls = 0;
    if (!setjmp(returned)) __wrap_main(argc, argv);
    assert(result == (allow ? 17 : 143));
    assert(main_calls == (unsigned)allow);
    assert(ready_calls == (unsigned)(allow || ready_error));
    ++checked;
}
static void form(unsigned identity, int argc, char **argv, int allow)
{
    slot = identity; role = 1;
    check(argc, argv, allow);
    if (!allow) return;
#ifdef AEFD_PACKAGE_IMPORT
    slot = 0; check(argc, argv, 0);
    slot = AEFD_PEER_COUNT + 1; check(argc, argv, 0);
    slot = identity;
#endif
    for (int i = 0; i < argc; ++i) {
        char *saved = argv[i];
        argv[i] = NULL;
        check(argc, argv, 0);
        argv[i] = saved;
#ifdef AEFD_PACKAGE_IMPORT
        if (i != 3 || strcmp(argv[1], "/pm/mk/verify-metadata.sh") || strcmp(argv[2], "hash-file")) {
            argv[i] = "tampered";
            check(argc, argv, 0);
            argv[i] = saved;
        }
#endif
    }
    if (argc < 3 || (strcmp(argv[2], "_scan") && strcmp(argv[2], "_manifest-rows")))
        check(argc - 1, argv, 0);
    argv[argc] = "extra";
    check(argc, argv, 0);
    check(argc + 1, argv, 0);
    argv[argc] = NULL;
    role = 2; check(argc, argv, 0); role = 1;
    admission_error = 1; check(argc, argv, 0); admission_error = 0;
    not_live = 1; check(argc, argv, 0); not_live = 0;
    ready_error = 1; check(argc, argv, 0); ready_error = 0;
}
#define FORM(id, allow, ...) do { char *v[] = {__VA_ARGS__, NULL, NULL}; \
    form(id, (int)(sizeof(v) / sizeof(*v)) - 2, v, allow); } while (0)
int main(void)
{
    slot = role = 1;
#ifdef AEFD_ENTRY_REPRO
    FORM(1, 1, "sh", "/pm/mk/binary.sh", "native-import", "/pkg", "/bundle",
         "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
         "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210");
#else
    check(0, NULL, 0);
    check(21, NULL, 0);
#ifdef AEFD_PACKAGE_QUERY
    FORM(1, 1, "sh", "/pm/mk/state.sh", "list", "/pkg");
    FORM(1, 1, "/pm/bin/sh", "/pm/mk/state.sh", "files", "/pkg", "bytecount");
    FORM(2, 1, "sh", "/pm/mk/check-root.sh", "state");
    FORM(2, 1, "sh", "/pm/mk/verify-metadata.sh", "hash-file", "/tmp/pkg-mgr-state.Abc123/database");
#ifdef AEFD_PACKAGE_IMPORT
#define IMPORT 1
#else
#define IMPORT 0
#endif
    FORM(1, IMPORT, "sh", "/pm/mk/binary.sh", "native-import", "/pkg", "/bundle",
         "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
         "fedcba9876543210fedcba9876543210fedcba9876543210fedcba9876543210");
    FORM(1, IMPORT, "sh", "/pm/mk/state.sh", "verify", "/pkg");
    FORM(1, IMPORT, "sh", "-c", "/pkg/stage/bytecount/usr/local/bin/bytecount --decimal < /pkg/input > /pkg/output; exit $?");
    FORM(1, 0, "sh", "-c", "/pkg/stage/bytecount/usr/local/bin/bytecount --decimal < /pkg/input > /pkg/output");
    FORM(1, 0, "sh", "-c", "/pkg/stage/bytecount/usr/local/bin/bytecount --decimal < /pkg/input > /pkg/output; exit 0");
    FORM(2, 0, "sh", "-c", "/pkg/stage/bytecount/usr/local/bin/bytecount --decimal < /pkg/input > /pkg/output; exit $?");
    FORM(2, IMPORT, "sh", "/pm/mk/state.sh", "verify", "/pkg/.binary-work.Abc123/candidate");
    FORM(2, IMPORT, "sh", "/pm/mk/state.sh", "register", "/pkg/.binary-work.Abc123/candidate",
         "/pkg/.binary-work.Abc123/manifest.tsv", "/pkg/.binary-work.Abc123/build.kv", "/pkg/.binary-work.Abc123/deps");
    FORM(2, IMPORT, "sh", "/pm/mk/verify-metadata.sh", "manifest", "/pkg/stage/bytecount", "/tmp/pkg-mgr-state.Abc123/actual.manifest");
    FORM(2, IMPORT, "sh", "/pm/mk/file-mode.sh", "/pkg/stage/bytecount/usr/local/bin/bytecount");
    FORM(2, IMPORT, "sh", "/pm/mk/state.sh", "_scan", "/pkg/stage/bytecount",
         "/tmp/pkg-mgr-state.Abc123/scan-failure", "/pkg/stage/bytecount", "/pkg/stage/bytecount/usr");
    FORM(2, IMPORT, "/pm/bin/sh", "/pm/mk/verify-metadata.sh", "_manifest-rows", "/pkg/.binary-work.Abc123/candidate/stage/bytecount",
         "/tmp/pkg-mgr-state.Xyz987/.actual.manifest.tmp.Qwe456.rows", "/tmp/pkg-mgr-state.Xyz987/.actual.manifest.tmp.Qwe456.failure",
         "/pkg/.binary-work.Abc123/candidate/stage/bytecount/usr/local/bin/bytecount");
    FORM(1, 0, "sh", "/pm/mk/state.sh", "list", "/other");
    FORM(1, 0, "sh", "-c", "arbitrary-command");
    FORM(1, 0, "sh", "/pm/mk/binary.sh", "native-import", "/pkg", "/bundle", "bad", "bad");
    FORM(2, 0, "sh", "/pm/mk/state.sh", "_scan", "/pkg/stage/bytecount",
         "/tmp/pkg-mgr-state.Abc123/scan-failure", "/outside");
    FORM(2, 0, "sh", "/pm/mk/state.sh", "_scan", "/pkg/stage/bytecount",
         "/tmp/pkg-mgr-state.Abc123/scan-failure", "/pkg/stage/bytecount/usr", "/pkg/stage/bytecount/usr");
    FORM(2, 0, "sh", "/pm/mk/verify-metadata.sh", "_manifest-rows", "/pkg/stage/bytecount",
         "/tmp/pkg-mgr-state.Abc123/.actual.manifest.tmp.Qwe456.rows", "/tmp/pkg-mgr-state.Xyz987/.actual.manifest.tmp.Qwe456.failure",
         "/pkg/stage/bytecount/usr/local/bin/bytecount");
    FORM(2, 0, "sh", "/pm/mk/verify-metadata.sh", "_manifest-rows", "/pkg/stage/bytecount",
         "/tmp/pkg-mgr-state.Abc123/.actual.manifest.tmp.Qwe456.rows", "/tmp/pkg-mgr-state.Abc123/.actual.manifest.tmp.Xyz987.failure",
         "/pkg/stage/bytecount/usr/local/bin/bytecount");
    FORM(2, 0, "sh", "/pm/mk/state.sh", "register", "/pkg/.binary-work.Abc123/candidate",
         "/pkg/.binary-work.Xyz987/manifest.tsv", "/pkg/.binary-work.Abc123/build.kv", "/pkg/.binary-work.Abc123/deps");
    FORM(1, 0, "sh", "/pm/mk/binary.sh", "native-import", "/pkg", "/bundle",
         "0123456789ABCDEF0123456789abcdef0123456789abcdef0123456789abcdef",
         "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef");
#else
#ifdef AEFD_PACKAGE_MAWK
    FORM(1, 1, "sh", "/pkg/check.sh");
#else
    FORM(1, 1, "sh", "mk/verify-metadata.sh", "hash-file", "/pkg/input");
#endif
    FORM(1, 0, "sh", "/pm/mk/state.sh", "list", "/pkg");
#endif
#endif
    printf("PACKAGE_ENTRY_PASS checks=%u\n", checked);
}
