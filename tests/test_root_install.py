# SPDX-License-Identifier: BSD-2-Clause
"""Actual installer operation over bounded in-memory provider substitutes."""
from pathlib import Path
import hashlib
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
VOLUME = ROOT / 'user/storage/openzfs-volume'


class RootInstall(unittest.TestCase):
    def test_write_readback_and_interruption(self):
        source = ''.join(line for line in (VOLUME / 'root-install.inc').read_text().splitlines(True)
                         if not line.startswith('#include'))
        clang = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True, timeout=5).strip()
        with tempfile.TemporaryDirectory(prefix='aether-root-install-') as temp:
            work = Path(temp)
            (work / 'root-install.inc').write_text(source)
            binary = work / 'install'
            (work / 'sys').mkdir()
            (work / 'sys/sha2.h').write_text('''#include <CommonCrypto/CommonDigest.h>
typedef CC_SHA256_CTX SHA2_CTX;
#define SHA256 1
#define SHA2Init(kind, ctx) ((void)(kind), CC_SHA256_Init(ctx))
#define SHA2Update(ctx, data, count) CC_SHA256_Update(ctx, data, (CC_LONG)(count))
#define SHA2Final(data, ctx) CC_SHA256_Final(data, ctx)
''')
            lengths = [131072 + 17, 111, 201, 350, 80, 71]
            rows = []
            for i, size in enumerate(lengths):
                digest = ','.join(map(str, hashlib.sha256(bytes([65 + i]) * size).digest()))
                rows.append(f'{{{size},0,{{{digest}}}}}')
            (work / 'base-index.inc').write_text('static const struct base_file base_files[] = {' + ','.join(rows) + '};\n')
            for settings, installed, fault in ((False, False, 0), (True, False, 0),
                                               (True, True, 0), (True, True, 1), (True, True, 2)):
                with self.subTest(settings=settings, installed=installed, fault=fault):
                    subprocess.run([clang, '-isysroot', sdk, '-std=gnu11', '-O2', '-Wall',
                                    '-Wextra', '-Werror', '-I', str(work), '-I', str(VOLUME),
                                    *(['-DAETHER_ROOT_SETTINGS=1'] if settings else []),
                                    *(['-DAETHER_INSTALLED_SERVICE=1', '-DAETHER_ROOT_GUID=1',
                                       '-Wno-deprecated-declarations', '-Wno-unused-function'] if installed else []),
                                    *(['-DAETHER_SETTINGS_FIXTURE=' + str(fault)] if fault else []),
                                    str(ROOT / 'tests/fixtures/root_install.c'), '-o', str(binary)],
                                   check=True, timeout=30)
                    subprocess.run([str(binary)], check=True, timeout=5)

    def test_cold_settings_output_is_exact_and_stops_on_short_write(self):
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        from openzfs_elapsed import function
        source = function((ROOT / 'user/storage/service-runtime/root-engine.inc').read_text(),
                          'root_settings_output')
        fixture = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <stddef.h>
#include <sys/types.h>
static unsigned calls, failed_read, short_at;
static int aether_install_settings_read(unsigned char *out, size_t length) {
    assert(length == 80);
    if (failed_read) return EIO;
    for (unsigned i = 0; i < length; ++i) out[i] = (unsigned char)i;
    return 0;
}
static ssize_t write(int fd, const void *buffer, size_t length) {
    const unsigned char *raw = buffer;
    assert(fd == 1 && length == 16 && calls < 5);
    for (unsigned i = 0; i < length; ++i) assert(raw[i] == calls * 16 + i);
    ++calls;
    return calls == short_at ? 15 : 16;
}
#include "settings-output.inc"
int main(void) {
    assert(!root_settings_output() && calls == 5);
    for (unsigned at = 1; at <= 5; ++at) {
        calls = 0; short_at = at;
        assert(root_settings_output() == 109 && calls == at);
    }
    calls = 0; failed_read = 1;
    assert(root_settings_output() == 108 && !calls);
    return 0;
}
"""
        clang = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True, timeout=5).strip()
        with tempfile.TemporaryDirectory(prefix='aether-settings-output-') as temp:
            work = Path(temp)
            (work / 'settings-output.inc').write_text(source)
            (work / 'output.c').write_text(fixture)
            binary = work / 'output'
            subprocess.run([clang, '-isysroot', sdk, '-std=gnu11', '-O2', '-Wall',
                            '-Wextra', '-Werror', '-I', str(work),
                            str(work / 'output.c'), '-o', str(binary)], check=True, timeout=30)
            subprocess.run([str(binary)], check=True, timeout=5)

    def test_provider_index_modes_and_metadata(self):
        import sys
        sys.path.insert(0, str(ROOT / 'scripts'))
        from openzfs_elapsed import function
        source = (VOLUME / 'root-provider.c').read_text()
        selected = '\n'.join(function(source, name) for name in (
            'aether_zpl_install_create', 'aether_zpl_install_available',
            'aether_zpl_install_getattr'))
        fixture = r"""
#include <assert.h>
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/stat.h>
#include "root-provider.h"
enum {ZFS_INHERIT_ACE=1, ZFS_PROJINHERIT=2, ZFS_IMMUTABLE=4,
    ZFS_APPENDONLY=8, ZFS_READONLY=16, ZFS_XATTR=32,
    ZFS_ACL_TRIVIAL=64, ZFS_ACL_PROTECTED=128};
enum {ACE_READ_ATTRIBUTES=1, ACE_READ_NAMED_ATTRS=2, ACE_READ_ACL=4,
    ACE_SYNCHRONIZE=8, ACE_READ_DATA=16, ACE_WRITE_DATA=32,
    ACE_APPEND_DATA=64, ACE_WRITE_ATTRIBUTES=128, ACE_WRITE_NAMED_ATTRS=256,
    ACE_WRITE_ACL=512, ACE_WRITE_OWNER=1024, ACE_EXECUTE=2048,
    ACE_DELETE_CHILD=4096, ACE_ACCESS_ALLOWED_ACE_TYPE=1,
    ACE_OWNER=2, ACE_GROUP=4, ACE_IDENTIFIER_GROUP=8, ACE_EVERYONE=16};
enum {ZPL_DACL_COUNT,ZPL_DACL_ACES};
typedef struct {unsigned type, flags, mask;} zfs_ace_hdr_t;
typedef int sa_handle_t;
struct aether_zpl_view {int *os; int attributes[2];};
static int os, readonly, fail_sa, bad_count, bad_size;
static uint64_t free_bytes=17000000, free_objects=AETHER_INSTALL_FILES+1;
static aether_zpl_metadata observed;
static zfs_ace_hdr_t acl[3];
static int called;
static int hash_create_mode(aether_zpl_view *view,uint64_t dir,uint64_t gen,
    const unsigned char *name,size_t len,uint64_t uid,uint64_t gid,
    uint64_t sec,uint64_t ns,aether_zpl_node *out,aether_zpl_write_result *r,
    uint64_t mode) {
    const char *names[]={"filesystem.elf","owner.bin","zsh.elf","boot-data.bin",
#ifdef AETHER_ROOT_SETTINGS
        "first-boot.bin",
#endif
        "installed.json"};
    assert(view && dir==2 && gen==3 && !uid && !gid && sec==200 && !ns && out && r);
    unsigned i=0;while(i<AETHER_INSTALL_FILES && (len!=strlen(names[i]) || memcmp(name,names[i],len)))++i;
    assert(i<AETHER_INSTALL_FILES && mode==(i<3?0700:0600));++called;return 0;
}
static int *dmu_objset_spa(int *arg) {assert(arg==&os);return arg;}
static int spa_writeable(int *arg) {assert(arg==&os);return !readonly;}
static void dmu_objset_space(int *arg,uint64_t *ref,uint64_t *avail,uint64_t *used,uint64_t *objects) {
    assert(arg==&os);*ref=0;*avail=free_bytes;*used=1;*objects=free_objects;
}
int aether_zpl_getattr(aether_zpl_view *v,uint64_t o,uint64_t g,aether_zpl_metadata *out) {assert(v && o==2 && g==3);*out=observed;return 0;}
#ifdef AETHER_INSTALLED_SERVICE
static int metadata_getattr(aether_zpl_view *v,uint64_t o,uint64_t g,aether_zpl_metadata *out,int check_acl) {
    assert(!check_acl);return aether_zpl_getattr(v,o,g,out);
}
#endif
int aether_zpl_root(aether_zpl_view *v,aether_zpl_node *out) {assert(v);*out=(aether_zpl_node){1,1,2,S_IFDIR|0755};return 0;}
static int sa_handle_get(int *arg,uint64_t object,void *tag,int kind,sa_handle_t **out) {assert(arg==&os && object==2 && !tag && kind==1);*out=&os;return fail_sa?EIO:0;}
#define SA_HDL_PRIVATE 1
static int sa_lookup(sa_handle_t *h,int key,void *out,size_t n) {assert(h==&os);if(key==ZPL_DACL_COUNT){assert(n==8);*(uint64_t*)out=bad_count?4:3;}else{assert(key==ZPL_DACL_ACES && n==sizeof(acl));memcpy(out,acl,n);}return 0;}
static int sa_size(sa_handle_t *h,int key,int *n) {assert(h==&os && key==ZPL_DACL_ACES);*n=sizeof(acl)-bad_size;return 0;}
static void sa_handle_destroy(sa_handle_t *h) {assert(h==&os);}
#include "provider-functions.inc"
static void good(void) {
    observed=(aether_zpl_metadata){.node={2,3,10,S_IFREG|0700},
        .parent=1,.links=1,.flags=ZFS_ACL_TRIVIAL|ZFS_ACL_PROTECTED};
    unsigned common=ACE_READ_ATTRIBUTES|ACE_READ_NAMED_ATTRS|ACE_READ_ACL|ACE_SYNCHRONIZE;
    acl[0]=(zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE,ACE_OWNER,
        common|ACE_READ_DATA|ACE_WRITE_DATA|ACE_APPEND_DATA|ACE_WRITE_ATTRIBUTES|
        ACE_WRITE_NAMED_ATTRS|ACE_WRITE_ACL|ACE_WRITE_OWNER|ACE_EXECUTE};
    acl[1]=(zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE,ACE_GROUP|ACE_IDENTIFIER_GROUP,common};
    acl[2]=(zfs_ace_hdr_t){ACE_ACCESS_ALLOWED_ACE_TYPE,ACE_EVERYONE,common};
    fail_sa=bad_count=bad_size=0;
}
int main(void) {
    aether_zpl_view view={&os,{ZPL_DACL_COUNT,ZPL_DACL_ACES}};
    aether_zpl_node node={0};aether_zpl_write_result r={0};
    for(unsigned i=0;i<AETHER_INSTALL_FILES;++i)assert(!aether_zpl_install_create(&view,2,3,i,200,0,&node,&r));
    assert(called==AETHER_INSTALL_FILES);node.object=999;r.txg=999;
    assert(aether_zpl_install_create(&view,2,3,AETHER_INSTALL_FILES,200,0,&node,&r)==EINVAL && !node.object && !r.txg && called==AETHER_INSTALL_FILES);
    uint64_t available=0;
    assert(!aether_zpl_install_available(&view,&available) && available==free_bytes);
    free_objects=AETHER_INSTALL_FILES;assert(aether_zpl_install_available(&view,&available)==ENOSPC);
    readonly=1;assert(aether_zpl_install_available(&view,&available)==EROFS && !available);
    aether_zpl_metadata metadata;good();assert(!aether_zpl_install_getattr(&view,2,3,&metadata));
    for(unsigned i=0;i<6;++i){good();observed.flags|=1u<<i;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EACCES && !metadata.node.object);}
    good();observed.uid=1;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EACCES);
    good();observed.gid=1;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EACCES);
    good();acl[2].mask|=ACE_EXECUTE;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EACCES);
    good();bad_count=1;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EACCES);
    good();bad_size=1;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EACCES);
    good();fail_sa=1;assert(aether_zpl_install_getattr(&view,2,3,&metadata)==EIO);
    return 0;
}
"""
        clang = '/opt/homebrew/Cellar/llvm@21/21.1.8/bin/clang'
        sdk = subprocess.check_output(['xcrun', '--show-sdk-path'], text=True, timeout=5).strip()
        with tempfile.TemporaryDirectory(prefix='aether-root-provider-') as temp:
            work = Path(temp)
            (work / 'provider-functions.inc').write_text(selected)
            (work / 'provider.c').write_text(fixture)
            binary = work / 'provider'
            for settings, installed in ((False, False), (True, False), (True, True)):
                with self.subTest(settings=settings, installed=installed):
                    subprocess.run([clang, '-isysroot', sdk, '-std=gnu11', '-O2', '-Wall',
                                    '-Wextra', '-Werror', '-I', str(work), '-I', str(VOLUME),
                                    *(['-DAETHER_ROOT_SETTINGS=1'] if settings else []),
                                    *(['-DAETHER_INSTALLED_SERVICE=1'] if installed else []),
                                    str(work / 'provider.c'), '-o', str(binary)], check=True, timeout=30)
                    subprocess.run([str(binary)], check=True, timeout=5)
