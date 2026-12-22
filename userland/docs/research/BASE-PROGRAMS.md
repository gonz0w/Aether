# Base shell and utility providers

Use these vanilla upstream providers for development under
[issue 446](https://github.com/gonz0w/Aether/issues/446). The UL-064 groups
retain their original acceptance cases. Selection does not install commands,
authorize patches or qualify a release. Keep the
[R1 source restrictions](../../../sys-init/docs/R1-SOURCE-REVIEW.md) and
[native compatibility requirements](../compatibility/README.md).

## Shell entry points

Use the [Zsh 5.9.2 source](../ZSH-CONSUMER.md) for three distinct roles.
Keep the earlier dash experiment as comparison evidence only.

- Start normal interactive sessions as `zsh`. Qualify editing, completion,
  interrupts, job control and terminal restoration on the granted console.
- Start scripts as non-login, noninteractive `sh`. Preserve the basename
  `sh` in argv[0] for both bare `sh` and `/bin/sh`. An alias or a later
  emulation switch is too late for startup. Clear ENV and CDPATH, set a
  controlled PATH and exclude privilege transitions and interactive setup.
  Check shebangs, file arguments, stdin and `-c`. Verify scripts can assign
  `status` and read into `path` without changing PATH or losing a failure.
- Start rescue as interactive, non-login `sh` with ENV unset. Require a
  cold start without a home directory, plugins, network, installed packages
  or writable startup files. Check EOF, disconnect, restart and restoration
  after an interrupted terminal change.

## Command matrix

For the first rescue console and file repair, retain BP-01 through BP-21,
BP-23 through BP-29 and BP-34 through BP-35 (32 names). Measure the full
dependency set before assembly. Add every command needed by any extra
recovery workflow, including cut for manifest processing.

Check BP-02 through BP-06 both as shell builtins and by explicit external
path. Start Toybox 0.8.14 from an empty configuration. Expose just the 18
external names below plus `stat` for packages. Verify `[` with TEST_GLUE, reject
unselected aliases such as `:` and `[[`, and keep privileged applets out.
Stage individual GNU programs only. Reject duplicate command bindings.
The [UL-065 reference results](../../experiments/toybox-reference/README.md)
cover only a subset and do not qualify these choices on Aether.

Prerequisite labels: **IO** = general libc streams/errors; **PATH** = delegated
namespace, cwd and metadata; **PROC** = execution, inheritance and collection;
**PIPE** = pipes and signals; **TTY** = termios and session authority. Current
bounded probes do not satisfy these labels in full. Test all failures in an owned
scratch namespace and preserve upstream statuses and output contracts.

| ID | Command | Development provider | First required behavior and denial/control | Prerequisites |
| --- | --- | --- | --- | --- |
| BP-01 | sh | Zsh in sh mode | Existing shell cases plus ENOEXEC fallback, FD >=10, failed redirection cleanup | IO PATH PROC PIPE |
| BP-02 | printf | Zsh builtin; external Toybox | Literal format, escapes, empty arguments; output failure cannot succeed | IO PROC |
| BP-03 | test, [ | Zsh builtin; external Toybox | String/integer/file tests, false versus syntax failure, closing bracket | PATH PROC |
| BP-04 | true, false | Zsh builtin; external Toybox | Exact success/failure status through direct external execution | PROC |
| BP-05 | echo | Zsh builtin; external Toybox | Basic text only in owned scripts; prefer printf for escapes/options | IO PROC |
| BP-06 | pwd | Zsh builtin; external Toybox | Logical/physical cwd and unavailable directory handling | PATH PROC |
| BP-07 | cat | Toybox | Binary/empty/multiple input, partial writes; read error and broken output | IO PATH PROC |
| BP-08 | wc | Toybox | Byte/line counts, missing final newline, empty input; read failure | IO PATH PROC |
| BP-09 | head | Toybox | Selected line/byte limit, empty input; early reader exit with no writer leak | IO PATH PROC PIPE |
| BP-10 | tail | GNU coreutils | Last lines/bytes and nonseekable input; missing file. Follow mode is a later option. | IO PATH PROC PIPE |
| BP-11 | grep | GNU grep | Basic/extended/fixed matching, no match versus error, invalid pattern | IO PATH PROC |
| BP-12 | sed | GNU sed | Substitution/address/script file, invalid expression and write failure | IO PATH PROC |
| BP-13 | sort | GNU coreutils | C-locale tab-separated keys, duplicates; temporary-storage exhaustion | IO PATH PROC |
| BP-14 | ls | GNU coreutils | Directory entries and metadata; denied traversal and hostile filename display | IO PATH PROC |
| BP-15 | cp | GNU coreutils | Exact bytes, mode policy and partial-copy failure; symlink/destination races | IO PATH PROC |
| BP-16 | mv | GNU coreutils | Same-filesystem rename; explicit cross-filesystem failure/copy behavior | PATH PROC |
| BP-17 | rm | GNU coreutils | File removal, missing file, denied parent; recursive link boundaries | PATH PROC |
| BP-18 | mkdir | Toybox | Creation, parents, umask, existing nondirectory and denied parent | PATH PROC |
| BP-19 | rmdir | Toybox | Empty directory only; nonempty/denied removal preserves entries | PATH PROC |
| BP-20 | chmod | GNU coreutils | Numeric/symbolic modes, umask interaction; metadata never grants native authority | PATH PROC |
| BP-21 | ln | Toybox | Hard/symbolic links; existing destination, denied source and link escape | PATH PROC |
| BP-22 | env | Toybox | Controlled environment and execution; missing/non-executable command | PROC PATH |
| BP-23 | find | GNU findutils | Type/link predicates, grouping and traversal; inaccessible subtree and link cycle | PATH PROC |
| BP-24 | awk | mawk | Actual pkg-mgr scripts, tab fields, arrays, regex, numeric values, stderr path and malformed input | IO PATH PROC PIPE |
| BP-25 | stty | GNU coreutils | Read/save/restore modes; failed request reports error, partial state change measured and explicitly recovered; stale/denied control | TTY IO PROC |
| BP-26 | tr | GNU coreutils | C-locale deletion/classes, squeeze, binary bytes; output failure | IO PROC |
| BP-27 | basename | Toybox | Suffix removal, trailing slashes, empty input and operand boundaries | IO PROC |
| BP-28 | dirname | Toybox | Root, relative and repeated separators; no filesystem lookup implied | IO PROC |
| BP-29 | cmp | GNU diffutils | Equal/different/truncated input versus I/O error | IO PATH PROC |
| BP-30 | cut | GNU coreutils | Byte/field selection, delimiters and missing delimiters; invalid range | IO PROC |
| BP-31 | uniq | GNU coreutils | Adjacent duplicates/counts, empty input; output error | IO PROC |
| BP-32 | tee | GNU coreutils | Multiple outputs and selected append behavior; one destination fails | IO PATH PROC PIPE |
| BP-33 | touch | Toybox | Create/update times; missing authority and timestamp policy | PATH PROC |
| BP-34 | mktemp | Toybox | Exclusive private creation, collision and unsafe template rejection | PATH PROC |
| BP-35 | sha256sum | GNU coreutils | Published known-answer vectors, missing/corrupt file; digest is not signer trust | IO PATH PROC |
| BP-36 | ps | Provider deferred until process observation contract | Granted process view, stale/foreign identity denial; no procfs assumption | PROC |
| BP-37 | kill | Zsh builtin, external deferred | Correct signal delivery and target denial, not merely command return status | PROC PIPE |
| BP-38 | expr | GNU coreutils if a script needs it | Numeric/string/operator boundaries and false/error distinction | IO PROC |
| BP-39 | diff | GNU diffutils for development | Same/different/error status; no unsupported algorithm/option claim | IO PATH PROC |

Zsh also supplies cd, read, getopts, command, exec, export, readonly, set, unset,
shift, trap, wait and other shell state operations. They belong to the shell's
acceptance suite, not standalone rewrites. Grammar keywords are not external
packages. Job-control builtins in a compiled table do not establish TTY support.

## Why separate awk and terminal reviews

One True Awk is a portable C candidate with an upstream regression suite. Its
current source also has UTF-8 semantics and a best-effort maintenance policy;
review code-point versus byte behavior under our locale scope. Building it involves
a parser generator and a host table generator, which need their own pinned build
identities. Do not call it selected or more secure based on size or provenance
alone. [Upstream documentation](https://github.com/onetrueawk/awk).

Compare it with [mawk](https://invisible-island.net/mawk/) and gawk using the same
actual scripts, dependency review and failure cases. Keep Toybox awk outside this
first comparison because of its upstream pending status. No custom awk is planned.

GNU coreutils supplies documented tr and stty behavior. Its stty requires a POSIX
terminal interface, so importing it cannot implement our terminal service. Evaluate
only required programs and their closure; a source package choice need not mean
shipping every binary. [GNU command reference](https://www.gnu.org/software/coreutils/manual/coreutils.html),
[stty interface](https://www.gnu.org/software/coreutils/manual/html_node/stty-invocation.html).

BusyBox remains a viable comparison candidate, with its upstream licensing and
source-delivery obligations retained. No GPL provider is rejected just for being
GPL. [Upstream licensing](https://busybox.net/license.html).
Uutils remains deferred until a viable Aether Rust standard-library target exists;
its supported-platform matrix does not establish Aether support.
[Upstream platform matrix](https://uutils.org/coreutils/docs/platforms.html).

## Package workflows and privilege boundary

Use GNU coreutils for numeric `id -u` without account lookup and for
`uname` when host identity is needed. Use Toybox `stat -c '%a'` for
ordinary file modes. Require the same checks in rescue if import is
enabled there. Fail closed on unknown ownership or ACL state. Keep the
[closed bytecount import](../../../pkg-mgr/docs/NATIVE-PACKAGE-PREREQUISITES.md#selected-local-bundle-tool-closure)
and its existing adapters separate. Its applet list and measured results
apply only to that workload.

Use the GNU providers for operations where the caller must distinguish
a complete result from a partial read, failed traversal or write error.
For example, require grep to distinguish no match from a read failure
and find to report failed batched commands. Verify that the caller also
propagates the error. Test the selected versions against the matrix before
changing any executable binding.

The pkg-mgr development workflow requires GNU-compatible make and a SHA-256 tool. Its
inspected mk scripts already use awk, tr, sed, sort, cmp, find and mktemp. In
particular, awk diagnostics use `/dev/stderr`, and index checks require tab-key
sorting under LC_ALL=C. These are concrete compatibility cases, not an exhaustive
command trace. A target port must provide or explicitly adapt the stderr path;
never give awk an ambient device namespace merely to satisfy that spelling.
[Historical inspection inputs](base-programs/review.json).

Keep host build tools separate from the boot payload. GNU make, archive/extraction,
patch, compiler and signature-tool needs require an exact pkg-mgr workflow audit
before any target inclusion. Do not replace its recipes or trust verification here.
Keep digest checks separate from signature, key and freshness policy.

Exclude network services and Toybox init, login and shell. A multicall binary
must receive only the grants needed for its admitted command. Its shared executable hash and argv[0] do not independently authorize
another applet; the launch owner must bind the command identity and grants together.
Whether packaging uses multicall links or separate executables remains a measured
build/authority decision. Do not change the broker contract in this research slice.

## Ordered acceptance work

1. UL-065 completed the initial reference slice; see the results above. Its scope
   was to pin and inspect Toybox candidate source, licenses, build helpers and
   selected config. Start with cat, wc and external printf/test/true/false. Build
   offline with pinned Clang/musl, inspect imports and run upstream plus independent
   Linux-reference cases. Record counts, omissions, exact exits and failure controls.
2. UL-066: pin awk comparison inputs and run actual package-script witnesses with
   a frozen locale/environment. Review GNU tr/stty and BusyBox source/closure before
   choosing versions. Retain maintenance, security-fix and provenance findings.
3. Extend per-command option and native-interface inventories. Add PATH/text programs
   only when their real prerequisites are available; UL-063 still precedes UL-058
   native harness edits. Use the existing shell-case IDs for pipelines and cleanup.
4. UL-005/012/016: hand exact artifacts, command paths, modes, links, dependency and
   license manifests, source trust, manuals and tests to packaging/assembly owners.
   Only exercised target commands can become supported base members.

UL-011 build, security and compatibility review remains necessary for each
new binding. Preserve existing command grants and release pins.

## Bounded provider review — 2026-09-07

[UL-066 review packet](../quality/PROVIDER-REVIEW.md) consolidates provisional mawk
and GNU tr/stty recommendations, BusyBox comparisons and exact reference coverage.
That comparison did not exercise native commands. Failed stty operations
can partially change state. BP-25 requires both reporting and recovery.
