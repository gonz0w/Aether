# SPDX-License-Identifier: BSD-2-Clause
"""Specialize the pinned Desktop CLI for the closed installed launch profile."""
from pathlib import Path
import re

import fit

HERE = Path(__file__).resolve().parent


def span(source, first, last):
    fit.check(source.count(first) == 1, first)
    at = source.index(first)
    return source[at:source.index(last, at)]


def command(module):
    src = (module / 'cmd/fvwmcommand/main.go').read_text()
    request = (module / 'cmd/fvwmcommand/request.go').read_text()
    # The read-only patch checks exact argv before parse. Only the two named
    # long options and short -f can reach this specialization. Keep the
    # original option consumption, dispatch, and correlated refusal status.
    options = span(src, 'type options struct', 'func usage')
    parser = span(src, 'func parse(', '// Socket discovery')
    parser = parser.replace('(options, error)', '(options, bool)')
    parser = parser.replace(span(parser, 'long :=', 'for len(args)'), '')
    parser = parser.replace(span(parser, 'if arg == "--"', 'for len(letters)'), '''letters := arg[1:]
        value, supplied := "", false
        if arg == "--request" { letters="R" }
        if arg == "--version" { letters="v" }
        ''')
    parser = re.sub(r'return o, (?:fmt.Errorf|errors.New).*', 'return o, false', parser)
    parser = parser.replace('return o, nil', 'return o, true')
    run = span(src, 'func run(args', 'func main()')
    run = run.replace(span(run, 'input io.Reader', ') int {'), '').replace('args []string, ', 'args []string')
    run = run.replace(span(run, 'o, err := parse', 'switch o.action'), '''o, ok := parse(args)
        if !ok {return 2}
        ''')
    run = run.replace(span(run, 'case "help":', 'case "version":'), '')
    run = run.replace('fmt.Fprintln(output, "FvwmCommand", version)', 'if !output("FvwmCommand "+version+"\\n") {return 1}')
    run = run.replace('if err := requestOnce(o, output, getenv); err != nil {', 'if !requestOnce(o) {')
    run = re.sub(r'\s*fmt.Fprintln\(diagnostic,.*', '', run)
    once = request[request.index("func requestOnce("):]
    once = once.replace(span(once, ', output io.Writer', 'if envelope.Reply.Status'), ''') bool {
        if !query(o.socket, o.request) {return false}
        ''').replace('envelope.Reply.Status == "error"', 'statusError()')
    once = re.sub('return errors.New.*', 'return false', once).replace('return nil', 'return true')
    return (src[:src.index('package main')] + span(src, 'const filesQuery', 'type options') +
            options + parser + run + once).replace('func ', '//go:nosplit\nfunc ')


def assemble(stage, root, faults=False):
    base = (root / 'installed/client.go').read_text()
    # Share the checked 32-byte SK codec and authenticated startup validation.
    base = base[:base.index('//go:nosplit\nfunc send(')] + span(
        base, '//go:nosplit\nfunc validate(', '//go:nosplit\nfunc main()')
    base = base.replace('func exchange(', 'func rpc(')
    base = base.replace('var socket int32\n', '')
    base = base.replace('if writing {', 'if !withinDeadline() {return false}\n\t\tif writing {')
    shared = (HERE.parent / 'bounded/exchange.go').read_text().split('package main', 1)[1]
    adapter = (HERE / 'adapter.go').read_text().split('package main', 1)[1]
    if faults:
        entry = (HERE / 'faults.go.in').read_text().split('package main', 1)[1]
        adapter = adapter[:adapter.index('//go:nosplit\nfunc main()')] + entry
    text = base + shared + adapter + command(stage / 'module')
    (stage / 'main.go').write_text(text)


def inspect_code(symbols, code):
    from installed.build import inspect_code as installed
    return installed(symbols, code, fvwm=True)
