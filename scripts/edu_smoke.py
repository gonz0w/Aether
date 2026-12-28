# SPDX-License-Identifier: BSD-2-Clause
"""Boot the reviewed EDU image once, without persistent guest state."""
import argparse
import hashlib
from pathlib import Path
import shutil
import subprocess
import tempfile

from deps import DEPS, LOCK, ROOT, verify

EXPECTED = [
    b'EDU PCI 00:05.0', b'EDU MMIO PASS', b'EDU VTD ON', b'EDU MSI PASS',
    b'EDU DMA PASS', b'EDU UNMAPPED PASS', b'EDU REVOKED PASS', b'EDU PASS',
]


def accepted(code, output):
    return (code == 33 and b'PANIC' not in output and
            [line for line in output.splitlines() if line.startswith(b'EDU ')] == EXPECTED)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('sha256', help='reviewed zig-out/aether.iso SHA-256')
    args = parser.parse_args()
    verify()
    qemu = 'qemu-system-x86_64'
    if subprocess.check_output([qemu, '--version'], text=True).splitlines()[0] != 'QEMU emulator version ' + LOCK['qemu']:
        parser.error('QEMU version mismatch')
    with tempfile.TemporaryDirectory(prefix='edu-') as directory:
        image = Path(directory) / 'boot.iso'
        variables = Path(directory) / 'vars.fd'
        shutil.copyfile(ROOT / 'zig-out/aether.iso', image)
        if hashlib.sha256(image.read_bytes()).hexdigest() != args.sha256:
            parser.error('image differs from reviewed SHA-256')
        shutil.copyfile(DEPS / 'firmware/vars.fd', variables)
        command = [
            qemu, '-machine', 'pc-q35-11.1', '-accel', 'tcg', '-cpu', 'qemu64',
            '-smp', '1', '-m', '256M', '-nic', 'none', '-display', 'none',
            '-serial', 'stdio', '-monitor', 'none', '-no-reboot', '-boot', 'd',
            '-drive', f'if=pflash,format=raw,readonly=on,file={DEPS / "firmware/code.fd"}',
            '-drive', f'if=pflash,format=raw,file={variables}', '-cdrom', str(image),
            '-device', 'intel-iommu,intremap=off,aw-bits=39',
            '-device', 'edu,bus=pcie.0,addr=05.0',
            '-device', 'isa-debug-exit,iobase=0xf4,iosize=4',
        ]
        try:
            run = subprocess.run(command, stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=30)
        except subprocess.TimeoutExpired as exc:
            raise SystemExit(f'EDU timeout. Serial tail {(exc.stdout or b"")[-1024:]!r}') from exc
        print(run.stdout[-1024:].decode(errors='replace'), flush=True)
        if not accepted(run.returncode, run.stdout):
            raise SystemExit(f'EDU evidence rejected. QEMU status {run.returncode}')


if __name__ == '__main__':
    main()
