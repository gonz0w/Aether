# Extended local checks for the development runner

[Issue 26](https://github.com/gonz0w/Aether/issues/26) selects the compiler
development image's public runner, lifecycle receipts and package inputs.
The source baseline is `df120ad96acfb30ff87cb976be37f0a1a27b3d2c`.
Use the verifier and tests from the revision containing this review.
[The issue](https://github.com/gonz0w/Aether/issues/26) records the exact
reviewed tree, tool identities, outcomes and failed attempts.

## What to check

Run from a frozen checkout. Use the existing
[bounded host helper](../sys-init/scripts/bounded_tools.py) for trusted
non-detaching tools, a fresh private directory under `userland/build` and
4 MiB combined output per child. Allow 30 seconds per C tool or fixture,
60 seconds per Python family and 300 seconds overall. Stop on unexpected
results or uncertain cleanup. Retain commands, hashes and compact outcomes
and remove owned intermediates. Do not use the old command journal for
these checks while [#94](https://github.com/gonz0w/Aether/issues/94) is open.

| Family | Inputs and invocation | Required result |
| --- | --- | --- |
| Runner and lifecycle | From `sys-init/tests`, run `python3 -B -m unittest -v test_development_runner`. | Accept both complete scripts. For each of 91 cleanup records, reject omission, duplication, a different generation and early arrival. Reject a consistent but impossible lifetime, incorrect page counts and missing or repeated halt. Require the matching stopped writer before cold use. |
| Package and capacity | From `pkg-mgr/tests`, run `python3 -B -m unittest -v development_capacity_test development_bundle_test.DevelopmentBundleTests`. | Check actual packing code with synthetic inputs, exact rows, identity and size failures, rounding and one-page limits. No real package installation follows. |
| Parser and wait results | Link `runner-parse.c` separately with `parser-controls.c`, `parser-extended.c` and [the frontend controls](../userland/experiments/filesystem-service/development-public-runner-tests.c). Run each once without arguments. | Require 1,293 checks, 172,038 sweep inputs with both outcomes, and 65,536 wait words. Each normal exit retains its byte. Every other word requires an error diagnostic and one wait. The frontend uses mocked process calls. |
| Static diagnostics | Use the analyzer and four clang-tidy checks in [check-extended-host.py](../userland/experiments/command-runner/check-extended-host.py) on the parser, sweep and `development-public-runner.c`. | Both tools must diagnose `parser-static-canary.c` and report no warnings on the selected sources. Never execute that canary. |
| Resource observation | Link the parser with `parser-resource.c` and run without arguments on the reviewed macOS host. | Require a positive `ru_maxrss` below 32 MiB. This samples the host decoder. There is no guest RSS or performance claim. |

Use the pinned Clang 21.1.8 and matching tool directory. The C fixtures
under [command-runner](../userland/experiments/command-runner/EXTENDED.md)
use the C17 warnings and SDK flags from its extended host driver. For
the frontend use the warning set in [check-development-engine.py](../userland/experiments/filesystem-service/check-development-engine.py).
Build all four with `-O1 -g -fno-omit-frame-pointer -fsanitize=undefined
-fno-sanitize-recover=all`. Fail on nonzero exit, sanitizer diagnostics or
missing output. The sweep exercises the carrier decoder and selector.
The Zsh builtin calls the selector directly.

The [process tree](../sys-init/prototypes/native-filesystem-session/hash_process.rs)
chooses the first least-used slot. These two fresh scripts each have fewer
than eight children. A refused exec still consumes a copied child. The
[verifier](../sys-init/scripts/run-development.py) therefore expects slots
starting at 2 in generation 1, with no new image admission for the two
refusals. The [kernel](../kernel/arch/x86_64/native_c.zig) reports the
engine's 8,192 pages and 640 for each other process through seven phases.
The verifier checks the admission totals, terminal identity and status,
phase order, final reclaim count and halt after the owner receipt.
Other sessions can reuse slots under their own contracts.

## Gaps at the candidate boundary

- **Userland UL-013 and UL-062.** The [family matrix](../userland/experiments/command-runner/extended-matrix.json)
  lacks four historical native summaries in the public checkout (bootstrap,
  launch, replies and terminal). Five other distinct inputs match. Its
  compensation check remains blocked. The pinned ASan startup failure
  remains unresolved. UBSan cannot clear it. No reducer campaign, fresh
  fuzzing, general POSIX coverage, kernel memory measurement or weekly soak
  was selected. Forked host decoders do not exercise the serialized guest
  wait path. Assess actual concurrent workloads separately.
- **Sys-init BG-054 and BG-056.** The [54-case host plan](../sys-init/docs/extended-host-plan.json)
  pins `prototypes/runtime_model/model.py` at `abce80e1`. Current bytes
  start with SHA-256 `81686819`. Its eight-seed repeat is blocked pending
  a reviewed plan if that prototype is selected. The runner's receipt
  permutations check ordering on the actual verifier. Live scheduling,
  interruption and recovery still require a target. Historical guarded
  AF07 inputs and host cleanup work remain separate in
  [#56](https://github.com/gonz0w/Aether/issues/56) and
  [#102](https://github.com/gonz0w/Aether/issues/102).
- **Packages.** The [local plan](../pkg-mgr/docs/TEST-PLAN.md) assigns
  the fixed source corpus and repeated host transaction suites to the host
  prototype. They were not run for this verifier change. Reassess candidate
  applicability and seven-day freshness at freeze. Native install through
  removal, interrupted transactions and same-disk recovery need one image.
- **System.** [#141](https://github.com/gonz0w/Aether/issues/141) retains the
  incomplete full host gate. [#29](https://github.com/gonz0w/Aether/issues/29)
  requires fresh assembled evidence, the independent build, actual resource
  limits and the source and reader decisions. Rechecking retained serial
  bytes only tests the verifier. It cannot establish new execution, disk
  contents, race freedom or release eligibility.
