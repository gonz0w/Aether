# Local binary transport

Implemented 2026-09-05 by `mk/binary.sh`. This experiment exports a registered host package and imports its regular files and exact record into another initialized private root. The imported zpipe executable runs without rebuilding; zlib must be imported first.

Format reference: [pkg-binary(5)](../man/pkg-binary.5). This document retains workflow and validation context.

## Commands

From the repository root, use the source root produced by [the zlib workflow](ZLIB-PACKAGE.md):

```sh
sh mk/binary.sh export "$source_root" zlib
sh mk/binary.sh export "$source_root" zpipe

fresh=$(mktemp -d)
make -f mk/pkg.mk ROOT="$fresh" init-root
sh mk/state.sh init "$fresh"

# Select the compiler target expected by your host policy. Recorded macOS demo:
expected_target=arm64-apple-darwin27.0.0
for name in zlib zpipe; do
    bundle=$source_root/binaries/$name
    pin=$(sh mk/verify-metadata.sh hash-file "$bundle/artifact.kv")
    sh mk/binary.sh import "$fresh" "$bundle" "$pin" "$expected_target"
done
printf 'zpipe\n' > "$fresh/state/world"
sh mk/state.sh verify "$fresh"
sh tests/zpipe-roundtrip.sh "$fresh/stage/zpipe/usr/local/bin/zpipe"
```

The locally calculated pin above demonstrates transport integrity for your own build. A digest delivered alongside an untrusted download does not authenticate it. Import requires an absolute bundle path, a caller-supplied descriptor SHA-256, and an explicit expected compiler target. It also matches the running host OS and architecture. These identity checks do not prove ABI compatibility, minimum OS version, CPU requirements, or native Aether support.

Export refuses an occupied `binaries/NAME`; import refuses an existing package or occupied stage. Neither command edits `world`. Dependencies are imported explicitly in order, with exact record fingerprints; there is no resolver or version substitution.

## Directory format

Each bundle contains exactly these top-level entries:

| Entry | Meaning |
| --- | --- |
| `artifact.kv` | Format `local-binary-directory-v2`; SHA-256 of the four tables below; explicit `authenticity=not-proven` and `service_activation=unsupported` |
| `package.tsv` | Exact [package-state record](PACKAGE-STATE.md), including canonical build evidence, dependencies, and file hashes/sizes/paths |
| `target.kv` | Format `host-binary-target-v1`, host OS/architecture, compiler target, `modes=recorded-0000-0777` |
| `modes.tsv` | Four-digit ordinary mode (`0000`–`0777`), TAB, logical path; one row per file in manifest order |
| `dependencies.tsv` | Dependency name, TAB, exact registered record SHA-256, in dependency order |
| `files/` | Regular-file blobs named by their SHA-256; repeated content shares a blob within this bundle |

This is a directory transport, not a tar reader or selected production store. It adds no archive dependency. The current recipes must contain a manifest-bound host observation at `usr/local/share/pkg-mgr/NAME/host.kv`; other prefixes/runtimes need a deliberate extension. Import compares target and dependency tables with this bound observation.

Export preserves the exact ordinary permissions recorded in pkg-state-v2, including private 0600 files. The mode table must equal the modes in that record. Set-ID/sticky bits are rejected. Owner/group, timestamps, ACLs, xattrs, directory modes, empty directories, symlinks, hardlinks, and special files are not preserved. Unsupported entry types are rejected. Normal state verification now checks permissions after import as well as content/size/path.

## Publication and limits

Existing state and payload are verified first. Import validates the descriptor, strict record schema, target, modes, dependency fingerprints, and blob content, then constructs a private candidate. Existing state registration validates candidate sizes, evidence bindings, dependencies and ownership conflicts before publishing its stage and record.

The root and bundle must remain under caller control with one writer throughout the operation. This is not hardened against hostile filesystem races. Ordinary failure between the two publication renames removes only this invocation's newly published, unregistered stage. A crash can leave an occupied, unregistered stage; later import refuses to overwrite it. [Explicit recovery](IMPORT-RECOVERY.md) can validate the existing stage against the pinned bundle and publish its missing record. There is no crash-atomic transaction, automatic recovery, update/remove operation, or authority to delete an existing package. Recipes and imported executable content remain trusted by the caller; hashes are not a sandbox or remote trust policy.

## Evidence

`sh tests/check.sh` includes compiler-free transport fixtures covering round trips, required dependencies, target and digest rejection, malformed paths/modes, altered blobs, unknown entries, links, duplicates, and injected record-publication failure. The opt-in `sh tests/zlib-integration.sh /absolute/zlib-1.3.2.tar.gz` now builds, exports, imports and runs the actual utility. A retained run is recorded in [binary evidence](evidence/binary-2026-09-05/run.kv).

Aether-userland owns the proposed base-package selection. At final review on September 5 it contained a compile-only C object probe, explicitly without libc, OS calls, entry point or target-runtime claims. No approved base list or package ABI was available. These zlib/zpipe demonstrations do not designate either package as part of Aether's base install.

The earlier v1 bundles and September 5 saved binary evidence describe the prior normalized-mode experiment. V2 transport rejects those bundles; rebuild into a fresh root to produce permission-tracked records and bundles. No automatic evidence migration is performed.


Descriptor generation checks all four table hash commands before emitting metadata.
Export also calculates the descriptor's receipt digest before publishing the bundle.
A failed required hash emits no export receipt and leaves the destination unpublished;
existing state and payload remain unchanged. Nine injected hash-helper failures cover
all five export digests and the four table digests during import revalidation.
Successful descriptor/receipt bytes remain unchanged. These checks establish ordinary
helper-failure handling, not remote authenticity or filesystem-race resistance.


Host identity, runtime, dependency observations and record-version reads must
succeed before their output is compared or used to construct a target record.
Plausible output accompanied by reader failure is rejected. Thirteen controls
cover five metadata fields during export/import and the host OS/architecture and
record-version readers during import, preserving target files/modes without
publication or success receipts. Ordinary compatible/incompatible identity behavior
is unchanged. A matching host identity remains an observation, not ABI proof.

## Image-independent GNU Make intake

For [#272](https://github.com/gonz0w/Aether/issues/272), the host development
helper reads one independently reviewed `packages/base/make/4.4.1/source.kv`
from a local Origins snapshot. The record is inert. The archive comes from a
separate offline cache. The checked private copy goes to the existing #265
[guarded builder](../../sys-init/scripts/build-development-make.py). It builds
a static x86_64 Aether executable. This does not run a recipe from the
collection, fetch a URL, select a base package or build an OS image.

Use the [offline preparation](../../sys-init/docs/R1-ZSH-SOURCE.md) through
the guarded SDK step. Use a stable physical checkout, trusted tools, SDK and
simple absolute paths. Start in the system checkout with an owned 0700
`work` directory under `userland/build`, containing `sdk` and `tools.json`.
Provide `origins`, `archive` and the independently retained `record_sha256`.
Never derive approval from a record supplied alongside an untrusted archive.
Run only in an approved offline build sandbox with writes restricted to this
private run, one writer, no secrets and a private temporary directory.
The helper does not set up isolation. The Make source remains deferred for
authentication and release.

```sh
set -eu
umask 077
root="$work/packages"
mkdir "$root"
(cd pkg-mgr && make -s -f mk/pkg.mk ROOT="$root" init-root &&
    sh mk/state.sh init "$root")
python3 -B pkg-mgr/origins_make.py --origins "$origins" \
    --record-sha256 "$record_sha256" --archive "$archive" \
    --sdk "$work/sdk" --tools-lock "$work/tools.json" \
    --work "$work/make-build" --root "$root"
sh pkg-mgr/bin/pkg-mgr --root "$root" --format tsv list
sh pkg-mgr/bin/pkg-mgr --root "$root" --format tsv files make
sh pkg-mgr/bin/pkg-mgr --root "$root" --format tsv verify
```

The tool checks the record, source bytes, tool lock and SDK receipt before
building. The reviewed native descriptor and target pin the package record,
executable, COPYING notice, recorded modes and empty dependency set.
The same Make member generator feeds the development image and this helper.
The helper checks that [state registration](PACKAGE-STATE.md) reproduces the
exact v2 record and checks conflicts before publishing it. Expect
`stage/make/usr/local/bin/make` at 0755 and
`stage/make/usr/local/share/licenses/make/LICENSE` at 0644 under this root.
`world` stays unchanged, so an empty selection lists Make as a dependency.
Do not run this target executable on the host. Use new scratch for every build.
After interruption, inspect the stage and record before continuing. A stage
can survive without its record. Occupied destinations are refused. There is
no automatic repair, replacement or power-loss guarantee.

The guest's bytecount-only `native-import` script has a fixed length in the
boot contract. This experiment leaves it and the installer unchanged.
For the separate [AENFS016 trial](../../sys-init/docs/DEVELOPMENT-IMAGE.md#read-only-make-disk),
pack this verified stage in private scratch outside the registered root.

```sh
mkdir -m 700 "$work/media"
python3 -B pkg-mgr/development_disk.py --root "$root" \
    --fit "$work/make-build/fit/receipt.json" --output "$work/media/make.raw"
```

The packer reconstructs all six members, checks the installed record and
independent pins, and creates a fresh mode 0400 file. Reject any partial
output. The disk conveys the reviewed bytes only. A different Make build
requires a new trusted selection. A private root is never an installed guest.

Run `python3 -B pkg-mgr/tests/origins_make_test.py` from the system root for
synthetic registration and rejection tests. They compile no package.
