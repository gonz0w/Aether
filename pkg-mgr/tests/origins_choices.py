#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Read-only package choice inspection for the pkg-mgr host tools."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import origins_source_record as source
from origins_source_record import Invalid, fields, need, token

HELP = """Inspect one package choice and its local input bytes without applying it.
Usage: python3 -B tests/origins_choices.py PACKAGE PACKAGES PREVIEW SHA256 BASE SELECTION [SERIES]
Arguments: exact package ID, absolute package directory, absolute preview file,
           independent SHA-256 pins for preview bytes, base and selection,
           absolute series file only for an overlay.
Options: --help, --version
Example: run python3 -B tests/origins-choice-cases.py for synthetic examples.
Limits: host inspection only. No extraction, builds, replacement or admission.
Recovery: check the selected inputs and pins. See docs/ORIGINS-CHOICES.md.
"""

# (version, supports optional manuals, optional correction)
DRAFTS = {
    'desktop/xorg-server': ('21.1.26', False, None),
    'desktop/xtrans': ('1.6.0', False, None),
    'base/make': ('4.4.1', True, 'grep-status'),
    'base/dash': ('0.5.13.5', True, None),
    'base/toybox-dev': ('0.8.14', False, 'line-read'),
    'base/toybox': ('0.8.14', False, None),
    'base/wc': ('0.8.14', False, None),
}
BASE = 'package version inputs fixed'
SOURCE = ('record_type source_uri source_kind source_hash_alg source_hash source_size '
          'verification_result result_label')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def checked(path, pin, limit=source.MAX_BYTES):
    need(isinstance(pin, str) and source.DIGEST.fullmatch(pin), 'pin-invalid')
    # Stable caller-owned directories throughout inspection, as for source records.
    need(len(os.fsencode(path)) <= 4096 and len(path.parts) <= 64 and path.is_absolute()
         and '..' not in path.parts and
         not any(parent.is_symlink() for parent in reversed(path.parents)), 'path-invalid')
    raw = source.read_record(path)
    need(0 < len(raw) <= limit, 'limit-exceeded')
    need(sha(raw) == pin, 'identity-mismatch')
    return raw


def document(path, pin, limit):
    raw = checked(path, pin, limit)
    source.preflight(raw)
    try:
        value = json.loads(raw, object_pairs_hook=source.pairs, parse_int=source.integer,
                           parse_float=source.invalid_number, parse_constant=source.invalid_number)
    except (json.JSONDecodeError, UnicodeDecodeError, RecursionError):
        raise Invalid('format-invalid') from None
    source.leaves(value)
    return value


def check_inputs(packages, directory, selected, declared):
    package = selected['package']
    expected = {'source.kv', 'package.mk.in', 'phases.sh.in'}
    if package.startswith('base/toybox') or package == 'base/wc':
        expected.add('miniconfig')
    if package in ('desktop/xorg-server', 'desktop/xtrans'):
        expected = {'source.kv'}
    elif package == 'base/wc':
        expected.add('base/toybox/0.8.14/files/gpl-2.0.txt')
    elif package != 'base/make':
        expected.add('files/gpl-2.0.txt')
    inputs = selected['inputs']
    need(type(inputs) is dict and set(inputs) == expected, 'input-mismatch')
    for name, digest in inputs.items():
        root = packages if name.startswith('base/') else directory
        raw = checked(root / name, digest, 65536)
        if name == 'source.kv':
            fields(declared, SOURCE)
            need(all(type(v) is str for v in declared.values()), 'source-mismatch')
            record = ''.join(f'{k}={declared[k]}\n' for k in SOURCE.split()).encode('ascii')
            need(len(raw) <= 8192 and record == raw and declared['record_type'] == 'source'
                 and declared['source_kind'] == 'release-archive' and declared['source_uri']
                 and declared['source_hash_alg'] == 'sha256' and source.DIGEST.fullmatch(declared['source_hash'])
                 and re.fullmatch('[1-9][0-9]{0,8}', declared['source_size'])
                 and declared['verification_result'] == 'defer'
                 and declared['result_label'] == 'source-authenticity-not-proven', 'source-mismatch')


def choices(plan, selected, manuals, correction):
    profile = plan['profile']
    need(profile in ('default', 'lean'), 'choice-mismatch')
    defaults = {'docs': 'yes'} if manuals else {}
    if correction:
        defaults[correction] = 'no'
    decisions = plan['decisions']
    need(type(decisions) is dict and decisions.keys() == defaults.keys(), 'choice-mismatch')
    values = {}
    for name, default in defaults.items():
        row = decisions[name]
        fields(row, 'default value from')
        value = row['value']
        lean = name == 'docs' and profile == 'lean'
        expected = ('profile', 'no') if lean else ('default', default)
        need(row['default'] == default and value in ('yes', 'no') and
             (row['from'] == 'explicit' or (row['from'], value) == expected), 'choice-mismatch')
        values[name] = value
    env = {'ORIGINS_DOCS': values['docs']} if manuals else {}
    need(selected['options'] == values and selected['environment'] == env, 'choice-mismatch')
    return correction if values.get(correction) == 'yes' else None


def check_patches(selected, base, directory, correction, series):
    patches = selected['patches']
    source.array(patches, 0, 16)
    overlay = 'overlay' in selected
    need(overlay == (series is not None) and not (overlay and correction), 'patch-mismatch')
    if overlay:
        info = selected['overlay']
        fields(info, 'owner name sha256')
        token(info['owner'])
        token(info['name'])
        manifest = document(series, info['sha256'], 8192)
        fields(manifest, 'schema owner name package version base_sha256 patches')
        need(patches and info['owner'] != 'base' and manifest == dict(
            schema='origins-overlay-v1', owner=info['owner'], name=info['name'],
            package=selected['package'], version=selected['version'],
            base_sha256=base, patches=patches), 'overlay-mismatch')
        directory = series.parent
    else:
        need(len(patches) == int(bool(correction)), 'patch-mismatch')
    names, hashes = set(), set()
    for patch in patches:
        fields(patch, 'file sha256 license')
        name, digest = patch['file'], patch['sha256']
        if overlay:
            token(name)
            need(name.endswith('.patch'), 'patch-mismatch')
        else:
            need(name == f'files/{correction}.patch', 'patch-mismatch')
        source.text(patch['license'], 1, 64)
        source.text(digest, 64, 64)
        need(re.fullmatch('[A-Za-z0-9][A-Za-z0-9.+-]*', patch['license'])
             and name not in names and digest not in hashes, 'patch-mismatch')
        names.add(name)
        hashes.add(digest)
        checked(directory / name, digest)


def inspect(package, packages, preview, pin, base, selection, series=None):
    need(source.DIGEST.fullmatch(base) and source.DIGEST.fullmatch(selection), 'pin-invalid')
    plan = document(preview, pin, source.MAX_BYTES)
    fields(plan, 'schema status profile modification decisions source base_sha256 selection selection_sha256')
    need(plan['schema'] == 'origins-choices-v1' and plan['status'] == 'preview-only', 'unsupported')
    selected = plan['selection']
    need(type(selected) is dict)
    fields(selected, BASE + ' environment options patches' + (' overlay' if 'overlay' in selected else ''))
    need(package in DRAFTS and selected['package'] == package, 'package-mismatch')
    version, manuals, correction = DRAFTS[package]
    need(selected['version'] == version, 'package-mismatch')
    base_fields = {k: selected[k] for k in BASE.split()}
    need(base == plan['base_sha256'] == sha(source.canonical(base_fields)) and
         selection == plan['selection_sha256'] == sha(source.canonical(selected)), 'identity-mismatch')
    source.array(selected['fixed'], 1, 64)
    for setting in selected['fixed']:
        source.text(setting, 1, 128)
    need(len(set(selected['fixed'])) == len(selected['fixed']), 'choice-mismatch')
    directory = packages / package / version
    check_inputs(packages, directory, selected, plan['source'])
    enabled = choices(plan, selected, manuals, correction)
    kind = 'patches-selected' if selected['patches'] else 'vanilla'
    need(plan['modification'] == kind, 'patch-mismatch')
    check_patches(selected, base, directory, enabled, series)
    result = dict(schema='pkg-origins-choices-v1', status='inspection-only', package=package,
                  version=version, preview_sha256=pin, base_sha256=base, selection_sha256=selection,
                  options=[dict(name=k, value=v) for k, v in sorted(selected['options'].items())],
                  profile=plan['profile'], environment=selected['environment'], fixed=selected['fixed'],
                  patches=selected['patches'], modification=kind, source_sha256=plan['source']['source_hash'],
                  closure='unresolved', eligibility='not-evaluated')
    if series:
        result['overlay'] = selected['overlay']
    return result


def main(args):
    if args == ['--help']:
        print(HELP, end='')
        return 0
    if args == ['--version']:
        print('pkg-origins-choices 1.0 (host development)')
        return 0
    if len(args) not in (6, 7):
        print('[BLOCKED] PKG-CHOICES-USAGE: See --help.', file=sys.stderr)
        return 64
    pkg, packages, preview, pin, base, selection, *extra = args
    try:
        result = inspect(pkg, Path(packages), Path(preview), pin, base, selection,
                         Path(extra[0]) if extra else None)
        data = source.canonical(result)
        while data:
            count = os.write(1, data)
            if count <= 0:
                raise OSError('output made no progress')
            data = data[count:]
        return 0
    except Invalid as error:
        print('[BLOCKED] PKG-CHOICES-' + error.code.upper() +
              ': Check the requested package, files and independent pins.', file=sys.stderr)
        return 2
    except OSError:
        print('[FAILED] PKG-CHOICES-IO-ERROR: Check input paths and output delivery.', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
