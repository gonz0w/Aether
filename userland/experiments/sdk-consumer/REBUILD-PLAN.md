# Consume an SDK change plan

The userland consumer reads the package owner's
[SDK rebuild plan](../../../pkg-mgr/docs/SDK-REBUILD-PLAN.md) for an installed
private root and a proposed SDK root. It reports which recorded consumers need
requalification before using that proposal. Run from the system checkout with
Python 3.14 and the package planner's shell, text and SHA-256 prerequisites.

Select the installed SDK record, candidate SDK record and candidate target
profile hashes independently. Both roots must be quiescent, caller-controlled
snapshots. The candidate root contains only the SDK package. Select a new
evidence directory outside both roots under an existing canonical parent.

```sh
python3 -B userland/experiments/sdk-consumer/check-rebuild.py \
  "$installed" "$candidate" "$installed_record_sha" "$candidate_record_sha" \
  "$candidate_profile_sha" "$evidence"
```

On success the command exits 0, writes the original complete TSV to stdout and
saves a local `summary.json`, `planner.tsv` and `planner.stderr`. The summary
binds the selected pins, planner source hashes, report hash, elapsed time,
complete package inventory and each consumer's decision. `unchanged` means the
planner selected no requalification for that recorded consumer. `direct` and
`transitive` preserve the planner's conservative dependency selection. Check the
exit status before consuming stdout or the summary.

The consumer verifies the version, selected pins, world hash, ordered package
inventory and each selected package's exact record hash. It accepts decisions
only after the planner exits 0 with empty stderr. A failed command, truncated or
malformed report, unexpected diagnostic or delivery failure returns 1 and keeps
an incomplete summary without usable decisions. Planner stderr and any partial
report remain available for diagnosis. If the evidence directory cannot be
created or written, the command reports that failure on stderr. Argument syntax
errors use argparse's exit 2. Input roots and existing evidence are never edited.

The planner retains responsibility for state verification, SDK and binding
validation, graph traversal and input drift checks. The consumer adds no update
or application step. A plan grants no build, replacement, installation, execution
or service authority. Requalification can be required even if resulting binary
bytes would be identical. These are host-side package decisions. Native compiler
Make rules and runtime compatibility have their own acceptance.

Each planner invocation has a 180-second deadline and owns a separate process
group. Cleanup targets that group on timeout or exceptional exit and checks that
it is absent before accepting the report. A live file-size limit bounds each
captured stream to 4 MiB. The planner's metadata and
owned-scratch bounds still apply. Concurrent hostile modification, SIGKILL
cleanup and authenticated source provenance remain outside this experiment.
Local receipts can contain private input paths. Keep them private and retain
only the compact commands, hashes and results needed by the owning issue.

Run the focused consumer controls from the system root.

```sh
python3 -B userland/experiments/sdk-consumer/test-rebuild.py
```

Seven public controls cover changed and unchanged reports, invalid and incomplete
reports, failure output that otherwise looks valid, deadline cleanup, successful
process ownership and evidence placement. The additional actual-root case is
skipped without
`AETHER_SDK_REBUILD_CASES`. Set it to a private JSON array with independently
selected `installed`, `candidate`, `pins`, a fresh `evidence` path, expected
`status`, `name` and `consumers` map per case. Failure cases supply the expected
`diagnostic` substring. The case verifies the actual package planner, consumer
output and receipts and compares input file hashes and modes before and after
all cases. Missing real roots remain unavailable coverage.

The #22 qualification used registered SDK and static consumer records, a changed
libc archive, a direct static consumer, its transitive workload and unrelated
data. It checked an unchanged candidate, a changed SDK candidate, missing or
stale bindings and mismatched SDK pins using those actual records. Their paths
and receipts stay local.
