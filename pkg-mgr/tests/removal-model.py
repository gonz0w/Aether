#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the removal contract on a copy of the populated state fixture.

Real state helpers check the inputs. Only an in-memory namespace models the
moves, cleanup and retained evidence. No removal code runs against a root.
"""
from hashlib import sha256
from pathlib import Path
import os
import shutil
import stat
import subprocess
import sys
import tempfile

REPO = Path(__file__).resolve().parents[1]
STAGE = 'stage/spare'
RECORD = 'state/packages/spare.tsv'
PAYLOAD = '.removal/payload'
SAVED = '.removal/record'


def digest(data):
    return sha256(data).hexdigest()


def snapshot(root):
    """Include directory entries, links and modes without traversing links."""
    info = root.lstat()
    result = {'.': (info.st_dev, info.st_ino, info.st_mode)}
    for p in root.rglob('*'):
        info = p.lstat()
        if stat.S_ISREG(info.st_mode):
            data = p.read_bytes()
        elif stat.S_ISLNK(info.st_mode):
            data = os.readlink(p)
        else:
            data = None
        links = info.st_nlink if stat.S_ISREG(info.st_mode) else None
        result[str(p.relative_to(root))] = (info.st_mode, links, data, info.st_dev, info.st_ino)
    return result


def preflight(root, package, pin):
    def state(*args):
        return subprocess.run(['sh', 'mk/state.sh', args[0], root, *args[1:]],
                              cwd=REPO, capture_output=True, timeout=15)

    if root.is_symlink() or os.path.lexists(root / '.removal'):
        return False
    listing = state('list')
    if listing.returncode or [package, '0.1', 'dependency'] not in [
            line.split('\t') for line in listing.stdout.decode().splitlines()]:
        return False
    reverse = state('rdeps', package)
    if reverse.returncode or reverse.stdout:
        return False
    record = (root / 'state/packages' / (package + '.tsv')).read_bytes()
    if digest(record) != pin or not record.startswith(b'format\tpkg-state-v2\n'):
        return False
    if state('verify').returncode:
        return False
    files = [Path(row.split('\t')[3]) for row in record.decode().splitlines()
             if row.startswith('file\t')]
    stage = root / 'stage' / package
    expected = {parent for f in files for parent in f.parents} | set(files)
    return {p.relative_to(stage) for p in stage.rglob('*')} == expected - {Path('.')}


def check_inputs(root):
    def expect(name, allowed=False, pin=None):
        before = snapshot(root)
        key = 'state/packages/' + name + '.tsv'
        if pin is None:
            pin = digest(before[key][2])
        actual = preflight(root, name, pin)
        assert actual == allowed and snapshot(root) == before, (name, allowed)

    # app and spare share base. A dependency is never removed with its consumer.
    record = root / RECORD
    data = record.read_bytes().replace(b'\nfile\t', b'\ndependency\tbase\nfile\t', 1)
    record.write_bytes(data)
    expect('spare', True)
    expect('app')  # still requested in world
    expect('base')  # both dependents block it
    expect('spare', pin='0' * 64)
    alias = root.parent / 'alias'
    alias.symlink_to(root, target_is_directory=True)
    assert not preflight(alias, 'spare', digest(data))
    root.chmod(0o755)
    expect('spare')
    root.chmod(0o700)
    base = root / 'state/packages/base.tsv'
    original = base.read_bytes()
    base.write_bytes(original.replace(b'\nfile\t', b'\ndependency\tspare\nfile\t', 1))
    expect('spare')  # cycle
    base.write_bytes(original)

    payload = root / STAGE / 'usr/local/share/spare/payload.txt'
    original = payload.read_bytes()
    mode = stat.S_IMODE(payload.stat().st_mode)
    payload.write_bytes(b'X' + original[1:])
    expect('spare')
    payload.write_bytes(original)
    payload.chmod(mode ^ 0o100)
    expect('spare')
    payload.chmod(mode)
    sentinel = root / 'keep'
    sentinel.write_bytes(original)
    payload.rename(root / 'held')
    expect('spare')
    payload.symlink_to(sentinel)
    expect('spare')
    payload.unlink()
    payload.hardlink_to(sentinel)
    expect('spare')
    payload.unlink()
    (root / 'held').rename(payload)
    payload.parent.rename(root / 'outside-stage')
    payload.parent.symlink_to(root / 'outside-stage', target_is_directory=True)
    expect('spare')
    payload.parent.unlink()
    (root / 'outside-stage').rename(payload.parent)
    for name in ['.replacement', '.removal', STAGE + '/unowned']:
        extra = root / name
        extra.mkdir()
        expect('spare')
        extra.rmdir()
    assert sentinel.read_bytes() == original
    expect('spare', True)


def model_intent(snapshot, request):
    # The immutable preflight snapshot stands in for validated object bindings.
    return request + b':' + digest(repr(sorted(snapshot.items())).encode()).encode()


def classify(before, observed, request, pin):
    """Recognize only exact checkpoints. Progress models proven cleanup effects."""
    intent = model_intent(before, request)
    if digest(intent) != pin:
        return 'unknown'
    record = before[RECORD][2].decode().splitlines()
    files = [row.split('\t')[3] for row in record if row.startswith('file\t')]
    dirs = {str(parent) for f in files for parent in Path(f).parents}
    order = files + sorted(dirs - {'.'}, key=lambda d: (-len(Path(d).parts), d)) + ['']
    # The progress tuple stands for a backend-confirmed prefix bound to this
    # request. An absent file on its own never proves an unlink succeeded.
    receipt = 'removals/' + pin
    if receipt + '/intent' in observed:
        expected = {path: entry for path, entry in before.items()
                    if path not in (RECORD, STAGE) and not path.startswith(STAGE + '/')}
        expected[receipt + '/intent'] = intent
        expected[receipt + '/record'] = before[RECORD]
        expected[receipt + '/progress'] = tuple(order)
        return 'complete' if observed == expected else 'unknown'

    evidence = observed.get('.removal/progress', ())
    if not isinstance(evidence, tuple) or evidence != tuple(order[:len(evidence)]):
        return 'unknown'
    progress = len(evidence)

    # Project each legal location from the pinned preflight snapshot.
    expected = before.copy()
    expected['.removal/intent'] = intent
    if not progress and observed == expected:
        return 'move stage'
    for path in before:
        if path == STAGE or path.startswith(STAGE + '/'):
            expected[PAYLOAD + path[len(STAGE):]] = expected.pop(path)
    if not progress and observed == expected:
        return 'commit'
    expected[SAVED] = expected.pop(RECORD)
    if progress:
        expected['.removal/progress'] = evidence
    for relative in order[:progress]:
        del expected[str(Path(PAYLOAD) / relative)]
    if observed == expected:
        return 'publish receipt' if progress == len(order) else 'cleanup'
    return 'unknown'


def check_recovery(root):
    before = snapshot(root)
    request = b'request-1'
    intent = model_intent(before, request)
    pin = digest(intent)
    tree = before.copy()
    progress = []

    def check(outcome):
        prior = tree.copy()
        assert classify(before, tree, request, pin) == outcome, outcome
        assert classify(before, tree, request, '0' * 64) == 'unknown'
        assert tree == prior
        for path in ['.', 'keep', 'state/world', 'state/packages/app.tsv',
                     'state/packages/base.tsv', 'stage/base/usr/local/share/base/payload.txt']:
            assert tree[path] == before[path]
            assert classify(before, {**tree, path: b'changed'}, request, pin) == 'unknown'

    check('unknown')  # no intent or receipt
    tree['.removal/intent'] = intent
    check('move stage')
    original = tree[STAGE]
    tree[STAGE] = (*original[:-1], original[-1] + 1)  # substituted directory
    check('unknown')
    tree[STAGE] = original
    tree['.removal/intent'] = b'other request'
    check('unknown')
    tree['.removal/intent'] = intent
    # Fixed fixture paths are independent of the model's record-derived order.
    paths = ['usr/local/share/spare/file with spaces.txt',
             'usr/local/share/spare/payload.txt', 'usr/local/share/spare',
             'usr/local/share', 'usr/local', 'usr', '']
    for suffix in paths:
        tree[str(Path(PAYLOAD) / suffix)] = tree.pop(str(Path(STAGE) / suffix))
    check('commit')
    tree[SAVED] = tree[RECORD]
    check('unknown')  # conflicting copies
    del tree[RECORD]
    check('cleanup')
    last = PAYLOAD + '/' + paths[1]
    tree[last] = b'local edit'
    check('unknown')
    tree[last] = before[STAGE + '/' + paths[1]]
    for suffix in paths:
        del tree[str(Path(PAYLOAD) / suffix)]
        check('unknown')  # absent without a confirmed effect
        progress.append(suffix)
        tree['.removal/progress'] = tuple(progress)
        check('cleanup' if suffix else 'publish receipt')
    receipt = 'removals/' + pin
    tree[receipt + '/intent'] = tree.pop('.removal/intent')
    check('unknown')  # incomplete receipt
    tree[receipt + '/record'] = tree.pop(SAVED)
    check('unknown')
    tree[receipt + '/progress'] = tree.pop('.removal/progress')
    check('complete')
    check('complete')  # response lost, same receipt and post-state
    fresh = model_intent(before, b'request-2')
    assert classify(before, tree, b'request-2', digest(fresh)) == 'unknown'
    tree[receipt + '/progress'] = tuple(reversed(progress))
    check('unknown')
    tree[receipt + '/progress'] = tuple(progress)
    tree[receipt + '/record'] = b'wrong record'
    check('unknown')
    tree[receipt + '/record'] = before[RECORD]
    tree.update(before)
    check('unknown')  # no replay over an identical reinstall


if __name__ == '__main__':
    if not __debug__:
        raise SystemExit('assertions required')
    source = Path(sys.argv[1]).resolve()
    if (source.parent.parent != REPO or not source.parent.name.startswith('.pkg-mgr-state-test.')
            or source.name != 'private root'):
        raise SystemExit('run through tests/package-state.sh')
    original = snapshot(source)
    if any(not (stat.S_ISDIR(entry[0]) or stat.S_ISREG(entry[0]))
           for path, entry in original.items() if path != '.'):
        raise SystemExit('expected only ordinary fixture files and directories')
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve() / 'copy'
        shutil.copytree(source, root, symlinks=True)
        check_inputs(root)
        check_recovery(root)
    assert snapshot(source) == original
    print('Removal model passed: verified leaf, refusals, interruption cuts and receipt replay')
