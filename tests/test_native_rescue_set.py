# SPDX-License-Identifier: BSD-2-Clause
"""Actual pinned kernel archive selection and replacement without user bytes.

Set AETHER_RESCUE_SET_ARCHIVE to the retained archive; run
python3 -B -m unittest discover -s tests -p test_native_rescue_set.py -v.
The fixture substitutes MMU/load leaves and terminal observation. Selection,
ELF/resource preflight, copy, publication and reclaim are production bodies.
"""
from pathlib import Path
import hashlib
import json
import shlex
import os
import struct
import sys
import tempfile
import unittest

import test_native_rescue_diskless as base
from test_native_cleanup import block
from test_fs_session import small_elf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from persistent_zsh_serial import TOYBOX_STEPS
OUT = ROOT / 'userland/build/issue501-kernel'


def expected_invocations():
    """Use the runner table independently of the kernel selector."""
    expected = [
        ['awk', '{print $1}'], ['chmod', '600', '/missing'],
        ['cmp', '/missing', '/absent'], ['cp', '/missing', '/absent'],
        ['find', '/missing', '-print'], ['grep', '-F', 'Aether'],
        ['ls', '/missing'], ['mv', '/missing', '/absent'], ['rm', '/missing'],
        ['sed', 's/old/new/g'], ['sha256sum'], ['sort', '--parallel=1', '-S', '64K'],
        ['stty', '-a'], ['tail', '-n', '2'], ['tr', '-d', '[:space:]'],
    ]
    for line, _, _ in TOYBOX_STEPS:
        command = line.decode().split(';', 1)[0]
        words = shlex.split(command)
        if not words[0].startswith('/bin/'):
            raise AssertionError('runner command lacks canonical path')
        words[0] = words[0][5:]
        expected.append(words)
    if len(expected) != 31 or expected[17][1][-2:] != chr(92) + 'n':
        raise AssertionError('runner command set or printf escape changed')
    return expected


class RescueSet(unittest.TestCase):
    def test_all_actual_archive_replacements_without_user_executable_reads(self):
        selected = os.environ.get('AETHER_RESCUE_SET_ARCHIVE')
        if selected is None:
            self.skipTest('actual archive coverage requires AETHER_RESCUE_SET_ARCHIVE')
        archive = Path(selected).read_bytes()
        reference = b'AERSET01' + hashlib.sha256(archive).digest() + bytes(984)
        sample = small_elf()
        nested = struct.pack('<8sIIIIQ', b'AENMX012', len(sample), len(sample), len(sample), 1, 0)
        nested += bytes(range(160)) + sample * 3 + b'\0'
        envelope = struct.pack('<8sIIII32sQ', b'AENFS014', len(sample), len(nested), len(reference),
                               0, bytes(32), 0) + sample + nested + reference
        fixture = base.DisklessKernel('runTest')
        source = fixture.tools_source()
        setup = block(source, 'fn setup(')
        setup = setup[:setup.index(' const row1=')] + r'''
 const reference=@embedFile("reference.bin");
 make_reference_first=16;make_reference_length=reference.len;development_pair_length=0;import_installed_length=0;
 const pinned:[*]u8=@ptrCast(&states[10].backing[make_reference_first]);
 @memcpy(pinned[0..reference.len],reference);file_mapped=0;reclaimed=0;
}
'''
        source = source.replace(block(source, 'fn setup('), setup)
        source = source.replace('fn byte(_: *State,address:usize,_:bool)?*u8{',
                                'fn byte(_: *State,address:usize,_:bool)?*u8{if(address>=0x9c0000 and address<0x9c0000+1536*1024)@panic("USER_EXECUTABLE_READ");')
        source = source.replace(block(source, 'fn toolFrame('), r'''fn toolFrame()Frame{return .{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x9c0000,.r10=7,.r8=0x1000,.r9=1};}''')
        forms = expected_invocations()
        vectors = 'const expected_forms = [_][]const []const u8{\n' + ''.join(
            ' &.{' + ','.join(json.dumps(word) for word in form) + '},\n' for form in forms) + '};\n'
        source = source[:source.index('pub fn main()void{')] + vectors + r'''
fn packArgs(form:[]const []const u8)void{
 raw_args=@splat(0);raw_args[6]=1;raw_args[0]=@intCast(form.len);
 var used:usize=0;
 for(form,0..)|word,i|{std.mem.writeInt(u16,raw_args[16+i*2..][0..2],@intCast(used),.little);@memcpy(raw_args[128+used..][0..word.len],word);used+=word.len+1;}
 std.mem.writeInt(u16,raw_args[4..6],@intCast(used),.little);args_mapped=1152;
}
fn setArgs(index:usize)void{packArgs(expected_forms[index]);}
pub fn main()void{
 const reference=@embedFile("reference.bin");const archive=@embedFile("native_rescue_set_archive");
 const payload=K.FsQuery.parseRescueSet(reference) catch @panic("SET_REFERENCE");
 check(payload.phase==8 and payload.pages()==1,"SET_ONE_PAGE");
 for(payload.members)|member|check(member.length==0,"SET_NO_USER_IMAGES");
 const entries=K.FsQuery.rescueSetArchive(archive) catch @panic("SET_ARCHIVE");
 check(entries.len==16 and K.FsQuery.rescue_set_invocations.len==31 and expected_forms.len==31,"COMBINED_COUNTS");
 _=K.Session.parseRescueSetApplication(@embedFile("envelope.bin")) catch @panic("SET_ENVELOPE");
 if(K.Session.parseDevelopmentApplication(@embedFile("envelope.bin")))|_|check(false,"TOYBOX_ACCEPTED_SET")else |_|{}
 if(K.Session.parseRescueTrApplication(@embedFile("envelope.bin")))|_|check(false,"TR_ACCEPTED_SET")else |_|{}
 var bad=reference.*;bad[8]^=1;
 if(K.FsQuery.parseRescueSet(&bad))|_|check(false,"BAD_SET_PIN")else |_|{}
 if(K.FsQuery.rescueSetArchive(@embedFile("bad-archive.bin")))|_|check(false,"BAD_ARCHIVE_PIN")else |_|{}
 setup();copied();
 for([_][]const u8{"awk","/bin/awk","./awk","env","toybox"})|name|{toolArgs(name);denyExec(toolFrame(),-13);}
 setArgs(0);raw_args[128]='A';denyExec(toolFrame(),-13);
 setArgs(0);raw_args[8]=3;denyExec(toolFrame(),-13);
 setArgs(0);const used=std.mem.readInt(u16,raw_args[4..6],.little);raw_args[2]=1;
 std.mem.writeInt(u16,raw_args[56..58],used,.little);@memcpy(raw_args[128+used..][0..4],"X=1\x00");std.mem.writeInt(u16,raw_args[4..6],used+4,.little);denyExec(toolFrame(),-13);
 setArgs(0);var f=toolFrame();f.r9=2;denyExec(f,-14);f=toolFrame();f.rdx=0x910000;denyExec(f,-14);
 setArgs(17);packArgs(&.{"printf","TOOL:%s:%d\n","ok","7"});denyExec(toolFrame(),-13);
 setup();
 for(expected_forms,0..)|_,index|{
  const entry=entries[if(index<15)index else 15];
  copied();setArgs(index);
  const args=K.launch.importArguments(&raw_args) catch @panic("EXPECTED_ARGUMENTS");
  const selected=K.FsQuery.rescueSetExecutable(reference,archive,&args) orelse @panic("EXPECTED_SELECTION");
  check(std.mem.eql(u8,selected,entry),"EXACT_ARCHIVE_ENTRY");
  const image=K.elf.parseApplication(entry) catch @panic("ACTUAL_SET_ELF");
  raw_args[128]^=0x20;denyExec(toolFrame(),-13);raw_args[128]^=0x20;
  _=fileExecOperation(&toolFrame());check(response==0 and loaded_len==entry.len and loaded_entry==image.entry,"SET_REPLACEMENT");
  check(std.mem.allEqual(u8,&third_bytes,0xa5),"SET_NO_EXECUTABLE_CACHE");
  _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=7});check(response==0,"SET_PUBLICATION");
  states[2].terminal=true;for([_]usize{2,3})|i|{channels[i].closeOwner(2);channels[i].closeOwner(10);}
  _=reclaimChild();check(response==0 and states[2].generation==index+1 and reclaimed==index+1 and !states[2].admitted and !states[2].app_binding.bound(),"SET_RECLAIM");
  for([_]usize{2,3})|i|check(channels[i].createImport(10)>0,"SET_PAIR_REUSE");
 }
 states[2].generation=48;states[1].frozen=true;_=copyOperation(&copyFrame(1,2));check(response==-28 and !states[2].admitted,"COMBINED_GENERATION_LIMIT");
 check(!states[0].admitted and states[0].generation==0,"SET_NO_ENGINE");
 std.debug.print("IMMUTABLE_SET_31_REPLACEMENTS_PASS\n",.{});
}
'''
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='set-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(source)
            (out / 'reference.bin').write_bytes(reference)
            (out / 'envelope.bin').write_bytes(envelope)
            bad = bytearray(archive);bad[-1] ^= 1
            (out / 'bad-archive.bin').write_bytes(bad)
            options = {**base.imports.external.OPTIONS, **base.imports.file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False, 'native_rescue_diskless': True,
                       'native_rescue_tools': True, 'native_rescue_set': True, 'native_skip_zero': False}
            (out / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            with tempfile.NamedTemporaryFile(mode='w', prefix='.rescue-set-host-', suffix='.zig',
                                             dir=base.kernel_view(out)) as facade:
                facade.write(base.imports.FACADE.replace('native_fs_package_query.zig', 'native_fs_package_import.zig') +
                             'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");'
                             'pub const Session=@import("native_fs_session.zig");')
                facade.flush()
                self.assertIn('IMMUTABLE_SET_31_REPLACEMENTS_PASS', fixture.run_checked([
                    'zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global',
                    '--dep', 'kernel', '--dep', 'build_options', '--dep', 'native_rescue_set_archive', '-Mroot=' + str(out / 'main.zig'),
                    '-Mkernel=' + facade.name, '-Mbuild_options=' + str(out / 'options.zig'),
                    '-Mnative_rescue_set_archive=' + str(Path(selected).resolve())]))

    def test_production_owner_mapping_has_one_reference_and_no_executable_pages(self):
        selected = os.environ.get('AETHER_RESCUE_SET_ARCHIVE')
        if selected is None:
            self.skipTest('actual archive coverage requires AETHER_RESCUE_SET_ARCHIVE')
        reference = b'AERSET01' + hashlib.sha256(Path(selected).read_bytes()).digest() + bytes(984)
        scaffold = base.imports.query.mapping_source().rsplit('pub fn main()void{', 1)[0]
        scaffold = scaffold.replace('[7]', '[11]').replace('[192]', '[208]')
        scaffold = scaffold.replace('*192+', '*208+').replace('return 6;', 'return 10;')
        scaffold = scaffold.replace('@import("roles")', '@import("kernel").roles').replace('@import("query")', '@import("kernel").query')
        program = scaffold + r'''pub fn main()void{
 const owner=&states[10];for(0..22)|i|addPage(owner,0x400000+i*4096,5);mapOwnerStack(owner);
 const before=owner.count;mapQueryOwner(owner,@embedFile("reference.bin"));
 check(import_channel_phase==8 and import_installed_length==0 and development_pair_length==0,"SET_NO_STAGED_IMAGE");
 check(query_cache_lengths[0]==0 and query_cache_lengths[1]==0,"SET_NO_QUERY_IMAGES");
 check(owner.count==before+10 and owner.count==36 and owner.count<=FsRoles.owner_pages,"SET_FIXED_PAGE_LEDGER");
 for([_]usize{0x910000,0x954000,0x9a0000,0x9c0000})|address|check(byte(owner,address,false)==null,"SET_NO_EXECUTABLE_MAPPING");
 check(byte(owner,FsQuery.reference_base,false)!=null and byte(owner,FsQuery.reference_base,true)==null,"SET_REFERENCE_RO");
 check(byte(owner,FsQuery.reference_base+4096,false)==null,"SET_SINGLE_REFERENCE_PAGE");
 check(make_reference_length==1024 and make_reference_first==before+9,"SET_REFERENCE_CUSTODY");
 for(states[0..10])|*peer|check(pte(peer,FsQuery.reference_base)==0,"SET_OWNER_ONLY_REFERENCE");
 std.debug.print("SET_NO_ADDITIONAL_EXECUTABLE_PAGES_PASS\n",.{});
}'''
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='mapping-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(program)
            (out / 'reference.bin').write_bytes(reference)
            (out / 'options.zig').write_text('pub const stack=true;pub const native_zsh_external=true;pub const native_package_import=true;pub const native_package_query=true;pub const native_rescue_tools=true;pub const native_rescue_set=true;')
            with tempfile.NamedTemporaryFile(mode='w', prefix='.set-mapping-', suffix='.zig',
                                             dir=base.kernel_view(out)) as facade:
                facade.write('pub const roles=@import("arch/x86_64/native_import_roles.zig");pub const query=@import("native_fs_package_import.zig");')
                facade.flush()
                self.assertIn('SET_NO_ADDITIONAL_EXECUTABLE_PAGES_PASS', base.DisklessKernel('runTest').run_checked([
                    'zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global',
                    '--dep', 'kernel', '--dep', 'build_options', '-Mroot=' + str(out / 'main.zig'),
                    '-Mkernel=' + facade.name, '-Mbuild_options=' + str(out / 'options.zig')]))
