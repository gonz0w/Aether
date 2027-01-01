# SPDX-License-Identifier: BSD-2-Clause
"""Build the fixed GNU, mawk and shared Toybox archive in kernel selector order."""
import argparse
import hashlib
from pathlib import Path

MODE = 'development-rescue-set'
STORAGE_MODE = 'development-rescue-storage'
PATH_MODE = 'development-rescue-paths'
NAME_MODE = 'development-rescue-names'
INSPECT_MODE = 'development-rescue-inspect'
TRANSFORM_MODE = 'development-rescue-transform'
DIRS_MODE = 'development-rescue-dirs'
BACKUP_MODE = 'development-rescue-backup'
BACKUP_BANNER = b'AETHER BACKUP RESCUE v=1\n'
BACKUP_SHELL = 'a3d1ae097728a24d24f5d1fcd9e661de8f9bdeadeb81cd1f8ee7daf1b4e153ba'
BACKUP_ENGINE = '7df660c0b4560c816a2da9df80be105301420a8b8e1cb1b8f7bf569c8ea07b40'
BACKUP_ARCHIVE = 'b6542252dd9c3387e81c17534859ea9613e01f7f84e5ee18cc8aa4d1e6f31884'
BACKUP_BYTES = 3420704
SELECT_MODE = 'development-rescue-select'
SELECT_BANNER = b'AETHER SELECT RESCUE v=1\n'
SELECT_SHELL = 'f8ce18786738c671b19a32139bfb4ab6eb8ed3c1109687c87f925914b5f378b2'
SELECT_ENGINE = '492d6bfd2bcc0a477cc453a804d7d18dc2ac05550e9db144cac73b6d236cef87'
SELECT_ARCHIVE = '6dfb07dffa87612ccf5b9a41907497a6ab27145b1247b11dfe6775f5c06fadf9'
SELECT_BYTES = 3421216
MOVE_MODE = 'development-rescue-move'
MOVE_BANNER = b'AETHER MOVE RESCUE v=1\n'
MOVE_SHELL = '4589858c259f06659c62bfac24bff1575403aec638dbdf51e00d77d72222cdaf'
MOVE_ENGINE = 'ddf26848208e3588e24134ef77b4ebca7f81b53f1bf10fb41846dffdec479a1b'
# The #527 lock binds the ACTIVE-only engine to the reviewed move payloads.
POWER_ENGINE = '09fe0ae0ca0bd7b1dafd61ed6a5ef8cbac0802ccd4df85b634e8841c1cea5af3'
POWER_LOCK = '821405eff393a53fccbe4e8b2c3d1e42ad96a9949ebc4487221ecbfc544f6770'
MOVE_ARCHIVE = 'b0fc37a7d04db1f41e991e76a9a1e488decc0543f42d996ad6af557822448ad2'
MOVE_BYTES = 3421888
NAMED_MODES = (NAME_MODE, INSPECT_MODE, TRANSFORM_MODE, DIRS_MODE, BACKUP_MODE, SELECT_MODE, MOVE_MODE)
DIRS_BANNER = b'AETHER DIRS RESCUE v=1\n'
DIRS_SHELL = '575f840b6fcd3c02911c5e562f14952d9902ea0401883f46e1cf85d51602a23e'
DIRS_ARCHIVE = '3ca76da0be33f854c97deb31ec7a2c969e0ff3780a7fcf92da8873d2f23b94e9'
DIRS_ENGINE = 'd2759c73996d6e900532679b5db46d76a5c60aeecae7a819c8b98021c5e1a532'
DIRS_BYTES = 3410784
TRANSFORM_BANNER = b'AETHER TRANSFORM RESCUE v=1\n'
TRANSFORM_SHELL = '488287c79e4e5ff0af022b6c7db1eef76bd073699feff72da473e82ea1263c2d'
TRANSFORM_ARCHIVE = 'ac72e0e0b4cca609373769cfc185e2ec32fbd0af15703401e15e3b85bb33ba83'
TRANSFORM_BYTES = 3405040
MODES = (MODE, STORAGE_MODE, PATH_MODE, *NAMED_MODES)
INSPECT_BANNER = b'AETHER INSPECT RESCUE v=1\n'
INSPECT_SHELL = 'c82b9c38c053b683b5f3373ac824aad2d61bfe4ac883bbc95d04816571908b2d'
INSPECT_ARCHIVE = 'f113fbcfb21bf19c18df692c2767ad37c38590775463d13e5e63f43bf530d5ad'
INSPECT_BYTES = 3404592
NAME_BANNER = b'AETHER NAME RESCUE v=1\n'
NAME_SHELL = '14b978a86a508c590a44705950d8a2b0c733e1361257fad8acdcd3a9827807cd'
NAME_ARCHIVE = '1ab92f28ec03e2eceb49b8a1f5fb770c5f6a2a8b7f529d5555acafa16c93b4b7'
NAME_BYTES = 3403488
PATH_BANNER = b'AETHER PATH RESCUE v=1\n'
PATH_SHELL = 'fdd27e95124c328e55e9514e3378a85608d96d90353025aeaac984d77833cccf'
PATH_ARCHIVE = '549448cfb074acaca80d0c4b5e6c3f04e4256114365126c41e801b3d17207e6e'
PATH_BYTES = 3397824
STORAGE_BANNER = b'AETHER STORAGE RESCUE v=1\n'
BANNER = b'AETHER RESCUE SET v=1\n'
SHELL_SHA256 = '720d3b1a6b9e884ccdbc3ee8088d16bda8896756af00d3fc9a3a31d5d2c55732'
ARCHIVE_SHA256 = 'f6daf7ac6bb5f380b42895988b3f5989f16dee192b499744da7f132b0adada19'
NAMES = ('awk', 'chmod', 'cmp', 'cp', 'find', 'grep', 'ls', 'mv', 'rm', 'sed',
         'sha256sum', 'sort', 'stty', 'tail', 'tr')
ARCHIVE_BYTES = 3396784


def selection(args):
    if getattr(args, 'rescue_move', False):
        return MOVE_MODE
    if getattr(args, 'rescue_select', False):
        return SELECT_MODE
    if getattr(args, 'rescue_backup', False):
        return BACKUP_MODE
    if getattr(args, 'rescue_dirs', False):
        return DIRS_MODE
    if getattr(args, 'rescue_transform', False):
        return TRANSFORM_MODE
    if getattr(args, 'rescue_inspect', False):
        return INSPECT_MODE
    if getattr(args, 'rescue_names', False):
        return NAME_MODE
    return bool(getattr(args, 'rescue_paths', False))


def archive_pin(paths):
    if paths == MOVE_MODE:
        return MOVE_ARCHIVE, MOVE_BYTES
    if paths == SELECT_MODE:
        return SELECT_ARCHIVE, SELECT_BYTES
    if paths == BACKUP_MODE:
        return BACKUP_ARCHIVE, BACKUP_BYTES
    if paths == DIRS_MODE:
        return DIRS_ARCHIVE, DIRS_BYTES
    if paths == TRANSFORM_MODE:
        return TRANSFORM_ARCHIVE, TRANSFORM_BYTES
    if paths == INSPECT_MODE:
        return INSPECT_ARCHIVE, INSPECT_BYTES
    if paths == NAME_MODE:
        return NAME_ARCHIVE, NAME_BYTES
    return (PATH_ARCHIVE, PATH_BYTES) if paths else (ARCHIVE_SHA256, ARCHIVE_BYTES)


def validate(data, paths=False):
    # This single pin covers every length prefix, member, order and EOF.
    if hashlib.sha256(data).hexdigest() != archive_pin(paths)[0]:
        raise ValueError('wrong immutable rescue archive')


def read(path, paths=False):
    limit = archive_pin(paths)[1]
    if path.absolute() != path.resolve(strict=True) or not path.is_file():
        raise ValueError('expected regular rescue archive input')
    with path.open('rb') as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise ValueError('rescue archive exceeds bound')
    return data


def pack(directory, tr, toybox, paths=False):
    archive = bytearray()
    for name in NAMES:
        binary = read(tr if name == 'tr' else directory / (name + '.stripped.elf'))
        if not binary.startswith(b'\x7fELF') or len(archive) + 4 + len(binary) > archive_pin(paths)[1]:
            raise ValueError('invalid rescue member ' + name)
        archive.extend(len(binary).to_bytes(4, 'little'))
        archive.extend(binary)
    shared = read(toybox)
    archive.extend(len(shared).to_bytes(4, 'little') + shared)
    validate(archive, paths)
    return archive


def reference(paths=False):
    return b'AERSET01' + bytes.fromhex(archive_pin(paths)[0]) + bytes(984)


def check_move_engine(mode, engine, lock):
    """Return true only for the separate, sealed recovery build."""
    if engine == POWER_ENGINE or lock == POWER_LOCK:
        if mode != MOVE_MODE or engine != POWER_ENGINE or lock != POWER_LOCK:
            raise ValueError('power recovery requires the exact engine and artifact lock')
        return True
    if (mode == MOVE_MODE) != (engine == MOVE_ENGINE):
        raise ValueError('move rescue filesystem mismatch')
    return False


def check_selection(members, enabled):
    owner = members['owner.bin']
    paths, shell = False, SHELL_SHA256
    for marker, mode, digest in ((PATH_BANNER, True, PATH_SHELL),
                                 (NAME_BANNER, NAME_MODE, NAME_SHELL),
                                 (INSPECT_BANNER, INSPECT_MODE, INSPECT_SHELL),
                                 (TRANSFORM_BANNER, TRANSFORM_MODE, TRANSFORM_SHELL),
                                 (DIRS_BANNER, DIRS_MODE, DIRS_SHELL),
                                 (BACKUP_BANNER, BACKUP_MODE, BACKUP_SHELL),
                                 (SELECT_BANNER, SELECT_MODE, SELECT_SHELL),
                                 (MOVE_BANNER, MOVE_MODE, MOVE_SHELL)):
        if marker in owner:
            paths, shell = mode, digest
    if (paths and not enabled) or enabled != (BANNER in owner):
        raise ValueError('rescue Owner markers differ')
    pins = [hashlib.sha256(members.get(name, b'')).hexdigest() for name in ('zsh.elf', 'helper.elf')]
    if any(pin != shell if enabled else pin in (SHELL_SHA256, PATH_SHELL, NAME_SHELL, INSPECT_SHELL, TRANSFORM_SHELL, DIRS_SHELL, BACKUP_SHELL, SELECT_SHELL, MOVE_SHELL) for pin in pins):
        raise ValueError('rescue set Owner, shell and selection differ')
    if enabled and (members['boot-data.bin'] != reference(paths) or hashlib.sha256(reference(paths)).digest() not in owner):
        raise ValueError('rescue set Owner reference mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='14 reviewed standalone target links')
    parser.add_argument('tr', type=Path, help='qualified standalone tr ELF')
    parser.add_argument('toybox', type=Path, help='qualified restricted Toybox ELF')
    parser.add_argument('archive', type=Path, help='fresh output under userland/build')
    profile = parser.add_mutually_exclusive_group()
    profile.add_argument('--rescue-paths', action='store_true')
    profile.add_argument('--rescue-names', action='store_true')
    profile.add_argument('--rescue-move', action='store_true')
    profile.add_argument('--rescue-select', action='store_true')
    profile.add_argument('--rescue-backup', action='store_true')
    profile.add_argument('--rescue-dirs', action='store_true')
    profile.add_argument('--rescue-transform', action='store_true')
    profile.add_argument('--rescue-inspect', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2] / 'userland/build'
    if not args.archive.resolve().is_relative_to(root) or args.archive.absolute() != args.archive.resolve():
        parser.error('use a physical path under userland/build')
    data = pack(args.directory, args.tr, args.toybox, selection(args))
    with args.archive.open('xb') as stream:
        stream.write(data)
    print(len(data), hashlib.sha256(data).hexdigest())


if __name__ == '__main__':
    import os
    os.umask(0o077)
    main()
