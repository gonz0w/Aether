#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Prepare a single sealed scripted bytecount input directory before ISO review."""
import argparse
import importlib
import json
from pathlib import Path

import package_import_payload as payload
import removal_request as request

image = importlib.import_module('build-persistent-zsh')
digest = image.digest


def seal(args):
    removal = args.role == 'removal'
    role = 'import' if removal else args.role
    if removal != (args.request is not None) or removal != (args.request_sha256 is not None):
        raise ValueError('only removal requires both request inputs')
    pins = (request.DESCRIPTOR, request.TARGET)
    members = payload.read_inputs(args.inputs)
    reference = payload.pack(role, members, pins=pins)[0]
    if digest(members[12]) != request.RECORD:
        raise ValueError('wrong installed package record')
    files = dict(zip(payload.NAMES, members, strict=True))
    row = {}
    if removal:
        files['removal-request.bin'] = request.read(args.request, args.request_sha256)
        row.update(mode='native-package-removal-v1', removal_request_sha256=args.request_sha256)
    for directory, kind, name in ((args.engine, 'engine', 'filesystem.elf'),
                                  (args.owner, 'owner', 'owner.bin')):
        meta = json.loads(image.read_member(directory, kind + '.json', 256 * 1024))
        data = image.read_member(directory, name)
        if (meta['role'] != args.role or digest(data) != meta[kind + '_sha256']
                or meta.get('removal_request_sha256') != args.request_sha256):
            raise ValueError('linked role, executable or request mismatch')
        info = meta['package_import']
        if info['phase'] != payload.ROLES.index(role) + 1:
            raise ValueError('wrong linked package phase')
        if kind == 'owner' and meta['reference_sha256'] != digest(reference):
            raise ValueError('wrong linked reference')
        inputs = info['files'] if kind == 'engine' else meta['inputs']
        if (set(inputs) != set(payload.NAMES)
                or any(inputs[key]['sha256'] != digest(files[key]) for key in inputs)):
            raise ValueError('linked input set mismatch')
        files[name] = data
    shell = image.read_member(args.apps, 'import-zsh.elf')
    if digest(shell) != 'e3cf4037429d1b21ec9184e8da0551cd90c521b0d9450340df84f4cc78d9bb54':
        raise ValueError('wrong scripted shell')
    files['zsh.elf'] = files['helper.elf'] = shell
    raw = image.compose_envelope(role, files['filesystem.elf'], dict(files, **{'boot-data.bin': reference}))
    row.update(envelope=digest(raw), members={key: digest(data) for key, data in files.items()})
    lock = json.dumps(dict(schema='aether-r1-source-zsh-v1', roles={role: row}), sort_keys=True).encode()
    args.output.mkdir(mode=0o700)
    for name, data in files.items():
        (args.output / name).write_bytes(data)
    (args.output / 'artifacts.json').write_bytes(lock)
    image.source_envelope(role, args.output, lock_sha256=digest(lock), import_pins=pins,
                          removal=files.get('removal-request.bin'))
    return digest(lock)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('role', choices=(*payload.ROLES, 'removal'))
    parser.add_argument('output', type=Path)
    for name in ('apps', 'engine', 'owner', 'inputs'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--request', type=Path)
    parser.add_argument('--request-sha256')
    try:
        print(seal(parser.parse_args()))
    except (KeyError, ValueError, OSError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
