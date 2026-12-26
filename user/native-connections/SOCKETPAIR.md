# Connected stream owner slice

[Issue #415](https://github.com/gonz0w/Aether/issues/415) owns this implementation.
`socketpair.rs` supplies bounded connected stream operations for the existing
userland connection owner. The owner stores one `Pair` and serializes calls.
It admits the two peers before `connect`, supplies authenticated `pipe::Caller`
values, and keeps references in its private descriptor bindings. Pair identity
is a unique nonzero value assigned by that owner and cannot be reused for a
second object during its lifetime. Reference fields are private.

The pair has two 32-byte queues and four reference slots. Each call transfers
at most 16 bytes. Those local bounds support the first connected-pair check and
grant no kernel capacity. Empty reads and full writes return `Error::Again`
immediately in nonblocking mode. An unavailable blocking operation returns
`Io::Wait` with no bytes transferred and no retained request. The dispatcher
must supply its own authorized wait and retry before exposing blocking POSIX
operations. This slice does not implement waiting.

Each endpoint has shared nonblocking status. `duplicate` creates a reference
for the same authenticated caller and shares that status. The peer's status
remains independent. A descriptor's CLOEXEC flag belongs in the process runtime
and is outside this owner core. On final endpoint close, the peer can drain
already queued bytes and then observe EOF. Writes to a closed peer fail with
`Error::Pipe`. `close_caller` releases all references for an authenticated
terminated caller. The dispatcher must perform it before that identity is
reused. It must also quiesce outstanding calls before destroying the pair.

Serials increase on every reference allocation and stop at exhaustion. Closing
an alias never revives an earlier reference. Last close clears all buffered
bytes. A new connection starts with empty queues and nonblocking endpoints.
No application can construct a `Reference` through this Rust API. Wire decoding
must resolve an owner-held reference through authenticated bindings, rather
than accepting serialized struct fields or a claimed caller identity.

From the repository root, run the following focused checks with Rust 1.98.0.
Use a fresh directory. The wrapper includes the real pipe module so the caller
identity definition and its existing tests are compiled together.

```sh
mkdir -p zig-out
mkdir zig-out/socketpair
cat > zig-out/socketpair/test.rs <<'RUST'
#[path = "../../user/native-connections/pipe.rs"] mod pipe;
#[path = "../../user/native-connections/socketpair.rs"] mod socketpair;
#[path = "../../user/native-connections/socketpair-tests.rs"] mod tests;
RUST
timeout 180 rustc +1.98.0 --edition=2024 --test zig-out/socketpair/test.rs -o zig-out/socketpair/test
timeout 180 zig-out/socketpair/test
cat > zig-out/socketpair/core.rs <<'RUST'
#![no_std]
#[path = "../../user/native-connections/pipe.rs"] pub mod pipe;
#[path = "../../user/native-connections/socketpair.rs"] pub mod socketpair;
RUST
timeout 180 rustc +1.98.0 --edition=2024 --crate-type lib --target x86_64-unknown-none --emit=obj zig-out/socketpair/core.rs -o zig-out/socketpair/core.o
```

Tests cover immediate EAGAIN, an explicit blocking wait result, shared status,
79-byte exchanges and backpressure in both directions, bounded alias capacity,
caller generation and object isolation, EOF/EPIPE, zero-length operations,
stale alias rejection, teardown, reconnect and serial exhaustion. The foreign
and unavailable-operation tests verify unchanged state and caller buffers.
The freestanding object checks the allocation-free Rust core, without linking
or executing a native service. Existing pipe tests may emit dead-code warnings
for unused fixture helpers.

Retain compact result and failure logs, then remove owned generated source,
objects and test binaries from the fresh output directory. The Rust source,
tests and this reference remain. The [experimental libc adapter](../../userland/experiments/socket-libc/README.md)
now exercises real socketpair, read/write, recv/send, close, dup and fcntl bodies
through the serialized owner in host tests. The opt-in native dispatcher uses
the same owner and private launch channels. One admitted child owns both
ends of a pair. Its runtime reserves standard descriptors and keeps CLOEXEC
per alias. The [guest procedure](../../userland/experiments/socket-libc/README.md#native-connection-development-profile)
exercises three generations across two independent slots with cleanup of queued pairs.
The socket clock profile checks bounded timed poll and libxcb setup and
GetInputFocus against a wire peer. Shared shell descriptors, fork/exec,
filesystem listener names and full server integration remain open.
