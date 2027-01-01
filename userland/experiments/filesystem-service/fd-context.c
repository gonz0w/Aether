/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-context.h"
#if defined(AEFD_CWD_WIRE) || defined(AEFD_ZSH_FILESYSTEM_BINDINGS)
#include <errno.h>
#endif

int64_t aefd_context_init(struct aefd_context *c, aefd_native_call call,
                          void *owner, uint64_t input, uint64_t output,
                          const unsigned char *raw, size_t length,
                          uint64_t generation,
                          const struct aefd_native_source sources[AEFD_SOURCE_COUNT],
                          const unsigned generations[AEFD_PIPE_COUNT], uint32_t factory)
{
    if (!c)
        return -22;
    if (c->state || c->native.initialized || c->session.initialized ||
        c->client.generation || c->client.live || c->client.workspace)
        return -16;
    struct aefd_bindings map;
    struct aefd_native native = {0};
    if (!aefd_bindings_decode(raw, length, generation, &map) ||
        !aefd_native_init(&native, call, owner, input, output, sources,
                          generations, factory))
        return -22;
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
#ifndef AEFD_ZSH_PROCESS_BINDINGS
    /*004 attests this fixed owner-held relationship, never initial kind5. */
    for (unsigned i = 0; i < 3; ++i)
        if (map.slots[i].kind != AEFD_BIND_TERMINAL ||
            map.slots[i].selector != i ||
            sources[i].reference != (UINT32_C(0x7a000001) | i << 16))
            return -22;
    for (unsigned fd = 0; fd < 16; ++fd)
        if (map.slots[fd].kind != AEFD_BIND_EMPTY &&
            map.slots[fd].kind != AEFD_BIND_TERMINAL)
            return -22;
#else
    /*009 snapshots preserve validated terminal aliases, pipes and FILE slots.
     */
    for (unsigned fd = 0; fd < AEFD_BINDINGS_COUNT; ++fd)
        if (map.slots[fd].kind == AEFD_BIND_CONSOLE)
            return -22;
    for (unsigned i = 0; i < 3; ++i)
        if (sources[i].reference &&
            sources[i].reference != (UINT32_C(0x7a000001) | i << 16))
            return -22;
#endif
#endif
    unsigned seen = 0;
    for (unsigned fd = 0; fd < AEFD_BINDINGS_COUNT; ++fd) {
        struct aefd_binding slot = map.slots[fd];
#ifdef AEFD_ZSH_PROCESS_BINDINGS
        if (slot.kind == AEFD_BIND_DUPLEX_TERMINAL)
            seen |= 3U;
#endif
        if (slot.kind == AEFD_BIND_CONSOLE || slot.kind == AEFD_BIND_PIPE
#ifdef AEFD_TERMINAL_BINDINGS
            || slot.kind == AEFD_BIND_TERMINAL
#endif
        ) {
            seen |= 1U << slot.selector;
        }
    }
    for (unsigned i = 0; i < AEFD_SOURCE_COUNT; ++i)
        if (!!(seen & (1U << i)) != !!native.sources[i].reference)
            return -22;
    c->native = native;
    int64_t result =
        aefd_session_init(&c->session, &c->map, &c->client, raw, length,
                          generation, aefd_native_io(&c->native), c->workspace,
                          aefd_native_adapters(&c->native));
    if (result) {
        /* Unreachable with the validated exclusive fresh-storage contract;
         * fail terminally if caller violated it rather than reuse a channel. */
        struct aefd_io io = aefd_native_io(&c->native);
        (void)io.close(io.context);
        c->state = 2;
        return -5;
    }
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    c->home_write_fd = -1;
#endif
    c->state = 1;
    return 0;
}
static int64_t begin(struct aefd_context *c)
{
    if (!c || c->state != 1)
        return -5;
    if (c->native.active || c->native.busy)
        return -16;
    int64_t result = aefd_native_enter(&c->native);
    if (result && result != -16)
        aefd_client_abort(&c->client);
    return result;
}
static int64_t end(struct aefd_context *c, int64_t result)
{
    aefd_native_leave(&c->native);
    return result;
}
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
static int duplex_sources(const struct aefd_context *c)
{
    for (unsigned i = 0; i < 2; ++i) {
        const struct aefd_native_source *s = &c->native.sources[i];
        if (s->reference != (UINT32_C(0x7a000001) | i << 16) ||
            s->selector != i || s->rights != (i ? 2U : 1U) || s->bound != 16)
            return 0;
    }
    return 1;
}
int64_t aefd_context_open_duplex(struct aefd_context *c, int cloexec)
{
    if (cloexec < 0 || cloexec > 1)
        return -22;
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, duplex_sources(c)
                      ? aefd_session_open_duplex(&c->session, cloexec)
                      : -6);
}
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
int64_t aefd_context_open_home_write(struct aefd_context *c,
                                     const unsigned char *name, size_t length,
                                     int cloexec)
{
    int64_t result = begin(c);
    if (result)
        return result;
    if (c->home_write_fd >= 0 || c->home_write_attempted ||
        c->home_close_attempted)
        return end(c, -16);
    result =
        aefd_table_open_home_write(&c->map, &c->client, name, length, cloexec);
    if (result >= 0)
        c->home_write_fd = (int)result;
    return end(c, result);
}
#endif
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
/* This bitset describes successful FILE results only. Rust enforces actual
 * object rights. Retirement invalidates it; selector removal prevents reuse. */
static void note_refresh(struct aefd_context *c)
{
    uint16_t present = 0;
    if (c->client.live)
        for (unsigned fd = 0; fd < 16; ++fd)
            if (c->map.slots[fd].kind == AEFD_BIND_FILE)
                present |= (uint16_t)(1U << c->map.slots[fd].selector);
    c->note_writers &= present;
}
static int note_writer(struct aefd_context *c, struct aefd_binding binding)
{
    return c->client.live && binding.kind == AEFD_BIND_FILE &&
           (c->note_writers & (uint16_t)(1U << binding.selector));
}
int64_t aefd_context_create_note(struct aefd_context *c,
                                 const unsigned char *name, size_t length,
                                 int cloexec, unsigned mode)
{
    int64_t result = begin(c);
    if (result)
        return result;
#ifndef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
    if (c->note_create_attempted)
        return end(c, -16);
    c->note_create_attempted = 1;
#endif
    result = aefd_table_create_note(&c->map, &c->client, name, length, cloexec,
                                    mode, &c->note_create);
    if (result >= 0) {
        struct aefd_binding b = c->map.slots[result];
        c->note_writers |= (uint16_t)(1U << b.selector);
    }
    note_refresh(c);
    return end(c, result);
}
int64_t aefd_context_note_replace(struct aefd_context *c, int from, int to)
{
    int64_t result = begin(c);
    if (result)
        return result;
    struct aefd_binding source, target;
    int found =
        aefd_bindings_lookup(&c->map, c->client.generation, from, &source);
    int victim =
        aefd_bindings_lookup(&c->map, c->client.generation, to, &target);
    if (found < 0 || victim < 0) {
        aefd_client_abort(&c->client);
        note_refresh(c);
        return end(c, -5);
    }
    if (!found || to < 0 || to >= 16)
        return end(c, -9);
    if (from == to)
        return end(c, to);
    if ((source.kind != AEFD_BIND_FILE && source.kind != AEFD_BIND_TERMINAL &&
         source.kind != AEFD_BIND_DUPLEX_TERMINAL) ||
        (victim && target.kind != AEFD_BIND_FILE &&
         target.kind != AEFD_BIND_TERMINAL &&
         target.kind != AEFD_BIND_DUPLEX_TERMINAL) ||
        (source.kind == AEFD_BIND_FILE && victim &&
         target.kind == AEFD_BIND_FILE))
        return end(c, -38);
    int writer = note_writer(c, source);
    struct aefd_redirect_result r =
        aefd_session_redirect(&c->session, from, to);
    c->note_redirect = r;
    /* FILE close errors do not encode whether Rust consumed the alias. A
     * failed target close cannot safely resume even if the C slot remains. */
    if (r.unknown || r.unresolved ||
        (r.target_attempted && r.target_status < 0))
        aefd_client_abort(&c->client);
    if (r.committed && writer)
        c->note_writers |= (uint16_t)(1U << c->map.slots[to].selector);
    note_refresh(c);
    result = r.committed && !r.unknown && !r.unresolved && c->client.live ? to
             : r.status < 0 ? r.status
                            : -5;
    return end(c, result);
}
#endif
int64_t aefd_context_open(struct aefd_context *c, const unsigned char *name,
                          size_t length, int flag)
{
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, aefd_session_open(&c->session, name, length, flag));
}
int64_t aefd_context_read(struct aefd_context *c, int fd, unsigned char *out,
                          size_t length)
{
    int64_t result = begin(c);
    if (result)
        return result;
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    struct aefd_binding b;
    result = aefd_session_binding(&c->session, fd, &b);
    if (result || note_writer(c, b))
        return end(c, result ? result : -9);
#endif
    return end(c, aefd_session_read(&c->session, fd, out, length));
}
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
static int64_t write_note(struct aefd_context *c, struct aefd_binding binding,
                          const unsigned char *in, size_t length)
{
    if (!note_writer(c, binding))
        return -EROFS;
    if (!in || !length || length > AEFD_NOTE_WRITE_MAX)
        return -EINVAL;
    int64_t result = aefd_file_write(&c->client, binding.selector, in, length,
                                     &c->note_write);
    note_refresh(c);
    return result;
}
#endif
#if defined(AEFD_ZSH_OPERATOR_NOTE_BINDINGS) || defined(AEFD_PACKAGE_IMPORT)
int64_t aefd_context_zsh_vector_write(struct aefd_context *c, int fd,
                                      const struct iovec *parts, int count,
                                      size_t total)
{
    int64_t result = begin(c);
    if (result)
        return result;
    struct aefd_binding binding;
    result = aefd_session_binding(&c->session, fd, &binding);
    if (result)
        return end(c, result);
    int file = binding.kind == AEFD_BIND_FILE;
#ifdef AEFD_PACKAGE_IMPORT
    if (file) {
        /* Join the measured first stdout line (at most95 bytes) within96.
         * Recheck the guarded descriptors: the caller's total predates entry.
         */
        if (count == 2 && total <= 96) {
            const struct iovec spans[2] = {parts[0], parts[1]};
            size_t remaining = 96;
            for (unsigned i = 0; i < 2; ++i) {
                size_t n = spans[i].iov_len;
                uintptr_t address = (uintptr_t)spans[i].iov_base;
                if (n > remaining)
                    return end(c, -EINVAL);
                remaining -= n;
                if ((n && !address) || n > UINTPTR_MAX - address ||
                    (n && address < (uintptr_t)c + sizeof(*c) &&
                     address + n > (uintptr_t)c))
                    return end(c, -EFAULT);
            }
            if (96 - remaining != total)
                return end(c, -EINVAL);
            if (spans[0].iov_len && spans[1].iov_len) {
                unsigned char joined[96];
                memcpy(joined, spans[0].iov_base, spans[0].iov_len);
                memcpy(joined + spans[0].iov_len, spans[1].iov_base,
                       spans[1].iov_len);
                result = aefd_session_write(&c->session, fd, joined, total);
                return end(c, !result && total ? -EIO : result);
            }
        }
        const unsigned char *input = NULL;
        size_t length = 0;
        for (int i = 0; i < count; ++i)
            if (parts[i].iov_len) {
                input = parts[i].iov_base;
                length = parts[i].iov_len < AEFD_READ_MAX ? parts[i].iov_len : AEFD_READ_MAX;
                break;
            }
        /* One borrowed prefix under this guard. Musl owns any confirmed-short
         * continuation and must resolve the descriptor again on its next call. */
        result = aefd_session_write(&c->session, fd, input, length);
        return end(c, !result && length ? -EIO : result);
    }
    size_t limit = total > 16 ? 16 : total;
    unsigned char bytes[16];
#else
    if (file && total > AEFD_NOTE_WRITE_MAX)
        return end(c, -EINVAL);
    size_t limit = !file && total > 16 ? 16 : total;
    unsigned char bytes[AEFD_NOTE_WRITE_MAX];
#endif
    size_t used = 0;
    for (int i = 0; i < count && used < limit; ++i) {
        size_t n =
            parts[i].iov_len < limit - used ? parts[i].iov_len : limit - used;
        if (n)
            memcpy(bytes + used, parts[i].iov_base, n);
        used += n;
    }
#ifdef AEFD_PACKAGE_IMPORT
    result = aefd_session_write(&c->session, fd, bytes, limit);
#else
    result = file ? write_note(c, binding, bytes, limit)
                  : aefd_session_write(&c->session, fd, bytes, limit);
#endif
    return end(c, !result && limit ? -EIO : result);
}
#endif
int64_t aefd_context_write(struct aefd_context *c, int fd,
                           const unsigned char *in, size_t length)
{
    int64_t result = begin(c);
    if (result)
        return result;
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    if (fd == c->home_write_fd) {
        if (c->home_write_attempted || c->home_close_attempted)
            return end(c, -16);
        struct aefd_binding binding;
        result = aefd_session_binding(&c->session, fd, &binding);
        if (result || binding.kind != AEFD_BIND_FILE)
            return end(c, result ? result : -9);
        c->home_write_attempted = 1;
        result = aefd_file_write(&c->client, binding.selector, in, length,
                                 &c->home_write);
        return end(c, result);
    }
#endif
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    struct aefd_binding b;
    result = aefd_session_binding(&c->session, fd, &b);
    if (result)
        return end(c, result);
    if (b.kind == AEFD_BIND_FILE) {
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
        return end(c, write_note(c, b, in, length));
#else
        if (!note_writer(c, b))
            return end(c, -30);
        if (!in || !length || length > 16)
            return end(c, -22);
        if (c->note_write_attempted)
            return end(c, -16);
        c->note_write_attempted = 1;
        result =
            aefd_file_write(&c->client, b.selector, in, length, &c->note_write);
        note_refresh(c);
        return end(c, result);
#endif
    }
#endif
    return end(c, aefd_session_write(&c->session, fd, in, length));
}
int64_t aefd_context_dup(struct aefd_context *c, int fd, int minimum, int flag)
{
    int64_t result = begin(c);
    if (result)
        return result;
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    struct aefd_binding b;
    result = aefd_session_binding(&c->session, fd, &b);
    if (result)
        return end(c, result);
    int writer = note_writer(c, b);
    result = aefd_session_dup(&c->session, fd, minimum, flag);
    if (result >= 0 && writer)
        c->note_writers |= (uint16_t)(1U << c->map.slots[result].selector);
    note_refresh(c);
    return end(c, result);
#else
    return end(c, aefd_session_dup(&c->session, fd, minimum, flag));
#endif
}
int64_t aefd_context_replace(struct aefd_context *c, int from, int to)
{
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, aefd_session_replace(&c->session, from, to));
}
int64_t aefd_context_pipe(struct aefd_context *c, int pair[2], int flag)
{
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, aefd_session_pipe(&c->session, pair, flag));
}
int64_t aefd_context_close(struct aefd_context *c, int fd)
{
    int64_t result = begin(c);
    if (result)
        return result;
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
    struct aefd_binding binding;
    result = aefd_session_binding(&c->session, fd, &binding);
    if (result)
        return end(c, result);
    if (binding.kind == AEFD_BIND_DUPLEX_TERMINAL && !duplex_sources(c)) {
        aefd_client_abort(&c->client);
        return end(c, -5);
    }
    /* Validate every component before the first possible physical close. */
    for (unsigned source = 0; source < AEFD_SOURCE_COUNT; ++source)
        if (aefd_binding_depends(binding, source) &&
            (!c->native.sources[source].reference ||
             c->native.sources[source].selector != source)) {
            aefd_client_abort(&c->client);
            return end(c, -5);
        }
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    if (fd == c->home_write_fd) {
        if (c->home_close_attempted)
            return end(c, -16);
        c->home_close_attempted = 1;
        c->home_close_generation = c->client.generation;
        c->home_close_sequence = c->client.sequence;
        c->home_close_status = aefd_session_close(&c->session, fd);
        if (!c->home_close_status)
            c->home_write_fd = -1;
        else
            /* Preserve the failed close receipt and contain this context.
             * Finalization must never replay the selected close. */
            aefd_client_abort(&c->client);
        return end(c, c->home_close_status);
    }
#endif
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    result = aefd_session_close(&c->session, fd);
    note_refresh(c);
    return end(c, result);
#else
    return end(c, aefd_session_close(&c->session, fd));
#endif
}
int64_t aefd_context_describe(struct aefd_context *c, int fd,
                              struct aefd_binding *out, unsigned *rights)
{
    if (!out || !rights)
        return -22;
    int64_t result = begin(c);
    if (result)
        return result;
    struct aefd_binding binding;
    unsigned actual = 1; /* This profile's file table is read-only. */
    result = aefd_session_binding(&c->session, fd, &binding);
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
    if (!result && binding.kind == AEFD_BIND_DUPLEX_TERMINAL) {
        if (!duplex_sources(c)) {
            aefd_client_abort(&c->client);
            result = -5;
        } else {
            actual = 3;
        }
    } else
#endif
#ifdef AEFD_PACKAGE_HASH
        if (!result && binding.kind == AEFD_BIND_NULL) {
        actual = binding.selector;
    } else
#endif
        if (!result && binding.kind != AEFD_BIND_FILE) {
        const struct aefd_native_source *source =
            &c->native.sources[binding.selector];
        if (!source->reference || source->selector != binding.selector ||
            (source->rights != 1 && source->rights != 2)) {
            aefd_client_abort(&c->client);
            result = -5;
        } else {
            actual = source->rights;
        }
    }
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    if (!result && binding.kind == AEFD_BIND_FILE && fd == c->home_write_fd)
        actual = 2;
#endif
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    if (!result && note_writer(c, binding))
        actual = 2;
#endif
    result = end(c, result);
    if (!result) {
        *out = binding;
        *rights = actual;
    }
    return result;
}
#ifdef AEFD_TERMINAL_MODE_BINDINGS
static int64_t mode_exchange(struct aefd_context *c, unsigned operation,
                             unsigned action, unsigned bits, unsigned *out)
{
    unsigned char request[32] = {0}, reply[32];
    memcpy(request, &operation, 4);
    memcpy(request + 4, &c->mode_control, 4);
    if (operation != 0x10) {
        memcpy(request + 8, &action, 4);
        memcpy(request + 16, &c->mode_revision, 8);
        if (operation == 0x11) {
            memcpy(request + 24, &bits, 4);
            request[28] = 1;
        }
    }
    if (aefd_native_control(&c->native, request, reply))
        goto unknown;
    int32_t status;
    uint32_t echoed, length, reserved;
    uint64_t revision;
    memcpy(&status, reply, 4);
    memcpy(&echoed, reply + 4, 4);
    memcpy(&length, reply + 8, 4);
    memcpy(&reserved, reply + 12, 4);
    if (echoed != operation || reserved || status > 0 || status < -4095)
        goto unknown;
    if (status) {
        if (length)
            goto unknown;
        for (unsigned i = 16; i < 32; ++i)
            if (reply[i])
                goto unknown;
        return status;
    }
    memcpy(&revision, reply + 16, 8);
    if (length != 16 || !revision ||
        (operation == 0x10 && revision < c->mode_revision) ||
        !AEFD_VALID_MODE_BITS(reply[24]) || reply[25] || reply[26] ||
        reply[27] || reply[28] != 1 || reply[29] || reply[30] || reply[31] ||
        (operation != 0x10 &&
         (c->mode_revision == UINT64_MAX || revision != c->mode_revision + 1)))
        goto unknown;
    c->mode_revision = revision;
    *out = reply[24];
    return 0;
unknown:
    aefd_client_abort(&c->client);
    return -5;
}
int64_t aefd_context_mode(struct aefd_context *c, int fd, unsigned operation,
                          unsigned action, unsigned bits, unsigned *out)
{
    if (!out)
        return -14;
    if (operation < 0x10 || operation > 0x12 || action > 1 ||
        !AEFD_VALID_MODE_BITS(bits))
        return -95;
    int64_t result = begin(c);
    if (result)
        return result;
    struct aefd_binding binding;
    result = aefd_session_binding(&c->session, fd, &binding);
    if (!result && binding.kind != AEFD_BIND_TERMINAL &&
        binding.kind != AEFD_BIND_DUPLEX_TERMINAL)
        result = -25;
#if defined(AEFD_RESCUE_SET) && defined(AEFD_ZSH_HELPER_ENTRY)
    /* The terminal is open, but only the shell owns mode control. */
    if (!result && !c->mode_control)
        result = -EACCES;
#endif
    if (!result && (!c->native.sources[0].reference ||
                    c->mode_control != AEFD_MODE_CONTROL))
        result = -9;
    unsigned value = 0;
    if (!result && operation != 0x10 && !c->mode_revision)
        result = mode_exchange(c, 0x10, 0, 0, &value);
    if (!result)
        result = mode_exchange(c, operation, action, bits, &value);
    result = end(c, result);
    if (!result)
        *out = value;
    return result;
}
#endif
int64_t aefd_context_flags(struct aefd_context *c, int fd)
{
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, aefd_session_flags(&c->session, fd));
}
int64_t aefd_context_set_flags(struct aefd_context *c, int fd, int flag)
{
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, aefd_session_set_flags(&c->session, fd, flag));
}
int64_t aefd_context_seek(struct aefd_context *c, int fd, int64_t delta,
                          int whence)
{
    int64_t result = begin(c);
    if (result)
        return result;
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
    struct aefd_binding b;
    result = aefd_session_binding(&c->session, fd, &b);
    if (result || note_writer(c, b))
        return end(c, result ? result : -9);
#endif
    return end(c, aefd_session_seek(&c->session, fd, delta, whence));
}
int64_t aefd_context_snapshot(struct aefd_context *c, unsigned char *out,
                              size_t length, int omit)
{
    int64_t result = begin(c);
    if (result)
        return result;
    return end(c, aefd_session_snapshot(&c->session, out, length, omit));
}
struct aefd_redirect_result aefd_context_redirect(struct aefd_context *c,
                                                  int from, int to)
{
    int64_t error = begin(c);
    if (error)
        return (struct aefd_redirect_result){
            .status = error, .prepared_selector = -1, .unknown = error != -16};
    struct aefd_redirect_result result =
        aefd_session_redirect(&c->session, from, to);
    aefd_native_leave(&c->native);
    return result;
}
int64_t aefd_context_finish(struct aefd_context *c, struct aefd_finish *out)
{
    if (!c || !out || !c->state || c->session.initialized != 1)
        return -5;
    if (c->state == 3) {
        *out = c->session.receipt;
        return 0;
    }
    if (c->state != 1)
        return -16;
    if (c->native.active || c->native.busy)
        return -16;
    int64_t error = begin(c);
    if (error == -16)
        return error;
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
    if (!error)
        for (unsigned fd = 0; fd < AEFD_BINDINGS_COUNT; ++fd)
            if (c->map.slots[fd].kind == AEFD_BIND_DUPLEX_TERMINAL) {
                /* Finalization must preflight before even an earlier
                 * directional entry can cause a physical source close. */
                if (!duplex_sources(c))
                    aefd_client_abort(&c->client);
                break;
            }
#endif
    c->state = 2;
    struct aefd_finish result = aefd_session_finish(&c->session);
    if (!error)
        aefd_native_leave(&c->native);
    c->state = 3;
    *out = result;
    return 0;
}

#ifdef AEFD_CWD_WIRE
int64_t aefd_context_chdir(struct aefd_context *c, const unsigned char *path,
                           size_t length)
{
    if (!path)
        return -14;
    if (!length)
        return -2;
    if (length > 255)
        return -ENAMETOOLONG;
    int64_t result = begin(c);
    if (result)
        return result;
    uint64_t args[4] = {0, length, 0, 0};
    struct aefd_reply reply;
    int moved = aefd_client_exchange(&c->client, 8, args, path, length, &reply);
    return end(c, moved == 1 ? reply.status : moved < 0 ? -5 : -22);
}
int64_t aefd_context_getcwd(struct aefd_context *c, unsigned char out[256])
{
    if (!out)
        return -14;
    memset(out, 0, 256);
    int64_t result = begin(c);
    if (result)
        return result;
    uint64_t args[4] = {0};
    struct aefd_reply reply;
    int moved = aefd_client_exchange(&c->client, 9, args, NULL, 0, &reply);
    result = moved == 1 ? reply.status : moved < 0 ? -5 : -22;
    if (!result) {
        memcpy(out, c->workspace, reply.body);
        result = (int64_t)reply.body;
    }
    return end(c, result);
}
#endif

#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
static int64_t query(struct aefd_context *c, unsigned op,
                     const unsigned char *path, size_t length, unsigned mode,
                     unsigned char *root,
                     struct aether_tinfo_directory_view *view)
{
    int64_t result = begin(c);
    if (result)
        return result;
    if (!c->client.live || !c->client.workspace || !c->map.generation ||
        c->map.generation != c->client.generation) {
        aefd_client_abort(&c->client);
        return end(c, -EIO);
    }
    uint64_t args[4] = {mode, length, 0, 0};
    struct aefd_reply reply;
    int moved =
        aefd_client_exchange(&c->client, op, args, path, length, &reply);
    result = moved == 1 ? reply.status : moved < 0 ? -EIO : -EINVAL;
    if (!result && root)
        memcpy(root, c->workspace, 2);
    if (!result && view) {
        struct aether_tinfo_directory_view value = {
            aefd_word(c->workspace, 0), aefd_word(c->workspace, 1),
            aefd_word(c->workspace, 2), aefd_word(c->workspace, 3)};
        if (c->directory_key && (value.key != c->directory_key ||
                                 value.epoch != c->directory_epoch)) {
            aefd_client_abort(&c->client);
            return end(c, -EIO);
        }
        c->directory_key = value.key;
        c->directory_epoch = value.epoch;
        *view = value;
    }
    if (c->client.workspace)
        memset(c->workspace, 0, AEFD_READ_MAX);
    return end(c, result);
}
int64_t aefd_context_access(struct aefd_context *c, const unsigned char *path,
                            size_t length, unsigned mode)
{
    return query(c, 8, path, length, mode, NULL, NULL);
}
#ifndef AEFD_ZSH_HOME_CWD_BINDINGS
int64_t aefd_context_root(struct aefd_context *c, unsigned char out[2])
{
    return out ? query(c, 9, NULL, 0, 0, out, NULL) : -EFAULT;
}
#endif
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
int64_t aefd_context_home_chdir(struct aefd_context *c,
                                const unsigned char *path, size_t length)
{
    if (!path)
        return -EFAULT;
    if (!((length == 1 && path[0] == '/') ||
          (length == 5 && !memcmp(path, "/home", 5))))
        return -EACCES;
    int64_t result = begin(c);
    if (result)
        return result;
    if (!c->client.live || !c->client.workspace || !c->map.generation ||
        c->map.generation != c->client.generation) {
        aefd_client_abort(&c->client);
        return end(c, -EIO);
    }
    uint64_t args[4] = {0, length, 0, 0};
    struct aefd_reply reply;
    int moved =
        aefd_client_exchange(&c->client, 13, args, path, length, &reply);
    result = moved == 1 ? reply.status : moved < 0 ? -EIO : -EINVAL;
    if (c->client.workspace)
        memset(c->workspace, 0, AEFD_READ_MAX);
    return end(c, result);
}
int64_t aefd_context_home_getcwd(struct aefd_context *c, unsigned char out[6])
{
    if (!out)
        return -EFAULT;
    int64_t result = begin(c);
    if (result)
        return result;
    if (!c->client.live || !c->client.workspace || !c->map.generation ||
        c->map.generation != c->client.generation) {
        aefd_client_abort(&c->client);
        return end(c, -EIO);
    }
    uint64_t args[4] = {0};
    struct aefd_reply reply;
    int moved = aefd_client_exchange(&c->client, 9, args, NULL, 0, &reply);
    result = moved == 1 ? reply.status : moved < 0 ? -EIO : -EINVAL;
    if (!result) {
        memcpy(out, c->workspace, reply.body);
        result = (int64_t)reply.body;
    }
    if (c->client.workspace)
        memset(c->workspace, 0, AEFD_READ_MAX);
    return end(c, result);
}
#endif
int64_t aefd_context_directory(struct aefd_context *c,
                               const unsigned char *path, size_t length,
                               struct aether_tinfo_directory_view *out)
{
    return out ? query(c, 10, path, length, 0, NULL, out) : -EFAULT;
}
#endif
