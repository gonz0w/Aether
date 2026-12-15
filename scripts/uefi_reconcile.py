#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Inspect a stopped QEMU disk after interrupted EFI staging. Never write or boot it."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys

import storage_inventory as inventory
import storage_partition as partition
import storage_roots as roots
import uefi_stage as stage

SCHEMA = 'aether-esp-inspection-v1'


class Blocked(ValueError):
    """Only fixed diagnostic text is safe to display."""


def scan(disk, before, preview_pin):
    """Compare the cold disk with the current disk, substituting zeros only in the ESP."""
    cold = hashlib.sha256()
    whole = hashlib.sha256()
    efi = hashlib.sha256()
    zero = bytes(stage.CHUNK)
    blank = True
    for offset in range(0, stage.DISK_BYTES, stage.CHUNK):
        data = stage.read_at(disk, offset, stage.CHUNK)
        whole.update(data)
        if stage.START <= offset < stage.START + stage.SIZE:
            blank = blank and data == zero
            efi.update(data)
            cold.update(zero)
        else:
            cold.update(data)
    if cold.hexdigest() != before[4]:
        raise Blocked('Bytes outside the EFI partition differ from the verified cold disk.')
    state = 'partial or different'
    if blank:
        state = 'blank'
    elif efi.hexdigest() == preview_pin:
        state = 'matches preview'
    return dict(schema=SCHEMA, backing=before[0], disk_sha256=whole.hexdigest(),
                efi=state, efi_sha256=efi.hexdigest(), boot_allowed=False, retry_allowed=False)


def inspect(media, cold_pin, selection_pin, preview_pin):
    media = media.absolute()
    attempt = media / 'esp-stage'
    if (media.parent != stage.ROOT / 'userland/build' or media.resolve(strict=True) != media
            or media.stat().st_uid != os.getuid() or media.stat().st_mode & 0o077
            or attempt.resolve(strict=True) != attempt or not attempt.is_dir()
            or os.path.lexists(attempt / 'result.json')
            or os.path.lexists(media / 'installed-run') or os.path.lexists(media / 'installed-reboot')):
        raise Blocked('Expected private media with no published result or installed boot attempt.')
    if not all(re.fullmatch('[0-9a-f]{64}', pin) for pin in (cold_pin, selection_pin, preview_pin)):
        raise Blocked('Check the three reviewed SHA-256 digests.')
    inspection = roots.checked_json(media / 'inspection.json')
    selected = inspection['selection']
    raw = (json.dumps(selected, sort_keys=True, separators=(',', ':')) + '\n').encode('ascii')
    if inspection['selection_sha256'] != selection_pin or hashlib.sha256(raw).hexdigest() != selection_pin:
        raise Blocked('The saved selection differs from the reviewed selection.')
    before, plan = stage.admission(media, cold_pin, selected)
    expected = dict(cold_receipt_sha256=cold_pin, selection_sha256=selection_pin,
                    preview_sha256=preview_pin, before=before, first_lba=stage.START // 512, bytes=stage.SIZE)
    if roots.checked_json(attempt / 'attempt.json') != expected:
        raise Blocked('The attempt differs from the reviewed stage.')

    path = media / 'blank.raw'
    identity = inventory.identity(path.lstat())
    if identity[:2] != before[:2]:
        raise Blocked('The backing or its size changed.')
    with open(path, 'rb', buffering=0, opener=inventory.open_direct) as disk:
        fcntl.lockf(disk, fcntl.LOCK_SH | fcntl.LOCK_NB)
        if inventory.identity(os.fstat(disk.fileno())) != identity:
            raise Blocked('The disk changed before inspection.')
        partition.verify_metadata(disk, plan)
        result = scan(disk, before, preview_pin)
        if (inventory.identity(os.fstat(disk.fileno())) != identity
                or inventory.identity(path.lstat()) != identity or os.path.lexists(attempt / 'result.json')):
            raise Blocked('The disk or stage changed during inspection.')
    return result


class Usage(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(64, '[ERROR] Check the media path and required digests.\n')


def main(argv):
    parser = Usage(description=__doc__, allow_abbrev=False,
                   epilog='See docs/NATIVE-UEFI-BUNDLE.md for recovery steps and limits.')
    parser.add_argument('--version', action='version', version=SCHEMA)
    parser.add_argument('--media', required=True, type=Path, help='private stopped media directory')
    parser.add_argument('--cold-receipt-sha256', required=True, help='reviewed cold-run/result.json digest')
    parser.add_argument('--selection-sha256', required=True, help='reviewed installed selection digest')
    parser.add_argument('--preview-sha256', required=True, help='reviewed esp.fat digest')
    args = parser.parse_args(argv)
    try:
        result = inspect(args.media, args.cold_receipt_sha256, args.selection_sha256, args.preview_sha256)
    except Blocked as error:
        reason = str(error)
    except BlockingIOError:
        reason = 'The target is busy. Confirm that all writers have stopped.'
    except (ValueError, KeyError, IndexError, TypeError, OSError, RuntimeError):
        reason = 'Cannot verify the disk, GPT or receipts. Check the original evidence.'
    else:
        print(json.dumps(result))
        print('[BLOCKED] Staging is unconfirmed. Keep the disk detached. Do not retry.', file=sys.stderr)
        return 0
    print('[BLOCKED]', reason, 'Keep the disk detached. Do not retry.', file=sys.stderr)
    return 2


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
