# Reserving space for a native package stage

Proposed contract for [#477](https://github.com/gonz0w/Aether/issues/477).
It covers one Make candidate and its non-replacing publication on one
allocation domain. It assigns no wire values, rights or resource increases.
The current images cannot request this hold.

## Where the hold belongs

The [package client](../pkg-mgr/development.rs) checks the destination in
`begin_install`, creates `make-candidate`, writes up to 4096 bytes at a time
in `stage_batch`, then verifies the candidate, renames the held file to
`make` and reads it back in `publish`. Insert admission **before create**.
Keep the [engine checks](../userland/experiments/filesystem-service/development-engine-policy.rs)
on every operation. The [space calculation](../pkg-mgr/development_space.rs)
does arithmetic only. Another allocation can invalidate a free-space sample.

The [Rust service](ARCHITECTURE.md#filesystem-engine-and-r1-boundary)
checks the caller, object rights and operation ordering. The native provider
must enforce the hold where allocation occurs. A lock on the package directory
cannot constrain a home writer on the same pool. The
[write backend](../user/storage/openzfs-volume/zpl-write.c) can commit after
dirtying data even when a later update fails. Preserve the exact
[client outcome](../userland/experiments/filesystem-service/README.md#client-mutation-completion-and-failures)
and retire on remote failure as today. A transaction group number, close,
disconnect or successful readback alone cannot settle storage.

## Identity and authority

Require explicit delegation for the package root and each requested action.
The service derives the principal and storage binding from live capabilities.
Reject missing support or rights before effects. An identifier, digest,
path, previous handle or receipt conveys no authority. Query returns only
the caller's scoped record. Recovery requires a newly authorized session
for the same principal and root after fencing the old writer.

Bind one immutable intent to the principal, pool incarnation, dataset and
root object with birth identity, policy generation, next operation sequence,
exact name pair, selection digest, installed digest and length. Include the
provider's accepted physical bound in the grant. On create, bind the new
object and birth identity to the hold before permitting writes. Check that
binding through publication. Reject stale sessions, aliases to another
object, changed parameters, occupied names at admission and wrong parents.
Reopening the same verified pool preserves the operation identity across
boots. A clone, replacement or rollback cannot inherit authority.

While the slot is active, exclude unrelated changes to either name and
the bound object, including through aliases and older clients. Accept
stage mutations only through the current writer under the matching hold.
Require ordered, bounded writes and the existing held, non-replacing
rename after full verification. Preserve the destination readback check.
Refuse this profile if any legacy path could bypass these conditions.

Use one serialized package slot per approved allocation domain. Keep its
latest terminal receipt and monotonic sequence in protected storage until
independent history and pkg-mgr both acknowledge it. Only then may the next
sequence replace it atomically. Never discard the high-water mark. Refuse
gaps, reuse, wrap, unknown history or exhausted record space. A new session
never resets the sequence. Budget fixed-size records, recovery I/O and
failure reporting in advance so a full stage cannot starve settlement.

## Reserve, query and settle

These are semantic requirements for a future provider. The existing
[client](../userland/experiments/filesystem-service/client.rs) has no such
interface.

1. **Reserve.** Persist the exact pending intent in pkg-mgr and obtain
   independent confirmation of that intent before dispatch. Under a common
   allocation fence, recheck rights, identities, names, budgets and capacity.
   Commit the hold and its accounting as one durable transition before
   acknowledging it. No candidate may exist on a new grant. A duplicate
   exact request returns the recorded state without a second charge or a
   new writer. For a valid next intent that fails capacity checks, persist a terminal
   no-effect outcome. An unconfirmed refusal leaves the intent pending.
2. **Query.** Read the authoritative sequence, intent, bound, remaining
   promise, object binding, durable progress and any terminal receipt.
   A read changes nothing. After loss, revoke the old session, prevent late
   submissions, drain issued work and reconcile the provider with independent
   history before relying on the result. If an intent never arrived, the
   provider must use a separate authorized settlement under the fence to
   durably close that sequence against late delivery before certifying no
   effect. An empty lookup cannot do so.
3. **Settle.** Stop new writes for the operation and drain all outstanding
   I/O. Match durable object and namespace evidence to the exact intent.
   Classify the result as unused, retained private candidate or published.
   Require every allocation, including failed writes and retained evidence,
   to be reflected in net free space. Bind the stable disposition and consumed amount to the
   exact prior charge and proposed successor in independent history.
   Revalidate the frozen disposition and current accounting under the
   allocation fence. Only after confirmation may the provider replace the hold
   with its durable receipt and release the unused promise atomically. Persist and
   flush the matching pkg-mgr successor and its containing storage before
   clearing pending intent. Replaying the same settlement returns the
   identical receipt while retained. Reject any conflicting or superseded
   settlement. Never refund spent transfer, retry or mutation counts.

Keep confirmed settlement pending across a crash between these steps.
Reconcile only that successor, with fresh authority and matching evidence.
Block new package admissions until all parties agree. Use the
[consumer recovery rules](../pkg-mgr/docs/ORIGINS-CONSUMER.md#settling-interrupted-reservations)
for uncertain local flushes. A storage receipt alone never authorizes use,
proves package integrity or advances trust. No automatic retry, resume,
deletion, replacement or expiry releases space.

## Capacity and interference

Check each applicable pool and dataset constraint with checked byte arithmetic.
Count aliases once within a constraint. Spare space elsewhere cannot help.
A shared provider must enforce the following inequality across **all** writers
or refuse support.

```text
net free >= protected floor + other unallocated promises + new peak
new peak = staged logical bytes + provider upper bound on extra physical cost
```

Deduct existing allocations once in net free. Include rounding, copy-on-write
overlap, metadata, history, diagnostics and settlement work in the bound
unless already separately protected. Never count expected compression,
future reclamation or a second logical copy for the rename. Unknown costs,
overflow or a missing enforceable floor refuse admission. Serialize each
allocation with converting its covered promise into actual usage. Stop
before exceeding either the logical length or the remaining physical bound.
If consumption is uncertain, protect the unresolved amount and stop further
admission until reconciled. Do not add the original promise back to free space.

For the [two disk profiles](../pkg-mgr/docs/ORIGINS-CONSUMER.md#native-development-disk-limits),
333141 and 352192 bytes take 82 and 86 writes. Both require 90 remaining
mutation attempts out of 96 before creation. Six prior attempts fit and
seven fail even with ample space. Space cannot buy additional mutations.

For example, a synthetic 3000-byte overhead makes the configurable peak
355192 bytes. With a 1000-byte floor and 2000 promised elsewhere, 358192
free bytes fit exactly. One byte less fails. A competing allocation of one
byte must now fail. After 4096 physical bytes are consumed, free falls to
354096 and the promise to 351096. If those bytes are retained on failure
and all other costs were already covered, settlement drops only the 351096
promise. Free stays 354096 and the other 2000 remain promised.

## Restart decisions

| Observation after fencing and drain | Required action |
| --- | --- |
| Reserve reply lost before create | Query the exact sequence. Settle a proven unused hold, or require a durable no-effect receipt for a never-admitted request. |
| Crash after create or a partial write | Keep the charge. Settle as retained only after proving identity, exclusive private placement and actual cost. Leave the candidate in place. |
| Rename reply lost | Check both names and the bound object. A private candidate follows the retained case. A sole published match needs complete byte verification and durable publication evidence. Never replay rename. |
| Neither name after possible creation, both names, wrong bytes at destination or changed birth identity | Preserve evidence and block. Absence after possible effects cannot prove an unused hold. |
| Confirmation recorded but provider still holds space | Complete only the confirmed transition after revalidation. A changed outcome blocks it. |
| Settlement reply lost or local flush uncertain | Query the terminal receipt. Match the independently confirmed successor and finish local persistence once. A second release is forbidden. |
| Stale backup, missing witness, unavailable drain or corrupt record | Keep the obligation unresolved and deny fresh work. Never reset a sequence from the restored disk. |

## Decisions before implementation

The [OpenZFS assessment](OPENZFS-PACKAGE-SPACE.md) traces the current
allocation boundary and estimates staging and recovery costs.

The filesystem owners must establish an enforceable allocator bound across
competing writers, durable record placement, crash ordering and a way to
close an absent request under a fence. pkg-mgr needs independent history
and an exact mapping from the provider receipt to its own pending generation.
The supervisor must prove revocation and drain before recovery. Measure the
record, memory, mutation and I/O budgets and obtain approval for any new
grants or limits before wiring the interface. No provider acceptance,
native fault trial or power-loss guarantee follows from this proposal.
