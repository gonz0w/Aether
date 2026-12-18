# Native desktop memory probe

`python3 -B tests/desktop_vm/build.py /absolute/new-envelope.bin` builds a
freestanding workload for the opt-in desktop VM probe kernel. It uses Clang,
LLD and llvm-objcopy 21 from the local Homebrew installation. The builder
refuses to replace an existing output and never launches QEMU.

The supervisor uses the existing channel factory and packed launch record to
start application slot 1. The engine is a valid tiny ELF that exits if launched.
Its role is framing only in this workload.

The application reads its memory capability from the actual startup auxiliary
vector, accesses absent stack pages at both ends of the extension, and checks
zero fill and write/readback. It reserves 2,048 anonymous pages and accesses
only the first and last. Reservation consumes capacity. First access commits
physical pages without consuming further capacity. The probe checks the free
count before and after access, rejects a request above the remaining capacity,
unmaps, verifies restored capacity and remaps at the same address. A fresh read
must return zero.

The remapped first page contains `0x55`. The following pages remain untouched.
The application parks through the ordinary freeze operation. The supervisor
observes token 1 and privately copies it into slot 2 using fresh channels.
The copied child captures its new memory capability from the fork return
register. The copy contains 21 resident pages and 2,047 reserved anonymous pages
with no backing yet.

Both processes write distinct values at the same two virtual addresses, then
park again. The supervisor observes parent token 2 and child token 1 before
thawing either process. After thaw, each process checks that its own values and
stack data survived the other process's writes. The parent reads the lower
stack guard at `0x0780ffff`. The child applies PROT_NONE to an untouched page
at `0x10002000` and reads it. Both accesses must terminate with page-fault kind
2 and status 142. The supervisor collects both, reclaims both, rejects both
stale handles and requests completion.

Eight-byte native observations identify completed checks. Their first bytes
appear in the kernel serial log. The two processes may interleave within each
phase.

| Slot | Generation | Offset | Byte | Completed check |
| --- | --- | --- | --- | --- |
| 1 | 1 | 0 | 101 | Demand-zero stack reads and write/readback |
| 1 | 1 | 8 | 102 | Sparse 2,048-page reservation and stable touch accounting |
| 1 | 1 | 16 | 103 | Pressure refused without changing free capacity |
| 1 | 1 | 24 | 104 | Unmap capacity restored and remapped page zeroed |
| 1 | 1 | 32 | 105 | Parent wrote its private values |
| 2 | 1 | 0 | 115 | Child wrote its private values |
| 6 | 0 | 0 | 202 | Both processes observed parked after their writes |
| 1 | 1 | 40 | 106 | Parent private values verified after thaw |
| 2 | 1 | 8 | 116 | Child private values verified and untouched page protected |
| 6 | 0 | 8 | 201 | Both expected faults collected and both processes reclaimed |

Before the copy, permitted faults are stack pages `0x07fff000` and `0x07810000`,
first mapping pages `0x10000000` and `0x107ff000`, and remapped `0x10000000`.
After the copy each process faults on its own `0x10001000`. The guard and
PROT_NONE faults must allocate no backing.

The probe-only kernel completion additionally verifies its required accounting
and prints `AETHER DESKTOP VM PASS`. Failure observations range from 221 through
252 and end with an invalid instruction. The dedicated guest harness checks
ordering, permitted interleaving, expected faults and completion. Building or
parsing this envelope alone supplies no guest evidence.
