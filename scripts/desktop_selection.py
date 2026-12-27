# SPDX-License-Identifier: BSD-2-Clause
"""Bind the combined personal Slate protocol to its exact network package."""

NETWORK_SLATE = (
    '7aa11cf9c8659e47ceb08b8373ba5217d2ac96da0aaa8b4c05cd694599cfcdea',
    '2ad6e091545f4f367702e860647248329e6411b627ec5bad3f263c738bff0cee',
)


def network_slate(package_pins, desktop_network):
    pins = tuple(package_pins or ())
    if not any(pin in NETWORK_SLATE for pin in pins):
        return False
    if pins != NETWORK_SLATE or not desktop_network:
        raise ValueError('personal Slate network selection requires matching pins and networking')
    return True
