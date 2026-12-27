# Personal Aether VM

Create one private development disk, use graphical Zsh, and reopen the
same disk. This preview boots an x86_64 UEFI guest from a retained
read-only system ISO with a writable OpenZFS data disk. The installer
runs only during creation. No physical disk, network adapter, host
clipboard service or TCP listener is attached. The tested profile is one
CPU, 512 MiB RAM, an 800×600 framebuffer and two graphical terminals.
The larger workstation configuration remains separate.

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
prompts and repeat the count.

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

## Recovery and limits

Never edit or delete `running.json` to bypass a refusal. Only a clean
export, kernel halt signal, stopped QEMU and verified media transition
publish a new `state.json`. Serial text alone cannot authorize it.
A running VM holds an exclusive lock. Changed disk identity, digest,
guards or boot files also prevent reuse. If interrupted, first establish
that QEMU is stopped. Preserve the entire directory and last known clean
backup separately for [offline recovery](../sys-init/docs/DEVELOPMENT-IMAGE.md#recover-from-an-isolated-checkpoint).
Do not import the pool on the host or apply another profile's recovery
commands to this disk. Automatic repair and in-place replacement are
unsupported. A new VM requires a different empty target name.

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

Run `python3 -B tests/test_personal_vm.py` for host controls. The persistence
check uses a fresh target, one seed and two bounded operator boots
(1500/360/360 seconds). Verify local VNC framebuffer access, serial and
graphical commands, both prompts, same-disk handoff and clean stop on
each boot. Stop at first failure. The operator path has no idle limit.


For the compiler check, use one reviewed offline creation and one open
(1500/360 seconds). Verify rendered source, compiler status, program output
and status, both child reclaims, a command in the other window, Ctrl+]
recovery to the original serial shell and a clean export.
