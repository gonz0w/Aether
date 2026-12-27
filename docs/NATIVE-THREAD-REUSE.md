# Private native lifetime-admission profile

Status: experimental producer extension,2026-10-04; not public SDK adoption.
`-Dnative-thread-reuse=true` requires `-Dnative-memory=true`,
`-Dnative-threads=true` and `-Dnative-thread-pair=true`. It changes only the
owner-local lifetime admission ceiling from4 to512. Existing two live slots,
memory/backing geometry, parent-only creation, mapping checks and syscall fields
are unchanged. Default profiles still admit four successful creates per lifetime.

The domain owns its grant, child records and monotonic ordinal. Successful creation
consumes one ordinal; failed creation and retirement do not replenish or consume
it. IDs retain their first identity and stride8. Exhaustion returns-28 before
mutation; no wrapping or stale-ID reuse. Running child retirement remains-16;
stack/TLS mappings remain pinned. Stop, clear-TID handling and retirement precede
backing release. Save an admission ID independently of the clear-TID word.
A fresh supervised domain generation gets a fresh grant and budget; prior grants
are invalid. A higher ceiling does not imply512 simultaneous workers or filesystem
capacity. The retained host workload's281 creates justify this bounded experiment,
while its82 live workers still cannot fit. No new userland policy is supplied.

Before-code scope and executable receipts belong to the
[lifetime packet](evidence/native-thread-reuse-2026-10-04/README.md).
Use its `setup.py`, then `native.py`, with pinned offline tools. Builds180seconds,
VM30seconds and owned teardown3seconds; force-kill is failed evidence. It tests
512 safe reuse cycles, unchanged default exhaustion, exact identity-bypass
rejection and fresh supervised replacements. Existing pair/pthread lifecycle,
entropy/block/M4 regressions and host checks remain required before completion.
No ordinary native profile, released pin, sibling repository or SDK is changed.

## Host teardown regression

Run from the repository root with Zig 0.16.0.

```sh
zig test -O ReleaseSafe -j1 --dep build_options \
  -Mroot=kernel/native_teardown_tests.zig \
  -Mbuild_options=kernel/native_teardown_options.zig --test-filter 'native teardown'
```

The fixture calls the native owner's `clearTid` and `stopContexts` with two
child slots, inline page backing and controlled ticks. It checks the four-byte
write, matching and unrelated waits, deadline precedence, cancellation during
stop and retirement afterward. It supplies admitted state and registered
addresses directly. Syscall entry, interrupt exclusion, hardware mappings,
context restore and backing release still need guest evidence.

## Host exit and supervisor control regression

Run the single-context notification profile separately from the pair fixture.

```sh
zig test -O ReleaseSafe -j1 --dep build_options \
  -Mroot=kernel/native_teardown_tests.zig \
  -Mbuild_options=kernel/native_lifecycle_options.zig --test-filter 'native lifecycle'
```

This calls the native exit and exit-group decoder and terminal state update,
plus the supervisor's worker query, stop and reclaim dispatch. It checks
SIGCHLD posting, channel and stream closure, retained results, generation
checks and inline backing zeroing. At alias restoration a host observer
checks that the root is detached and the payload still exists. The guest
performs the actual alias change and CR3 reload. These direct tests supply the
active slot and admitted worker records.

The same command also runs single-context tests through the native interrupt
router. They cover signal action installation, masking, suspension, failure to
prepare a signal frame, signal return and restoration of the interrupted state.
Channel waits exercise data arrival and writer exit, including masked and
unmasked SIGCHLD arriving with EOF. Supervisor event waits cover readiness
and an idle deadline. The fixture sets up mappings and transfers endpoints
directly for these cases. Separate [image admission tests](NATIVE-LAUNCH.md#host-admission-regression)
in the same suite use the actual loader and endpoint transfer path.

## Host interrupt routing and return frames

From the repository root, use the test-only router profile.

```sh
zig test -O ReleaseSafe -j1 --dep build_options \
  -Mroot=kernel/native_teardown_tests.zig \
  -Mbuild_options=kernel/native_router_options.zig --test-filter 'native router'
```

The tests pass normalized frames to `native_c.exception` and follow the
returned frame through syscall, fault, timer, idle and supervisor scenarios.
They check parent and child preemption, timeout delivery, yield, set-FS,
clear-TID, exit, stop, query and reclaim. They also cover thread creation,
wait comparison, child exit waking the parent, retirement, supervisor
observation tokens and stream ownership. A separate source check compares
the general-register saves and restores in `protection.S` with the Zig frame.

Both router profiles use software FP and FS images, record the selected
root and PIC acknowledgement, and replace serial and alias effects.
They exercise selected combinations of owner state without booting an image.
The host fixtures stop on unexpected block, console, development clock,
ordinary application namespace launch or shutdown operations. They do not
execute the assembly, interrupt gates, CR3, MSRs, FXSAVE/FXRSTOR or IRETQ.
Those still require guest coverage.
