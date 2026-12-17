# SPDX-License-Identifier: BSD-2-Clause
"""Seal one explicit checkpoint transition for the private bytecount root."""
import argparse
from hashlib import sha256
from pathlib import Path
import secrets

RECORD = '9ec88bfcd7032d5d61e608b38c3893007d6401e3d17682774bec44feb4c9dfbf'
TARGET = 'a657e3fc4236d84d8119d983ddc0ba6e060aad3e9711c1389257397b9e79b91d'
DESCRIPTOR = 'cae52cc3f6f9c20321417771847bca97727af0f5ac5cc6329588b5e1333a9ccb'


def validate(data):
    if (len(data) != 106 or data[:8] != b'AERM0001' or data[8:40].hex() != RECORD
            or not any(data[40:72])):
        raise ValueError('wrong removal request or record')
    start, end = data[-2:]
    if not ((start < end <= 13 or start == end == 13)
            and (start != 0 or end == 1) and bool(start) == any(data[72:104])):
        raise ValueError('wrong removal checkpoint or missing intent pin')
    return data


def read(path, pin):
    if path.is_symlink() or not path.is_file():
        raise ValueError('expected an ordinary removal request')
    with path.open('rb') as stream:
        data = stream.read(107)
    if sha256(data).hexdigest() != pin:
        raise ValueError('removal request digest mismatch')
    return validate(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--record', required=True, choices=[RECORD])
    parser.add_argument('--previous', type=Path)
    parser.add_argument('--previous-sha256')
    parser.add_argument('--intent')
    parser.add_argument('--to', type=int, required=True, choices=range(1, 14))
    args = parser.parse_args()
    try:
        if args.previous is None:
            if args.previous_sha256 is not None or args.intent is not None:
                raise ValueError('unexpected recovery inputs')
            start, operation, pin = 0, secrets.token_bytes(32), bytes(32)
        else:
            prev = read(args.previous, args.previous_sha256)
            start, operation = prev[-1], prev[40:72]
            pin = bytes.fromhex(args.intent or '')
            if len(pin) != 32 or pin.hex() != args.intent or (prev[-2] and pin != prev[72:104]):
                raise ValueError('supply the original intent digest')
        data = validate(b'AERM0001' + bytes.fromhex(args.record) + operation + pin
                        + bytes([start, args.to]))
        with args.output.open('xb') as stream:
            stream.write(data)
        print(sha256(data).hexdigest())
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
