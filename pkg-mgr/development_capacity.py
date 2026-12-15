# SPDX-License-Identifier: BSD-2-Clause
"""Host arithmetic for a proposed development profile. No input grants execution."""
from dataclasses import dataclass
import re

from development_bundle import HEADER


PAGE = 4096
REFERENCE = 0xa00000
# Maximum Owner code, guarded stack (mapped pages only), runtime and workspace.
FIXED_PAGES = 33 + 4 + 8 + 1
OTHER_PAGES = 8192 + 9 * 640


@dataclass(frozen=True)
class Entry:
    """Reviewed build selection, separate from the observed six member sizes."""
    name: str
    version: str
    tag: bytes
    notice: int
    commands: tuple[str, ...]


@dataclass(frozen=True)
class Limits:
    """Hypothetical values for comparison, never image or command-line inputs."""
    cache_base: int = 0xb00000
    copy_bytes: int = 320 * 1024
    owner_pages: int = 320
    list_bytes: int = 128
    attempts: int = 96


@dataclass(frozen=True)
class ImportCost:
    name: str
    attempts: int
    batches: int
    reread_chunks: int
    ceiling: int

    def fits(self, used: int) -> bool:
        """One fresh import against the live ledger, without reserving capacity."""
        if type(used) is not int or not 0 <= used <= self.ceiling:
            raise ValueError('invalid mutation count')
        return self.attempts <= self.ceiling - used


@dataclass(frozen=True)
class Plan:
    reference_bytes: int
    installed_bytes: int
    logical_bytes: int
    cache_pages: int
    owner_pages: int
    list_bytes: int
    imports: tuple[ImportCost, ...]


def pages(size):
    return (size + PAGE - 1) // PAGE


def unique(names, name):
    if (type(name) is not str or not re.fullmatch('[a-z][a-z0-9-]{0,31}', name)
            or name in names):
        raise ValueError('invalid or duplicate name')
    names.add(name)


def measure(selection: tuple[Entry, ...], rows: tuple[tuple, ...], limits=Limits(),
            *, code=132 * 1024, stack=16376, runtime=32768) -> Plan:
    """Compare trusted selection with decoded HEADER tuples, never load a package."""
    for key, used, ceiling in [('code', code, 132 * 1024), ('stack', stack, 16376),
                               ('runtime', runtime, 32768)]:
        if type(used) is not int or not 1 <= used <= ceiling:
            raise ValueError('invalid Owner ' + key + ' fit')
    if not 1 <= len(selection) <= 8 or len(selection) != len(rows):
        raise ValueError('invalid package count')
    if any(type(n) is not int or not 0 < n <= 0xffffffff for n in vars(limits).values()):
        raise ValueError('invalid model limit')
    if OTHER_PAGES + limits.owner_pages > 16384:
        raise ValueError('backing allocation exceeds the 64 MiB pool')

    tags, objects, commands = set(), set(), set()
    reference = installed = logical = largest = listing = 0
    costs = []
    for entry, fields in zip(selection, rows):
        if type(entry) is not Entry or type(fields) is not tuple:
            raise ValueError('invalid selection or header')
        unique(objects, entry.name)
        unique(objects, 'candidate' if entry.name == 'bytecount' else entry.name + '-candidate')
        if (type(entry.version) is not str or len(entry.version) > 32
                or not re.fullmatch('[0-9]+(\\.[0-9]+)*', entry.version)):
            raise ValueError('invalid version')
        if (type(entry.tag) is not bytes or len(entry.tag) != 8 or entry.tag in tags
                or len(fields) != 7 or type(fields[0]) is not bytes or fields[0] != entry.tag):
            raise ValueError('unexpected package identity or frame shape')
        tags.add(entry.tag)
        if (type(entry.commands) is not tuple or not entry.commands
                or len(entry.commands) > 16 - len(commands)):
            raise ValueError('invalid command count')
        for command in entry.commands:
            unique(commands, command)
        line = len(entry.name) + 1 + len(entry.version) + 1
        listing += line
        if listing > limits.list_bytes:
            raise ValueError('listing overflow')

        elf, notice, *metadata = fields[1:]
        if (any(type(n) is not int or not 0 < n <= 0xffffffff for n in fields[1:])
                or type(entry.notice) is not int or notice != entry.notice):
            raise ValueError('invalid member size or notice')
        if not 64 <= elf <= 320 * 1024:
            raise ValueError('executable outside profile')
        # Python integers do not wrap. Bound before narrowing or guest allocation.
        payload = elf + notice + sum(metadata)
        frame = HEADER.size + payload
        if frame > 352 * 1024:
            raise ValueError('package frame overflow')
        reference += frame
        if reference > 768 * 1024:
            raise ValueError('reference overflow')
        installed += payload
        logical += payload + (len(entry.commands) - 1) * elf
        largest = max(largest, elf)

        writes = pages(payload)
        batches = (writes + 4) // 5
        if batches >= len('installed ') + line:
            raise ValueError('progress would exhaust the success line')
        if writes + 2 > limits.attempts:
            raise ValueError('single import exceeds mutation limit')
        costs.append(ImportCost(entry.name, writes + 2, batches, 2 * writes, limits.attempts))

    if largest > limits.copy_bytes:
        raise ValueError('kernel copy limit')
    cache = pages(largest)
    # Both windows require a guard on either side. Check either ordering.
    start = limits.cache_base
    end = start + cache * PAGE
    if (start % PAGE or start < 0x9c0000 or end + PAGE > 0xc00000
            or not (end + PAGE <= REFERENCE or REFERENCE + pages(reference) * PAGE + PAGE <= start)):
        raise ValueError('mapping or guard overlap')
    owner = FIXED_PAGES + pages(reference) + cache
    if owner > limits.owner_pages:
        raise ValueError('Owner backing exhausted')
    return Plan(reference, installed, logical, cache, owner, listing, tuple(costs))
