# Stage first-boot settings

Use this optional input with [offline base installation](../../pkg-mgr/docs/BASE-INSTALL.md)
on a new, private development root. The installer owns the UI, selection
and confirmation. Aether validates one complete selection, stages it, and
prepares the serial shell launch from a cold read of that same root.
The verification guest never starts target programs or changes the live
hostname, console, service set or credentials.

## Frontend contract

Import [first_boot.py](../scripts/first_boot.py) from the trusted
`sys-init/scripts` directory. `capabilities()` returns fresh JSON-compatible
`defaults`, a `hostname_pattern` for full matching, the `required` startup
components and `fixed_reasons` for disabled controls. Use `encode(plan)`
to check the complete selection before confirmation. Only the hostname varies.
Do not silently discard unsupported choices from a simulated plan.

Use a private regular UTF-8 JSON file up to 2,048 bytes. The following is
the complete default input. All keys are required. Duplicate and unknown
keys, trailing documents and symlink inputs are rejected.

```json
{
  "hostname": "aether",
  "system": {
    "network": {"mode": "offline"},
    "timezone": "UTC",
    "root": "locked",
    "users": [],
    "startup": {
      "console": "serial",
      "keyboard": null,
      "locale": "C",
      "services": []
    }
  }
}
```

| Setting | Supported behavior |
| --- | --- |
| Hostname | One 1–63 byte label of lowercase ASCII letters, digits and internal hyphens. Passed to the initial shell as `AETHER_HOSTNAME`. No kernel-wide hostname operation. |
| Console and keyboard | Serial VT100 with the peer supplying characters. No text console or local keyboard mapping. |
| Locale and time | `LC_ALL=C` and `TZ=UTC0`. No other locale or zone database. |
| Network | Offline only. No DHCP, address, DNS or route. |
| Identity | No enrollment, accounts, passwords or live credential copying. `locked` means no root credential is provisioned. The development console is unauthenticated. |
| Services | OpenZFS, sys-init and interactive Zsh are required. No optional services, including logging, scheduler, time sync or remote access. |

Do not collect secrets or pass them on the command line. The validator
rejects enrollment and never includes the submitted values in errors.
The input carries no paths, commands, service definitions or capabilities.

## Staging and readback

Follow the base installation procedure from the repository root. Append
`--first-boot-settings "$settings"` to both `r1_openzfs_engine.py root-create`
and `r1_openzfs_engine.py root-read`. Set `settings` to the same reviewed
file for each build. Without this option the existing five-file installation
has no staged settings. Never treat an absent record as a default selection.

Review the generated `first-boot.bin` and the final `installed.json`
before pinning its SHA-256 as usual. The six-file layout requires seven
available objects including the directory. The version 2 installation
record covers the settings digest and exact metadata. Keep the digest
of the complete installation record independent of the target.
The launcher's installation identity also binds `first_boot_sha256`.

The private file `/aether-base/first-boot.bin` is an 80-byte regular
file owned by uid and gid 0, mode 0600. Its first eight bytes are
`AEBT0001`. Bytes 8–15 are exactly `01 01 01 01 00 00 00 00` in hex
for VT100, C, UTC, required startup, offline, no keymap, no enrollment
and no extras. Bytes 16–79 hold the hostname and zero padding including
at least one NUL. Any other encoding is invalid.

1. Creation writes the settings before the installation record. Require
   `installation_state=published`, `first_boot_state=staged`, confirmed
   export and shutdown, and unchanged protected media.
2. Read-only verification checks the same pool, leaf, installed files,
   metadata and complete record. After engine cleanup the supervisor
   reads the 80 bytes from the worker's private output, checks the
   reviewed bytes, and calls [sys-init](../prototypes/native-filesystem-session/first_boot.rs)
   to prepare the 1,152-byte native argument vector. Require
   `installation_state=verified`, `first_boot_state=prepared`, a clean
   stop and an unchanged disk.
3. A prepared vector is evidence for the handoff only. Booting from the
   disk, using these values in the installed shell and exercising local
   recovery belong to #238.

On rejected input, correct the selection before creating media. A missing
file, wrong digest, different profile, incomplete write, failed export,
lost completion or missing receipt blocks handoff. Confirm shutdown,
inspect the receipts and compare protected bytes from independent media.
Keep uncertain targets isolated. Do not activate services, boot a partial
root, replay writes or manufacture a receipt. Use fresh approved media for
a replacement installation.

## Focused checks

From the repository root with the pinned compilers, use a fresh temporary
directory for the Rust test binary.

```sh
python3 -B tests/test_first_boot.py
python3 -B pkg-mgr/tests/base_install_test.py
PYTHONPATH=tests python3 -B -m unittest -v test_root_install test_storage_install
rustc +1.98.0 --edition=2024 --test sys-init/prototypes/native-filesystem-session/first_boot.rs -o "$tmp/first-boot"
"$tmp/first-boot"
```
