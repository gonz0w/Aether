# Find and use Aether's development manuals

Start at the system repository root. Use host `mandoc` to read these
source pages offline. The development image has no installed manual
collection. The same program name can refer to two different copies.

| Task | Where to work | Reference |
| --- | --- | --- |
| Build or reopen the compiler image | Host, repository root | [Build native C](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-run-native-c) |
| Run a compiled home file | Guest Zsh, `/home` | [aether-run(1)](../userland/man/man1/aether-run.1) |
| Inspect or remove an installed program | Guest Zsh, compiler image | [pkg(1)](../userland/man/man1/pkg.1) |
| Inspect a staged host package | Host, `pkg-mgr/` | [pkg-mgr(1)](../pkg-mgr/man/pkg-mgr.1), [pkg-state(5)](../pkg-mgr/man/pkg-state.5), [pkg-binary(5)](../pkg-mgr/man/pkg-binary.5) |
| Check contributor inputs | Host, `userland/` | [aether-userland-quality(1)](../userland/man/man1/aether-userland-quality.1) |
| Find a builder or test harness | Host, `sys-init/` | [sys-init-checks(1)](../sys-init/docs/man/sys-init-checks.1), [developer manual list](../sys-init/docs/documentation-inventory.json) |

## Look up a section offline

For a single page, run `mandoc -Tutf8 userland/man/man1/pkg.1`.
To follow section references with host `man`, stage just the text pages
in a temporary directory. Use a POSIX shell on the build host with
`mktemp`, `man` and `mandoc`. Run one block at a time and stop on error.

```sh
pages=$(mktemp -d) &&
mkdir "$pages/man1" "$pages/man5" &&
cp userland/man/man1/*.1 sys-init/docs/man/*.1 pkg-mgr/man/*.1 "$pages/man1/" &&
cp pkg-mgr/man/*.5 "$pages/man5/"
```

```sh
man -M "$pages" -w 1 pkg
man -M "$pages" 1 pkg
man -M "$pages" 5 pkg-state
```

Expect a path ending in `man1/pkg.1`, then the guest command and host
record format respectively. Press `q` to leave a pager. Looking up
`man -M "$pages" -w 5 pkg` should fail. If the positive lookup fails,
check the path and section and use direct rendering. Never change the
system manual tree. When finished, remove only this temporary collection
in the same shell, after confirming the path is the one you created.

```sh
printf '%s\n' "$pages"
```

```sh
rm -r -- "${pages:?}"
unset pages
```

## Try a local installation

Use a new disposable [compiler session](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-run-native-c).
Choose `--with-cc` for the build and every boot. The default image can
import embedded packages but cannot run this example. At the guest prompt
in `/home`, check that the example names are unused. Redirection can
truncate an existing file. Stop on an unexpected result.

```zsh
print 'int main(void){return 42;}' > demo.c
/bin/cc demo.c -o demo
aether-run demo
print $?
pkg install demo
pkg verify demo
exit 0
```

Expect status 42, then successful installation and verification.
Wait for export, cleanup, halt and a successful host launcher exit.
Reopen the same session with the same ISO and omit `--fixture`.
The manual compiler session allows 900 seconds including a stop reserve.
Exit early. Automated checks retain the 330-second workload limit.

```zsh
pkg list
pkg run demo
print $?
```

Expect `demo local` and 42. To **permanently delete only this installation**,
run the next block. Verification should fail. The home copy should return 42.

```zsh
pkg remove demo
pkg verify demo
print $?
aether-run demo
print $?
```

If removal was interrupted but shutdown and export were confirmed, inspect
`pkg list` after reopening. Only for `demo pending`, use `pkg recover demo`
to **finish deletion**. It cannot undo removal. An absent name gives no
confirmation of an earlier operation. If the state conflicts or shutdown
was uncertain, preserve the disk and stop. See [recovery limits](../sys-init/docs/DEVELOPMENT-IMAGE.md#remove-a-local-program).

After a successful check, remove only the example files you created with
`rm demo demo.c`, then run `exit 0` and wait for confirmed shutdown.
The native [freq and bc case](https://github.com/gonz0w/Aether/issues/379#issuecomment-7826837625)
exercised the longer workflow. The short example above is for practice.

## Check the implementation behind a page

The following inventory selects the implementation at public revision
[`852836553fba`](https://github.com/gonz0w/Aether/commit/852836553fba4410e55326a0faac6b1e1c6d321c).
Paths refer to that revision. Subsequent manual edits do not change the
executables. The case names below identify what to inspect or rerun when
the implementation changes. A case name alone supplies no result.

| Surface and owner | Implementation | Cases and expected behavior |
| --- | --- | --- |
| Image and session, sys-init | [builder](../sys-init/scripts/build-development.py), [launcher](../sys-init/scripts/run-development.py), [serial capture](../sys-init/scripts/persistent_zsh_serial.py) | [Session checks](../sys-init/tests/test_development_sessions.py) distinguish manual compiler deadlines, failed startup and confirmed cleanup. [Runner continuity](../sys-init/tests/test_development_runner.py) rejects changed media or a missing clean stop. |
| Separate serial service plan, sys-init | [schema and validation](../sys-init/scripts/serial_boot.py), [example](../sys-init/examples/serial-boot.json) | [Plan controls](../sys-init/tests/test_serial_boot.py) cover 0 or 2 replacements, bad types, duplicate fields and changed binaries. This [build-time option](../sys-init/docs/DEVELOPMENT-IMAGE.md#configure-the-serial-services) is separate from the compiler profile. |
| Home runner, userland | [argument parser](../userland/experiments/command-runner/runner-parse.c), [Zsh builtin](../userland/experiments/filesystem-service/development-public-runner.c) | [Runner checks](../sys-init/tests/test_development_runner.py) bind output and child status to admission and reclamation. Read the [process contract](../userland/docs/AETHER-RUN.md#compiler-development-image) for ownership and uncertain results. |
| Local packages, pkg-mgr and userland | [Zsh commands](../userland/experiments/filesystem-service/development-cc.zshrc), [names](../pkg-mgr/development_name.rs), [ALP1 record](../pkg-mgr/development_local.rs), [storage policy](../userland/experiments/filesystem-service/development-engine-policy.rs) | [Shell controls](../sys-init/tests/test_development_cc_builder.py) require both removal receipts. [Local stages](../sys-init/tests/test_development_cc.py) cover install, rejection, cold execution, withdrawal, recovery and absence. [Readback](../sys-init/tests/test_package_readback.py) rejects incomplete exports. |
| Host private root, pkg-mgr | [dispatcher](../pkg-mgr/bin/pkg-mgr), [state](../pkg-mgr/mk/state.sh), [bundles](../pkg-mgr/mk/binary.sh), [replacement](../pkg-mgr/mk/replacement.sh) | [Command routing](../pkg-mgr/tests/cli-dispatch.py), [populated state](../pkg-mgr/tests/cli-populated.py) and [transaction receipts](../pkg-mgr/tests/cli-receipt.py). Use the [private-root guide](../pkg-mgr/docs/CLI.md) for fixtures. |
| Contributor quality, userland | [checker](../userland/docs/quality/check.py), [case IDs](../userland/docs/quality/quality-command.json) | Help and version return 0. Bad usage returns 64. [Pin rejection](../userland/docs/quality/test-check.py) uses private temporary files. Both ordinary and release checks stop at the absent private draft pin in the public checkout. |
| Contributor checks, sys-init | [21 source mappings](../sys-init/docs/documentation-inventory.json), [aggregate](../sys-init/scripts/check-all.py) | [Current selection](../sys-init/tests/test_harness_current_selection.py) skips historical native replay only. Three private wrapper sources are absent. Their retained hashes are historical. |

Run these focused host controls without a guest or private disk.

```sh
PYTHONPATH=sys-init/tests python3 -B -m unittest \
  sys-init/tests/test_harness_current_selection.py \
  sys-init/tests/test_serial_boot.py sys-init/tests/test_development_sessions.py \
  sys-init/tests/test_development_runner.py sys-init/tests/test_package_readback.py
python3 -B userland/docs/quality/test-check.py
(cd pkg-mgr && python3 -B tests/cli-dispatch.py)
```

The unit tests should report success and the dispatch check should exit
zero. A missing required tool or [private input](PUBLIC-SOURCE.md) blocks
its check. Keep the first diagnostic and any failure receipts.
These cases cover the selected development workflows. They exclude
third-party commands, internal wire formats, historical evidence replay
and release qualification. [GitHub Issues](WORK-INDEX.md) own follow-up
work. Human reader review and installed Aether lookup remain separate.
