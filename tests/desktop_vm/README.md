# Native desktop memory probe

`python3 -B tests/desktop_vm/build.py /absolute/new-envelope.bin` builds a
freestanding workload for the opt-in desktop VM probe kernel. It uses Clang,
LLD and llvm-objcopy 21 from the local Homebrew installation. The builder
refuses to replace an existing output and never launches QEMU.

The minimal supervisor uses the existing two-channel factory and packed launch
record to start application slot 1. The engine is a valid tiny ELF that exits
if launched. Its role is framing only in this workload.

The application reads its memory capability from the actual startup auxiliary
vector. It accesses absent stack pages at the upper and lower ends of the
extension, checks zero fill, writes and reads back data. It maps 2,048 pages,
checks each page, requests more than the reported free count and verifies
atomic refusal. It unmaps the allocation, checks the restored count, remaps
and checks zero fill again. It leaves the second allocation live and reads
`0x0780ffff`, the lower stack guard. This is an expected terminal page fault.
The supervisor checks fault kind 2 and status 142, reclaims the process and
checks that its old handle fails lookup. It then requests probe completion.

Eight-byte native observations identify completed checks. Their first bytes
appear in the kernel serial log in this order.

| Slot | Generation | Offset | Byte | Completed check |
| --- | --- | --- | --- | --- |
| 1 | 1 | 0 | 101 | Demand-zero stack reads and write/readback |
| 1 | 1 | 8 | 102 | 2,048 mapped pages checked |
| 1 | 1 | 16 | 103 | Exhaustion refused without changing free count |
| 1 | 1 | 24 | 104 | Unmap count restored and replacement pages zeroed |
| 6 | 0 | 0 | 201 | Expected guard fault collected and process reclaimed |

The probe-only kernel completion must additionally verify its required memory
accounting and print `AETHER DESKTOP VM PASS`. Failure observations range from
221 through 246 and end with an invalid instruction. The dedicated guest
harness checks the full ordering, expected fault and completion. Building or
parsing this envelope alone supplies no guest evidence.
