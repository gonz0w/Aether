# SPDX-License-Identifier: BSD-2-Clause
"""Bound the actual pinned GNU tr module and production replacement path.

Set AETHER_RESCUE_TR_ELF to the retained stripped target ELF, then run
python3 -B -m unittest discover -s tests -p test_native_rescue_tr.py -v.
The shared fixture substitutes hardware mapping, loading and terminal observation;
copy, exec, publish and reclaim bodies are production code.
"""
from pathlib import Path
import os
import struct
import tempfile
import unittest

import test_native_rescue_diskless as base
from test_native_cleanup import block
from test_fs_session import small_elf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'userland/build/issue496-kernel'


class RescueTr(unittest.TestCase):
    def test_pinned_reference_envelope_actual_replacement_and_cleanup(self):
        selected = os.environ.get('AETHER_RESCUE_TR_ELF')
        if selected is None:
            self.skipTest('actual target coverage requires AETHER_RESCUE_TR_ELF')
        image = Path(selected).read_bytes()
        self.assertGreater(len(image), 0)
        self.assertLessEqual(len(image), 176 * 1024)
        reference = struct.pack('<8sI52x', b'AERTR001', len(image)) + image
        sample = small_elf()
        nested = struct.pack('<8sIIIIQ', b'AENMX012', len(sample), len(sample), len(sample), 1, 0)
        nested += bytes(range(160)) + sample * 3 + b'\0'
        envelope = struct.pack('<8sIIII32sQ', b'AENFS014', len(sample), len(nested), len(reference),
                               0, bytes(32), 0) + sample + nested + reference
        fixture = base.DisklessKernel('runTest')
        source = fixture.tools_source()
        setup = block(source, 'fn setup(')
        setup = setup[:setup.index(' const row1=')] + r'''
 const image=@embedFile("tr.elf");
 @memcpy(raw_file[0..image.len],image);file_mapped=image.len;
 const reference=@embedFile("reference.bin");
 make_reference_first=16;make_reference_length=reference.len;development_pair_length=image.len;
 const pinned:[*]u8=@ptrCast(&states[10].backing[make_reference_first]);
 @memcpy(pinned[0..reference.len],reference);
 trArgs();reclaimed=0;
}
'''
        source = source.replace(block(source, 'fn setup('), setup)
        source = source.replace(block(source, 'fn toolFrame('), r'''fn toolFrame()Frame{return .{.rax=0x2300b,.rdi=0xa001,.rsi=2,.rdx=0x9c0000,.r10=7,.r8=0x1000,.r9=development_pair_length};}''')
        source = source[:source.index('pub fn main()void{')] + r'''
fn trArgs()void{
 raw_args=@splat(0);raw_args[0]=3;raw_args[4]=16;raw_args[6]=1;
 raw_args[18]=3;raw_args[20]=6;
 @memcpy(raw_args[128..144],"tr\x00-d\x00[:space:]\x00");args_mapped=1152;
}
pub fn main()void{
 const reference=@embedFile("reference.bin");
 const payload=K.FsQuery.parseRescueTr(reference) catch @panic("PINNED_REFERENCE");
 check(payload.phase==8 and payload.members[18].offset==64 and payload.members[18].length==@embedFile("tr.elf").len,"TR_PAYLOAD_GEOMETRY");
 for(payload.members[0..18])|member|check(member.length==0,"NO_TOYBOX_MEMBERS");
 _=K.Session.parseRescueTrApplication(@embedFile("envelope.bin")) catch @panic("TR_ENVELOPE");
 if(K.Session.parseDevelopmentApplication(@embedFile("envelope.bin")))|_|check(false,"TOYBOX_ACCEPTED_TR")else |_|{}
 for([_] []const u8{@embedFile("bad-header.bin"),@embedFile("bad-identity.bin"),@embedFile("bad-trailing.bin")})|bad|{
  if(K.Session.parseRescueTrApplication(bad))|_|check(false,"BAD_TR_BOOT_ACCEPTED")else |_|{}
 }
 setup();copied();
 for([_][]const u8{"cat","tr","/bin/tr","./tr","toybox"})|name|{toolArgs(name);denyExec(toolFrame(),-13);}
 trArgs();raw_args[132]='s';denyExec(toolFrame(),-13); // -s instead of -d
 trArgs();raw_args[134]=' ';denyExec(toolFrame(),-13); // wrong character set
 trArgs();raw_args[8]=3;denyExec(toolFrame(),-13);
 trArgs();raw_args[2]=1;raw_args[4]=20;raw_args[56]=16;
 @memcpy(raw_args[144..148],"X=1\x00");denyExec(toolFrame(),-13);
 trArgs();raw_file[384]^=1;denyExec(toolFrame(),-13);raw_file[384]^=1;
 var f=toolFrame();f.r9-=1;denyExec(f,-14);
 f=toolFrame();f.rdx=0x910000;denyExec(f,-14);
 setup();
 for(1..4)|generation|{
  copied();trArgs();check(states[2].generation==generation,"TR_GENERATION");
  _=fileExecOperation(&toolFrame());check(response==0 and states[2].image_commit.pending,"TR_REPLACEMENT");
  _=execOperation(&.{.rax=0x23009,.rdi=0xa001,.rsi=2,.rdx=7});check(response==0,"TR_PUBLICATION");
  states[2].terminal=true;
  for([_]usize{2,3})|i|{channels[i].closeOwner(2);channels[i].closeOwner(10);}
  _=reclaimChild();check(response==0 and reclaimed==generation and !states[2].admitted and !states[2].app_binding.bound(),"TR_RECLAIM");
  for([_]usize{2,3})|i|check(channels[i].createImport(10)>0,"TR_PAIR_REUSE");
 }
 check(!states[0].admitted and states[0].generation==0,"TR_NO_ENGINE");
 std.debug.print("GNU_TR_IMMUTABLE_KERNEL_PASS\n",.{});
}
'''
        OUT.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='tr-', dir=OUT) as folder:
            out = Path(folder)
            (out / 'main.zig').write_text(source)
            (out / 'tr.elf').write_bytes(image)
            (out / 'reference.bin').write_bytes(reference)
            (out / 'envelope.bin').write_bytes(envelope)
            for name, offset in (('bad-header', len(envelope) - len(reference) + 12),
                                 ('bad-identity', len(envelope) - 1)):
                bad = bytearray(envelope);bad[offset] ^= 1
                (out / (name + '.bin')).write_bytes(bad)
            trailing = bytearray(envelope + b'x')
            struct.pack_into('<I', trailing, 16, len(reference) + 1)
            (out / 'bad-trailing.bin').write_bytes(trailing)
            options = {**base.imports.external.OPTIONS, **base.imports.file_exec.OPTIONS,
                       'native_zsh_file_exec': True, 'native_package_hash': True,
                       'native_package_query': True, 'native_package_import': True,
                       'native_package_bytecount': False, 'native_rescue_diskless': True,
                       'native_rescue_tools': True, 'native_rescue_tr': True, 'native_skip_zero': False}
            (out / 'options.zig').write_text(''.join(
                f'pub const {key}={str(value).lower()};\n' for key, value in options.items()))
            with tempfile.NamedTemporaryFile(mode='w', prefix='.rescue-tr-host-', suffix='.zig',
                                             dir=base.kernel_view(out)) as facade:
                facade.write(base.imports.FACADE.replace('native_fs_package_query.zig', 'native_fs_package_import.zig') +
                             'pub const import_roles=@import("arch/x86_64/native_import_roles.zig");'
                             'pub const Session=@import("native_fs_session.zig");')
                facade.flush()
                self.assertIn('GNU_TR_IMMUTABLE_KERNEL_PASS', fixture.run_checked([
                    'zig', 'run', '-OReleaseSafe', '--cache-dir', out / 'cache', '--global-cache-dir', out / 'global',
                    '--dep', 'kernel', '--dep', 'build_options', '-Mroot=' + str(out / 'main.zig'),
                    '-Mkernel=' + facade.name, '-Mbuild_options=' + str(out / 'options.zig')]))
