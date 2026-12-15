# Native serial installer client

For a complete disposable QEMU installation, use the
[staged offline procedure](NATIVE-OFFLINE-INSTALL.md). This page describes
the standalone menu and its read-only checkpoint.

The [#231](https://github.com/gonz0w/Aether/issues/231) live image boots
directly into a native Rust menu. Press **1** to check disk inventory or
**2** to cancel and halt. Ctrl-C also cancels at the prompt. Inventory requires
the separate [read-only profile](NATIVE-STORAGE-INVENTORY.md).
This image cannot inspect, partition or install to a disk. The
[Zsh development image](../sys-init/docs/DEVELOPMENT-IMAGE.md) is unchanged.

```text
Aether installer
1. Disk inventory
2. Cancel
Choice> 1
[BLOCKED] No disk inventory
Choice> 2
```

The example shows keys beside the prompts for clarity. Input is single-key,
without echo or Enter. The client uses append-only ASCII with CRLF on a
32-column or wider serial terminal. No escape sequences, screen clearing,
color, line editor or guest terminal-mode changes. The launcher accepts one
key per prompt, ignores CR and LF, and never echoes unknown input. Use a
local terminal without paste or job control. Kernel diagnostics may wrap.

## Build and launch

From the repository root, use the [pinned boot setup](../README.md)
and Rust 1.98.0 with the `x86_64-unknown-none` target. The host recipe uses
Python 3.14, Zig 0.16.0, xorriso 1.5.8.pl02 and QEMU 11.1.1. The
[boot lock](../boot/dependencies.json) selects Limine and OVMF. No SDK
archive, guest Python, libc, package bundle, shell or data disk is required.

```sh
python3 -B scripts/native_installer.py check
python3 -B scripts/native_installer.py prepare
```

`check` runs the Rust client and sys-init host controls plus a 32-column
pseudo-terminal restoration check. `prepare` requires a fresh
`userland/build/installer231` directory name. It stages the existing
command adapter and paired owners together for compilation, links the
supervisor and client, checks the bundle with the kernel ELF loader, then
builds an x86_64 UEFI ISO with `-Dsmp=false -Dnative-init-sustained=true`
and the explicit native image. Fresh entropy and ISO metadata can change
digests. Review the printed `aether.iso` SHA-256 and inputs before running.

With execution approval, select **one** launch per prepared image. Set
`ISO_SHA256` to the independently reviewed digest. For keyboard use run

```sh
python3 -B scripts/native_installer.py live "$ISO_SHA256"
```

For the prompt-driven QEMU check instead run

```sh
python3 -B scripts/native_installer.py boot "$ISO_SHA256"
```

Both launch the same Q35 TCG VM with one CPU, 256 MiB RAM, no NIC, a
private disposable OVMF variables copy and serial stdio. The host deadline
is 30 seconds. In live mode the launcher temporarily disables canonical
input, echo and signal processing so Ctrl-C reaches the client. It restores
the saved terminal settings on return, exception or handled interruption.
Forced termination cannot guarantee restoration. Scripted mode needs no
terminal and sends 1 then 2 only after the matching prompts.

The launcher retains the command in `qemu.json`, the raw transcript in
`serial.log`, QEMU diagnostics in `qemu.log`, and prompt offsets, actions,
image and emulator digests and stop status in `stop.json` under the output
directory. A success requires exact client output, normal exit 0 in slot 0
generation 1, a cancellation message, and the kernel halt record with one
reclaim. The host then terminates and reaps the halted VM. Exit 0 means
success, 1 an operational failure, 2 a blocked precondition, 64 invalid usage
and 130 a host keyboard interruption. A failed attempt consumes the image.
Preserve compact evidence, diagnose and review a correction before any
further authorized run. Remove only owned outputs after review.

## Ownership and failure behavior

The [sys-init entry](../sys-init/prototypes/native-installer/init.rs)
uses the existing [ABI22 supervisor](NATIVE-INIT-COMMAND.md) and
[paired owner](../sys-init/prototypes/native-supervisor/connection_owner.rs).
The AENSI001 envelope requires three image entries. All contain the same
[client ELF](../userland/experiments/installer/client.rs). The supervisor
selects only the first, once, with `argv[0]` set to `installer` and an empty
environment. No path search, command parser, retry or other worker runs.
The existing limits are 16 KiB supervisor code, one 4 KiB supervisor stack,
and 128 worker pages including a 16-page stack.

Sys-init retains the UART, factories, event clock and halt grant. It lends
no device access. Launch moves only the input reader and output writer.
Each channel holds 32 bytes and each transfer copies at most 16. The client
requires kernel denial of direct launch and UART reads before showing the
menu. It yields on backpressure. Sys-init observes the event sequence before
draining output or forwarding a byte, then parks against that sequence.
It retains at most one pending input byte and stops forwarding on cancel.

Missing input at tick 2000, transport failure or early exit fails the session.
Sys-init requests stop if needed, observes termination, closes retained
ends, reclaims the worker and checks its stale handle. Denied admission
leaves all untransferred ends with the owner. Uncertain cleanup prevents
a success report or retry. A clean cancellation requires output EOF and
confirmed normal exit after the cancel key. Only then does sys-init report
cancellation, close the UART and request halt. The kernel refuses halt with
a live worker, open endpoint, queued bytes, active wait or open console.
