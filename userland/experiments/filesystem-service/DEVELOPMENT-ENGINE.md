# Interactive development storage

The `development` role of `scripts/r1_openzfs_engine.py` selects the existing
OpenZFS engine and AF09 transport with `fs_development`. Sys-init receives two
separate permanent grants. Token 1 identifies `/pkg`, and token 2 identifies
`/home`. Both have rights 31. The system root remains inside the engine.
Trusted bootstrap creates missing roots on first boot and validates existing
roots on later boots. Each root must be a directory owned by UID and GID 1000
with mode 0700 under the real dataset root.

Home files have safe flat names of 1 to 255 bytes and at most 4096 data bytes.
Names containing `/` or NUL, and `.` and `..`, are refused. The service supports
create, read, write at an existing offset, append, rename and unlink. The extended
rename operation requires the actual held child and both directory handles
and refuses an occupied destination.

For a nonempty writable home file, the development FILE owner refuses live
aliases before opening for truncation. It uses the same held file for the
operation and subsequent writes. Newly created and already empty files
require no shrink. Installed images retain their previous namespace protocol.

AF09 operation 19 is private to development sessions without
`fs_installed_root`. It carries the current epoch, a file token in word 3,
zero reserved words and no body. Only phase 8 admits it. The Rust owner
requires write rights, home provenance (including an admitted project),
no other open handle, a current regular file of mode 0600, one link and
UID/GID 1000. It rechecks the name, parent, object, generation and metadata
around one OpenZFS shrink to zero. Success requires state 2, a nonzero
transaction group, zero staged bytes and a verified zero length. Refresh
the existing lease and handle only on confirmation. Preserve provider
progress on failure and retire an uncertain exchange without replay.

The development shell lists only the held home through the existing
complete directory query. The FILE owner accepts up to 16 regular files
matching its 1–64 byte home name policy. It omits the synthetic terminal
tree and refuses an incompatible disk listing in full. Each read takes a
new observation. Offsets are entry positions including `.` and `..`, and
inode fields are local to the stream. Reopen after a namespace change.
Installed programs cannot enumerate directories through inherited handles.

The compiler image additionally admits one directory level beneath the held
home. Directory components contain 1 to 63 ASCII letters, digits, underscores,
dots or hyphens, with no leading dot or hyphen or consecutive dots. The engine
binds each observed directory to its actual home parent, object and generation
before it can be used for lookup, listing or mutation. Project files use the
same component rules. A project directory can contain regular files, with
writes, removal and non-replacing held rename inside that same directory.
Nested directories, directory removal and cross-directory rename are refused.
Each listing still permits at most 16 entries. The package root is a distinct
grant and cannot be reached through a project directory.

The package grant admits these exact candidate and installed names.

| Candidate | Installed name | Staging limit |
| --- | --- | ---: |
| candidate | bytecount | 49,152 bytes |
| wc-candidate | wc | 102,400 bytes |
| toybox-dev-candidate | toybox-dev | 200,704 bytes |

Only candidate names admit writes. Publication moves a candidate to its
matching unoccupied installed name. Cross-publication, replacement and
writes or removal of an installed package are refused. The toybox-dev
object holds one executable for the two commands. Its package Owner
verifies the artifact, both notices and persisted records before
publication and execution. The storage engine enforces object identity
and authority. Installation grants no service or device access.

Creating toybox-dev-candidate requires at least 51 mutation attempts
remaining before any provider effect. This covers one create, at most
49 writes of 4 KiB and one publication rename at the package size limit.
It is a preflight check without reservation. Later operations still
consume the live ledger and can exhaust it. Install the existing packages
on an earlier boot so startup, cleanup and ordinary home activity leave
sufficient capacity. An interrupted candidate remains private. Its
explicit removal is allowed, subject to the ordinary handle and mutation
checks, before a fresh attempt. No automatic replacement or resume is
supported.

The per-boot ledger permits at most 80 mutation attempts, including first-boot
root creation, and 8192 namespace requests. The engine retains provenance for at
most 20 observed objects. The Make image permits 96 mutations. The compiler
image permits 192 mutations, 16,384 requests and 40 observed objects, with
65,536 bytes per build file and 65,600 bytes per local package stage including
its header. Local staging checks the complete create, write and publish cost
before effects. Removed files release their provenance entries.
Monotonic capability serials and mutation counts persist for the engine lifetime.
Successful operations release their temporary handles through the existing
client close protocol. Resource refusal occurs before the provider effect.
An uncertain or failed provider mutation retires the engine and preserves the
failure for the existing supervisor stop path. A normal disconnect accepts the
actual variable mutation count. Only a complete healthy disconnect with zero
mutation attempts can discharge the write ordering requirement. Export and
teardown checks remain mandatory on every successful boot.

The engine has no interactive-session timer. Each transport operation remains
bounded by its Owner and the kernel. The combined profile selects those limits.

## Package removal support

Neither ordinary profile can implement the [private-root removal contract](../../../pkg-mgr/docs/REMOVAL.md).
Both reject direct lookup and creation of `.removal` and `removals` under
`/pkg`. The scripted client can still detect a pending transaction by
listing the directory it already holds. Neither profile can publish an
intent or a receipt.

| Requirement | [Scripted import](import-engine-policy.rs) | [Interactive image](development-engine-policy.rs) |
| --- | --- | --- |
| Identify the installation | Phase 4 publishes a directory at `/pkg/stage/bytecount` and a v2 record at `/pkg/state/packages/bytecount.tsv`. The policy admits `state/world`. | The [package client](../../../pkg-mgr/development.rs) compares each installed file to the selected bytes. It has no separate v2 package tree or editable dependency roots. |
| Bind paths | Leases track object, generation, parent and component. Moving a child requires the held source, destination and child. | The package root accepts six file names. Observed files must have one link, matching owner and parent. Home authority cannot move a package. |
| Withdraw stage and record | Publication moves only from the invocation's candidate to fixed destinations, in that order. Private scratch moves cannot withdraw either installed object. | Publication only moves each candidate to its matching final name. Reversing the move is denied. |
| Clean up | The importer may remove its own private work and eligible newly staged objects before record publication. That exception ends for the published package when the record moves. | Only the three candidate names permit package unlink. Removing installed files and directories is denied. |
| Bound resources | Phase 4 allows 80 mutation attempts and 107 provenance entries. Components tracked by the policy fit 64 bytes and reconstructed paths fit 255 bytes. | The per-boot limits above include home and bootstrap work. Neither profile reserves space for removal or receipt retention. |

### What the storage layer provides

The [Rust Owner](owner.rs) resolves one component at a time under a held
directory. The [bridge](bridge.rs) accepts regular files and directories.
The [OpenZFS mutation checks](../../../user/storage/openzfs-volume/zpl-mutate.c)
reject extra links on regular files. The [import rename](../../../user/storage/openzfs-volume/zpl-import.inc)
checks directory and child generations, the source entry, parent, type,
directory ancestry and destination absence before moving a distinct entry.
These checks are useful for a single non-replacing move. They do not bind
an entire removal plan across requests or through reboot.

The [root helper](../../../pkg-mgr/mk/check-root.sh) guards pending replacement
only. A removal needs a shared guard across package readers, writers and
recovery, exclusive ownership during mutation, and a way to revalidate
the pinned root, installed record, dependency graph and files. A lost
provider result retires the mutating session. Neither a successful
transaction group number nor an absent file supplies durable proof of an
ordered cleanup step bound to a particular removal request.

### Scripted command admission

Before import, list, files, verify or run, the [scripted client](query-store.rs)
checks the complete listing of the held package directory. A name equal to
`.prepare`, `.removal` or `.replacement` blocks startup regardless of entry type.
The existing direct replacement check remains. Only a successful listing
through end of directory can establish absence. Denial, a missing directory,
overflow, malformed entries and incomplete replies stop admission.
No marker is opened. The client rechecks the directory object, generation,
mode and ownership on the same handle before reading the package payload.

This observation assumes the existing exclusive session. It gives no
identity across boots, protection against concurrent writers or removal
authority. Seed phases and the interactive profile stay separate. The
[host preflight](../../../pkg-mgr/docs/REMOVAL.md#read-only-host-preflight)
checks the pinned record, stage and dependencies on a private fixture.
Run the [import client controls](../../../sys-init/docs/PACKAGE-IMPORT-FIT.md)
with `import-fit --host-tests` and the [engine controls](README.md#native-import-backend-controls)
to check the separate reader and storage paths with controlled replies.

### Dedicated scripted transaction

The offline [removal role](../../../pkg-mgr/docs/REMOVAL.md#scripted-native-role)
uses the phase 4 envelope without an ordinary filesystem client. The engine
accepts only the compiled request digest. It owns an exclusive retained ZPL
view and never offers a public delete operation. Each backend mutation
completes the normal retirement path. The combined cleanup operation
updates the exact pending progress file and removes its checked target in
one DMU transaction. A changed tree or unknown result retires the session.
The Owner must observe normal engine termination and complete reclamation
before it reports a checkpoint. Use the [focused controls and separate
readback](../../../sys-init/docs/PACKAGE-IMPORT-FIT.md#sealed-removal) on
the privately approved root only.

The [import controls](README.md#native-import-backend-controls) exercise
`import_held_modes_and_publication_are_scoped` in phase 4. The development
controls below exercise `development_wc_has_separate_limit_and_publication`.
Both use real policy code with typed substitutes for storage. After allowed
publication, forbidden requests leave both the mutation count and provider
effect count unchanged.

## Build and check

Use the [development image recipe](../../../sys-init/docs/DEVELOPMENT-IMAGE.md)
to prepare the source toolchain and dependencies. To build just the engine,
use a fresh output path from the repository root.

```sh
python3 -B scripts/r1_openzfs_engine.py development \
  --work "$work"/engine \
  --support "$work"/support \
  --sdk "$work"/sdk/stage/usr \
  --runtime "$work"/runtime \
  --toolchain "$work/tools.json"
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --development-cc --work "$work"/compiler-engine-controls \
  --toolchain "$work/tools.json"
```

The focused host controls exercise grant confinement, escape rejection, append
and separate package write bounds, mutation exhaustion, independent package
publication, cross-publication rejection, stale provenance,
uncertain-write retirement and both Rust and C shutdown result consumers.

```sh
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --work "$work"/engine-controls \
  --toolchain "$work/tools.json"
```

Select `--development-cc` and a separate fresh work path to check the compiler
profile, including directory creation/listing, held file writes and rename,
depth and cross-directory denials, object and file limits and the actual
16,384-request server fence. Select `--development-make` or
`--development-disk`, or omit these flags, for the excluded profiles.

These controls use a typed backend substitute. Actual disk persistence, export,
reboot and combined-session acceptance require the selected QEMU integration
session. Keep compact build and failure receipts and remove owned generated
outputs after integration under the repository retention policy.

## Visible desktop role reads

The private `fs_visible_roles` selection applies only to the base AF09
development provider. Before issuing the two usual grants the engine
resolves six fixed paths under its private dataset root. It checks the
parent, kind, owner, mode, identity and file link count, then streams each
file through the bridge in chunks of at most 4096 bytes. It retains the
six object generations together only after all size, EOF and SHA-256
checks against the pkg-mgr capture pass. Neither mutable grant covers
these paths.

Operation 20 uses the authenticated serial supervisor connection. Word 2
is the live epoch, word 3 the role (1 manager, 2 module, 3 X server,
4 Go client, 5 seat, 6 terminal), and word 4 a 4096-byte aligned offset
strictly below the verified length. Remaining request words are zero.
The request has no body. Success echoes role and offset with the exact
byte count in word 5, followed by the ordinary padded body. Both terminal
launches use role 6. A read consumes one request within the existing
limit. The reply conveys no handle. Disconnect revokes the session and
shutdown drops the sole view.
