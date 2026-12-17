#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Build and consume one private ABI24 session runtime in a fresh package root."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys
import tarfile
import time

REPO = Path(__file__).resolve().parents[1]
SYSTEM = REPO.parent
sys.path[:0] = [str(REPO / 'mk'), str(SYSTEM / 'userland/experiments/session-runtime')]
import package_link
import session_state

NAME = 'aether-session-runtime'
ARCHIVE = '5389197b0041870d939fe621550a95f1890771377e2d75cb7687f9f8c9d1e2d6'
ARCHIVE_BYTES = 1022460
ZIG = '71cc3995a7586753ebf82c66dfb8bef43df446517550678781834586a960f8c9'
LIMIT = 4 * 1024**2


def new_work(name, parent=REPO / 'work'):
    work = parent / name
    # This path also becomes a Make variable and a repository-relative evidence reference.
    if (not re.fullmatch(r'session24-[A-Za-z0-9_-]+', name)
            or not re.fullmatch(r'[/A-Za-z0-9_.+-]+', str(work))
            or parent.resolve() != parent):
        raise ValueError('expected a safe session24-NAME under pkg-mgr/work')
    parent.mkdir(exist_ok=True)
    work.mkdir(mode=0o700)
    return work


def unpack(archive, work):
    if archive.is_symlink() or not archive.is_file():
        raise ValueError('expected a regular archive')
    with archive.open('rb') as stream:
        raw = stream.read(ARCHIVE_BYTES + 1)
    if len(raw) != ARCHIVE_BYTES or hashlib.sha256(raw).hexdigest() != ARCHIVE:
        raise ValueError('expected the pinned ABI24 archive')
    # Parse only after verifying the independent archive pin. No tar extraction,
    # support-script imports or duplicate SDK tree in the compiler search path.
    with tarfile.open(fileobj=io.BytesIO(raw), mode='r:gz') as bundle:
        members = {}
        for item in bundle:
            if (not item.isreg() or item.mode != 0o644 or item.name in members
                    or item.name.startswith('/') or set(item.name.split('/')) & {'', '.', '..'}):
                raise ValueError('unexpected archive member')
            members[item.name] = bundle.extractfile(item).read()
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in members.items()}
    expected = ''.join(f'{digest}  {name}\n' for name, digest in sorted(hashes.items())
                       if name != 'SHA256SUMS').encode()
    if (len(hashes) != 574 or hashes.get('SHA256SUMS') != package_link.SEAL_SHA256
            or members['SHA256SUMS'] != expected):
        raise ValueError('source inventory mismatch')
    with (work / 'candidate.tar.gz').open('xb') as copy:
        copy.write(raw)
    source = work / 'source'
    (source / 'sdk/empty-root').mkdir(parents=True)
    for name, data in members.items():
        if not name.startswith('sdk/stage/usr/'):
            path = source / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    return hashes


def group_absent(pid):
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return True
    return False


def runner(work, commands):
    # The compiler and SDK helpers are trusted, synchronous, offline tools.
    # Keep their streams on disk under the same live limit as their output files.
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', HOME=str(work), TMPDIR=str(work),
               ZIG_GLOBAL_CACHE_DIR=str(work / 'zig-global'),
               ZIG_LOCAL_CACHE_DIR=str(work / 'zig-local'))
    deadline = time.monotonic() + 295

    def limits():
        resource.setrlimit(resource.RLIMIT_FSIZE, (LIMIT, LIMIT))
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

    def run(label, argv):
        argv = list(map(str, argv))
        started = time.monotonic()
        stop = min(deadline, started + (180 if label == 'loader' else 60))
        if started >= stop or not Path(argv[0]).is_absolute():
            raise ValueError('command deadline exhausted or missing absolute tool')
        row = dict(label=label, argv=argv, exit=None, group_absent=False,
                   tool_sha256=package_link.sha(argv[0]), timeout=stop - started)
        commands.append(row)
        stdout = work / f'{label}.stdout'
        stderr = work / f'{label}.stderr'
        with stdout.open('xb') as out, stderr.open('xb') as err:
            child = subprocess.Popen(argv, cwd=REPO, env=env, stdin=subprocess.DEVNULL,
                                     stdout=out, stderr=err, start_new_session=True,
                                     preexec_fn=limits)
            try:
                row.update(pid=child.pid, process_group=child.pid, cleanup='unresolved')
                while not os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT):
                    if time.monotonic() >= stop:
                        raise subprocess.TimeoutExpired(argv, stop - started)
                    time.sleep(0.01)
            finally:
                # WNOWAIT keeps the session leader reserved until any surviving
                # workers have been signalled. Never signal a reaped group.
                held = os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT)
                disposition = 'complete'
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                    disposition = 'descendant-stopped' if held else 'interrupted'
                except ProcessLookupError:
                    pass
                except PermissionError:
                    # The selected host rejects signals to an exited leader
                    # with no remaining workers. Confirm absence after reap.
                    if held is None:
                        raise
                end = time.monotonic() + 5
                while True:
                    pid, status = os.waitpid(child.pid, os.WNOHANG)
                    if pid == child.pid:
                        child.returncode = row['exit'] = os.waitstatus_to_exitcode(status)
                        break
                    if time.monotonic() >= end:
                        raise ValueError('unresolved command cleanup')
                    time.sleep(0.01)
                while not group_absent(child.pid) and time.monotonic() < end:
                    time.sleep(0.01)
                row['group_absent'] = group_absent(child.pid)
                if row['group_absent']:
                    row['cleanup'] = disposition
                row['seconds'] = round(time.monotonic() - started, 4)
                row['stderr_tail'] = stderr.read_bytes()[-1024:].decode(errors='replace')
                row['stdout_sha256'] = package_link.sha(stdout)
                row['stderr_sha256'] = package_link.sha(stderr)
        if (row['cleanup'] != 'complete' or row['exit']
                or max(stdout.stat().st_size, stderr.stat().st_size) >= LIMIT):
            raise ValueError(f'{label} failed, inspect the command receipt')
        return stdout.read_bytes()

    return run

def check_loader(output, zig, run):
    if package_link.sha(zig) != ZIG:
        raise ValueError('unexpected Zig tool')
    parser = SYSTEM / 'kernel/native_elf.zig'
    checker = output / 'check.zig'
    checker.write_text('''const elf = @import("native_elf");
comptime {
    @setEvalBranchQuota(100000);
    for (.{ "parent.elf", "helper.elf" }) |name| {
        const bytes = @embedFile(name);
        _ = elf.parse(bytes) catch @compileError(name ++ " rejected");
        if (elf.parse(bytes[0..63])) |_| {
            @compileError("truncated ELF accepted");
        } else |err| {
            if (err != error.InvalidImage) @compileError("unexpected rejection");
        }
    }
}
''')
    run('loader', [zig, 'build-obj', '-fno-emit-bin', '--dep', 'native_elf',
                   f'-Mroot={checker}', f'-Mnative_elf={parser}'])
    return dict(parser_sha256=package_link.sha(parser), checker_sha256=package_link.sha(checker),
                zig_sha256=ZIG, accepted=package_link.ELF_SHA256, truncated='InvalidImage')


def write(path, data):
    with path.open('x') as stream:
        json.dump(data, stream, indent=2, sort_keys=True)
        stream.write('\n')


def qualify(work, archive, bundle, zig, report):
    run = runner(work, report['commands'])
    report['archive_sha256'] = ARCHIVE
    members = unpack(archive, work)
    source = work / 'source'
    root = session_state.init_sdk(work, bundle, run)
    sdk = root / 'stage/aether-musl-sdk/usr/local/lib/aether-sdk/musl-native-experimental/usr'
    report['sdk'] = dict(record=session_state.SDK_RECORD, descriptor=session_state.SDK_DESCRIPTOR,
                         target=session_state.SDK_TARGET)
    stage = root / 'stage' / NAME
    objects = stage / 'usr/local/lib' / NAME
    objects.mkdir(parents=True)
    build = package_link.build(source, sdk, objects, run)
    build['archive_sha256'] = ARCHIVE
    build['sdk_record_sha256'] = session_state.SDK_RECORD
    build['builder_sha256'] = package_link.sha(package_link.__file__)
    meta = stage / session_state.METADATA
    meta.mkdir(parents=True)
    write(meta / 'inputs.json', build)
    licenses = stage / 'usr/local/share/licenses' / NAME
    licenses.mkdir(parents=True)
    for name in ('LICENSE', 'sdk/COPYRIGHT.musl'):
        (licenses / Path(name).name).write_bytes((source / name).read_bytes())
    # Prebuilt dash belongs to the application and remains outside the runtime.
    # Bind its full input inventory and notices in the consumer evidence.
    report['prebuilt'] = {key: value for key, value in members.items()
                          if key.startswith('producer/') or key.endswith(('.a', '.o'))}
    if package_link.sha(work / 'candidate.tar.gz') != ARCHIVE:
        raise ValueError('source archive changed before registration')
    pin = session_state.register(work, run)
    report['runtime_record_sha256'] = pin
    output = work / 'consumer'
    output.mkdir()
    registered = json.loads((meta / 'inputs.json').read_bytes())
    if registered != build:
        raise ValueError('registered inputs differ from build receipt')
    consumer = package_link.link(source, sdk, objects, output, registered, run)
    write(work / 'consumer.json', consumer)
    report['consumer_sha256'] = package_link.sha(work / 'consumer.json')
    report['loader'] = check_loader(output, zig, run)
    session_state.verify(root, pin, run)
    report['complete'] = True
    return pin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path, help='pinned ABI24 candidate.tar.gz')
    parser.add_argument('sdk_bundle', type=Path, help='existing aether-musl-sdk directory bundle')
    parser.add_argument('name', help='fresh session24-NAME under pkg-mgr/work')
    parser.add_argument('--zig', required=True, type=Path, help='pinned Zig 0.16.0 executable')
    args = parser.parse_args()
    report = dict(profile=package_link.PROFILE, complete=False, commands=[])
    try:
        work = new_work(args.name)
        try:
            pin = qualify(work, args.archive.absolute(), args.sdk_bundle.absolute(),
                          args.zig.absolute(), report)
        except BaseException as error:
            report['failure'] = str(error)
            raise
        finally:
            write(work / 'result.json', report)
        print(f'verified\t{NAME}\t{session_state.VERSION}\t{pin}')
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'session-package-error: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
