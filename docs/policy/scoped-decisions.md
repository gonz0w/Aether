# Aether scoped engineering decisions

These owner-authorized decision records are extracted from root [PROJECT.md](../../PROJECT.md) without changing their scope, limits or prerequisites. Read the section that governs the selected issue/action, not the entire record at startup. The original issue and discussion own live work, evidence, ownership and continuation; the recorded decision remains applicable only within its original bounds. A consumed, superseded, expired or otherwise unrelated approval grants no new attempt, execution, integration, release or deployment authority. Check the current issue and applicable subsequent owner decisions before acting. Existing policy and gates remain binding. This linked decision record is not an additional selected policy module.

Commands and literal repository paths below remain relative to the original repository root; relative Markdown links were rebased for this location.

## Combined development image

For [#382](https://github.com/gonz0w/Aether/issues/382#issuecomment-7838092029)
Cam approved combining the offline compiler and framed development terminal
for implementation and host fit. Limit foreground terminal input, Ctrl-C
and two-stage pipelines to bytecount and wc. Preserve existing compiler,
Make and program grants, normal clean export and confirmed cold reopen.
Keep all limits and the release block.

Cam approved [one reviewed offline sequence](https://github.com/gonz0w/Aether/issues/382#issuecomment-7838331600)
of at most 19 boots. Use the eleven local package stages and five stopped
readbacks, then a pipeline on the same disposable pool. Use two fresh
pools for terminal input and hangup. Verify each stop and export before
reuse. Stop at the first unexpected outcome. No retries or physical disks.

## Local manual review

For [#25](https://github.com/gonz0w/Aether/issues/25#issuecomment-7837742434)
Cam selected uncoached peer-agent walkthroughs and host section lookup for
the local development checkpoint. Keep technical review separate. Human
reader acceptance and packaged Aether lookup remain required in
[#29](https://github.com/gonz0w/Aether/issues/29) before publication.
This decision changes no release gate.

## Interactive local package removal

For [#379](https://github.com/gonz0w/Aether/issues/379) Cam approved
`pkg remove NAME` and `pkg recover NAME` for checked local ALP1 programs
on the compiler development image. Withdraw one verified record by held
rename to the same package root's private pending name. Block reinstallation
until explicitly finished. Recheck before deleting only that pending record.
No built-in, home file, general deletion or service authority follows.

Use one disposable offline pool for freq and bc after separate source
and fit review. Include a deliberate stop after confirmed withdrawal,
cold recovery and independent readback. Keep current ceilings and stop
on the first unexpected result. No physical media or host mounts.

## Frozen R1 isolated recovery

For [#396](https://github.com/gonz0w/Aether/issues/396#issuecomment-7848341205),
Cam approved [isolated recovery](../../sys-init/docs/DEVELOPMENT-IMAGE.md#recover-from-an-isolated-checkpoint)
and one independently reviewed sequence of at most five offline boots.
Keep the checked seed unchanged. Lose only the four label configurations
on one new copy and interrupt Make before publication on another.
Install from the same verified export on a third copy, then cold verify
and read both saved files. Stop on the first unexpected result. No retries,
in-place repair, newer data rollback, physical disks, network, host mounts
or publication. Keep the 330-second workload and 360-second total limits.

After the fourth launch reached the serial deadline, Cam approved
[one revised installation and cold verification](https://github.com/gonz0w/Aether/issues/396#issuecomment-7848730486).
Isolate the failed copy. Use one new copy of the unchanged seed and
450 seconds for work, 480 total, only for the frozen scripted Make
installation. Require clean export before the cold check at 330/360.
This replaces the unused fifth launch. No further attempts.

## Frozen R1 blank storage check

For [#392](https://github.com/gonz0w/Aether/issues/392#issuecomment-7842151840),
Cam approved one independently reviewed [blank storage check](../../sys-init/docs/DEVELOPMENT-IMAGE.md#check-refusal-on-blank-storage)
on the frozen combined image. Use one new disposable offline QEMU disk.
Require Zsh to stay blocked, all seven cleanup phases, unchanged disk
bytes and no reusable export. Keep 330 seconds for work and 360 seconds
overall. Stop on the first unexpected result. No retries, physical disks,
host mounts, network or publication.

## Frozen R1 public runner

For [#390](https://github.com/gonz0w/Aether/issues/390#issuecomment-7841957770),
Cam approved the [two reviewed offline runner boots](../../sys-init/docs/R1-CANDIDATE.md#check-the-public-runner-on-the-frozen-image).
Use one fresh disposable QEMU pool for `runner-seed` and `runner-cold`.
Check the stopped writer export and bind its digest before reuse. Keep
the 330-second workload and 360-second total limits per boot. Stop at the
first unexpected result. No retries, physical disks, host mounts, network
or publication.

## Frozen R1 workflow qualification

For [#388](https://github.com/gonz0w/Aether/issues/388#issuecomment-7840554442),
Cam approved one independently reviewed offline sequence on the
[frozen image](../../sys-init/docs/R1-CANDIDATE.md#check-package-recovery-on-the-frozen-image).
Use at most 19 QEMU boots. Run eleven package stages, five stopped
readbacks and the final pipeline on one fresh disposable pool. Use
separate fresh pools for terminal input and hangup. Require confirmed
export before reuse. Keep the 330-second workload and 360-second total
limits per boot. Stop on the first unexpected result. No retries,
physical disks, host mounts or publication.

## Internal R1 candidate reproduction

For [#386](https://github.com/gonz0w/Aether/issues/386#issuecomment-7840100270),
Cam approved the [frozen combined system](../../sys-init/docs/R1-CANDIDATE.md)
for offline reproduction by two operators on the same host. Bind the
separate notices and corresponding-source inventory to the ISO. Preserve
all release blocks, advisory follow-up, specialist and publication decisions.
This approval grants no new guest execution or redistribution.

## Combined candidate inputs

For [#384](https://github.com/gonz0w/Aether/issues/384#issuecomment-7839030620)
Cam selected the two recorded Debian signing keys and exact SHA-512
signed source descriptors. Use musl 1.2.6 with the iconv, qsort and
regcomp corrections from 1.2.6-2 and the Toybox 0.8.15+dfsg original
archive from 0.8.15+dfsg-5 for wc on the combined candidate only.
Keep historical development inputs and limits. This source decision
does not authorize publication or lift the final release gate.

## R1 source eligibility

For [#28](https://github.com/gonz0w/Aether/issues/28), Cam approved keeping
musl 1.2.6, Zsh 5.9.2, ncurses 6.6 and Toybox 0.8.14 for development only.
Block release use of this set. The [offline review](../../sys-init/docs/R1-SOURCE-REVIEW.md)
checks existing materials without installing keys or changing versions.
A new maintainer decision and a review of the exact replacement inputs
are required before release use.

## Public home program runner

Cam approved [#374](https://github.com/gonz0w/Aether/issues/374) for #13
and #20. Provide `aether-run [--] NAME [ARG ...]` as a compiler development
image Zsh builtin. Use the public parser and the existing checked `/bin/run`
snapshot of one flat home program. Inherit streams and return the child's
status. Exclude PATH lookup, package selection, named file grants, new
rights, higher limits and changes to installed images.

## In-place truncation of writable home files

Cam approved [#370](https://github.com/gonz0w/Aether/issues/370) to let the
development filesystem owner shrink a nonempty writable home file to zero
on an existing redirection. Require the held file identity, its original
home provenance and no live aliases. Preserve the name and generation.
Exclude package files, arbitrary resizing, new commands, new budgets and
installed images. Preserve unknown outcomes without replay.

## Foreground pipelines on the development console

For [#368](https://github.com/gonz0w/Aether/issues/368) Cam approved extending
the group below to two direct children on the opt-in development console.
Zsh may run a two-stage foreground pipeline or capture command output with
the same four tools, inherited pipe ends and existing file redirections.
Pair committed tools only through matching opposite ends of a live pipe.
Deliver Ctrl-C to the current foreground group and reclaim each generation
before reporting its wait result. Keep all existing limits and other images
unchanged. No background jobs or additional executable rights.

## Foreground commands on the development console

Cam approved [#366](https://github.com/gonz0w/Aether/issues/366#issuecomment-7816582239)
for the opt-in base development console. The Rust owner may select one direct,
generation-bound foreground tool at a time. Only bytecount, wc, grep and cut
may read inherited terminal input. Retain mode control in Zsh. Allow kernel
SIGINT delivery only through the admitted supervisor to the exact eligible
child generation. Start these commands with default, unblocked SIGINT and
honor their critical sections. Return the real signal status after cleanup.

The framed launcher quotes literal FF bytes and may deliver a distinct hangup
on operator EOF or SIGHUP. Retire the session, restore the terminal and require
confirmed export before any media reuse. This grants no arbitrary signals,
background job control, installed profile change or expanded limits.

## Shared daemon retry budget

For [#358](https://github.com/gonz0w/Aether/issues/358#issuecomment-7814668890)
Cam approved a shared retry limit for automatic and explicit replacements
of eligible daemons. Deny exhaustion before stopping a live instance.
Charge only a fresh launch after confirmed cleanup. The [runtime model
contract](../../sys-init/docs/specs/RUNTIME-V0.md#launch-readiness-and-restart)
keeps manual-only services unchanged. This grants no new native authority
or automatic Zsh restart.

## Native bytecount removal and recovery

For [#356](https://github.com/gonz0w/Aether/issues/356#issuecomment-7810180147)
Cam approved a dedicated offline role for the pinned scripted bytecount
0.1 v2 installation. Bind one private root and operation across exports.
Publish a verified intent, withdraw the stage and record, confirm deletion
of the two exact regular files and their empty directories, and retain the
receipt. No general deletion, interactive grants or service action.

Use a fresh disposable offline QEMU pool after separate review and measured
fit. Include controlled interruption at every move and cleanup, same-disk
recovery, rejected stale or damaged state and independent readback. Keep
existing limits and stop on the first unexpected result. No physical
disks, host mounts or network.

## Native zlib decoder sources (2026-12-16)

For [#353](https://github.com/gonz0w/Aether/issues/353) Cam approved an
opt-in compiler image with only pinned read-only zlib sources and the
decoder recipe under `/src`. Keep existing file grants, 64 KiB files,
process limits, other images and offline execution rules. The approved
ceilings for this selection are 1088 KiB of reference data and 424 Owner
pages if needed. The implementation uses at most 1020 KiB, preserving
one unmapped page before the cache and the existing 392 Owner pages.

## Configurable GNU Make in a development guest (2026-12-16)

Cam selected [one opt-in ISO for four independent builds](https://github.com/gonz0w/Aether/issues/341#issuecomment-7780172409).
Use a fresh disposable pool per selection. Only AENFS019 accepts the
688-sector read-only disk on slot 6, during import only. Keep the existing
four kernel transfer pages, 320 Owner pages, 64 MiB pool, filesystem limits
and version-only execution. Preserve the installer, compiler and fixed
disk profiles. Require linked fits and separate review before the
[bounded trial](https://github.com/gonz0w/Aether/issues/341#issuecomment-7780595734).
This grants no release, network, arbitrary patches or replacement.

## Multiple runner inputs and exclusive creation (2026-12-16)

For [#348](https://github.com/gonz0w/Aether/issues/348) Cam approved
`--read=a,b` and `--create=x,y,z` on `/bin/run` and `pkg run` for the
compiler image. Each committed launch may read up to two explicitly named
regular home files and exclusively create up to three named outputs once
each. Keep the existing home path depth, inherited streams, plain arguments,
single-file syntax and resource ceilings. No replacement, append, deletion,
directory access or implicit grants. This enables the native Toybox comm port.

## Native puff port and explicit input (2026-12-16)

For [#345](https://github.com/gonz0w/Aether/issues/345#issuecomment-7782799993)
Cam approved one named read-only regular file beneath `/home` per explicit
`/bin/run --read FILE` or `pkg run --read FILE` launch on the compiler image.
Preserve the existing directory depth, default stream-only access, immutable
runner snapshot and resource limits. Add `fopen`, `fclose`, `setjmp` and
`longjmp` to the compiler and runner subset. Output stays on inherited streams.

An opt-in offline compiler image may also expose the three original puff
sources from the pinned zlib 1.3.2 archive read-only for explicit copying
to home. Verify the exact bytes, preserve notices and keep host mounts
and prebuilt puff binaries out of the image.

## Native project directories and session limits (2026-12-16)

For [#340](https://github.com/gonz0w/Aether/issues/340#issuecomment-7778743072)
Cam approved one persistent directory level beneath `/home` on the compiler
image. Zsh can create and list these directories and work with their files.
Keep Make's content access to the home Makefile. Allow explicit project
metadata, compiler inputs and one checked output, and named snapshots through
the same sealed runner. No package root changes or new program file rights.

Only this image may use 64 KiB per build file, program and private writable
data, 40 observed objects, 192 mutations, 16384 filesystem requests and 96
generations per eight reusable child slots. Keep one foreground command at
a time. Allow 900 seconds for manual sessions plus bounded cleanup. Automated
boots retain the 330/360-second limits. Allow a 160 KiB runner, 480 KiB
compiler row, 960 KiB reference, 168 KiB of Owner code and 392 Owner pages.

## Local package builds and installation (2026-12-16)

For [#318](https://github.com/gonz0w/Aether/issues/318) Cam approved
`pkg install NAME`, `pkg list`, `pkg verify NAME` and `pkg run NAME` on
the compiler image. Copy a checked, single-program home build into separate
persistent package storage. Refuse replacement and built-in name collisions.
Use the existing sealed runner with inherited streams. Keep activation,
PATH search and additional program file rights out of scope.

Only this image may use 32 KiB per home build file and executable, 32 KiB
of private non-executable writable data, a 112 KiB runner, 416 KiB compiler
row, 896 KiB reference, 148 KiB Owner code and up to 24 additional Owner
pages (360 total). Keep other profiles, process and offline boot limits.

## Native libraries and build outputs (2026-12-16)

For [#315](https://github.com/gonz0w/Aether/issues/315) Cam approved
the compiler reading explicitly named home `.a` archives and writing a
single explicit `-o` output per invocation, including from Make.
Restrict names to flat home `.o`, `.a` and extensionless program names.
Protect Makefile, sources and unrelated files. Only replace recognizable
prior artifacts of the same kind after a successful compile or link.
Keep existing file and process limits, other tools and offline boot rules.

## Native objects and writable data (2026-12-16)

For [#311](https://github.com/gonz0w/Aether/issues/311) Cam approved
the compiler development profile reading explicitly named home `.o`
files read-only. This profile permits 16 KiB per home file and executable,
16 KiB of private non-executable writable data per run, an 832 KiB
reference and up to 16 additional Owner pages. Keep the existing process
limits, other profiles, isolated offline boots and review rules.

## Native C builds (2026-12-16)

For [#308](https://github.com/gonz0w/Aether/issues/308) Cam approved
read-only compiler access to explicitly named C source and header files
directly in `/home`. Zsh may select a named home program for the checked
runner and pass arguments and inherited streams independently. Keep the
immutable snapshot, fixed resource limits and restrictions on other tools.

## Native build time and compiler bootstrap (2026-12-15)

For [#303](https://github.com/gonz0w/Aether/issues/303) Cam approved
read-only UTC from the existing filesystem service for the embedded
development shell and Make, advancing QEMU UTC across boots, and Make
observing metadata of ordinary home files. Content access remains limited
to the Makefile and inherited streams. No RTC handle or clock adjustment
is granted to an application.

For the subsequent freestanding C bootstrap Cam selected pinned TinyCC
with inherited source and output streams, Make and an explicit run command
for a checked immutable snapshot of a home output. Clang remains the
longer-term goal. Measure fit before changing any limits. This does not
authorize general PATH execution or new device rights.

## Native Make recipes (2026-12-15)

For [#301](https://github.com/gonz0w/Aether/issues/301) Cam approved
installed GNU Make reading `/home/Makefile` and running one foreground
recipe command at a time from the already approved tools, using inherited
input and output. Keep resource limits, offline QEMU review and denials for
other programs. This selection applies to the embedded development Make
image. No general shell, recursive build, new device or service authority
follows.

## Installed settings failure fixtures (2026-12-14)

For [#291](https://github.com/gonz0w/Aether/issues/291) Cam approved a
sealed test writer limited to hiding `first-boot.bin` or changing one
byte on separate fresh disposable QEMU disks. Use the normal installation,
cold verification and EFI checks, one reviewed offline installed boot per
case and detached live recovery. No retries. The production path retains
its original checks and grants. This decision authorizes no repair or
reuse of a failed disk.

## Isolated firewall restart (2026-12-13)

For [#220](https://github.com/gonz0w/Aether/issues/220#issuecomment-7681289945)
the maintainer approved the [two-generation profile](../../docs/NATIVE-FIREWALL.md#restart-in-one-boot).
Keep five workers, eight channels, 128 pages per worker and 32 KiB DMA.
Require fresh seeds, grants, revisions and the second TCP port. Reuse
requires five reclaims, device reset, bus mastering and queues disabled,
and cleared DMA. Retain uncertain backing. One reviewed private socket
pair boot has a 30-second deadline, no host IP network, external traffic
or data disk. Diagnose, correct and review any failure before another
attempt. After the [first timeout](https://github.com/gonz0w/Aether/issues/220#issuecomment-7681452419)
the maintainer approved one corrected boot with compiled stack inspection,
fresh review and the same isolation and deadline. Focused checks, confirmed
cleanup and stop, separate review and required CI gate merge and #192
closure. #141 stays open.

## Live firewall demonstration (2026-12-13)

For [#219](https://github.com/gonz0w/Aether/issues/219#issuecomment-7681132219)
the maintainer approved one reviewed [isolated boot](../../docs/NATIVE-FIREWALL.md)
under the existing five-worker grants and limits. Use a private socket
pair and a 30-second deadline. No host IP network, external traffic or
data disk. Diagnose, correct and review after any failure. Focused
checks, verified guest cleanup and stop, separate review and required
CI gate merge. #141 stays open.

## Isolated firewall control (2026-12-13)

For [#218](https://github.com/gonz0w/Aether/issues/218#issuecomment-7680542412)
the maintainer approved the [measured layout](https://github.com/gonz0w/Aether/issues/218#issuecomment-7680531396)
with five workers and eight channels. Separate application, administrator
and observer grants in the [default-off profile](../../docs/NATIVE-FIREWALL.md).
Keep each worker within 128 pages and DMA within 32 KiB. Verify admission
and focused host checks, separate review and required CI before merge.
No guest execution follows from this decision.

## Combined network demonstration (2026-12-13)

For [#205](https://github.com/gonz0w/Aether/issues/205#issuecomment-7678948074)
the maintainer approved one opt-in client with the fixed UDP and outbound
TCP grants of #203 and #204. Exchange UDP while TCP is established. Exit
the protocol service with RX posted and verify cleanup. Retain the three
workers, four channels, 128-byte frame ceiling and 32 KiB DMA reservation.
Run one reviewed private-peer boot with no host network or data disk.
Separately verify NIC-free Zsh, package execution and persistence on first
boot and one cold boot of the same cleanly exported disposable disk.
Diagnose, correct and review after any failure. Focused checks, separate
review and required CI gate merge. #141 stays open.

## Scoped TCP decision (2026-12-13)

For [#204](https://github.com/gonz0w/Aether/issues/204#issuecomment-7678630953)
the maintainer approved an opt-in TCP image with the same three isolated
workers, four channels and 32 KiB DMA reservation as #203. Grant outbound
connect to one peer listener, deny guest listen and allow two sequential
local ports. Limit stream buffers to 64 bytes each and frames to 128 bytes.
Use one reviewed QEMU boot with a separate TCP stack on the private socket
pair. No host networking, external traffic or data disk. Diagnose, correct
and review before another attempt. Focused timeout and reset checks, offline
and UDP builds, separate review and required CI gate merge. #141 stays open.

## Scoped UDP decision (2026-12-13)

For [#203](https://github.com/gonz0w/Aether/issues/203#issuecomment-7678360390)
the maintainer approved an opt-in image with the existing three worker
slots and four channels. Isolate the driver, protocol service and UDP
client. Grant one local bind and one private peer. Allow one queued
datagram each way with 0–18 payload bytes. Retain the 32 KiB DMA limit.
Use one reviewed QEMU boot with the inherited socket pair, focused failure
checks, offline and loopback builds, separate review and required CI.
No host networking, data disk or external traffic. Diagnose, correct and
review before any further attempt. #141 remains open.

## Isolated IPv4 decision (2026-12-13)

For [#202](https://github.com/gonz0w/Aether/issues/202#issuecomment-7678136310)
the maintainer approved a default-off image with the #201 driver, a separate
Rust service with copied frames and read-only ticks, one expiring neighbor
and only ARP and ICMP echo between two fixed endpoints. Keep existing worker,
queue and DMA limits. Run one reviewed isolated QEMU session over an inherited
socket pair and one reviewed NIC-free boot. No host network, external traffic
or data disk. Diagnose, correct and obtain fresh review after failure.
Focused checks, separate review and required CI gate merge. #141 remains open.

## VirtIO network decision (2026-12-13)

For [#201](https://github.com/gonz0w/Aether/issues/201#issuecomment-7677785534)
the maintainer approved one default-off QEMU VirtIO network device, an isolated
Rust driver and a Zig transport with 32 KiB of dedicated DMA backing. Mask
interrupts and poll one RX/TX pair. Confirm reset and bus-master shutdown
before clearing memory. Retain uncertain backing permanently.
Use an inherited local socket pair only, without a host network, bridge or disk.
Use focused checks, separate review, one boot per reviewed build and required
CI. Diagnose, correct and review before any new attempt. #141 remains open.

## Native loopback decision (2026-12-13)

For [#200](https://github.com/gonz0w/Aether/issues/200#issuecomment-7677542928)
the maintainer approved a default-off BSP profile with a Rust service and
separate connect-only client, one service-owned TCP listener, two fixed socket
slots, read-only service ticks and a fresh seed per boot. Preserve existing
resource limits and ordinary offline startup. Use focused controls, separate
review, one disconnected QEMU boot per reviewed build and required CI. Diagnose,
correct and review again before a new attempt. #141 remains open.

## Development image decision (2026-12-13)

For [#189](https://github.com/gonz0w/Aether/issues/189) the maintainer approved
one persistent serial Zsh, distinct writable home and package grants, an
immutable local bundle and measured sizing within the existing 64 MiB pool.
Bound each operation and reuse resources only after confirmed cleanup.
Acceptance for this development merge requires focused failure checks, a
reviewed real QEMU session and same-disk reboot, separate review and required
CI. The broader assembled-system qualification remains open in #141.

## Issue17/18 hash-file leaf — owner decision,2026-11-23

Cam directly approved “Approve scoped hash-leaf design and gates” for the
[reviewed proposal](https://github.com/gonz0w/Aether/issues/17#issuecomment-7103273272),
recorded in the [owning issue](https://github.com/gonz0w/Aether/issues/17#issuecomment-7103418003).
Select one closed seed/cold profile for unchanged verify-metadata.sh hash-file
through noninteractive Zsh. Authorize immutable Owner-only RO/NX inputs, bounded
shell descendants and shell-only pipe creation, exact-generation Owner-mediated
execution and truthful read-only path/CWD/null bindings. Real fixed-mode/ACL
creation, at most67 seed mutations and cold0 apply. Final matched artifacts
determine the exact ordered ledger. Permit96KiB executable intake, at most59
RO input pages and256 attempted namespace RPCs; measured fixed Runtime state
may exceed4KiB only within unchanged128 Owner backing pages. Preserve124KiB
RX,4KiB workspace,12KiB mapped stack, existing application/engine/pipe/channel/
generation/time bounds and old profiles. Freeze exact guards/layout/identities
and fund operation/shutdown costs before effects. Fresh affected fits, focused
controls and separate review precede one guarded seed/cold cohort; it may establish
remaining composed-workload fit. Focused delivery after success, result review
and protected CI is approved while141 remains open. Routine implementation/wire
details within this contract remain delegated. No full import, general mutation,
new service, broad utility campaign or R1 acceptance; stop/replan on required
bound failure, new consequential authority/design or hard blocker.

## Issue17/18 additional diagnostic exception —2026-11-23

Cam approved “Approve diagnostic seed; cold on full success,” recorded in
[issue17](https://github.com/gonz0w/Aether/issues/17#issuecomment-7108789035)
for the [reviewed exception](https://github.com/gonz0w/Aether/issues/17#issuecomment-7108406933)
and proposal6fb1218872034f17c7713250b6eda9e5d71a7a8ab75876ca4f74f48c80dc8b29.
This grants one fresh session03 diagnostic seed despite the unresolved earlier
failure. Preserve58 mutations,6000 startup ticks and all existing limits.
Conditional cold and original delivery require full strict seed success,
confirmed export, known stop and exact media binding. Any failure stops;
no retry, timer increase or additional attempt follows from this exception.

## Issue17/18 seed-only phase timing amendment —2026-11-23

Cam approved “Approve scoped seed timing and gates,” binding the
[reviewed amendment](https://github.com/gonz0w/Aether/issues/17#issuecomment-7108971004),
recorded in [issue17](https://github.com/gonz0w/Aether/issues/17#issuecomment-7109133532).
Only hash-seed may finish engine readiness, engine-local `/pkg` creation and both
validated greetings under6000 ticks, then use absolute24000 for the remaining57
ordered mutations. Check a fresh observation against the outgoing phase before
changing it. After seed success, finish/export uses a fresh checked tick plus6000,
capped at30000. Never extend an expired phase or reset clocks/counters/history.
Cold phases, global30000, host60/330/360-second and9-second-stop bounds, existing
memory/authority/transport/request limits and exact58 total effects remain.
Focused phase/refusal checks, fresh affected fits, separate review and matching
images precede one fresh seed/cold cohort. Cold requires full strict seed pass,
export, known stop and exact stopped media. Stop any failure; no automatic retry
or further increase. Original focused delivery after successful evidence, result
review and required protected CI remains approved while141 stays open.

## Issue17/18 dirname diagnostic — owner decision, 2026-11-23

Cam approved one fresh seed and conditional cold boot to diagnose the
persisted dirname tool's exit status. The Rust Owner may retain bounded
write results and up to 16 sanitized stderr bytes from the first committed
dirname process. Report them only on failure within the existing 96-byte
diagnostic and prepaid cleanup budget. The cold boot requires a successful
export, confirmed stop and exact seed disk identity. All resource limits and
the original success and delivery gates apply. Stop at the first failure.
[Proposal](https://github.com/gonz0w/Aether/issues/17#issuecomment-7115812562)
and [approval](https://github.com/gonz0w/Aether/issues/17#issuecomment-7115865883).

## Issue17 package-record and view commands

Cam approved extending Aether's existing filesystem loader for the pinned mawk
and the arguments used by the package scripts. The Rust Owner retains custody
of the persisted executable, the schema and view scripts and their read-only
data. The selected workload is the bytecount record check and package view.
Use the existing eager ELF loader with a bounded private snapshot, a measured
Owner allocation and a checked argument record for these commands. Derive
the exact allocation, argument, seed, request and cleanup ledgers before
building a guest image. Check real output, error streams, status, cold
readback and cleanup. Existing profiles retain their contracts. Actual full
package import and recovery remain in issue18.
[Design and measurements](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257082276).
[Owner decision](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257089702).

## Issue17 state query lifetime and private scratch

Cam selected the existing package state script's list and files commands as
a combined consumer. The Rust filesystem Owner may reuse fully verified
persisted executable bytes within one session while writes to that object
are excluded. Release the retained image at session cleanup. Keep installed
records and the world file read-only. The package session may create the
temporary database and intermediate files in one disposable private scratch
directory, with bounded arguments for the original commands. Measure the
target tools, argument vector, storage requests, process lifetime and cleanup
before selecting images. Durable package installation remains in issue18.
[Design and workload](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257727069).
[Owner decision](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257743967).

## Package state query shell execution

For the two full registered-bytecount queries, Cam approved child Zsh re-entry
for the pinned root-check and metadata-verification scripts, the already
reserved fifth application slot, and four pipes with up to fifteen generations
per object. The approved qualification stages the fixture in two stopped
offline writer boots and runs one direct cold Zsh session per query. The
192-page Owner ceiling, per-boot request and timing limits, separate review,
and scoped delivery gates are recorded with the decision.
[Runtime design](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257951388).
[Owner decision](https://github.com/gonz0w/Aether/issues/17#issuecomment-7258023483).

## Native bytecount import and reboot

Cam approved the two checked find-to-Zsh callbacks and the Rust filesystem
Owner's confined publication of bytecount. Bind callback execution to the
pinned applet and exact invocation, the enumerated entries of its held stage
subtree, the live caller generation and the named output bindings. The Owner
may apply the recorded ordinary modes and publish the stage and package record
by separate same-filesystem moves inside the dedicated package root. Refuse
occupied destinations. Preserve and report an unregistered stage after a
crash between the moves. The batch covers import, list, files, verification,
installed bytecount execution and the repeat checks after same-disk reboot.
Establish target workload fit before any guest execution. Resource changes
require the owner's measured decision.
[Approved design](https://github.com/gonz0w/Aether/issues/18#issuecomment-7259352808).
[Owner decision](https://github.com/gonz0w/Aether/issues/18#issuecomment-7259480581).

Cam approved nine application slots with 48 generations each, seven pipes
with 64 generations each, and 18 process channels with 96 generations each.
The engine retains its two channels. Apply the limits to one direct command
per fresh Owner lifetime. The import launch record holds 20 arguments and
12 environment entries, with 1,024 bytes shared by their strings. The
execution path field holds 64 bytes. Use the existing 64 MiB pool and prove
the matched storage, cleanup, timing and workload fits before execution.
[Measured limits](https://github.com/gonz0w/Aether/issues/18#issuecomment-7259623615).
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7259709925).

Cam approved a ceiling of 512 attempted namespace calls only for the phase 4
importer. Other roles retain 256. Count attempts before transport effects and
preserve the existing shutdown reserve, mutation, timing and authority limits.
This authorizes focused implementation and fit. Measure the complete selected
workload before choosing a guest run.
[Measured request floor](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260142494).
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260161481).

Cam approved 132 KiB of Owner RX and 208 Owner pages for the closed #18
profile inside the existing 64 MiB pool. The other profiles, runtime, stack,
process, namespace, mutation, timing and authority contracts retain their
limits. Establish the complete linked and workload fits before guest selection.
[Measured memory proposal](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260544701).
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260732791).

Cam approved a 16 KiB guarded Owner stack only for the closed import
profile within the existing 208 pages. Preserve the approved stack top and
all other limits. Require fresh linked fit and focused mapping controls.
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260859289).

Cam approved reviewed offline sizing followed by one bounded diagnostic
cohort for the remaining #18 workload evidence. The diagnostic uses the
pinned scripts and disposable offline media, with strict first-failure stop,
export, host cleanup and same-disk lineage. This covers the evidence method.
Any numeric resource change and selection of exact image and guest inputs
still require a concrete reviewed disposition.
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7260937662).

Cam approved 8,192 attempted namespace requests for #18 import, 512 for
list/files and 2,048 for verify, including the reopened commands. Seed and
run retain 256. Host stdout capture is capped at 512 KiB for import and
128 KiB for verify, with the existing limits for other stages. Preserve the
shutdown reserve and timing, mutation and authority limits. The approved
same-disk cohort allows one boot per stage and stops on its first unexpected
result. Review exact artifacts and media before execution. Focused checkpoint
delivery follows complete success, separate review and required CI while
full-root coverage stays open in issue141.
[Owner approval](https://github.com/gonz0w/Aether/issues/18#issuecomment-7261028340).
