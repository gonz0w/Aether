# Initializing OpenZFS dataset roots

The [private initializer](../user/storage/openzfs-volume/zpl-roots.h)
fills the gap between OpenZFS dataset creation and Aether's writable
[file provider](../user/storage/openzfs-volume/zpl-write.c). The pinned
userspace build creates an object set without the filesystem metadata
that the provider requires. This operation creates three child datasets
with usable ZPL version 5 root directories.

The private [root-pool command](NATIVE-ROOT-POOL.md) links the initializer
for creation. The cold reader verifies the resulting roots independently.
It adds no disk access or installer command. The [development session](../sys-init/docs/DEVELOPMENT-IMAGE.md)
continues to use its existing prepared pool.

## Fixed layout

| Creation order | Dataset | Intended mount point |
| --- | --- | --- |
| 1 | `rpool/ROOT` | none |
| 2 | `rpool/ROOT/default` | `/` |
| 3 | `rpool/ROOT/home` | `/home` |

The mount points and selection of `rpool/ROOT/default` as `bootfs`
belong to [#235](https://github.com/gonz0w/Aether/issues/235).
This initializer leaves both properties and the pool's top-level object
set alone. The caller must keep all datasets out of the live
namespace and prevent automatic mounting, including after a partial failure.

## Caller contract

Only the engine owner may call `aether_zpl_initialize_roots` once on a
fresh, exclusively held pool. The owner must verify the [selected GPT
partition](NATIVE-STORAGE-GPT.md), exclude existing pools, obtain the
[partition grant](NATIVE-STORAGE-PARTITION.md) and register `aether_zpl_accounting_init` before pool
creation. The owner supplies the open pool and its creation GUID. Neither
the pool name nor its GUID proves freshness or grants access. Keep the pool
borrowed and prevent concurrent dataset changes, rename, import or export
through return.

The [implementation](../user/storage/openzfs-volume/zpl-roots.c) accepts
only a writable `rpool` with a matching nonzero GUID, format 5000 and no
optional features. UTC seconds must be in 0 through INT64_MAX, nanoseconds
in 0 through 999999999. The output must be separate writable storage.

Each create uses the original OpenZFS sync transaction. The callback
claims the master node, records the version, initializes system attributes
and the unlinked set, then records the root object after its attributes
are installed. The empty directory is its own parent with two links,
UID and GID 0, mode 0755 and a matching three-entry ACL. Its generation
comes from the creation transaction. No pointer or attribute handle
escapes the call.

For each dataset the provider probes read-only, reacquires writable
ownership and reads the root. The initializer compares object number,
generation, mode and size before proceeding. Only one dataset view is
open at a time. The initializer closes it even when verification fails.

## Result and recovery

A zero return means three attempted and three verified roots in this
engine session. A positive errno stops the sequence immediately.
Invalid arguments, wrong pool, read-only access and incompatible format
fail before the first attempt. OpenZFS may report errors such as
`EEXIST` or `ENOSPC`. A missing creation callback or mismatched readback
returns `EIO`. The callback reports failures separately because OpenZFS
can complete a sync task despite incomplete initialization.

`attempted` counts create calls, including the one that failed.
`verified` counts successful provider checks. Once a create was attempted,
an error requires retirement and read-only inspection. Never use these
counts to retry, resume or publish a partial layout. Missing completion
evidence also requires inspection. Export, persistent file contents and
fresh-guest recovery require their own checks.

## Focused checks

Run from the repository root. The host test uses Clang 21.1.8 and the
macOS SDK. It exercises the actual initializer and provider open, root
and close functions with in-memory OpenZFS API substitutes.

```sh
PYTHONPATH=tests python3 -B -m unittest -v test_openzfs_zpl_roots.FreshRoots.test_create_and_reopen
```

For the separate target check, use the tool lock, staged SDK and OpenZFS
archive from the [offline build recipe](../sys-init/docs/R1-ZSH-SOURCE.md).
Keep its `work` and `sources` variables. Select this check explicitly.

```sh
AETHER_SDK="$work/sdk/stage/usr" AETHER_TOOLS="$work/tools.json" \
AETHER_OPENZFS="$sources/openzfs-71a9f.tar.gz" PYTHONPATH=tests \
python3 -B -m unittest -v test_openzfs_zpl_roots.FreshRoots.check_target_provider
```

This compiles the two target objects and combines them with a relocatable
link. OpenZFS and runtime symbols still require the complete engine link.
Neither check mounts media or starts a guest.
