# Experimental native desktop loader

The opt-in desktop profile provides loader capacity for the real `fvwm3` and
`FvwmMFL` images, packed startup arguments and two inherited module pipes.
Ordinary profiles retain their existing limits. This checkpoint covers host
checks and kernel compilation.

## Profile and capacity

Select the ABI31 filesystem Owner stack with `-Dnative-fs-application-profile=true`
and `-Dnative-desktop=true`. The kernel-check command below compiles the kernel
without consuming or validating the image. Set `image` to an absolute path.

```sh
zig build kernel-check -j2 -Dsmp=false -Dnative-c-image="$image" \
  -Dnative-memory=true -Dnative-memory-large=true -Dnative-image-large=true \
  -Dnative-backing=true -Dnative-service-memory=true -Dnative-threads=true \
  -Dnative-thread-pair=true -Dnative-thread-reuse=true \
  -Dnative-thread-origin=true -Dnative-service-workers=true \
  -Dnative-clock=true -Dnative-entropy=true -Dnative-rtc=true \
  -Dnative-service-block=true -Dnative-service-cleanup-trace=true \
  -Dnative-service-channel=true -Dnative-service-channel-wait=true \
  -Dnative-service-activation=true -Dnative-service-zpl-budget=true \
  -Dnative-process-freeze=true -Dnative-process-copy=true \
  -Dnative-process-exec=true -Dnative-signal-actions=true \
  -Dnative-signal-public=true -Dnative-copy-signals=true \
  -Dnative-runner-local=true -Dnative-parent-identity=true \
  -Dnative-pipeline-capacity=true -Dnative-session-lifecycle=true \
  -Dnative-fs-session=true -Dnative-fs-session-init=true \
  -Dnative-fs-owner-data=true -Dnative-fs-owner-stack=true \
  -Dnative-fs-application-profile=true -Dnative-desktop=true
```

The desktop profile partitions 16,000 of 16,384 backing pages between five
process slots of 1,536 pages each, the engine (8,192) and the Owner (128).
The manager used 987 pages and the module used 88, leaving 549 and 1,448
respectively. These counts include the 16-page stack. Runtime heap and
mapping demand remain unmeasured. Admission requires a file of at most
5 MiB, at most 1,280 pages including stack and load segments within
`[0x200000, 0x800000)`.

## Launch contract

The `AENFS020` envelope contains the engine and an `AENMX013` payload.
Caches one and two hold the manager and module. Cache three is reserved.
The host test uses inert Owner bytes and substitutes module bytes for the
engine and reserved image. Never boot or distribute this fixture.

The Owner adapter in
`sys-init/prototypes/native-filesystem-session/desktop_exec.rs` packs
512-byte argument records for a first-generation manager in slot 1
(`0x23002`) and module replacement in its copied child in slot 2
(`0x23006`, then `0x23007`). Each process needs a fresh Owner RPC pair.
The manager starts on display `:0` with a module path and a StartFunction
for FvwmMFL. The module receives its path, write FD, read FD, `none`,
`0x0` and `0x0`. Only those two pipe ends may survive exec. A console
would require a separate inheritance decision.

The Owner must authenticate the fork and keep admission closed through
replacement. Confirm the token, cache and generation via `0x23008` before
retiring the child factory and queuing the 304-byte `AEFDB001` descriptor
record. Publish via `0x23009` only after queuing succeeds. Contain the
session on ambiguous replacement or a later failure.

## Host checks

The checks use Python 3, Zig 0.16.0, Rust 1.98.0 via rustup and Homebrew
Clang 21.1.8 with the macOS SDK selected by `xcrun`. The Rust host build
selects `--cfg native_package_hash` for the two-pipe stream implementation
and its factory retirement operation. This is local to the Rust test.
The desktop kernel excludes the package hash profile. A live Owner must
select matching stream support separately.

From the repository root, use the actual binaries from
[gonz0w/aether-desktop#506](https://github.com/gonz0w/aether-desktop/pull/506).

```sh
python3 -B tests/check_desktop_loader.py /absolute/fvwm3 /absolute/FvwmMFL
```

This runs the Rust Owner tests, the existing C startup consumer with
host-supplied channel observations and the Zig loader against both images.
It checks admission, image bytes, stack arguments, private copy, receipt,
publication and descriptor restoration. For the Rust and C checks alone,
run `python3 -B sys-init/scripts/check-desktop-exec.py`.

## Remaining integration

The #506 binaries still use raw musl `pipe` and `execve` calls. The kernel
returns `-38` for selectors `0x10016` and `0x1003b`. A matched userland
runtime must route pipe, fork and exec through Aether services. The live
sys-init Owner must call the adapter and provide authenticated endpoints.
Guest execution, X.Org, installation and release qualification remain open.
