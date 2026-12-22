# Native desktop memory probe

`python3 -B tests/desktop_vm/build.py /absolute/new-envelope.bin` builds a
freestanding workload for the opt-in desktop VM probe kernel. It uses Clang,
LLD and llvm-objcopy 21 from the local Homebrew installation. The builder
refuses to replace an existing output and never launches QEMU.

The supervisor uses the channel factory and packed launch record to start
application slot 1. The engine is a valid tiny ELF that exits if launched.
Its role is framing only in this workload.

The application reads its memory capability from the startup auxiliary vector,
accesses absent stack pages at both ends of the extension, and checks zero fill
and write/readback. It reserves 2,048 anonymous pages and touches only the first
and last. It verifies capacity accounting, refusal above available capacity,
unmap and zeroed reuse. When the initial free capacity exceeds 43,520 pages,
it also reserves 161 MiB, checks its last page at `0x1a0ff000`, verifies unchanged
capacity on touch and unmaps it before the ordinary 8 MiB workload.

The remapped first page contains `0x55` and the following pages remain untouched.
The parent parks. The supervisor observes token 1 and requests a dynamic fork
with destination zero and fresh channels. The kernel chooses slot 2, generation
1. The fork initially shares 21 resident pages and preserves 2,047 deferred
anonymous pages. Both processes verify inherited data and write distinct values
at the first two anonymous addresses. They park again.

The supervisor waits for parent token 2 and child token 1, then dynamically
forks the parent into slot 3, generation 1. This child verifies the current
parent values before writing its own. The parent writes new values and parks
with token 3. Once both children and the parent are parked, the supervisor
emits 202 and thaws only the first child. That child verifies its values, applies
PROT_NONE to an untouched page at `0x10002000` and reads it. The supervisor checks
page-fault kind 2 and status 142, reclaims it and rejects the old handle.

A third dynamic fork recycles slot 2 at generation 2. The supervisor checks the
new handle and rejects the first generation handle again. The parent and new
child verify inherited data, write distinct values and park. The supervisor
observes parent token 4 and new child token 1, emits 203 and thaws all three
survivors. Each verifies its private data after all competing writes. The parent
reads the stack guard at `0x0780ffff`. Both surviving children protect and read
their untouched `0x10002000` page. All four terminals must report kind 2 and
status 142. The supervisor reclaims each process and rejects its stale handle.

The application uses fork return PIDs 10, 11 and 17 for the parent and captures
each child's new memory capability from the fork return register. Child slot 6
is never selected because it belongs to the supervisor. Four channel pairs
cover the initial admission and three forks.

Eight-byte native observations identify completed checks. Their first bytes
appear in the serial log. Parent offsets advance by eight bytes, with an extra
eight-byte observation when the large reservation runs. Child offsets restart
at zero for each generation.

| Process | Bytes in order | Completed checks |
| --- | --- | --- |
| Parent slot 1, generation 1 | 101, optional 108, 102, 103, 104 | Stack, optional 161 MiB, sparse mapping, pressure, zeroed reuse |
| Parent slot 1, generation 1 | 105, 107, 109, 110 | Writes after each fork, final isolation check |
| First child slot 2, generation 1 | 115, 116 | Private writes, isolation check before PROT_NONE fault |
| Second child slot 3, generation 1 | 125, 126 | Inherited and private data, final isolation check |
| Recycled child slot 2, generation 2 | 135, 136 | Inherited and private data, final isolation check |
| Supervisor slot 6, generation 0 | 202, 203, 201 | First barrier, recycling barrier, all four reclaimed |

The first barrier follows 105, 115, 107 and 125. Observation 116 and the first
child's reclamation precede the third fork. The second barrier follows 109 and
135. Final observations 110, 126 and 136 follow the second barrier and may
interleave. Observation 201 follows all terminal collection and reclamation.

Initial allowed faults cover stack pages `0x07fff000` and `0x07810000`, optional
large mapping page `0x1a0ff000`, the first mapping pages `0x10000000` and
`0x107ff000`, and remapped `0x10000000`. Both processes fault on deferred
`0x10001000` after the first fork. Later forks share both resident anonymous
pages and writes require COW. Startup stack writes may require COW in
`[0x08000000, 0x08010000)`. Guard and PROT_NONE faults allocate no backing.

After observation 201, the supervisor exercises runtime ELF admission. It
rejects an out-of-order append, writes a malformed image, checks seal failure,
revokes it and checks stale-grant refusal. The builder embeds a separate helper
ELF in the supervisor code. The supervisor stages it in two chunks, seals it and
emits 207. The helper remains independent of the three boot caches.

Six concurrent helpers occupy slots 2, 3, 4, 5, 7 and 8. Their expected generations
are 3, 2, 1, 1, 1 and 1. Each checks that an application cannot stage executable
bytes, then parks with token 1. After observing all six parked, the supervisor
emits 208 and replaces the first helper from the sealed grant with argument
`t`. It revokes the grant, checks stale refusal and emits 209 before publishing
the held replacement. The other five helpers are thawed and exit normally.
The supervisor closes its unused channel ends after every launch and fork.

The replacement helper reads its thread and memory capabilities from auxiliary
entries `0xa006` and `0xa000`. It allocates two three-page ranges at `0x10000000`
and `0x10003000`. Each range contains a PROT_NONE guard, one writable stack page
and one writable TLS page. The helper touches the stack and TLS before thread
admission. The resulting anonymous faults occur at `0x10001000`, `0x10002000`,
`0x10004000` and `0x10005000`.

Two concurrent workers query their TIDs and wait on volatile flags shared with
their creator. While they run, changes to either stack or guard must fail, and
process freeze must fail with EBUSY. The creator then releases both workers,
observes statuses 7 and 8, verifies the parent TID and clear-TID records, and
retires them. A third worker reuses the first stack and TLS, obtains a fresh TID,
rejects lookup using the old ID and exits with status 9. Its creator verifies
clear-TID and retirement, unmaps both regions, emits 141 and exits normally.

| Process | Generation | Offset | Byte | Completed check |
| --- | --- | --- | --- | --- |
| Supervisor slot 6 | 0 | 24 | 207 | Malformed/stale controls and two-chunk ELF sealing |
| Supervisor slot 6 | 0 | 32 | 208 | Six runtime helpers observed parked |
| Supervisor slot 6 | 0 | 40 | 209 | Replacement held while its grant is revoked |
| Helper slot 2 | 3 | 0 | 141 | Concurrent threads, pinned mappings, TIDs, retirement and reuse |
| Supervisor slot 6 | 0 | 48 | 210 | All six normal helper exits collected and reclaimed |

The probe-only kernel completion verifies ten total reclamations and its memory
and thread accounting before printing `AETHER DESKTOP VM PASS`. Failure
observations use bytes 220 through 255 and end with an invalid instruction.
The guest harness checks phases, allowed interleaving, expected faults,
generation changes and completion. Building this envelope supplies no guest
evidence. The freestanding supervisor builder retains its 49,152-byte budget,
including the embedded helper. The desktop Owner has a 65,536-byte code budget within
its existing supervisor partition. Each application code body retains the 4,096-byte builder limit.

## Opt-in native SDK workload

Prepare a separate candidate with `--runtime-sdk /absolute/native-current/sdk`.
Review its candidate digest before the existing single-use `--boot` command.
This mode builds the native musl pthread application and filesystem loader. An
immutable read-only USTAR AFSRPC07 miniature server supplies the real AF07
client. The workload checks thread creation and retirement, memory pressure
refusal, and recovery after the peer releases its frames. Desktop memory query
`0x22000` supplies worker capacity in R9. Its oracle requires the live phases
and complete reclamation before accepting the run. This fixture does not test
OpenZFS or establish general POSIX support. Both RAM sizes passed in
[#431](https://github.com/gonz0w/Aether/issues/431). Compare two reviewed
runtime candidates with `--compare SMALL_DIR LARGE_DIR`. The harness rejects
a mixed pair of runtime and freestanding candidates.

## Persistent OpenZFS candidate

The separate `--prepare-pool` path builds a seed supervisor and a cold sys-init
Owner using the pinned OpenZFS engine. The seed writes the selected program to
a guarded disposable 1 GiB pool and checks the bytes. After clean export and
confirmed stop, the cold 512 MiB guest stages `thread` via AF07, checks the
pinned size and SHA-256, and launches it. See the native desktop guide for the
commands and required independent digest review. Both reviewed 512 MiB guests
passed. The cold Owner verified and launched the persisted 35,264-byte program,
then collected the program and service before clean export and halt.

## Installed desktop entry checks

Add `--desktop-prefix /installed/usr/local` to `--prepare-pool` to prepare a
writer and two cold entry checks for the installed manager and module. Review
all three guests and the digest before the single-use `--boot-pool` sequence.
The seed writer uses fixed names and verified retained AF07 inputs. Cold images
contain only executable pins and trapping cache entries. A separately reviewed
matching writer can be selected with `--writer PATH --writer-sha256 DIGEST`.
The harness selects `-Dnative-desktop-installed-probe=true` only for
the installed desktop profiles. Allow up to 180 seconds and 18,000 ticks per guest.
Keep all 4 MiB log bounds. All three guests passed with the rebuilt
desktop runtime. The cold manager exited 0 and the standalone module
exited 1. Each guest exported and halted before the host verified its disk.
See the [native desktop guide](../../docs/NATIVE-DESKTOP.md#installed-desktop-executables)
for commands, evidence and remaining session work.

With the matched process build, add `--joint` to the installed pool
preparation. This selects a fresh seed and one cold guest. It requires
both roles to exit zero in the cold guest and checks the
inherited socket and close-on-exec filtering, listener inode and mode,
normal startup frames, SetEnv effect, barrier dispatch, native reply,
EOF, child wait, node removal, engine export and reclamation. See
[the joint profile](../../docs/NATIVE-DESKTOP.md#manager-and-module-together).
The separate cold entry profile and its expected standalone failure stay
available without this option.
