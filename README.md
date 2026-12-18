# Aether

[![Source checks](https://github.com/gonz0w/Aether/actions/workflows/ci.yml/badge.svg)](https://github.com/gonz0w/Aether/actions/workflows/ci.yml)

Aether is an experimental x86_64 operating system built for people who want
to understand how an OS works, from the kernel to the shell. It pairs a
**Zig multikernel** with **Rust user-space services**.

Our [mission](.planning/PROJECT.md#purpose) is to build a system where you
can work offline, hand a task to an optional software agent and take it
back at any time. You choose what the agent can see and review changes
before they reach your work. The [roadmap](.planning/ROADMAP.md#human-control-of-delegated-work)
describes how we plan to test this with
[Aether Desktop](https://github.com/gonz0w/aether-desktop). Its first
[installed X11 session](.planning/ROADMAP.md#r2-on-the-boot-framebuffer)
is planned for R2. R1 still boots to serial Zsh.

Boot Aether in QEMU and you’ll get an interactive **Zsh** prompt over a
serial console. Save a file on **OpenZFS**, install a native program, then
reboot and use both again.

[Build and boot Aether](sys-init/docs/DEVELOPMENT-IMAGE.md) ·
[Read the command manuals](docs/MANUALS.md) ·
[Explore the architecture](docs/ARCHITECTURE.md) ·
[Compare Aether with Linux and FreeBSD](docs/FAQ.md) ·
[See the QEMU results](https://github.com/gonz0w/Aether/issues/189#issuecomment-7676925678)

## What makes Aether different?

- **Each core owns its kernel state.** In Aether’s multikernel design, small
  kernel instances cooperate by exchanging messages. You can trace which core
  owns a resource and how another core requests work.
- **Programs get explicit permissions.** A capability grants specific rights
  to a resource. When you redirect a file into `bytecount`, the program gets
  an open input stream. It can count the bytes without permission to browse
  your home directory or access the disk directly.
- **Services make policy decisions.** The kernel enforces access and carries
  messages. A Rust filesystem service manages access to OpenZFS, and the
  package manager checks installed files. Installing a package grants no
  device access and starts no service.

## Try it today

Follow the [development image guide](sys-init/docs/DEVELOPMENT-IMAGE.md)
to build from source and boot a fresh, disposable disk. The documented
build uses macOS on Apple silicon. At the `AETHER-ZSH>` prompt, use
Backspace to edit a line or Ctrl-C to cancel it.

**Exit with `exit 0` well before the 330-second session limit.** A timeout
or interrupted shutdown blocks automatic reuse of the disk.

### Save a file and run a package

The shell starts in `/home`. Write three bytes, append three more, then
rename the file. Import `bytecount` from the read-only bundle included
with the image and use it to count the bytes in your file.

```zsh
print -rn -- abc > draft
print -rn -- def >> draft
mv draft saved
pkg import
pkg list
pkg verify
/pkg/bytecount --decimal < /home/saved
```

You should see `bytecount 0.1` in the package list and `6` from the program.
Run the last command again without leaving Zsh.

### Pick up where you left off

Type `exit 0` and wait for the launcher to return. Follow the guide to
[boot the same disk again](sys-init/docs/DEVELOPMENT-IMAGE.md#first-boot)
without `--fixture`. At the new prompt, run the following commands.

```zsh
cat saved
pkg verify
/pkg/bytecount --decimal < /home/saved
exit 0
```

You should see `abcdef`, a successful verification and `6` again. The runner
checks the installed bytes on disk before each execution.

### Current limits

The default development image runs on **one virtual CPU with 256 MiB of RAM**.
It supports files up to **4 KiB** in a single home directory. Use Zsh
patterns such as `*.c` to [list source files and count them](sys-init/docs/DEVELOPMENT-IMAGE.md#list-source-files).
The default bundles provide restricted forms of `bytecount`, `wc`, `grep`
and `cut`. See the
[full limits](sys-init/docs/DEVELOPMENT-IMAGE.md#boundaries) before experimenting.

The default image cannot remove embedded packages. The optional
[compiler image](sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-run-native-c)
supports 64 KiB files, one level of project directories, native C builds
and [removal and recovery of local programs](docs/MANUALS.md#try-a-local-installation).
Both images lack networking, a graphical desktop and background jobs.

In a [separate QEMU demo](docs/NATIVE-NETWORK-DEMO.md), one native
Rust client exchanges UDP datagrams while a TCP connection stays open.
The peer is isolated from external networks. Other experiments demonstrate
two-core messaging, framebuffer graphics and supervised replacement of a failed worker. The
[architecture guide](docs/ARCHITECTURE.md) explains those experiments and
their limits.

A separate [serial installer image](docs/NATIVE-INSTALLER.md) boots into
a native numbered menu. Its optional [read-only storage profile](docs/NATIVE-STORAGE-INVENTORY.md)
shows the live ISO, a seeded OpenZFS disk and a blank disk in QEMU.
You can inspect those facts and cancel to a clean halt. The
[staged offline installer](docs/NATIVE-OFFLINE-INSTALL.md) connects this
inventory to native GPT, OpenZFS installation and two disk-only boots on
one disposable QEMU target. The separate installer project owns the UI.

## One repository, four components

| Component | Responsibility |
| --- | --- |
| [Kernel](docs/ARCHITECTURE.md) | Per-core execution, capabilities, memory, IPC and hardware-facing mechanisms |
| [userland](userland/README.md) | User-space services, filesystem policy, C runtime and shell integration |
| [sys-init](sys-init/README.md) | Boot ordering, readiness, supervision and shutdown policy |
| [pkg-mgr](pkg-mgr/README.md) | Package artifacts, package state and installation policy |

The [repository guide](docs/REPOSITORY.md) explains how the components fit
together and where to run their commands. This repository ships source and
documentation. The [public source guide](docs/PUBLIC-SOURCE.md) lists the
local inputs and historical checks that are unavailable in a fresh checkout.

## Build the kernel experiment

For the Zsh prompt and persistent storage, use the
[development image guide](sys-init/docs/DEVELOPMENT-IMAGE.md).
The commands below launch a separate kernel experiment.

Use the versions in the [dependency and boot guide](boot/DEPENDENCIES.md).
The documented setup has been validated on arm64 macOS.

| Tool | Pinned or tested version |
| --- | --- |
| Zig | 0.16.0 |
| Rust | 1.98.0, with `x86_64-unknown-none` |
| QEMU | 11.1.1 |
| xorriso | 1.5.8.pl02 |
| Python | 3.14.7 tested |

You also need `curl` and `rustup`. Check the versions before building,
as your package manager may install newer ones.

Run these commands from the repository root.

```sh
rustup toolchain install 1.98.0 --profile minimal --target x86_64-unknown-none
python3 scripts/deps.py
zig build
zig build run
```

Setup downloads checksum-verified Limine and OVMF inputs into `.deps/`. Subsequent
kernel builds use those local inputs. The generated image is `zig-out/aether.iso`.
The run command opens QEMU. Close its window or press Ctrl-C to stop.

## Checks

Choose [checks for your change](docs/DEVELOPMENT.md). GitHub runs **Source
integrity** for the pinned method files, selected Python and JSON files and PR
titles, plus **Kernel models** for self-contained Zig checks. Guest behavior
has its own [QEMU checks](sys-init/docs/DEVELOPMENT-IMAGE.md#focused-checks).
The broader `zig build test` and `make check-system` commands require private
standards and local inputs.

## Join in

- Use [Issues](https://github.com/gonz0w/Aether/issues) for reproducible bugs and bounded feature requests.
- Use [Discussions](https://github.com/gonz0w/Aether/discussions) for questions, design exploration and
  sharing experiments.
- Read [CONTRIBUTING](CONTRIBUTING.md) before proposing work. Pull requests are
  currently opened by the repository owner. Public issue reports are welcome.
- Report vulnerabilities through the [private security route](SECURITY.md).

The [wiki](https://github.com/gonz0w/Aether/wiki) helps you find your way
around the project. Follow [GitHub Issues](https://github.com/gonz0w/Aether/issues)
for current work and the [release criteria](.planning/ROADMAP.md#r1--first-release-persistent-boot-to-shell-system)
for the scope of the first release.

## License

Original Aether work uses [BSD-2-Clause](LICENSE). Imported code, firmware and
other third-party material retain their own terms and notices. See the
[repository licensing summary](docs/LICENSING.md) before reusing or distributing
mixed artifacts.
