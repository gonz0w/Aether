# SPDX-License-Identifier: BSD-2-Clause
"""Closed build-time selection for the two existing serial development policies."""
import hashlib
import json
import re
import stat

START = b'sys-init: Starting filesystem.\n'
LOCK = 'serial-boot.json'


def _object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate serial boot field')
    return result


def _read(path, limit):
    if path.is_symlink() or not stat.S_ISREG(path.stat().st_mode):
        raise ValueError('expected a regular serial boot input')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if not data or len(data) > limit:
        raise ValueError('invalid serial boot input size')
    return data


def _decode(raw):
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=_object)
    except (ValueError, RecursionError) as error:
        raise ValueError('invalid serial boot JSON') from error


def validate(plan, members=None):
    """Check a fixed dependency, never evaluate commands or resolve named grants."""
    if not isinstance(plan, dict) or set(plan) != {'schema', 'filesystem', 'zsh'} \
            or plan['schema'] != 'aether-serial-boot-v1':
        raise ValueError('expected a serial boot v1 plan')
    fs, shell = plan['filesystem'], plan['zsh']
    if not isinstance(fs, dict) or set(fs) != {'storage', 'sha256', 'replacements_after_exit'} \
            or fs['storage'] != 'private-pool':
        raise ValueError('filesystem requires the private pool')
    retries = fs['replacements_after_exit']
    if type(retries) is not int or retries not in (0, 2):
        raise ValueError('choose 0 for shutdown or 2 for the scripted replacement check')
    if not isinstance(shell, dict) or set(shell) != {'requires', 'terminal', 'sha256', 'restart'} \
            or (shell['requires'], shell['terminal'], shell['restart']) != ('filesystem.ready', 'serial', 'never'):
        raise ValueError('serial Zsh requires a ready filesystem and no shell restart')
    for service, name in ((fs, 'filesystem.elf'), (shell, 'zsh.elf')):
        pin = service['sha256']
        if not isinstance(pin, str) or not re.fullmatch('[a-f0-9]{64}', pin):
            raise ValueError(f'invalid service pin for {name}')
        if members is not None and members.get(name) != pin:
            raise ValueError(f'service image differs from boot plan for {name}')
    return retries


def read_plan(path):
    plan = _decode(_read(path, 4096))
    validate(plan)
    return plan


def verify_image(image, report):
    """Recheck the builder's exact local lock before allocating a session."""
    path = image / LOCK
    if 'serial_boot' not in report and not path.exists() and not path.is_symlink():
        return None
    raw = _read(path, 8192)
    if hashlib.sha256(raw).hexdigest() != report.get('source_artifact_lock_sha256'):
        raise ValueError('serial boot lock changed')
    lock = _decode(raw)
    if not isinstance(lock, dict) or lock.get('schema') != 'aether-r1-source-zsh-v1' \
            or not isinstance(lock.get('roles'), dict) or set(lock['roles']) != {'development'}:
        raise ValueError('invalid serial boot lock')
    entry = lock['roles']['development']
    if not isinstance(entry, dict) or not isinstance(entry.get('members'), dict):
        raise ValueError('missing serial boot identities')
    members = entry['members']
    if set(members) != {'filesystem.elf', 'zsh.elf', 'helper.elf', 'owner.bin', 'boot-data.bin'} \
            or members['helper.elf'] != members['zsh.elf'] \
            or not all(isinstance(pin, str) and re.fullmatch('[a-f0-9]{64}', pin) for pin in members.values()):
        raise ValueError('invalid serial boot identities')
    retries = validate(entry.get('serial_boot'), members)
    role = 'development-engine-restart' if retries else 'development'
    if report.get('role') != role or entry.get('mode', 'development') != role \
            or report.get('serial_boot') != entry['serial_boot']['schema']:
        raise ValueError('serial boot policy and image role differ')
    envelope = _read(image / 'envelope.bin', 16 * 1024 * 1024)
    if entry.get('envelope') != report.get('envelope_sha256') \
            or hashlib.sha256(envelope).hexdigest() != entry.get('envelope'):
        raise ValueError('serial boot envelope changed')
    return retries
