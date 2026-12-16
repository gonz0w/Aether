# Development package capacity

Proposal for [#263](https://github.com/gonz0w/Aether/issues/263). The host model
does arithmetic on a build selection and decoded lengths. It never reads a
package, grants access or changes an image. Run from the repository root with
`python3 -B pkg-mgr/tests/development_capacity_test.py`.

## Selection and compatibility

Keep the [current development image](../../sys-init/docs/DEVELOPMENT-IMAGE.md)
and AENFS014 unchanged. The three producers retain their 48, 100 and 196 KiB
frame ceilings and 344 KiB aggregate. Keep the [offline base](OFFLINE-BASE.md)
and its installer independent. Neither consumer should recognize a new format
by guessing from a length, tag or extra bytes.

For a separate, default-off development profile, generate the producer,
client, filesystem, Owner and launch views from **one reviewed build selection**.
Select 1–8 ordered packages and at most 16 commands in total. Each package
binds its unique eight-byte tag, name, version, private candidate, notice,
command set and exact target, ABI, provenance, lengths, modes and SHA-256
digests. Seal that selection independently of writable storage. Reject unknown,
duplicate, omitted, reordered or conflicting entries before any effects. An
untrusted manifest, path or equal file length cannot select an executable.

Use lowercase ASCII names starting with a letter, followed by letters, digits
or hyphens, at most 32 bytes including any candidate suffix. Use
`candidate` for bytecount and `<name>-candidate` for every other package.
Reject collisions in the object namespace and duplicate command names.
Bound dot-separated decimal versions to 32 bytes. Generate
the exact shell command and argument allowlist separately. A new selection can
use existing budgets without adding another memory constant. It still needs
source, license, build, command and native review.

Version the outer session explicitly before implementation. Account separately
for its header (192 bytes today), other session data and the packed reference.
Reuse the [bundle](../development_bundle.py) row shape, a 64-byte little-endian
header with tag, six positive u32 lengths and zero reserved bytes, then ELF,
notice, descriptor, record, target and modes. Require exact consumption, checked
sums before slicing or narrowing, byte-for-byte notice and metadata validation,
and independent ELF and digest checks. One ELF may serve multiple bound commands.
The model receives already decoded tuples. It checks shape, tag, notice length
and budgets only. It cannot validate padding, contents, provenance or mappings
in a linked image.

## Proposed limits for owner decision

| Resource | Proposed ceiling | Accounting |
| --- | ---: | --- |
| One ELF | 320 KiB | At least 64 bytes, separately loader-checked |
| One frame | 352 KiB | Includes header and all six members |
| Read-only reference | 768 KiB | Sum frames, round once to 4 KiB pages |
| Reusable execution window | 320 KiB | Round the largest ELF once, serialize launches |
| Owner backing | 320 pages | Up from 208 in this profile only |
| Package listing | 128 bytes | Sum of all `name version\n` lines |
| Mutation attempts | 96 per boot | Up from 80, shared with other mutations |

These maxima apply only to the new profile. Keep the query-tool caches and
file snapshots disabled as in development phase 8. Require fresh evidence
for request counts, shutdown reserve and deadlines even when the model fits.

The current 176 KiB execution budget cannot just grow in place. From 0x9c0000
only 63 pages fit before the guard below 0xa00000. Map the reference RO/NX in
[0xa00000, 0xac0000) and the single staging window RW/NX in
[0xb00000, 0xb50000), with at least one unmapped guard page on each side.
Leave the old staging address unmapped. Deny peer mappings of either window.
Keep both within the existing page directory.
Restrict the kernel copy to this profile, exact Owner, selected address,
length and identity. The existing query copy bound of 272 KiB is insufficient.
Use a bounded 320 KiB slice of existing application image scratch for this
path alone. Preserve other copy limits, deny boot-cache fallback, clear staging
and scratch on entry and all exits, and check the copied bytes before launch.

At maximum, 33 code + 4 stack + 8 runtime + 1 workspace + 192 reference +
80 staging = **318 mapped pages**. Reserve two pages of slack. Budgeting
8192 + 9 × 640 + 320 = 14272 pages leaves 2112 of the existing 16384 pages
(64 MiB). This does not increase the pool. Recheck backing records, page
tables, guards, copy paths and role-specific limits in
`kernel/arch/x86_64/{backing_pool,native_import_roles,native_c}.zig`.
Rebuild and measure Owner code (132 KiB), entry stack (16376 bytes usable),
aligned runtime (32768 bytes) and workspace (4096 bytes). Retain the separate
application loader and role gates, including segment spans, zero fill and
stack. File pages alone cannot predict launch backing.

## Storage, progress and recovery

Store each payload once without its frame header. Count every command's ELF
in logical file accounting, including both grep and cut. Budget filesystem
overhead, stale private candidates, journal and free space independently at
runtime. In the [filesystem service](../../userland/experiments/filesystem-service/development-store.rs)
derive package and candidate node indices, the first home index and exact
[engine rename pairs](../../userland/experiments/filesystem-service/development-engine-policy.rs)
from the selection. Keep
home capacity, lease count and rights bounded. Preserve root and home leases,
relabel the held lease on non-replacing publish, and allow cleanup only of a
known private candidate. Reject exhaustion, stale state, an existing destination
or a second import. Preflight the entire listing before appending any line.

For the proposed common [install path](../development.rs), let W be the payload
rounded up in 4096-byte chunks. Preflight W + 2 remaining attempts for
create, writes and rename against the live ledger. Never reset the ledger or refund failed calls.
Charge any cleanup separately. Preserve the request bound and at most five
writes per progress read. Require ceil(W / 5) strictly less than the byte
length of `installed <name> <version>\n`. Return at most one progress byte per
batch. Before completing the success line, compare the complete candidate,
publish without replacement, and compare the complete installed object
(2W read chunks in total). On interruption do not report success. Retire an
uncertain engine without retry and reconcile from verified storage on reopen.
Always compare against the pinned reference for list, verify and execution.

Close every acquired file handle and import descriptor on success, error and
interruption. If closure or publication is uncertain, retain the outstanding
obligation, block reuse and reconcile before further work. Collect the child,
confirm closure and reclaim its resources before reusing the execution slot.
Require clean export, Owner cleanup and a confirmed stop before reopening
the disk with the same pinned reference and selection.

A full frame needs at most 88 writes and 90 attempts. Six attempts remain
for other work if the ledger starts empty. Refuse before creation when it
cannot fit. This is a per-import test, with no promise to import a whole
selection in one boot. Retain existing paths in the default profile.

## Reproduction and next gate

The synthetic four-row test adds a 300 KiB executable, 36 KiB notice and
4 KiB of metadata. It needs 692604 reference bytes, 692348 stored payload
bytes and 866428 logical bytes, 75 staging pages, 291 Owner pages and 53
listing bytes. Attempts are 14, 27, 51 and 87. The fourth row requires 17
progress batches and 170 readback chunks. It fits after nine attempts and
fails after ten. The test tag and lengths are illustrative only.

After owner approval, coordinate [session framing](../../kernel/native_fs_session.zig),
[import](../../kernel/native_fs_package_import.zig) and copy checks,
Owner mapping and linked-size checks with the filesystem, package engine,
shell, supervisor and receipt readers. Require identical selection and
profile identifiers across producers and consumers. First prove unchanged
default behavior and refusal of mixed versions. Then use a disposable image
with independently approved inputs. Check the existing commands, stop
cleanly and boot with enough remaining ledger for `pkg import make`. Check
`pkg list`, `pkg verify make`, stored bytes, notice, command identity, version output
and clean exit for **only** `/pkg/make --version`. Start with a controlled
environment excluding MAKEFLAGS, MAKEFILES and path overrides. Grant no
general build, process, directory or shell authority. Stop and cold reopen
the same disk, verify again and repeat the launch. Exercise tamper, short
writes, interruption and insufficient capacity with no false success receipt.
Require native evidence before claiming installation or execution. Building
recipes, distribution and installer changes remain separate decisions.

## Read-only Make disk proposal

For [#272](https://github.com/gonz0w/Aether/issues/272), build one opt-in
development ISO with the original three bundles and an independent Make
selection. Omit the Make payload. Attach a separate read-only disk before
power-on for the import boot. At the prompt, `pkg import make` is the only
operation that can publish it. Reboot the same ISO without that disk and
require `pkg verify make` and `/pkg/make --version` to work from the pool.
This design requires a one-time system change. It covers exactly the selected
Make build. A different build needs a new trusted selection. No hot-plug,
network, user-selected digest, installer integration or general package trust.

### One package and one authority

Use the [offline intake](BINARY-PACKAGE.md#image-independent-gnu-make-intake)
and the existing six-member Make row. Build the disk separately from the ISO.
The [host packer](../development_disk.py) must reproduce the registered record, descriptor and
target pins before emitting a fresh private regular file. Preserve deferred
source authentication, license and distribution restrictions.

| Bytes from offset zero | Content |
| --- | --- |
| 0–63 | `AEDEVMA1`, six little-endian u32 lengths, 32 zero bytes |
| 64–296079 | 296016-byte static Aether executable |
| 296080–331230 | 35151-byte upstream COPYING |
| 331231–331639 | 409-byte descriptor |
| 331640–332878 | 1239-byte package record |
| 332879–333137 | 259-byte target record |
| 333138–333204 | 67-byte mode table |
| 333205–333311 | 107 zero bytes to the end of sector 650 |

Freeze these SHA-256 digests independently in the reviewed profile. A hash
on the disk cannot select the package. The disk is exactly 651 sectors of
512 bytes. Require every length, member and padding byte. Reject a second
frame, surplus sector or partial completion. The installed object omits the
64-byte header and sector padding. Pin the executable separately so the
kernel can recheck the exact copy it will load after the disk is gone.

```text
disk       5866d45b24ed2f49f25a1991eb0bfcb32679ee6acf5cd95a23edddf716585ed5
installed  362ebea6749309d02bbb6f9a5e4df967bb2a0c1411cfbdf2f7754e168670a45e
executable 83845b9083275bd7759da60cb49263dddbb0935eca86875a462f508e6074d82f
```

### Device and process boundaries

1. **Launcher.** Select a distinct versioned profile in every producer
   and consumer. Preserve AENFS014 for the original
   development image and AENFS015 for installed sessions. Keep AENFS016
   for the separate disk and AENFS017 for embedded Make.
   Keep networking disabled. Bind a private writable pool and optional
   read-only package file to explicit separate PCI slots. Check stopped
   backing identities, hashes and sizes before and after use. Deny aliases,
   links, writable package backing, changed media and extra devices.
2. **Kernel.** The current [block driver](../../kernel/arch/x86_64/block.zig)
   rejects duplicate devices and owns one queue. Keep that behavior outside
   this profile. Validate both roles before writes. Require the read-only
   feature, exact geometry and disjoint I/O ranges. With media present,
   read sectors 0 through 650 once using a dedicated bounded queue, check
   complete transfers and store an immutable, non-executable Owner snapshot.
   Quiesce the device and retain its DMA backing. An uncertain stop, short
   read or invalid medium ends the trial before pool mutation. Never reuse
   the system queue for package DMA or grant a guest process raw block access.
3. **Owner and pkg-mgr.** Keep the three original rows independently sealed.
   Validate the external snapshot with the existing SHA-256 implementation
   before storage effects. Represent absence explicitly. Without media,
   import must fail before candidate creation, while an installed Make can
   still be opened. Split the current [payload](../development.rs) assumption
   that every installed object has a full reference resident. For list,
   verify and launch, stream the entire 333141-byte installed object through
   the existing 4096-byte workspace and check the independent installed pin.
   Use a held object, exact lengths and complete reads. Discard the staged
   executable on any mismatch or close failure. Never execute the media copy.
4. **Launch.** Keep the original three executable comparisons. For Make
   require the exact Owner, command, argument and environment admission,
   frozen staging address and length. In the kernel check the copied
   executable against the independent pin using an established SHA-256
   implementation before ELF parsing and commit. Preserve the shared
   execution window, clearing, child collection and reclaim checks. No new
   shell, child, directory, device or network grants.

### Budget and trial gates

The isolated disk snapshot needs 82 pages including padding. The original
three rows take at most 86 pages. Together they fit the 192-page reference
ceiling. Keep the existing 320 KiB execution window, 320-page Owner backing,
64 MiB pool and current timeouts. For [#274](https://github.com/gonz0w/Aether/issues/274)
the second device uses four 4 KiB kernel pages total for its queue, transfers
and control state. Require approval and fresh linked,
mapping, stack, CPU, I/O and shutdown fits before execution. No expansion is
implied by the reference arithmetic.

Preserve the [engine](../../userland/experiments/filesystem-service/development-engine-policy.rs)
preflight of 90 remaining mutation attempts out of 96. Six prior attempts
fit, seven must refuse. The real object needs 82 writes over 17 batches,
one create and one non-replacing rename. Verify the entire candidate before
rename and reread the published object before success. Refuse occupied
names, stale handles, concurrent operations and exhausted budgets. Retain
interrupted candidates and uncertain outcomes. No automatic retry or repair.

A host-only layout check on the registered bytes accepted one exact disk
and rejected 22 changes to framing, members, padding and total length.
No driver or native session participated. Before any guest trial require
owner approval, separate review and focused controls for both disk roles,
all old profiles, mixed versions, absent media, short reads, digest drift,
interruption and changed execution bytes. Then use stopped disposable media
and one ISO digest for the baseline, import and cold checks. Retain proof
of absent Make before import, duplicate refusal, unchanged package media,
clean export, matching pool identity and bytes across handoff, preserved
home and earlier packages, successful cold verification and restricted
version output with no source disk. The [AENFS016 procedure](../../sys-init/docs/DEVELOPMENT-IMAGE.md#read-only-make-disk)
separates host validation from the gated guest trial.

## Four Make selections

[Issue 341](https://github.com/gonz0w/Aether/issues/341) adds a separate
AENFS019 development profile for the [four registered selections](ORIGINS-CHOICES.md#prepare-four-read-only-make-disks).
AENFS016 retains its original size, pins and executable. The new ISO
contains the three original package rows and accepts any one of four
external disks. The boot reference contains no Make payload.

Each disk has 688 sectors of 512 bytes. Its 64-byte header contains
`AEDEVMC1`, seven little-endian 32-bit lengths and 28 zero bytes.
The following members occur in order. Zero-fill the rest of the disk.

| Member | With manual | Lean |
| --- | ---: | ---: |
| Make executable | 302960 | 302960 |
| COPYING | 35151 | 35151 |
| make.1 | 11853 | 0 |
| Native descriptor | 409 | 409 |
| v2 registration | 1427 | 1320 |
| Native target | 259 | 259 |
| Modes | 90 | 59 |
| Padding | 43 | 12034 |

The separate 256-byte build input has four ordered pairs of raw
SHA-256 digests, vanilla, lean, docs and corrected. Each pair covers
the complete disk and then all 352192 bytes after its header, including
padding. Reject duplicate or zero digests. Pin the four disk hashes in
the kernel and the full table in the Owner. The kernel also requires
the exact 302960-byte executable and the closed version invocation.
Equal executable hashes do not establish equal selections.

Reuse the four device pages. Map 86 pages read-only and non-executable
at 0xa58000 inside the 320-page Owner allocation. Retain the 80-page
execution cache at 0xb00000. The object fits the existing 352 KiB file
limit. Budget 86 writes in 18 batches plus creation and non-replacing
rename. Keep the engine preflight of 90 available mutations out of 96.
Verify the mounted selection against both candidate and published bytes.
On cold boot, require a full read and close before reporting the matching
variant. The launcher compares that identity with the previous clean
export. Without the external disk, import must fail. No automatic repair
or upgrade follows an interrupted publication.
