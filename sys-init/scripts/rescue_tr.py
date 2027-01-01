# SPDX-License-Identifier: BSD-2-Clause
"""Closed rescue reference for the first standalone GNU command."""
import hashlib
import struct

MODE = 'development-rescue-tr'
BANNER = b'AETHER RESCUE TR v=1\n'
SHELL_SHA256 = '8a8b17c7623d2b09cbd1be30238cf66a5938f838475a2e68bafe9e8e66089b4e'
ELF_SHA256 = '0a05cca0b9bbdcafe4d1f70957b0046407381fee4792a2148ab7e9da545a07e1'
LIMIT = 176 * 1024
HEADER = struct.Struct('<8sI52x')


def pack(binary):
    if not (64 <= len(binary) <= LIMIT and hashlib.sha256(binary).hexdigest() == ELF_SHA256):
        raise ValueError('wrong rescue tr executable')
    return HEADER.pack(b'AERTR001', len(binary)) + binary


def read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected regular rescue tr executable')
    with path.open('rb') as stream:
        return pack(stream.read(LIMIT + 1))


def validate(raw):
    if pack(raw[HEADER.size:]) != raw:
        raise ValueError('invalid rescue tr header')


def check_selection(members, enabled):
    owner = members['owner.bin']
    if enabled != (BANNER in owner) or any(
            enabled != (hashlib.sha256(members.get(name, b'')).hexdigest() == SHELL_SHA256)
            for name in ('zsh.elf', 'helper.elf')):
        raise ValueError('rescue tr Owner, shell and selection differ')
    if enabled and hashlib.sha256(members['boot-data.bin']).digest() not in owner:
        raise ValueError('rescue tr Owner reference mismatch')
