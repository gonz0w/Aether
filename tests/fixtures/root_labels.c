/* SPDX-License-Identifier: BSD-2-Clause */
#include "root-label-base.inc"
#define VDEV_LABELS 4
#define VDEV_SKIP_SIZE 16384
#define KM_SLEEP 0
struct aether_label_reader {int error;};
struct aether_label_size {uint64_t st_size;};
typedef struct {char vp_nvlist[114688];} vdev_phys_t;
static int altered_copy = -1, changed_key, decode_bad, read_bad;
static unsigned reads;
static void *kmem_alloc(size_t bytes,int sleep) {(void)sleep;void*p=malloc(bytes);assert(p);return p;}
static void kmem_free(void*p,size_t bytes) {(void)bytes;free(p);}
static uint64_t label_offset(uint64_t size,int label) {
    return label < 2 ? label*262144ULL : size-(4-label)*262144ULL;}
static int aether_label_stat(struct aether_label_reader*r,struct aether_label_size*out) {
    (void)r;out->st_size=266338304;return 0;}
static ssize_t aether_label_pread(struct aether_label_reader*r,void*out,size_t bytes,off_t at) {
    assert(bytes==sizeof(vdev_phys_t)&&reads<4);
    assert((uint64_t)at==label_offset(266338304,reads)+VDEV_SKIP_SIZE);
    memset(out,0,bytes);((char*)out)[0]=(char)reads++;
    if(read_bad&&(int)reads==altered_copy+1){r->error=EIO;return -1;}return bytes;}
static int nvlist_unpack(const char*bytes,size_t len,nvlist_t**out,int flags) {
    assert(len==sizeof(((vdev_phys_t*)0)->vp_nvlist)&&!flags);
    if(decode_bad&&bytes[0]==altered_copy)return EINVAL;
    *out=input(0);
    if(bytes[0]==altered_copy&&!decode_bad&&!read_bad) {
        nvpair_t *p=pair(*out,changed_key);
        if(!p)p=pair(pair(*out,ZPOOL_CONFIG_VDEV_TREE)->nested,changed_key);
        assert(p&&p->type==2);p->number++;
    }
    return 0;}
#include "root-label-copies.inc"
int main(void) {
    struct aether_label_reader reader={0};nvlist_t*out=NULL;
    assert(!root_label_copies(&reader,&out)&&out&&reads==4);
    nvlist_free(out);assert(!live);
    int fields[]={ZPOOL_CONFIG_POOL_GUID,ZPOOL_CONFIG_GUID,ZPOOL_CONFIG_TOP_GUID,
        ZPOOL_CONFIG_POOL_STATE,ZPOOL_CONFIG_VERSION,ZPOOL_CONFIG_POOL_TXG,
        ZPOOL_CONFIG_METASLAB_ARRAY,ZPOOL_CONFIG_METASLAB_SHIFT,ZPOOL_CONFIG_ASIZE};
    for(int copy=0;copy<4;++copy) {
        altered_copy=copy;
        for(size_t field=0;field<sizeof(fields)/sizeof(*fields);++field) {
            reads=0;out=NULL;reader.error=0;changed_key=fields[field];
            assert(root_label_copies(&reader,&out)!=0&&!out&&!live);
        }
        reads=0;out=NULL;decode_bad=1;
        assert(root_label_copies(&reader,&out)==EINVAL&&!out&&!live);
        decode_bad=0;reads=0;read_bad=1;reader.error=0;
        assert(root_label_copies(&reader,&out)==EIO&&!out&&!live);
        read_bad=0;
    }
    return 0;
}
