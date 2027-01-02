# Personal Aether VM

Create one private development disk, use graphical Zsh, and reopen the
same disk. This preview boots an x86_64 UEFI guest from a retained
read-only system ISO with a writable OpenZFS data disk. The installer
runs only during creation. By default no physical disk, network adapter, host
clipboard service or TCP listener is attached. The tested profile is one
CPU, 512 MiB RAM, an 800×600 framebuffer and two graphical terminals.
For larger systems, [check workstation sizing](#check-workstation-sizing-on-the-host).

## Offline R1 package check

Use the [interactive Slate inputs](NATIVE-DESKTOP.md#offline-interactive-slate)
and the preparation steps below. Omit both network options. Keep the seed
and cold ISOs together with their matching kit. The seed provisions a fresh
private disk. The cold ISO opens that same disk after a clean export.

After the graphical compiler check below, return with Ctrl+] to serial Zsh.
With a closed program named `new` in home, run each command separately.

```sh
print cobalt > note
pkg install new
pkg list
pkg verify new
pkg run new < note
print $?
pkg remove new
pkg list
```

Expect `new local` only while installed, `COK` and status 6 from the
installed program, and no pending entry after removal. Only this offline
profile supports this serial `pkg run` check. Pass one installed name
per invocation and redirect home input. No extra arguments or file
grants are accepted. Leave the home program in place. Exit cleanly
and reopen the same disk. Check
`pkg list` again, expect `pkg verify new` to return 1 and
`pkg run new < note` to return 126 or 127 without printing `COK`.
Verify the unrelated package and home file before the final clean exit.

### If a local install reports no space

In offline serial Zsh, run `print $?` immediately after the failed
`pkg install`, then run `pkg list`. The [installed trial](DESKTOP-AUDIT.md#offline-installed-capacity-result)
returned status 1 for the ninth local program. All eight originals
survived a clean exit and reopen.

Count rows marked `local` or `pending`. Together they use up to eight
slots. The catalog package bytecount uses none. A separate limit of
16 package directory entries can also block an install. The listing
may omit hidden files, so the error alone cannot tell you which limit
you reached or how much space remains on disk.

- If the list shows eight `local` rows and the new name is absent,
  choose a program you no longer need. For example, run `pkg remove new`
  only if you intend to delete the installed copy of `new`. Its home
  file stays in place. Require status 0 and confirm the name is absent
  with `pkg list` before installing the replacement. Verify it with
  `pkg verify` followed by its name. Check the list after a clean reopen.
- If listing fails, a removal is pending, the count is lower than eight
  or the result is uncertain, stop and preserve the disk. Follow
  [Recovery and limits](#recovery-and-limits) before further changes.

Ordinary home files have a separate 65,536-byte limit. Removing a
package cannot make a single file larger. The offline trial verified
the entire file after the guest refused one more byte and after reboot.

## Installed capacity check

Run the host controls from the public checkout with
`python3 -B tests/test_desktop_capacity.py`. These tests never boot a VM.
The [workload](../scripts/desktop_capacity.py) targets the
[audited offline kit](DESKTOP-AUDIT.md#audited-offline-iso) at
`78acb510`. Keep the controller separate from that frozen checkout.
Require review and execution approval before using one new disposable
installation and five cold serial sessions. Use the original 1,500-second
installer bound and 180 seconds per session within the existing
2,220-second aggregate. Keep networking off.
Stop on any failure and retain the evidence.

Feed each line from `commands(stage, quoted_source, READ_CLOCK)` after
the serial prompt. Use the source quoting and clock command from
[run-development.py](../sys-init/scripts/run-development.py).
Check the first response with `boot_time(raw, elapsed)` using monotonic
seconds since starting this open. The personal launcher starts its RTC
at 2026-10-06 12:34:00 UTC on each open. Guest timestamps can repeat.
Use disk identity, generation and export hashes to establish continuity.
Check the command results before sending `exit 0`. Validate the complete
UART with `session(raw, stage)`. Require the launcher's clean stop and
one new export on the same disk before continuing. Keep the kit, device
and inode fixed. Match each prior export digest and generation.

| Stage | Expected state |
| --- | --- |
| seed | List an empty catalog before writing. Import bytecount, save the workdir preference and note, compile and install slot1. Fill the file, reject one more byte and read it back. |
| half | Install slots 2 through 4 and run slot4. |
| full | Install slots 5 through 8. Require a no-space error for slot9, list the original eight and run slot8. |
| free | List the eight after reboot, require slot9 absent, remove slot1 and install the unchanged slot9 candidate. Run slot9. |
| cold | Require slots 2 through 9, slot1 absent, and verify and run slot9 again. |

The [probe](../sys-init/tests/desktop-capacity.c) uses the desktop's
existing redirections. Compile with `/bin/cc < check.c > slot1`.
With the exact note as input and a new ordinary output file, the installed
probe writes sixteen distinct 4 KiB blocks, flushes, then requires the
one-byte write to fail. With the saved file as input it checks each byte
and exact EOF before printing `EXACT`. Check bytecount, the note and
the prompt preference on every boot. This exercises serial Zsh on the
desktop image. It does not start FVWM or exercise the network profile.

Check directory headroom separately. The reviewed desktop seed tree
must contain no top-level pkg or home paths. On the fresh fixture the
[bootstrap](../userland/experiments/filesystem-service/native-development.rs)
creates those directories if absent. Bytecount and eight completed
local snapshots account for nine package files. Each successful stage
renames its temporary file into place. Moving the home program to the
next name does not alter package occupancy. Reject extra or pending
entries. This bound uses the pinned starting state and operation sequence.
The package list alone cannot prove the absence of hidden files on an
arbitrary disk. Whole-pool exhaustion remains outside the check.

## Frozen ISO baseline

Use the #574 two-terminal compiler profile with Desktop
`0a9c3b5e4b9fc9533424162dc2d556c6428a0093`. Its original tested kit was
`67a25a8afc81c96e0bf5b073626181b15c00fe58f094d27f3b49ed42aa24e2ac`
and cold ISO was
`b5f27e5a0ff2fecd0f79de5af62afd0c68e2cd32f62f02ceee6e986c4b7d79c6`.
Keep the same 130 payloads and offline flags. The refreshed supervisor
and recipe records change the image. The frozen offline input set from
the [#583 source snapshot](DESKTOP-AUDIT.md#verify-the-offline-baseline-source)
at `ee97b178` has SHA-256
`32c37593b38fdcb6bcd0c7be4c997ac617e55ae4bdfd4355f8ff8a47275c3aff`.
Its seed, system and graphical owner hashes are respectively

```text
331180de5fd060d2211e7ca3b5e8502a7e1a6415bf788a98f0f4c4e5871f8960
a2432e274cc68cce8ca51c7ac8704081b3f4907a71ef7974a0d86b54025ce610
5981414b98c9cc88988fe1731f749032eb7a56a200f74749ed641a45400d95e2
```

Preparation binds the current source tree. Compare the resulting kit
and ISO against [the integration record](https://github.com/gonz0w/Aether/issues/583)
before use. Each changed image needs its own guest evidence.

## Optional private network check

Use the [private worker selection](NETWORKING.md#installed-desktop-check)
and a separate new kit and disk. Add `--private-peer-sha256 "$peer_pin"`
to both `prepare` and `open`. Use the reviewed host tcp_peer executable
digest. The ordinary `create` still installs offline. A different or
missing selection on open fails before the VM claims the disk.

For the combined personal Slate inputs, also pass `--network-slate` to
`prepare` only. This adds `-Dnative-network-slate=true` to the cold kernel
and requires the private peer pin. From serial Zsh on a fresh disk,
write the [personal color rule](NATIVE-DESKTOP.md) before starting
Desktop. Check its focused title color, both terminals by title, the
FvwmCommand reply and graphical C build. Return to the same serial shell,
read back the file and check the package inventory before shutdown.

For a reviewed R1 persistence check, allow 1500 seconds for installation
and 180 seconds for each of two cold sessions on that disk. On the first
boot import bytecount, save the workdir prompt and Slate rule, write a
home file and create C source from graphical Zsh. After clean export,
verify the stopped disk identity and digest before opening it again.
Check the package and read the saved files before making changes. Confirm
the saved color and both prompts, display the original source, compile it
to a fresh output and run it. Check the private exchange, Ctrl+] recovery
to the original serial shell and clean export on both boots.

The private launcher selects strict optical boot to prevent network boot
fallback. Until the first `AETHER M1 PASS` marker, the launcher records
up to 16 IPv6 multicast frames from the configured NIC, each at most
1514 bytes. It sends no replies. The 180-second serial startup deadline
still applies. Malformed envelopes, excess traffic or a partial record
at handoff fail the check. The firmware phase cannot reopen.

Only the guest’s complete 128-byte frames reach the private TCP and UDP
peer. The launcher logs firmware frames and the first guest frame in hex
on standard error and escapes up to 4096 bytes of peer diagnostics.
Keep these diagnostics private. An unexpected length ends the network
check without skipping ahead to another frame.

Run `desktop` once. The first session runs a single private TCP and UDP
exchange. Look for `Private network dialogue verified` on the launcher’s
diagnostic stream. Check the three normal worker exits and clean export
separately. Leaving early can cancel the exchange and retire the desktop
for this boot. Use serial Zsh and `exit 0` to export. A clean disk alone
does not establish network success. This check provides no general socket
access to Zsh, external route, DNS or online package source.

## Reopen an existing VM

From the Aether checkout in a real terminal run

```sh
python3 -B scripts/personal_vm.py open "$HOME/aether-personal"
```

Keep this terminal open. It is the serial console and recovery path.
Wait for `AETHER-ZSH>`, then type `desktop`. Connect a local VNC viewer
that accepts Unix sockets to `$HOME/aether-personal/display.sock`.
For example, from another terminal with a Unix-socket-capable TigerVNC viewer

```sh
vncviewer "$HOME/aether-personal/display.sock"
```

The private socket grants full console access. Keep the VM directory
private. Do not forward the socket. Disconnecting the viewer leaves the VM
running. Click inside a terminal to focus it. Ctrl+Shift+minus shrinks the
focused terminal, Ctrl+Shift+W closes it and Ctrl+Shift+left drag moves it.

Use FVWM Quit to sign out normally. For emergency recovery press Ctrl+]
in the viewer or send Ctrl+] (byte 0x1d, no Return) in the serial terminal.
Disable any terminal shortcut that intercepts it. Rescue begins at the
first PTY exchange. The [interactive profile](NATIVE-DESKTOP.md#interactive-development-profile-452)
allows one more desktop launch in the same boot.

At the **serial** prompt type `exit 0`. Wait for the launcher to report
**Clean stop** and the disk digest before closing the terminal. Repeat the
same `open` command later. No build tools, seed kit or installer are used
on this path. Keep the checkout and the pinned QEMU available.

## First use

Use a clean checkout, Python 3.11 or newer on a POSIX host, the
[locked boot tools and firmware](../boot/dependencies.json), and the
private offline inputs below. The public checkout alone cannot generate
the guest payloads. Place the three reviewed development payloads and
the pinned OpenZFS archive in a trusted input directory outside the
checkout. Use fresh direct paths without symlinks, commas or newlines.
Allow space for builds and a 1 GiB sparse disk. Do not use a shared
directory. Run from the checkout root.

```sh
inputs="$HOME/aether-inputs"
kit="$HOME/aether-kit"
pin=$(python3 -B scripts/personal_vm.py prepare "$kit" \
  --seed "$inputs/seed.bin" --system "$inputs/system.bin" \
  --peer "$inputs/owner.bin" --fixture "$inputs/testpool_zstd.tar.gz" \
  --sha256 762617ef2426396b858166747084bae4506a53c2cf0bb9aac0da705148b47652) &&
python3 -B scripts/personal_vm.py create "$HOME/aether-personal" \
  --kit "$kit" --sha256 "$pin"
```

Preparation builds both boot images offline and prints the kit digest.
Creation verifies that digest, source, tools and artifacts, refuses an
existing target, and runs the bounded package writer once. Allow up to
1500 seconds for the writer. After clean stop 0, use `open` above.

### Try persistence

On first serial login run these commands once. The package import is
for the example program. The other desktop packages are already installed.

```sh
pkg import
print workdir > desktop-prompt
print harborlight > log
desktop
```

Check the working directory in both prompts. In a graphical terminal run
`/pkg/bytecount --decimal<log`. Expect 12 including the newline.
Return to serial, run `exit 0`, wait for clean stop and reopen. Run
`pkg verify` and `cat log` before starting `desktop` again. Check both
prompts and repeat the count. The examples here use the
[Zsh text helper](../sys-init/docs/DEVELOPMENT-IMAGE.md#boundaries) for `cat`.
They do not require a separately installed Toybox applet.

## Edit and run a C program

Use the compiler input set below when creating a new VM. Earlier base
disks keep their original boot images. In a graphical Zsh terminal, use
fresh names for both files. The first redirection replaces any existing
`m.c`. Append the remaining lines and inspect the saved source.

```sh
print 'int puts(char*);'>m.c
print 'int main(){'>>m.c
print 'puts("COK");'>>m.c
print 'return 6;}'>>m.c
cat m.c
/bin/cc < m.c > new
print $?
```

Wait for status 0 before continuing. The compiler writes a binary
record to `new`. Run it through the checked runner.

```sh
/bin/run < new
print $?
```

Expect `COK` followed by status 6. The program deliberately returns 6.
Use one command at a time across the two windows. Both tools require
redirected home-file input. Pipes, terminal input and named compiler
or runner grants are excluded. This is the freestanding C subset
described in the [compiler guide](../sys-init/docs/DEVELOPMENT-IMAGE.md#offline-compiler-check).

## Check workstation sizing on the host

Run `python3 -B scripts/personal_vm.py budget` with the pinned Zig 0.16.0.
The command prints a JSON report. It runs the [Zig model](../kernel/workstation.zig)
against the kernel's visible-memory planner and role limits. It opens no
disk and starts no guest. A missing or mismatched compiler stops the check.
The existing `open` command still requires no compiler.

The **workstation** target is 16 GiB, eight vCPUs, 2560×1440, 16 graphical
Zsh terminals, one editor and two concurrent builds. The model allows
1 GiB for firmware, kernel and holes. It exercises a synthetic usable map
of 3 GiB below the 4 GiB boundary and 12 GiB above. Neither usable memory
nor online CPU count has been measured for a workstation guest. Both
fields remain null. A successful host result establishes sizing only.

The smallest tested personal configuration remains one CPU, 512 MiB and
800×600 with two terminals and one build at a time. The [#574 run](https://github.com/gonz0w/Aether/issues/453)
reported 437,424,128 usable bytes. The visible image runs on a single CPU.
The current shell service has nine application slots, seven pipes, two
PTYs and serialized tools. More emulated RAM alone cannot start 16 shells.
The larger display, editor, session capacity, multiprocessing and parallel
builds still need guest integration under #31 and #442.

### What the report charges

The planner reserves 88 MiB for the serial side, including the 64 MiB
filesystem engine, nine 640-page application slots and 384 supervisor
pages. Its 20 channels and recovery shell remain outside desktop demand.
The graphics supervisor has a separate 128-page reservation. Metadata
and page tables consume 1,081,239 pages in this map, leaving 873,513
application pages in the graphics pool. Reserving 32 worker records
per process already contributes to that metadata. Stack and TLS pages
are charged to the applications. The two supervisor channels are excluded
from the 252 application channels.

The following are proposed peak allowances for **overlapping** activity.
Each process budgets 16 descriptors and two channels. Each group includes
its main threads plus the listed additional workers. Memory includes private
worker stacks, TLS and room for guard pages. The display adds two tightly
packed 32-bit surfaces, 28.125 MiB in total, counted once in services.
Pitch padding and compositor copies still need measurement.

| Group | Count | Processes each | Workers each | Pipes each | X clients each | Mapped / resident MiB each |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| X server, manager, module, display, command client | 1 | 5 | 32 | 4 | 2 | 256 / 128 plus display |
| Terminal, PTY and shell | 16 | 2 | 2 | 1 | 1 | 32 / 16 |
| Editor | 1 | 1 | 4 | 1 | 1 | 128 / 64 |
| Build coordinator, compiler and runner | 2 | 3 | 8 | 3 | 0 | 256 / 128 |

The model admits 44 application processes, 84 workers, 704 descriptor
slots, 27 of 32 pipes, 19 of 24 X clients and 16 of 16 PTYs. The next
terminal must fail before any allocation changes. A build must fit in
full. Services reserve 128 of 256 MiB for packages and each build reserves
128 MiB of the 512 MiB home budget. These are proposed writable allowances.
Actual OpenZFS free space, metadata costs and dirty peaks are unmeasured.
The graphics pool models future placement of the extra shells and builds,
without transferring any current shell authority or serial pages.

The earlier guest admitted 326 pages per shell, 64 per terminal client,
120 for the compiler and 76 for the runner. These startup observations
are lower bounds. Check observed peaks under #328 before setting production
defaults. Per-boot operation, request and deadline limits remain unchanged.
Worker retirement releases an active slot without refunding a lifetime ID.

Run `zig test kernel/desktop_vm_tests.zig`, `python3 -B tests/test_personal_vm.py`
and `python3 -B -m unittest discover -s tests -p test_desktop_vm.py` for
the host controls.

### Graphical shell capacity on the host

The report lists one `terminal_pairs` entry per window. Each entry places
a terminal master and a shell in separate graphics application domains.
The first five domains serve the desktop and domain 6 is the supervisor.
Pairs use domains 7–38 and channels 10–73, with a request and reply channel
per process. These numbers describe placement. They confer no rights.
The kernel host test allocates 64 terminal pages and 326 shell pages per
pair through the desktop frame pool, using the startup sizes above. It
checks all 6,240 pages and 64 channels together and then releases them.

The [sys-init workstation owner](../sys-init/prototypes/native-filesystem-session/workstation_terminal.rs)
keeps 16 independent PTYs and a shared pool of 32 bounded pipes.
Each admitted shell gets one pipe. The budget charges another 11 pipes
for services, the editor and builds during overlapping use. The serial
owner retains its nine application slots, seven pipes, 20 channels and
88 MiB reserve. Neither a session number nor a pipe index authenticates
a caller. The dispatcher must supply the current kernel identity.

The new table belongs to `fork_streams` in the development import profile.
The small VM allocates no workstation table. Each PTY buffers 128 bytes
in each direction. The master can resize its own PTY and acknowledge up to seven
output bytes per packet. The shell can allocate additional pipes while
capacity remains. Each pipe uses the existing 256-byte FIFO with 16-byte
requests. Resolve its opaque token from the owner's descriptors before
dispatch. A raw endpoint word is local to one pipe. Pipe inheritance by
tool children is outside this check.

Release a session only after confirming both terminal records and settling
its pending requests and replies. This clears both queues and retires all
owned pipes. Reuse requires fresh identities on both sides. A desktop
domain still has 15 process generations and a pipe has 64 creations.

For the Rust checks use Rust 1.98.0, the 32-byte development digest and
the pinned VT100 entry from the development build. Set `work` to a new
directory. Run from the repository root.

```sh
python3 -B sys-init/scripts/build-r1-zsh-owner.py development-cc \
  --interactive --with-terminal --with-desktop --visible-roles \
  --runtime-host-tests --work "$work" --terminfo "$terminfo" \
  --probe "$digest" --zig "$(command -v zig)" --rustc "$(rustup which --toolchain 1.98.0 rustc)"
```

The check fills the workstation table with the existing serial dispatcher
live. It verifies that the serial dispatcher still reads a recovery byte
and can allocate a pipe after the workstation refuses further requests.

This is host coverage. The installed image still uses its two-window
handoff. Connecting the additional shells to the graphical supervisor,
TTY discipline, filesystem and desktop input path needs guest integration.
The capacity check does not boot Zsh or exercise hardware page invalidation.

## Recovery and limits

The launcher refuses a `state.json` with duplicate fields, including
duplicates inside the boot record. The version, generation, device number
and inode must be JSON integers. A refusal leaves the record in place.
Keep it with the disk for recovery.

If saving a clean export fails, you may see `running.json` alongside
`next.json` or even a new `state.json`. The launcher refuses to reopen
either combination. Preserve both records with the disk. A new state
file alone does not confirm that the directory update reached storage.

Never edit or delete `running.json` to bypass a refusal. Only a clean
export, kernel halt signal, stopped QEMU and verified media transition
publish a new `state.json`. Serial text alone cannot authorize it.
A running VM holds an exclusive lock. Changed disk identity, digest,
guards or boot files also prevent reuse.

If installation or shutdown is interrupted, stop and confirm that QEMU
has exited before handling the files. If you cannot confirm this, leave
the directory untouched. After QEMU stops, preserve the entire directory
in place, including any partial records. Keep any last known clean backup
separate. Record the launcher error and the last action you attempted.

The [personal launcher](../scripts/personal_vm.py) has no restore command.
It checks the disk's device and inode as well as its digest, so even a
byte-for-byte copy with a new inode will fail the identity check. Do not
edit receipts, import the pool on the host or run the frozen serial
image's checkpoint commands on this disk. If you need a fresh VM, use
a different, unused target name. A fresh installation does not recover
the original files.

This is local development custody. Checks detect accidental substitution
and incomplete runs. They cannot protect against an account that controls
both launcher code and receipts. Use a trusted checkout and local filesystem.

## Input provenance and verification

The [visible build](NATIVE-DESKTOP.md#interactive-development-profile-452)
uses Desktop revision `0a9c3b5e`, 130 installed files, Origins manifest
`d4a2835b2d0eae06dbe3dbb9d98ba472b7bf7102400db21203a26c5bea9c6778`
and display payload receipt
`277af1a1eae3b1e091db4187fc6672118d63e89fa677525a30851e27a66c03e1`.
Use the production interactive owner without the rescue probe.
The trusted inputs have these SHA-256 identities.

| Name | Source | SHA-256 |
| --- | --- | --- |
| seed.bin | Installed package writer with its seed supervisor | `983b4133950cfc35ccbe02327a54e990f857591bfbf140310738610b2c6ed4b9` |
| system.bin | AENFS018 interactive compiler envelope with serial owner and engine | `5b56b188875354bc2cb3db71fb8912cbdccb9706b5c1685685ba2f6df8d91483` |
| owner.bin | Measured visible graphical supervisor | `5981414b98c9cc88988fe1731f749032eb7a56a200f74749ed641a45400d95e2` |
| testpool_zstd.tar.gz | OpenZFS 71a9f957 compression fixture | `b5a4609e8b3575ca6ab9b7ed3b5db3b2967ca2f026df8b3ece901a6cfa513bcc` |

The input pin hashes compact sorted JSON with keys peer, seed and system
and their lowercase digests, followed by one newline. The archive has an
independent fixed pin. Only the personal kernel enables the private QEMU
debug port at 0x505. It writes byte 0x53 after all existing halt checks.
No task gets an I/O grant.

Run `python3 -B tests/test_personal_vm.py` for host controls. To check
abrupt launcher exits alone, run `python3 -B tests/test_personal_vm.py -k process_exit`.
Each child exits without cleanup. The installation cases stop during a
simulated partial write, after syncing the installation receipt, and after
syncing the first state directory entry while the claim still exists.
Even a complete first state file cannot override that claim. Both opening
and creating over the interrupted installation must fail without changing
the retained files. Two other cases stop after claiming an existing disk
and after saving its updated state. The next opener must acquire the lock
and refuse startup. These checks use temporary files and simulated media.
They do not exercise QEMU, OpenZFS recovery or host power loss.

Run `python3 -B tests/test_personal_vm.py -k real_pipes` to check shutdown
with a child process standing in for QEMU. After clean serial output,
a missing or doubled halt byte or a failed emulator stop must leave the
original claim and changed disk in place. Reopening must fail before
emulator startup. Two cases send SIGHUP and SIGTERM separately to the
launcher on a private pseudo-terminal after serial completion and before
halt confirmation. Both must restore the original terminal settings and
preserve the incomplete session. Only the successful control advances
the generation.

The persistence check uses a fresh target, one seed and two bounded operator boots
(1500/360/360 seconds). Verify local VNC framebuffer access, serial and
graphical commands, both prompts, same-disk handoff and clean stop on
each boot. Stop at first failure. The operator path has no idle limit.


For the compiler check, use one reviewed offline creation and one open
(1500/360 seconds). Verify rendered source, compiler status, program output
and status, both child reclaims, a command in the other window, Ctrl+]
recovery to the original serial shell and a clean export.
