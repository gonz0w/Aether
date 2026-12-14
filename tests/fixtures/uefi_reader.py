# SPDX-License-Identifier: BSD-2-Clause
"""Independent FAT32 inspection of the bounded, generated EFI preview."""
from pathlib import Path
import os
import stat
import struct


def check(image: Path, files: dict[str, bytes]):
    """Compare directory names, chains and bytes without mounting the image."""
    def require(condition):
        if not condition:
            raise ValueError('Invalid EFI preview')

    info = image.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_size == 256 * 1024 * 1024)
    with image.open('rb') as stream:
        opened = os.fstat(stream.fileno())
        require((opened.st_dev, opened.st_ino, opened.st_size) ==
                (info.st_dev, info.st_ino, info.st_size))

        def read(offset, size):
            require(0 <= offset <= info.st_size and 0 <= size <= info.st_size - offset)
            stream.seek(offset)
            data = stream.read(size)
            require(len(data) == size)
            return data

        def u16(data, at):
            return struct.unpack_from('<H', data, at)[0]

        def u32(data, at):
            return struct.unpack_from('<I', data, at)[0]

        boot = read(0, 512)
        require(boot[510:] == b'\x55\xaa' and u16(boot, 11) == 512)
        spc, reserved, copies = boot[13], u16(boot, 14), boot[16]
        total, fat_sectors = u32(boot, 32), u32(boot, 36)
        root, fsinfo, backup = u32(boot, 44), u16(boot, 48), u16(boot, 50)
        require(spc in (1, 2, 4, 8, 16, 32, 64, 128) and copies == 2)
        require(reserved >= 8 and total * 512 == info.st_size and fat_sectors > 0)
        require(u16(boot, 17) == u16(boot, 19) == u16(boot, 22) == 0)
        require(u32(boot, 28) == 2048 and u16(boot, 40) == u16(boot, 42) == 0)
        data_start = reserved + copies * fat_sectors
        count = (total - data_start) // spc
        require(65525 <= count < 0x0ffffff5 and 2 <= root < count + 2)
        require((count + 2) * 4 <= fat_sectors * 512)
        require(0 < fsinfo < backup and backup + fsinfo < reserved)
        require(read(backup * 512, 512) == boot)
        hints = read(fsinfo * 512, 512)
        require(read((backup + fsinfo) * 512, 512) == hints)
        require(u32(hints, 0) == 0x41615252 and u32(hints, 484) == 0x61417272)
        require(hints[508:] == b'\0\0\x55\xaa')
        require(hints[4:484] == bytes(480) and hints[496:508] == bytes(12))
        for sector in range(reserved):
            if sector not in (0, fsinfo, backup, backup + fsinfo):
                require(read(sector * 512, 512) == bytes(512))
        fat = read(reserved * 512, fat_sectors * 512)
        require(read((reserved + fat_sectors) * 512, len(fat)) == fat)
        require(u32(fat, 0) == 0x0fffff00 | boot[21] and u32(fat, 4) >= 0x0ffffff8)
        require(fat[(count + 2) * 4:] == bytes(len(fat) - (count + 2) * 4))
        claimed, found, directories = set(), {}, set()
        cluster_bytes = spc * 512

        def cluster(number):
            return (data_start + (number - 2) * spc) * 512

        def chain(first):
            output = bytearray()
            while True:
                require(2 <= first < count + 2 and first not in claimed)
                claimed.add(first)
                output.extend(read(cluster(first), cluster_bytes))
                first = u32(fat, first * 4)
                require(first <= 0x0fffffff)
                if first >= 0x0ffffff8:
                    return bytes(output)

        def directory(first, parent, prefix):
            require(prefix not in directories)
            directories.add(prefix)
            raw = chain(first)
            pending, names, dots = [], set(), set()
            for at in range(0, len(raw), 32):
                entry = raw[at:at + 32]
                if entry[0] == 0:
                    require(not pending and raw[at:] == bytes(len(raw) - at))
                    break
                require(entry[0] != 0xe5)
                if entry[11] == 15:
                    pending.append(entry)
                    continue
                short = entry[:11]
                name = short[:8].decode('ascii').rstrip()
                extension = short[8:].decode('ascii').rstrip()
                if extension:
                    name += '.' + extension
                if pending:
                    require(pending[0][0] == 0x40 | len(pending) and len(pending) <= 20)
                    checksum = 0
                    for byte in short:
                        checksum = (((checksum & 1) << 7) + (checksum >> 1) + byte) & 255
                    text = b''
                    for ordinal, part in enumerate(reversed(pending), 1):
                        require(part[0] == ordinal | (0x40 if ordinal == len(pending) else 0))
                        require(part[12] == 0 and part[13] == checksum and part[26:28] == b'\0\0')
                        text += part[1:11] + part[14:26] + part[28:32]
                    units = list(struct.unpack('<' + 'H' * (len(text) // 2), text))
                    if 0 in units:
                        end = units.index(0)
                        require(all(unit == 0xffff for unit in units[end + 1:]))
                        text = text[:end * 2]
                    name = text.decode('utf-16le')
                    pending.clear()
                require(name and '/' not in name and '\\' not in name and name not in names)
                names.add(name)
                first_child = u16(entry, 20) << 16 | u16(entry, 26)
                size, attr = u32(entry, 28), entry[11]
                if name in ('.', '..'):
                    require(prefix and attr == 16 and size == 0)
                    require(first_child == (first if name == '.' else parent))
                    dots.add(name)
                elif attr == 8:
                    require(not prefix and first_child == size == 0 and not pending)
                elif attr == 16:
                    require(size == 0 and prefix.count('/') < 3)
                    directory(first_child, 0 if first == root else first, prefix + name + '/')
                else:
                    require(attr == 32 and prefix + name in files and size > 0)
                    content = chain(first_child)
                    require(len(content) == (size + cluster_bytes - 1) // cluster_bytes * cluster_bytes)
                    require(content[:size] == files[prefix + name] and content[size:] == bytes(len(content) - size))
                    require(prefix + name not in found)
                    found[prefix + name] = True
            require(not pending and dots == ({'.', '..'} if prefix else set()))

        directory(root, 0, '')
        require(set(found) == set(files))
        require(directories == {'', 'EFI/', 'EFI/BOOT/', 'BOOT/'})
        require(u32(hints, 488) == count - len(claimed))
        first_free = next((number for number in range(2, count + 2) if number not in claimed), 0xffffffff)
        require(u32(hints, 492) == first_free)
        for number in range(2, count + 2):
            require((u32(fat, number * 4) != 0) == (number in claimed))
        # Read free runs in bounded chunks independently of chain placement.
        run = None
        for number in range(2, count + 3):
            if number < count + 2 and number not in claimed:
                if run is None:
                    run = number
            elif run is not None:
                start, end = cluster(run), cluster(number)
                while start < end:
                    length = min(1024 * 1024, end - start)
                    require(read(start, length) == bytes(length))
                    start += length
                run = None
        tail = cluster(count + 2)
        require(read(tail, total * 512 - tail) == bytes(total * 512 - tail))
