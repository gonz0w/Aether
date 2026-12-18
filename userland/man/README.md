# Contributor command manuals

Read these mdoc sources offline with host mandoc. From the system
repository root, change to `userland/` first. No root authority or network
access is required. The guest commands require the
[compiler image](../../sys-init/docs/DEVELOPMENT-IMAGE.md#build-and-run-native-c).
These pages are available in source only.

| Source | Command described | Status |
| --- | --- | --- |
| [aether-run(1)](man1/aether-run.1) | `aether-run` | Run a home program in guest Zsh |
| [pkg(1)](man1/pkg.1) | `pkg` | Install, inspect, run or remove a local program in guest Zsh |
| [Quality checker](man1/aether-userland-quality.1) | `python3 -B docs/quality/check.py` | Experimental host command; independent reader review and packaged lookup pending |

From `userland/`, read a page or run a public-checkout CLI control.

```sh
mandoc -Tutf8 man/man1/aether-run.1
mandoc -Tutf8 man/man1/pkg.1
mandoc -Tutf8 man/man1/aether-userland-quality.1
python3 -B docs/quality/check.py --version
```

Expect `quality 0.1.0`. A plain check or `--release` exits 1 at the
missing private draft pin in the public checkout. This result cannot
measure inventory completeness. Leave the pins unchanged.
For all three components see the [system manual index](../../docs/MANUALS.md).

The name `aether-userland-quality` is a manual label, not an executable alias.
The source is authoritative; rendered copies must record the source digest and
mandoc identity. For contributor validation, keep outputs in an owned directory
under `build/`, run mandoc lint, render ASCII at ordinary and narrow widths and
HTML, then inspect all outputs. See the [review procedure](../docs/quality/MANUAL-REVIEW.md).

A host rendering pass does not establish target installation paths or section
lookup. UL-061 retains package integration, real reader review and the remaining
command/API/configuration manual inventory. Keep upstream manuals and licenses
intact when packages are selected.
