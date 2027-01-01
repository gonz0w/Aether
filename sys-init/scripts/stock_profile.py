# SPDX-License-Identifier: BSD-2-Clause
"""Select only the separate non-visible four-image development Owner."""
from pathlib import Path


def option(parser):
    parser.add_argument('--stock-pair', nargs=2, type=Path, metavar=('PANEL', 'WORKER'),
                        help='select FvwmDesktop and fvwm-desktop-worker instead of the IPC probe')


def select(parser, args):
    if not args.stock_pair:
        return
    if (args.visible_root or args.desktop_network or args.package_pins or
            args.desktop_module or args.desktop_goclient or
            not args.desktop_manager or not args.desktop_xserver or
            getattr(args, 'desktop_entry', 'joint') != 'joint'):
        parser.error('stock pair needs only the separate joint manager and X server')
    panel, worker = args.stock_pair
    if (panel.name != 'FvwmDesktop' or worker.name != 'fvwm-desktop-worker' or
            panel.parent.resolve() != worker.parent.resolve() or
            panel.is_symlink() or worker.is_symlink()):
        parser.error('expected adjacent stock panel and worker files')
    args.desktop_module, args.desktop_goclient = panel, worker


def tag(role):
    return {'module': 'panel', 'goclient': 'worker'}.get(role, role)
