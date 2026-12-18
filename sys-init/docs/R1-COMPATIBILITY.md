# What works on the frozen R1 image

This is the compatibility record for the **internal, offline**
`development-cc-terminal` image as of 2026-12-18. Distribution is blocked.
Use [the frozen outputs](R1-CANDIDATE.md#frozen-outputs) to identify the
ISO. Building current `main` or selecting another development profile
changes the evidence you need.

## Boot environment

| Component | Configuration exercised |
| --- | --- |
| Machine | QEMU 11.1.1, `pc-q35-11.1`, TCG, one x86-64 `qemu64` CPU, 256 MiB RAM |
| Boot | CD-ROM ISO under [pinned EDK II firmware](../../boot/dependencies.json), read-only code and fresh writable variables per boot |
| Console | Serial standard I/O, framed input, no graphical display or monitor |
| Time and randomness | UTC real-time clock with VM clock progression and legacy virtio RNG |
| Storage | One private raw disk, 1 GiB OpenZFS region with a 4 KiB guard at each end, legacy virtio block, writeback cache |
| Connectivity | No network adapter, host filesystem mount or external package disk |

See the [machine command](../scripts/run-persistent-zsh.py) and the
[combined launcher's](../scripts/run-development.py) RTC selection.
There is no physical hardware, SMP, graphical desktop or installed-system
qualification for this ISO. The restart experiments use separate images.

## Applications and interfaces

The observations below come from the named guest runs. The limits
describe this profile. A limit alone does not demonstrate enforcement
at every boundary.

| Surface | Observed on this ISO | Limits |
| --- | --- | --- |
| Zsh 5.9.2 | [Serial sessions](https://github.com/gonz0w/Aether/issues/388#issuecomment-7841259159) used redirection, command substitution, foreground input and Ctrl-C. An interrupted two-stage pipeline returned 130. A rejected second stage returned 127. | Foreground pipeline tools are bytecount 0.1 and Toybox wc 0.8.15. No general background job control, grep or cut in this profile. |
| Native build | [Make and compiler](https://github.com/gonz0w/Aether/issues/384#issuecomment-7839516656) built a program returning 42, skipped an unchanged target and rebuilt it to return 43. The [freq project](../examples/freq) compiled separate objects and a static archive. | GNU Make 4.4.1, pinned TinyCC bootstrap, explicit inputs and outputs. Use the [compiler contract](DEVELOPMENT-IMAGE.md#compiler-and-runner-contract) for headers, library calls and size limits. No general Unix build environment. |
| C and file I/O | A [separate native reader](../tests/recovery-files.c) opened two named files, checked their bytes and EOF and closed them after interrupted import, installation and cold boot. | Only explicitly granted file names and inherited streams. The [headers](../../userland/experiments/filesystem-service/development-cc-headers.h) and [runner exports](../../userland/experiments/filesystem-service/development-cc-exports.def) define a subset. No POSIX certification or general Linux binary compatibility. |
| Home program runner | [aether-run](https://github.com/gonz0w/Aether/issues/390#issuecomment-7842031078) preserved arguments, redirected input, output and child statuses 23 and 126. Invalid usage returned 64. Missing and malformed programs returned 2. | Explicit flat home name, checked snapshot, no PATH search or package selection. A real child can return 126. Check output and process evidence before diagnosing launch failure. |
| Local packages | [freq and bc](https://github.com/gonz0w/Aether/issues/388#issuecomment-7841259159) built, installed, listed, verified and ran after cold reopen. Duplicate and reserved names were refused. | Local ALP1 records contain one checked program each. Up to eight share the package directory with embedded and staging files. Use `pkg run NAME`. Installation grants no service activation. |

## Which state can be reused?

| Starting point | Next operation and observed boundary |
| --- | --- |
| New development pool | Start with the [pinned fixture](DEVELOPMENT-IMAGE.md#compiler-and-foreground-tools-on-one-image). [Blank media](https://github.com/gonz0w/Aether/issues/392#issuecomment-7842203362) and [four missing label configurations](https://github.com/gonz0w/Aether/issues/396#issuecomment-7848916652) both withheld Zsh and produced no reusable export. |
| Clean exit | Reopen on the same ISO with the same stopped disk, matching digest and latest confirmed export. A changed image, changed disk or newer incomplete attempt fails launcher admission. These are host checks. A hangup ends the session even if the guest reports an export. |
| Installed local program | Direct replacement is refused. [Remove the program](DEVELOPMENT-IMAGE.md#remove-a-local-program) before reinstalling. An interrupted withdrawal blocked reinstall until `pkg recover freq` completed removal. A later install and removal succeeded, and `bc` still worked. |
| Interrupted bundled Make import | The private candidate remained unpublished after two progress bytes. Verification failed and both user files matched. Follow [isolated recovery](DEVELOPMENT-IMAGE.md#recover-from-an-isolated-checkpoint) only with a known clean seed. Local removal recovery cannot finish this import. |
| Import with unknown outcome | [One install timed out](https://github.com/gonz0w/Aether/issues/396#issuecomment-7848730486). Its disk was isolated. An approved new copy from the original seed installed Make in 203 seconds and ran it after cold reopen. Both files matched again. The timing difference remains unexplained. |

There is **no qualified upgrade or migration from another version**.
Preserve the original pool if it might contain newer work. The recovery
check used separate copies with no later user edits to reconcile.
It establishes neither rollback nor repair of arbitrary corruption.
Full-storage behavior, sudden power loss, broader reliability and
[remaining release gates](https://github.com/gonz0w/Aether/issues/29)
remain open. Apply the [evidence freshness rules](../../docs/DEVELOPMENT.md#extended-testing-and-release-gates)
before relying on an earlier observation.
