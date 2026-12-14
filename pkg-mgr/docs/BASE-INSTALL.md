# Install the offline development base

The installer image can populate one new x86_64 Aether root as part of
[pool creation](../../docs/NATIVE-ROOT-POOL.md). The installer project owns
the user interface and selection. This profile accepts only the four required
[preflight](OFFLINE-BASE.md) artifacts. It has no upgrade or resume mode.

To also stage the installer’s [first-boot settings](../../sys-init/docs/FIRST-BOOT.md),
use the optional six-file layout described there. It adds a private
`first-boot.bin` before `installed.json`, uses the v2 record and requires
seven free objects. The default v1 layout below remains available.

## Runtime layout

The private directory `/aether-base` on `rpool/ROOT/default` has mode 0700.
UID and GID are zero throughout. The entries are regular files with one link.

| File | Mode | Contents |
| --- | --- | --- |
| `filesystem.elf` | 0700 | The development OpenZFS engine |
| `owner.bin` | 0700 | sys-init ABI 32 Owner, embedded terminal data and local bundle binding |
| `zsh.elf` | 0700 | Interactive shell, also used for the identical helper image |
| `boot-data.bin` | 0600 | Local bundle with bytecount, wc and toybox-dev, their v2 records and notices |
| `installed.json` | 0600 | Canonical `aether-installed-base-v1` installation record |

The static runtime travels in its matching binaries. There is no separate
dynamic library search or independently installable SESSION SDK here (#24).
The record binds the target, build manifest, package set, dependencies,
runtime, Owner ABI, destination and four file identities, sizes and modes.
The reviewed record digest lives outside the target. Optional applications
remain bundled, with no installed application records or activation.

The kernel, sys-init and filesystem service must be available before opening
the root. Disk boot needs a separate early boot path for those bytes and
the matching boot inputs (#238). This profile leaves the ESP alone. It uses
an independently booted verifier and never runs programs from the target.

## Prepare and verify

Follow the [two-boot procedure](../../docs/NATIVE-ROOT-POOL.md) from the
repository root with fresh work directories and these changes.

1. Use a complete [development build](../../sys-init/docs/DEVELOPMENT-IMAGE.md)
   and its independently reviewed manifest digest. Inspect the build with no
   extras. Require provenance review outside the media. The pin detects drift.
   Release signatures and freshness are unproven.
2. Append these arguments to **both** `r1_openzfs_engine.py` commands,
   preserving the exact pool and leaf GUIDs on `root-read`.

   ```sh
   --install-base "$image" --install-lock-sha256 "$pin"
   ```

   The builder repeats preflight, seals the files and embeds compressed chunks
   in the installer engine. It selects `-Dnative-storage-install` only for
   this root profile. Review `installed.json` in the creation work directory
   against the pinned files. Set `record` to its reviewed SHA-256 digest.
3. Append the following argument to **every** `storage_roots.py` command,
   including prepare, both plans and both launches.

   ```sh
   --install-record-sha256 "$record"
   ```

   Require matching installation identities in the envelopes, plans and
   receipts. Review the exact ISO, plan, review document and disk before
   each authorized launch. Allow one offline process per launch, up to 360
   seconds each. Both boots have a 30,000-tick limit. The partition, queue,
   2,048 loaded pages and 8,192 backing pages retain their existing limits.
4. Require a confirmed export, stop, cleanup and successful reconciliation
   with `installation_state` set to `published` in the creation result.
   Before cold launch, compare both builds' records and sealed payloads.
   Require `verified` after read-only import with the same GUIDs, the same
   installation identity and the entire disk unchanged.

## Failure and reconciliation

The engine verifies all payload hashes before pool creation. The logical
limit is 8 MiB including the record (at most 4 KiB). On the newly created
root, require 16 MiB available and six available objects before staging.
This check cannot guarantee that later allocations will succeed.

Only the new partition grant can write. The provider uses fixed names and
exclusive creation under the selected root. Check parent, object generation,
type, links, owner, mode, size and directory membership. Retire each ordered
write of at most 128 KiB before reusing its buffer. After each retired write or compared chunk, make
one pool-scoped pass to release evictable cache blocks. This keeps the ARC
from relying on a cache target as large as the engine itself. Eviction
provides no durability guarantee. On the single CPU, configure OpenZFS with
one eviction sublist before initialization. This avoids repeated random
list selection under the existing 4,096-byte entropy grant. Pool identities
and salts still use that grant. Read back all four files
before creating the record. Verify the entire set again before export and
after cold import.

- A preflight refusal leaves the target untouched. An explicit error during
  staging means installation failed and the disk may contain partial changes.
- The exact final record and matching files mark publication. Multiple
  writes are involved. A record name alone proves nothing. Accept the install
  only after both successful receipts and protected-media checks.
- Lost completion, an unexpected trace, mixed records or a missing stop
  leaves the result unknown. Stop. Confirm process exit and inspect the
  retained plan, reviewed hashes, serial trace, stop and reconciliation
  files. Compare the live fixture, GPT and ESP against the original values.
  Quarantine uncertain media. Never replay creation or manufacture a
  receipt. If verification cannot establish success, start only with a
  newly approved blank disposable target.

## Focused host checks

```sh
python3 -B pkg-mgr/tests/base_install_test.py
PYTHONPATH=tests python3 -B -m unittest -v test_root_install test_storage_install
```

The host checks exercise packing, provider failures and launch decisions.
Only the reviewed boots exercise real OpenZFS persistence.
