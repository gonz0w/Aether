# Build the private ABI24 session runtime package

Use this offline workflow to build and register `aether-session-runtime`
version `0.1+abi24` and link a pair of userland consumers. The package
is a build input for the [channel-wait session](../../userland/experiments/session-runtime/README.md)
with `SESSION_SERIAL` and `SESSION_CHANNEL_WAIT`. The only selected profile
is `AENMX009/ABI24`. This check grants no execution, install-prefix or
service authority. The filesystem ABI29 experiment and the Zsh development
image use different inputs.

## Run the check

From `pkg-mgr/`, use a quiescent checkout with one writer and a fresh
work name. Use Python 3.14, the local package helpers' POSIX tools and
GNU Make, the recipe's pinned Clang and LLD 21.1.8, and the selected Zig
0.16.0. The Make invocation initializes an empty private root. The original
archive lists a different Make digest. Only Clang and LLD are selected
from that historical tool inventory for the fourteen compile and link
steps. The driver records the actual root initialization tool separately.

Set `candidate` to the [inspected private delivery](evidence/session-sdk-intake-2026-10-07/README.md)
and `sdk_bundle` to the absolute directory of the [original SDK bundle](SDK-REAL-HANDOFF.md).
Neither input ships in the public checkout. Set `zig` to the absolute
path of the selected executable. The checkout path must contain only
letters, digits, slashes, dots, underscores, plus signs and hyphens.

```sh
python3 -I -B mk/session_package.py "$candidate" "$sdk_bundle" session24-example --zig "$zig"
```

Success prints one tab-separated row with `verified`, the package name,
version and runtime record SHA-256. Check the exit status before using
the row. The record binds the local build paths, so its hash can differ
between work directories. Inspect the resulting registration with

```sh
root="$PWD/work/session24-example/root"
sh mk/state.sh deps "$root" aether-session-runtime
sh mk/state.sh verify "$root"
```

Expect exactly `aether-musl-sdk` as the dependency and a successful
staged-file verification. The SDK importer checks the descriptor and
target pins. The SDK record must have SHA-256
`80c4d2b88770fbd960a8789fe2259edc2d4d0d30be2a3e19dc8cff299700d56e`.
The [read-only SDK planner](SDK-REBUILD-PLAN.md) can check this root
against an independently selected SDK-only candidate.

## What the package contains

The [driver](../mk/session_package.py) verifies the exact 1,022,460-byte
archive, its 574 members and the external manifest pin before staging.
The [userland builder](../../userland/experiments/session-runtime/package_link.py)
compares the manifest's 231 SDK files with the imported SDK and verifies
the remaining 342 inputs against the selected manifest. It never loads
the archived support scripts. The package uses the existing
[private package state](PACKAGE-STATE.md) format.

| Location under the runtime stage | Contents |
| --- | --- |
| `usr/local/lib/aether-session-runtime/` | Parent and helper runtime objects, memory adapter and six fork, rebind and wait objects under `public-fork/` |
| `usr/local/share/pkg-mgr/aether-session-runtime/` | `inputs.json` binds all nine objects, commands, sources and SDK inputs. `sdk-binding.kv` binds the SDK record, receipt and parent runtime object. |
| `usr/local/share/licenses/aether-session-runtime/` | Aether license and musl copyright |

The consumer compiles the two application wrappers and helper body
separately. The parent also uses 32 prebuilt dash objects from the
delivery. Their notices stay with those inputs. Both links use the
original SDK's CRT and libc. The package excludes these application and
prebuilt inputs. No source-only rebuild of dash or musl is claimed.

The consumer verifies the registered stage before linking and checks
the selected output hashes. The current kernel ELF parser checks both
images at Zig compile time and rejects truncated headers. The driver
rechecks package integrity after linking. This is a host-side loader
check. Native execution requires a matched kernel, endpoints and owner.

## Failure and evidence

A failed command stops the workflow. Inspect `result.json` under the
chosen work directory, the named command streams and `state-evidence/`.
A missing result, incomplete command cleanup or failed final verification
leaves the result unqualified. A registered package may already exist.
Preserve the directory, reconcile any outstanding processes and use a
new name for a corrected run. No repair, replacement or rollback is
automatic. Only the caller's own inactive scratch may be removed.

Command receipts retain the leader PID, group, exit status and cleanup
disposition. The driver signals any remaining workers before reaping the
leader and requires the group to disappear. A surviving worker makes the
command fail even after successful cleanup. Never signal a recorded PID
from an old receipt. This control is scoped to the selected build host.

The run uses a 300-second group budget with 60-second command deadlines,
up to 180 seconds for the loader and 4 MiB per output file. Keep the
runtime record, input receipt, SDK binding, `consumer.json`, `result.json`,
hashes and short failure logs privately. They can contain local paths.
The tools assume trusted quiescent inputs. Hashes establish identity
without authenticating publishers or proving crash recovery.

Run the focused controls from `pkg-mgr/`. The source inventory case
requires the pinned candidate. Missing private inputs leave that case
and the real workflow unverified.

```sh
AETHER_SESSION_ARCHIVE="$candidate" python3 -I -B tests/session_package_test.py
python3 -I -B tests/session_state_test.py
python3 -B ../userland/experiments/session-runtime/test-package-link.py
```
