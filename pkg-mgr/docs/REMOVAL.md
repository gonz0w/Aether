# Package removal contract

The maintainer [approved this design](https://github.com/gonz0w/Aether/issues/15#issuecomment-7681750543)
for the private-root package-state experiment. Removal requires
verified, unchanged files and a retained recovery receipt. Local changes
and reverse dependencies block removal. The dedicated [scripted role](#scripted-native-role)
implements this contract for one pinned offline installation. Native
qualification is tracked in [#356](https://github.com/gonz0w/Aether/issues/356).

The [package state](PACKAGE-STATE.md) layout differs from the development
image’s single-file installation. This contract confers no removal authority
over that image. [Import recovery](IMPORT-RECOVERY.md) and retained
[replacement](REPLACEMENT-POLICY.md) remain separate operations.

## Scope and identity

A request identifies one package name and version in an explicit existing
private root. The root must satisfy the caller-owned, mode 0700 marker contract
in [BUILD-FIXTURE](BUILD-FIXTURE.md). The implementation must hold a stable
identity for the root and its relevant directories throughout the operation.
The current path and marker checks alone do not provide that identity or protect
against hostile path races. If the selected backend cannot supply the required
identity and no-follow operations, it must refuse the operation.

The caller supplies the digest of the exact installed v2 record. Validate its
identity, schema, embedded evidence, canonical manifest fingerprint and all
file paths, sizes, hashes and ordinary modes before preparing removal. Each
path must name the recorded regular file beneath that package's stage. Reject
legacy untracked modes, missing or added entries, unexpected directories,
substituted paths, symlinks, hard links, special files and failed reads. Only
ancestor directories of recorded files are expected. Package ownership and
record integrity must remain unambiguous across the entire state.

Use one writer for the root. Reject an existing removal, replacement or other
pending transaction, ambiguous authority, unsupported storage, and any change
to the validated inputs. The user manages `world`. Refuse a package still named
there. Refuse any installed reverse dependent, including a member of a cycle.
Do not cascade to dependencies or modify `world`. Verify that no unrelated file,
record or service state is changed. An orphan report alone is not permission to
remove anything, and package removal does not activate or stop services.

## Preflight and intent

A preflight validates the root, selected record and stage, all records needed
to establish ownership and reverse dependencies, and `world`. The operation
uses a fresh intent for each request. The intent binds the root identity, name,
version, exact saved v2 record and digest, canonical file and derived directory
order, `world`, and the identities and digests of the other package records.
It also binds a fresh operation identity so an earlier receipt cannot authorize
removal of a later installation with identical bytes. Inputs and identities must
be checked again before each state transition. An unavailable identity or a
stale plan stops before mutation.

Publish the complete immutable intent under `.removal` by one exclusive,
same-filesystem rename. The caller holds its digest for finish and recovery.
All package readers, writers and recovery operations must recognize the pending
transaction and refuse ordinary access until it is resolved. All ordinary commands on the scripted image pass through the native
startup guard. Generic shell helpers alone cannot enforce this contract. A partial or uncertain intent publication is preserved for inspection
and must not be treated as an authorized transaction.

## Commit and recovery

After revalidation, move the exact package stage into `.removal/payload` with a
non-replacing rename. Move the exact package record into `.removal/record` with
a non-replacing rename. The record move is the logical removal commit. Keep
the intent and saved record throughout. The package is unavailable while the
pending guard exists. Report completion only after cleanup, receipt publication
and a successful readback of the final state.

The following observations govern explicit recovery with the original intent
digest. Every row also requires unchanged root identity, intent, `world`, other
records and all objects that should remain. A mismatch, inaccessible evidence,
conflicting location, unknown operation result or failed verification stops and
preserves the observed state. Do not infer success from an absent object alone.

| Observation | Disposition |
| --- | --- |
| Intent published, original stage and record present | Revalidate both and resume the stage move. |
| Exact payload in `.removal`, original record present | Revalidate and resume the record move. |
| Exact saved record in `.removal`, payload present | Commit occurred. Revalidate before cleanup. |
| Cleanup interrupted | Continue only when retained progress evidence and the exact surviving ordered suffix establish which operations completed. A changed or unknown entry stops recovery. |
| Cleanup complete, receipt still pending | Verify the expected final state and publish the receipt. |
| Completed receipt present | The same request may report completion only after verifying the receipt, root binding and expected post-state. A changed installation or reused identity is a different operation and is not removed. |
| Conflicting copies, unknown entry, missing required evidence or wrong digest | Stop without success. Preserve evidence for explicit resolution. |

After commit, unlink only the unchanged recorded regular files in canonical
record order. Remove only the known, now-empty ancestor directories in
deepest-first order, sorting ties by bytewise path, with the payload root last.
Never recursively delete a prefix or follow a link. Bind each confirmed effect
to the intent digest and its position in the cleanup order. A missing or
conflicting confirmation must stop recovery. Distinguish an interrupted file or directory
operation from missing or substituted data. If the backend cannot establish the
outcome, preserve the transaction and report an unknown result. Failure to
write the response does not undo commit. The caller uses the held intent digest
to inspect the pending transaction or completed receipt.

After cleanup and final checks, publish one completed receipt at
`removals/PIN` by a non-replacing rename of the pending transaction, where
`PIN` is the intent digest. The receipt retains the intent, exact saved record,
operation identity and necessary completion evidence. It does not retain the
removed payload. A conflicting receipt is an error. No implicit overwrite,
pruning, rollback, service action or repair is authorized.

## Read-only host preflight

From `pkg-mgr/`, use the [development helper](../mk/removal-preflight.py)
on a quiescent private fixture of the scripted bytecount 0.1 layout.
Supply a physical absolute root and the lowercase SHA-256 of the exact
installed v2 record from a trusted prior observation. The bundle descriptor
digest is a different value.

```sh
python3 -I -B mk/removal-preflight.py "$ROOT" "$RECORD_SHA256"
python3 -I -B tests/removal-preflight.py
```

The helper checks the marker, pin, empty dependency list, executable and
license paths, file modes and exact ancestor directories. It uses the existing
`list`, `rdeps` and `verify` checks for world membership, reverse dependencies,
ownership, evidence and installed contents. Damage to another registered
package can therefore block the check. Engine scratch stays outside the
selected root. Only a missing entry on direct lookup counts as an absent
guard. Pending removal or replacement, interrupted preparation and failed
reads block the observation. The helper compares metadata for the inspected
inputs and checks the pin and guards again before reporting.

Success prints one tab-separated row with `preflight`, `bytecount`, `0.1`,
the record digest and `read-only`. Refusal exits 1 with an empty standard
output and a `blocked` reason on standard error. Wrong argument count exits
64. No result authorizes a move, deletion or later reuse. This assumes one
writer and trusted host tools. It cannot exclude hostile races or establish
durability. The helper adds no guest command or filesystem grant.

## Validation and continuation

From `pkg-mgr/`, run `sh tests/package-state.sh`. It invokes
[the removal model](../tests/removal-model.py) on a disposable copy of the
populated fixture. Real state helpers validate inputs. The test models moves,
cleanup and recovery in memory. It covers an unchanged leaf, a requested
package, reverse dependents and cycles, file and mode drift, substituted
paths, stale plans, interrupted transitions, wrong pins, receipt replay and
unrelated sentinels. The model does not establish filesystem durability, hostile
race protection or native Aether behavior.

The [native storage assessment](https://github.com/gonz0w/Aether/blob/main/userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md#package-removal-support)
compares the two layouts. The scripted bytecount client now checks for a
pending removal by listing its held package root and confirming the same
object and generation. A failed listing blocks the command. This check
covers one session. Neither profile can open the removal marker or publish
a receipt. Only the dedicated private role below may do so.

## Scripted native role

[#356](https://github.com/gonz0w/Aether/issues/356) selects a dedicated offline
role. Only this role can change the removal namespace. Its link inputs fix
the root at `/pkg`, the package at bytecount 0.1 and the exact record,
executable and license. No shell, path parameter, interactive program or
service client gets these rights. The ordinary scripted startup check
also blocks `.prepare` while the intent is being built. This installation
must have completed both bytecount runs, with unchanged input and output.
The exact empty world and singleton installed set exclude any selected
package or reverse dependency.

[Policy](../removal.rs) traverses from the retained dataset root using
no-follow lookups, exact metadata, complete child counts and byte comparisons.
The [adapter](../../userland/experiments/filesystem-service/removal-bridge.rs)
holds the exclusive view. A 106-byte request carries the eight bytes
`AERM0001`, the 32-byte record digest, a fresh 32-byte operation ID, the
32-byte intent digest and two checkpoint bytes. Only the initial 0 to 1
request uses a zero intent digest. The immutable intent contains the first
72 request bytes, 22 object and generation pairs in policy table order,
pool and dataset GUIDs, dataset root object and generation, and the exact
1,221-byte record. Integers are little endian. The lowercase SHA-256 hex
of the complete intent names the receipt. Progress contains that digest
in binary followed by nine one-byte confirmations, initially zero.

| Checkpoint | Required durable observation |
| --- | --- |
| 1 | The prepared directory was published as `.removal`. Stage and record remain installed. |
| 2 | The package stage moved to `.removal/payload`. |
| 3 | The record moved to `.removal/record`. This commits removal. |
| 4 through 12 | Exactly the confirmed prefix is gone. The order is executable, license, license package directory, licenses, bin, share, local, usr and payload. |
| 13 | The transaction moved to `removals/PIN`. Its intent, saved record and complete progress remain. |

[Cleanup](../../user/storage/openzfs-volume/zpl-removal.inc) checks the
progress prefix and changes a single confirmation in the same OpenZFS
transaction as the exact file or empty-directory removal. Each transition
revalidates the full expected tree. A 13 to 13 receipt check performs no
namespace mutations. Only its complete successful close may skip the
ordered-write check. A partial preparation, mismatched input or unknown
effect stops the operation. Preserve that disk for inspection. Never retry
from the requested endpoint alone. The qualification runner accepts only
a matching sequence of confirmed stops and whole-disk hashes.

See [build and trial instructions](../../sys-init/docs/PACKAGE-IMPORT-FIT.md#sealed-removal)
for the focused checks. The transaction tests use a controlled store.
Native evidence, independent readback and outstanding coverage are recorded
in the owning issue. Controlled exports do not establish power-loss behavior.

## Simplicity

A direct unlink after `verify` would avoid a retained transaction, but it cannot
identify partial removal or prevent a stale verification from authorizing later
changes. The existing record, dependency views and single pending-transaction
approach supply the needed evidence without a database, solver or background
service. This contract removes no existing mechanism. It adds one bounded
intent and receipt because recovery and audit require their own state.
