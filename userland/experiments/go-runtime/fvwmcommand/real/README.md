# FvwmCommand host checks with FvwmMFL dispatch

The host control compiles immutable Desktop main object bytes at
`0de2c525a108e2b24cd3cf9560930f1efab27d88`. It selects unchanged local
request admission, file-provider listing and result construction statements
from FvwmMFL.c, links the full request.c parser and cJSON, and runs each CLI
invocation through a private Unix socket. A separate fixture connection
checks the real read-only action denial. The fault cases withhold or alter an
actual dispatcher response, then require client shutdown and reinvocation.

This host fixture checks local dispatch. The native desktop trial owns the
full FvwmMFL event loop, manager interaction and installed transport.

From the system root, use the local Desktop Git object database and an absent
output directory. Each compiler command has a 180-second limit.

```sh
python3 -B - <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, 'userland/experiments/go-runtime/fvwmcommand/real')
from control import prepare
print(prepare(Path('../desktop-menu-246'), Path('zig-out/416-host/dispatcher')))
PY
```

The lead's Go build calls `control.check(client, path, version, library)` after
building the real pinned CLI with the bounded exchange. Alternatively, set
`FVWMMFL_REAL_LIBRARY` to the produced dispatch.dylib before calling check.
The host command and its endpoint path belong to that build's temporary
workspace. Remove the generated shared library after recording the compact
receipt and all results.
