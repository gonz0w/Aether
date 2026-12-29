# SPDX-License-Identifier: BSD-2-Clause
"""Link the installed XCB terminal against the desktop descriptor runtime."""
import argparse
from pathlib import Path
import runpy
import subprocess
import tempfile

import server

HERE = Path(__file__).resolve().parent
recipe = server.recipe


def build(sdk, descriptor, output, *, ewmh_diagnostic=False, ewmh_geometry=False,
          ewmh_activation=False, ewmh_restart=False, ewmh_desktops=False,
          ewmh_workareas=False, ewmh_fullscreen=False, ewmh_lifecycle=False):
    recipe.check(not ewmh_restart or not (ewmh_diagnostic or ewmh_geometry or ewmh_activation),
                 'restart observation requires its separate diagnostic')
    recipe.check(not ewmh_desktops or not (ewmh_diagnostic or ewmh_geometry or ewmh_activation or ewmh_restart),
                 'desktop observation requires its separate diagnostic')
    recipe.check(not ewmh_workareas or not (ewmh_diagnostic or ewmh_geometry or ewmh_activation or
                                             ewmh_restart or ewmh_desktops),
                 'work area observation requires its separate diagnostic')
    recipe.check(not ewmh_fullscreen or not (ewmh_diagnostic or ewmh_geometry or ewmh_activation or
                                              ewmh_restart or ewmh_desktops or ewmh_workareas),
                 'fullscreen observation requires its separate diagnostic')
    recipe.check(not ewmh_lifecycle or not (ewmh_diagnostic or ewmh_geometry or ewmh_activation or
                                              ewmh_restart or ewmh_desktops or ewmh_workareas or ewmh_fullscreen),
                 'lifecycle observation requires its separate diagnostic')
    tools = recipe.sdk_tools(sdk)
    lib = sdk / 'stage/usr/lib'
    x11 = recipe.BUILD / 'x11'
    xcb = x11 / 'lib/libxcb.a'
    xau = x11 / 'lib/libXau.a'
    recipe.verify(xcb, 'c37fa4d0c27f3298dbb2c3639c70a319c4d834da266253260b16c0e0dd145057')
    recipe.verify(xau, 'ab2656c3ff397cee7ed169f832baa611f074be4ee236de7c9d34ab8f268d9674')
    recipe.verify(descriptor, '3a0caf62b3a90f0ce5565dbdd599a3e5a57e3e0e91053ad31b902da6419bc9b9')
    with tempfile.TemporaryDirectory(dir=recipe.BUILD) as directory:
        root = Path(directory)
        runtime = runpy.run_path(str(HERE.parent / 'native-service-runtime/build.py'))
        runtime['build'](sdk, root / 'runtime', desktop=True)
        obj = root / 'terminal.o'
        subprocess.run([tools['clang'], '--no-default-config', '--target=x86_64-linux-musl',
                        '-std=gnu11', '-D_GNU_SOURCE', '-Oz', '-ffunction-sections', '-fdata-sections',
                        '-fstack-protector-strong', '-fno-builtin', '-Wall', '-Wextra', '-Werror',
                        '-nostdinc', '-isystem', sdk / 'stage/usr/include', '-I', x11 / 'include',
                        *(['-DAETHER_EWMH_DIAGNOSTIC'] if ewmh_diagnostic or ewmh_geometry or ewmh_activation or ewmh_restart or ewmh_desktops or ewmh_workareas or ewmh_fullscreen or ewmh_lifecycle else []),
                        *(['-DAETHER_EWMH_GEOMETRY'] if ewmh_geometry or ewmh_activation else []),
                        *(['-DAETHER_EWMH_ACTIVATION'] if ewmh_activation else []),
                        *(['-DAETHER_EWMH_RESTART'] if ewmh_restart else []),
                        *(['-DAETHER_EWMH_DESKTOPS'] if ewmh_desktops else []),
                        *(['-DAETHER_EWMH_WORKAREAS'] if ewmh_workareas else []),
                        *(['-DAETHER_EWMH_FULLSCREEN'] if ewmh_fullscreen else []),
                        *(['-DAETHER_EWMH_LIFECYCLE'] if ewmh_lifecycle else []),
                        '-c', HERE / 'xcb-terminal.c', '-o', obj], check=True, timeout=30)
        image = root / 'client'
        link_map = root / 'client.map'
        subprocess.run([tools['lld'], '-static', '-s', '--gc-sections', '-z', 'noexecstack',
                        '--no-undefined', '-Map=' + str(link_map), lib / 'crt1.o', lib / 'crti.o',
                        '--start-group', obj, xcb, xau, descriptor, '--whole-archive',
                        root / 'runtime/libaether_runtime.a', '--no-whole-archive',
                        lib / 'libc.a', '--end-group', lib / 'crtn.o', '-o', image,
                        *('--wrap=' + n for n in server.INSTALLED_WRAPS if n != 'sysconf')],
                       check=True, timeout=30)
        symbols = {line.split()[-1] for line in link_map.read_text().splitlines() if line.strip()}
        for name in ('xcb_connect_to_fd', 'xcb_create_window', 'aefd_startup_native', '__wrap_main',
                     '__wrap_connect', '__wrap_writev', '__wrap_recv', '__wrap_poll'):
            recipe.check(name in symbols, 'missing installed terminal symbol ' + name)
        with output.open('xb') as target:
            target.write(image.read_bytes())
    print(output.name, output.stat().st_size, recipe.digest(output))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('sdk', 'descriptor', 'output'):
        parser.add_argument('--' + name, type=Path, required=True)
    parser.add_argument('--ewmh-diagnostic', action='store_true',
                        help='observe installed EWMH properties on an F8 press')
    parser.add_argument('--ewmh-geometry', action='store_true',
                        help='append desktop and frame geometry observations')
    parser.add_argument('--ewmh-activation', action='store_true',
                        help='append timed application and pager activation checks')
    parser.add_argument('--ewmh-restart', action='store_true',
                        help='observe two-client order and continuity across one F9 Restart')
    parser.add_argument('--ewmh-desktops', action='store_true',
                        help='observe desktop count and current changes on one F8')
    parser.add_argument('--ewmh-workareas', action='store_true',
                        help='observe legacy and partial work area reservations on one F8')
    parser.add_argument('--ewmh-fullscreen', action='store_true',
                        help='observe fullscreen selection and geometry restoration on one F8')
    parser.add_argument('--ewmh-lifecycle', action='store_true',
                        help='observe timestamped focus and iconic remapping on one F8')
    args = parser.parse_args()
    if args.ewmh_lifecycle and (args.ewmh_diagnostic or args.ewmh_geometry or args.ewmh_activation or
                                 args.ewmh_restart or args.ewmh_desktops or args.ewmh_workareas or args.ewmh_fullscreen):
        parser.error('lifecycle observation requires its separate diagnostic')
    if args.ewmh_fullscreen and (args.ewmh_diagnostic or args.ewmh_geometry or args.ewmh_activation or
                                 args.ewmh_restart or args.ewmh_desktops or args.ewmh_workareas):
        parser.error('fullscreen observation requires its separate diagnostic')
    if args.ewmh_workareas and (args.ewmh_diagnostic or args.ewmh_geometry or args.ewmh_activation or
                                args.ewmh_restart or args.ewmh_desktops):
        parser.error('work area observation requires its separate diagnostic')
    if args.ewmh_restart and (args.ewmh_diagnostic or args.ewmh_geometry or args.ewmh_activation):
        parser.error('restart observation requires its separate diagnostic')
    if args.ewmh_desktops and (args.ewmh_diagnostic or args.ewmh_geometry or args.ewmh_activation or args.ewmh_restart):
        parser.error('desktop observation requires its separate diagnostic')
    build(args.sdk.resolve(strict=True), args.descriptor, args.output,
          ewmh_diagnostic=args.ewmh_diagnostic, ewmh_geometry=args.ewmh_geometry,
          ewmh_activation=args.ewmh_activation, ewmh_restart=args.ewmh_restart,
          ewmh_desktops=args.ewmh_desktops, ewmh_workareas=args.ewmh_workareas,
          ewmh_fullscreen=args.ewmh_fullscreen,
          ewmh_lifecycle=args.ewmh_lifecycle)
