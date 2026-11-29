/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-table.h"

static int ready(const struct aefd_bindings *map, struct aefd_client *client)
{
    if (!client || !client->live || !client->workspace)
        return 0;
    if (!map || !map->generation || map->generation != client->generation) {
        aefd_client_abort(client);
        return 0;
    }
    return 1;
}
static int free_slot(const struct aefd_bindings *map, int minimum)
{
    for (int fd = minimum; fd < 16; ++fd)
        if (map->slots[fd].kind == AEFD_BIND_EMPTY)
            return fd;
    return -1;
}
static int64_t binding_slot(const struct aefd_bindings *map,
                            struct aefd_client *client, int fd,
                            struct aefd_binding *binding)
{
    int found = aefd_bindings_lookup(map, client->generation, fd, binding);
    if (found < 0) {
        aefd_client_abort(client);
        return -5;
    }
    if (!found)
        return -9;
    return 0;
}
static int64_t file_slot(const struct aefd_bindings *map,
                         struct aefd_client *client, int fd,
                         struct aefd_binding *binding)
{
    int64_t error = binding_slot(map, client, fd, binding);
    if (error)
        return error;
    return binding->kind == AEFD_BIND_FILE ? 0 : -38;
}
static int64_t install(struct aefd_bindings *map, struct aefd_client *client,
                       int logical, int64_t selector, int cloexec)
{
    if (selector < 0)
        return selector;
    if (!aefd_file_selector((uint64_t)selector))
        goto invalid;
    for (unsigned i = 0; i < AEFD_BINDINGS_COUNT; ++i)
        if (map->slots[i].kind == AEFD_BIND_FILE &&
            map->slots[i].selector == selector)
            goto invalid;
    map->slots[logical] = (struct aefd_binding){
        AEFD_BIND_FILE, (unsigned char)selector, (unsigned char)cloexec, 0};
    return logical;
invalid:
    /* A conflicting selector may already be owned; never close it as rollback.
     */
    aefd_client_abort(client);
    return -5;
}
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
int64_t aefd_table_open_duplex(struct aefd_bindings *map,
                               struct aefd_client *client, int cloexec)
{
    if (!ready(map, client))
        return -5;
    unsigned ids = 0, association = 0;
    int target = -1;
    for (unsigned fd = 0; fd < 16; ++fd) {
        struct aefd_binding slot = map->slots[fd];
        if (!aefd_binding_valid(slot)) {
            aefd_client_abort(client);
            return -5;
        }
        if (slot.kind == AEFD_BIND_EMPTY && target < 0)
            target = (int)fd;
        if (slot.kind == AEFD_BIND_DUPLEX_TERMINAL) {
            ids |= 1U << slot.reserved;
            association |= 3;
        } else if (slot.kind == AEFD_BIND_TERMINAL && slot.selector < 2) {
            association |= 1U << slot.selector;
        }
    }
    if (association != 3)
        return -6;
    if (target < 0)
        return -24;
    unsigned id;
    for (id = 1; id <= 16 && (ids & (1U << id)); ++id) {
    }
    if (id > 16)
        return -24;
    map->slots[target] =
        (struct aefd_binding){AEFD_BIND_DUPLEX_TERMINAL, 0,
                              (unsigned char)cloexec, (unsigned char)id};
    return target;
}
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
int64_t aefd_table_open_home_write(struct aefd_bindings *map,
                                   struct aefd_client *client,
                                   const unsigned char *name, size_t length,
                                   int cloexec)
{
    if (cloexec < 0 || cloexec > 1)
        return -22;
    if (!ready(map, client))
        return -5;
    int logical = free_slot(map, 0);
    if (logical < 0)
        return -24;
    int64_t selector = aefd_file_open_home_write(client, name, length, cloexec);
    return install(map, client, logical, selector, cloexec);
}
#endif
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
int64_t aefd_table_create_note(struct aefd_bindings *map,
                               struct aefd_client *client,
                               const unsigned char *name, size_t length,
                               int cloexec, unsigned mode,
                               struct aefd_note_create_result *out)
{
    if (!out)
        return -22;
    *out = (struct aefd_note_create_result){.observation = AEFD_WRITE_NOT_SENT,
                                            .status = -22};
    if (!ready(map, client)) {
        out->status = -5;
        return -5;
    }
    out->generation = client->generation;
    out->sequence = client->sequence;
    int logical = free_slot(map, 0);
    if (logical < 0) {
        out->status = -24;
        return -24;
    }
    int moved =
        aefd_client_note_create(client, name, length, cloexec, mode, out);
    if (moved != 1 || out->status)
        return out->status;
    int64_t installed =
        install(map, client, logical, (int64_t)out->remote.fd, cloexec);
    if (installed < 0) {
        out->installation_status = installed;
        out->file_closed = !client->live;
        if (out->file_closed)
            out->file_cleanup = client->closed;
    }
    return installed;
}
#endif
int64_t aefd_table_open(struct aefd_bindings *map, struct aefd_client *client,
                        const unsigned char *name, size_t length, int cloexec)
{
    if (cloexec < 0 || cloexec > 1)
        return -22;
    if (!ready(map, client))
        return -5;
    int logical = free_slot(map, 0);
    if (logical < 0)
        return -24;
    int64_t selector = aefd_file_open(client, name, length, cloexec);
    return install(map, client, logical, selector, cloexec);
}
#ifdef AEFD_PACKAGE_QUERY
int64_t aefd_table_query_open(struct aefd_bindings *map, struct aefd_client *client,
                              unsigned directory, const unsigned char *path,
                              size_t length, unsigned flags, unsigned mode)
{
    if (!ready(map, client))
        return -5;
    int logical = free_slot(map, 0);
    if (logical < 0)
        return -24;
    const uint64_t args[4] = {directory, length, flags | ((uint64_t)mode << 16), 0};
    struct aefd_reply reply;
    int complete = aefd_client_exchange(client, 16, args, path, length, &reply);
    if (complete != 1)
        return complete == 0 ? -22 : -5;
    if (reply.status)
        return reply.status;
    return install(map, client, logical, (int64_t)reply.result, !!(flags & 64));
}
#endif
int64_t aefd_table_dup(struct aefd_bindings *map, struct aefd_client *client,
                       int fd, int minimum, int cloexec)
{
    if (minimum < 0 || minimum >= 16 || cloexec < 0 || cloexec > 1)
        return -22;
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = file_slot(map, client, fd, &binding);
    if (error)
        return error;
    int logical = free_slot(map, minimum);
    if (logical < 0)
        return -24;
    int64_t selector =
        aefd_file_dup(client, binding.selector, AEFD_FIRST_FILE, cloexec);
    return install(map, client, logical, selector, cloexec);
}
int64_t aefd_table_seek(struct aefd_bindings *map, struct aefd_client *client,
                        int fd, int64_t delta, int whence)
{
    if (whence < 0 || whence > 2)
        return -22;
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = file_slot(map, client, fd, &binding);
    if (error)
        return error;
    return aefd_file_seek(client, binding.selector, delta, whence);
}
int64_t aefd_table_close(struct aefd_bindings *map, struct aefd_client *client,
                         int fd)
{
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = file_slot(map, client, fd, &binding);
    if (error)
        return error;
    int64_t result = aefd_file_close(client, binding.selector);
    if (result == 0)
        map->slots[fd] = (struct aefd_binding){0};
    return result;
}
int64_t aefd_table_set_cloexec(struct aefd_bindings *map,
                               struct aefd_client *client, int fd, int cloexec)
{
    if (cloexec < 0 || cloexec > 1)
        return -22;
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = file_slot(map, client, fd, &binding);
    if (error)
        return error;
    int64_t result = aefd_file_set_cloexec(client, binding.selector, cloexec);
    if (result == 0)
        map->slots[fd].cloexec = (unsigned char)cloexec;
    return result;
}

int64_t aefd_mixed_dup(struct aefd_bindings *map, struct aefd_client *client,
                       int fd, int minimum, int cloexec)
{
    if (minimum < 0 || minimum >= 16 || cloexec < 0 || cloexec > 1)
        return -22;
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = binding_slot(map, client, fd, &binding);
    if (error)
        return error;
    if (binding.kind == AEFD_BIND_FILE)
        return aefd_table_dup(map, client, fd, minimum, cloexec);
    int target = free_slot(map, minimum);
    if (target < 0)
        return -24;
    binding.cloexec = (unsigned char)cloexec;
    map->slots[target] = binding;
    return target;
}
int64_t aefd_mixed_set_cloexec(struct aefd_bindings *map,
                               struct aefd_client *client, int fd, int cloexec)
{
    if (cloexec < 0 || cloexec > 1)
        return -22;
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = binding_slot(map, client, fd, &binding);
    if (error)
        return error;
    if (binding.kind == AEFD_BIND_FILE)
        return aefd_table_set_cloexec(map, client, fd, cloexec);
    map->slots[fd].cloexec = (unsigned char)cloexec;
    return 0;
}
int64_t aefd_mixed_close(struct aefd_bindings *map, struct aefd_client *client,
                         const struct aefd_stream_closer *streams, int fd)
{
    if (!ready(map, client))
        return -5;
    struct aefd_binding binding;
    int64_t error = binding_slot(map, client, fd, &binding);
    if (error)
        return error;
#ifdef AEFD_PACKAGE_HASH
    if (binding.kind == AEFD_BIND_NULL) {
        map->slots[fd] = (struct aefd_binding){0};
        return 0;
    }
#endif
    if (binding.kind == AEFD_BIND_FILE)
        return aefd_table_close(map, client, fd);
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
    unsigned needed = 0;
    for (unsigned source = 0; source < AEFD_SOURCE_COUNT; ++source) {
        if (!aefd_binding_depends(binding, source))
            continue;
        int retained = 0;
        for (int other = 0; other < 16; ++other) {
            if (!aefd_binding_valid(map->slots[other])) {
                aefd_client_abort(client);
                return -5;
            }
            if (other != fd && aefd_binding_depends(map->slots[other], source))
                retained = 1;
        }
        if (!retained)
            needed |= 1U << source;
    }
    if (needed && (!streams || !streams->close))
        return -38;
    for (unsigned source = 0; source < AEFD_SOURCE_COUNT; ++source) {
        if (!(needed & (1U << source)))
            continue;
        unsigned kind = binding.kind == AEFD_BIND_DUPLEX_TERMINAL
                            ? AEFD_BIND_TERMINAL
                            : binding.kind;
        struct aefd_stream_close_result result =
            streams->close(streams->context, kind, source);
        if (result.complete != 1 || result.consumed != 1 || result.status) {
            /* Preserve the logical entry and native per-source progress. A
             * partially retired description must never become usable again. */
            aefd_client_abort(client);
            return -5;
        }
    }
    map->slots[fd] = (struct aefd_binding){0};
    return 0;
#else
    for (int other = 0; other < 16; ++other)
        if (other != fd && map->slots[other].kind == binding.kind &&
            map->slots[other].selector == binding.selector) {
            map->slots[fd] = (struct aefd_binding){0};
            return 0;
        }
    if (!streams || !streams->close)
        return -38;
    struct aefd_stream_close_result result =
        streams->close(streams->context, binding.kind, binding.selector);
    if (result.complete != 1 ||
        (result.consumed != 0 && result.consumed != 1) || result.status > 0 ||
        result.status < -INT64_C(2147483647) ||
        (!result.consumed && result.status == 0)) {
        aefd_client_abort(client);
        return -5;
    }
    if (result.consumed)
        map->slots[fd] = (struct aefd_binding){0};
    return result.status;
#endif
}
