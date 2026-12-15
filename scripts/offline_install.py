#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Connect serial inventory and confirmed GPT to one offline root installation."""
import argparse
from contextlib import ExitStack
import json
from pathlib import Path
import re
import subprocess
import sys

from deps import ROOT
import native_installer as native
import storage_claim as claim
import storage_gpt as gpt
import storage_inventory as inventory
import storage_partition as partition
import storage_roots as roots

REVIEW = 'aether-offline-install-review-v1'
OBSERVED = 'aether-offline-install-observed-v1'


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, '[ERROR] Check required arguments. See docs/NATIVE-OFFLINE-INSTALL.md.\n')


def prepare(media, iso, record_pin):
    """Create the only disposable disk. No guest runs or GPT writes here."""
    media.mkdir(mode=0o700)
    image = roots.stage_image(iso, media / 'image', 'root-create', record_pin)
    if (image['pool_guid'] or image['leaf_guid']
            or 'first_boot_sha256' not in image['installation']):
        raise ValueError('Expected a fresh creation image with first-boot settings')
    native.prepare(media / 'inventory', inventory=True)
    native.prepare(media / 'gpt', inventory=True, gpt=True)
    inventory.prepare(media, gpt.DISK_BYTES)
    review = dict(schema=REVIEW, installation=image['installation'], root_build=roots.digest(media / 'image/root.json'),
                  root=json.loads((media / 'bindings.json').read_bytes()))
    for name in ('inventory', 'gpt'):
        directory = media / name
        with ExitStack() as stack:
            files = inventory.open_media(stack, media, iso=directory / 'image/aether.iso')
            records = inventory.observe(files)
        if records[1:] != review['root'][1:]:
            raise ValueError('Seed or target changed during preparation')
        roots.save_json(directory / 'bindings.json', records)
        review[name] = records
    gpt.prepare_plan(media / 'gpt', review['gpt'])
    review['plan_sha256'] = roots.digest(media / 'gpt/plan.bin')
    roots.save_json(media / 'review-install.json', review)
    print('Review SHA-256', roots.digest(media / 'review-install.json'))


def reviewed(media, pin):
    review = roots.checked_json(media / 'review-install.json', pin)
    if (review.get('schema') != REVIEW or set(review) != {
            'schema', 'installation', 'root_build', 'root', 'inventory', 'gpt', 'plan_sha256'}):
        raise ValueError('Unsupported installation review')
    for name in ('inventory', 'gpt', 'root'):
        records = review[name]
        partition.validate_records(records)
        if records[1:] != review['root'][1:]:
            raise ValueError('Different installation media')
        directory = media if name == 'root' else media / name
        iso = directory / 'image/aether.iso'
        if (iso.resolve(strict=True) != iso or inventory.identity(iso.lstat()) != records[0][:4]
                or roots.digest(iso) != records[0][4]):
            raise ValueError('A reviewed image changed')
    build = roots.checked_json(media / 'image/root.json', review['root_build'])
    if (build['installation'] != review['installation'] or build['iso_sha256'] != review['root'][0][4]
            or build['role'] != 'root-create'):
        raise ValueError('Wrong creation image')
    plan = claim.read_fixed(media / 'gpt/plan.bin', gpt.PLAN_BYTES)
    gpt.verify_plan(plan, review['gpt'], review['plan_sha256'])
    return review


def stopped(out, iso_pin, actions):
    stop = roots.checked_json(out / 'stop.json')
    if (not (out / 'passed').is_file() or stop['iso_sha256'] != iso_pin
            or stop['qemu_exit'] not in (0, -15) or [a[1] for a in stop['actions']] != actions):
        raise ValueError('Missing successful serial operation and stop')


def observation(media, pin, review):
    out = media / 'inventory/forward'
    records = review['inventory']
    stopped(out, records[0][4], ['inventory', 'cancel'])
    snapshot = claim.read_fixed(out / 'snapshot.bin', 112)
    generation = int.from_bytes(snapshot[8:16], 'little')
    if (not generation or snapshot != inventory.describe(records, (1, 2), generation)[0]
            or json.loads((out / 'after.json').read_bytes()) != records):
        raise ValueError('No matching unchanged inventory')
    return dict(schema=OBSERVED, review_sha256=pin, target_id=f'{records[2][0]:016x}', generation=f'{generation:016x}',
                plan_sha256=review['plan_sha256'], serial_sha256=roots.digest(out / 'serial.log'),
                stop_sha256=roots.digest(out / 'stop.json'))


def observe(media, pin):
    review = reviewed(media, pin)
    if json.loads((media / 'inventory/bindings.json').read_bytes()) != review['inventory']:
        raise ValueError('No eligible target matches the reviewed inventory')
    inventory.launch(native.boot, review['inventory'][0][4], 'forward', directory=media / 'inventory',
                     media=media, blank_bytes=gpt.DISK_BYTES)
    result = observation(media, pin, review)
    roots.save_json(media / 'observed.json', result)
    print('Inventory SHA-256', roots.digest(media / 'observed.json'))
    print('Blank target', result['target_id'], '512 MiB. Confirm only after reviewing the plan.')


def apply(media, observed_pin, target):
    observed = roots.checked_json(media / 'observed.json', observed_pin)
    if observed.get('schema') != OBSERVED:
        raise ValueError('Unsupported installation observation')
    pin = observed['review_sha256']
    review = reviewed(media, pin)
    if observed != observation(media, pin, review) or target != observed['target_id']:
        raise ValueError('Confirmation does not match the observed blank target')
    print('[INFO] Inventory verified. Checking the GPT claim for', target, file=sys.stderr, flush=True)
    directory = media / 'gpt'
    records = review['gpt']
    # The launcher consumes the attempt, locks the backing and compares the
    # entire current observation with these pins before passing the claim.
    gpt.launch(native.boot, records[0][4], review['plan_sha256'], directory=directory,
               media=media, reviewed=records)
    out = directory / 'run'
    stopped(out, records[0][4], ['inspect', 'preview', 'apply', 'inspect', 'close'])
    result = roots.checked_json(out / 'reconcile.json')
    after = result['after']
    if (result['boot_completed'] is not True or result['state'] != 'exact approved GPT'
            or result['before'] != records or after[:2] != records[:2]
            or after[2][:2] != records[2][:2] or result['target_sha256'] != after[2][4]):
        raise ValueError('Unconfirmed GPT outcome')
    plan = claim.read_fixed(out / 'plan.bin', gpt.PLAN_BYTES)
    gpt.verify_plan(plan, records, review['plan_sha256'])
    print('[INFO] GPT verified and guest stopped.', file=sys.stderr, flush=True)
    claim.write_new(media / 'guids.bin', plan[120:168])
    # Swap only the optical image. Do not call storage_roots.prepare, which
    # would seed a different disk. The creation launch rechecks under lock.
    args = argparse.Namespace(media=media, role='create', iso=None, creation_receipt_sha256=None,
                              install_record_sha256=review['installation']['record_sha256'])
    roots.plan(args, expected_records=[review['root'][0], *after[1:]])


def main():
    parser = Usage(description=__doc__, allow_abbrev=False,
                   epilog='Single use. See docs/NATIVE-OFFLINE-INSTALL.md for review and recovery.')
    parser.add_argument('--version', action='version', version='aether-offline-install 1')
    commands = parser.add_subparsers(dest='command', required=True)
    for action in ('prepare', 'inventory', 'apply'):
        cmd = commands.add_parser(action, allow_abbrev=False)
        cmd.add_argument('--media', type=Path, required=True, help='private directory under userland/build')
        if action == 'prepare':
            cmd.add_argument('--iso', type=Path, required=True, help='offline root-create ISO')
            cmd.add_argument('--install-record-sha256', required=True)
        elif action == 'inventory':
            cmd.add_argument('--review-sha256', required=True)
        else:
            cmd.add_argument('--inventory-sha256', required=True)
            cmd.add_argument('--confirm-target', required=True, help='WRITE GPT on this observed blank ID')
    args = parser.parse_args()
    media = args.media.absolute()
    if (media.parent != ROOT / 'userland/build' or media.resolve() != media
            or not re.fullmatch('[a-zA-Z0-9_-]+', media.name)
            or args.command != 'prepare' and media.stat().st_mode & 0o077):
        raise ValueError('Expected a private direct directory under userland/build')
    if args.command == 'prepare':
        prepare(media, args.iso, args.install_record_sha256)
    elif args.command == 'inventory':
        observe(media, args.review_sha256)
    else:
        apply(media, args.inventory_sha256, args.confirm_target)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, KeyError, TypeError, IndexError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print('[ERROR]', error, file=sys.stderr)
        print('Stop. Do not retry. Confirm QEMU has exited. Unconfirmed writes have unknown effects.',
              file=sys.stderr)
        sys.exit(1)
