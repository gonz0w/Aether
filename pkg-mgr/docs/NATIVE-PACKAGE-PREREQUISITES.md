# Native bytecount package prerequisites

For pkg-mgr and the Aether/userland/storage owners. The [original import trial](https://github.com/gonz0w/Aether/pull/193)
passed with the earlier scripts. Requalify changed script bytes before
claiming native results. This is the dependency inventory for the
existing local-bundle workload in [AETHER-RELEASE](AETHER-RELEASE.md), not a new
shared API, base-package selection or permission to modify sibling implementations.
Aether is the sole release target. No Apple work is required.

## Selected path and source boundary

The operator supplies a previously reviewed, correctly target-built bytecount v2
directory bundle, its descriptor digest, target identity and an empty caller-owned
0700 root. No fetch, source build, export, replacement or installed-payload removal
is in this first workload. Source-based recipe/build acceptance is a separate path;
this local bundle is a bounded native package-engine probe, not a distribution policy.

1. From the installed source checkout, `make -s -f mk/pkg.mk ROOT="$root" init-root`
   parses [pkg.mk](../mk/pkg.mk), including the default
   [hello-local recipe](../recipes/hello-local/package.mk), and calls
   [check-root](../mk/check-root.sh) in init mode. It does not build hello-local.
2. `sh mk/state.sh init "$root"` calls check-root in state mode and publishes an
   empty state directory. The root must already exist; do not confuse initialization
   with creation of a caller-authorized directory.
3. Native import calls [binary.sh](../mk/binary.sh), which validates current state,
   bundle records, hashes, dependencies and identities, reconstructs a disposable
   candidate and calls [state.sh](../mk/state.sh) registration/verification.
4. CLI list/files/verify use state.sh, [state-schema.awk](../mk/state-schema.awk)
   and [state-views.awk](../mk/state-views.awk). Plain verify also uses the
   [CLI renderer](../mk/cli-render.awk). CLI scratch and delivery behavior remain
   in [bin/pkg-mgr](../bin/pkg-mgr).
5. The shell runs the imported bytecount with `LC_ALL=C`, stdin redirected from
   six literal bytes and stdout to a separate file. Read back exactly `6\n`.
6. Reboot the same backing image, then repeat list/files/verify/run without init.
   Compare record, manifest, ordinary modes, license and unrelated sentinel bytes.

Import transitively calls [verify-metadata.sh](../mk/verify-metadata.sh) hash-file,
manifest and internal manifest-row helpers plus [file-mode.sh](../mk/file-mode.sh).
Its snapshot/signature/SBOM/source-fetch branches are not consumed by this workload.
The reviewed source identities are retained in
[evidence](evidence/native-prerequisites-2026-09-07/README.md). Re-audit after a
selected source, recipe, helper or tool change; this is not a universal syscall list.

## Executable and shell requirements

| Requirement | Actual use and required behavior |
| --- | --- |
| POSIX sh and script execution | Functions, case/loops, quoted positional arguments, globbing including dot entries, parameter/command substitution, arithmetic, pipelines, `&&`/`||`, subshells and redirected descriptors; preserve spaces and argument order |
| Builtins and process outcomes | `test` including `-e/-f/-d/-L/-r/-w/-s/-n/-z`, `read -r`, `printf`, `command -v`, `cd`, physical `pwd -P`, `export`, `umask`, `set -eu/-C`, traps for exit/HUP/INT/TERM/PIPE, exact child exit status and stdout/stderr separation |
| GNU Make 3.81+ baseline | Include the selected recipe, expand quote/subst/foreach/filter/words and environment assignments, invoke shell with unchanged data; BSD make or an alternative requires its own adaptation witness |
| awk | `-F`, `-v`, `-f`, ENVIRON, associative arrays, field/record handling, regexes and named script exits; `/dev/stderr` diagnostics in schema/view scripts must work |
| sort, sed, tr, wc | C-locale byte sorting including `-t`/`-k`, selected-line/substitution sed operations, whitespace deletion and exact `wc -c` file size; preserve failure status rather than plausible partial output |
| dirname, basename, cat, cmp | Literal pathname manipulation, complete byte delivery and `cmp -s` equality/difference/error distinction; errors cannot become equality or completed publication |
| find | `-type`, `-links +1`, `-name`, `-path`, `-print`, boolean grouping/negation and batched `-exec sh ... {} +`; enumerate dot entries and distinguish failed traversal from an empty tree |
| id, ls, stat | `id -u` and `ls -nd` must agree on root owner; ls exposes mode 0700 and unsupported ACL suffix. Require Toybox `stat -c '%a'` on the file. Its `-f` selects filesystem information. See [mode checks](PACKAGE-STATE.md). |
| mkdir, mktemp, cp, chmod, mv, rm | `mkdir -m 700/-p`; exclusive mktemp file/directory templates including `-d`; ordinary and recursive copy; exact numeric chmod; rename/move and `rm -f/-rf` cleanup with observable errors |
| SHA-256 provider | Select a pinned working provider: sha256sum, shasum `-a 256`, sha256 (`-q` then named output), or openssl `dgst -sha256`. Detection order matters; failure of a selected provider must reject, not silently fall through. One provider suffices; transitive runtime dependencies belong to its selected build |

PATH, readable HOME distinct from root, current directory, writable private TMPDIR
(or /tmp), LC_ALL=C, and usable /dev/null are required. These environment names
and path strings do not grant capability authority. The CLI may inspect TERM,
NO_COLOR and whether stderr is a terminal; plain mode avoids color selection but
still requires output/error handling. Python and ShellCheck are development tools,
not runtime prerequisites for this selected target sequence. No compiler, tar,
minisign, downloader or network is invoked by its import-only path.

## Filesystem and process contracts to obtain

- Owner-controlled absolute/relative lookup and physical cwd, readable source/helper
  tree and bundle, ordinary files/directories, type/link-count/mode/owner inspection,
  hidden entry enumeration, byte reads/writes and EOF. Current code rejects symlink,
  hardlink and special-file payloads; the adapter must not silently disguise them.
- Exclusive temporary creation, noclobber marker creation and mode 0700 directories;
  redirection create/truncate/append, recursive copy and controlled cleanup. Some
  inspection creates scratch files, so read-only commands still need scratch writes.
- Import candidate staging is under ROOT. Stage and record are published by separate
  moves; this is not one atomic transaction. Same-filesystem rename, partial-copy,
  failure and interruption outcomes must be specified and visible. Cleanup can
  remove invocation-owned scratch or an uncommitted new stage; it does not authorize
  removing an installed package. Read [IMPORT-RECOVERY](IMPORT-RECOVERY.md) before
  adopting any retained stage.
- Flush ordering, dirty data/metadata persistence and reboot recovery must be
  explicitly established by the storage owner and consumed in tests. Current shell
  helpers issue no fsync operation; successful mv/close alone cannot close this gate.
- External program loading from authorized filesystem objects, startup argv/env,
  descriptor inheritance/redirection, wait/exit observation and trap/signal behavior
  must work for shell subprocesses and find's batched sh invocations. A fixed
  boot-image executable grant does not supply this path.

The bytecount payload itself uses [its unchanged C source](../recipes/bytecount/bytecount.c):
main/argv, getenv/strcmp, errno/EINTR, read/write/close and uint64 arithmetic. Its
read buffer is 37 bytes and decimal buffer 21 bytes; partial writes and interrupted
I/O are handled. Startup/libc/compiler-runtime closure and target ABI still belong
to its exact target build. Preserve [its license](../recipes/bytecount/LICENSE).
A shell-looking prompt or a read/write probe does not qualify the full tool closure.

## Qualified native package commands

Cold Aether Zsh ran the package hash script with persisted dirname and
sha256sum. It also ran the package record validator and list view with
persisted mawk. For the bytecount fixture, the schema accepted the
registered record and the list view returned bytecount 0.1 as a dependency.
These checks alone did not cover import or installed files.
[Hash trial](../../sys-init/docs/HASH-LEAF-TRIAL.md).
[Record and list trial](../../sys-init/docs/MAWK-LEAF-TRIAL.md).

The unchanged `state.sh list /pkg` and `state.sh files /pkg bytecount` each
passed on a cold Aether boot from a copy of the same exported OpenZFS fixture.
Each script checked the private root, enumerated package state, reconstructed
and hashed the manifest and build record, and removed its temporary files.
List printed the 25-byte row for bytecount 0.1 as a dependency. Files printed
the complete 218-byte executable and license rows with their digests, sizes
and modes. The records were prepared by two fixture writers. The later import trial covered a separate fixture.
[Cold query commands and results](../../sys-init/docs/PACKAGE-QUERY-TRIAL.md).

For each query Zsh launched three child shells, thirteen mawk commands and
thirteen commands from the nine-applet Toybox build. The persisted query
builds of mawk and Toybox were 272,232 and 211,520 bytes respectively.
[Target build and numeric uid check](../../userland/experiments/package-hash-fit/README.md#package-state-query-tool-fit).

## Native bytecount admission

### Selected local-bundle tool closure

The closed import profile retains its own bindings. See
[issue 18](https://github.com/gonz0w/Aether/issues/18) for its original
same-disk results. Keep the [general userland selection](../../userland/docs/research/BASE-PROGRAMS.md)
separate. Updating the mode helper requires a fresh matched seed and
readback even when its length still fits the existing envelope.

| Operations | Selected provider and boundary |
| --- | --- |
| `sh`, shell syntax, builtins and nested script execution | Pinned Zsh 5.9.2 through the existing native adapters and the closed startup argument forms. The Owner validates each committed script and find callback. |
| `awk` record, manifest and view processing | Pinned mawk 1.3.4-20260302 with the selected native FILE/process bindings. |
| Path, read and comparison tools | Toybox 0.8.14: `basename`, `dirname`, `cat`, `cmp`. |
| Enumeration and identity/mode observations | The same Toybox build: `find`, `id`, `ls`, `stat`; observations use the Owner's held objects and supported numeric identity/mode contract. |
| Scratch, candidate construction and publication tools | The same Toybox build: `chmod`, `cp`, `mkdir`, `mktemp`, `mv`, `rm`; the Owner confines operations to the selected package, candidate and scratch objects. |
| Text and size processing | The same Toybox build: `sed`, `sort`, `tr`, `wc`. |
| File digests | The same Toybox build's `sha256sum`. A selected-provider error rejects; no alternate hash-provider success is substituted. |
| `/dev/null`, file descriptors and byte streams | The existing explicit native descriptor/stream bindings, with retained Owner custody and checked cleanup. |
| `make` and source compilation | Outside this local-bundle profile. The bounded seeds prepare the granted root and package inputs; they do not run `make`, a compiler or a source recipe on Aether. Native source-build acceptance remains separate. |

The nineteen Toybox applets are selected by
[miniconfig-state-import](../../userland/experiments/package-hash-fit/miniconfig-state-import).
Its source archive and selected corrections follow the existing
[provider build](../../userland/experiments/package-hash-fit/README.md).
Zsh's archive pins remain in
[zsh-consumer-v1.json](../../userland/docs/zsh-consumer-v1.json).
Mawk's archive identity remains in its
[source lock](../../userland/experiments/awk-reference/source.lock.json).
Keep each provider's upstream notices and the bytecount payload license with
the selected artifacts. This inventory selects no replacement, removal, fetch,
general command execution or crash-recovery campaign.

### Admission contract

The package owner supplies the expected descriptor and native target SHA-256
digests separately from the bundle. The descriptor format
`local-native-directory-v1` binds the package record, target record, modes and
dependencies. The package record binds each payload's path, size, digest and mode. Its
source hash must agree with the target record.
The target record is canonical and contains these ordered lines:

```text
format=aether-native-target-v1
target=x86_64-aether
runtime=aether-native-v1
source_sha256=<64 lowercase hexadecimal digits>
tools_sha256=<64 lowercase hexadecimal digits>
modes=recorded-0000-0777
```

The source digest identifies the reviewed bytecount source and the tools digest
identifies the reviewed build tool receipt. The owner checks those identities
and the target artifact before handing the pins to the importer. Use the first
bundle with `sh mk/binary.sh native-import ROOT BUNDLE DESCRIPTOR_SHA256
TARGET_SHA256`. The bundle path is absolute. The explicit native command checks
the two pins and accepts only dependency-free bytecount. It uses the existing
private candidate and package registration checks before publishing. The native
path does not consume host observations or run uname. The host import command
continues to require `host-binary-target-v1` and its manifest-bound host record.

Use an operator-controlled bundle and a single writer to the private root.
Import publishes the stage and record with separate renames. An interruption can
leave an unregistered stage. Treat it as retained state and inspect it before
another import. The existing recovery command uses the host admission contract.

Run `sh tests/binary-package.sh` for the existing host transport checks and the
synthetic native admission and rejection controls. Target artifact inspection and
the composed native execution/reboot trial have separate acceptance.

Aether's reviewed roadmap still requests actual shell/tools, filesystem and
artifact/publication contracts. Userland's M3 useful-shell milestone and UL-059/067
owner dependencies are not replaced by recent host dash tests. sys-init must start
and grant access to the required services; package import never starts services.
No tool/provider is marked native-ready by this inventory. Owners should return
versioned contracts, exact artifacts and executable success/denial/error/cleanup
receipts for the rows above. pkg-mgr can then select and test the concrete bundle
path without assuming POSIX behavior from similarly named tools.
