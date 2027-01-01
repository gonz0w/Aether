/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-client.h"

int aefd_client_init(struct aefd_client *client, struct aefd_io io,
                     unsigned char workspace[AEFD_READ_MAX],
                     uint64_t generation)
{
    if (!client || !workspace || !generation || !io.read || !io.write ||
        !io.wait || !io.close)
        return 0;
    *client = (struct aefd_client){.io = io,
                                   .workspace = workspace,
                                   .generation = generation,
                                   .sequence = 1,
                                   .live = 1};
    memset(workspace, 0, AEFD_READ_MAX);
    return 1;
}

void aefd_client_abort(struct aefd_client *client)
{
    if (!client)
        return;
    if (client->workspace) {
        memset(client->workspace, 0, AEFD_READ_MAX);
        client->workspace = NULL;
    }
    if (client->live) {
        /* Consume the local obligation before calling external cleanup. */
        client->live = 0;
        client->closed = client->io.close(client->io.context);
    }
}

static int transfer(struct aefd_client *client, unsigned char *bytes,
                    size_t length, int writing, unsigned *budget)
{
    size_t offset = 0;
    while (offset < length) {
        if (!*budget)
            return 0;
        --*budget;
        size_t count = length - offset;
        if (count > AEFD_FRAME)
            count = AEFD_FRAME;
        int64_t moved =
            writing
                ? client->io.write(client->io.context, bytes + offset, count)
                : client->io.read(client->io.context, bytes + offset, count);
        if (moved == -11) {
            if (client->io.wait(client->io.context, writing))
                return 0;
            continue;
        }
        if (moved <= 0 || (uint64_t)moved > count)
            return 0;
        offset += (size_t)moved;
    }
    return 1;
}

static int shape(uint64_t opcode, const uint64_t args[4], size_t name_length)
{
    if (args[3])
        return 0;
    if (opcode == 27) {
#ifdef AEFD_DEVELOPMENT_TIME
        return !args[0] && !args[1] && !args[2] && !name_length;
#else
        return 0;
#endif
    }
#ifdef AEFD_PACKAGE_HASH
    switch (opcode) {
#ifdef AEFD_PACKAGE_IMPORT
    case 25:
        return args[0] <= 16 && args[1] == name_length && name_length &&
               name_length <= 255 &&
#if defined(AEFD_RESCUE_DIRS) && defined(AEFD_ZSH_HELPER_ENTRY)
               (args[2] == 0700 || args[2] == 0755);
#else
               (args[2] == 0644 || args[2] == 0755);
#endif
    case 26: {
        size_t from = args[2] & 255;
        return args[0] <= 16 && args[1] == name_length && args[2] >> 8 <= 16 &&
               from && name_length > from && name_length - from <= 255;
    }
#endif
#ifdef AEFD_PACKAGE_QUERY
    case 16:
        return args[0] <= 16 && args[1] == name_length && name_length &&
               name_length <= 255 && !(args[2] & ~UINT64_C(0x1ff00ff));
    case 17:
        return aefd_file_selector(args[0]) && args[1] == name_length &&
               name_length <= AEFD_READ_MAX && !args[2];
    case 18:
        return aefd_file_selector(args[0]) && args[1] <= AEFD_READ_MAX &&
               !args[2] && !name_length;
    case 19:
    case 20:
    case 21:
    case 22:
        return args[0] <= 16 && args[1] == name_length && name_length &&
               name_length <= 255 &&
               args[2] <= (opcode == 19 ? 0777U : opcode == 22 ? 7U : 1U);
    case 23:
    case 24:
        return aefd_file_selector(args[0]) && !args[1] && !args[2] && !name_length;
#endif
    case 1:
        return args[0] <= 1 && args[1] == name_length && name_length &&
               name_length <= 255 && !args[2];
    case 8:
        return args[0] <= 7 && args[1] == name_length && name_length &&
               name_length <= 255 && !args[2];
    case 10:
    case 13:
        return !args[0] && args[1] == name_length && name_length &&
               name_length <= 255 && !args[2];
    case 9:
        return !args[0] && !args[1] && !args[2] && !name_length;
    case 14:
        return aefd_file_selector(args[0]) && !args[1] && !args[2] &&
               !name_length;
    case 7:
        return aefd_file_selector(args[0]) && aefd_file_selector(args[1]) &&
               !args[2] && !name_length;
    default:
        break;
    }
#endif

#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    if (opcode == 11)
        return 0; /* Typed entry retains the actual mutation receipt. */
    if (opcode == 12)
        return args[0] <= 1 && args[1] == name_length && name_length == 11 &&
               !args[2];
#endif
#ifdef AEFD_WRITE_WIRE
    if (opcode == 11)
        return 0; /* The typed entry must retain its mutation receipt. */
    if (opcode == 10)
        return args[0] <= 1 && args[1] == name_length && name_length >= 1 &&
               name_length <= 255 && args[2] <= 2;
#endif
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
    if (opcode == 13)
        return !args[0] && args[1] == name_length &&
               (name_length == 1 || name_length == 5) && !args[2];
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
    if (opcode == 8 || opcode == 10)
        return (opcode == 8 ? args[0] == 0 || args[0] == 4 : !args[0]) &&
               args[1] == name_length && name_length >= 1 &&
               name_length <= 255 && !args[2];
    if (opcode == 9)
        return !name_length && !args[0] && !args[1] && !args[2];
    if (opcode < 1 || opcode > 6)
        return 0;
#endif
    if (opcode == 1
#ifdef AEFD_CWD_WIRE
        || opcode == 8
#endif
    )
        return args[0] <= (opcode == 1 ? 1U : 0U) && args[1] == name_length &&
               name_length >= 1 && name_length <= 255 && !args[2];
    if (name_length)
        return 0;
#if defined(AEFD_DUP2_WIRE) || defined(AEFD_PACKAGE_HASH)
    if (opcode == 7)
        return args[0] < 16 && args[1] < 16 && !args[2];
#endif
    if (opcode < 2 || opcode > 6)
        return !args[0] && !args[1] && !args[2];
    if (!aefd_file_selector(args[0]))
        return 0;
    switch (opcode) {
    case 2:
        return args[1] <= AEFD_READ_MAX && !args[2];
    case 3:
        return args[2] <= 2;
    case 4:
        return args[1] < 16 && args[2] <= 1;
    case 5:
        return !args[1] && !args[2];
    case 6:
        return args[1] <= 1 && !args[2];
    default:
        return 0;
    }
}

static int stage_name(unsigned char out[256], uint64_t opcode,
                      const unsigned char *name, size_t length)
{
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
    if (opcode == 13) {
        if (!name || !((length == 1 && name[0] == '/') ||
                       (length == 5 && !memcmp(name, "/home", 5)))) {
            memset(out, 0, 256);
            return 0;
        }
        memcpy(out, name, length);
        memset(out + length, 0, 256 - length);
        return 1;
    }
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    if (opcode == 12) {
        if (!name || length != 11 || memcmp(name, "/home/probe", 11)) {
            memset(out, 0, 256);
            return 0;
        }
        memcpy(out, name, length);
        memset(out + length, 0, 256 - length);
        return 1;
    }
#endif
#ifdef AEFD_WRITE_WIRE
    if (opcode == 10)
        return aefd_home_name(out, name, length);
#else
    (void)opcode;
#endif
    return aefd_name(out, name, length);
}

int aefd_client_exchange(struct aefd_client *client, uint64_t opcode,
                         const uint64_t args[4], const unsigned char *name,
                         size_t name_length, struct aefd_reply *out)
{
    if (!client)
        return 0;
    if (!client->live || client->sequence == UINT64_MAX) {
        aefd_client_abort(client);
        return -1;
    }
    int path_call = opcode == 1;
#ifdef AEFD_PACKAGE_QUERY
    path_call = path_call || opcode == 16 || (opcode >= 19 && opcode <= 22);
#endif
#ifdef AEFD_PACKAGE_IMPORT
    path_call = path_call || opcode == 25;
#endif
#ifdef AEFD_PACKAGE_HASH
    path_call = path_call || opcode == 13;
#endif
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
    path_call = path_call || opcode == 13;
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
    path_call = path_call || opcode == 12;
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
    path_call = path_call || opcode == 8 || opcode == 10;
#endif
#ifdef AEFD_WRITE_WIRE
    path_call = path_call || opcode == 10;
#endif
#ifdef AEFD_CWD_WIRE
    path_call = path_call || opcode == 8;
#endif
    memset(client->workspace, 0, AEFD_READ_MAX);
    int data_call = 0;
#ifdef AEFD_PACKAGE_QUERY
    data_call = opcode == 17;
#endif
#ifdef AEFD_PACKAGE_IMPORT
    data_call = data_call || opcode == 26;
#endif
    if (!args || !out || !shape(opcode, args, name_length) ||
        (data_call && name_length && !name) ||
        (!path_call && !data_call && name) ||
        (path_call &&
         !stage_name(client->workspace, opcode, name, name_length)))
        return 0;
    if (data_call && name_length)
        memcpy(client->workspace, name, name_length);
    unsigned char frame[AEFD_FRAME];
    if (!aefd_request(frame, client->generation, client->sequence, opcode,
                      args)) {
        aefd_client_abort(client);
        return -1;
    }
    unsigned budget = AEFD_IO_BUDGET;
    size_t outgoing = ((name_length + 63U) / 64U) * 64U;
    struct aefd_reply reply;
    if (!transfer(client, frame, sizeof frame, 1, &budget) ||
        !transfer(client, client->workspace, outgoing, 1, &budget))
        goto retired;
    memset(client->workspace, 0, AEFD_READ_MAX);
    if (!transfer(client, frame, sizeof frame, 0, &budget) ||
        !aefd_decode(frame, sizeof frame, client->generation, client->sequence,
                     opcode, opcode == 2 || data_call
#ifdef AEFD_PACKAGE_QUERY
                         || opcode == 18
#endif
                         ? (size_t)args[1] : 0, &reply))
        goto retired;
#if defined(AEFD_DUP2_WIRE) || defined(AEFD_PACKAGE_HASH)
    if (opcode == 7 && !reply.status && reply.result != args[1])
        goto retired;
#endif
    size_t incoming = ((reply.body + 63U) / 64U) * 64U;
    if (!transfer(client, client->workspace, incoming, 0, &budget) ||
        !aefd_body(client->workspace, client->workspace, incoming, reply.body))
        goto retired;
#ifdef AEFD_DEVELOPMENT_TIME
    if (opcode == 27 && !reply.status &&
        (aefd_word(client->workspace, 0) > INT64_MAX ||
         aefd_word(client->workspace, 1) >= UINT64_C(1000000000)))
        goto retired;
#endif
#ifdef AEFD_CWD_WIRE
    if (opcode == 9 && !reply.status) {
        size_t length = reply.body;
        if (client->workspace[0] != '/' || client->workspace[length - 1])
            goto retired;
        size_t start = 1;
        for (size_t i = 1; i < length; ++i) {
            if (i + 1 < length && !client->workspace[i])
                goto retired;
            if (i + 1 == length || client->workspace[i] == '/') {
                size_t n = i - start;
                if ((!n && length != 2) ||
                    (n == 1 && client->workspace[start] == '.') ||
                    (n == 2 && client->workspace[start] == '.' &&
                     client->workspace[start + 1] == '.'))
                    goto retired;
                start = i + 1;
            }
        }
    }
#endif
#if defined(AEFD_ZSH_FILESYSTEM_BINDINGS) && !defined(AEFD_PACKAGE_HASH)
    if (!reply.status &&
        ((opcode == 9 &&
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
          !((reply.body == 2 && !memcmp(client->workspace, "/", 2)) ||
            (reply.body == 6 && !memcmp(client->workspace, "/home", 6)))) ||
#else
          (client->workspace[0] != '/' || client->workspace[1])) ||
#endif
         (opcode == 10 && (aefd_word(client->workspace, 0) != 2 ||
                           !aefd_word(client->workspace, 2) ||
                           !aefd_word(client->workspace, 3)))))
        goto retired;
#endif
    ++client->sequence;
    *out = reply;
    return 1;
retired:
    aefd_client_abort(client);
    return -1;
}

#if defined(AEFD_WRITE_WIRE) || defined(AEFD_ZSH_HOME_WRITE_BINDINGS) ||       \
    defined(AEFD_ZSH_HOME_REDIRECTION_BINDINGS)
int aefd_client_write(struct aefd_client *client, int fd,
                      const unsigned char *bytes, size_t count,
                      struct aefd_write_result *out)
{
    if (!out)
        return 0;
    struct aefd_write_result result = {.observation = AEFD_WRITE_NOT_SENT,
                                       .status = -22,
                                       .fd = fd,
                                       .requested = count};
    if (!client) {
        *out = result;
        return 0;
    }
    result.generation = client->generation;
    result.sequence = client->sequence;
    if (!client->live || client->sequence == UINT64_MAX) {
        aefd_client_abort(client);
        result.status = -5;
        result.file_closed = 1;
        result.file_cleanup = client->closed;
        *out = result;
        return -1;
    }
    memset(client->workspace, 0, AEFD_READ_MAX);
    if (!aefd_file_selector((uint64_t)fd) || !bytes || !count ||
        count > AEFD_READ_MAX
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
        || count > AEFD_NOTE_WRITE_MAX
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
        || count != 16 || memcmp(bytes, "AETHER-ZSH-HOME\n", 16)
#endif
    ) {
        *out = result;
        return 0;
    }
    memcpy(client->workspace, bytes, count);
    unsigned char frame[AEFD_FRAME];
    const uint64_t args[4] = {(uint64_t)fd, count, 0, 0};
    if (!aefd_request(frame, client->generation, client->sequence, 11, args)) {
        memset(client->workspace, 0, AEFD_READ_MAX);
        *out = result;
        return 0;
    }
    unsigned budget = AEFD_IO_BUDGET;
    result.observation = AEFD_WRITE_UNKNOWN;
    result.status = -5;
    if (!transfer(client, frame, 64, 1, &budget) ||
        !transfer(client, client->workspace, ((count + 63U) / 64U) * 64U, 1,
                  &budget))
        goto failed_write;
    memset(client->workspace, 0, AEFD_READ_MAX);
    if (!transfer(client, frame, 64, 0, &budget) ||
        !transfer(client, client->workspace, 64, 0, &budget) ||
        !aefd_write_decode(frame, client->workspace, 64, client->generation,
                           client->sequence, count, &result.remote))
        goto failed_write;
    result.observation = AEFD_WRITE_REMOTE;
    result.status = result.remote.status;
    ++client->sequence;
    memset(client->workspace, 0, AEFD_READ_MAX);
    if (result.remote.flags & 16U) {
        aefd_client_abort(client);
        result.file_closed = 1;
        result.file_cleanup = client->closed;
    }
    *out = result;
    return 1;
failed_write:
    aefd_client_abort(client);
    result.file_closed = 1;
    result.file_cleanup = client->closed;
    *out = result;
    return -1;
}
#endif

#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
int aefd_client_note_create(struct aefd_client *client,
                            const unsigned char *name, size_t length,
                            int cloexec, unsigned mode,
                            struct aefd_note_create_result *out)
{
    if (!out)
        return 0;
    struct aefd_note_create_result r = {.observation = AEFD_WRITE_NOT_SENT,
                                        .status = -22};
    if (!client) {
        *out = r;
        return 0;
    }
    r.generation = client->generation;
    r.sequence = client->sequence;
    if (!client->live || client->sequence == UINT64_MAX) {
        aefd_client_abort(client);
        r.status = -5;
        r.file_closed = 1;
        r.file_cleanup = client->closed;
        *out = r;
        return -1;
    }
    if (!name || length != sizeof(AEFD_NOTE_CREATE_PATH) - 1 ||
        memcmp(name, AEFD_NOTE_CREATE_PATH, length) || cloexec < 0 ||
        cloexec > 1 || mode != 0600) {
        *out = r;
        return 0;
    }
    unsigned char frame[64];
    uint64_t args[4] = {(uint64_t)cloexec, length, mode, 0};
    if (!aefd_request(frame, client->generation, client->sequence, 12, args)) {
        *out = r;
        return 0;
    }
    memset(client->workspace, 0, AEFD_READ_MAX);
    memcpy(client->workspace, name, length);
    unsigned budget = AEFD_IO_BUDGET;
    r.observation = AEFD_WRITE_UNKNOWN;
    r.status = -5;
    if (!transfer(client, frame, 64, 1, &budget) ||
        !transfer(client, client->workspace, 64, 1, &budget))
        goto failed_note;
    memset(client->workspace, 0, AEFD_READ_MAX);
    if (!transfer(client, frame, 64, 0, &budget) ||
        !transfer(client, client->workspace, 64, 0, &budget) ||
        !aefd_note_create_decode(frame, client->workspace, 64,
                                 client->generation, client->sequence,
                                 &r.remote))
        goto failed_note;
    r.observation = AEFD_WRITE_REMOTE;
    r.status = r.remote.status;
    ++client->sequence;
    memset(client->workspace, 0, AEFD_READ_MAX);
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
    /* A complete tag-zero denial describes no effect and needs no retirement.
     * The Owner alone remembers whether a mutating attempt was consumed. */
    if (r.status && r.remote.flags) {
#else
    if (r.status || (r.remote.flags & 16U)) {
#endif
        aefd_client_abort(client);
        r.file_closed = 1;
        r.file_cleanup = client->closed;
    }
    *out = r;
    return 1;
failed_note:
    aefd_client_abort(client);
    r.file_closed = 1;
    r.file_cleanup = client->closed;
    *out = r;
    return -1;
}
#endif
