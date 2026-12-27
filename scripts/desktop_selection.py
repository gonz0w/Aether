# SPDX-License-Identifier: BSD-2-Clause
"""Bind the combined personal Slate protocol to its exact network package."""

NETWORK_SLATE = (
    '7aa11cf9c8659e47ceb08b8373ba5217d2ac96da0aaa8b4c05cd694599cfcdea',
    '306db737d34cffc2ccb28a65183c6b56ef7f322709c6b6b0e053730f97cf0cdf',
)


def network_slate(package_pins, desktop_network):
    pins = tuple(package_pins or ())
    if not any(pin in NETWORK_SLATE for pin in pins):
        return False
    if pins != NETWORK_SLATE or not desktop_network:
        raise ValueError('personal Slate network selection requires matching pins and networking')
    return True
