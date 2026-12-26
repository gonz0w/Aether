# SPDX-License-Identifier: BSD-2-Clause
import re

def code(symbols, disassembly, extra=()):
 names=set(re.findall(r'^TEXT (\S+)\(SB\)',disassembly,re.M))
 allowed={'_aether_start','go:textfipsstart','go:textfipsend','main.main','main.send','main.receive'}
 allowed.update(extra)
 allowed.update('runtime.'+n for n in ('allocate','mallocgc','newobject','makeslice','slicebytetostring','stringtoslicebyte','memmove','memequal','memequal8','memequal64','memequal128','panicBounds','panicdivide','GC','scan','sweep','panicunsafestringlen','panicunsafestringnilptr','panicunsafeslicelen','panicunsafeslicenilptr','read1.abi0','write1.abi0','yield.abi0','exit.abi0','globals.abi0','stackPointer.abi0'))
 if not names<=allowed:raise ValueError('unexpected command code '+str(names-allowed))
 if not {'main.main','main.send','main.receive','runtime.read1.abi0','runtime.write1.abi0'}<=names:raise ValueError('missing command code')
 if re.search(r'SYSCALL|SYSENTER|morestack|MOVL \$0x2801',disassembly):raise ValueError('unexpected native dependency')
 for trap in ('0x1009e','0x24001','0x24002','0x1fffe','0x100e7'):
  if 'MOVL $'+trap+', AX' not in disassembly:raise ValueError('missing '+trap)
 # Verify the actual emitted channel calls, including the reserved ABI17 arguments.
 for name,op in (("read1","0x24001"),("write1","0x24002")):
  body=disassembly.split("TEXT runtime."+name+".abi0(SB)",1)[1].split("TEXT ",1)[0]
  instructions=[s.strip() for s in re.findall(r"0x[0-9a-f]+\s+[0-9a-f]+\s+([^\n]+)",body)]
  trap=instructions.index("INT $0x81")
  expected=["XORQ R10, R10","XORQ R8, R8","XORQ R9, R9","MOVL $"+op+", AX"]
  if instructions[trap-4:trap]!=expected:raise ValueError("invalid channel ABI "+name)
 frames=re.findall(r'\bSUBQ \$(0x[0-9a-f]+), SP',disassembly)
 if sum(int(n,16) for n in frames)+len(names)*16>=8192:raise ValueError('stack bound')
 tls=re.search(r'^\s*([0-9a-f]+)\s+16 D runtime.tlsInit$',symbols,re.M)
 entry=re.search(r'^\s*([0-9a-f]+)\s+\d+ T _aether_start$',symbols,re.M)
 if not tls or not entry:raise ValueError('missing TLS/entry')
 return int(tls[1],16),int(entry[1],16)
