# Running the package record and list commands on Aether

This #17 trial runs two package-management commands under source-built Zsh.
The first invokes the persisted mawk to validate bytecount's package record.
The second invokes it again to read the package database and print one row,
`bytecount<TAB>0.1<TAB>dependency<LF>`. Each command must exit zero, stderr
must be empty, and the root shell must reap both children and exit zero.
The cold filesystem must export with zero mutations. Full package import and
recovery are tracked in [issue 18](https://github.com/gonz0w/Aether/issues/18).

## Cold-boot result

Cold Zsh executed the record check and the list query once each. The record
check exited zero without output. The list query wrote 25 bytes to stdout and
exited zero. Stderr was empty throughout. Zsh reaped the first child before
starting the second, then reaped the second child and exited zero.

| Observation | Seed | Cold |
| --- | ---: | ---: |
| Namespace requests | 90 | 248 |
| Namespace mutations | 78 | 0 |
| Reclaimed domains | 1 | 4 |
| Elapsed seconds | 171.40 | 45.93 |

The cold boot used the verified disk from the stopped seed. Both boots
exported and halted. OpenZFS import/export updated disk bytes during the cold
boot. [Native trial evidence](https://github.com/gonz0w/Aether/issues/17#issuecomment-7257637378).

## Inputs

Build the SDK, runtime and OpenZFS support from the pinned offline inputs in
[R1-ZSH-SOURCE.md](R1-ZSH-SOURCE.md). Use the same tools lock for the
[source-built mawk](../../userland/experiments/awk-reference/NATIVE.md) and
`r1-zsh-source.py --mawk-only`. The latter accepts the same SDK, source directory,
tools lock and fresh output directory as the hash profile and produces
`mawk-zsh.elf`. Commands below run from the repository root.

Stage six files in a fresh directory named by `assets`. Copy the matched
`mawk.elf`, `pkg-mgr/mk/state-schema.awk`, `pkg-mgr/mk/state-views.awk`, and
`check.sh`, `package.tsv`, and `database.tsv` from
`pkg-mgr/fixtures/native-bytecount-state`. Name the last file `database`.
The fixture contains the output of the package manager's host-side
`register` and database preparation for the source-built 42,904-byte Aether
bytecount and its license. The source recipes and advisory provenance labels
are preserved in the record. The guest reads that record and database from
the stopped seed disk.

## Launch and storage layout

The opt-in `native-package-mawk` kernel accepts an `AENFS010` boot envelope.
Its `AENMX011` process images and ABI32 Owner keep the package-process
layout. The `AEPA0001` reference has a 192-byte header and six contiguous
members. Each 24-byte descriptor at offset 32 identifies one member by ID,
offset and length. The remaining descriptor and header bytes must be zero.
The Owner receives this reference read-only at `0xa00000`, completely
checks the on-disk files on cold boot, and copies the revalidated ELF into
its private snapshot at `0x910000` before each child exec.

A child sends an 800-byte `AEZEX002` request. The trailing 400 bytes hold two
little-endian 64-bit counts, eight 32-byte argument slots and four 32-byte
environment slots. The checked loader installs the strings at `0x0800e240`.
Each active slot has a NUL terminator and zero padding. An unused slot is
all zero. Record and list each use eight arguments including argv[0].
The existing eager file loader commits only after validating the image,
the arguments and the caller's process state.

## Matched build and run

Build each Owner and storage engine against the same six files.

```sh
for role in mawk-seed mawk-cold; do
  python3 -B scripts/r1_openzfs_engine.py "$role" --work "$work/engine-$role" \
    --support "$support" --sdk "$sdk/stage/usr" --runtime "$runtime" \
    --toolchain "$tools" --mawk-inputs "$assets"
  python3 -B sys-init/scripts/build-r1-zsh-owner.py "$role" --work "$work/owner-$role" \
    --rustc "$rustc" --linker "$lld" --objcopy "$objcopy" --objdump "$objdump" \
    --mawk-inputs "$assets"
done
```

The ELF snapshot uses at most 272 KiB. The filesystem Owner has 192 backing
pages, a 124 KiB code ceiling and a 12 KiB stack. Only the package tool file
exec accepts eight argument slots followed by four environment slots.
The root Zsh launch retains its 272-byte record. The schema and view commands
each get a fresh snapshot of the executable from the Owner. The record reader
can open the schema and record. The list reader can open the view and database.

Stage the six assets with the matching `filesystem.elf`, `owner.bin`, and the
same `mawk-zsh.elf` as both `zsh.elf` and `helper.elf` in each role's input
directory. Review the measured role fits, final artifact hashes and envelope
lock before preparing the two images.

```sh
for role in mawk-seed mawk-cold; do
  python3 -B sys-init/scripts/build-persistent-zsh.py "$role" "$work/image-$role" \
    --source-inputs "$work/inputs-$role" --zig "$zig" --rustc "$rustc" --xorriso "$xorriso"
done
```

After review, run `sys-init/scripts/run-mawk-leaf.py seed` with the fresh
session directory, `--fixture`, `--image`, `--image-report-sha256`, `--qemu`
and `--firmware`. Proceed to `cold` with the same session and its own checked
image/report after the seed has exported and stopped. The runner binds the
disk and immutable inputs to the seed receipt. The seed uses 78 mutations
for the 270,264-byte tool. Both roles have a 256-request limit.
