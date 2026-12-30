# Go client for the volatile file service

This experiment prepares the remaining file I/O witness for
[Aether #411](https://github.com/gonz0w/Aether/issues/411). Cam selected the
existing ABI 9 volatile service for this check. Persistent filesystem access
for Go is tracked separately in [#636](https://github.com/gonz0w/Aether/issues/636).
The client is a single-threaded, uninstalled experiment with one live parent.

The planned native composition uses the existing file I/O broker and backend.
The Go parent occupies slot 0 and starts the existing read-only C child in
slot 2. The backend occupies slot 1. Each generation starts with `abcdef` in a
64-byte record. The parent reads `ab`, rejects a request to widen the child's
rights, admits the child with read-only rights, and collects its exit once.
The child continues from the shared position and reaches EOF. The parent then
appends 58 `X` bytes, checks the capacity error and EOF, and closes its binding.
The broker checks the final record and the backend's final handle closure.
Transfers are bounded to 16 payload bytes, with three-byte request writes and
five-byte reply reads. Lost or malformed replies poison the connection so the
client does not replay an operation with an uncertain outcome.

From the repository root, use the pinned Go 1.27.2 archive and a fresh output
directory for a host-side target build. `ARCHIVE` and `FRESH` below stand for
the paths to those inputs. The builder validates the archive, records inputs in
`receipt.json`, inspects the target image and checks loader admission. It does
not run or install the image.

```sh
timeout 300 python3 -B userland/experiments/go-runtime/fileio_build.py \
  ARCHIVE --output FRESH
```

The protocol and parent tests use a host broker model. Run them offline from
the repository root.

```sh
GO111MODULE=off GOWORK=off GOTOOLCHAIN=local GOPROXY=off GOSUMDB=off \
  CGO_ENABLED=0 go test ./userland/experiments/go-runtime/fileio
```

For the next authorized native batch, retain the reviewed source and target
image identities, the existing C child and broker inputs, the test environment,
terminal statuses and resource cleanup. Acceptance requires the two generations
to complete with parent and child exit detail 29, backend exit detail 17,
supervisor result 100 and six reclaimed contexts. Check the broker's final
record and handle closure as well as denial, EOF and collection behavior. A
separate run is not authorized by these instructions. Batch the native check
with the next eligible approved checkpoint under its recorded limits.

Host tests and loader admission cannot establish native execution. This service
provides one volatile record and does not establish persistent Go storage,
general filesystem access or ordinary Go runner qualification.

Run the batch controls from the repository root with
`python3 -B -m unittest discover -s userland/experiments/go-runtime -p test_fileio_batch.py`.
The controller can use `fileio_batch.envelope(parent, backend, child, broker, reviewed)`
with the four byte strings and a separately reviewed SHA-256 map keyed by
those role names. Freeze the resulting envelope once. It includes fresh
entropy. Use the positive ABI 9 inputs from
[the existing consumer](../../native-process/fileio-libc.py) with only the
parent replaced. Check the complete serial log with
`fileio_batch.check_serial(text.splitlines())` alongside the normal smoke,
identity and teardown checks. The expected slot order is 2, 0, 1 twice.
