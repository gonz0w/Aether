# How does Aether compare with Linux and FreeBSD?

This FAQ covers public results through [December 16, 2026](https://github.com/gonz0w/Aether/commit/50ede882c28a5aceedcdb6f1e583a8467393e1ea).

**Aether has demonstrated that it can limit what a program can access and
replace a failed worker while other work continues.** We have no matched
benchmarks showing that Aether runs faster or scales better than Linux or
FreeBSD. The experiments also leave whole-system security an open question.

## What does a program get when I run it?

Consider a command from the [development image](../sys-init/docs/DEVELOPMENT-IMAGE.md#boundaries).

```sh
/pkg/bytecount --decimal < /home/saved
```

The shell opens the file. The installed program inherits an input stream
and can print the count. It receives no filesystem root to browse, no
terminal control and no device grant. Installing a package starts no service.

A **capability** gives its holder specific rights to a resource. Aether uses
capabilities throughout its native design. Unix systems can also confine a
program. [FreeBSD Capsicum](https://man.freebsd.org/cgi/man.cgi?query=capsicum&sektion=4)
restricts access to global namespaces and can narrow descriptor rights.
[Linux Landlock](https://docs.kernel.org/userspace-api/landlock.html) lets
applications restrict their own access to resources. A fair comparison
would give each program equivalent permissions.

## Is Aether faster?

For a small cached file read, Linux and FreeBSD have a plausible advantage.
The [Linux virtual filesystem](https://docs.kernel.org/filesystems/vfs.html)
dispatches file operations inside the kernel.
[FreeBSD can run OpenZFS as a kernel module](https://openzfs.github.io/openzfs-docs/Getting%20Started/FreeBSD.html).
Aether routes filesystem requests to a Rust service backed by the OpenZFS C
engine. Passing a request and returning its result can add scheduling,
validation and copying costs even when the data is already in memory.

There is evidence that Aether can reduce overhead while keeping checks.
In a [service replacement experiment](evidence/native-service-pins-2026-10-05/README.md),
the original kernel missed a 30-second deadline. The revised kernel checked
the same memory range once per operation and still validated each worker's
live references. The same client and supervisor then finished within the
deadline. That tells us the change mattered for this workload. It gives
no speedup ratio or comparison with another OS.

## Will more cores make it faster?

The [development image](../sys-init/docs/DEVELOPMENT-IMAGE.md#boundaries)
runs on **one virtual CPU**. In a separate [two-core experiment](../.planning/M3-IPC.md),
Rust workers exchanged 100 ordered requests and results. They checked
invalid handles, missing rights and what happens when a queue fills.
That demonstrates coordination. Measuring scaling requires timing the
same useful work at different core counts.

Each Aether kernel instance owns its local scheduling and capability state.
Independent workers may spend less time waiting for shared data to move
between CPU caches. But if every worker needs the same serialized filesystem
operation, requests can still queue behind one service. Extra cores can
leave that bottleneck untouched.

[Linux per-CPU data](https://docs.kernel.org/core-api/this_cpu_ops.html)
and [FreeBSD's ULE scheduler](https://github.com/freebsd/freebsd-src/blob/main/sys/kern/sched_ule.c)
also keep frequently used state local. The question is when Aether's
explicit messages cost less than coordinating shared state.

## What happens when something fails?

In the [two-core recovery experiment](../.planning/M4-FAULT-RECOVERY.md),
a supervisor managed five generations of a worker. Two faulted after
queuing an extra result. The supervisor waited for confirmation that each
worker had stopped before discarding its unacknowledged result. Replacement
workers recomputed the missing work. The display validated all 100 results.

That retry was safe because the computation was stateless. Retrying a disk
write after losing its reply could apply a change twice. The
[development storage service](../userland/experiments/filesystem-service/DEVELOPMENT-ENGINE.md)
stops processing mutations when their outcome is uncertain.

## Does that make Aether more secure?

The experiments show concrete limits on what a program can do. Moving the
filesystem engine into user space also places a memory protection boundary
between it and the kernel. We still depend on the service and its C engine
to protect the data they control.

The [trust model](ARCHITECTURE.md#trust-and-limits) includes every kernel
instance. Local ownership alone cannot contain a compromised kernel on
another core. General device memory isolation, recovery from kernel failure
and overall security superiority remain unproven.

## What has actually run?

These results come from separate QEMU experiments. The development and
compiler images use software CPU emulation. The network experiment uses
an isolated peer and runs separately from the offline shell.

| Experiment | Recorded observation | What it tells us |
| --- | --- | --- |
| [Interactive Zsh](https://github.com/gonz0w/Aether/issues/189#issuecomment-7676925678) | The first prompt appeared in 26.5 seconds on one virtual CPU with 256 MiB of RAM. The shell rejected writes to the package root. | One boot observation and an access check. Hardware boot time remains unknown. |
| [Installed system](https://github.com/gonz0w/Aether/issues/239#issuecomment-7745955792) | Two boots from the same disk without an ISO recovered `abcdef` and ran the installed program, which printed `6`. | Persistence across clean shutdowns. Crash recovery is a separate question. |
| [Compiler and packages](https://github.com/gonz0w/Aether/pull/320) | Aether built and installed two programs. Both ran after the home copies were removed and the system rebooted. | The installed copies worked independently of the build files. |
| [Thread capacity](NATIVE-SERVICE-MUSL.md) | A service held 82 live threads and exercised sleep, wakeup and replacement. | Concurrent thread capacity says nothing about 82-core performance. |
| [Isolated TCP](https://github.com/gonz0w/Aether/issues/204#issuecomment-7678790227) | The peer measured a 5.210 ms handshake and 1,021.127 ms from the initial connection request through the echo, including a deliberately lost segment. | One successful retransmission experiment. Sustained throughput remains unknown. |

## What would make a fair comparison?

Run the same workload on equivalent hardware or under the same emulator.
Match CPU count, memory, storage, cache state, durability and access rights.
Separate boot time from command execution. Check the output and denied
operations on every configuration, then report repeated measurements,
including how long the slowest requests take. For scaling, compare both
independent work and requests that all need the same resource.
