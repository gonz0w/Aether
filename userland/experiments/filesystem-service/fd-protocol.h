/* SPDX-License-Identifier: BSD-2-Clause */
#ifndef AETHER_FD_PROTOCOL_H
#define AETHER_FD_PROTOCOL_H
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#if defined(AEFD_DEVELOPMENT_TIME) && \
    (!defined(AEFD_DEVELOPMENT) || !defined(AEFD_PACKAGE_IMPORT))
#error "development time requires its closed development import provider"
#endif

#ifdef AEFD_PACKAGE_IMPORT
#ifndef AEFD_PACKAGE_QUERY
#error "package import requires the package query transport"
#endif
#define AEFD_SOURCE_COUNT 17U
#define AEFD_PIPE_COUNT 7U
#define AEFD_PEER_COUNT 9U
#define AEFD_PIPE_GENERATIONS 64U
#define AEFD_PID_STRIDE 11U
#if defined(AEFD_DEVELOPMENT_CC) || defined(AEFD_CC_GENERATIONS)
#define AEFD_PROCESS_GENERATIONS 96U
#else
#define AEFD_PROCESS_GENERATIONS 48U
#endif
/* Owner namespace nodes are zero-based; metadata publishes node + 1. */
#define AEFD_METADATA_INODE_MAX 108U
#elif defined(AEFD_PACKAGE_QUERY)
#define AEFD_SOURCE_COUNT 11U
#define AEFD_PIPE_COUNT 4U
#define AEFD_PEER_COUNT 5U
#define AEFD_PIPE_GENERATIONS 15U
#define AEFD_PID_STRIDE 7U
#define AEFD_PROCESS_GENERATIONS 15U
#define AEFD_METADATA_INODE_MAX 35U
#else
#define AEFD_SOURCE_COUNT 7U
#define AEFD_PIPE_COUNT 2U
#define AEFD_PEER_COUNT 4U
#define AEFD_PIPE_GENERATIONS 9U
#define AEFD_PID_STRIDE 7U
#define AEFD_PROCESS_GENERATIONS 15U
#define AEFD_METADATA_INODE_MAX 8U
#endif
#define AEFD_HISTORY_OFFSET (176U + 16U * AEFD_SOURCE_COUNT)
#define AEFD_FACTORY_OFFSET (AEFD_HISTORY_OFFSET + 4U * AEFD_PIPE_COUNT)
#define AEFD_CREDENTIAL_OFFSET (AEFD_FACTORY_OFFSET + 8U)
#define AEFD_ROLE_OFFSET (AEFD_FACTORY_OFFSET + 24U)
#define AEFD_MAX_CHILD_PID (AEFD_PID_STRIDE * AEFD_PROCESS_GENERATIONS + AEFD_PEER_COUNT + 1U)
#ifdef AEFD_PACKAGE_IMPORT
#define AEFD_HASH_ROLE_MAX 3U
#define AEFD_HASH_PROCESS_ROLE(role) ((role) == 1 || (role) == 3)
#else
#define AEFD_HASH_ROLE_MAX 2U
#define AEFD_HASH_PROCESS_ROLE(role) ((role) == 1)
#endif

#if defined(AEFD_ZSH_OPERATOR_NOTE_BINDINGS) &&                                \
    !defined(AEFD_ZSH_HOME_CWD_EXEC_BINDINGS)
#error "operator note requires the closed home CWD execution provider"
#endif
#if defined(AEFD_ZSH_HOME_CWD_EXEC_BINDINGS) &&                                \
    !defined(AEFD_ZSH_HOME_CWD_BINDINGS)
#error "home CWD execution requires the closed home CWD provider"
#endif
#if defined(AEFD_ZSH_HOME_CWD_BINDINGS) &&                                     \
    !defined(AEFD_ZSH_LOGIN_STARTUP_BINDINGS)
#error "home CWD requires the closed login startup provider"
#endif
#ifdef AEFD_ZSH_LOGIN_STARTUP_BINDINGS
#ifndef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
#error "login startup requires the closed home redirection provider"
#endif
#define AEFD_HOME_PROFILE_PATH "/home/.zprofile"
#else
#define AEFD_HOME_PROFILE_PATH "/home/note"
#endif

#if defined(AEFD_ZSH_HOME_REDIRECTION_BINDINGS) &&                             \
    defined(AEFD_ZSH_HOME_WRITE_BINDINGS)
#error "home redirection excludes the historical helper-write profile"
#endif
#if defined(AEFD_ZSH_HOME_WRITE_BINDINGS) ||                                   \
    defined(AEFD_ZSH_HOME_REDIRECTION_BINDINGS)
#ifndef AEFD_ZSH_PROCESS_BINDINGS
#define AEFD_ZSH_PROCESS_BINDINGS
#endif
#endif
#ifdef AEFD_ZSH_PROCESS_BINDINGS
#ifndef AEFD_FORK_BINDINGS
#define AEFD_FORK_BINDINGS
#endif
#ifndef AEFD_EXEC_BINDINGS
#define AEFD_EXEC_BINDINGS
#endif
#ifndef AEFD_ZSH_FILESYSTEM_BINDINGS
#define AEFD_ZSH_FILESYSTEM_BINDINGS
#endif
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
#if defined(AEFD_PATH_WIRE) || defined(AEFD_DUP2_WIRE) ||                      \
    defined(AEFD_CWD_WIRE) || defined(AEFD_WRITE_WIRE) ||                      \
    defined(AEFD_EXEC_WIRE) ||                                                 \
    (!defined(AEFD_ZSH_PROCESS_BINDINGS) &&                                    \
     (defined(AEFD_FORK_BINDINGS) || defined(AEFD_EXEC_BINDINGS)))
#error "Zsh filesystem selection excludes historical authority profiles"
#endif
#ifndef AEFD_TERMINAL_CANONICAL_BINDINGS
#define AEFD_TERMINAL_CANONICAL_BINDINGS
#endif
#endif

#if defined(AEFD_CWD_WIRE) && !defined(AEFD_DUP2_WIRE)
#error "AEFD_CWD_WIRE requires AEFD_DUP2_WIRE"
#endif
#if defined(AEFD_WRITE_WIRE) &&                                                \
    (!defined(AEFD_PATH_WIRE) || !defined(AEFD_DUP2_WIRE) ||                   \
     defined(AEFD_CWD_WIRE))
#error "AEFD_WRITE_WIRE requires path/dup2 without CWD"
#endif
/* Trusted matching build selection only; never negotiate from peer bytes. */
#ifdef AEFD_DUP2_WIRE
#ifndef AEFD_PATH_WIRE
#error "AEFD_DUP2_WIRE requires AEFD_PATH_WIRE"
#endif
#ifdef AEFD_CWD_WIRE
#define AEFD_MAGIC "AEFP0003"
#else
#ifdef AEFD_WRITE_WIRE
#define AEFD_MAGIC "AEFW0001"
#else
#define AEFD_MAGIC "AEFP0002"
#endif
#endif
#define AEFD_FIRST_FILE 0
#define AEFD_MAP_MAGIC "AEFDT002"
#define AEFD_STARTUP_MAGIC "AEFDB002"
#define AEFD_FORK_MAGIC "AEFORK02"
#define AEFD_EXEC_MAGIC "AEEXEC02"
#else
#define AEFD_FIRST_FILE 3
#define AEFD_MAP_MAGIC "AEFDT001"
#define AEFD_STARTUP_MAGIC "AEFDB001"
#define AEFD_FORK_MAGIC "AEFORK01"
#define AEFD_EXEC_MAGIC "AEEXEC01"
#ifdef AEFD_PATH_WIRE
#define AEFD_MAGIC "AEFP0001"
#else
#define AEFD_MAGIC "AEFD0001"
#endif
#endif
/* Closed descriptor qualification profile; transport operations stay unchanged.
 */
#if defined(AMK_NATIVE_TTY_CANONICAL_PROBE) &&                                 \
    !defined(AEFD_TERMINAL_CANONICAL_BINDINGS)
#define AEFD_TERMINAL_CANONICAL_BINDINGS
#endif
#ifdef AEFD_TERMINAL_CANONICAL_BINDINGS
#ifndef AEFD_TERMINAL_SIGNAL_BINDINGS
#define AEFD_TERMINAL_SIGNAL_BINDINGS
#endif
#endif
#if defined(AMK_NATIVE_TTY_SIGNAL_PROBE) &&                                    \
    !defined(AEFD_TERMINAL_SIGNAL_BINDINGS)
#define AEFD_TERMINAL_SIGNAL_BINDINGS
#endif
#ifdef AEFD_TERMINAL_SIGNAL_BINDINGS
#ifndef AEFD_TERMINAL_MODE_BINDINGS
#define AEFD_TERMINAL_MODE_BINDINGS
#endif
#endif
#if defined(AMK_NATIVE_TTY_MODE_PROBE) && !defined(AEFD_TERMINAL_MODE_BINDINGS)
#define AEFD_TERMINAL_MODE_BINDINGS
#endif
#ifdef AEFD_TERMINAL_MODE_BINDINGS
#ifndef AEFD_TERMINAL_DUPLEX_BINDINGS
#define AEFD_TERMINAL_DUPLEX_BINDINGS
#endif
#ifndef AEFD_EXTERNAL_STARTUP
#define AEFD_EXTERNAL_STARTUP
#endif
#endif
#if defined(AMK_NATIVE_TTY_DUPLEX_PROBE) &&                                    \
    !defined(AEFD_TERMINAL_DUPLEX_BINDINGS)
#define AEFD_TERMINAL_DUPLEX_BINDINGS
#endif
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
#ifndef AEFD_TERMINAL_BINDINGS
#define AEFD_TERMINAL_BINDINGS
#endif
#if !defined(AEFD_ZSH_PROCESS_BINDINGS) &&                                     \
    (defined(AEFD_FORK_BINDINGS) || defined(AEFD_EXEC_WIRE))
#error "duplex qualification excludes fork and exec"
#endif
#endif
#if defined(AMK_NATIVE_TTY_DESCRIPTOR_PROBE) && !defined(AEFD_TERMINAL_BINDINGS)
#define AEFD_TERMINAL_BINDINGS
#endif
#ifdef AEFD_TERMINAL_BINDINGS
#ifdef AEFD_DUP2_WIRE
#error "terminal bindings cannot select the file16 startup profile"
#endif
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAP_MAGIC "AEFDT003"
#define AEFD_STARTUP_MAGIC "AEFDB003"
#endif
#ifdef AEFD_TERMINAL_DUPLEX_BINDINGS
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAP_MAGIC "AEFDT004"
#define AEFD_STARTUP_MAGIC "AEFDB004"
#endif
#ifdef AEFD_TERMINAL_MODE_BINDINGS
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAP_MAGIC "AEFDT005"
#define AEFD_STARTUP_MAGIC "AEFDB005"
#define AEFD_MODE_CONTROL UINT32_C(0x7d000001)
#endif
#ifdef AEFD_TERMINAL_SIGNAL_BINDINGS
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAP_MAGIC "AEFDT006"
#define AEFD_STARTUP_MAGIC "AEFDB006"
#define AEFD_MODE_BITS 3U
#else
#define AEFD_MODE_BITS 1U
#endif
#ifdef AEFD_TERMINAL_CANONICAL_BINDINGS
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAP_MAGIC "AEFDT007"
#define AEFD_STARTUP_MAGIC "AEFDB007"
#endif
#ifdef AEFD_TERMINAL_CANONICAL_BINDINGS
#define AEFD_VALID_MODE_BITS(value)                                            \
    ((value) <= AEFD_MODE_BITS || (value) == 7U || (value) == 11U)
#else
#define AEFD_VALID_MODE_BITS(value) ((value) <= AEFD_MODE_BITS)
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
#undef AEFD_MAGIC
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAGIC "AEFP0004"
#define AEFD_MAP_MAGIC "AEFDT008"
#define AEFD_STARTUP_MAGIC "AEFDB008"
#endif
#ifdef AEFD_ZSH_PROCESS_BINDINGS
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#define AEFD_MAP_MAGIC "AEFDT009"
#define AEFD_STARTUP_MAGIC "AEFDB009"
#endif
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
#undef AEFD_MAGIC
#define AEFD_MAGIC "AEFP0005"
#endif
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
#undef AEFD_MAGIC
#define AEFD_MAGIC "AEFP0006"
#endif
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
#undef AEFD_MAGIC
#define AEFD_MAGIC "AEFP0007"
#endif
#ifdef AEFD_PACKAGE_HASH
#undef AEFD_MAGIC
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#ifdef AEFD_PACKAGE_QUERY
#define AEFD_MAGIC "AEFP0009"
#else
#define AEFD_MAGIC "AEFP0008"
#endif
#define AEFD_MAP_MAGIC "AEFDT010"
#define AEFD_STARTUP_MAGIC "AEFDB010"
#define AEFD_IDENTITY_MAGIC "AEFSH002"
#else
#define AEFD_IDENTITY_MAGIC "AEFSH001"
#endif
#define AEFD_FRAME 64U
#define AEFD_READ_MAX 4096U
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
#define AEFD_NOTE_CREATE_PATH "/home/note"
#define AEFD_NOTE_WRITE_MAX 256U
#else
#define AEFD_NOTE_CREATE_PATH AEFD_HOME_PROFILE_PATH
#define AEFD_NOTE_WRITE_MAX 16U
#endif

static inline int aefd_file_selector(uint64_t value)
{
#ifdef AEFD_PACKAGE_QUERY
    return value < 16;
#else
    return value - (uint64_t)AEFD_FIRST_FILE < (uint64_t)(16 - AEFD_FIRST_FILE);
#endif
}
struct aefd_reply {
    int64_t status;
    uint64_t result;
    size_t body;
};
static inline uint64_t aefd_word(const unsigned char *p, unsigned index)
{
    uint64_t value = 0;
    for (unsigned i = 0; i < 8; ++i)
        value |= (uint64_t)p[index * 8U + i] << (i * 8U);
    return value;
}
static inline void aefd_put(unsigned char *p, unsigned index, uint64_t value)
{
    for (unsigned i = 0; i < 8; ++i)
        p[index * 8U + i] = (unsigned char)(value >> (i * 8U));
}
/* Pure codec only; callers own/authenticate transport and sequence lifetime.
 * All pointer ranges must be valid; this function initializes the whole frame.
 */
static inline int aefd_request(unsigned char out[AEFD_FRAME],
                               uint64_t generation, uint64_t sequence,
                               uint64_t opcode, const uint64_t args[4])
{
    if (!out || !args)
        return 0;
    memset(out, 0, AEFD_FRAME);
    if (!generation || !sequence || sequence == UINT64_MAX)
        return 0;
    memcpy(out, AEFD_MAGIC, 8);
    aefd_put(out, 1, opcode);
    aefd_put(out, 2, generation);
    aefd_put(out, 3, sequence);
    for (unsigned i = 0; i < 4; ++i)
        aefd_put(out, i + 4U, args[i]);
    return 1;
}
/* Full padded component or explicitly selected canonical root path; no CWD. */
static inline int aefd_name(unsigned char out[256], const unsigned char *name,
                            size_t length)
{
    if (!out)
        return 0;
    if (!name || !length || length > 255) {
        memset(out, 0, 256);
        return 0;
    }
#ifdef AEFD_PACKAGE_HASH
    for (size_t i = 0; i < length; ++i)
        if (!name[i])
            goto invalid_name;
#elif defined(AEFD_ZSH_FILESYSTEM_BINDINGS)
    /* This literal alias is the selected ncurses lookup, not normalization. */
    static const char *const allowed[] = {"/home/.terminfo",
                                          "/home/.terminfo/v/vt100",
                                          "/home/.terminfo/./v/vt100"
#ifdef AEFD_ZSH_HOME_REDIRECTION_BINDINGS
                                          ,
                                          AEFD_HOME_PROFILE_PATH
#ifdef AEFD_ZSH_HOME_CWD_BINDINGS
                                          ,
                                          ".zprofile"
#endif
#ifdef AEFD_ZSH_OPERATOR_NOTE_BINDINGS
                                          ,
                                          AEFD_NOTE_CREATE_PATH
#endif
#endif
    };
    int found = 0;
    for (unsigned i = 0; i < sizeof(allowed) / sizeof(allowed[0]); ++i)
        if (strlen(allowed[i]) == length && !memcmp(name, allowed[i], length))
            found = 1;
    if (!found)
        goto invalid_name;
#elif defined(AEFD_CWD_WIRE)
    for (size_t i = 0; i < length; ++i)
        if (!name[i])
            goto invalid_name;
#elif defined(AEFD_PATH_WIRE)
    size_t start = name[0] == '/' ? 1U : 0U;
    /* '/' is a directory; the service supplies EISDIR, not a fabricated file.
     */
    for (size_t i = start; i <= length; ++i) {
        if (i < length && !name[i])
            goto invalid_name;
        if (i == length || name[i] == '/') {
            size_t part = i - start;
            if ((!part && length != 1) || (part == 1 && name[start] == '.') ||
                (part == 2 && name[start] == '.' && name[start + 1] == '.'))
                goto invalid_name;
            start = i + 1;
        }
    }
#else
    if ((length == 1 && name[0] == '.') ||
        (length == 2 && name[0] == '.' && name[1] == '.'))
        goto invalid_name;
    for (size_t i = 0; i < length; ++i)
        if (!name[i] || name[i] == '/')
            goto invalid_name;
#endif
    memmove(out, name, length);
    memset(out + length, 0, 256 - length);
    return 1;
invalid_name:
    memset(out, 0, 256);
    return 0;
}
/* Header validation only. Publish output once all checks pass. Body must still
 * be completely received and validated before a read result can be consumed. */
static inline int aefd_decode(const unsigned char *frame, size_t length,
                              uint64_t generation, uint64_t sequence,
                              uint64_t opcode, size_t requested,
                              struct aefd_reply *out)
{
    if (!frame || !out || length != AEFD_FRAME || !generation || !sequence ||
        sequence == UINT64_MAX || memcmp(frame, AEFD_MAGIC, 8) ||
        aefd_word(frame, 2) != generation || aefd_word(frame, 3) != sequence ||
        aefd_word(frame, 6) || aefd_word(frame, 7))
        return 0;
    uint64_t raw = aefd_word(frame, 1);
    int64_t status = raw <= INT64_MAX
                         ? (int64_t)raw
                         : INT64_MIN + (int64_t)(raw - (UINT64_C(1) << 63));
    uint64_t result = aefd_word(frame, 4), body = aefd_word(frame, 5);
    if (status) {
        if (status > 0 || status < -INT64_C(2147483647) || result || body)
            return 0;
    } else {
        switch (opcode) {
#ifdef AEFD_DEVELOPMENT_TIME
        case 27:
            if (result || body != 16)
                return 0;
            break;
#endif
#ifdef AEFD_PACKAGE_QUERY
        case 16:
            if (!aefd_file_selector(result) || body)
                return 0;
            break;
        case 17:
            if (requested > AEFD_READ_MAX || result > requested || body)
                return 0;
            break;
        case 18:
            if (requested > AEFD_READ_MAX || result > requested || body != result)
                return 0;
            break;
        case 21:
            if (result < 1 || result > AEFD_METADATA_INODE_MAX || body != 112)
                return 0;
            break;
#ifdef AEFD_PACKAGE_IMPORT
        case 25:
        case 26:
#endif
        case 19:
        case 20:
        case 22:
        case 23:
            if (result || body)
                return 0;
            break;
        case 24:
            if (result & ~UINT64_C(163) || body)
                return 0;
            break;
#endif
        case 1:
#ifdef AEFD_ZSH_HOME_WRITE_BINDINGS
        case 12:
#endif
#ifdef AEFD_WRITE_WIRE
        case 10:
#endif
        case 4:
#if defined(AEFD_DUP2_WIRE) || defined(AEFD_PACKAGE_HASH)
        case 7:
#endif
            if (!aefd_file_selector(result) || body)
                return 0;
            break;
        case 2:
            if (requested > AEFD_READ_MAX || result > requested ||
                body != result)
                return 0;
            break;
#ifdef AEFD_CWD_WIRE
        case 9:
            if (result < 2 || result > 256 || body != result)
                return 0;
            break;
#endif
#ifdef AEFD_ZSH_FILESYSTEM_BINDINGS
        case 8:
            if (result || body)
                return 0;
            break;
        case 9:
#ifdef AEFD_PACKAGE_HASH
            if (result || body < 2 || body > 256)
#elif defined(AEFD_ZSH_HOME_CWD_BINDINGS)
            if (result || (body != 2 && body != 6))
#else
            if (result || body != 2)
#endif
                return 0;
            break;
#if defined(AEFD_ZSH_HOME_CWD_BINDINGS) || defined(AEFD_PACKAGE_HASH)
        case 13:
            if (result || body)
                return 0;
            break;
#endif
        case 10:
#ifdef AEFD_PACKAGE_HASH
        case 14:
            if (result < 1 || result > AEFD_METADATA_INODE_MAX || body != 112)
#else
            if (result || body != 32)
#endif
                return 0;
            break;
#endif
        case 3:
            if (result > INT64_MAX || body)
                return 0;
            break;
        case 5:
        case 6:
#ifdef AEFD_CWD_WIRE
        case 8:
#endif
            if (result || body)
                return 0;
            break;
        default:
            return 0;
        }
    }
    struct aefd_reply value = {status, result, (size_t)body};
    *out = value;
    return 1;
}
/* Caller supplies initialized complete padded input and a valid4096-byte
 * output. Allows overlap. Every rejected body clears the complete output. No
 * I/O/retry. */
static inline int aefd_body(unsigned char out[AEFD_READ_MAX],
                            const unsigned char *body, size_t length,
                            size_t count)
{
    if (!out)
        return 0;
    if (count > AEFD_READ_MAX || length != ((count + 63U) / 64U) * 64U ||
        (length && !body)) {
        memset(out, 0, AEFD_READ_MAX);
        return 0;
    }
    for (size_t i = count; i < length; ++i) {
        if (body[i]) {
            memset(out, 0, AEFD_READ_MAX);
            return 0;
        }
    }
    if (count)
        memmove(out, body, count);
    memset(out + count, 0, AEFD_READ_MAX - count);
    return 1;
}

#ifdef AEFD_PACKAGE_QUERY
#ifndef AEFD_PACKAGE_HASH
#error "query bindings require the package hash transport"
#endif
#ifdef AEFD_PACKAGE_MAWK
#error "query bindings exclude the earlier mawk checkpoint"
#endif
#undef AEFD_MAP_MAGIC
#undef AEFD_STARTUP_MAGIC
#undef AEFD_MAGIC
#define AEFD_MAGIC "AEFP0009"
#ifdef AEFD_PACKAGE_IMPORT
#define AEFD_MAP_MAGIC "AEFDT012"
#define AEFD_STARTUP_MAGIC "AEFDB012"
#else
#define AEFD_MAP_MAGIC "AEFDT011"
#define AEFD_STARTUP_MAGIC "AEFDB011"
#endif
#endif
#endif
