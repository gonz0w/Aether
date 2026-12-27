#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""One opt-in, offline wc recipe rehearsal. No target execution or installation."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import origins_wc as wc
import origins_wc_headers as h
import origins_wc_link as link
import origins_wc_stage as stage
from origins_wc import require
from origins_wc_headers import sha

DIST = 'toybox-0.8.14.tar.gz'
# Use the package manager's own Make include and quoting rules.
QUERY = b""".PHONY: wc-bindings
wc-bindings:
\t@printf '%s\\n' $(foreach key,PKGNAME PKGVERSION PREFIX DISTNAME LOCAL_SOURCE SOURCE_TARGET SOURCE_METADATA PHASE_SCRIPT,$(call quote,$($(key))))
"""


def freeze(origins, archive, out):
    for folder, pins in [(Path('tools'), wc.TOOLS), (wc.RECIPE, wc.FILES)]:
        (out / folder).mkdir(parents=True)
        for name, pin in pins.items():
            (out / folder / name).write_bytes(wc.pinned(origins / folder / name, 16384, pin))
    (out / DIST).write_bytes(wc.pinned(archive, 3618474, wc.ARCHIVE))


def bind(out, archive):
    recipe = out / wc.RECIPE
    template = recipe / 'package.mk.in'
    wc.pinned(template, 16384, wc.FILES['package.mk.in'])
    args = ['make', '-s', '-f', 'mk/pkg.mk', '-f', '-', f'RECIPE={template}',
            f'ORIGINS_PACKAGE_DIR={recipe}', f'LOCAL_SOURCE={archive}', 'wc-bindings']
    env = dict(PATH='/usr/bin:/bin', LC_ALL='C', TMPDIR=str(out), HOME=str(out))
    record = dict(argv=args, cwd=str(wc.PKG), env=env, timeout=60, stdin=QUERY.decode('ascii'))

    def retain(status, stdout, stderr):
        (out / 'make.stdout').write_bytes(stdout or b'')
        (out / 'make.stderr').write_bytes(stderr or b'')
        (out / 'make.json').write_bytes(wc.encode(dict(record, status=status)))

    try:
        result = subprocess.run(args, cwd=wc.PKG, input=QUERY, capture_output=True, env=env, timeout=60)
    except subprocess.TimeoutExpired as error:
        retain('timeout', error.stdout, error.stderr)
        raise
    except OSError as error:
        retain('launch-error', b'', str(error).encode())
        raise
    retain(result.returncode, result.stdout, result.stderr)
    result.check_returncode()
    expected = ['wc', '0.8.14', '/usr', DIST, str(archive), str(archive),
                str(recipe / 'source.kv'), str(recipe / 'phases.sh.in')]
    require(result.stdout == ('\n'.join(expected) + '\n').encode('ascii'), 'wrong wc recipe bindings')


def budget(path, mib):
    require(sum(p.lstat().st_size for p in path.rglob('*')) <= mib << 20, 'scratch budget exceeded')


def finish(out, sdk, lock, header_pin):
    prior, trial = out / 'generation', out / 'native'
    wc.pinned(prior / 'headers.json', 16384, header_pin)
    args = argparse.Namespace(origins=out, archive=out / DIST, sdk=sdk, lock=lock,
                              prior=prior, pin=header_pin, out=trial)
    raw = link.build(args)
    pin = sha(raw)
    wc.pinned(trial / 'link.json', 16384, pin)
    require(json.loads(raw)['headers'] == header_pin, 'wrong header receipt')
    budget(trial, 512)
    registration = stage.register(trial, pin, out / 'root')
    result = wc.encode(dict(schema='pkg-mgr-wc-handoff-v1', source_authority='not-enrolled',
                            recipe=wc.FILES, archive=wc.ARCHIVE, headers=header_pin, link=pin,
                            registration=registration))
    pending = out / 'handoff.pending'
    with pending.open('xb') as stream:
        stream.write(result)
    budget(out, 656)
    pending.rename(out / 'handoff.json')
    return result


def rehearse(origins, archive, sdk, lock, out):
    require(re.fullmatch(r'/[a-zA-Z0-9_./-]+', str(out)), 'unsafe recipe path')
    require(not any(k in os.environ for k in ('AETHER_MAKE_RECIPES', 'AETHER_DEVELOPMENT_CC')),
            'unexpected provider overrides')
    wc.fresh(out)
    freeze(origins, archive, out)
    bind(out, out / DIST)
    link.sdk_check.toolchain(lock, sdk)
    prior = out / 'generation'
    # generate requires the precise pre-link stop and verifies the dispatch table.
    src, info = h.generate(out, out / DIST, sdk, prior)
    header_pin = sha(h.publish(prior, src, info))
    budget(prior, 128)
    return finish(out, sdk, lock, header_pin)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--approved-handoff-trial', action='store_true', required=True)
    for field in ('origins', 'archive', 'sdk', 'lock', 'out'):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    sys.stdout.buffer.write(rehearse(args.origins, args.archive, args.sdk, args.lock, args.out))
