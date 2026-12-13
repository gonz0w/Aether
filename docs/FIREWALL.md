# Aether firewall design

The [maintainer decision](https://github.com/gonz0w/Aether/issues/191#issuecomment-7679618601)
selects stateful filtering in the Rust network service for the isolated
IPv4 pilot. The [design comparison](https://github.com/gonz0w/Aether/issues/191#issuecomment-7679572653)
records the alternatives and sources. The [current demo](NATIVE-NETWORK-DEMO.md)
still uses fixed checks. The [opt-in Rust service](../userland/experiments/network/README.md#check-the-filtered-service)
enforces stateful policy on socket requests, copied Ethernet frames and
queued delivery. The [control profile](NATIVE-FIREWALL.md) separates administration,
observation and application access. The isolated QEMU exercise compares live policy
changes and rule counters with the original stream and peer traffic.
The design below describes the
acceptance contract for [#192](https://github.com/gonz0w/Aether/issues/192).
Ordinary boot stays offline.

## Who can send a packet?

A process needs both a live socket grant and a policy decision permitting
the requested operation. Installing a package confers neither. The kernel
authenticates the channel and its holder. The service derives the role
from that binding. A client cannot choose its identity, link or generation.

| Holder | Authority |
| --- | --- |
| Application | Request socket operations within the delegated local and peer endpoints. No listener, raw access, policy writes or traffic inspection. |
| Administrator | Submit a complete policy against the expected revision and query the update result. No raw traffic or socket grant follows. |
| Observer | Read authorized effective rules, defaults, revision, counters and limited reasons. No mutation or payload access. |
| Network service | Own sockets, timers, decisions, queues and flow state together. Check every path to the isolated driver. |
| Driver and kernel | The driver operates the assigned queue pair. The Zig kernel owns device binding, DMA backing and quiescence. |

One service can change a flow and its authorization together without a
second TCP implementation or another IPC round trip per packet. The service
and driver are trusted. A compromised driver could bypass service checks.
Keep the link isolated. The [existing four channels](NATIVE-UDP.md#grants-and-lifetime)
are occupied. The control build adds two dedicated pairs and private
worker slots for the administrator and observer. A client opcode cannot confer administrative authority.

## Rule evaluation

Borrow readable stateful filtering and resource limits from
[OpenBSD PF](https://man.openbsd.org/OpenBSD-7.8/pf.conf.5). Aether uses
the first matching terminal action. Both directions default to deny,
including an empty ruleset. No implicit exceptions or PF syntax.

The pilot has one authenticated application role, one link and one fixed
guest and peer address pair. Use typed records with a unique nonzero rule
ID, action and operation. Distinguish TCP connect, UDP bind and send,
outbound frames, inbound replies and the ARP request and reply. Use exact
ports or a selector covering only permitted local ports. The peer stays
fixed. Reject unknown, invalid, duplicate and fully shadowed entries.
Start with at most 16 rules per candidate. Measure active and staging
storage before approving any guest budget.

1. Check the live grant, endpoint, operation and capacity before socket
   side effects. Policy can only narrow the grant.
2. Validate frames before stack input, neighbor changes, queuing or
   deadline refresh. Require an explicit inbound rule and live matching
   state in the correct protocol phase. Reject fragments, unsolicited
   replies, malformed packets and unsupported traffic.
3. Require a solicited ARP reply. Only an authorized outbound UDP datagram
   can open a reply window. Expire it by the earlier of binding or neighbor
   expiry. Do not reuse the UDP tuple in this pilot. Addresses alone cannot
   authenticate a remote sender.
4. Check every driver handoff, including ARP, ACK, retries, FIN and reset.
   Keep smoltcp responsible for TCP sequence and window checks. Recheck
   permission before delivering queued bytes to the application.

Use the [combined image's limits](NATIVE-NETWORK-DEMO.md) as the starting
point. One client has one active TCP stream and one UDP binding with one
slot each way. Keep one expiring neighbor, the 128-byte frame ceiling and
32 KiB DMA reservation. Bound work and bytes per client and globally.
Reserve cleanup progress. Refuse new work on exhaustion. Invalid traffic
cannot refresh timers. Clock failure closes the affected path.

## Changing a live policy

A ruleset swap alone can leave earlier permissions in cached state.
[Windows ALE](https://learn.microsoft.com/en-us/windows/win32/fwp/ale-re-authorization)
and [PAN-OS session rematching](https://docs.paloaltonetworks.com/ngfw/help/11-1/device/device-setup-session/session-settings)
motivate rechecking both directions. Keep one authoritative owner.

- Bind a decision to service incarnation, link instance, authenticated
  grant and socket generations, protocol, endpoint pair, initiating
  direction, rule ID, policy revision and monotonic expiry. Validate
  that binding before every use. Never reuse a retired generation.
- Validate a complete candidate separately. Reject stale revisions,
  invalid records and overflow without changing current rules or flows.
  At a bounded service turn, stop new handoffs, settle outstanding driver
  submissions and reauthorize both directions of every live flow.
- Publish decisions and policy together before acknowledging the change.
  Retain allowed flows. Retire denied handles, cancel pending operations
  and discard undelivered data and retries. A hard block is silent.
  A normal authorized close can still use FIN or reset. Keep TIME-WAIT
  separate from transmission rights. Re-allowing requires fresh admission.
- Once active, no delivery or submission may rely on an older revision.
  Bytes already handed to the client or device cannot be recalled.
  Query the revision after a lost acknowledgement. Rollback is a fresh
  commit. If settlement is uncertain, close the affected path.
- Count matches and bytes by rule and revision. Expose state occupancy,
  expiry, malformed traffic, quota refusals, default denies and update
  results with saturating counters. Rate-limit bounded diagnostic records
  and exclude payloads and unrelated activity.

For example, remove UDP permission during a TCP exchange. Drop the pending
datagram and finish the echo on the same TCP connection. Then block TCP.
No further data, retry or reset may leave under the old permission.

The [authorization owner](../userland/experiments/network/src/firewall/state.rs)
implements this change at a synchronous service boundary. It takes the
current service and link identity plus the expected revision. It refreshes
both slots under one exclusive borrow, with no callback during publication.
Each slot needs its full set of permissions, including reply traffic and,
for UDP, address resolution. The active grant and handle remain independent
of the revision so allowed queues survive changes of rule ID. Revoking a
grant directly retires that protocol permanently for the owner. The
[service contract](../userland/experiments/network/README.md#stateful-authorization)
describes the required inputs and handoff boundary.

## Recovery and evidence

Losing the administrator leaves installed policy intact. Losing enforcement
stops the device. Confirm reset, disabled bus mastering and queues before
clearing DMA. Retain uncertain backing. Restart with a fresh incarnation,
fresh grants, empty state and deny-all until a valid installation.

The [single-core restart exercise](NATIVE-FIREWALL.md#restart-in-one-boot)
replaces all five workers after losing the enforcing service during an
update. The supervisor waits for complete retirement before reuse. Old
records cannot complete a new update. The replacement uses the remaining
TCP port and leaves UDP closed.

Use focused host checks for rule order, malformed input, limits, expiry,
stale updates and buffered traffic. Separately review grants, packet paths,
update ordering and measured fit. Verify selective revocation, denied
administration, counters and recovery against the private QEMU peer.
Compare peer observations with application results and service counters.

Keep flows on one core initially. Before enabling multiple owners, pin both
directions and timers to the same owner, partition quotas and authenticate
cross-core forwarding. Require each owner to acknowledge a policy change
or be fenced before commit. Fence old grants and queues before takeover.
Demonstrate wrong-core arrival, delayed messages, a missed update and
owner failure without duplicate authority. See [scaling and measurement](NETWORKING.md#performance-without-shared-mutable-flow-tables).

Separate loopback and echo experiments have no pilot coverage. Require
equivalent enforcement before admitting them. IPv6 including neighbor
discovery and essential ICMPv6, listeners, rate controls and address sets
need consumer cases. NAT, forwarding and offload change packet ownership
or ordering and need separate designs. Exclude deep inspection, TLS
interception, programmable packet code and external network exposure.
