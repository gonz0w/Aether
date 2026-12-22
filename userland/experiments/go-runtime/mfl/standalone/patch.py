# SPDX-License-Identifier: BSD-2-Clause
"""Select the admitted diskless listener in the full upstream module."""
from pathlib import Path
import hashlib
import json

def patch_source(root: Path):
    pin = json.loads((Path(__file__).parent / 'source.json').read_text())
    for name, digest in pin['files'].items():
        if hashlib.sha256((root / name).read_bytes()).hexdigest() != digest:
            raise ValueError('changed pinned module input ' + name)
    path = root / 'modules/FvwmMFL/FvwmMFL.c'
    text = path.read_text()
    start = text.index('\tset_pathnames();', text.index('int main('))
    end = text.index('\n\t/* Create new event base */', start)
    text = text[:start] + '\tsocket_name = "/private/FvwmMFL";\n\tsocket_basepath = "/private";\n' + text[end:]
    text = text.replace('\tsetup_signal_handlers(base);', '\t/* Owner supervises this capability-bound development process. */')
    text = text.replace('\tchmod(socket_name, 0600);', '\t/* Listener admission fixes the sole client identity. */')
    text = text.replace('\tunlink(socket_name);', '\t/* Owner retires the listener. */')
    path.write_text(text)
