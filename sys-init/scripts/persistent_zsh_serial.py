# SPDX-License-Identifier: BSD-2-Clause
"""Bounded foreground serial transfer for the persistent Zsh recipe."""

from contextlib import contextmanager
import os
import importlib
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
RESCUE_PROMPT = b'AETHER-RESCUE> '
POWER_INPUTS = (b'echo ARMED\r', b'echo pending >>/home/live; echo DONE\r')
POWER_TRACE_ARGS = ('-trace', 'enable=virtio_blk_handle_write')
POWER_TRACE = re.compile(rb'virtio_blk_handle_write vdev (?:0[xX])?[0-9a-fA-F]+ '
                         rb'req (?:0[xX])?[0-9a-fA-F]+ sector (0|[1-9][0-9]*) '
                         rb'nsectors ([1-9][0-9]*)\r?\n')
POWER_ECHO = POWER_INPUTS[-1][:-1] + b'\r\n'
POWER_DECORATION = b'%' + b' ' * 78 + b'\r \r'
RESCUE_TR = (
    b'echo "$0|$ZSH_VERSION|$-|$HOME|$ENV|$TERM|$ZDOTDIR"\r',
    b"/bin/tr -d '[:space:]'; echo \"TR $?\"\r",
    b'A b\tC\r 7 z\r',
    b'\x04',
    b'exit 0\r',
)
# Shell text, admission pages, exit status and canonical records before Ctrl-D.
SET_CASES = (
    (b'chmod 600 /missing', 59, 1, b''),
    (b'cmp /missing /absent', 64, 2, b''),
    (b'cp /missing /absent', 70, 1, b''),
    (b'find /missing -print', 129, 1, b''),
    (b'ls /missing', 85, 2, b''),
    (b'mv /missing /absent', 71, 1, b''),
    (b'rm /missing', 60, 1, b''),
    (b'stty -a', 60, 1, b''),
    (b"tr -d '[:space:]'", 55, 0, RESCUE_TR[2]),
    (b'sed s/old/new/g', 91, 0, b'old old\r'),
    (b'sha256sum', 58, 0, b'abc\r'),
    (b'tail -n 2', 63, 0, b'a\rb\rc\r'),
    (b'grep -F Aether', 112, 0, b'No\rAether yes\r'),
    (b'sort --parallel=1 -S 64K', 82, 0, b'z\ra\rz\r'),
    (b"awk '{print $1}'", 108, 0, b'Alpha beta\r'),
)


def set_inputs():
    yield RESCUE_TR[0]
    for command, _, _, records in SET_CASES:
        yield b'/bin/' + command + b'; echo "' + command.split()[0] + b' $?"\r'
        if records:
            yield records + b'\x04'
    yield b'exit 0\r'


RESCUE_SET = tuple(set_inputs())
TOYBOX_STEPS = (
    (b'/bin/true; echo "TRUE $?"\r', b'TRUE 0', 0),
    (b'/bin/false; echo "FALSE $?"\r', b'FALSE 1', 1),
    (b"/bin/printf 'TOOL:%s:%d\\n' ok 7; echo \"PRINTF $?\"\r", b'TOOL:ok:7\nPRINTF 0', 0),
    (b'/bin/echo TOOLS ok; echo "ECHO $?"\r', b'TOOLS ok\nECHO 0', 0),
    (b'/bin/[ yes = yes ]; echo "BRACKET $?"\r', b'BRACKET 0', 0),
    (b'/bin/pwd; echo "PWD $?"\r', b'/\nPWD 0', 0),
    (b'/bin/basename /a/b; echo "BASE $?"\r', b'b\nBASE 0', 0),
    (b'/bin/dirname /a/b; echo "DIR $?"\r', b'/a\nDIR 0', 0),
    (b'/bin/test -e /missing; echo "TEST $?"\r', b'TEST 1', 1),
    (b'/bin/cat /missing; echo "CAT $?"\r', b'cat: /missing: Permission denied\nCAT 1', 1),
    (b'/bin/head /missing; echo "HEAD $?"\r', b'head: /missing: Permission denied\nHEAD 1', 1),
    (b'/bin/wc /missing; echo "WC $?"\r', b'wc: /missing: Permission denied\nWC 1', 1),
    (b'/bin/mkdir /missing; echo "MKDIR $?"\r', b"mkdir: '/missing': Permission denied\nMKDIR 1", 1),
    (b'/bin/rmdir /missing; echo "RMDIR $?"\r', b'rmdir: /missing: Permission denied\nRMDIR 1', 1),
    (b'/bin/ln /missing /new; echo "LN $?"\r',
     b"ln: cannot create hard link from '/missing' to '/new': Function not implemented\nLN 1", 1),
    (b'/bin/mktemp -q /tmp/rXXXXXX; echo "MKTEMP $?"\r', b'MKTEMP 1', 1),
)
RESCUE_COMPLETE = RESCUE_SET[:-1] + tuple(row[0] for row in TOYBOX_STEPS) + RESCUE_SET[-1:]
TR_EXEC = b'AETHER RESCUE EXEC v=1\n'
TR_ECHO = b'A b\tC\r\n 7 z\r\n'
RESCUE_LIFECYCLE = (
    b'echo "START $0 $- $$ ${saved-fresh}"; saved=kept\r',
    b'echo WAIT; read answer; echo BAD\r',
    b'\x03',
    b'echo "AFTER $? $$ $saved"\r',
    b'\x04',
)
RESCUE_PAUSE = (RESCUE_LIFECYCLE[1], b'\x03', b'echo $?\r')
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
        self.power_cut = False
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
        if self.power_cut:
            self.observe_power(name)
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

    def observe_power(self, name):
        if self.overflow:
            raise ValueError('serial capture limit exceeded')
        record = self.record
        if record.get('power_kill_sent') or 'power_command_uart_offset' not in record:
            return
        start = record['power_command_uart_offset']
        echoed = bytes(self.uart[start:])
        if name == 'stdout':
            if not POWER_ECHO.startswith(echoed) and not echoed.startswith(POWER_ECHO):
                raise ValueError('unexpected power-cut command echo')
            if len(echoed) >= len(POWER_ECHO):
                if echoed != POWER_ECHO:
                    raise ValueError('power-cut command completed before trace')
                if 'power_trace_at_echo' not in record:
                    record['power_echo_uart_end'] = len(self.uart)
                    record['power_trace_at_echo'] = len(self.data['stderr'])
        if name != 'stderr' or 'power_trace_at_echo' not in record or self.pending:
            return
        raw = self.data['stderr']
        offset = record['power_trace_at_echo']
        # A partial line that began before the echo cannot become fresh later.
        if offset and raw[offset - 1:offset] != b'\n':
            end = raw.find(b'\n', offset)
            if end < 0:
                return
            offset = end + 1
        match = re.search(rb'(?m)^' + POWER_TRACE.pattern, raw[offset:])
        if match is None:
            return
        power_trace_lines(bytes(raw[:offset + match.end()]))
        if (not record.get('power_group_owned') or record.get('pid') != self.child.pid
                or record.get('pgid') != self.child.pid or record.get('sid') != self.child.pid
                or exited(self.child)):
            raise RuntimeError('power-cut group ownership or liveness unconfirmed')
        if bytes(self.uart[start:]) != POWER_ECHO:
            raise ValueError('power-cut command completed before trace')
        os.killpg(self.child.pid, signal.SIGKILL)
        record.update(power_kill_sent=True, stop_signal_sent=True, power_signal=int(signal.SIGKILL),
                      power_trace_match=[offset + match.start(), offset + match.end()],
                      power_trace_uart_offset=len(self.uart))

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
                prompt_times=None, *, power_cut=False, power_recovery=None):
    recovery = importlib.import_module('run-development') if power_recovery is not None else None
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

        if power_cut and record.get('power_kill_sent'):
            return 'power-cut'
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
        if ready_marker == RESCUE_PROMPT and stage < len(inputs) and inputs[stage] == b'\x03':
            marker = b'\r\nWAIT\r\n'
        if inputs == RESCUE_TR and stage in (2, 3):
            marker = TR_EXEC if stage == 2 else TR_ECHO
            if RESCUE_PROMPT in raw[prompt_cursor:] or b'NATIVE terminal slot=2' in raw[prompt_cursor:]:
                raise RuntimeError('tr stopped before data and EOF')
        if inputs in (RESCUE_SET, RESCUE_COMPLETE) and stage < len(inputs) and inputs[stage].endswith(b'\x04'):
            marker = TR_EXEC
            if RESCUE_PROMPT in raw[prompt_cursor:] or b'NATIVE terminal slot=2' in raw[prompt_cursor:]:
                raise RuntimeError('rescue command stopped before data and EOF')
        prompt = raw.find(marker, prompt_cursor)
        if prompt >= 0:
            if recovery is not None and stage:
                recovery.check_power_response(bytes(raw), record['input_stages'], power_recovery, prompt)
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
                if power_cut:
                    record['input_stages'][-1]['stderr_offset'] = len(transfer.data['stderr'])
                    if stage == len(POWER_INPUTS) - 1:
                        armed = raw[record['input_stages'][0]['uart_offset']:prompt]
                        if armed not in (b'echo ARMED\r\nARMED\r\n', b'echo ARMED\r\nARMED\r\n' + POWER_DECORATION):
                            raise ValueError('power-cut arming response differs')
                        record['power_command_uart_offset'] = len(raw)
                        record['power_trace_at_command'] = len(transfer.data['stderr'])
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
        # Drain late evidence without triggering a cut after the session ends.
        transfer.power_cut = False
    for signum in ((None,) if record.get('power_kill_sent') else (signal.SIGTERM, signal.SIGKILL)):
        if (transfer is None or not transfer.sources) and exited(child):
            break
        if owned and signum is not None:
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
            recovery_install=False, prompt_times=None, record_stop=False, power_cut=False, power_recovery=None):
    """Run one reviewed command. Return observed UART and host transport facts."""
    if power_recovery is not None:
        recovery = importlib.import_module('run-development')
        if (power_recovery not in recovery.POWER_RECOVERY_MODES or manual or failure or framed
                or import_timing or pass_fds or compiler_manual or terminal_check is not None
                or recovery_install or power_cut or ready_marker != RESCUE_PROMPT
                or stdout_limit != LIMITS['stdout']
                or inputs != recovery.step_inputs(recovery.name_steps(power_recovery, list(recovery.POWER_NAMES)))):
            raise ValueError('power recovery requires its fixed checked serial workload')
    if type(power_cut) is not bool:
        raise ValueError('invalid power-cut selection')
    if power_cut and (manual or failure or framed or import_timing or pass_fds or compiler_manual
            or terminal_check is not None or recovery_install or inputs != POWER_INPUTS
            or ready_marker != RESCUE_PROMPT or stdout_limit != LIMITS['stdout']
            or not power_command(argv)):
        raise ValueError('power cut requires the fixed rescue write and trace command')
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
    if terminal_check is None and b'\x03' in inputs and inputs != RESCUE_LIFECYCLE:
        at = inputs.index(b'\x03')
        if (framed or ready_marker != RESCUE_PROMPT or pass_fds or at == 0
                or inputs[at-1:at+2] != RESCUE_PAUSE or inputs.count(b'\x03') != 1
                or any(type(line) is not bytes or not 1 <= len(line) <= 64 or not line.endswith(b'\r')
                       or any(c < 32 or c > 126 for c in line[:-1])
                       for line in inputs if line != b'\x03')):
            raise ValueError('invalid rescue pause')
    elif inputs in (RESCUE_LIFECYCLE, RESCUE_TR, RESCUE_SET, RESCUE_COMPLETE):
        if framed or ready_marker != RESCUE_PROMPT or pass_fds:
            raise ValueError('rescue controls require the dedicated unframed console')
    elif terminal_check is None and any(type(item) is not bytes or not 1 <= len(item) <= 71 or (not item.endswith(b'\r')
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
    if power_recovery is not None:
        record['power_recovery_mode'] = power_recovery
    if power_cut:
        record.update(power_cut=True, power_command=list(argv), power_inputs_hex=[line.hex() for line in POWER_INPUTS],
                      power_ready_hex=RESCUE_PROMPT.hex())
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
                if power_cut:
                    record['power_group_owned'] = owned
                    transfer.power_cut = True
                if child.stdin is not None:
                    os.set_blocking(child.stdin.fileno(), False)
                record['terminal'] = run_session(transfer, started, deadline, manual, failure, inputs,
                                                 pending_signal, ready_marker, session_seconds, terminal_check,
                                                 prompt_times, power_cut=power_cut, power_recovery=power_recovery)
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
        if power_cut:
            record['power_trace_hex'] = bytes(transfer.data['stderr']).hex()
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
    if power_cut and record['status'] == 'complete':
        try:
            check_power_cut(raw, record)
        except ValueError as error:
            record.update(status='failed', error=str(error))
    return raw, record


def power_command(argv):
    return (isinstance(argv, (list, tuple)) and all(isinstance(arg, str) for arg in argv)
            and tuple(argv[-2:]) == POWER_TRACE_ARGS
            and sum(arg.startswith('-trace') for arg in argv) == 1)


def power_trace_lines(raw):
    matches = list(POWER_TRACE.finditer(raw))
    if (not matches or b''.join(match.group() for match in matches) != raw
            or any(int(match[i]) > (1 << 64) - 1 for match in matches for i in (1, 2))):
        raise ValueError('unexpected QEMU trace bytes')
    return matches


def check_power_cut(raw, transport):
    """Replay one exact, unacknowledged rescue-write cut from retained bytes."""
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    require(isinstance(raw, bytes) and len(raw) <= LIMITS['stdout'], 'invalid power-cut UART')
    require(isinstance(transport, dict), 'invalid power-cut transport')
    require(transport.get('power_cut') is True and power_command(transport.get('power_command'))
            and transport.get('power_inputs_hex') == [line.hex() for line in POWER_INPUTS]
            and transport.get('power_ready_hex') == RESCUE_PROMPT.hex(), 'power-cut command differs')
    require(transport.get('status') == 'complete' and transport.get('terminal') == 'power-cut'
            and all(transport.get(key) is True for key in ('host_stop_confirmed', 'group_absent',
                'capture_complete', 'stdout_eof', 'stderr_eof', 'stop_signal_sent', 'power_group_owned', 'power_kill_sent'))
            and transport.get('returncode') == -int(signal.SIGKILL)
            and transport.get('power_signal') == int(signal.SIGKILL)
            and not any(key in transport for key in ('error', 'stop_error', 'terminal_error', 'host_terminal'))
            and not transport.get('hangup_sent') and not transport.get('capture_overflow'),
            'power-cut teardown or capture unconfirmed')
    pid = transport.get('pid')
    require(type(pid) is int and pid > 1 and pid == transport.get('pgid') == transport.get('sid'),
            'power-cut group ownership differs')
    elapsed = transport.get('elapsed_seconds')
    require(transport.get('session_seconds') == SESSION_SECONDS and transport.get('total_seconds') == TOTAL_SECONDS
            and type(elapsed) in (int, float) and 0 <= elapsed < TOTAL_SECONDS
            and transport.get('stdout_limit_bytes') == LIMITS['stdout'], 'power-cut limits differ')
    stages = transport.get('input_stages')
    require(isinstance(stages, list) and len(stages) == len(POWER_INPUTS)
            and transport.get('input_bytes') == sum(map(len, POWER_INPUTS))
            and raw.count(RESCUE_PROMPT) == 2, 'power-cut input stages differ')
    for stage, command in zip(stages, POWER_INPUTS):
        require(isinstance(stage, dict), 'invalid power-cut input stage')
        require(all(type(stage.get(key)) is int for key in ('prompt_offset', 'uart_offset', 'stderr_offset'))
                and stage['prompt_offset'] >= 0
                and stage['uart_offset'] == stage['prompt_offset'] + len(RESCUE_PROMPT)
                and raw[stage['prompt_offset']:stage['uart_offset']] == RESCUE_PROMPT
                and stage.get('input_bytes') == stage.get('accepted_bytes') == len(command),
                'power-cut command was not accepted at its prompt')
    first, final = stages
    prompt_seconds = transport.get('first_prompt_seconds')
    require(transport.get('first_prompt_offset') == first['prompt_offset']
            and type(prompt_seconds) in (int, float) and 0 <= prompt_seconds < FIRST_PROMPT_SECONDS
            and first['uart_offset'] < final['prompt_offset'], 'power-cut prompt order differs')
    armed = raw[first['uart_offset']:final['prompt_offset']]
    require(armed in (b'echo ARMED\r\nARMED\r\n', b'echo ARMED\r\nARMED\r\n' + POWER_DECORATION),
            'power-cut arming response differs')
    require(raw[final['uart_offset']:] == POWER_ECHO
            and transport.get('power_command_uart_offset') == final['uart_offset']
            and transport.get('power_echo_uart_end') == transport.get('power_trace_uart_offset') == len(raw)
            and not any(marker in raw for marker in (b'AETHER PANIC:', b'NATIVE fault ', b'FS UNCERTAIN',
                b'NATIVE init halted', b'AETHER NATIVE BLOCK PASS', b'AETHER DEVELOPMENT OWNER')),
            'power-cut write completed or UART differs')
    require(isinstance(transport.get('power_trace_hex'), str)
            and len(transport['power_trace_hex']) <= 2 * LIMITS['stderr'], 'power trace exceeds limit')
    try:
        trace = bytes.fromhex(transport['power_trace_hex'])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('invalid retained power trace') from error
    require(trace.hex() == transport['power_trace_hex'] and len(trace) <= LIMITS['stderr']
            and transport.get('stderr_bytes') == len(trace)
            and transport.get('stderr_hex') == trace[-4096:].hex(), 'power trace capture differs')
    command_at, echo_at = transport.get('power_trace_at_command'), transport.get('power_trace_at_echo')
    require(type(command_at) is int and type(echo_at) is int and 0 <= command_at <= echo_at <= len(trace)
            and final['stderr_offset'] == command_at and 0 <= first['stderr_offset'] <= command_at,
            'power trace boundaries differ')
    matches = power_trace_lines(trace)
    fresh = next((match for match in matches if match.start() >= echo_at), None)
    require(fresh is not None and transport.get('power_trace_match') == [fresh.start(), fresh.end()],
            'no fresh virtual block write after the final echo')
    return dict(power_cut=True, write_trace=fresh.group().decode('ascii'),
                command_uart_offset=final['uart_offset'], export='unverified', clean_halt=False)
