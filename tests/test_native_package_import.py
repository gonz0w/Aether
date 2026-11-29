# SPDX-License-Identifier: BSD-2-Clause
"""Execute import admission, lineage and launch bodies with recorded leaves."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import struct
import unittest

import test_native_package_query as query
import test_native_zsh_external as external
import test_native_zsh_file_exec as file_exec

ROOT = Path(__file__).resolve().parents[1]


def source():
    raw = query.process_source().rsplit('pub fn main()void{', 1)[0]
    raw = raw.replace('const FsRoles=K.roles;', 'const FsRoles=@import("roles");')
    raw = raw.replace('[7]', '[11]')
    raw = raw.replace('var channels:[12]Channel', 'var channels:[20]Channel')
    raw = raw.replace('return 6;', 'return 10;')
    raw = raw.replace('active=6', 'active=10')
    raw = raw.replace('active:usize=6', 'active:usize=10')
    raw = raw.replace('value<6', 'value<10')
    raw = raw.replace('*7+', '*11+')
    raw = raw.replace('states[to].app_binding.valid(', 'appBindingValid(&states[to].app_binding,')
    raw = raw.replace('var raw_args:[512]u8', 'var raw_args:[1152]u8')
    raw = raw.replace('var app_raw:[560]u8', 'var app_raw:[1200]u8')
    raw = raw.replace('fn byte(_: *State,address:usize,_:bool)?*u8{', 'fn byte(_: *State,address:usize,_:bool)?*u8{if(address>=0x954000 and address-0x954000<file_mapped)return &raw_file[address-0x954000];')
    raw = raw.replace(file_exec.block(raw, 'fn queryArgs('), r'''fn queryArgs()void{
 raw_args=@splat(0);raw_args[0]=2;raw_args[2]=1;raw_args[4]=166;raw_args[6]=1;
 raw_args[18]=4;raw_args[56]=156;
 @memcpy(raw_args[128..132],"awk\x00");@memset(raw_args[132..283],'a');
 @memcpy(raw_args[284..294],"ROOT=/pkg\x00");args_mapped=1152;
 query_cache_lengths=.{98304,512};
}''')
    setup = file_exec.block(raw, 'fn setup(')
    setup = setup.replace('c.createSession(6)', 'c.createImport(10)')
    setup = setup.replace('channels[10]', 'channels[18]').replace('channels[11]', 'channels[19]')
    setup = setup.replace('.transfer(6,', '.transfer(10,').replace('states[6]', 'states[10]')
    setup = setup.replace('AENAP003', 'AENAP004').replace(',560,.little', ',1200,.little')
    setup = setup.replace('[16..528]', '[16..1168]').replace('[528..536]', '[1168..1176]')
    setup = setup.replace('[536..544]', '[1176..1184]').replace('[544..552]', '[1184..1192]')
    raw = raw.replace(file_exec.block(raw, 'fn setup('), setup)
    return raw + r'''
pub fn main()void{
 setup();queryArgs();
 for(1..9)|from|copyChild(from,from+1);
 check(hashLastSlot()==9 and hashProcessValid(9,true),"NINTH_APP_CHAIN");
 states[7].generation+=1;check(!hashProcessValid(9,true),"STALE_ANCESTOR");
 setup();queryArgs();copyChild(1,2);states[2].frozen=true;
 raw_args[8]=3;
 var f=fileFrame();f.rdx=0x954000;f.r9=512;query_cache_lengths[1]=512;
 // Reuse the checked fixture ELF from the first cache, with exact known length.
 f.rdx=0x910000;f.r9=98304;
 _=fileExecOperation(&f);check(response==-13,"FIND_TAG_REJECTS_WRONG_CACHE");
 setup();queryArgs();copyChild(1,2);states[2].frozen=true;
 query_cache_lengths[1]=98304;raw_args[8]=3;
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x954000,.r10=states[2].freeze_sequence,.r8=0x1000,.r9=98304});
 check(response==0 and states[2].import_find and states[2].image_commit.image==0xc005,"TRUSTED_FIND_EXEC_MARKER");
 _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=states[2].freeze_sequence});
 check(response==0,"FIND_EXEC_PUBLICATION");
 raw_args[8]=0;states[2].frozen=true;
 _=copyOperation(&copyFrame(2,3));
 check(response==3 and states[3].import_callback,"FIND_COPY_RETAINS_CALLBACK_PROVENANCE");
 states[3].frozen=true;states[3].freeze_sequence=7;
 const before=mutations;
 _=fileExecOperation(&.{.rax=0x2300b,.rdi=0xa001,.rsi=3,.rdx=0x910000,.r10=7,.r8=0x1000,.r9=98304});
 check(response==-13 and mutations==before,"CALLBACK_COPY_CANNOT_EXEC_GENERIC_TOOL");
 _=execOperation(&.{.rax=0x23007,.rdi=0xa001,.rsi=3,.rdx=0xc001,.r10=7,.r8=0x1000});
 check(response==0 and !states[3].import_callback and !states[3].import_find,"CALLBACK_COMMITS_SHELL");
 std.debug.print("IMPORT_PROCESS_PASS\n",.{});
}
'''


class ImportKernel(unittest.TestCase):
    def test_run_mapping_has_only_the_verified_installed_cache(self):
        raw = bytearray(2048)
        raw[:8] = b'AEPQ0002'
        struct.pack_into('<IIII', raw, 8, 2, 8, 19, len(raw))
        lengths = [272232, 19, 0, 18531, 277840, 9717, 4422, 41089, 3101, 1757,
                   519, 512, 1208, 256, 100, 0, 27648, 1286, 6]
        for i, length in enumerate(lengths):
            struct.pack_into('<IIII', raw, 64 + i * 64, i + 1,
                             0o700 if i in (0, 4) else 0o600, length, 0)
        scaffold = query.mapping_source().rsplit('pub fn main()void{', 1)[0]
        scaffold = scaffold.replace('[7]', '[11]').replace('return 6;', 'return 10;')
        program = scaffold + r'''pub fn main()void{
 const s=&states[10];for(0..22)|i|addPage(s,0x400000+i*4096,5);mapOwnerStack(s);
 mapQueryOwner(s,@embedFile("reference.bin"));
 check(import_installed_length==27648,"EXACT_INSTALLED_LENGTH");
 check(query_cache_lengths[0]==0 and query_cache_lengths[1]==0,"RUN_HAS_NO_QUERY_TOOL_CACHE");
 check(byte(s,0x910000,false)==null and byte(s,0x954000,false)==null and byte(s,0x9a0000,false)==null,"NO_RUN_SCRIPTS_OR_TOOLS");
 for(0..7)|i|{
  const address=0x9c0000+i*4096;
  check(byte(s,address,true)!=null,"INSTALLED_CACHE_MAPPED");
  for(states[0..10])|*peer|check(pte(peer,address)==0,"INSTALLED_CACHE_OWNER_ONLY");
  for(0..4096)|j|check(byte(s,address+j,false).?.*==0,"INSTALLED_CACHE_ZERO");
 }
 check(byte(s,0x9bf000,false)==null and byte(s,0x9c7000,false)==null,"INSTALLED_CACHE_GUARDS");
 check(s.count==42 and s.count<=192,"RUN_PAGE_LEDGER");
 std.debug.print("IMPORT_MAPPING_PASS\n",.{});
}'''
        with tempfile.TemporaryDirectory(prefix='aether-import-mapping-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'mapping.zig').write_text(program)
            (root / 'reference.bin').write_bytes(raw)
            (root / 'options.zig').write_text('pub const stack=true;pub const native_zsh_external=true;pub const native_package_import=true;pub const native_package_query=true;')
            result = subprocess.run(['zig', 'run', '--cache-dir', str(root / 'cache'),
                '--global-cache-dir', str(root / 'global'), '--dep', 'query', '--dep', 'roles',
                '--dep', 'build_options', f'-Mroot={root}/mapping.zig',
                f'-Mroles={root}/kernel/arch/x86_64/native_import_roles.zig',
                f'-Mquery={root}/kernel/native_fs_package_import.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('IMPORT_MAPPING_PASS', result.stderr)

    def test_actual_import_process_paths(self):
        with tempfile.TemporaryDirectory(prefix='aether-import-kernel-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'kernel/facade.zig').write_text(file_exec.FACADE)
            (root / 'process.zig').write_text(source())
            options = {**external.OPTIONS, **file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            result = subprocess.run(
                ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                 '--dep', 'kernel', '--dep', 'roles', '--dep', 'build_options', f'-Mroot={root}/process.zig',
                 f'-Mkernel={root}/kernel/facade.zig', f'-Mroles={root}/kernel/arch/x86_64/native_import_roles.zig',
                 f'-Mbuild_options={root}/options.zig'], capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('IMPORT_PROCESS_PASS', result.stderr)
