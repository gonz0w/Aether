# Aether agent instructions

Start with the [stage-specific engineering policy](PROJECT.md#stage-specific-guidance),
the [pinned Agent Temper method](.agent-temper/METHOD.md#start-here), and the selected
GitHub issue with its discussion. Apply only selected profiles and the relevant
[local guidance](docs/policy/agent-guidance.md) before each affected action.
GitHub Issues own live work after verified [onboarding](PROJECT.md#public-onboarding-cutover);
STATE is navigation and ROADMAP defines capability gates. Historical queues and
dated approvals do not assign work or renew consumed authority. Keep startup
guidance stable: record finite work, progress and approvals in the owning issue;
retain durable decision text only in the scoped record when needed. Do not append
issue-specific checkpoints or copy shared policies into entry points.

## Scope and authority

- Aether is one x86_64 capability multikernel: Zig kernel, Rust services,
  `userland/`, `sys-init/`, `pkg-mgr/`. Read affected component guidance and
  contracts; components own responsibilities, not separate repository handoffs.
  Target Aether only; host tools/checks do not establish native acceptance.
  See [system scope](docs/policy/agent-guidance.md#single-system-repository),
  [product target](docs/policy/agent-guidance.md#product-scope), and
  [implementation direction](docs/policy/agent-guidance.md#implementation-direction).
- R1 requires persistent interactive serial Zsh, runner, native packages and
  OpenZFS; no RAM-only or earlier fixture substitutes. Follow the current
  [roadmap](.planning/ROADMAP.md) and [product guidance](docs/policy/agent-guidance.md#project-overview).
- Use only the reviewed public base in a separate public clone or its worktree.
  Never push private history, migration/legacy refs, mirrors or unreviewed source.
  See [public checkout boundary](docs/policy/agent-guidance.md#public-checkout-boundary).
- Keep capabilities explicit, kernel authority minimal, core state owned locally,
  interfaces small, and designs simple. Preserve component/service boundaries;
  installation is not service activation.
  Read [architecture and agent guidance](docs/policy/agent-guidance.md#agent-guidance)
  before affected implementation; [historical foundation](docs/policy/agent-guidance.md#historical-foundation-checkpoint)
  is evidence context only.
- Private standards and review bytes stay private. Read [public-source boundary](docs/PUBLIC-SOURCE.md)
  and [standards requirements](docs/policy/agent-guidance.md#private-standards-boundary)
  before affected work; missing required input/checks block that work. No silent
  pin replacement, weakened gates, or false conformance claims.
- Original work defaults to BSD-2-Clause. Preserve upstream terms/notices;
  follow [licensing](docs/policy/agent-guidance.md#licensing).

## Delivery

Follow [development](docs/DEVELOPMENT.md) and the
[local review requirements](docs/policy/agent-guidance.md#standards-review-and-development-process)
for the affected change. Define oracle, forbidden outcomes and proportional checks;
preserve failures, freeze qualified inputs, and record actual evidence in the
owning issue. Separate review and required checks precede integration. Missing
authority, required checks or evidence stop affected work; no native, release,
deployment or new execution authority follows from tooling or CI.

Follow the [bounded workflow](docs/policy/agent-guidance.md#bounded-delivery-and-discoveries)
and [selected routing](docs/policy/routing.md) for authorized handoffs, including
[Codex](docs/policy/agent-guidance.md#codex-routing) and
[Terra product](docs/policy/agent-guidance.md#terra-product-role) rules. Recheck
ownership and scope before resuming. Preserve active work; use
[artifact lifecycle](.agent-temper/docs/reference/artifact-lifecycle.md)
and [compact retention](docs/DEVELOPMENT.md#evidence-and-failures)
before generating or retaining evidence.
