# Isolated firewall control

The [#218 profile](https://github.com/gonz0w/Aether/issues/218) builds the
[filtered Rust service](../userland/experiments/network/README.md#check-the-filtered-service)
with dedicated control channels. It starts at revision zero with no rules.
The host tests exercise the service. The image has passed loader admission.
[Guest verification](https://github.com/gonz0w/Aether/issues/219) is still pending.
Ordinary boot stays offline. The [original demo](NATIVE-NETWORK-DEMO.md)
continues to use its fixed checks.

## Build and check

Use the [pinned tools](../README.md) and
[frozen Cargo cache](../userland/experiments/network/README.md#run-the-experiment).
Run from the repository root without `SMOLTCP_*` overrides.

```sh
zig test kernel/native_firewall.zig --test-filter firewall
zig test kernel/native_launch.zig --test-filter 'firewall envelope'
python3 -B scripts/native_tcp.py firewall prepare
```

The [builder](../scripts/native_loopback.py) checks dependencies, compiles
the three Rust executables and supervisor, measures each worker with
the Zig loader and selects `-Dsmp=false -Dnative-firewall=true`. It has
no firewall boot command. Keep the printed sizes and hashes and remove
the owned `userland/build/firewall218` outputs when finished. The
[host control checks](../userland/experiments/network/README.md#check-control-and-counters)
also use that directory.

## Capability layout

The [launcher](../user/native-network/supervisor.rs) uses the standalone
ABI 8 fixture. Production sys-init and package activation are unchanged.
The [kernel](../kernel/native_firewall.zig) admits each role once, in the
order shown below. Each row names the channels as seen by that holder.

| Slot | Holder | Reads | Writes | Other access |
| --- | --- | --- | --- | --- |
| 0 | VirtIO driver | 0 | 1 | Assigned device only |
| 1 | Protocol service | 1, 2, 4, 6 | 0, 3, 5, 7 | Read-only ticks |
| 3 | Administrator | 5 | 4 | Replace policy and query revision |
| 4 | Observer | 7 | 6 | Read rules, defaults, occupancy and counters |
| 2 | Application | 3 | 2 | Existing fixed TCP and UDP socket operations |

Slot 5 supervises and transfers endpoints. It cannot move data on them.
The kernel checks endpoint ownership, direction and generation. It
transfers the service ends together after checking the pairs. The three
clients use distinct address spaces loaded from the same executable.
The [control clients](../user/native-network/controls.rs) select their
dialogue from the granted pair. A mode string or a guessed handle grants
nothing. The service reads administration only on channel 4 and observation
only on 6. Application bytes never enter the control decoder.

The `AENFW001` envelope uses a 32-byte header, five private 16-byte
startup blocks, three worker images and up to 4096 bytes of supervisor
code. The header carries the magic, four little-endian 32-bit lengths
in payload order and eight zero bytes. Each worker retains its own
128-page budget including a 16-page stack. Eight 32-byte FIFOs carry
copied bytes. Frame size, the single queue pair, 32 KiB DMA reservation
and 2500-tick service lifetime retain their previous bounds.

The current fixture installs the nine pilot permissions, reclaims the
administrator, inspects policy and initial counters, reclaims the observer,
then starts the existing application. Closing a control pair leaves the
committed policy intact. Loss of the service still stops the device.
This fixture supplies no public management endpoint or restart protocol.

## Control records

Each [request and reply](../userland/experiments/network/src/tcp/control.rs)
has 16 bytes. Numbers are little-endian. Offsets start at zero. Unused
request bytes must be zero. Each pair can have one outstanding request.
Each service turn attempts one nonblocking transfer per control pair.
A short transfer resumes at the same offset. A slow reader can stall only
its own pair. EOF or a terminal error retires that pair and discards any
uncommitted candidate it owns.

| Opcode at byte 0 | Holder | Remaining request bytes |
| --- | --- | --- |
| 1 Begin | Administrator | Rule count 0–16 at 1 and expected revision at 8–15 |
| 2 Append | Administrator | Next index at 1, rule ID at 2–3, operation at 4, action at 5, local port at 6–7 |
| 3 Commit | Administrator | All zero |
| 4 Query | Either control holder | All zero |
| 5 Rule | Observer | Index at 1 and expected revision at 8–15 |
| 6 Rule totals | Observer | Index at 1 and expected revision at 8–15 |
| 7 Diagnostic | Observer | Reason index at 1 and expected revision at 8–15 |

Operations 1–9 are TCP connect, transmit, reply, UDP bind, send, transmit,
reply, ARP request and ARP reply, in order. Action 0 denies and 1 allows.
Port zero selects the operation's entire permitted domain. ARP requires
zero. IDs must be nonzero and unique. The [policy contract](FIREWALL.md#rule-evaluation)
defines valid ports, shadowing and first-match order.

Begin replaces pending work. Invalid or stale administration cancels the
candidate. Commit requires the exact number of ordered records and checks
the entire policy against the saved revision. A zero-rule commit restores
default deny. The service retires blocked work before acknowledging a
change. Query after a lost reply. Revisions apply only to the live channel
generation. The private launch seed never appears on the wire.

Reply byte 0 is success (0), denied (1), invalid (2) or stale (3).
Errors, administration replies, observer query and rule replies carry
the current revision at 8–15. Only observer query returns the rule count
at 1, TCP and UDP occupancy at 2 and 3, and ingress and egress defaults
at 4 and 5. Rule replies copy the effective rule fields at 1–7.
Totals and diagnostic replies carry the requested index at 1. Read
metadata and totals with the same expected revision. Restart inspection
after a stale result. Counts may advance between reads.

## What the counters mean

Rule totals contain saturating 32-bit hits at 4–7 and 64-bit bytes at
8–15. Each publication starts fresh totals even if IDs recur. The service
counts successful connect and bind with zero bytes, accepted UDP sends
with payload length, and ingress admissions and completed submissions
with the 128 copied bytes per frame. Retries count each time. Ingress
counts precede transport acceptance, including a drop at a full UDP
slot. A rule that blocks opening or reauthorization receives one hit with
zero bytes. A default denial has no rule ID.

Diagnostics are saturating 64-bit service-lifetime counts at 8–15.
Indices 0–8 cover denied requests and traffic, default policy denials,
queue and capacity pressure, expired flows, malformed input, committed
updates, rejected administration, policy revocations and disconnected
control peers. These categories can overlap. No record includes payloads,
raw frames, socket handles or a traffic log.
