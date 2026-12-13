# Interactive development storage

The `development` role of `scripts/r1_openzfs_engine.py` selects the existing
OpenZFS engine and AF09 transport with `fs_development`. Sys-init receives two
separate permanent grants. Token 1 identifies `/pkg`, and token 2 identifies
`/home`. Both have rights 31. The system root remains inside the engine.
Trusted bootstrap creates missing roots on first boot and validates existing
roots on later boots. Each root must be a directory owned by UID and GID 1000
with mode 0700 under the real dataset root.

Home files have safe flat names of 1 to 255 bytes and at most 4096 data bytes.
Names containing `/` or NUL, and `.` and `..`, are refused. The service supports
create, read, write at an existing offset, append, rename and unlink. The caller
implements truncation by closing all references, unlinking and creating a new
file. The extended rename operation requires the actual held child and both
directory handles and refuses an occupied destination.

The package grant admits `candidate` and `bytecount` with a 49152-byte staging
limit, and `wc-candidate` and `wc` with a 102400-byte staging limit. Only the two
candidate names admit writes. Publication moves `candidate` to the unoccupied
`bytecount` name or `wc-candidate` to the unoccupied `wc` name. Cross-publication,
replacement and writes or removal of either installed package are refused.
The package Owner must verify its artifact and persisted bytes before publication
and execution. The storage engine enforces
object identity and authority. Installation grants no service or device access.

The per-boot ledger permits at most 80 mutation attempts, including first-boot
root creation, and 8192 namespace requests. The engine retains provenance for at
most 20 observed objects. Removed objects release their provenance entries.
Monotonic capability serials and mutation counts persist for the engine lifetime.
Successful operations release their temporary handles through the existing
client close protocol. Resource refusal occurs before the provider effect.
An uncertain or failed provider mutation retires the engine and preserves the
failure for the existing supervisor stop path. A normal disconnect accepts the
actual variable mutation count. Only a complete healthy disconnect with zero
mutation attempts can discharge the write ordering requirement. Export and
teardown checks remain mandatory on every successful boot.

The engine has no interactive-session timer. Each transport operation remains
bounded by its Owner and the kernel. The combined profile selects those limits.

Use the [development image recipe](../../../sys-init/docs/DEVELOPMENT-IMAGE.md)
to prepare the source toolchain and dependencies. To build just the engine,
use a fresh output path from the repository root.

```sh
python3 -B scripts/r1_openzfs_engine.py development \
  --work "$work"/engine \
  --support "$work"/support \
  --sdk "$work"/sdk/stage/usr \
  --runtime "$work"/runtime \
  --toolchain "$work/tools.json"
```

The focused host controls exercise grant confinement, escape rejection, append
and separate package write bounds, mutation exhaustion, independent package
publication, cross-publication rejection, stale provenance,
uncertain-write retirement and both Rust and C shutdown result consumers.

```sh
python3 -B userland/experiments/filesystem-service/check-development-engine.py \
  --work "$work"/engine-controls \
  --toolchain "$work/tools.json"
```

These controls use a typed backend substitute. Actual disk persistence, export,
reboot and combined-session acceptance require the selected QEMU integration
session. Keep compact build and failure receipts and remove owned generated
outputs after integration under the repository retention policy.
