# SPDX-License-Identifier: BSD-2-Clause
"""Bind the combined personal Slate protocol to reviewed package selections."""

OFFLINE_SLATE_R1 = (
    '04eb0766e3571c305037f34e0640c757b7f8dbf1a6def104c265ec6080072f98',
    'de4926e0b17fb870d051a499678d24df36f921fbb9e3fd052611364c3f367408',
)
OFFLINE_SLATE_DEFAULTS = (
    OFFLINE_SLATE_R1[0],
    'a9e282a498a861e4f1dbc6bec32087bc530b883049f7d088d9ec8c4952047827',
)
# Desktop #699 has its own manifest and no network derivative.
OFFLINE_SLATE_ORDER = (
    '9004a7cd533348b6fb97c7000ac779139c9e98b7e5ac7e7cf495addab8888025',
    '9504a4d3d116a56ea19ff8a4d17a917acd2b3602d5ca014acdc86acb8ba55fb3',
)
NETWORK_SLATE = (
    '7aa11cf9c8659e47ceb08b8373ba5217d2ac96da0aaa8b4c05cd694599cfcdea',
    '2ad6e091545f4f367702e860647248329e6411b627ec5bad3f263c738bff0cee',
)
NETWORK_SLATE_R1 = (
    NETWORK_SLATE[0],
    '595d2fd5fe023cefbbe9f379112c59cdd4c01695e86e8496db985d05aec95cb4',
)
PLANNED_OFFLINE = (
    '7df74bde303863772dde119e5cc30d898bfd4cad7225afcda7bbef71e2f02aab',
    '8a5bf3e37fc7cfd5dea3e34c0168584ce8d6aab73b90690194c58d35a65a4145',
)
PLANNED_NETWORK = (
    'e0312d6da07924b3e31150c49b9067bc441a20fec644fd66a085b1ae9f15dc45',
    '6a6768bcacab0e83f35bd20a9f0a6ff547aca64bf5cf6cc526f0fa90e5e189c3',
)


def network_slate(package_pins, desktop_network):
    pins = tuple(package_pins or ())
    choices = (NETWORK_SLATE, NETWORK_SLATE_R1, PLANNED_NETWORK)
    if not any(pin in choice for pin in pins for choice in choices):
        return False
    if pins not in choices or not desktop_network:
        raise ValueError('personal Slate network selection requires matching pins and networking')
    return True


def offline_slate(package_pins, desktop_network):
    # The shared Origins manifest alone does not select an interactive pair.
    pins = tuple(package_pins or ())
    choices = (OFFLINE_SLATE_R1, OFFLINE_SLATE_DEFAULTS, PLANNED_OFFLINE, OFFLINE_SLATE_ORDER)
    if not any(pin != OFFLINE_SLATE_R1[0] and pin in pair for pin in pins for pair in choices):
        return False
    if pins not in choices or desktop_network:
        raise ValueError('interactive R1 Slate requires matching offline pins')
    return True
