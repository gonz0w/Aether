# SPDX-License-Identifier: BSD-2-Clause
"""Build or run one offline ABI22 serial installer image."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import shutil
import struct
import subprocess
import sys
import tempfile
import termios
import time
import tty

from deps import DEPS, LOCK, ROOT, verify

OUT = ROOT / 'userland/build/installer231'
ISO = OUT / 'image/aether.iso'
RUST = ['rustc', '+1.98.0', '--edition=2024']
CLIENT = ROOT / 'userland/experiments/installer/client.rs'


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True, timeout=180)


def stage(work):
    # The sys-init command adapter expects its paired owner modules alongside it.
    for directory, names in (
        ('native-installer', ('init.rs', 'tests.rs')),
        ('native-command', ('lifecycle.rs', 'byte_compare.rs')),
        ('native-supervisor', ('connection_owner.rs', 'service_owner.rs')),
    ):
        for name in names:
            shutil.copyfile(ROOT / 'sys-init/prototypes' / directory / name, work / name)
    return work / 'init.rs'


def check_keyboard():
    master, slave = os.openpty()
    try:
        termios.tcsetwinsize(slave, (12, 32))
        saved = termios.tcgetattr(slave)
        for key in (b'2', b'\x03'):
            try:
                with keyboard(slave):
                    os.write(master, key)
                    if not select.select([slave], [], [], 1)[0] or os.read(slave, 1) != key:
                        raise RuntimeError('Key was not delivered')
                    if key == b'\x03':
                        raise KeyboardInterrupt
            except KeyboardInterrupt:
                if key != b'\x03':
                    raise
            # Exercise normal line input after restoration. On macOS the
            # kernel clears its transient PENDIN flag at the next input.
            os.write(master, b'ok\n')
            if (not select.select([slave], [], [], 1)[0] or os.read(slave, 3) != b'ok\n'
                    or termios.tcgetattr(slave) != saved):
                raise RuntimeError('Terminal settings changed')
    finally:
        os.close(slave)
        os.close(master)


def check():
    check_keyboard()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        for source in (stage(work), CLIENT):
            tests = work / source.stem
            run(*RUST, '--test', source, '-o', tests)
            run(tests)


def prepare(out=OUT, *, inventory=False, claim=False, gpt=False, controllers=False, sata=False, identify=False, sector=False):
    image = out / 'image'
    verify()
    out.mkdir(mode=0o700, parents=True)
    image.mkdir()
    rust = [*RUST, '--target', 'x86_64-unknown-none', '-Cpanic=abort',
            '-Crelocation-model=static', '-Copt-level=s', '-Clto=fat',
            '-Ccodegen-units=1', '-Cstrip=symbols']
    if inventory:
        rust.extend(['--cfg', 'storage_inventory'])
    if claim:
        rust.extend(['--cfg', 'storage_claim'])
    if gpt:
        rust.extend(['--cfg', 'storage_gpt'])
    owner = image / 'init.raw'
    client = image / 'installer.elf'
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        run(*rust, '-Clink-arg=-Tuser/native-connections/large-linker.ld',
            '-Clink-arg=--oformat=binary', f'--emit=link={owner},asm={image / "init.s"}', stage(Path(tmp)))
    run(*rust, *(['-Clink-arg=--defsym=gpt_worker=1'] if gpt else []),
        '-Clink-arg=-Tuser/native-init/sustained-worker.ld', CLIENT, '-o', client)
    # ABI22 requires three image entries. There is only one executable choice.
    worker = client.read_bytes()
    code = owner.read_bytes()
    header = struct.pack('<8sIIIIQ', b'AENSI001', *([len(worker)] * 3), len(code), 0)
    bundle = image / 'init.bin'
    bundle.write_bytes(header + os.urandom(48) + worker * 3 + code)
    cache = ['--cache-dir', out / 'zig', '--global-cache-dir', out / 'global']
    run('zig', 'test', '--test-filter', 'installer admission', '--dep', 'bundle',
        '-Mroot=kernel/native_installer_fit.zig', f'-Mbundle={bundle}', *cache)
    run('zig', 'build', '-Dsmp=false', '-Dnative-init-sustained=true',
        *(['-Dnative-storage-controllers=true'] if controllers or sata else []),
        *(['-Dnative-sata-link=true'] if sata else []),
        *(['-Dnative-ata-identify=true'] if identify else []),
        *(['-Dnative-ata-sector=true'] if sector else []),
        *(['-Dnative-storage-inventory=true'] if inventory else []),
        *(['-Dnative-storage-claim=true'] if claim else []),
        *(['-Dnative-storage-gpt=true'] if gpt else []),
        f'-Dnative-c-image={bundle}', '-p', image, *cache)
    for path in (owner, client, bundle, image / 'aether.iso'):
        print(digest(path), path.name, path.stat().st_size)


BOUNDARY = b'NATIVE SUPERVISION: sys-init owns launch/retry policy; bounded local grants\n'
MENU = b'Aether installer\r\n1. Disk inventory\r\n2. Cancel\r\nChoice> '
BLOCKED = b'\r\n[BLOCKED] No disk inventory\r\nChoice> '
INVALID = b'\r\nChoose 1 or 2\r\nChoice> '
CLOSED = (b'\r\nNATIVE terminal slot=0 generation=1 kind=1 detail=0\n'
          b'[CANCELLED] Installer closed\r\n')
CLAIM_READY = b'Claim verified and retired\r\n2. Close\r\nChoice> '
CLAIM_CLOSED = (b'\r\nNATIVE terminal slot=0 generation=1 kind=1 detail=0\n'
                b'[OK] Claim session closed\r\n')
HALT = rb'NATIVE init halted ticks=[0-9]+ idle=[0-9]+ reclaimed=1\n'


@contextmanager
def keyboard(fd):
    if fd is None:
        yield
        return
    saved = termios.tcgetattr(fd)
    mode = termios.tcgetattr(fd)
    tty.cfmakecbreak(mode)
    mode[3] &= ~termios.ISIG  # Deliver Ctrl-C to the guest as a cancel key.
    try:
        termios.tcsetattr(fd, termios.TCSANOW, mode)
        yield
    finally:
        termios.tcsetattr(fd, termios.TCSANOW, saved)


def gpt_commands(plan, preview, inspection=None, case=None):
    if inspection is not None:
        snapshot, guids = inspection
    else:
        snapshot, guids = plan[8:120], plan[120:168]
    target = int.from_bytes(snapshot[80:88], 'little')
    generation = int.from_bytes(snapshot[8:16], 'little')
    binding = f'id {target:016x} generation {generation:016x} state '
    refs = (f'AEGPT1 disk-guid {guids[:16].hex()}\r\n'
            f'AEGPT1 partition EFI guid {guids[16:32].hex()} start 2048 sectors 524288\r\n'
            f'AEGPT1 partition ZFS guid {guids[32:].hex()} start 526336 sectors 520192\r\n')
    if inspection is not None:
        state = {'blank': 'blank', 'primary': 'partial', 'backup': 'partial'}.get(case, 'valid')
        key = b'p' if case == 'blank' else b'i'
        details = refs if state == 'valid' else ''
        yield key, 'inspect', f'AEGPT1 inspect {binding}{state}\r\n{details}Choice> '
        if case in (None, 'match'):
            yield b'Z', 'compare', ('AEGPT1 Z match ZFS #2 start 526336 sectors 520192 '
                                     'EFI excluded read-only\r\nChoice> ')
        else:
            yield b'Z', 'reject', 'AEGPT1 Z rejected\r\nChoice> '
    else:
        blank = f'AEGPT1 inspect {binding}blank\r\n'
        yield b'i', 'inspect', blank + 'Choice> '
        yield b'p', 'preview', (blank + refs +
                                'AEGPT1 preview writes 1048543,1048575,2,1,0 sectors 1 each\r\nChoice> ')
        if not preview:
            yield b'a', 'apply', f'AEGPT1 apply {binding}valid\r\n{refs}Choice> '
            yield b'i', 'inspect', f'AEGPT1 inspect {binding}valid\r\n{refs}Choice> '
    yield b'2', 'close', ('\r\nNATIVE terminal slot=0 generation=1 kind=1 detail=0\n'
                           '[OK] GPT session closed\r\n')


def interact(process, live, log, keys, reply, claim, steps):
    deadline = time.monotonic() + 30
    data = bytearray()
    expected = CLAIM_READY if claim else MENU
    if steps is not None:
        expected = b'AEGPT1 ready\r\nChoice> '
    cancelled = False
    shown = 0
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('QEMU exited before the installer halted')
        if select.select([process.stdout], [], [], 0.05)[0]:
            part = os.read(process.stdout.fileno(), 4096)
            if not part or len(data) + len(part) > 4 * 1024 * 1024:
                raise RuntimeError('Serial stream lost or too large')
            log.write(part)
            data.extend(part)
        if b'AETHER PANIC:' in data or b'NATIVE fault' in data:
            raise RuntimeError('Guest fault')
        if BOUNDARY not in data:
            continue
        # Firmware output is logged but never replayed to the operator.
        serial = bytes(data.partition(BOUNDARY)[2])
        if not expected.startswith(serial):
            if (cancelled and serial.startswith(expected)
                    and re.fullmatch(HALT, serial[len(expected):])):
                sys.stdout.buffer.write(serial[shown:])
                sys.stdout.buffer.flush()
                return
            if not (cancelled and serial.startswith(expected) and b'\n' not in serial[len(expected):]):
                raise RuntimeError('Unexpected installer output or cleanup')
            continue
        if len(serial) > shown:
            sys.stdout.buffer.write(serial[shown:])
            sys.stdout.buffer.flush()
            shown = len(serial)
        if serial != expected or cancelled:
            continue
        if steps is not None:
            key, operation, response = next(steps)
        elif live:
            if not select.select([sys.stdin], [], [], 0.05)[0]:
                continue
            key = os.read(sys.stdin.fileno(), 1)
            if not key:
                raise RuntimeError('Missing keyboard input')
            if key in (b'\r', b'\n'):
                continue
        else:
            key = b'2' if claim or keys else b'1'
        if os.write(process.stdin.fileno(), key) != 1:
            raise RuntimeError('Serial input failed')
        # Keep the action and prompt offset, never arbitrary operator text.
        cancelled = key in (b'2', b'\x03')
        if steps is not None:
            keys.append([len(data), operation])
            expected += response.encode('ascii')
            continue
        action = 'cancel' if cancelled else 'inventory' if key == b'1' else 'invalid'
        keys.append([len(data), 'close' if claim else action])
        if claim:
            expected += CLAIM_CLOSED
        else:
            expected += CLOSED if cancelled else reply if key == b'1' else INVALID
    raise TimeoutError('Installer did not halt within 30 seconds')


def check_controllers(startup):
    # Q35 chipset function and one namespace-free endpoint behind the root port.
    rows = [line for line in startup.splitlines() if line.startswith(b'STORAGE ')]
    if rows != [b'STORAGE PCI 00:1f.2 ahci 8086:2922',
                b'STORAGE PCI 01:00.0 nvme 1b36:0010',
                b'STORAGE controllers=2 truncated=false']:
        raise RuntimeError('Unexpected PCI storage controller inventory')


def sata_review(image, disk, *, sector):
    import storage_inventory as storage

    records = storage.observe([image, disk])
    expected = ('326443b8a23a561d868e719983d1d06cf68574d17c3ffd86467ffccd65a5bce2' if sector else
                '3b6a07d0d404fab4e23b6d34bc6696a6a312dd92821332385e5af7c01c421351')
    if records[1][1] != 64 << 20 or records[1][4] != expected:
        raise ValueError('Wrong 64 MiB SATA fixture for this profile')
    return (json.dumps(records) + '\n').encode()


def prepare_sata(out=OUT, *, sector=False):
    import storage_claim as claim
    import storage_inventory as storage

    with open(out / 'image/aether.iso', 'rb', opener=storage.open_direct) as image, \
            open(out / 'sata.raw', 'x+b', opener=storage.open_direct) as disk:
        disk.truncate(64 << 20)
        if sector:
            pattern = bytes(1 + i % 251 for i in range(512))
            if os.pwrite(disk.fileno(), pattern, 2048 * 512) != 512:
                raise OSError('Short SATA fixture write')
        os.fsync(disk.fileno())
        review = sata_review(image, disk, sector=sector)
    claim.write_new(out / 'sata-review.json', review)
    print('SATA review SHA-256', hashlib.sha256(review).hexdigest())


def boot_usb(expected, out=OUT, *, controllers=False, sata=None, identify=False, sector=False):
    """Boot the reviewed hybrid image as the only removable disk."""
    import storage_inventory as storage

    if sector and not identify:
        raise ValueError('Sector read requires ATA IDENTIFY')
    if identify and sata is None:
        raise ValueError('ATA IDENTIFY requires reviewed SATA media')
    iso = out / 'image/aether.iso'
    with ExitStack() as stack:
        image = stack.enter_context(open(iso, 'rb', opener=storage.open_direct))
        before, = storage.observe([image])
        if before[4] != expected:
            raise ValueError('USB image differs from the reviewed SHA-256')
        fd = image.fileno()
        media = ['-add-fd', f'fd={fd},set=1',
                 '-drive', 'if=none,id=stick,format=raw,readonly=on,file=/dev/fdset/1',
                 '-device', 'qemu-xhci,id=xhci',
                 '-device', 'usb-storage,bus=xhci.0,drive=stick,removable=on,bootindex=1']
        if controllers or sata is not None:
            media.extend(['-device', 'pcie-root-port,id=storageport,addr=4.0,chassis=1',
                          '-device', 'nvme,bus=storageport,addr=0.0,serial=AETHER662'])
        fds = (fd,)
        result = dict(before=before, passed=False)
        if sata is not None:
            import storage_claim as claim

            path = out / 'sata.raw'
            storage.identity(path.lstat())
            disk = stack.enter_context(open(path, 'r+b', opener=storage.open_direct))
            claim.lock_target(disk)
            review = sata_review(image, disk, sector=sector)
            if (hashlib.sha256(review).hexdigest() != sata
                    or claim.read_fixed(out / 'sata-review.json', len(review)) != review):
                raise ValueError('SATA media differs from review')
            result['sata_before'] = json.loads(review)[1]
            # QEMU probes read-only before opening the same raw disk writable.
            probe = stack.enter_context(open(path, 'rb', opener=storage.open_direct))
            if not os.path.samestat(os.fstat(disk.fileno()), os.fstat(probe.fileno())):
                raise ValueError('SATA probe differs from locked disk')
            fds += (disk.fileno(), probe.fileno())
            media.extend(['-nodefaults', '-add-fd', f'fd={disk.fileno()},set=2',
                          '-add-fd', f'fd={probe.fileno()},set=2',
                          '-drive', 'if=none,id=probe,format=raw,file=/dev/fdset/2',
                          '-device', 'ide-hd,bus=ide.2,drive=probe,serial=AETHER664'])
        if sector:
            media.extend(['-fw_cfg', 'name=opt/org.aether/ata-sector,string=READ2048'])
        elif identify:
            media.extend(['-fw_cfg', 'name=opt/org.aether/ata-identify,string=Q35PORT2'])
        completed = False
        with (out / 'usb.json').open('x') as receipt:
            try:
                boot(expected, False, out=out, iso=iso, media=media, fds=fds, usb=True)
                startup = (out / 'serial.log').read_bytes().partition(BOUNDARY)[0]
                if not startup.endswith(b'FB width=800 height=600 pitch=3200 bpp=32 masks=16,8,0\n'
                                        b'AETHER M1 PASS\n'):
                    raise RuntimeError('Expected the installer boot framebuffer')
                if controllers or sata is not None:
                    check_controllers(startup)
                if sata is not None:
                    rows = [line for line in startup.splitlines() if line.startswith(b'AHCI ')]
                    required = [b'AHCI 00:1f.2 active-ports=0x04',
                                b'AHCI 00:1f.2 ata-signatures=0x04']
                    if identify:
                        required.append(b'AHCI port=2 serial=AETHER664 sectors=131072 logical=512 stopped=1')
                    if sector:
                        required.append(b'AHCI port=2 lba=2048 bytes=512 match=1 stopped=1')
                    if rows != required:
                        if sector:
                            raise RuntimeError('Expected exact SATA identity and verified sector read')
                        raise RuntimeError('Expected only SATA port 2 active with an ATA signature')
                completed = True
            finally:
                try:
                    if sata is not None:
                        result['after'], result['sata_after'] = storage.observe([image, disk])
                        if result['sata_after'] != result['sata_before']:
                            raise ValueError('SATA disk changed during observation')
                    else:
                        result['after'], = storage.observe([image])
                    if result['after'] != before:
                        raise ValueError('USB boot image changed')
                    result['passed'] = completed
                finally:
                    receipt.write(json.dumps(result) + '\n')


def boot(expected, live, *, out=OUT, iso=ISO, media=('-cdrom', str(ISO)), fds=(), reply=BLOCKED,
         claim=False, gpt=None, gpt_preview=False, inspection=None, case=None, usb=False):
    steps = None
    if gpt is not None or inspection is not None:
        steps = gpt_commands(gpt, gpt_preview, inspection, case)
    verify()
    if digest(iso) != expected:
        raise ValueError('Image differs from the reviewed SHA-256')
    if live and not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError('Interactive mode requires a terminal')
    qemu = shutil.which('qemu-system-x86_64')
    if not qemu or subprocess.check_output([qemu, '--version'], text=True).splitlines()[0] != (
            'QEMU emulator version ' + LOCK['qemu']):
        raise ValueError('QEMU version mismatch')
    (out / 'attempted').touch(exist_ok=False)
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        variables = Path(tmp) / 'vars.fd'
        shutil.copyfile(DEPS / 'firmware/vars.fd', variables)
        args = [qemu, '-machine', 'pc-q35-11.1', '-accel', 'tcg', '-cpu', 'qemu64',
                '-smp', '1', '-m', '256M', '-nic', 'none',
                '-drive', f'if=pflash,format=raw,readonly=on,file={DEPS / "firmware/code.fd"}',
                '-drive', f'if=pflash,format=raw,file={variables}', *media,
                '-boot', 'strict=on' if usb else 'order=d,strict=on',
                *(['-device', 'VGA'] if '-nodefaults' in media else ['-vga', 'std']), '-display', 'none',
                '-serial', 'stdio', '-monitor', 'none', '-no-reboot', '-no-shutdown']
        keys = []
        (out / 'qemu.json').write_text(json.dumps(args) + '\n')
        with (out / 'serial.log').open('xb') as log, (out / 'qemu.log').open('xb') as errors:
            with keyboard(sys.stdin.fileno() if live else None), subprocess.Popen(
                    args, pass_fds=fds, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors) as process:
                try:
                    interact(process, live, log, keys, reply, claim, steps)
                finally:
                    stopping = process.poll() is None
                    if stopping:
                        process.terminate()
                        try:
                            process.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait(timeout=3)
                    (out / 'stop.json').write_text(json.dumps({
                        'actions': keys, 'qemu_exit': process.returncode,
                        'iso_sha256': expected, 'qemu_sha256': digest(Path(qemu)),
                    }) + '\n')
                if not stopping or process.returncode not in (0, -signal.SIGTERM):
                    raise RuntimeError('Unexpected QEMU stop status')


USAGE = ('Usage: python3 -B scripts/native_installer.py check | prepare | boot SHA256 | live SHA256 | usb SHA256\n'
         '       python3 -B scripts/native_installer.py sata|identify|sector prepare | boot ISO_SHA256 REVIEW_SHA256\n'
         '       python3 -B scripts/native_installer.py controllers prepare | boot SHA256\n'
         '       python3 -B scripts/native_installer.py inventory check | prepare | boot SHA256 forward|reverse\n'
         '       python3 -B scripts/native_installer.py claim check | prepare | boot ISO_SHA256 PLAN_SHA256\n'
         '       python3 -B scripts/native_installer.py gpt check | prepare | inspect | preview|boot ISO_SHA256 PLAN_SHA256\n'
         '       python3 -B scripts/native_installer.py partition prepare | inspect ISO_SHA256 REVIEW_SHA256\n'
         '       python3 -B scripts/native_installer.py partition prepare-rejections | reject ISO_SHA256 CASES_SHA256')


def main(args):
    if args == ['--help']:
        print(__doc__, USAGE, 'check runs host controls. prepare builds a fresh ISO.',
              'boot sends 1 and 2. live reads one key per prompt. Both require the ISO digest.',
              'usb boots the same reviewed image as read-only removable media without a target disk.',
              'sata checks link status on one disposable Q35 disk without an installer disk grant.',
              'identify requests one ATA IDENTIFY transfer on that disposable disk.',
              'sector verifies one known 512-byte sector after identification on seeded disposable media.',
              'controllers checks PCI storage identities on USB boot without attaching a target.',
              'Partition inspect reads GPT, compares the ZFS record and closes without a write claim.',
              'GPT boot writes five approved sectors. See docs/NATIVE-STORAGE-GPT.md.',
              'Claim boot writes one approved sector. See docs/NATIVE-STORAGE-CLAIM.md.',
              'See docs/NATIVE-INSTALLER.md for the single-use policy and limits.', sep='\n')
    elif args == ['--version']:
        print('aether-installer-experiment 1')
    elif len(args) == 2 and args[0] in ('sata', 'identify', 'sector') and args[1] == 'prepare':
        prepare(sata=True, identify=args[0] != 'sata', sector=args[0] == 'sector')
        prepare_sata(sector=args[0] == 'sector')
    elif (len(args) == 4 and args[0] in ('sata', 'identify', 'sector') and args[1] == 'boot'
          and all(re.fullmatch('[0-9a-f]{64}', pin) for pin in args[2:])):
        boot_usb(args[2], sata=args[3], identify=args[0] != 'sata', sector=args[0] == 'sector')
    elif args == ['controllers', 'prepare']:
        prepare(controllers=True)
    elif (len(args) == 3 and args[:2] == ['controllers', 'boot']
          and re.fullmatch('[0-9a-f]{64}', args[2])):
        boot_usb(args[2], controllers=True)
    elif args[:1] == ['partition']:
        import storage_partition
        if args[1:] == ['prepare']:
            prepare(storage_partition.INSPECTION, inventory=True, gpt=True)
            storage_partition.prepare_inspection()
        elif args[1:] == ['prepare-rejections']:
            prepare(storage_partition.REJECTIONS, inventory=True, gpt=True)
            storage_partition.prepare_rejections()
        elif (len(args) == 4 and args[1] in ('inspect', 'reject')
              and all(re.fullmatch('[0-9a-f]{64}', value) for value in args[2:])):
            if args[1] == 'reject':
                storage_partition.launch_rejections(boot, args[2], args[3])
            else:
                storage_partition.launch_inspection(boot, args[2], args[3])
        else:
            print(USAGE, file=sys.stderr)
            return 64
    elif args[:1] == ['gpt']:
        import storage_gpt
        if args[1:] == ['prepare']:
            prepare(storage_gpt.OUT, inventory=True, gpt=True)
            storage_gpt.prepare()
        elif args[1:] == ['check']:
            storage_gpt.check()
            with tempfile.TemporaryDirectory() as tmp:
                tests = Path(tmp) / 'client'
                run(*RUST, '--cfg', 'storage_inventory', '--cfg', 'storage_gpt',
                    '--test', CLIENT, '-o', tests)
                run(tests)
                run('zig', 'test', 'kernel/native_metadata_claim.zig',
                    '--cache-dir', Path(tmp) / 'cache', '--global-cache-dir', Path(tmp) / 'global')
        elif args[1:] == ['inspect']:
            if storage_gpt.inspect()['state'] not in ('exact approved GPT', 'blank and unchanged'):
                return 1
        elif (len(args) == 4 and args[1] in ('preview', 'boot')
              and all(re.fullmatch('[0-9a-f]{64}', value) for value in args[2:])):
            storage_gpt.launch(boot, args[2], args[3], preview=args[1] == 'preview')
        else:
            print(USAGE, file=sys.stderr)
            return 64
    elif args[:1] == ['claim']:
        import storage_claim
        if args[1:] == ['prepare']:
            prepare(storage_claim.OUT, inventory=True, claim=True)
            storage_claim.prepare()
        elif args[1:] == ['check']:
            storage_claim.check()
            with tempfile.TemporaryDirectory() as tmp:
                tests = Path(tmp) / 'client'
                run(*RUST, '--cfg', 'storage_inventory', '--cfg', 'storage_claim',
                    '--test', CLIENT, '-o', tests)
                run(tests)
                run('zig', 'test', 'kernel/native_storage_claim.zig',
                    '--cache-dir', Path(tmp) / 'cache', '--global-cache-dir', Path(tmp) / 'global')
        elif (len(args) == 4 and args[1] == 'boot'
              and all(re.fullmatch('[0-9a-f]{64}', value) for value in args[2:])):
            storage_claim.launch(boot, args[2], args[3])
        else:
            print(USAGE, file=sys.stderr)
            return 64
    elif args[:1] == ['inventory']:
        import storage_inventory as storage
        if args[1:] == ['prepare']:
            prepare(storage.OUT, inventory=True)
            storage.prepare()
        elif args[1:] == ['check']:
            storage.check()
            with tempfile.TemporaryDirectory() as tmp:
                work = Path(tmp)
                for source in (stage(work), CLIENT):
                    tests = work / source.stem
                    run(*RUST, '--cfg', 'storage_inventory', '--test', source, '-o', tests)
                    run(tests)
        elif (len(args) == 4 and args[1] == 'boot' and re.fullmatch('[0-9a-f]{64}', args[2])
              and args[3] in ('forward', 'reverse')):
            storage.launch(boot, args[2], args[3])
        else:
            print(USAGE, file=sys.stderr)
            return 64
    elif args == ['check']:
        check()
    elif args == ['prepare']:
        prepare()
    elif len(args) == 2 and args[0] == 'usb' and re.fullmatch('[0-9a-f]{64}', args[1]):
        boot_usb(args[1])
    elif len(args) == 2 and args[0] in ('boot', 'live') and re.fullmatch('[0-9a-f]{64}', args[1]):
        boot(args[1], args[0] == 'live')
    else:
        print(USAGE, file=sys.stderr)
        return 64
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        sys.exit(130)
    except (ValueError, FileExistsError) as error:
        print('[BLOCKED]', error, file=sys.stderr)
        sys.exit(2)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        print('[FAILED]', error, file=sys.stderr)
        sys.exit(1)
