# SPDX-License-Identifier: BSD-2-Clause
"""Canonical producer for the closed AEPH0001 boot reference contract."""
import struct

SCRIPT_BYTES = 41089
TOOL_BYTES_MAX = 96 * 1024
PAYLOAD_BYTES_MAX = 237831


def pack(script, dirname, sha256sum):
    """The four objects are fixed; paths or arbitrary members are not inputs."""
    if len(script) != SCRIPT_BYTES:
        raise ValueError('hash leaf requires the unchanged 41089-byte script')
    if any(not 0 < len(tool) <= TOOL_BYTES_MAX for tool in (dirname, sha256sum)):
        raise ValueError('hash tool exceeds its closed 96 KiB intake')
    objects = (script, dirname, sha256sum, b'abcdef')
    total = 128 + sum(map(len, objects))
    header = bytearray(128)
    struct.pack_into('<8sIII', header, 0, b'AEPH0001', 1, 4, total)
    offset = 128
    for index, raw in enumerate(objects):
        struct.pack_into('<III', header, 32 + index * 24, index + 1, offset, len(raw))
        offset += len(raw)
    assert offset == total <= PAYLOAD_BYTES_MAX
    return bytes(header) + b''.join(objects)


def seed_mutations(dirname_bytes, sha256sum_bytes):
    if any(not 0 < size <= TOOL_BYTES_MAX for size in (dirname_bytes, sha256sum_bytes)):
        raise ValueError('hash tool exceeds its closed 96 KiB intake')
    # Three directories (including bootstrap /pkg), four file creates, script,
    # both executable streams, and the single six-byte input write.
    return 7 + (SCRIPT_BYTES + 4095) // 4096 + (dirname_bytes + 4095) // 4096 + (sha256sum_bytes + 4095) // 4096 + 1
