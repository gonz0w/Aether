# Inspect the offline development base

Use this read-only host tool to size a proposed x86_64 Aether install from
a completed [serial development build](../../sys-init/docs/DEVELOPMENT-IMAGE.md).
It produces one JSON report for the installer. It never opens the destination,
starts a service or authorizes installation.
See [offline base installation](BASE-INSTALL.md) for the separately
authorized creation-only profile and its additional space requirements.

## Run the inspection

Use the pinned Python 3.14 build environment. Keep the producer's complete
private build directory stationary and under a single trusted owner. Use an
absolute path without symlinks for `image`. Obtain `pin`, the lowercase SHA-256
of `inputs/artifacts.json`, independently from the trusted build reviewer.
Review the successful producer receipt, target geometry, source and tool
identities before choosing the pin. A digest supplied by the media itself
cannot establish trust.

From `pkg-mgr/`, inspect the base with two optional installs and an example
8 MiB net payload allowance.

```sh
python3 -B offline_base.py "$image" --lock-sha256 "$pin" \
  --payload-budget 8388608 --extra wc --extra toybox-dev
```

Omit all `--extra` arguments for the base alone. Choose each of `bytecount`,
`wc` and `toybox-dev` at most once. The last installs both grep and cut.
The caller supplies a positive byte budget below 2^63 **after** accounting
for free space, filesystem overhead, transaction scratch and recovery
reserves. The GPT extent size alone cannot establish that allowance.

## What the report means

Success (exit 0) writes one `aether-offline-base-v1` JSON object to stdout.
Reject unknown schemas. The profile is `development` and the target is
`x86_64-aether`. The names below identify roles in that build. They do
not declare a release package set or a standalone SESSION runtime package.

| Required role | Member under `inputs/` | Required inputs |
| --- | --- | --- |
| `openzfs` | `filesystem.elf` | Statically linked engine |
| `local-bundle` | `boot-data.bin` | All three local package records and payloads |
| `sys-init` | `owner.bin` | Engine, bundle and embedded VT100 data |
| `zsh` | `zsh.elf` | Session supervised by sys-init |

- `manifest_sha256` identifies the verified lock. `members` maps the four
  roles to `file`, `bytes` and `sha256`. The identical `helper.elf` is
  verified but contributes no additional installed bytes.
- `packages` contains the required roles followed by selected `extras` in
  catalog order. `dependencies` lists direct inputs for each included role
  or package. Each extra uses the local bundle and sys-init. The list
  describes the candidate's dependencies and implies no activation order.
- `optional_bytes` gives the added bytes for each available package.
  `extra_bytes` sums selected entries. Each entry charges logical file
  contents, notices, descriptor, package record, target and modes. The
  two tool paths each count a copy of the same binary. Transport headers
  stay in the bundle. `required_bytes` adds the four member sizes and
  `extra_bytes` once. Compare this logical total to `payload_budget`.
  ESP contents, filesystem allocation, installation scratch and future
  system configuration are outside this calculation.
- `authenticity` is `not-proven`, `freshness` is `unknown` and
  `install_authorized` is always false. The installer must keep apply
  disabled. A later writer must independently revalidate the reviewed
  inputs, selected packages, capacity, target identity and grants.

The checker reconstructs the development envelope, checks static ELF
target headers and looks for the pinned `assets/vt100` contents and bundle
digest in the Owner. It reconstructs every package using the existing
packer and the bounded `wc-fit/receipt.json` and `pair-fit/receipt.json`.
Those receipts are build inputs. They cannot replace the external lock
pin. The checks rely on the reviewed producer for full loader admission,
Owner behavior and the compatibility of the linked runtime. They do not
verify signatures, prove reproducibility or qualify boot from the target.

## Refusals and focused checks

Exit 2 leaves stdout empty. Read the diagnostic on stderr. Check the
external digest for `PKG-PIN`, the manifest and envelope for `PKG-LOCK`,
or the named input for `PKG-MEMBER`. For `PKG-TARGET`, `PKG-OWNER` or
`PKG-BUNDLE`, return to the producer for a consistent reviewed build.
Correct unsupported choices for `PKG-SELECTION`. For `PKG-SPACE`, reduce
the selection or verify a sufficient net budget. Invalid usage exits 64.
Use `--help` or `--version` for discovery.

```sh
python3 -B tests/offline_base_test.py
```

The wider `tests/check-development.py` inventory requires the
[private standards inputs](../../docs/PUBLIC-SOURCE.md). Host fixtures cover malformed and mismatched inputs and exact size limits.
For a real build, cross-check logical file sizes against the bundled v2
records and confirm that an allowance one byte below the total is refused.
