/* SPDX-License-Identifier: BSD-2-Clause */
/* Actual import primitives/common helpers with controlled OpenZFS leaf calls. */
#define _DEFAULT_SOURCE
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/stat.h>
#include "zpl-mutate.h"
typedef struct { uint16_t type, flags; uint32_t access; } zfs_ace_hdr_t;
enum { ACE_ACCESS_ALLOWED_ACE_TYPE=1, ACE_OWNER=2, ACE_GROUP=4,
    ACE_IDENTIFIER_GROUP=8, ACE_EVERYONE=16, ACE_READ_ATTRIBUTES=1,
    ACE_READ_NAMED_ATTRS=2, ACE_READ_ACL=4, ACE_SYNCHRONIZE=8,
    ACE_READ_DATA=16, ACE_WRITE_DATA=32, ACE_APPEND_DATA=64,
    ACE_WRITE_ATTRIBUTES=128, ACE_WRITE_NAMED_ATTRS=256, ACE_WRITE_ACL=512,
    ACE_WRITE_OWNER=1024, ACE_EXECUTE=2048, ACE_DELETE_CHILD=4096 };
enum { ZFS_ACL_TRIVIAL=1, ZFS_ACL_PROTECTED=2, ZFS_ARCHIVE=4,
    ZFS_AV_MODIFIED=8, ZFS_INHERIT_ACE=16, ZFS_PROJINHERIT=32,
    ZFS_IMMUTABLE=64, ZFS_APPENDONLY=128, ZFS_READONLY=256,
    ZFS_XATTR=512 };
#include "../../../user/storage/openzfs-volume/zpl-import-acl.inc"
#include "import-metadata-function.inc"
#ifdef AETHER_FS_PACKAGE_IMPORT
enum { ZPL_LINKS, ZPL_FLAGS, ZPL_UID, ZPL_GID, ZPL_DACL_COUNT, ZPL_DACL_ACES,
    ZPL_XATTR, ZPL_PROJID, ZPL_MODE, ZPL_SIZE, ZPL_MTIME, ZPL_CTIME, ZPL_PARENT,
    ZPL_COUNT };
enum { B_FALSE=0, B_TRUE=1, SA_HDL_PRIVATE=1, DMU_TX_WAIT=1,
    TXG_WAIT_SUSPEND=1 };
#define ZFS_DIRENT_OBJ(v) ((v)&UINT64_C(0x0000ffffffffffff))
#define ZFS_DIRENT_TYPE(v) ((v)>>60)
#define IFTODT(v) (((v)&S_IFMT)>>12)
struct entry { char name[16]; uint64_t object; };
typedef struct fixture_node {
    aether_zpl_node node;
    uint64_t parent, links, flags, uid, gid, count, xattr, project, time[2];
    zfs_ace_hdr_t acl[3];
    struct entry entries[4]; unsigned entries_count;
} sa_handle_t;
typedef struct { int assigned; uint64_t txg; } dmu_tx_t;
typedef struct { unsigned id; void *data; size_t length; } sa_bulk_attr_t;
#define SA_ADD_BULK_ATTR(a,n,k,f,p,l) ((a)[(n)++]=(sa_bulk_attr_t){(k),(p),(l)})
struct aether_zpl_view { int os; unsigned *attributes; aether_zpl_node root; };
static sa_handle_t nodes[8];
static dmu_tx_t transaction;
static unsigned attrs[ZPL_COUNT];
static unsigned opens, closes, assignments, commits, aborts, mutations, fail_at;
static int assign_error, bind_error, sync_error, writable=1;
static aether_zpl_view view;
static void *attribute(sa_handle_t *h, unsigned id, size_t *length)
{
    *length=8;
    switch(id) {
    case ZPL_LINKS:return &h->links;case ZPL_FLAGS:return &h->flags;
    case ZPL_UID:return &h->uid;case ZPL_GID:return &h->gid;
    case ZPL_DACL_COUNT:return &h->count;
    case ZPL_DACL_ACES:*length=sizeof(h->acl);return h->acl;
    case ZPL_XATTR:return &h->xattr;case ZPL_PROJID:return &h->project;
    case ZPL_MODE:return &h->node.mode;case ZPL_SIZE:return &h->node.size;
    case ZPL_PARENT:return &h->parent;
    case ZPL_CTIME:case ZPL_MTIME:*length=16;return h->time;
    default:assert(0);return NULL;
    }
}
static int aether_zpl_load(aether_zpl_view *v,uint64_t id,aether_zpl_node *out,uint64_t *parent)
{ (void)v;if(!id||id>=8||!nodes[id].node.object)return ENOENT;*out=nodes[id].node;*parent=nodes[id].parent;return 0; }
static int sa_handle_get(int os,uint64_t id,void *unused,int flags,sa_handle_t **out)
{ (void)os;(void)unused;(void)flags;if(!id||id>=8)return ENOENT;*out=&nodes[id];++opens;return 0; }
static void sa_handle_destroy(sa_handle_t *h) { assert(h);++closes; }
static int sa_lookup(sa_handle_t *h,unsigned id,void *out,size_t length)
{ size_t n;void *p=attribute(h,id,&n);assert(length==n);memcpy(out,p,n);return 0; }
static int sa_size(sa_handle_t *h,unsigned id,int *out)
{ size_t n;(void)attribute(h,id,&n);*out=(int)n;return 0; }
static int sa_bulk_lookup(sa_handle_t *h,sa_bulk_attr_t *a,int n)
{ for(int i=0;i<n;++i){int e=sa_lookup(h,a[i].id,a[i].data,a[i].length);if(e)return e;}return 0; }
static int effect(void) { return ++mutations==fail_at?EIO:0; }
static int sa_bulk_update(sa_handle_t *h,sa_bulk_attr_t *a,int n,dmu_tx_t *tx)
{ assert(tx->assigned);for(int i=0;i<n;++i){size_t z;void *p=attribute(h,a[i].id,&z);assert(a[i].length==z);memcpy(p,a[i].data,z);int e=effect();if(e)return e;}return 0; }
static int sa_update(sa_handle_t *h,unsigned id,void *p,size_t n,dmu_tx_t *tx)
{ sa_bulk_attr_t a={id,p,n};return sa_bulk_update(h,&a,1,tx); }
static int zap_count(int os,uint64_t id,uint64_t *out)
{ (void)os;*out=nodes[id].entries_count;return 0; }
static int zap_lookup(int os,uint64_t id,const char *name,int width,int count,uint64_t *out)
{ (void)os;assert(width==8&&count==1);sa_handle_t *p=&nodes[id];for(unsigned i=0;i<p->entries_count;++i)if(!strcmp(name,p->entries[i].name)){uint64_t child=p->entries[i].object;*out=((uint64_t)IFTODT(nodes[child].node.mode)<<60)|child;return 0;}return ENOENT; }
static int zap_add(int os,uint64_t id,const char *name,int width,int count,const uint64_t *value,dmu_tx_t *tx)
{ (void)os;assert(width==8&&count==1&&tx->assigned);sa_handle_t *p=&nodes[id];assert(p->entries_count<4);struct entry *e=&p->entries[p->entries_count++];strcpy(e->name,name);e->object=ZFS_DIRENT_OBJ(*value);return effect(); }
static int zap_remove(int os,uint64_t id,const char *name,dmu_tx_t *tx)
{ (void)os;assert(tx->assigned);sa_handle_t *p=&nodes[id];for(unsigned i=0;i<p->entries_count;++i)if(!strcmp(name,p->entries[i].name)){p->entries[i]=p->entries[--p->entries_count];return effect();}return ENOENT; }
static int dmu_objset_spa(int os){return os;}
static int spa_writeable(int spa){(void)spa;return writable;}
static int spa_get_dsl(int spa){return spa;}
static uint64_t spa_last_synced_txg(int spa){(void)spa;return 10;}
static int txg_wait_synced_flags(int spa,uint64_t txg,int flags)
{ (void)spa;assert(txg==10&&flags==TXG_WAIT_SUSPEND);return sync_error; }
static dmu_tx_t *dmu_tx_create(int os)
{ (void)os;transaction=(dmu_tx_t){0,10};return &transaction; }
static void dmu_tx_hold_sa(dmu_tx_t *tx,sa_handle_t *h,int flag)
{ assert(tx==&transaction&&h&&flag==B_FALSE); }
static void dmu_tx_hold_zap(dmu_tx_t *tx,uint64_t object,int adding,const char *name)
{ assert(tx==&transaction&&object&&name&&(adding==B_FALSE||adding==B_TRUE)); }
static int dmu_tx_assign(dmu_tx_t *tx,int flags)
{ assert(flags==DMU_TX_WAIT);++assignments;if(assign_error)return assign_error;tx->assigned=1;return 0; }
static void dmu_tx_abort(dmu_tx_t *tx){assert(!tx->assigned);++aborts;}
static uint64_t dmu_tx_get_txg(dmu_tx_t *tx){assert(tx->assigned);return tx->txg;}
static void dmu_tx_commit(dmu_tx_t *tx){assert(tx->assigned);++commits;}
static int aether_pool_hooks_bind_transaction(dmu_tx_t *tx)
{ assert(tx->assigned);return bind_error; }
#include "import-common-functions.inc"
#include "../../../user/storage/openzfs-volume/zpl-import.inc"
static void node(unsigned id,uint64_t parent,uint64_t mode)
{
    sa_handle_t *h=&nodes[id];h->node=(aether_zpl_node){id,id,0,mode};
    h->parent=parent;h->links=S_ISDIR(mode)?2:1;h->flags=ZFS_ACL_TRIVIAL|ZFS_ACL_PROTECTED;
    h->uid=h->gid=1000;h->count=3;assert(!import_acl_prepare(mode,h->acl));
    if(S_ISDIR(mode))h->node.size=2;
}
static void entry(unsigned dir,const char *name,unsigned child)
{
    sa_handle_t *p=&nodes[dir];struct entry *e=&p->entries[p->entries_count++];strcpy(e->name,name);e->object=child;
    ++p->node.size;if(S_ISDIR(nodes[child].node.mode))++p->links;
}
static void setup(int directory)
{
    memset(nodes,0,sizeof nodes);opens=closes=assignments=commits=aborts=mutations=fail_at=0;
    assign_error=bind_error=sync_error=0;writable=1;
    for(unsigned i=0;i<ZPL_COUNT;++i)attrs[i]=i;
    node(1,1,S_IFDIR|0700);node(2,1,S_IFDIR|0700);node(3,1,S_IFDIR|0700);
    node(4,2,directory?(S_IFDIR|0700):(S_IFREG|0600));
    if(directory){node(5,4,S_IFDIR|0700);entry(4,"nested",5);}
    entry(1,"source",2);entry(1,"target",3);entry(2,"old",4);
    view=(aether_zpl_view){1,attrs,nodes[1].node};
}
static int move(int directory,aether_zpl_write_result *out)
{ return aether_zpl_import_rename(&view,2,2,(const unsigned char *)"old",3,3,3,(const unsigned char *)"new",3,4,4,directory,1,0,out); }
static void balanced(void){assert(opens==closes);}
static void modes(void)
{
    aether_zpl_write_result out;
    for(unsigned mode=0;mode<2;++mode){setup(0);uint64_t wanted=mode?0755:0644;assert(!aether_zpl_import_mode(&view,4,4,wanted,1,0,&out));assert(out.state==AETHER_ZPL_SYNCED&&out.txg==10&&commits==1&&!aborts);assert(nodes[4].node.mode==(S_IFREG|wanted));assert(!hash_private_acl(nodes[4].node.mode,nodes[4].flags,1000,1000,3,sizeof(nodes[4].acl),nodes[4].acl));balanced();}
    setup(0);assert(!aether_zpl_import_mode(&view,4,4,0600,1,0,&out));assert(!assignments&&!out.state);balanced();
    setup(1);assert(!aether_zpl_import_mode(&view,4,4,0700,1,0,&out));assert(!assignments&&!out.state);balanced();
    setup(0);nodes[4].acl[1].access|=ACE_WRITE_DATA;assert(aether_zpl_import_mode(&view,4,4,0755,1,0,&out)==EACCES&&!assignments);balanced();
    setup(0);assert(aether_zpl_import_mode(&view,4,3,0755,1,0,&out)==ESTALE&&!out.state);balanced();
    setup(0);assert(aether_zpl_import_mode(&view,4,4,04755,1,0,&out)==EINVAL&&!assignments);balanced();
    setup(0);assign_error=ENOSPC;assert(aether_zpl_import_mode(&view,4,4,0755,1,0,&out)==ENOSPC&&aborts==1&&!commits&&!out.state);balanced();
    for(unsigned failure=1;failure<=5;++failure){setup(0);fail_at=failure;assert(aether_zpl_import_mode(&view,4,4,0755,1,0,&out)==EIO);assert(out.state==AETHER_ZPL_COMMITTED&&commits==1&&!aborts);balanced();}
}
static void renames(void)
{
    aether_zpl_write_result out;
    for(int directory=0;directory<=1;++directory){setup(directory);uint64_t links=nodes[4].links;assert(!move(directory,&out));assert(out.state==AETHER_ZPL_SYNCED&&!nodes[2].entries_count&&nodes[3].entries_count==1&&nodes[4].parent==3&&nodes[4].links==links);assert(nodes[2].node.size==2&&nodes[3].node.size==3);assert(nodes[2].links==2&&nodes[3].links==(uint64_t)(2+directory));if(directory)assert(nodes[4].entries_count==1&&nodes[5].parent==4);balanced();unsigned total=mutations;
        for(unsigned failure=1;failure<=total;++failure){setup(directory);fail_at=failure;assert(move(directory,&out)==EIO);assert(out.state==AETHER_ZPL_COMMITTED&&out.txg==10&&commits==1&&!aborts);balanced();}}
    setup(0);assert(!aether_zpl_import_rename(&view,2,2,(const unsigned char *)"old",3,2,2,(const unsigned char *)"new",3,4,4,0,1,0,&out));assert(nodes[2].node.size==3&&nodes[2].entries_count==1&&nodes[4].parent==2);balanced();
    setup(1);assert(!aether_zpl_import_rename(&view,2,2,(const unsigned char *)"old",3,2,2,(const unsigned char *)"old",3,4,4,1,1,0,&out));assert(!assignments&&!out.state);balanced();
    setup(0);node(6,3,S_IFREG|0600);entry(3,"new",6);assert(move(0,&out)==EEXIST&&!assignments&&!out.state);assert(nodes[3].entries[0].object==6);balanced();
    setup(1);nodes[3].parent=4;assert(move(1,&out)==EINVAL&&!assignments);balanced();
    setup(1);node(7,3,S_IFDIR|0700);nodes[3].parent=7;assert(move(1,&out)==ELOOP&&!assignments);balanced();
    setup(0);nodes[4].parent=3;assert(move(0,&out)==EIO&&!assignments);balanced();
    setup(0);nodes[4].links=2;assert(move(0,&out)==ENOTSUP&&!assignments);balanced();
    setup(0);assert(move(1,&out)==ESTALE&&!assignments);balanced();
    setup(1);nodes[3].node.generation=8;assert(move(1,&out)==ESTALE&&!assignments);balanced();
    setup(1);assign_error=ENOSPC;assert(move(1,&out)==ENOSPC&&!out.state&&aborts==1&&!commits);balanced();
    setup(1);bind_error=EIO;assert(move(1,&out)==EIO&&out.state==AETHER_ZPL_COMMITTED&&commits==1&&!mutations);balanced();
    setup(1);sync_error=EIO;assert(move(1,&out)==EIO&&out.state==AETHER_ZPL_COMMITTED&&commits==1);balanced();
}
#endif
int main(void)
{
#ifdef AETHER_FS_PACKAGE_IMPORT
    modes();renames();puts("IMPORT_BACKEND_ACTUAL_BODY_PASS");
#else
    zfs_ace_hdr_t acl[3];
    uint64_t flags=ZFS_ACL_TRIVIAL|ZFS_ACL_PROTECTED;
    assert(!import_acl_prepare(S_IFREG|0600,acl));
    assert(!hash_private_acl(S_IFREG|0600,flags,1000,1000,3,sizeof acl,acl));
    assert(!import_acl_prepare(S_IFREG|0700,acl));
    assert(!hash_private_acl(S_IFREG|0700,flags,1000,1000,3,sizeof acl,acl));
    for(unsigned i=0;i<2;++i){uint64_t mode=S_IFREG|(i?0755:0644);assert(!import_acl_prepare(mode,acl));assert(hash_private_acl(mode,flags,1000,1000,3,sizeof acl,acl)==EACCES);}
    puts("IMPORT_BACKEND_LEGACY_ACL_PASS");
#endif
    return 0;
}
