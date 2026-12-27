# Installed Go command client

Issue #246 owns this installed descriptor consumer. Build with the compiler
archive pinned by fit.py, from the system repository root.

```sh
python3 -B userland/experiments/go-runtime/installed/build.py \
  .deps/go-bootstrap/go1.27.2.darwin-arm64.tar.gz \
  --output zig-out/installed/go-command-client
```

The output path must be absent. The build executes host Go tests, inspects the
actual target instructions and admits the target through the existing kernel
ELF parser. It writes the executable and a JSON receipt with source hashes,
compiler identity and host results. It never executes the target ELF.

The startup record is exactly 304 bytes, AEFDB001 with an empty descriptor map.
The program checks its slot 4 identity for session epochs 1 and 2. The actual
PID must be 12 or 19 and the manager parent PID must be 9 or 16 for the matching
epoch. It checks the memory capability and channel generation against the
inherited input capability. Old session identities and channels are rejected.
It publishes readiness only after validation. It exchanges
SK messages on its own descriptor channels, connects to /tmp/f, reads the
FvwmMFL banner, selects read-only mode and queries the connection. It verifies
that a settings action is denied and a duplicate JSON field is rejected, then
closes its socket and exits zero. Kernel exit retires the channels together
with the process to prevent premature EOF. No window subscription is
needed for these command checks.

The unchanged freestanding runtime supplies bounded storage and the compiler
ABI. This program uses one native thread and bounded polling with yield. It
requests no clock, mappings, filesystem lookup or thread creation. Each transfer
loop admits at most 100,000 attempts. A partial or uncertain request terminates
this connection. Error replies must have zero reserved bytes, and successful
receives must fit the requested length. The build retains the existing 8 KiB
static sum bound for Go frames and uses the existing application loader limits.

Origins #26 owns the installed package selection and upstream notices. Package
this image at usr/libexec/aether/go-command-client using the installed ABI
ledger and its separately trusted receipt. Diskless helper selections retain
their private transport. Aether's #246 launcher owns session membership,
service ordering and native lifecycle verification. Host checks and loader
admission do not establish target execution or complete installed persistence.
