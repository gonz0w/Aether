# SPDX-License-Identifier: BSD-2-Clause
"""Bind the combined personal Slate protocol to reviewed package selections."""

OFFLINE_SLATE_R1 = (
    '04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
    'de4926e0b17fb870d051a499678d24df36f921fbb9e3fd052611364c3f367408',
)
NETWORK_SLATE = (
    '7aa11cf9c8659e47ceb08b8373ba5217d2ac96da0aaa8b4c05cd694599cfcdea',
    '2ad6e091545f4f367702e860647248329e6411b627ec5bad3f263c738bff0cee',
)
NETWORK_SLATE_R1 = (
    NETWORK_SLATE[0],
    '595d2fd5fe023cefbbe9f379112c59cdd4c01695e86e8496db985d05aec95cb4',
)


def network_slate(package_pins, desktop_network):
    pins = tuple(package_pins or ())
    if not any(pin in NETWORK_SLATE or pin in NETWORK_SLATE_R1 for pin in pins):
        return False
    if pins not in (NETWORK_SLATE, NETWORK_SLATE_R1) or not desktop_network:
        raise ValueError('personal Slate network selection requires matching pins and networking')
    return True


def offline_slate(package_pins, desktop_network):
    # Other offline profiles share the Origins manifest, but not this seat.
    pins = tuple(package_pins or ())
    if OFFLINE_SLATE_R1[1] not in pins:
        return False
    if pins != OFFLINE_SLATE_R1 or desktop_network:
        raise ValueError('interactive R1 Slate requires matching offline pins')
    return True
