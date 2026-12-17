#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Consume the package owner's read-only SDK plan and retain its result."""
import argparse
import hashlib
import json
import os
import resource
import signal
from pathlib import Path
import re
import subprocess
import sys
import time

SYSTEM = Path(__file__).resolve().parents[3]
PLANNER = SYSTEM / 'pkg-mgr/mk/sdk-rebuild-plan.sh'
HASH = re.compile(r'[0-9a-f]{64}')
NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._+\-]*')
MAX_STREAM = 4 * 1024 * 1024


def digest(path):
    with path.open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def parse_plan(raw, pins):
    """Check producer framing and bindings before exposing consumer decisions."""
    if not raw or len(raw) > MAX_STREAM or not raw.endswith(b'\n'):
        raise ValueError('incomplete or oversized planner report')
    if any(byte != 10 and byte != 9 and not 32 <= byte <= 126 for byte in raw):
        raise ValueError('invalid planner report bytes')
    rows = [line.split('\t') for line in raw.decode('ascii').splitlines()]
    expected = [['format', 'sdk-rebuild-plan-v1'], ['sdk-installed', pins[0]],
                ['sdk-candidate', pins[1]], ['candidate-profile', pins[2]]]
    if rows[:4] != expected or len(rows) < 6 or len(rows[4]) != 2:
        raise ValueError('planner header does not match selected pins')
    if rows[4][0] != 'world' or not HASH.fullmatch(rows[4][1]):
        raise ValueError('invalid planner world binding')
    records, selected = {}, {}
    selection = False
    for row in rows[5:]:
        if (len(row) == 3 and row[0] == 'record' and not selection and
                NAME.fullmatch(row[1]) and HASH.fullmatch(row[2]) and
                (not records or row[1] > next(reversed(records)))):
            records[row[1]] = row[2]
        elif (len(row) == 4 and row[0] == 'requalify' and
              row[1] != 'aether-musl-sdk' and row[1] in records and
              row[2] in ('direct', 'transitive') and row[3] == records[row[1]] and
              (not selected or row[1] > next(reversed(selected)))):
            selection = True
            selected[row[1]] = row[2]
        else:
            raise ValueError('invalid planner inventory or selection')
    if records.get('aether-musl-sdk') != pins[0] or len(records) > 1024:
        raise ValueError('planner inventory is missing the selected SDK')
    if pins[0] == pins[1] and selected:
        raise ValueError('unchanged SDK report selected consumers')
    return dict(world_sha256=rows[4][1], records=records,
                consumers=[dict(name=name, record_sha256=value,
                                action=selected.get(name, 'unchanged'))
                           for name, value in records.items() if name != 'aether-musl-sdk'])


def run_planner(argv, output, error):
    """Keep the known child group owned through timeout and exceptional exit."""
    def limits():
        resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_STREAM, MAX_STREAM))

    def alive(group):
        try:
            os.killpg(group, 0)
            return True
        except ProcessLookupError:
            return False

    child = subprocess.Popen(argv, stdout=output, stderr=error, stdin=subprocess.DEVNULL,
                             cwd=SYSTEM / 'pkg-mgr', start_new_session=True, preexec_fn=limits)
    remaining = False
    try:
        status = child.wait(timeout=180)
    finally:
        remaining = alive(child.pid)
        if remaining:
            try:
                os.killpg(child.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        child.wait(timeout=5)
        deadline = time.monotonic() + 5
        while alive(child.pid) and time.monotonic() < deadline:
            time.sleep(0.01)
        if alive(child.pid):
            raise ValueError('planner process group cleanup is unresolved')
    if remaining:
        raise ValueError('planner process group outlived its parent')
    return status


def write_summary(evidence, receipt):
    (evidence / 'summary.json').write_text(json.dumps(receipt, indent=2) + '\n')


def check(installed, candidate, pins, evidence):
    if len(pins) != 3 or not all(HASH.fullmatch(pin) for pin in pins):
        raise ValueError('expected three lowercase SHA-256 pins')
    installed, candidate = installed.resolve(strict=True), candidate.resolve(strict=True)
    evidence = evidence.absolute()
    parent = evidence.parent.resolve(strict=True)
    if parent != evidence.parent or evidence.exists() or evidence.is_symlink():
        raise ValueError('evidence must be a new path under a real parent')
    if any(evidence == root or root in evidence.parents for root in (installed, candidate)):
        raise ValueError('evidence must be outside both input roots')
    evidence.mkdir(mode=0o700)
    argv = ['/bin/sh', str(PLANNER), str(installed), str(candidate), *pins]
    receipt = dict(status='incomplete', command=argv, pins=list(pins),
                   shell_sha256=digest(Path('/bin/sh')),
                   planner_sources={name: digest(PLANNER.parent / name)
                                    for name in ('sdk-rebuild-plan.sh', 'sdk-rebuild-plan.awk',
                                                 'sdk-profile.sh', 'state.sh', 'verify-metadata.sh')})
    write_summary(evidence, receipt)
    started = time.monotonic()
    try:
        with (evidence / 'planner.tsv').open('xb') as output, \
                (evidence / 'planner.stderr').open('xb') as error:
            status = run_planner(argv, output, error)
        receipt['returncode'] = status
        receipt['process_group_absent'] = True
        for name in ('planner.tsv', 'planner.stderr'):
            stream = evidence / name
            receipt[name + '_bytes'] = stream.stat().st_size
            receipt['stdout_sha256' if name == 'planner.tsv' else 'stderr_sha256'] = digest(stream)
            if stream.stat().st_size > MAX_STREAM:
                raise ValueError('planner stream exceeds capture limit')
        diagnostic = (evidence / 'planner.stderr').read_text(errors='backslashreplace')
        if status or diagnostic:
            receipt['diagnostic'] = diagnostic[:4096]
            raise ValueError('planner failed or reported an error')
        receipt['plan'] = parse_plan((evidence / 'planner.tsv').read_bytes(), pins)
        receipt['status'] = 'complete'
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        receipt['error'] = str(error)
    receipt['seconds'] = round(time.monotonic() - started, 6)
    write_summary(evidence, receipt)
    return 0 if receipt['status'] == 'complete' else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('installed', type=Path)
    parser.add_argument('candidate', type=Path)
    parser.add_argument('installed_pin')
    parser.add_argument('candidate_pin')
    parser.add_argument('profile_pin')
    parser.add_argument('evidence', type=Path)
    args = parser.parse_args()
    try:
        status = check(args.installed, args.candidate,
                       (args.installed_pin, args.candidate_pin, args.profile_pin), args.evidence)
        if status:
            print('sdk-consumer-error: inspect the incomplete evidence summary', file=sys.stderr)
        else:
            try:
                sys.stdout.buffer.write((args.evidence / 'planner.tsv').read_bytes())
                sys.stdout.buffer.flush()
            except OSError as error:
                receipt = json.loads((args.evidence / 'summary.json').read_bytes())
                receipt['status'] = 'incomplete'
                receipt.pop('plan', None)
                receipt['error'] = 'report delivery failed: ' + str(error)
                write_summary(args.evidence, receipt)
                raise
        return status
    except (OSError, ValueError) as error:
        print('sdk-consumer-error: ' + str(error), file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
