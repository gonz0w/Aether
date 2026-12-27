# SPDX-License-Identifier: BSD-2-Clause
"""Bounded foreground serial transfer for the persistent Zsh recipe."""

from contextlib import contextmanager
import os
import errno
import re
import resource
import select
import signal
import subprocess
import termios
import time
import tty


FIRST_PROMPT_SECONDS = 60
SESSION_SECONDS = 330
TOTAL_SECONDS = 360
STOP_SECONDS = 9
PROMPT = b'AETHER-ZSH> '
INTERRUPT_CHECK = b'print SHOULD_NOT_RUN\x03'
STARTUP_FAILURE = b'AETHER PANIC: native supervisor terminated'
HALT = re.compile(rb'(?:\A|\n)NATIVE init halted ticks=[0-9]+ idle=[0-9]+ '
                  rb'reclaimed=[0-9]+\nAETHER NATIVE BLOCK PASS\n')
LIMITS = {'stdout': 65536, 'stderr': 4 * 1024 * 1024}
TTY_FOREGROUND = b'AETHER TTY FOREGROUND v=1\n'
TTY_HANGUP = b'\xff\x00'
TERMINAL_INPUTS = (
    b'pkg import; print "IMPORT $?"\r',
    b'/pkg/bytecount --decimal; print "TTYCOUNT $?"\r',
    b'abc\r\x04',
    b'/pkg/bytecount --decimal; print "TTYINT $?"\r',
    b'\x03',
    b'print -u2 TTYERR; print TTYAFTER; exit 0\r',
)
TERMINAL_MARKERS = (PROMPT, PROMPT, TTY_FOREGROUND, PROMPT, TTY_FOREGROUND, PROMPT)

PIPELINE_READY = b'AETHER TTY PIPELINE v=1\n'
PIPELINE_INPUTS = (
    b'pkg import; pkg import wc; print "PIMPORT $?"\r',
    b'print -r -- alpha beta > a; print "PSEED $?"\r',
    b'/pkg/bytecount --decimal < a | /pkg/wc -l > b\r',
    b'print "PIPE $?"; cat b; print "PREAD $?"\r',
    b'v=$(/pkg/bytecount --decimal < a); print "SUB $v $?"\r',
    b'/pkg/bytecount --decimal < a | /pkg/wc -c\r',
    b'print "BAD $?"; cat b; print "PKEEP $?"\r',
    b'/pkg/bytecount --decimal | /pkg/wc -l\r',
    b'\x03',
    b'print "PINT $?"; print "AFTER $v"\r',
    b'/pkg/bytecount --decimal < a; print "PFOLLOW $?"\r',
    b'print -u2 PERR; exit 0\r',
)
PIPELINE_MARKERS = (PROMPT,) * 8 + (PIPELINE_READY,) + (PROMPT,) * 3


def frame_input(data):
    return data.replace(b'\xff', b'\xff\xff')


IMPORT_TIMING_PREFIXES = (b'NATIVE MEMORY admitted slot=', b'NATIVE terminal slot=',
                          b'NATIVE CLEANUP v=1 slot=')


@contextmanager
def terminal(manual):
    if not manual:
        yield
        return
    if not os.isatty(0) or not os.isatty(1):
        raise ValueError('manual serial input requires a foreground terminal')
    if os.ttyname(0) != os.ttyname(1) or os.tcgetpgrp(0) != os.getpgrp():
        raise ValueError('manual serial input requires foreground ownership')
    mode = termios.tcgetattr(0)
    blocking = os.get_blocking(1)
    restoration = {'restored': False}
    try:
        tty.setraw(0, termios.TCSANOW)
        os.set_blocking(1, False)
        yield restoration
    finally:
        errors = []
        for name, restore in (
                ('output flags', lambda: os.set_blocking(1, blocking)),
                ('terminal modes', lambda: termios.tcsetattr(0, termios.TCSANOW, mode)),
                ('pending input', lambda: termios.tcflush(0, termios.TCIFLUSH))):
            try:
                restore()
            except (OSError, termios.error) as error:
                errors.append(name + ': ' + str(error))
        restoration['restored'] = not errors
        if errors:
            restoration['errors'] = errors
            raise OSError('host terminal restoration unconfirmed: ' + ', '.join(errors))


@contextmanager
def interrupts():
    pending = []
    saved = {}
    try:
        def remember(signum, _):
            if not pending:
                pending.append(signum)

        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            saved[signum] = signal.signal(signum, remember)
        yield pending
    finally:
        for signum, handler in saved.items():
            signal.signal(signum, handler)


def set_child_limits(file_limit):
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (file_limit, file_limit))


def group_absent(pid):
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return True
    return False


def exited(child):
    # Peek without reaping. An exited leader may still have group members and
    # its unreaped PID protects the ownership of the original process group.
    return os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT) is not None


class Transfer:
    def __init__(self, child, record, manual, stdout_limit=LIMITS['stdout'], *, timing_started=None, framed=False):
        self.child = child
        self.record = record
        self.manual = manual
        self.framed = framed
        self.input_ended = False
        self.sources = {child.stdout.fileno(): 'stdout', child.stderr.fileno(): 'stderr'}
        self.data = {name: bytearray() for name in LIMITS}
        self.stdout_limit = stdout_limit
        self.overflow = set()
        self.displayed = 0
        self.display_disabled = False
        self.pending = b''
        self.input_fd = child.stdin.fileno() if child.stdin is not None else None
        self.timing_started = timing_started
        self.timing_line_start = 0
        if timing_started is not None:
            record['uart_host_timing'] = dict(schema='aether-import-uart-host-timing-v1',
                clock='host-monotonic-elapsed', origin='capture-start',
                timestamp='read-completing-line', fields=['line_start', 'line_end', 'elapsed_us'],
                units=['bytes', 'bytes', 'microseconds'], events=[],
                last_complete_line_offset=0, stdout_truncated=False)

    @property
    def uart(self):
        return self.data['stdout']

    def pump(self, deadline, *, operator_input=False, display=True):
        reads = list(self.sources)
        writes = []
        if operator_input and not self.pending and not self.input_ended:
            reads.append(0)
        if self.pending:
            writes.append(self.input_fd)
        if display and self.manual and not self.display_disabled and self.displayed < len(self.uart):
            writes.append(1)
        readable, writable, _ = select.select(reads, writes, [], min(.05, max(0, deadline - time.monotonic())))
        if time.monotonic() >= deadline:
            return
        for fd in readable:
            self.read(fd)
        for fd in writable:
            self.write(fd)

    def read(self, fd):
        try:
            block = os.read(fd, 4096)
        except BlockingIOError:
            return
        except OSError as error:
            if fd == 0 and self.manual and self.framed and error.errno == errno.EIO:
                self.hangup()
                return
            raise
        if fd == 0:
            if not block:
                if not self.framed:
                    raise OSError('operator input ended before guest shutdown')
                self.hangup()
                return
            self.pending = frame_input(block) if self.framed else block
            return
        name = self.sources[fd]
        elapsed = (time.monotonic() - self.timing_started
                   if name == 'stdout' and block and self.timing_started is not None else None)
        if not block:
            del self.sources[fd]
            self.record[name + '_eof'] = True
            return
        buffer = self.data[name]
        limit = self.stdout_limit if name == 'stdout' else LIMITS['stderr']
        room = limit - len(buffer)
        previous_size = len(buffer)
        buffer.extend(block[:room])
        if len(block) > room:
            self.overflow.add(name)
        if elapsed is not None:
            timing = self.record['uart_host_timing']
            timing['stdout_truncated'] = name in self.overflow
            # Scan only newly retained bytes. Offsets reference the exact UART;
            # no second line buffer, copied payload or unbounded event source.
            at = previous_size
            while True:
                end = buffer.find(b'\n', at)
                if end < 0:
                    break
                if any(buffer.startswith(prefix, self.timing_line_start, end)
                       for prefix in IMPORT_TIMING_PREFIXES):
                    timing['events'].append([self.timing_line_start, end + 1, int(elapsed * 1_000_000)])
                at = self.timing_line_start = end + 1
            timing['last_complete_line_offset'] = self.timing_line_start

    def hangup(self):
        if self.manual:
            self.display_disabled = True
            self.record['display_abandoned'] = True
        if not self.input_ended:
            self.pending += TTY_HANGUP
            self.input_ended = True
            self.record['hangup_sent'] = False

    def write(self, fd):
        try:
            if fd == 1:
                if self.display_disabled:
                    return
                self.displayed += os.write(fd, self.uart[self.displayed:self.displayed + 4096])
            else:
                count = os.write(fd, self.pending)
                self.pending = self.pending[count:]
                if self.input_ended and not self.pending:
                    self.record['hangup_sent'] = True
                self.record['input_bytes'] += count
                if not self.manual:
                    self.record['input_stages'][-1]['accepted_bytes'] += count
        except BlockingIOError:
            return
        except OSError as error:
            if fd == 1 and self.manual and self.framed and error.errno in (errno.EIO, errno.EPIPE, errno.ENXIO):
                self.record['display_error'] = str(error)
                self.hangup()
                return
            raise


def run_session(transfer, started, deadline, manual, failure, inputs, pending_signal,
                ready_marker=PROMPT, session_seconds=SESSION_SECONDS, terminal_check=None,
                prompt_times=None):
    record = transfer.record
    prompt_by = started + FIRST_PROMPT_SECONDS
    active_until = min(deadline, started + session_seconds) - STOP_SECONDS
    prompt_cursor = 0
    stage = 0
    while True:
        if pending_signal:
            if transfer.framed and pending_signal == [signal.SIGHUP]:
                transfer.hangup()
                pending_signal.clear()
            else:
                raise RuntimeError('host signal ' + str(pending_signal[0]))
        if transfer.overflow:
            raise ValueError('serial capture limit exceeded')
        now = time.monotonic()
        if now >= active_until:
            raise TimeoutError('serial session deadline')
        if 'first_prompt_offset' not in record and now >= prompt_by:
            raise TimeoutError('first prompt or startup failure deadline')

        raw = transfer.uart
        lines = raw.split(b'\n')[:-1]
        panics = [line for line in lines if line.startswith(b'AETHER PANIC:')]
        if panics:
            if failure and panics == [STARTUP_FAILURE] and PROMPT not in raw:
                return 'startup-failure'
            raise RuntimeError('unexpected guest panic')
        if HALT.search(raw):
            if failure or stage != len(inputs) or transfer.pending:
                raise RuntimeError('guest halt before selected input completed')
            return 'halt'
        if not transfer.sources or exited(transfer.child):
            raise RuntimeError('emulator exited before terminal marker')

        markers = PIPELINE_MARKERS if terminal_check == 'pipeline' else TERMINAL_MARKERS
        marker = markers[stage] if terminal_check in ('terminal', 'pipeline') and stage < len(inputs) else ready_marker
        prompt = raw.find(marker, prompt_cursor)
        if prompt >= 0:
            if failure:
                raise RuntimeError('unexpected prompt during storage startup failure')
            if 'first_prompt_offset' not in record:
                record.update(first_prompt_offset=prompt, first_prompt_seconds=now - started)
            if stage < len(inputs):
                if transfer.pending or raw.find(marker, prompt + len(marker)) >= 0:
                    raise RuntimeError('guest prompt repeated before input was accepted')
                if prompt_times is not None:
                    prompt_times.append(now - started)
                record['input_stages'].append({'prompt_offset': prompt, 'uart_offset': len(raw),
                                               'input_bytes': len(inputs[stage]), 'accepted_bytes': 0})
                data = inputs[stage]
                transfer.pending = (TTY_HANGUP if terminal_check == 'hangup' else
                                    frame_input(data) if transfer.framed else data)
                if terminal_check == 'hangup':
                    transfer.input_ended = True
                    record['hangup_sent'] = False
                stage += 1
            prompt_cursor = prompt + len(marker)
        until = active_until if 'first_prompt_offset' in record else min(active_until, prompt_by)
        transfer.pump(until, operator_input=manual and 'first_prompt_offset' in record)


def stop(child, transfer, record, owned, deadline):
    """Stop the original group before reaping and distinguish stop from EOF."""
    if child.stdin is not None:
        child.stdin.close()
    if transfer is not None:
        transfer.pending = b''
    for signum in (signal.SIGTERM, signal.SIGKILL):
        if (transfer is None or not transfer.sources) and exited(child):
            break
        if owned:
            try:
                os.killpg(child.pid, signum)
                record['stop_signal_sent'] = True
            except ProcessLookupError:
                pass
            except PermissionError:
                # Some hosts reject a group signal after its leader exits.
                # Reap only once and still require the group to be absent.
                if not exited(child):
                    raise
        phase_end = min(deadline, time.monotonic() + 3)
        while time.monotonic() < phase_end:
            if (transfer is None or not transfer.sources) and exited(child):
                break
            if transfer is None:
                time.sleep(min(.05, max(0, phase_end - time.monotonic())))
            else:
                transfer.pump(phase_end, display=False)
        if (transfer is None or not transfer.sources) and exited(child):
            break
    record['returncode'] = child.wait(timeout=max(0, deadline - time.monotonic()))
    record['group_absent'] = group_absent(child.pid)
    record['host_stop_confirmed'] = record['group_absent']
    if transfer is not None:
        while transfer.sources and time.monotonic() < deadline:
            transfer.pump(deadline, display=False)
        while transfer.manual and not transfer.display_disabled and transfer.displayed < len(transfer.uart) and time.monotonic() < deadline:
            transfer.pump(deadline)


def capture(argv, *, file_limit, manual=False, failure=False, inputs=(), ready_marker=PROMPT,
            stdout_limit=LIMITS['stdout'], import_timing=False, pass_fds=(), compiler_manual=False, framed=False, terminal_check=None,
            recovery_install=False, prompt_times=None, record_stop=False):
    """Run one reviewed command. Return observed UART and host transport facts."""
    if type(framed) is not bool or terminal_check not in (None, 'terminal', 'hangup', 'pipeline'):
        raise ValueError('invalid framed terminal selection')
    if terminal_check is not None and (not framed or manual or failure):
        raise ValueError('terminal checks require scripted framed input')
    expected = {'terminal': TERMINAL_INPUTS, 'hangup': (TTY_HANGUP,), 'pipeline': PIPELINE_INPUTS}
    if terminal_check is not None and inputs != expected[terminal_check]:
        raise ValueError('unexpected terminal check input')
    if type(stdout_limit) is not int or stdout_limit not in (LIMITS['stdout'], 128 * 1024, 512 * 1024):
        raise ValueError('invalid serial stdout limit')
    if type(import_timing) is not bool or import_timing and (manual or failure or inputs):
        raise ValueError('import timing requires a fixed noninteractive command')
    if stdout_limit != LIMITS['stdout'] and (manual or failure or inputs):
        raise ValueError('expanded serial stdout requires a fixed noninteractive command')
    if (manual and failure) or ((manual or failure) and inputs):
        raise ValueError('select one serial input mode')
    if type(compiler_manual) is not bool or compiler_manual and not manual:
        raise ValueError('extended compiler session requires manual input')
    if terminal_check is None and any(type(item) is not bytes or not 1 <= len(item) <= 71 or (not item.endswith(b'\r')
           and item != INTERRUPT_CHECK)
           for item in inputs):
        raise ValueError('invalid fixed serial input')
    if signal.getsignal(signal.SIGCHLD) != signal.SIG_DFL:
        raise ValueError('default SIGCHLD required for direct-child ownership')

    session_seconds, total_seconds = (900, 930) if compiler_manual else (SESSION_SECONDS, TOTAL_SECONDS)
    if type(recovery_install) is not bool:
        raise ValueError('invalid recovery install selection')
    if recovery_install:
        from recovery_workload import INSTALL
        if (not framed or manual or failure or terminal_check is not None or inputs != INSTALL
                or pass_fds or import_timing or stdout_limit != LIMITS['stdout']):
            raise ValueError('extended recovery time requires the fixed Make install')
        session_seconds, total_seconds = 450, 480
    started = time.monotonic()
    deadline = started + total_seconds
    child = transfer = host_terminal = None
    owned = False
    record = dict(status='failed', terminal=None, group_absent=False, host_stop_confirmed=False,
                  stdout_eof=False, stderr_eof=False, stop_signal_sent=False, input_bytes=0,
                  input_stages=[], qemu_process_file_limit=file_limit, stdout_limit_bytes=stdout_limit)
    record.update(session_seconds=session_seconds, total_seconds=total_seconds)
    try:
        with interrupts() as pending_signal, terminal(manual) as host_terminal:
            try:
                child = subprocess.Popen(argv, stdin=subprocess.PIPE if manual or inputs else subprocess.DEVNULL,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         start_new_session=True, close_fds=True, pass_fds=pass_fds,
                                         preexec_fn=lambda: set_child_limits(file_limit),
                                         env={'PATH': '/usr/bin:/bin', 'LC_ALL': 'C'})
                record['pid'] = child.pid
                transfer = Transfer(child, record, manual, stdout_limit,
                                    timing_started=started if import_timing else None, framed=framed)
                pgid, sid = os.getpgid(child.pid), os.getsid(child.pid)
                record.update(pgid=pgid, sid=sid)
                owned = pgid == sid == child.pid and child.pid != os.getpgrp()
                if not owned:
                    raise RuntimeError('emulator did not enter its own group and session')
                if child.stdin is not None:
                    os.set_blocking(child.stdin.fileno(), False)
                record['terminal'] = run_session(transfer, started, deadline, manual, failure, inputs,
                                                 pending_signal, ready_marker, session_seconds, terminal_check,
                                                 prompt_times)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
                record['error'] = str(error)
            finally:
                if child is not None:
                    try:
                        stopping = time.monotonic()
                        stop_by = min(deadline, started + session_seconds, stopping + STOP_SECONDS)
                        if record_stop:
                            record['stop_started_seconds'] = stopping - started
                        stop(child, transfer, record, owned, stop_by)
                    except (OSError, subprocess.SubprocessError) as error:
                        record['stop_error'] = str(error)
                    finally:
                        child.stdout.close()
                        child.stderr.close()
    except (OSError, ValueError, termios.error) as error:
        record['terminal_error'] = str(error)

    if host_terminal is not None:
        record['host_terminal'] = host_terminal
    raw = bytes(transfer.uart) if transfer is not None else b''
    if transfer is not None:
        record['capture_overflow'] = sorted(transfer.overflow)
        record['stderr_hex'] = bytes(transfer.data['stderr'][-4096:]).hex()
        record['stderr_bytes'] = len(transfer.data['stderr'])
        if manual:
            record['display_complete'] = transfer.displayed == len(raw)
    record['elapsed_seconds'] = time.monotonic() - started
    record['capture_complete'] = (
        transfer is not None and not transfer.overflow and record['stdout_eof'] and record['stderr_eof']
    )
    if (record['terminal'] and record['host_stop_confirmed'] and record['capture_complete']
            and record['stop_signal_sent']
            and (record.get('display_complete', True)
                 or framed and record.get('hangup_sent') and record.get('display_abandoned'))
            and not any(key in record for key in ('error', 'stop_error', 'terminal_error'))
            and record['elapsed_seconds'] < total_seconds):
        record['status'] = 'complete'
    return raw, record
