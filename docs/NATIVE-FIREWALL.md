# Isolated firewall control

The [isolated profile](https://github.com/gonz0w/Aether/issues/218) runs the
[filtered Rust service](../userland/experiments/network/README.md#check-the-filtered-service)
with dedicated control channels. It starts at revision zero with no rules.
The [live demonstration](https://github.com/gonz0w/Aether/issues/219)
removes UDP while TCP carries on, then blocks that same TCP connection.
An independent Rust listener uses the same pinned smoltcp provider on
the other end of an unnamed socket pair. The guest has no route to a
host IP interface or external network.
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
the Zig loader and selects `-Dsmp=false -Dnative-firewall=true`. The
[host control checks](../userland/experiments/network/README.md#check-control-and-counters)
use the same Cargo directory. Review the measured image, worker grants,
[peer](../userland/experiments/network/examples/tcp_peer.rs) and
[runner](../scripts/native_tcp.py) before execution. With authority for
one isolated run, supply both printed SHA-256 values.

```sh
python3 -B scripts/native_tcp.py firewall boot ISO_SHA256 PEER_SHA256
```

The runner rejects changed inputs and consumes one attempt, with a
30-second deadline. It starts QEMU with one CPU, one VirtIO NIC and
no data disk. Inspect `peer.log`, `native-serial.log`, `qemu.json` and
`qemu.log` in `userland/build/firewall218/image`. Require both peer
passes, all five worker results, supervisor success with five reclaims,
`AETHER NATIVE PROGRAM PASS` and confirmed process stop. Keep compact
measurements, hashes and any failure excerpt. Remove the owned
`userland/build/firewall218` output after stop. Diagnose and correct
any failure before fresh review and a new authorized attempt.

## What the exchange proves

The [supervisor](../user/native-network/supervisor.rs) starts all three
clients before collecting any of them. The private
[demonstration schedule](../user/native-network/live.rs) selects which
request channel the adapter reads next. It waits for complete records.
Reply writes, timer processing and eligible packet work continue. The
schedule can delay a request. Only the administrator can supply a policy.
This fixed order is for repeatable inspection, with no claim about
arbitrary client scheduling or a general-purpose management interface.

| Revision | Change and application result | Independent checks |
| --- | --- | --- |
| 0 | A correct connect is denied. The application cannot write the administrator channel. | The observer cannot begin, append or commit. Both defaults deny, with no rules or live flows. |
| 1 | Install nine rules, connect and bind. Reject an incomplete replacement with both flows active. Exchange UDP challenges. | Both flows survive. Three sends accept 30 bytes. Only two datagrams carrying 23 bytes reach the peer. The 7-byte send and the 3-byte reply are pending. |
| 2 | Keep only TCP rules. Flushing and reading the old UDP socket fail with no payload. | Only TCP remains. The original stream recovers a deliberate loss, sends 24 bytes and echoes a fresh 24-byte challenge. The peer withholds the ACK for eight more bytes. |
| 3 | Publish no rules. The old TCP handle fails on write, read and status. Another connect is denied. | Two revocations, three commits, one rejected update and no active flows. No retry, FIN, reset, reconnect or late UDP frame reaches the peer. |

Each observer snapshot checks effective rule fields, hits and bytes before
the next publication resets them. The handshake accounts for two outbound
and one inbound TCP frame. Revision two adds nine outbound and six inbound
frames. The peer checks sequence and acknowledgement continuity, checksums
and the resulting 11/7 totals. ARP and UDP each have separate counters.
The service runs for another 350 delivered ticks after the final inspection,
past its three-second TCP timeout. The runner checks for extra bytes on the
socket through guest cleanup.

The administrator and observer exit with 46 and 47. Service exit 42
stops the device before channel loss. The driver (45) checks revocation
and the application (41) checks EOF and broken pipe. Kernel success
requires confirmed device cleanup, empty channels and all workers reclaimed.
This image admits one generation.

## Restart in one boot

The [restart profile](https://github.com/gonz0w/Aether/issues/220) uses
`-Dnative-firewall-restart=true` and one private peer across two generations.
Use the same prerequisites and review procedure as above. Run the
[focused Rust checks](../userland/experiments/network/README.md#check-control-and-counters)
and the kernel admission checks above, then run

```sh
zig test kernel/native_launch.zig --test-filter 'firewall restart envelope'
zig test kernel/net_queue.zig
python3 -B scripts/native_tcp.py restart prepare
```

After separate review and authorization, use the two printed hashes once.

```sh
python3 -B scripts/native_tcp.py restart boot ISO_SHA256 PEER_SHA256
```

1. Repeat the first exchange through revision two on TCP port 42000.
   With eight bytes unacknowledged, stage a one-rule replacement. The
   service exits with 44 as it reads Commit, before publication. Both
   administrator and application require EOF and a broken pipe. The driver
   checks that all device operations fail.
2. Stop admission before resetting VirtIO. Confirm reset, bus mastering
   off and both queues disabled before clearing the 32 KiB DMA area.
   Reuse requires a posted receive, settled transmit, zeroed DMA, five
   reclaims and eight closed, empty channels. Recheck hardware before
   resetting queue ownership. A failed hardware fence retires the backing.
3. Start five new workers. Reject old process and channel handles,
   device and tick selectors. A valid connect fails with no rules or
   flows. Replay the old Begin, Append and Commit on the new administrator
   channel. Each must return stale, discard staging and leave revision zero.
4. Install only the three TCP rules. Use port 42002 and socket generation
   two. Old stream and datagram handles must fail while the new stream
   is active. UDP stays unavailable to avoid reusing its tuple. Repeat
   the loss and echo exchange, revoke TCP and observe 350 quiet ticks.
   The service exits with 42. Refuse a third generation.

Require exactly one UDP exchange and two 11/7 TCP exchanges in order,
`FIREWALL RESTART PASS ports=42000,42002`, ten matching worker results,
ten reclaims, supervisor success, native pass and confirmed stop within
the same 30-second run. Inspect the same logs under
`userland/build/firewall220/image`. Preserve compact evidence and remove
the owned `userland/build/firewall220` output after stop. This exercises
controlled service exit and replacement on one core. Arbitrary crashes,
general sys-init supervision and cross-core takeover remain outside scope.

## Capability layout

The [launcher](../user/native-network/supervisor.rs) uses the standalone
ABI 8 fixture. Production sys-init and package activation are unchanged.
The [kernel](../kernel/native_firewall.zig) admits each role once per generation, in the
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

The restart envelope `AENFW002` keeps the header and images but supplies
two sets of five private startup blocks (160 bytes total). Reject zero or
duplicate blocks and zero or repeated 64-bit service seeds. The launcher
selects the block by generation and slot. Process and channel handles
advance together from generation one to two.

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

For restart, bit 63 of the little-endian word at 8–15 identifies the
incarnation on **every** request, including Append, Commit and Query.
It is clear for the first and set for the second. Revision-bearing
replies include the same bit. Successful totals and diagnostics retain
all 64 count bits. Revision numbers cannot advance into the tag. Only
the kernel-granted channel confers authority.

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
