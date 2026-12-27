# Private standards material

The owner excluded standards content from the public source snapshot on
2026-10-25. This route is retained for existing references; the original local
material remains private.

See the [public source boundary](PUBLIC-SOURCE.md) for available checks and the
private-input prerequisites. This notice does not replace or relax a standard,
qualify a historical experiment, or make missing evidence available.


The [serial service plan](../sys-init/docs/DEVELOPMENT-IMAGE.md#configure-the-serial-services)
uses append-only ASCII status from sys-init. The launcher sends operational
summaries and incomplete-session warnings to stderr. Existing machine rows
and prompts remain unchanged. Human sentences are for the operator only.
Keep the builder and runner's internal argparse conventions below.

The [filesystem replacement check](../sys-init/docs/DEVELOPMENT-IMAGE.md#bounded-filesystem-replacement)
adds private ASCII restart, start and refusal records. The rows distinguish
unconfirmed cleanup from exhausted retries and report the number used.
They are confined to the scripted image and use the same internal CLI
exceptions as the admission check below.

The [filesystem admission check](../sys-init/docs/DEVELOPMENT-IMAGE.md#filesystem-failure-before-shell-admission)
keeps the original private UART failure row. Optional plain ASCII
`FS RECLAIMED` and `FS UNCERTAIN` records describe cleanup only. The
`AETHER FS STOP` marker is exclusive to a scripted test image. Retain the
existing internal builder and runner conventions, including argparse exit 2
and no separate version flag. The interactive prompt is unchanged.

The [local program commands](../sys-init/docs/DEVELOPMENT-IMAGE.md#remove-a-local-program)
use the existing plain ASCII package listing and success output. Usage,
failed opens and unconfirmed cleanup diagnostics go to stderr. The developer
readback option retains the private argparse and UART conventions below.

The [private removal trial](../sys-init/docs/PACKAGE-IMPORT-FIT.md#sealed-removal)
uses plain ASCII results and escaped errors on stderr. An unconfirmed guest
result warns that publication and cleanup are unknown. Keep the existing
internal builder and runner argument conventions, including argparse usage
exit 2 and no standalone version flag. The private UART record follows
export and reclaim. Ordinary shell prompts and boot markers are unchanged.

The [private session package check](../pkg-mgr/docs/SESSION-PACKAGE.md)
emits one TSV verification row on success and plain errors on stderr.
Captured tool output and local paths stay in private receipts.

The [#353 zpipe decoder](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-install-zpipe)
keeps stdout binary and sends plain ASCII diagnostics to stderr. The
[SDK consumer](../userland/experiments/sdk-consumer/REBUILD-PLAN.md)
preserves the planner's TSV output and separates diagnostics on stderr.
Neither command adds styling or changes serial boot markers.

The [#350 xxd port](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-install-xxd)
writes regular hex dumps to stdout or a new file. Reverse mode sends binary
data only to a new file. Usage and errors go to stderr. The serial check
prints only text and keeps existing prompts and boot records.

The [#348 comm port](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-install-comm)
preserves the upstream tab-separated stdout format and writes plain text
to each selected output in split mode. Errors and usage go to stderr.
The package usage line names the optional read and create lists. Existing
serial prompts and boot records stay unchanged.

The [#345 puff port](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-install-puff)
retains upstream diagnostics on stderr and binary output on stdout. The
example redirects output to a file and prints only known ASCII results.
The package usage line includes the optional read grant. The prompt and
boot records are unchanged.

The [#343 bin-writer port](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-install-bin-writer)
preserves upstream binary stdout. The checks redirect bytes into files
and print ASCII results on the serial console. Existing boot markers stay intact.

The [#340 project example](../sys-init/docs/DEVELOPMENT-IMAGE.md#build-a-project)
uses plain ASCII data on stdout and existing Zsh diagnostics on stderr.
The new serial checks retain the existing machine records and prompt.

The [#318 compiler image](../sys-init/docs/DEVELOPMENT-IMAGE.md#install-a-local-program)
uses plain ASCII package results on stdout and diagnostics on stderr.
The word-count example writes its data to stdout and usage to stderr.
The local check labels are internal serial assertions. Existing boot and
emergency output stays unchanged. This does not qualify a release renderer.

Issue137 uses the selected fixed ASCII `AETHER-ZSH> ` prompt as an experiment
label and exact oracle. Upstream Zsh presentation stays upstream; no cosmetic
fork, palette migration or renderer-conformance claim follows. Its checked
startup controls TERMINFO/PS1 and preserves the existing four kernel environment
slots. Existing native emergency/test markers remain unchanged. Private offline
fit/frontend recipes expose plain ASCII/JSON under their documented internal exit
contracts; they do not qualify an installed CLI or start a guest implicitly.

The selected issue137 diagnostic adds the exact ASCII49-byte Owner row documented
in [Zsh filesystem integration](../userland/docs/ZSH-FILESYSTEM.md#fixed-diagnostic-observation).
It is an internal machine record with explicit leading/trailing LF, preserving
all existing boot/emergency markers and upstream terminal bytes. This scoped
exception adds no renderer/theme conformance claim. Revisit before installed
presentation or release qualification. Private image preparation uses stdout JSON
and0/1 results, with no guest launch; native execution remains explicit.

The existing issue137 `native-zsh-terminfo` selection omits routine successful
channel-wait park/wake and clock park/normal-expiration diagnostics to preserve
space for actual terminal output within the unchanged64KiB capture. Wait state,
return values and scheduling remain unchanged. Nonzero channel completions,
emergency/lifecycle/final markers and application bytes remain exact; other
profiles retain their traces. This is a scoped diagnostic-presentation change,
not readiness, renderer conformance or a resource exception.


Issue145 adds the exact ASCII v3 Owner row documented in the
[fixed home-write contract](../userland/docs/ZSH-FILESYSTEM.md#selected-fixed-home-write).
It is an internal machine observation with leading/trailing LF, actual request
count, completed write/close facts and checked cleanup. Old v1/v2 rows, emergency
markers, upstream Zsh presentation and the fixed prompt remain unchanged. Private
`--home-write` selections preserve existing plain ASCII/JSON and exit contracts;
pure rendering and image preparation do not launch a guest or claim persistence.
This scoped machine-record exception adds no renderer/theme conformance claim.

## Cold-reopen host checker —2026-11-04

The internal `userland/experiments/filesystem-service/check-home-cold-reopen.py`
uses ASCII help/version and versioned JSON results on stdout, with escaped
diagnostics on stderr. Exit0 means its selected host checks passed,1 a check
failed (including tool/setup failures),2 the retained private manifest cannot be
loaded, and64 invalid usage.
`--inputs PATH` explicitly selects the retained build-input manifest; the public
checkout does not contain that private evidence. Help/version launch no tests.
The checker uses no styling, animation or theme dependency and changes no native
marker/palette/renderer behavior. Host checks do not establish cold execution,
login, native readiness or renderer conformance. Issue150 owns its actual gates.

The issue152 cold idle/exit diagnostic has a v5 Owner row for the verified
no-child path. It records the request count, no child, successful unused-helper
close and restored mode. The settled helper retains its v4 row. The private
fixed-input qualifier records staged input and idle timing in its JSON evidence
and keeps the existing UART markers, capture limit and output conventions.

The issue154 local serial session uses the existing VT100 terminal and v5/v4
Owner diagnostics. Its private supervisor prints a shell-quoted local attachment
command to stderr, monitors the original processes and writes final JSON to
stdout. The foreground display disables Screen host command escapes. The
operator exits Zsh with `exit 0`; timeout, detach and unknown cleanup are
reported as failures. Existing capture and emergency diagnostic conventions apply.

Issue18's closed import profile can emit one bounded plain ASCII mmap ENOMEM
row from native engine slot0, as specified in [native memory](NATIVE-MEMORY.md).
It reports numeric request and free-slot counts plus a fixed cause name before
mapping effects. Other profiles and successful operations remain silent. This
internal failure observation preserves all existing boot/emergency markers and
adds no renderer or release-conformance claim.

On a package-import engine mmap refusal, the existing numeric observation
channel can also report ARC page counts. The import Owner can include the last
counted namespace opcode in its existing optional failure row on dispatch EIO.
These internal records use the current serial format and output budgets.

Phase4 dispatch EIO can use that same optional16-byte slot for the raw numeric
RemoveDirectory reply observation specified in
[the import fit guide](../sys-init/docs/PACKAGE-IMPORT-FIT.md). It retains plain
ASCII, existing boot markers, failure/output budgets and mandatory cleanup.
This internal diagnostic adds no installed presentation or conformance claim.

The [serial installer experiment](NATIVE-INSTALLER.md) uses plain ASCII,
single keys and textual status on a 32-column console. The guest has a
single output channel, so menu results and the blocked inventory status
share the same serial stream with existing kernel lifecycle records.
The host checks the exact experiment transcript and keeps separate QEMU
diagnostics. This exception ends when a general terminal client replaces
the fixed menu. No theme or full renderer conformance is claimed.

The internal personal VM `budget` command emits a host sizing report as
JSON on stdout. It uses the existing plain launcher diagnostics on stderr
and does not open media or change the guest console.
