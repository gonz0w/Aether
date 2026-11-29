/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual query FILE codec, local-table installation and write dispatch. */
#include "fd-table.h"
#include "fd-write.h"
#include <assert.h>
#include <errno.h>
#include <stdio.h>
struct fixture {
    unsigned char sent[8192], reply[8192];
    size_t sent_bytes, received, reply_bytes;
    unsigned closes, writes;
    uint64_t result, body;
    int64_t status;
    int bad_padding;
};
static int64_t send(void *context, const unsigned char *bytes, size_t count)
{
    struct fixture *f = context;
    assert(count <= sizeof(f->sent) - f->sent_bytes);
    memcpy(f->sent + f->sent_bytes, bytes, count);
    f->sent_bytes += count;
    ++f->writes;
    return (int64_t)count;
}
static int64_t receive(void *context, unsigned char *bytes, size_t count)
{
    struct fixture *f = context;
    if (!f->received) {
        memset(f->reply, 0, sizeof f->reply);
        memcpy(f->reply, AEFD_MAGIC, 8);
        aefd_put(f->reply, 1, (uint64_t)f->status);
        aefd_put(f->reply, 2, aefd_word(f->sent, 2));
        aefd_put(f->reply, 3, aefd_word(f->sent, 3));
        aefd_put(f->reply, 4, f->result);
        aefd_put(f->reply, 5, f->body);
        f->reply_bytes = 64 + ((f->body + 63) / 64) * 64;
        if (f->bad_padding) f->reply[f->reply_bytes - 1] = 1;
    }
    assert(count <= f->reply_bytes - f->received);
    memcpy(bytes, f->reply + f->received, count);
    f->received += count;
    return (int64_t)count;
}
static int wait(void *context, int writing) { (void)context; (void)writing; return 0; }
static struct aefd_close_result close_io(void *context)
{
    ++((struct fixture *)context)->closes;
    return (struct aefd_close_result){0, 0};
}
static void setup(struct fixture *f, struct aefd_client *client,
                  unsigned char workspace[4096])
{
    memset(f, 0, sizeof *f);
    memset(client, 0, sizeof *client);
    assert(aefd_client_init(client, (struct aefd_io){f, receive, send, wait, close_io}, workspace, 7));
}
int main(void)
{
    struct fixture f;
    struct aefd_client client;
    unsigned char workspace[4096];
    setup(&f, &client, workspace);
    struct aefd_bindings map = {.generation = 7};
    f.result = 0;
    assert(!memcmp(AEFD_MAGIC, "AEFP0009", 8));
    assert(aefd_table_query_open(&map, &client, 16, (const unsigned char *)"/tmp/file", 9, 2 | 4 | 8 | 64, 0600) == 0);
    assert(map.slots[0].kind == AEFD_BIND_FILE && map.slots[0].selector == 0 && map.slots[0].cloexec == 1);
    assert(aefd_word(f.sent, 1) == 16 && aefd_word(f.sent, 4) == 16 &&
        aefd_word(f.sent, 6) == ((UINT64_C(0600) << 16) | 2 | 4 | 8 | 64));
    assert(!memcmp(f.sent + 64, "/tmp/file", 9));
    for (size_t i = 73; i < f.sent_bytes; ++i) assert(!f.sent[i]);
    setup(&f, &client, workspace);
    map = (struct aefd_bindings){.generation = 7};
    for (unsigned i = 0; i < 16; ++i) map.slots[i] = (struct aefd_binding){AEFD_BIND_NULL, 1, 0, 0};
    assert(aefd_table_query_open(&map, &client, 16, (const unsigned char *)"file", 4, 1, 0) == -24);
    assert(!f.writes && !f.closes);
    setup(&f, &client, workspace);
    map = (struct aefd_bindings){.generation = 7};
    map.slots[0] = (struct aefd_binding){AEFD_BIND_FILE, 0, 0, 0};
    assert(aefd_table_query_open(&map, &client, 16, (const unsigned char *)"file", 4, 1, 0) == -5);
    assert(!client.live && f.closes == 1 && map.slots[0].kind == AEFD_BIND_FILE && !map.slots[1].kind);
    setup(&f, &client, workspace);
    map = (struct aefd_bindings){.generation = 7};
    map.slots[5] = (struct aefd_binding){AEFD_BIND_FILE, 0, 0, 0};
    const unsigned char input[] = {'A', 0, 'B'};
    f.result = sizeof input;
    assert(aefd_routed_write(&map, &client, NULL, 5, input, sizeof input) == 3);
    assert(aefd_word(f.sent, 1) == 17 && !aefd_word(f.sent, 4) && aefd_word(f.sent, 5) == 3);
    assert(!memcmp(f.sent + 64, input, 3));
    for (size_t i = 67; i < f.sent_bytes; ++i) assert(!f.sent[i]);
    setup(&f, &client, workspace);
    f.result = 4;
    assert(aefd_routed_write(&map, &client, NULL, 5, input, 3) == -5);
    assert(!client.live && f.closes == 1);
    setup(&f, &client, workspace);
    struct aefd_reply reply;
    const uint64_t args[4] = {0, 24, 0, 0};
    f.result = f.body = 24;
    f.bad_padding = 1;
    assert(aefd_client_exchange(&client, 18, args, NULL, 0, &reply) == -1);
    assert(!client.live && f.closes == 1);
    setup(&f, &client, workspace);
    const uint64_t invalid[4] = {16, 1, UINT64_C(1) << 48, 0};
    assert(aefd_client_exchange(&client, 16, invalid, (const unsigned char *)"x", 1, &reply) == 0);
    assert(!f.writes && client.live);
    puts("query FILE framing, installation, write and refusal controls pass");
    return 0;
}
