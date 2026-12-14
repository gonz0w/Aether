# Interactive serial development image

Use one x86_64 UEFI ISO with one disposable OpenZFS disk. The prompt runs
inside Aether. A fresh session creates private home and package roots. Later
boots reopen those roots on the same stopped disk. This is a development
checkpoint under [#189](https://github.com/gonz0w/Aether/issues/189) and
[#222](https://github.com/gonz0w/Aether/issues/222) and [#253](https://github.com/gonz0w/Aether/issues/253).
Full integration qualification remains under [#141](https://github.com/gonz0w/Aether/issues/141).

For installer media, [first-boot settings](FIRST-BOOT.md) describe the
offline target handoff. This interactive live image keeps its own defaults.

## Build

Start at the public repository root. Follow [the offline input recipe](R1-ZSH-SOURCE.md)
through the `r1_openzfs_support.py` step, including firmware, tool checks,
source archives, SDK and runtime. Keep its `work` and `sources` variables.
Use new paths under `userland/build` for the image and session.

```sh
image="$PWD/userland/build/development"
session="$PWD/userland/build/my-session"
python3 -B sys-init/scripts/build-development.py "$image" \
  --base "$work" --tools-lock "$work/tools.json" --sources "$sources"
```

Include `toybox-0.8.14.tar.gz` in `$sources` using the
[existing source pin](../../userland/experiments/toybox-reference/source.lock.json).
The builder compiles VT100 data, Zsh, bytecount, standalone Toybox wc, the corrected grep/cut package, the filesystem engine,
the sys-init Owner and kernel. It checks the linked sizes, stack use and
envelope geometry and writes `iso/image.json` and `iso/image/aether.iso`.
The build machine and pinned tools are trusted. No signing or source authenticity
claim follows from the local hashes.

## First boot

Run from a foreground terminal with the pinned QEMU on PATH.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)" --fixture "$sources/testpool_zstd.tar.gz"
```

Wait for `AETHER-ZSH> `. Backspace edits the line and Ctrl-C cancels it.
Try the following in the guest. Use `exit 0` to request a clean shutdown.

```zsh
print -rn -- hello > draft
print -rn -- '!' >> draft
cat draft
print -rn -- abcdef > draft
mv draft saved
print temporary > spare
rm spare
pkg import
pkg import wc
pkg list
pkg verify
pkg verify wc
/pkg/bytecount --decimal < /home/saved
print one > lines
print two >> lines
print -rn -- tail >> lines
/pkg/wc -l < /home/lines
exit 0
```

Wait for the export, Owner cleanup, kernel halt and launcher return. Start
the same disk again without the fixture.

```sh
python3 -B sys-init/scripts/run-development.py "$image/iso" "$session" \
  --qemu "$(command -v qemu-system-x86_64)"
```

`cat saved` should print `abcdef`. Run `pkg list`, `pkg verify` and `pkg verify wc`.
Repeat both commands with the same input files. Expect `6` bytes and `2`
newlines. The unterminated tail contributes no newline. The launcher checks the ISO digest,
disk identity and stopped media hash against the previous clean export.
A timeout, interruption or uncertain shutdown blocks automatic reuse. Retain
the failure receipt and start a different disposable session.

## Install grep and cut on the next boot

After the first clean export, use the same ISO and session without
`--fixture`. Each boot permits 80 mutation attempts. Installing all three
packages would need at least 90. Run the new import early in a fresh
session. It checks for 51 remaining attempts before creating a candidate.

```sh
pkg import toybox-dev
pkg list
pkg verify toybox-dev
printf 'aaa\t1\tusr/bin/grep\nbbb\t2\ta b\n' > rows
/pkg/cut -f3 < /home/rows
print -r -- 'S["GENERATE_STDIO_H_FALSE"]=""' > conf
/pkg/grep 'GENERATE_STDIO_H_FALSE"]=""' < /home/conf
exit 0
```

Expect two paths, `usr/bin/grep` and `a b`, then the matching header
row. On the next clean boot verify all three and repeat the commands
without importing. These two exact argument forms use redirected readable
home files. Other patterns, flags, operands, aliases and a general Toybox
dispatcher are unavailable. This does not run Make or the build-root
manifest consumer. The read correction is scoped to this package.
The vanilla fit remains available for comparison.

## Boundaries

- One q35 TCG CPU, 256 MiB guest RAM, 64 MiB native pool, serial console,
  no network. The launcher bounds the session to 330 seconds of guest time on the host
  clock, with a 60-second first prompt deadline and 360 seconds total.
  Use a dedicated foreground terminal. Exit well before the deadline. Each new boot creates fresh process identities.
- Use flat names of 1–64 bytes in `/home`. Files hold up to 4 KiB each.
  `cat` is a Zsh helper for text. Rename requires a free destination and a
  closed source. Overwrite of a nonempty file requires closed aliases and
  uses unlink then create. An intervening failure can lose the old contents.
- The [engine limits](../../userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md)
  include 80 mutations, 8192 filesystem requests and 20 observed objects.
  Cleanup and startup consume some of these budgets. Closing files releases
  handles. Deletion frees provenance slots. Generation and mutation counters
  never rewind in a live session. The shell admits one foreground child at
  a time. The eight child slots have 48 generations each and the seven
  synchronization pipes have 64 generations each. The session also ends
  at 4 million scan and transfer credits or 64 KiB of UART output. Other
  deadlines and limits may stop it sooner. Kernel lifecycle messages appear
  between external command output and the next prompt.
- Alongside the two commands above, use `/pkg/bytecount --decimal` and `/pkg/wc -l`.
  Use home input redirection. For wc, a readable home file on stdin is
  required. Other wc flags and filename operands are denied. No pipelines, background jobs, service activation, package
  removal, fetching or general storage recovery are supported.
- The image attaches three ordered local bundles in one read-only reference
  to the Owner. The development limits are 48 KiB for bytecount, 100 KiB
  for wc, 196 KiB for toybox-dev and 344 KiB together. The development
  envelope AENFS014 keeps the bytecount and wc records first, then
  AEDEVGC1 with one stripped ELF and both license texts. One reusable
  execution buffer of at most 176 KiB serves all four commands. Each
  install is independent. Omitted names on import and verify select bytecount.
  Listing without a name checks all installed packages. The build
  packs the native directory records, modes, ELF and notice with no dependencies.
  The Owner pins the complete distribution independently of the mutable disk.
  A private candidate contains the ELF followed by its notice and records.
  For wc and toybox-dev, the shell reads one status line from its private import descriptor.
  Each partial read stages up to five 4 KiB writes under the existing request
  deadline. Closing early leaves an unpublished candidate. The complete
  success line requires verified publication and installed readback.
  A single non-replacing rename publishes those bytes together. The development
  installation has its own layout and cannot be exchanged with the earlier
  multi-boot package script fixtures. A leftover candidate blocks reinstall.
  Listing, verification and execution each require an exact disk reread. Only
  the verified installed ELF prefix enters the runner. Package code receives
  inherited descriptors and no filesystem root, terminal control or device grant.

## Focused checks

Use fresh private directories under `userland/build`. The first, install and
cold boots use exactly the same ISO and disk. Continue only after each
previous boot succeeds and the emulator stops. The failure check uses a separate blank disk and expects startup
to stop before the shell, with the disk unchanged.

```sh
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --work "$image/controls" --toolchain "$work/tools.json"
python3 -B pkg-mgr/tests/development_bundle_test.py
qemu="$(command -v qemu-system-x86_64)"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/check" \
  --qemu "$qemu" --check first --fixture "$sources/testpool_zstd.tar.gz"
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/check" \
  --qemu "$qemu" --check install
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/check" \
  --qemu "$qemu" --check cold
python3 -B sys-init/scripts/run-development.py "$image/iso" "$image/blank" \
  --qemu "$qemu" --check failure
```

The checks drive Zsh through serial input. Inspect `boot-*/result.json`
and the scripted UART trace for failures. Manual sessions do not save a
transcript. Keep only compact evidence after testing and remove owned build
and session files once the emulator is confirmed stopped.
