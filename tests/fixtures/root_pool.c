/* SPDX-License-Identifier: BSD-2-Clause */
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include "volume.h"
#include "zpl-roots.h"
#include "zpl-mutate.h"
#include "pool-bulk-lifetime.h"
#include "pool-flow-witness.h"
#ifdef AETHER_INSTALLED_SERVICE
#include "home-native.h"
#endif
#define B_FALSE 0
#define FTAG ((void *)1)
#define SPA_VERSION_FEATURES 5000
#define SPA_FEATURES 3
#define ZPROP_SRC_LOCAL 1
#define ZFS_CANMOUNT_OFF 0
#define ZFS_CANMOUNT_NOAUTO 2
#define NV_UNIQUE_NAME 1
#define ZPROP_VALUE "value"
#define ZPOOL_CONFIG_TYPE "type"
#define ZPOOL_CONFIG_PATH "path"
#define ZPOOL_CONFIG_ASHIFT "ashift"
#define ZPOOL_CONFIG_CHILDREN "children"
#define ZPOOL_CONFIG_POOL_GUID "pool_guid"
#define ZPOOL_CONFIG_GUID "guid"
#define VDEV_TYPE_ROOT "root"
#define VDEV_TYPE_FILE "file"
typedef int spa_feature_t;
typedef struct nvlist { int kind; } nvlist_t;
typedef struct vdev vdev_t;
struct vdev { uint64_t vdev_guid, vdev_asize, vdev_ashift; int vdev_islog;
    const char *vdev_path; struct {const char *vdev_op_type;} *vdev_ops;
    unsigned vdev_children; vdev_t **vdev_child; };
typedef struct spa {vdev_t *spa_root_vdev;} spa_t;
struct aether_zpl_view { int dataset; };
static int failure_error = EIO, create_at, mutation_at, write_at, export_at;
static int calls, failure, present, borrows, views, exports, evictions, writes;
static int markers, marker_written, readonly, corrupt, feature, namespace_busy;
static int root_bad, props_bad, guids_bad, hook_bad;
#ifdef AETHER_INSTALLED_SERVICE
static int verified, served, service_error, protocol_bad, ordered_service;
static int readonly_properties, ordered_checks, export_calls, export_retained;
#endif
static struct {const char *vdev_op_type;} leaf_ops = {VDEV_TYPE_FILE};
static vdev_t disk = {.vdev_guid=43,.vdev_asize=265289728,.vdev_ashift=9,
    .vdev_path=AETHER_VOLUME_PATH};
static vdev_t *children[] = {&disk};
static vdev_t tree = {.vdev_children=1,.vdev_child=children};
static spa_t pool = {.spa_root_vdev=&tree};
static int event(void) {return ++calls == failure ? failure_error : 0;}
static void spa_namespace_enter(void *tag) {(void)tag;}
static void spa_namespace_exit(void *tag) {(void)tag;}
static spa_t *spa_next(spa_t *prev) {return !prev && (present || namespace_busy) ? &pool : NULL;}
static spa_t *spa_lookup(const char *name) {assert(!strcmp(name,"rpool"));return present?&pool:NULL;}
static const char *spa_name(spa_t *spa) {assert(spa==&pool);return "rpool";}
static int spa_writeable(spa_t *spa) {assert(spa==&pool);return !readonly;}
static uint64_t spa_guid(spa_t *spa) {assert(spa==&pool);return guids_bad?99:42;}
static uint64_t spa_version(spa_t *spa) {assert(spa==&pool);return 5000;}
static int spa_feature_is_enabled(spa_t *spa,int f) {(void)spa;return feature && f==1;}
static int nvlist_alloc(nvlist_t **out,int flags,int mode) {
    (void)flags;(void)mode;int e=event();if(e)return e;
    *out=calloc(1,sizeof(**out));assert(*out);return 0;}
static void nvlist_free(nvlist_t *n) {free(n);}
static int nvlist_add_string(nvlist_t *n,const char*k,const char*v) {(void)n;assert(k&&v);return event();}
static int nvlist_add_uint64(nvlist_t*n,const char*k,uint64_t v) {
    (void)n;(void)v;assert(k);
#ifdef AETHER_INSTALLED_SERVICE
    if (!strcmp(k,"readonly")) ++readonly_properties;
#endif
    return event();}
static int nvlist_add_nvlist_array(nvlist_t*n,const char*k,const nvlist_t **v,unsigned len) {
    (void)n;assert(!strcmp(k,"children")&&v&&len==1);return event();}
static int nvlist_lookup_nvlist(nvlist_t*n,const char*k,nvlist_t**out) {
    assert(n&&!strcmp(k,"bootfs"));int e=event();if(!e)*out=n;return e;}
static int nvlist_lookup_string(nvlist_t*n,const char*k,const char**out) {
    assert(n&&!strcmp(k,"value"));int e=event();if(!e)*out=props_bad?"wrong":"rpool/ROOT/default";return e;}
static int nvlist_lookup_uint64(nvlist_t*n,const char*k,uint64_t*out) {
    assert(n);int e=event();if(!e)*out=!strcmp(k,"pool_guid")?42:43;return e;}
static int spa_create(const char*n,nvlist_t*r,nvlist_t*p,void*a,void*b) {
    assert(!strcmp(n,"rpool")&&r&&p&&!a&&!b&&!present);create_at=calls+1;int e=event();
    if(!e)present=1;return e;}
#ifdef AETHER_ROOT_IMPORT_FIXTURE
typedef void cred_t;
typedef void zfs_file_t;
int aether_root_unavailable(const char *, int, int, cred_t *, zfs_file_t **);
static int skip_open, wrong_path, accept_import;
#endif
static int spa_import(const char*n,nvlist_t*c,nvlist_t*p,int flags) {
    assert(!strcmp(n,"rpool")&&c&&p&&!flags&&!present);
#ifndef AETHER_INSTALLED_SERVICE
    assert(readonly);
#else
    assert(!readonly&&!readonly_properties);
#endif
#ifdef AETHER_ROOT_IMPORT_FIXTURE
    if (skip_open) return EIO;
    zfs_file_t *fp = c;
    int denied = aether_root_unavailable(wrong_path ? "/other" : AETHER_VOLUME_PATH,
                                         0, 0, NULL, &fp);
    assert(denied && !fp);
    return accept_import ? 0 : EIO;
#endif
    int e=event();
    if(!e)present=1;return e;}
static int spa_open(const char*n,spa_t**out,void*tag) {
    assert(!strcmp(n,"rpool")&&tag==FTAG&&present);int e=event();
    if(!e){*out=&pool;++borrows;}return e;}
static void spa_close(spa_t*s,void*tag) {assert(s==&pool&&tag==FTAG&&borrows==1);--borrows;}
static int spa_export(const char*n,nvlist_t**out,int a,int b) {
    assert(!strcmp(n,"rpool")&&!a&&!b&&!borrows&&!views&&present&&!readonly);
    export_at=calls+1;
#ifdef AETHER_INSTALLED_SERVICE
    ++export_calls;
#endif
    int e=event();if(!e){
#ifdef AETHER_INSTALLED_SERVICE
        present=export_retained;
#else
        present=0;
#endif
        ++exports;*out=calloc(1,sizeof(**out));}return e;}
static int spa_refcount_zero(spa_t*s) {assert(s==&pool);return !borrows;}
static void spa_evict_all(void) {assert(present&&readonly&&!views&&!borrows);present=0;++evictions;}
static int spa_prop_set(spa_t*s,nvlist_t*p) {assert(s==&pool&&p&&!readonly);return event();}
static int spa_prop_get(spa_t*s,nvlist_t*p) {assert(s==&pool&&p);return event();}
static int dsl_prop_set_string(const char*n,const char*k,int src,const char*v) {
    assert(n&&k&&src==1&&v&&!readonly);return event();}
static int dsl_prop_set_int(const char*n,const char*k,int src,uint64_t v) {
    assert(n&&k&&src==1&&(v==0||v==2)&&!readonly);return event();}
static int dsl_prop_get(const char*n,const char*k,int size,int count,void*out,void*source) {
    assert(!strcmp(k,"mountpoint")&&size==1&&count==64&&!source);int e=event();
    if(!e)strcpy(out,props_bad?"bad":!strcmp(n,"rpool/ROOT")?"none":!strcmp(n,"rpool/ROOT/default")?"/":"/home");return e;}
static int dsl_prop_get_integer(const char*n,const char*k,uint64_t*out,void*source) {
    assert(!strcmp(k,"canmount")&&!source);int e=event();if(!e)*out=!strcmp(n,"rpool/ROOT")?0:2;return e;}
static void dmu_buf_user_evict_wait(void) {assert(!views);}
int aether_zpl_initialize_roots(spa_t*s,uint64_t guid,uint64_t sec,uint64_t ns,aether_zpl_roots*out) {
    assert(s==&pool&&guid==42&&sec==200&&ns==0&&!readonly);int e=event();
    if(!e){out->attempted=3;out->verified=root_bad?2:3;}return e;}
static int view_open(spa_t*s,const char*n,aether_zpl_view**out,int write) {
    assert(s==&pool&&write==!readonly&&!views);int e=event();if(e)return e;
    *out=calloc(1,sizeof(**out));(*out)->dataset=!strcmp(n,"rpool/ROOT/default")?1:!strcmp(n,"rpool/ROOT/home")?2:0;++views;return 0;}
int aether_zpl_open(spa_t*s,const char*n,aether_zpl_view**out) {return view_open(s,n,out,0);}
int aether_zpl_open_write(spa_t*s,const char*n,aether_zpl_view**out) {return view_open(s,n,out,1);}
void aether_zpl_close(aether_zpl_view**v) {if(*v){assert(views==1);--views;free(*v);*v=NULL;}}
int aether_zpl_root(aether_zpl_view*v,aether_zpl_node*out) {
    assert(v&&views==1);int e=event();if(!e)*out=(aether_zpl_node){1,1,2+(v->dataset==1?markers:0),S_IFDIR|0755};return e;}
int aether_zpl_create(aether_zpl_view*v,uint64_t dir,uint64_t generation,const unsigned char*n,size_t len,uint64_t uid,uint64_t gid,uint64_t sec,uint64_t ns,aether_zpl_node*out,aether_zpl_write_result*r) {
    assert(v&&v->dataset==1&&dir==1&&generation==1&&len==20&&!memcmp(n,"aether-install-proof",20)&&!uid&&!gid&&sec==200&&!ns&&!readonly&&!markers);
    mutation_at=calls+1;int e=event();if(!e){markers=1;++writes;*out=(aether_zpl_node){2,2,0,S_IFREG|0600};*r=(aether_zpl_write_result){4,0,2};}return e;}
int aether_zpl_lookup(aether_zpl_view*v,uint64_t dir,uint64_t gen,const unsigned char*n,size_t len,aether_zpl_node*out) {
    assert(v&&v->dataset==1&&dir==1&&gen==1&&len==20&&!memcmp(n,"aether-install-proof",20));int e=event();if(!e){assert(markers);*out=(aether_zpl_node){2,2,marker_written?26:0,S_IFREG|0600};}return e;}
int aether_zpl_write(aether_zpl_view*v,uint64_t obj,uint64_t gen,uint64_t off,const void*bytes,size_t len,uint64_t sec,uint64_t ns,aether_zpl_write_result*r) {
    assert(v&&obj==2&&gen==2&&!off&&len==26&&!memcmp(bytes,"Aether root pool persists\n",26)&&sec==200&&!ns&&!readonly);
    write_at=calls+1;int e=event();if(!e){++writes;marker_written=1;*r=(aether_zpl_write_result){5,26,2};}return e;}
int aether_zpl_read(aether_zpl_view*v,uint64_t obj,uint64_t gen,uint64_t off,void*bytes,size_t len,size_t*out) {
    assert(v&&obj==2&&gen==2&&!off&&len==26&&marker_written);int e=event();if(!e){memcpy(bytes,"Aether root pool persists\n",26);if(corrupt)((char*)bytes)[0]^=1;*out=26;}return e;}
int aether_pool_namespace0_retire(int e,uint64_t txg,uint64_t staged,uint64_t state) {
    assert(!e&&txg==4&&!staged&&state==2&&!views);return event();}
int aether_pool_service_bytes_retire(int e,uint64_t txg,uint64_t staged,uint64_t state,uint64_t expected) {
    assert(!e&&txg==5&&staged==26&&state==2&&expected==26&&!views);return event();}
unsigned aether_pool_hooks_check_ordered(void) {
#ifdef AETHER_INSTALLED_SERVICE
    ++ordered_checks;
#endif
    return hook_bad;}
int aether_pool_label_read(nvlist_t**out) {int e=event();if(!e)*out=calloc(1,sizeof(**out));return e;}
int aether_pool_label_config(nvlist_t*label,nvlist_t**out) {assert(label);int e=event();if(!e)*out=calloc(1,sizeof(**out));return e;}
static int fixture_time(clockid_t clock,struct timespec*out) {assert(clock==CLOCK_REALTIME);out->tv_sec=200;out->tv_nsec=0;return 0;}
#define clock_gettime fixture_time
#ifdef AETHER_INSTALLED_SERVICE
static int verify_install(spa_t *spa) {
    assert(spa==&pool&&borrows==1&&!readonly);
    int error=event();
    if(!error&&corrupt)error=EIO;
    if(!error)verified=1;
    return error;
}
int aether_fs_home_launch_serve(void *spa,struct aether_fs_home_launch_state *out) {
    assert(spa==&pool&&verified&&borrows==1&&!views&&!readonly);
    assert(!served&&out->phases&AETHER_FS_IMPORT&&out->phases&AETHER_FS_SERVICE);
    ++served;
    out->home=(struct aether_fs_home_result){.version=1,.bytes=320,.flags=61,
        .service={.ready=1,.requests=1}};
    if(ordered_service){
        out->home.flags|=AETHER_FS_HOME_ORDER_REQUIRED;
        out->home.mutation_attempts=1;
        out->home.service.txg=5;
        out->home.service.state=2;
    }
    if(protocol_bad)out->home.flags|=64;
    int error=event();
    return error?error:service_error;
}
#endif
#include "root-pool.inc"

static void reset(void) {
    calls=failure=present=borrows=views=exports=evictions=writes=markers=marker_written=0;
    readonly=corrupt=feature=namespace_busy=root_bad=props_bad=guids_bad=hook_bad=0;
    failure_error=EIO;create_at=mutation_at=write_at=export_at=0;
    root_consumed=0;disk.vdev_ops=(void*)&leaf_ops;
#if defined(AETHER_ROOT_GUID) && !defined(AETHER_INSTALLED_SERVICE)
    readonly=1;markers=marker_written=1;
#endif
#ifdef AETHER_INSTALLED_SERVICE
    verified=served=service_error=protocol_bad=ordered_service=0;
    readonly_properties=ordered_checks=export_calls=export_retained=0;
#endif
}
#ifndef AETHER_INSTALLED_SERVICE
int main(void) {
    reset();uint64_t pool_guid=0,leaf_guid=0;
    assert(!aether_root_pool(&pool_guid,&leaf_guid));
    assert(pool_guid==42&&leaf_guid==43&&!views&&!borrows&&!present);
#ifdef AETHER_ROOT_GUID
    assert(evictions==1&&!exports&&!writes);
#else
    assert(exports==1&&!evictions&&writes==2);
#endif
    int complete=calls;
#ifndef AETHER_ROOT_GUID
    int full_at[] = {create_at, mutation_at, write_at};
    int interrupted_export = export_at;
#endif
    assert(aether_root_pool(&pool_guid,&leaf_guid)==EALREADY&&calls==complete);
    for(int i=1;i<=complete;++i) {
        reset();failure=i;pool_guid=leaf_guid=99;
        assert(aether_root_pool(&pool_guid,&leaf_guid)!=0);
        assert(!pool_guid&&!leaf_guid&&!views&&!borrows);
        int stopped=calls;
        assert(aether_root_pool(&pool_guid,&leaf_guid)==EALREADY&&calls==stopped);
    }
#ifndef AETHER_ROOT_GUID
    for(size_t i=0;i<sizeof(full_at)/sizeof(*full_at);++i) {
        reset();failure=full_at[i];failure_error=ENOSPC;
        assert(aether_root_pool(&pool_guid,&leaf_guid)==ENOSPC);
        assert(!pool_guid&&!leaf_guid&&!views&&!borrows&&!exports);
    }
    reset();failure=interrupted_export;
    assert(aether_root_pool(&pool_guid,&leaf_guid)==EIO);
    assert(!pool_guid&&!leaf_guid&&!views&&!borrows&&!exports&&present);
#endif
    int *bad[]={&corrupt,&feature,&namespace_busy,&props_bad,
#ifdef AETHER_ROOT_GUID
        &guids_bad,
#endif
#ifndef AETHER_ROOT_GUID
        &root_bad,&hook_bad,
#endif
    };
    for(size_t i=0;i<sizeof(bad)/sizeof(*bad);++i) {
        reset();*bad[i]=1;
        assert(aether_root_pool(&pool_guid,&leaf_guid)!=0);
        assert(!pool_guid&&!leaf_guid&&!views&&!borrows&&!exports&&!evictions);
    }
    return 0;
}
#else
static struct aether_fs_home_launch_state state(void) {
    return (struct aether_fs_home_launch_state){.version=1,.bytes=384};
}
int main(void) {
    reset();struct aether_fs_home_launch_state out=state();
#ifdef AETHER_ROOT_IMPORT_FIXTURE
    for (int i = 0; i < 6; ++i) {
        reset();
        out = state();
        skip_open = i == 1;
        wrong_path = i == 2;
        accept_import = i == 3;
        failure = i == 4 ? 1 : 0;
        namespace_busy = i == 5;
        assert(aether_fs_home_engine_import(&out) == (i == 0 ? 204 : 203));
        assert(!out.phases && !verified && !served && !borrows && !exports && !writes);
        int stopped = calls;
        assert(aether_fs_home_engine_import(&out) == EALREADY && calls == stopped);
    }
    return 0;
#endif
    assert(!aether_fs_home_engine_import(&out));
    assert(verified&&served==1&&exports==1&&!evictions&&!writes&&!present&&!borrows);
    assert(out.phases==(AETHER_FS_IMPORT|AETHER_FS_SERVICE|AETHER_FS_SPA_CLOSED|AETHER_FS_EXPORTED));
    assert(!readonly_properties&&!ordered_checks);
    int complete=calls;
    assert(aether_fs_home_engine_import(&out)==EALREADY&&calls==complete);
    for(int i=1;i<=complete;++i){
        reset();failure=i;out=state();
        assert(aether_fs_home_engine_import(&out));
        assert(!exports&&export_calls<=1);
        if(served&&!(out.phases&AETHER_FS_SPA_CLOSED))
            assert(verified&&present&&borrows==1);
        else assert(!borrows);
        int stopped=calls;
        assert(aether_fs_home_engine_import(&out)==EALREADY&&calls==stopped);
    }
    int *bad[]={&corrupt,&feature,&namespace_busy,&props_bad,&guids_bad};
    for(size_t i=0;i<sizeof(bad)/sizeof(*bad);++i){
        reset();*bad[i]=1;out=state();
        assert(aether_fs_home_engine_import(&out)&&!served&&!exports&&!borrows);
    }
    reset();protocol_bad=1;out=state();
    assert(aether_fs_home_engine_import(&out)==EPROTO);
    assert(served==1&&present&&borrows==1&&!exports&&!(out.phases&AETHER_FS_SPA_CLOSED));
    reset();service_error=ECANCELED;out=state();
    assert(aether_fs_home_engine_import(&out)==ECANCELED);
    assert(served==1&&present&&borrows==1&&!exports&&!(out.phases&AETHER_FS_SPA_CLOSED));
    reset();ordered_service=1;out=state();
    assert(!aether_fs_home_engine_import(&out)&&ordered_checks==1&&exports==1);
    reset();ordered_service=hook_bad=1;out=state();
    assert(aether_fs_home_engine_import(&out)==EIO);
    assert(ordered_checks==1&&exports==1&&!(out.phases&AETHER_FS_EXPORTED));
    reset();export_retained=1;out=state();
    assert(aether_fs_home_engine_import(&out)==EIO);
    assert(exports==1&&present&&!(out.phases&AETHER_FS_EXPORTED));
    reset();out=state();out.bytes=0;
    assert(aether_fs_home_engine_import(&out)==EINVAL&&!calls);
    assert(aether_fs_home_engine_import(NULL)==EINVAL&&!calls);
    return 0;
}
#endif
