# Build the installed OpenZFS service

The opt-in `installed` role builds an early x86_64 filesystem service for
[#238](https://github.com/gonz0w/Aether/issues/238). It also builds the matching
sys-init supervisor. This command never opens the target, publishes an
EFI bundle or starts a guest. The [EFI preview](NATIVE-UEFI-BUNDLE.md) still
contains the live development engine.

## Inputs and build

Use the trusted private workspace, pinned tools and support tree from the
[development build](../sys-init/docs/DEVELOPMENT-IMAGE.md). Exclude concurrent
writers. Set `base` to that build's source prerequisites, `tools` to the tool
lock, `image` to its development output and `work` to a fresh output path.
Use the exact [settings](../sys-init/docs/FIRST-BOOT.md), reviewed artifact
lock SHA-256 (`pin`) and v2 `installed.json` SHA-256 (`record`) from the
[offline installation](../pkg-mgr/docs/BASE-INSTALL.md). Use the distinct
decimal pool and leaf GUIDs from the [export receipt](NATIVE-ROOT-POOL.md).
Keep the GUIDs as exact integers. An example selection with those values
can establish build fit only.

From the repository root, use the pinned Zig on PATH.

```sh
python3 -B scripts/r1_openzfs_engine.py installed --work "$work" \
  --support "$base/support" --sdk "$base/sdk/stage/usr" --runtime "$base/runtime" \
  --toolchain "$tools" --install-base "$image" --install-lock-sha256 "$pin" \
  --install-record-sha256 "$record" --first-boot-settings "$settings" \
  --pool-guid "$pool_guid" --leaf-guid "$leaf_guid"
zig test --test-filter 'root engine admission' --dep engine \
  -Mroot=kernel/native_root_fit.zig -Mengine="$work/filesystem.elf" \
  --cache-dir .zig-cache --global-cache-dir .zig-cache/global
```

Check `engine.json` against the reviewed identities and the digests of
`filesystem.elf`, `owner/owner.bin`, Zsh, its helper and the package
bundle. Require a successful build and the installed session entry.
The builder reconstructs the canonical v2 record with pkg-mgr.
Only the expected lengths and SHA-256 digests go into the verification
table. The service verifies the original development engine on the root.
The early engine and sys-init executables are separate from the development
copies on the root. The builder uses the pinned terminal data and original
package bundle for sys-init. It checks the combined layout with the kernel
development parser, then discards that temporary envelope. Never boot these
binaries under the live disk grant. The pins establish consistency with trusted inputs.
Release authentication and freshness remain open.

## Service boundary

- Require an exclusive 520,192-sector grant with read, write and flush.
  The engine checks all four exported labels before writable import.
  Opening a pool writable can change it even when later checks fail.
  A future launcher must bind the backing, GPT partition and generation
  before transfer. The existing creation and read-only grants cannot be
  used to start this service.
- Validate the pool, single leaf, features, dataset properties and selected
  `rpool/ROOT/default` bootfs. Check the private directory, ownership,
  modes, links, parents and exact contents of all six files including
  `first-boot.bin` and `installed.json`. Hash in 4 KiB reads and release
  eligible cache blocks after each 128 KiB chunk or final remainder.
- Admit a pristine `rpool/ROOT/home` or both existing private directories.
  Reject partial provisioning. Only this dataset enters the Rust service.
  Its existing bootstrap creates or reopens `pkg` and `home` as separate
  private roots for UID and GID 1000. Clients cannot reach `/aether-base`.
  The normal 4 KiB write limit and service budgets still apply.
- Once both private grants are attached, the engine signals readiness and
  sends [verified settings to sys-init](../sys-init/docs/FIRST-BOOT.md#installed-session).
  The installed supervisor requires those bytes and both grant greetings
  before it can request a shell. The live supervisor keeps its old startup.
- On service or protocol failure, retain the pool borrow for failed-engine
  shutdown. Successful completion requires closing the borrow, draining
  evictions, exporting once, checking the empty namespace and any required
  write ordering, then finishing the existing runtime cleanup. Treat any
  uncertainty as a stop for reconciliation. Never retry automatically.

## Focused host checks

```sh
PYTHONPATH=tests python3 -B -m unittest -v test_installed_engine test_root_pool test_root_install test_storage_install
```

These checks use synthetic inputs and host substitutes. They cover selection,
admission, short reads, changed bytes, private directory reopening, service
failure and export. The native build checks image fit and individual C frames.
See the [sys-init checks](../sys-init/docs/FIRST-BOOT.md#focused-checks)
for the launch record. Actual memory use, startup on a target disk, persistence
after reboot and recovery still require separate integration and guest evidence.
