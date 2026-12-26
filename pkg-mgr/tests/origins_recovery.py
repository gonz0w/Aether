# SPDX-License-Identifier: BSD-2-Clause
"""OC-H4. Synthetic accounting and recovery, no installation authority."""
from dataclasses import asdict, dataclass, replace
from hashlib import sha256
import json
import os
import re


class Refused(ValueError):
    """The fixture cannot continue this operation."""


def require(condition, reason):
    if not condition:
        raise Refused(reason)


@dataclass(frozen=True)
class Selection:
    # Supplied together by the test in place of authenticated metadata.
    version: int
    metadata: bytes
    refs: tuple[tuple[str, int], ...]
    expiry: int


@dataclass(frozen=True)
class State:
    generation: int = 0
    version: int = 6
    time: int = 10
    selection: Selection | None = None
    metadata_bytes: int = 0
    requests: int = 0
    retries: int = 0
    payload: int = 0
    retained: int = 0
    verified: tuple[bytes, ...] = ()
    attempt: str | None = None
    reserved: tuple[tuple[str, int], ...] = ()


@dataclass
class Disk:
    current: State = State()
    pending: tuple[State, State] | None = None


@dataclass
class Checkpoint:
    # Independent test oracle, deliberately outside the restorable disk.
    state: State = State()
    writer: object | None = None


class Operation:
    def __init__(self, disk, checkpoint, selection):
        require(isinstance(selection, Selection)
                and type(selection.version) is int and type(selection.expiry) is int
                and type(selection.metadata) is bytes and type(selection.refs) is tuple
                and 1 <= len(selection.refs) <= 4, 'selection')
        for ref in selection.refs:
            require(type(ref) is tuple and len(ref) == 2 and type(ref[0]) is str
                    and re.fullmatch('[0-9a-f]{64}', ref[0])
                    and type(ref[1]) is int and 0 < ref[1] <= 8, 'object reference')
        require(isinstance(checkpoint, Checkpoint), 'missing checkpoint')
        require(checkpoint.writer is None, 'writer busy')
        if disk.pending is not None:
            prior, candidate = disk.pending
            require(candidate == checkpoint.state
                    and candidate.generation == prior.generation + 1
                    and disk.current in (prior, candidate), 'uncertain commit')
            require(candidate.selection in (None, selection), 'selection changed')
            disk.current = candidate
            disk.pending = None
        require(disk.current == checkpoint.state, 'stale state')
        require(disk.current.selection in (None, selection), 'selection changed')
        self.disk = disk
        self.proof = checkpoint
        self.selection = selection
        self.inflight = None
        checkpoint.writer = self

    def stop(self):
        if self.proof.writer is self:
            self.proof.writer = None

    def state(self):
        require(self.proof.writer is self, 'inactive writer')
        require(self.disk.current == self.proof.state, 'generation changed')
        return self.disk.current

    def _commit(self, next_state, interrupt=None):
        # The oracle has witnessed intent. A restart can only roll forward
        # to that exact generation on either side of local publication.
        candidate = replace(next_state, generation=self.state().generation + 1)
        self.disk.pending = self.disk.current, candidate
        self.proof.state = candidate
        if interrupt != 'before':
            self.disk.current = candidate
        if interrupt:
            self.stop()
            raise InterruptedError(interrupt)
        self.disk.pending = None

    def time(self, window):
        require(isinstance(window, tuple) and len(window) == 2
                and all(type(n) is int for n in window), 'unknown time')
        lower, upper = window
        require(self.state().time <= lower <= upper < self.selection.expiry,
                'time regression or expiry')
        return lower

    def metadata(self, body, window, interrupt=None):
        state = self.state()
        require(state.requests == 0, 'metadata already requested')
        size = len(self.selection.metadata)
        require(0 < size <= 6, 'role limit')
        # Only one metadata request is permitted. Record the charge even
        # if inspection fails, without advancing version or time.
        require(type(body) is bytes, 'response type')
        self._commit(replace(state, requests=1, metadata_bytes=min(len(body), size)))
        state = self.state()
        require(body == self.selection.metadata, 'metadata mismatch')
        # The enrolled version 6 has a different, fixed identity.
        require(self.selection.version > state.version, 'role rollback or conflict')
        floor = self.time(window)
        self._commit(replace(state, selection=self.selection, time=floor,
                            version=self.selection.version), interrupt)

    def _plan(self):
        state = self.state()
        require(state.selection is not None and self.inflight is None, 'phase')
        refs = self.selection.refs
        plan = {}
        for digest, size in refs:
            require(plan.setdefault(digest, size) == size, 'conflicting lengths')
        remaining = list(plan.items())[len(state.verified):]
        require(remaining, 'already complete')
        digest, size = remaining[0]
        # One metadata request, one request per success, all others failed.
        retry = state.requests > 1 + len(state.verified) + state.retries
        retries = state.retries + int(retry)
        require(retries <= 1, 'retry limit')
        require(state.requests + len(remaining) <= 4, 'request limit')
        cost = sum(n for _, n in remaining)
        require(state.payload + cost <= 10, 'payload limit')
        require(state.metadata_bytes + state.payload + cost <= 12,
                'aggregate limit')
        charged = replace(state, requests=state.requests + 1, retries=retries,
                          payload=state.payload + size, retained=state.retained + size)
        return charged, (digest, size)

    def begin(self, capacity):
        charged, request = self._plan()
        state = self.state()
        require(state.attempt is None, 'volume accounting required')
        used = state.retained + sum(map(len, state.verified))
        require(type(capacity) is int and used + 2 * request[1] + 2 <= capacity, 'disk')
        self._commit(charged)
        self.inflight = request

    def receive(self, body):
        state = self.state()
        require(self.inflight is not None, 'no request')
        digest, size = self.inflight
        self.inflight = None
        require(type(body) is bytes and len(body) <= size, 'response exceeds frame')
        charged = replace(state, payload=state.payload - size + len(body),
                          retained=state.retained - size)
        if len(body) != size or sha256(body).hexdigest() != digest:
            self._commit(replace(charged, retained=charged.retained + len(body)))
            raise Refused('short response' if len(body) < size else 'identity mismatch')
        self._commit(replace(charged, verified=state.verified + (body,)))

    def finish(self, window):
        state = self.state()
        require(state.selection is not None and self.inflight is None, 'phase')
        require(len(state.verified) == len(dict(self.selection.refs)), 'incomplete')
        self._commit(replace(state, time=self.time(window)))
        self.stop()
        return 'inspection-only'


@dataclass(frozen=True)
class Platform:
    # Supplied observations, including authenticated time or None.
    protected: bool
    trusted_boot: bool
    window: tuple[int, int] | None

    def check(self, state):
        require(self.protected is True and self.trusted_boot is True, 'platform')
        require(state.selection is not None, 'missing selection')
        require(type(self.window) is tuple and len(self.window) == 2
                and all(type(t) is int for t in self.window), 'unknown time')
        low, high = self.window
        require(state.time <= low <= high < state.selection.expiry, 'time regression or expiry')


def reconcile(disk, reservation, live, receipt, platform, *, fenced):
    """One prepared OC-H4 operation. Return the next step for a supplied anchor."""
    require(fenced is True, 'writer not fenced')
    require(disk.pending is not None and disk.pending == reservation, 'missing or wrong reservation')
    prior, candidate = disk.pending
    # Recompute this one payload reservation using OC-H4's accounting.
    # Replay on scratch values never charges the actual disk a second time.
    scratch = Disk(prior)
    operation = Operation(scratch, Checkpoint(prior), prior.selection)
    operation.begin(18)
    operation.stop()
    require(candidate == scratch.current, 'invalid successor')
    platform.check(candidate)
    require(disk.current in (prior, candidate), 'disk conflict')
    if receipt is not None:
        require(receipt == reservation and live == disk.current == candidate, 'confirmation')
        disk.pending = None
        return 'inspection-only'
    if live == prior:
        require(disk.current == prior, 'disk ahead')
        return 'extend'
    require(live == candidate, 'anchor conflict')
    if disk.current == prior:
        disk.current = candidate
        return 'publish'
    return 'pending'


@dataclass
class Witness:
    # One enrolled device and one incident, outside the restored copy.
    state: State
    outstanding: tuple[State, State] | None = None
    incident: str = 'fresh'


def restore(witness, backup, platform, *, live=None, retired=False,
            replacement=None, interrupt=False):
    """Compare intact history or simulate a single independently authorized repair."""
    require(isinstance(witness, Witness) and witness.outstanding is None
            and witness.incident == 'fresh', 'unresolved history or spent incident')
    require(isinstance(backup, State) and backup == witness.state, 'stale or conflicting backup')
    platform.check(backup)
    if replacement is None:
        require(retired is False and live == backup, 'intact anchor mismatch')
    else:
        require(retired is True and live is None and type(replacement) is tuple
                and len({'a', 'b', 'c'}.intersection(replacement)) >= 2, 'replacement authority')
        witness.incident = 'pending'
        if interrupt:
            raise InterruptedError('unconfirmed consumption')
        witness.incident = 'consumed'
    return 'inspection-only'


@dataclass(frozen=True)
class Volume:
    free: int          # Net of existing files, including retained failures.
    floor: int
    outstanding: int   # Unallocated promises to other operations.


@dataclass(frozen=True)
class Space:
    cache: str
    store: str
    history: str
    volumes: dict[str, Volume]

    def check(self, size, prior=()):
        # All copies may coexist. Two history units and one diagnostic unit.
        needs = dict(prior)
        for name, cost in ((self.cache, 2 * size), (self.store, size), (self.history, 3)):
            require(type(name) is str and 0 < len(name) <= 64, 'space')
            needs[name] = needs.get(name, 0) + cost
        for name, need in needs.items():
            v = self.volumes.get(name)
            require(isinstance(v, Volume) and all(type(n) is int and n >= 0
                    for n in (v.free, v.floor, v.outstanding))
                    and need + v.floor + v.outstanding <= v.free, 'space')
        return tuple(sorted(needs.items()))


def record(state):
    # One fixed host fixture. Compare exact bytes instead of trusting counters
    # or deserializing a candidate supplied by the restorable disk.
    return json.dumps(asdict(state), sort_keys=True, default=bytes.hex).encode()


def reserve(op, space, path, attempt):
    charged, request = op._plan()
    require(type(attempt) is str and 0 < len(attempt) <= 64
            and charged.attempt in (None, attempt), 'operation')
    reserved = space.check(request[1], charged.reserved)
    charged = replace(charged, attempt=attempt, reserved=reserved)
    persist(path, replace(charged, generation=charged.generation + 1))
    op._commit(charged)
    op.inflight = request


def persist(path, state):
    data = record(state)
    # Stable private directory, exclusive writer, one file per transition.
    with path.open('xb') as stream:
        require(stream.write(data) == len(data), 'short charge')
        stream.flush()
        os.fsync(stream.fileno())
    sync_parent(path)


def sync_parent(path):
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def verify(path, expected, *, flush=False):
    data = record(expected)
    with path.open('r+b' if flush else 'rb') as stream:
        require(stream.read(len(data) + 1) == data, 'charge mismatch')
        if flush:
            os.fsync(stream.fileno())
    if flush:
        sync_parent(path)


def reopen(path, attempt, expected):
    # The test supplies a confirmed checkpoint independently of this file.
    verify(path, expected)
    require(type(attempt) is str and expected.attempt == attempt, 'operation')
    return Operation(Disk(expected), Checkpoint(expected), expected.selection)


@dataclass(frozen=True)
class Settlement:
    # Independent confirmation covering every volume of one fenced operation.
    prior: State
    successor: State
    drained: bool
    accounted: bool


def recover(prior_path, path, proof):
    require(type(proof) is Settlement and proof.drained is True
            and proof.accounted is True, 'unresolved reservation')
    prior = proof.prior
    require(type(prior) is State and prior.attempt and prior.reserved
            and type(proof.successor) is State, 'missing charge')
    successor = replace(prior, generation=prior.generation + 1, reserved=())
    require(record(proof.successor) == record(successor), 'wrong successor')
    verify(prior_path, prior)
    try:
        persist(path, successor)
    except FileExistsError:
        # The previous call may have failed during either flush.
        verify(path, successor, flush=True)
    return successor
