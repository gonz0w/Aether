/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include "root-provider.h"
#include "pool-bulk-lifetime.h"
#define CHUNK 131072
struct spa { int unused; };
typedef struct spa spa_t;
struct aether_zpl_view { unsigned dataset; };
static spa_t pool;
static const char *const root_names[] = {"rpool/ROOT", "rpool/ROOT/default", "rpool/ROOT/home"};
static const char *const names[] = {"filesystem.elf", "owner.bin", "zsh.elf", "boot-data.bin",
#ifdef AETHER_ROOT_SETTINGS
    "first-boot.bin",
#endif
    "installed.json"};
static const size_t lengths[] = {CHUNK + 17, 111, 201, 350,
#ifdef AETHER_ROOT_SETTINGS
    AETHER_INSTALL_SETTINGS_BYTES,
#endif
    71};
static unsigned char payload[AETHER_INSTALL_FILES][CHUNK + 17], stored[AETHER_INSTALL_FILES][CHUNK + 17];
static size_t staged[AETHER_INSTALL_FILES];
static unsigned present[AETHER_INSTALL_FILES], directory_present, views, count, fail_at, effects;
static unsigned creates, writes, retirements, receipt_created, readonly;
static unsigned corrupt, bad_uid, bad_parent, bad_links, alias, small, chunk_bad;
static unsigned home_present, home_bad, short_read;
static unsigned hidden, fixture_bad_write;
#define B_FALSE 0
static unsigned read_flushes, write_flushes;
static void arc_flush(spa_t *spa, int retry) {
    assert(spa == &pool && !retry && effects == retirements);
    if (views) ++read_flushes;
    else assert(!readonly && ++write_flushes == writes);
}
static unsigned event(void) { return ++count == fail_at ? EIO : 0; }
static int spa_writeable(spa_t *spa) { assert(spa == &pool); return !readonly; }
#ifdef AETHER_INSTALLED_SERVICE
#include "base-payload.h"
#else
static size_t base_size(unsigned index) { assert(index < AETHER_INSTALL_FILES); return lengths[index]; }
static int base_chunk(unsigned index, size_t offset, const unsigned char **bytes, size_t *length) {
    assert(index < AETHER_INSTALL_FILES && offset < lengths[index] && offset % CHUNK == 0);
    *bytes = payload[index] + offset;
    *length = lengths[index] - offset;
    if (*length > CHUNK) *length = CHUNK;
    if (chunk_bad) --*length;
    return 0;
}
#endif
static unsigned files(void) { unsigned n = hidden; for (unsigned i = 0; i < AETHER_INSTALL_FILES; ++i) n += present[i]; return n; }
static aether_zpl_node root(unsigned dataset) {
    return (aether_zpl_node){1, 11, 2 + (dataset == 1 ? directory_present : dataset == 2 ? home_present : 0), S_IFDIR | 0755};
}
static aether_zpl_node child(void) {
    return (aether_zpl_node){2, 12, 2 + files(), S_IFDIR | 0700};
}
static aether_zpl_node file(unsigned index) {
    return (aether_zpl_node){index + 3, index + 13, staged[index], S_IFREG | (index < 3 ? 0700 : 0600)};
}
static int open_view(spa_t *spa, const char *name, aether_zpl_view **out, unsigned write) {
    assert(spa == &pool && !views && write == !readonly);
    int error = event(); if (error) return error;
    *out = calloc(1, sizeof(**out)); assert(*out);
    (*out)->dataset = !strcmp(name, root_names[0]) ? 0 : !strcmp(name, root_names[1]) ? 1 : 2;
    ++views; return 0;
}
int aether_zpl_open_write(spa_t *spa, const char *name, aether_zpl_view **out) { return open_view(spa, name, out, 1); }
int aether_zpl_open(spa_t *spa, const char *name, aether_zpl_view **out) { return open_view(spa, name, out, 0); }
void aether_zpl_close(aether_zpl_view **view) { if (*view) { assert(views == 1); free(*view); *view = NULL; --views; } }
static void dmu_buf_user_evict_wait(void) { assert(!views); }
int aether_zpl_root(aether_zpl_view *view, aether_zpl_node *out) { assert(views == 1); int e = event(); if (!e) *out = root(view->dataset); return e; }
int aether_zpl_install_available(aether_zpl_view *view, uint64_t *bytes) { assert(view && !readonly); int e = event(); if (!e) *bytes = 16 * 1024 * 1024 - small; return e; }
int aether_zpl_install_getattr(aether_zpl_view *view, uint64_t object, uint64_t generation, aether_zpl_metadata *out) {
    assert(view && object >= 1 && object < AETHER_INSTALL_FILES + 3 && generation == object + 10);
    int e = event(); if (e) return e;
    aether_zpl_node node = object == 1 ? root(view->dataset) : object == 2 ? child() : file(object - 3);
    *out = (aether_zpl_metadata){.node = node, .parent = object <= 2 ? 1 : 2,
        .links = object == 1 ? 2 + (view->dataset == 1 ? directory_present : view->dataset == 2 ? home_present : 0) : object == 2 ? 2 : 1};
    if (object >= 3) {out->uid = bad_uid; out->parent += bad_parent; out->links += bad_links;}
    return 0;
}
int aether_zpl_getattr(aether_zpl_view *view, uint64_t object, uint64_t generation, aether_zpl_metadata *out) {
    assert(view && view->dataset == 2 && object >= 100 && object <= 101 && generation == object + 10);
    int e = event(); if (e) return e;
    *out = (aether_zpl_metadata){.node={object,generation,5,S_IFDIR|0700},
        .parent=1,.links=2,.uid=1000,.gid=1000};
    if(home_bad==1)out->uid=1;
    if(home_bad==2)out->parent=2;
    if(home_bad==3)out->links=3;
    if(home_bad==4)out->node.mode=S_IFREG|0700;
    return 0;
}
int aether_zpl_lookup(aether_zpl_view *view, uint64_t object, uint64_t generation, const unsigned char *name, size_t length, aether_zpl_node *out) {
    assert(view && (view->dataset == 1 || view->dataset == 2) && generation == object + 10);
    int e = event(); if (e) return e;
    if(view->dataset==2) {
        assert(object==1);
        unsigned i=length==3 && !memcmp(name,"pkg",3) ? 0 : length==4 && !memcmp(name,"home",4) ? 1 : 2;
        assert(i<2);if(i>=home_present)return ENOENT;
        *out=(aether_zpl_node){100+i,110+i,5,S_IFDIR|0700};
        if(home_bad==5 && i==1)*out=(aether_zpl_node){100,110,5,S_IFDIR|0700};
        return 0;
    }
    if (object == 1) {assert(length == 11 && !memcmp(name, "aether-base", 11)); if (!directory_present) return ENOENT; *out = child(); return 0;}
    assert(object == 2);
    if (hidden && length == 17 && !memcmp(name, "first-boot.hidden", 17)) { *out = file(4); return 0; }
    for (unsigned i = 0; i < AETHER_INSTALL_FILES; ++i) if (length == strlen(names[i]) && !memcmp(name, names[i], length)) {
        if (!present[i]) return ENOENT;
        *out = file(alias && i == 1 ? 0 : i); return 0;
    }
    return ENOENT;
}
int aether_zpl_mkdir(aether_zpl_view *view, uint64_t object, uint64_t generation, const unsigned char *name, size_t length, uint64_t uid, uint64_t gid, uint64_t seconds, uint64_t nanos, aether_zpl_node *out, aether_zpl_write_result *result) {
    assert(view && view->dataset == 1 && object == 1 && generation == 11 && !readonly && !uid && !gid && seconds == 200 && !nanos && length == 11 && !memcmp(name,"aether-base",11) && !directory_present);
    int e = event(); if (!e) {++directory_present; ++effects; *out = child(); *result = (aether_zpl_write_result){effects,0,2};} return e;
}
int aether_zpl_install_create(aether_zpl_view *view, uint64_t object, uint64_t generation, unsigned index, uint64_t seconds, uint64_t nanos, aether_zpl_node *out, aether_zpl_write_result *result) {
    assert(view && object == 2 && generation == 12 && !readonly && index < AETHER_INSTALL_FILES && !present[index] && index == files() && seconds == 200 && !nanos);
    if (index == AETHER_INSTALL_RECORD) for (unsigned i = 0; i < index; ++i) assert(!memcmp(stored[i],payload[i],lengths[i]));
    int e = event(); if (!e) {present[index] = 1; ++effects; ++creates; if (index == AETHER_INSTALL_RECORD) ++receipt_created; *out = file(index); *result = (aether_zpl_write_result){effects,0,2};} return e;
}
int aether_zpl_write(aether_zpl_view *view, uint64_t object, uint64_t generation, uint64_t offset, const void *bytes, size_t length, uint64_t seconds, uint64_t nanos, aether_zpl_write_result *result) {
    unsigned i = (unsigned)object - 3;
#ifdef AETHER_SETTINGS_FIXTURE
    assert(view && i == 4 && generation == object + 10 && offset == 16 && length == 1 && seconds == 200 && !nanos);
    assert(*(const unsigned char *)bytes == (stored[4][16] ^ 1));
    int e = event(); if (!e) { if (!fixture_bad_write) stored[4][16] ^= 1; ++effects; ++writes; *result = (aether_zpl_write_result){effects,1,2}; } return e;
#else
    assert(view && i < AETHER_INSTALL_FILES && !readonly && generation == object + 10 && offset == staged[i] && length && length <= CHUNK && offset + length <= lengths[i] && seconds == 200 && !nanos);
    assert(!memcmp(bytes, payload[i] + offset, length));
    int e = event(); if (!e) {memcpy(stored[i] + offset, bytes, length); staged[i] += length; ++effects; ++writes; *result = (aether_zpl_write_result){effects,length,2};} return e;
#endif
}
#ifdef AETHER_SETTINGS_FIXTURE
int aether_zpl_rename(aether_zpl_view *view, uint64_t directory, uint64_t dg, const unsigned char *from, size_t fl, const unsigned char *to, size_t tl, uint64_t object, uint64_t generation, uint64_t seconds, uint64_t nanos, aether_zpl_write_result *result) {
    assert(view && directory == 2 && dg == 12 && object == 7 && generation == 17 && seconds == 200 && !nanos);
    assert(fl == 14 && !memcmp(from,"first-boot.bin",14) && tl == 17 && !memcmp(to,"first-boot.hidden",17));
    int e = event(); if (!e) { if (!fixture_bad_write) { hidden = 1; present[4] = 0; } ++effects; *result = (aether_zpl_write_result){effects,0,2}; } return e;
}
#endif
int aether_zpl_read(aether_zpl_view *view, uint64_t object, uint64_t generation, uint64_t offset, void *bytes, size_t length, size_t *read) {
    unsigned i = (unsigned)object - 3;
    assert(view && i < AETHER_INSTALL_FILES && generation == object + 10 && length && length <= 4096 && offset + length <= staged[i]);
    int e = event(); if (!e) {memcpy(bytes, stored[i] + offset, length); if (corrupt && i == 0) ((unsigned char *)bytes)[0] ^= 1; *read = length - !!short_read;} return e;
}
int aether_pool_namespace0_retire(int error, uint64_t txg, uint64_t staged_bytes, uint64_t state) {
    assert(!error && !views && txg == effects && !staged_bytes && state == 2); int e = event(); if (!e) ++retirements; return e;
}
int aether_pool_service_bytes_retire(int error, uint64_t txg, uint64_t staged_bytes, uint64_t state, uint64_t expected) {
    assert(!error && !views && txg == effects && expected && expected <= CHUNK && staged_bytes == expected && state == 2); int e = event(); if (!e) ++retirements; return e;
}
#ifdef AETHER_SETTINGS_FIXTURE
static int fixture_time(clockid_t clock, struct timespec *out) {
    assert(clock == CLOCK_REALTIME); *out = (struct timespec){200,0}; return 0;
}
#define clock_gettime fixture_time
#endif
#include "root-install.inc"
static void reset(void) {
    memset(stored,0,sizeof(stored)); memset(staged,0,sizeof(staged)); memset(present,0,sizeof(present));
    directory_present = views = count = fail_at = effects = creates = writes = retirements = receipt_created = readonly = 0;
    read_flushes = write_flushes = 0;
#ifdef AETHER_ROOT_SETTINGS
    install_settings_ready = 0;
#endif
    corrupt = bad_uid = bad_parent = bad_links = alias = small = chunk_bad = 0;
    home_present = home_bad = short_read = 0;
    hidden = fixture_bad_write = 0;
#ifdef AETHER_SETTINGS_FIXTURE
    settings_fixture_consumed = 0;
#endif
}
#ifdef AETHER_INSTALLED_SERVICE
static void installed(void) {
    reset(); directory_present=1;
    for(unsigned i=0;i<AETHER_INSTALL_FILES;++i) {
        memcpy(stored[i],payload[i],lengths[i]);staged[i]=lengths[i];present[i]=1;
    }
}
int main(void) {
    for(unsigned i=0;i<AETHER_INSTALL_FILES;++i)memset(payload[i],'A'+i,sizeof(payload[i]));
#ifdef AETHER_SETTINGS_FIXTURE
    installed(); assert(!verify_install(&pool)); count = 0;
    assert(settings_fixture(&pool) == 200 + AETHER_SETTINGS_FIXTURE);
    assert(effects == 1 && retirements == 1 && !views && !install_settings_ready);
    unsigned completed = count;
    assert(settings_fixture(&pool) == 203 && count == completed);
    for (unsigned at = 1; at <= completed; ++at) {
        installed(); assert(!verify_install(&pool)); count = 0; fail_at = at;
        assert(settings_fixture(&pool) == 203 && !views && effects <= 1);
    }
    installed(); assert(!verify_install(&pool)); fixture_bad_write = 1;
    assert(settings_fixture(&pool) == 203 && !views);
    installed(); assert(settings_fixture(&pool) == 203 && !effects && !views);
    installed(); assert(!verify_install(&pool)); readonly = 1;
    assert(settings_fixture(&pool) == 203 && !effects && !views);
    installed(); assert(!verify_install(&pool)); short_read = 1;
    assert(settings_fixture(&pool) == 203 && !views && !install_settings_ready);
    return 0;
#else
    installed();assert(!verify_install(&pool)&&!views&&!effects);
    unsigned total=count;
    unsigned char actual[AETHER_INSTALL_SETTINGS_BYTES];
    assert(!aether_install_settings_read(actual,sizeof(actual)));
    assert(!memcmp(actual,stored[4],sizeof(actual)));
    assert(aether_install_settings_read(actual,sizeof(actual)-1)==EINVAL);
    assert(aether_install_settings_read(NULL,sizeof(actual))==EINVAL);
    /* No stale publication when a later verification loses the settings
     * file or encounters a damaged byte, even after a successful read. */
    for (unsigned missing = 0; missing <= 1; ++missing) {
        installed();
        assert(!verify_install(&pool));
        assert(!aether_install_settings_read(actual, sizeof(actual)));
        if (missing)
            present[4] = 0;
        else
            stored[4][16] ^= 1;
        assert(verify_install(&pool) == EIO && !views && !effects);
        memset(actual, 0x55, sizeof(actual));
        assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
        for (unsigned i = 0; i < sizeof(actual); ++i)
            assert(actual[i] == 0x55);
    }
    installed();home_present=2;assert(!verify_install(&pool)&&!views&&!effects);
    unsigned populated=count;
    for (unsigned filled = 0; filled <= 1; ++filled) {
        for (unsigned at = 1; at <= (filled ? populated : total); ++at) {
            installed();
            home_present = filled ? 2 : 0;
            fail_at = at;
            assert(verify_install(&pool) && !views && !effects);
            assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
        }
    }
    for (unsigned i = 0; i < AETHER_INSTALL_FILES; ++i) {
        installed();
        stored[i][lengths[i] - 1] ^= 1;
        assert(verify_install(&pool) && !views);
        assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
    }
    unsigned *bad[]={&bad_uid,&bad_parent,&bad_links,&alias,&short_read};
    for(unsigned i=0;i<sizeof(bad)/sizeof(*bad);++i){installed();*bad[i]=1;assert(verify_install(&pool)&&!views);}
    installed();home_present=1;assert(verify_install(&pool)&&!views);
    assert(aether_install_settings_read(actual,sizeof(actual))==EIO);
    for(unsigned i=1;i<=5;++i){installed();home_present=2;home_bad=i;assert(verify_install(&pool)&&!views);}
    installed();present[AETHER_INSTALL_RECORD]=0;assert(verify_install(&pool)&&!views);
    installed();readonly=1;assert(verify_install(&pool)==EROFS&&!views&&!effects);
    return 0;
#endif
}
#else
int main(void) {
    for (unsigned i = 0; i < AETHER_INSTALL_FILES; ++i) memset(payload[i], 'A' + i, sizeof(payload[i]));
    struct timespec now = {200,0};
    reset(); assert(!create_install(&pool,&now)); assert(!verify_install(&pool));
    assert(!views && creates == AETHER_INSTALL_FILES && writes == AETHER_INSTALL_FILES + 1 && receipt_created == 1 && effects == retirements);
    assert(write_flushes == AETHER_INSTALL_FILES + 1 && read_flushes == AETHER_INSTALL_FILES * 2 + 1);
#ifdef AETHER_ROOT_SETTINGS
    unsigned char actual[AETHER_INSTALL_SETTINGS_BYTES];
    memset(actual, 0x55, sizeof(actual));
    assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
    assert(actual[0] == 0x55);
#endif
    unsigned complete = count;
#ifdef AETHER_ROOT_SETTINGS
    unsigned before_cold = count;
#endif
    readonly = 1; assert(!verify_install(&pool));
    assert(write_flushes == AETHER_INSTALL_FILES + 1 && read_flushes == AETHER_INSTALL_FILES * 3 + 2);
#ifdef AETHER_ROOT_SETTINGS
    assert(!aether_install_settings_read(actual, sizeof(actual)));
    assert(!memcmp(actual, stored[4], sizeof(actual)));
    assert(aether_install_settings_read(actual, sizeof(actual)-1) == EINVAL);
    assert(aether_install_settings_read(NULL, sizeof(actual)) == EINVAL);
    unsigned cold_count = count - before_cold;
    for (unsigned at = 1; at <= cold_count; ++at) {
        reset(); assert(!create_install(&pool,&now));
        readonly = 1; count = 0; fail_at = at;
        int error = verify_install(&pool);
        assert(error && !views);
        memset(actual, 0x55, sizeof(actual));
        assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
        assert(actual[0] == 0x55);
    }
#endif
    for (unsigned at = 1; at <= complete; ++at) {reset(); fail_at = at;
        int e = create_install(&pool,&now); if (!e) e = verify_install(&pool);
        assert(e && !views);
    }
    reset(); small = 1; assert(create_install(&pool,&now) == ENOSPC && !effects && !views);
    unsigned *bad[] = {&corrupt,&bad_uid,&bad_parent,&bad_links,&chunk_bad};
    for (unsigned i = 0; i < sizeof(bad)/sizeof(*bad); ++i) {reset(); *bad[i] = 1;
        assert(create_install(&pool,&now) && !receipt_created && !views);
    }
    reset(); assert(!create_install(&pool,&now)); alias = 1; assert(verify_install(&pool) && !views);
    reset(); assert(!create_install(&pool,&now)); stored[AETHER_INSTALL_RECORD][0] ^= 1; readonly = 1;
    assert(verify_install(&pool) && !views);
    reset(); assert(!create_install(&pool,&now)); present[AETHER_INSTALL_RECORD] = 0;
    assert(verify_install(&pool) && !views);
#ifdef AETHER_ROOT_SETTINGS
    reset(); assert(!create_install(&pool,&now)); present[4] = 0; readonly = 1;
    assert(verify_install(&pool) && !views);
    assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
    reset(); assert(!create_install(&pool,&now)); stored[4][0] ^= 1; readonly = 1;
    assert(verify_install(&pool) && !views);
    assert(aether_install_settings_read(actual, sizeof(actual)) == EIO);
#endif
    return 0;
}
#endif
