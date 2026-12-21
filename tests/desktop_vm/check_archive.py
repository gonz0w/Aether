# SPDX-License-Identifier: BSD-2-Clause
"""Exercise the diskless service's real USTAR lookup with malformed mounts."""
from pathlib import Path
import io
import subprocess
import tarfile
import tempfile

from build import LLVM, mount

SOURCE = r'''
#include <stdio.h>
#include <string.h>
typedef unsigned long u64;
typedef unsigned char u8;
#include "archive_file.h"

int main(int argc, char **argv)
{
    u8 buffer[16384];
    struct file file = {buffer, 1};
    if (argc != 2)
        return 2;
    size_t used = fread(buffer, 1, sizeof buffer, stdin);
    int ok = lookup(buffer, used, (const u8 *)argv[1], strlen(argv[1]), &file);
    if (ok)
        return file.size == 5 && !memcmp(file.data, "image", 5) ? 0 : 2;
    return !file.data && !file.size ? 1 : 2;
}
'''


def check():
    with tempfile.TemporaryDirectory() as temp:
        binary = Path(temp) / 'lookup'
        subprocess.run([LLVM / 'clang', '-std=c11', '-O2', '-Wall', '-Wextra',
                        '-Werror', '-I', Path(__file__).resolve().parent, '-x', 'c',
                        '-', '-o', binary], input=SOURCE.encode(), check=True, timeout=30)
        good = mount(b'image')
        damaged = bytearray(good)
        damaged[1024 + 123] ^= 1
        cases = [(good, 'thread', 0), (good, 'absent', 1), (good, 'readme', 1),
                 (good, '../thread', 1), (good, 'thr', 1), (damaged, 'thread', 1),
                 (good[:2048], 'thread', 1), (good[:-1], 'thread', 1),
                 (good[:-1] + b'x', 'thread', 1), (mount(b''), 'thread', 1)]
        for mode, kind, count in [(0o555, tarfile.SYMTYPE, 1),
                                  (0o755, tarfile.REGTYPE, 1),
                                  (0o555, tarfile.REGTYPE, 2)]:
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w', format=tarfile.USTAR_FORMAT) as tar:
                for _ in range(count):
                    item = tarfile.TarInfo('thread')
                    item.mode, item.size, item.type = mode, 5, kind
                    tar.addfile(item, io.BytesIO(b'image'))
            cases.append((data.getvalue(), 'thread', 1))
        for index, (data, name, expected) in enumerate(cases):
            result = subprocess.run([binary, name], input=data, timeout=5)
            if result.returncode != expected:
                raise RuntimeError(f'archive control {index} returned {result.returncode}')
        print('PASS', len(cases), 'archive lookup controls')


if __name__ == '__main__':
    check()
