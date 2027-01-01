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


def mapping_fixture(root, program):
    # Query imports launch, which imports roles. Zig requires a single module owner.
    (root / 'kernel/fixture.zig').write_text(
        'pub const roles=@import("arch/x86_64/native_import_roles.zig");'
        'pub const query=@import("native_fs_package_import.zig");')
    return (program.replace('@import("roles")', '@import("kernel").roles')
            .replace('@import("query")', '@import("kernel").query'))


FACADE = file_exec.FACADE + """
pub const DesktopRestart=@import("native_desktop_restart.zig");
pub const DesktopNet=@import("native_desktop_network.zig");
pub const ChannelModule=@import("native_channel.zig");
"""


def source():
    raw = query.process_source().rsplit('pub fn main()void{', 1)[0]
    raw = raw.replace('@import("../../native_channel.zig")', 'K.ChannelModule')
    raw += """
const desktop_network_peer=false;const DesktopNet=K.DesktopNet;
const visible_peer=false;const visible_host=false;const installed_probe=false;
const desktop_restart=false;const visible_epoch:u64=1;
const DesktopRestart=K.DesktopRestart;var manager_restart_pin:DesktopRestart.Pin=.{};
const handoff=enum{fresh,terminal}.fresh;var graphical_roots=[2]u64{0,0};
var graphical_probed=[2]bool{false,false};
const Console=struct{fn modeProbe(_:[2]u64,_:usize,_:u64,_:bool)bool{unreachable;}};
const serial=struct{fn write(_:[]const u8)void{unreachable;}};
fn bindSeat(_:*State,_:usize)void{unreachable;}
"""
    raw += 'const x11_probe=false;const X11Probe=@compileError("OFFLINE_X11");\n'
    raw = raw.replace('image:u64=0,pending:bool=false}', 'image:u64=0,pending:bool=false,terminal_tool:bool=false}')
    raw = raw.replace('const FsRoles=K.roles;', 'const FsRoles=K.import_roles;')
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
    def test_worker_binding_visits_every_import_domain(self):
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        declarations = '\n'.join(line for line in native.splitlines()
                                 if line.startswith(('var service_children:', 'var small_children:')))
        bodies = '\n'.join(file_exec.block(native, f'fn {name}(')
                           for name in ('bindChildren', 'backingOwner'))
        template = '''
const std = @import("std");
const roles = @import("roles");
const combined_profile = PROFILE;
const service_workers = true;
const Child = struct { marker: u8 = 0 };
const State = struct { children: []Child = &.{} };
var states: [if (combined_profile) roles.domain_count else 4]State = @splat(.{});
fn require(ok: bool) void { std.debug.assert(ok); }
'''
        main = '''
pub fn main() void {
    for (&states, 0..) |*state, slot| {
        bindChildren(state);
        require(state.children.len == (if (slot == 0) @as(usize, 82) else if (combined_profile) 0 else 2));
        if (slot > 0 and !combined_profile) {
            state.children[0].marker = @intCast(slot);
        }
    }
    if (!combined_profile) {
        for (states[1..], 1..) |state, slot| require(state.children[0].marker == slot);
    }
}
'''
        with tempfile.TemporaryDirectory(prefix='aether-import-worker-binding-') as directory:
            root = Path(directory)
            for profile in ('true', 'false'):
                with self.subTest(combined_profile=profile):
                    program = root / 'binding.zig'
                    program.write_text(template.replace('PROFILE', profile) + declarations + '\n' + bodies + main)
                    result = subprocess.run(
                        ['zig', 'run', '--cache-dir', str(root / 'cache'),
                         '--global-cache-dir', str(root / 'global'), '--dep', 'roles',
                         f'-Mroot={program}',
                         f'-Mroles={ROOT}/kernel/arch/x86_64/native_import_roles.zig'],
                        capture_output=True, text=True, timeout=60, cwd=ROOT)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_outer_and_nested_owner_limits_are_import_only(self):
        image = query.capacity.small_elf()
        reference = bytearray(2048)
        reference[:8] = b'AEPQ0002'
        struct.pack_into('<IIII', reference, 8, 2, 4, 19, len(reference))
        lengths = [278528, 19, 0, 18531, 278528, 9717, 4422, 41089, 3101, 1757,
                   519, 512, 1208, 256, 100, 0, 27648, 1286, 6]
        for i, length in enumerate(lengths):
            struct.pack_into('<IIII', reference, 64 + i * 64, i + 1,
                             0o700 if i in (0, 4) else 0o600, length, 0)
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        bootstrap = next(line for line in native.splitlines() if line.startswith('var bootstrap:'))
        program = ('const FsRoles=@import("roles");const pipeline_capacity=true;const firewall=false;const firewall_restart=false;\n'
                   + file_exec.block(native, 'fn importEnabled(') + '\n' + bootstrap + '\n'
                   + r'''const std=@import("std");const Fs=@import("session");
fn check(ok:bool,comptime label:[]const u8)void{if(!ok){std.debug.print("{s}\n",.{label});std.process.exit(91);}}
pub fn main()void{
 const inputs=[_] []const u8{@embedFile("old-cap.bin"),@embedFile("expanded.bin"),@embedFile("exact.bin"),@embedFile("excess.bin")};
 const sizes=[_]usize{124*1024,124*1024+1,132*1024,132*1024+1};
 for(inputs,sizes)|raw,size|{
  if(Fs.parseImportApplication(raw))|good|{
   check(size<=132*1024 and good.session.supervisor.len==size,"IMPORT_OWNER_EXACT_BOUND");
   check(bootstrap.len==good.session.entropy.len,"IMPORT_BOOTSTRAP_COVERS_ALL_DOMAIN_ENTROPY");
   @memcpy(bootstrap[0..good.session.entropy.len],good.session.entropy);
   check(bootstrap[bootstrap.len-1]==159,"IMPORT_BOOTSTRAP_PRESERVES_LAST_ENTROPY_BYTE");
  }else |_|check(size>132*1024,"IMPORT_OWNER_REJECTED_IN_BOUND");
  if(Fs.parseQueryApplication(raw))|_|check(false,"IMPORT_WIRE_IN_QUERY")else |_|{}
 }
 check(Fs.import_application_envelope_limit-Fs.query_application_envelope_limit==8192+80,"IMPORT_OUTER_LIMIT_ROUTING");
 std.debug.print("IMPORT_OWNER_LIMIT_PASS\n",.{});
}''')
        with tempfile.TemporaryDirectory(prefix='aether-import-limits-') as directory:
            root = Path(directory)
            for name, size in (('old-cap', 124 * 1024), ('expanded', 124 * 1024 + 1),
                               ('exact', 132 * 1024), ('excess', 132 * 1024 + 1)):
                nested = struct.pack('<8sIIIIQ', b'AENMX012', len(image), len(image), len(image), size, 0)
                nested += bytes(range(160)) + image * 3 + bytes(size)
                outer = struct.pack('<8sIIII32sQ', b'AENFS012', len(image), len(nested), len(reference),
                                    0, bytes(32), 0) + image + nested + reference
                (root / (name + '.bin')).write_bytes(outer)
            (root / 'limits.zig').write_text(program)
            (root / 'options.zig').write_text('pub const native_package_import = true;\n')
            shutil.copyfile(ROOT / 'kernel/arch/x86_64/native_import_roles.zig', root / 'roles.zig')
            result = subprocess.run(['zig', 'run', '--cache-dir', str(root / 'cache'),
                '--global-cache-dir', str(root / 'global'), '--dep', 'session', '--dep', 'roles',
                '--dep', 'build_options', f'-Mroot={root}/limits.zig',
                f'-Msession={ROOT}/kernel/native_fs_session.zig',
                f'-Mroles={root}/roles.zig',
                f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('IMPORT_OWNER_LIMIT_PASS', result.stderr)

    def test_import_maximum_cache_mapping_fits_selected_owner_backing(self):
        raw = bytearray(2048)
        raw[:8] = b'AEPQ0002'
        struct.pack_into('<IIII', raw, 8, 2, 4, 19, len(raw))
        lengths = [278528, 19, 0, 18531, 278528, 9717, 4422, 41089, 3101, 1757,
                   519, 512, 1208, 256, 100, 0, 27648, 1286, 6]
        for i, length in enumerate(lengths):
            struct.pack_into('<IIII', raw, 64 + i * 64, i + 1,
                             0o700 if i in (0, 4) else 0o600, length, 0)
        scaffold = query.mapping_source().rsplit('pub fn main()void{', 1)[0]
        scaffold = scaffold.replace('[7]', '[11]').replace('[192]', '[208]')
        scaffold = scaffold.replace('*192+', '*208+').replace('return 6;', 'return 10;')
        native = (ROOT / 'kernel/arch/x86_64/native_c.zig').read_text()
        scaffold += file_exec.block(native, 'fn ownerDataStartup(')
        start = file_exec.block(native, 'fn mapSupervisor(')
        audit_start = start.index('        const code_pages = ', start.index('    ownerDataStartup('))
        audit_end = start.index('        if (queryEnabled()) mapQueryOwner', audit_start)
        scaffold += 'fn initialStackAudit(s:*State,supervisor_code:[]const u8)void{\n' + start[audit_start:audit_end] + '}\n'
        scaffold = scaffold.replace('fn require(ok:bool)void{check(ok,"PRODUCTION_INVARIANT");}',
            'var negative_audit=false;var audit_failures:usize=0;fn require(ok:bool)void{if(negative_audit){if(!ok)audit_failures+=1;}else check(ok,"PRODUCTION_INVARIANT");}')
        program = scaffold + r'''pub fn main()void{
 const s=&states[10];for(0..33)|i|addPage(s,0x400000+i*4096,5);mapOwnerStack(s);
 ownerDataStartup(&s.context().frame);initialStackAudit(s,&([_]u8{0}**(132*1024)));
 negative_audit=true;
 for(0..5)|case|{
  const saved=s.pages[33];const count=s.count;const rsp=s.context().frame.rsp;
  switch(case){0=>s.pages[33].flags=7,1=>s.backing[33][0]=1,2=>s.pages[33].address=0x7ff000,3=>s.count-=1,4=>s.context().frame.rsp-=4096,else=>unreachable,}
  audit_failures=0;initialStackAudit(s,&([_]u8{0}**(132*1024)));
  check(audit_failures!=0,"IMPORT_STACK_AUDIT_REJECTS_STALE_OR_UNSAFE_LAYOUT");
  s.pages[33]=saved;s.backing[33][0]=0;s.count=count;s.context().frame.rsp=rsp;
 }
 negative_audit=false;
 check(FsRoles.owner_stack_pages==4 and s.context().frame.rsp==0x802000-8,"IMPORT_STACK_SIZE_AND_TOP");
 for(0..4)|i|{
  check(pte(s,0x7fe000+i*4096)==backingFrame(s,33+i)|7|nx,"IMPORT_STACK_RW_NX");
  for(s.backing[33+i])|value|check(value==0,"IMPORT_STACK_ZERO");
  for(states[0..10])|*peer|check(pte(peer,0x7fe000+i*4096)==0,"IMPORT_STACK_OWNER_ONLY");
 }
 check(byte(s,0x7fd000,false)==null and byte(s,0x802000,false)==null,"IMPORT_STACK_GUARDS");
 mapQueryOwner(s,@embedFile("reference.bin"));
 check(import_channel_phase==4,"PARSED_IMPORT_HANDOFF_PHASE");
 check(query_cache_lengths[0]==278528 and query_cache_lengths[1]==278528,"IMPORT_MAX_TOOL_INTAKE");
 check(s.count==203 and s.count<=FsRoles.owner_pages,"IMPORT_PAGE_LEDGER");
 check(s.backing.len==208 and s.pages.len==208,"IMPORT_RECORD_AND_BACKING_BOUND");
 check(byte(s,0x421000,false)==null,"OWNER_RX_GUARD");
 for(0..68)|i|{
  check(byte(s,0x910000+i*4096,true)!=null,"FIRST_TOOL_MAPPED");
  check(byte(s,0x954000+i*4096,true)!=null,"SECOND_TOOL_MAPPED");
 }
 for(states[0..10])|*peer|check(pte(peer,0x910000)==0 and pte(peer,0x954000)==0,"OWNER_CACHE_ISOLATION");
 std.debug.print("IMPORT_MAX_MAPPING_PASS\n",.{});
}'''
        with tempfile.TemporaryDirectory(prefix='aether-import-memory-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'mapping.zig').write_text(mapping_fixture(root, program))
            (root / 'reference.bin').write_bytes(raw)
            (root / 'options.zig').write_text('pub const stack=true;pub const native_zsh_external=true;pub const native_package_import=true;pub const native_package_query=true;pub const native_package_hash=true;')
            result = subprocess.run(['zig', 'run', '--cache-dir', str(root / 'cache'),
                '--global-cache-dir', str(root / 'global'), '--dep', 'kernel',
                '--dep', 'build_options', f'-Mroot={root}/mapping.zig',
                f'-Mkernel={root}/kernel/fixture.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('IMPORT_MAX_MAPPING_PASS', result.stderr)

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
        scaffold = scaffold.replace('[7]', '[11]').replace('[192]', '[208]')
        scaffold = scaffold.replace('*192+', '*208+').replace('return 6;', 'return 10;')
        program = scaffold + r'''pub fn main()void{
 const s=&states[10];for(0..22)|i|addPage(s,0x400000+i*4096,5);mapOwnerStack(s);
 mapQueryOwner(s,@embedFile("reference.bin"));
 check(import_channel_phase==8,"PARSED_RUN_PHASE");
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
 check(s.count==43 and s.count<=FsRoles.owner_pages,"RUN_PAGE_LEDGER");
 std.debug.print("IMPORT_MAPPING_PASS\n",.{});
}'''
        with tempfile.TemporaryDirectory(prefix='aether-import-mapping-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'mapping.zig').write_text(mapping_fixture(root, program))
            (root / 'reference.bin').write_bytes(raw)
            (root / 'options.zig').write_text('pub const stack=true;pub const native_zsh_external=true;pub const native_package_import=true;pub const native_package_query=true;')
            result = subprocess.run(['zig', 'run', '--cache-dir', str(root / 'cache'),
                '--global-cache-dir', str(root / 'global'), '--dep', 'kernel',
                '--dep', 'build_options', f'-Mroot={root}/mapping.zig',
                f'-Mkernel={root}/kernel/fixture.zig', f'-Mbuild_options={root}/options.zig'],
                capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('IMPORT_MAPPING_PASS', result.stderr)

    def test_actual_import_process_paths(self):
        with tempfile.TemporaryDirectory(prefix='aether-import-kernel-') as directory:
            root = Path(directory)
            shutil.copytree(ROOT / 'kernel', root / 'kernel')
            (root / 'kernel/facade.zig').write_text(FACADE +
                'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");')
            (root / 'process.zig').write_text(source())
            options = {**external.OPTIONS, **file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False}
            (root / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            result = subprocess.run(
                ['zig', 'run', '--cache-dir', str(root / 'cache'), '--global-cache-dir', str(root / 'global'),
                 '--dep', 'kernel', '--dep', 'build_options', f'-Mroot={root}/process.zig',
                 f'-Mkernel={root}/kernel/facade.zig',
                 f'-Mbuild_options={root}/options.zig'], capture_output=True, text=True, timeout=60, cwd=ROOT)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn('IMPORT_PROCESS_PASS', result.stderr)
