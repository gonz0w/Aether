# Can OpenZFS protect a package stage?

**Keep native package holds disabled.** The two development Make profiles
share storage with home writers. Current checks protect individual operations.
None ties an enforceable pool commitment to a package through restart.

This [#480 assessment](https://github.com/gonz0w/Aether/issues/480) applies
the [reservation proposal](PACKAGE-SPACE.md) to Aether c493c41. It changes
no runtime, limits or storage layout. The counts below come from source.
No guest or pool was opened.

## Where capacity can escape

The [development profile](../userland/experiments/filesystem-service/home_engine_build.py)
selects mixed and bulk operations. The
[launcher](../userland/experiments/filesystem-service/launch-home-owner.rs)
opens `testpool_zstd/x86_64` for this profile. The
[two grants](../userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md)
scope different directories under that dataset. A home append between two
stage writes can spend the same capacity. Even one serialized service can
interleave requests. Neither a directory lock nor a free-space sample fixes this.

The [policy](../userland/experiments/filesystem-service/development-engine-policy.rs)
checks remaining attempts at create. The
[namespace bridge](../userland/experiments/filesystem-service/namespace-bridge.rs)
routes creation to the [mutation provider](../user/storage/openzfs-volume/zpl-mutate.c)
and held publication to [import rename](../user/storage/openzfs-volume/zpl-import.inc).
The [write bridge](../userland/experiments/filesystem-service/bridge.rs)
calls the [write provider](../user/storage/openzfs-volume/zpl-write.c).
Create, each write and rename assign separate transactions. A write can
dirty data before an attribute error. Rename adds the destination before
removing the source. Assigned transactions commit even on later errors.
Keep uncertainty charged through service retirement and a fresh inspection.

## What the pinned allocator provides

The [engine build](../scripts/r1_openzfs_engine.py) selects OpenZFS
`71a9f9578616a90c3c14bb59629fb4d31bfd68d1`. The archive matched the
[recorded research pin](OPENZFS-FEASIBILITY.md), SHA-256
`bd042e3e172d3194c5c5230bf427a54acaf8718f9981789ddd81ad18e8ab46a8`.
The [compile list](../scripts/r1-openzfs-compile.json) includes the units
below. Source inclusion alone cannot establish an exported service operation.

- [Transaction assignment and commit](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dmu_tx.c#L1019-L1047)
  estimate pending changes. Assignment can wait for another transaction
  group. [Commit clears temporary reservations](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dmu_tx.c#L1453-L1462).
  Holding one transaction open across client requests would obstruct sync
  and supply no recoverable package identity.
- [Directory accounting](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dsl_dir.c#L1199-L1249)
  considers ancestors and quotas. A [reservation](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dsl_dir.c#L1795-L1871)
  accounts for usage including descendants. A quota limits consumption
  without promising headroom. Transaction estimates can overshoot a limit.
- [Refreservation](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dsl_dataset.c#L4538-L4624)
  checks the increase in the greater of unique usage and the property
  during sync. With 1 MiB unique and no previous reservation, setting
  352192 bytes adds zero protected headroom. Raising the property above
  usage still lets another writer in the dataset consume that headroom.
- [Pool adjustment](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/dsl_pool.c#L917-L946)
  and [reserved internal space](https://github.com/openzfs/zfs/blob/71a9f9578616a90c3c14bb59629fb4d31bfd68d1/module/zfs/spa_misc.c#L1968-L2000)
  depend on pool state and operation class. Never budget from raw device
  size or count internal reserves as available for recovery.

The [capacity probe](../user/storage/openzfs-volume/pool-data.c) requested
128 MiB on a separate 64 MiB test pool. The recorded denial preserved
the zero property and baseline data. That exercises a refusal on a test
object set. It establishes neither successful package admission nor write
behavior on a fragmented pool.

## Cost of one successful stage

Count from [begin_install through publish](../pkg-mgr/development.rs).
Exclude bootstrap, failed attempts and other writers. For length N, round
N / 4096 up to W writes. Batch at most five writes. Add create and rename.
Each successful mutation includes a sync wait and a provider context
retirement and reopen. These counts do not predict distinct disk flushes.

| Logical work | Fixed | Configurable |
| --- | ---: | ---: |
| Staged bytes N | 333141 | 352192 |
| Writes W in batches | 82 in 17 | 86 in 18 |
| Mutation attempts and successful sync waits | 84 | 88 |
| Attempts left after six prior attempts out of 96 | 6 | 2 |
| Internal write verification calls | 20822 | 22012 |
| Candidate and destination read calls, 2W | 164 | 172 |
| Total payload bytes read across those three passes, 3N | 999423 | 1056576 |
| One additional published recovery pass, bytes in calls | 333141 in 82 | 352192 in 86 |

The [mixed bridge](../userland/experiments/filesystem-service/mixed-bridge.rs)
checks each successful bulk write in pieces of up to 16 bytes. Every full
chunk is divisible by 16, giving rounded-up N / 16 internal reads. They
are provider calls, separate from client requests. The
[client workspace](../userland/experiments/filesystem-service/development-store.rs)
and C staging buffer each hold 4096 bytes. The bridge checks with a
16-byte array. These are existing buffers with different lifetimes.
A streaming recovery pass could reuse the workspace. Peak stack, cache,
allocator, transport and supervisor costs still need measurement.

The [preflight](../pkg-mgr/development_space.rs) still needs 90 remaining
attempts. If reserve and settle each consumed one extra attempt, the larger
case with six prior attempts would use all 96. Charging reserve before the
existing preflight would already leave just 89 and fail. No extra attempts
are approved. Recovery needs separately protected capacity even if the
ordinary ledger is exhausted.

## Cost of a durable decision

For sizing only, model one fixed slot with two 32-byte digests and sixteen
8-byte fields. Count principal, pool incarnation, dataset, root and birth,
policy generation, operation sequence, name-pair selector, length, peak,
remaining, candidate and birth, disposition, consumed bytes and progress.
That is 192 logical bytes per image. Comparing prior and successor in memory
takes 384 bytes with this representation. Two alternating persistent images
would also carry 384 bytes of payload. Neither figure includes integrity
framing, independent history, client intent, diagnostics or storage overhead.
The field widths and copy count are illustrative. They establish no ABI,
atomicity or minimum allocation unit.

A successful provider needs durable admission before create and a terminal
decision before reuse. Object binding and changes in remaining space must
survive with the covered allocation. If one complete image were written
alongside each mutation plus admission and settlement, that would be 86
or 90 images, 16512 or 17280 logical bytes written over time. Co-commit
would avoid a separate transaction per mutation. Separate writes would
introduce crash gaps. Neither approach has been demonstrated here.

After fencing and draining, budget a slot query, both name lookups and
independent history comparison before any new mutation. Reading both
illustrative images costs 384 logical bytes. A sole published match adds
the full recovery pass above plus identity and publication checks. A lost
settlement reply needs the exact receipt and local successor flush, never a
second credit. Partial writes remain allocated. For stale history, conflicting
names, missing drain or insufficient recovery space, preserve evidence and
block admission. Close a never-delivered request against late arrival before
reporting no effect. The [restart decisions](PACKAGE-SPACE.md#restart-decisions)
apply even after a clean provider reopen.

## Offline reservation tests

The [host model](../tests/package_reservation.rs) for
[#486](https://github.com/gonz0w/Aether/issues/486) serializes package and
home writes through one gate. Run from the repository root with Rust 1.98.0.

```sh
scratch=$(mktemp -d) || exit 1
rustc +1.98.0 --edition=2021 --crate-type=rlib -Dwarnings pkg-mgr/development_space.rs \
    -o "$scratch/libdevelopment_space.rlib" &&
rustc +1.98.0 --edition=2024 --test -Dwarnings tests/package_reservation.rs \
    --extern development_space="$scratch/libdevelopment_space.rlib" -o "$scratch/cases" &&
"$scratch/cases" --test-threads=1
```

Expect 17 passing tests. Five cover the reservation model, seven cover
[offline measurements](OPENZFS-MAKE-TRIAL.md#offline-measurements),
two check the [whole-boot report](OPENZFS-MAKE-TRIAL.md#whole-boot-report)
and three cover the [host queue](OPENZFS-MAKE-TRIAL.md#offline-host-queue-tests).
The recovery loop examines 85 fixed and 89
configurable states from admission through rename. At each boundary it
drops the writer, checks that uncertain settlement blocks work, confirms
the exact charge, then loses the reply and reconciles the receipt again.
A home allocation can consume spare bytes and mutation attempts. It must
leave outstanding promises and the protected floor untouched.

The model uses the existing preflight with the synthetic 3000-byte overhead
from the [capacity example](PACKAGE-SPACE.md#capacity-and-interference).
Create and rename each consume one byte, writes consume their length and
control records are assumed separately funded. One home request can stand
for an aggregate allocation. The fixture fixes the principal, dataset,
object binding and selection for each size. A restart copies modeled
persistent fields into a new gate. Fresh capacity observations, fencing,
drain and independent confirmation are test inputs. No process crash,
physical durability, writer enumeration or native enforcement is tested.

## Before native enforcement

Require the enforcing provider to exclude or
charge every competing allocator, including aliases, and protect metadata,
copy-on-write overlap, pending frees and recovery work. A service-only gate
is insufficient if any path bypasses it. Avoid a property update per package
and its separate failure window.

If complete coverage cannot be shown, evaluate a dedicated package dataset
with a provisioned reservation and exclusive writer. Keep both names in
that dataset for rename. This would require provisioning and grant changes,
and the provider would still need bounded usage, a durable slot and recovery.
Neither option justifies an upstream allocator patch now.

For both sizes, start at exact fit and one byte short. Interleave a competing
allocation after admission. Interrupt before and after create, a dirty write,
rename and settlement. Drop replies and present a stale sequence. Require
that outstanding promises plus actual usage and the floor never exceed
capacity, that no operation gets a second grant or credit, and that unknown
outcomes block fresh work. Stop at the first violated invariant.

Before native use, separately authorize a disposable measurement of peak
allocated bytes through sync, record placement and write amplification,
memory high-water marks, drain latency and recovery I/O under pressure.
Reject any unbounded path or missing evidence. A measured peak alone cannot
prove a worst-case bound. No guest, layout change or resource increase is
authorized by this assessment.

The [disposable Make trial design](OPENZFS-MAKE-TRIAL.md) separates the
first clean measurement from later pressure and interruption tests.
