# Package manager agent instructions

Follow root [AGENTS](../AGENTS.md), the [engineering policy](../PROJECT.md#stage-specific-guidance),
and the selected GitHub issue/discussion. Work is Aether-only; host fixtures and
historical evidence do not establish native behavior. Read relevant sections of
[package manager guidance](docs/AGENT-GUIDANCE.md) and component contracts before
affected work. All component paths/commands are relative to `pkg-mgr/`.

- Keep POSIX sh, make, plain text, small tools, composition and deterministic
  files unless a bounded current need justifies a different architecture.
  See [design](docs/AGENT-GUIDANCE.md#design-decision-rules),
  [architectural baseline](docs/AGENT-GUIDANCE.md#current-architectural-bias)
  and [non-goals](docs/AGENT-GUIDANCE.md#non-goals-unless-explicitly-reopened).
- Preserve package, kernel, sys-init and userland contract boundaries.
  Build/install and fetch/build are distinct trust/network boundaries; default
  offline, strict sandbox fails closed, no unsupported security claims.
  See [security](docs/AGENT-GUIDANCE.md#security-and-trust-guidance)
  and [integration](docs/AGENT-GUIDANCE.md#planning-and-integration-awareness).
  Package metadata is not capability authority or service activation authority.
  No real-prefix writes or payload deletion without explicit reopened scope.
- Read [implementation](docs/AGENT-GUIDANCE.md#implementation-guidance)
  and [operating checks](docs/AGENT-GUIDANCE.md#agent-operating-instructions)
  before edits. Follow [component verification and review](docs/AGENT-GUIDANCE.md#coding-testing-and-documentation-review-process),
  including `sh tests/check.sh` when required. Distinguish private-input blocked
  checks and historical evidence from actual passes.
- Preserve [private standards](docs/AGENT-GUIDANCE.md#private-standards-and-affected-work),
  [licensing](docs/AGENT-GUIDANCE.md#licensing) and
  [simplicity extension](docs/AGENT-GUIDANCE.md#simplicity-extension--explicit-local-adoption).
  Root cutover owns work routing and all local policy, review, native and release
  gates still apply. No separate queue or implicit grant of authority.
