# SPDX-License-Identifier: BSD-2-Clause
import hashlib,json
from pathlib import Path
SDK_PIN = "f6bc6d6da3b051e1e4617e60ae256cbd35d193b608631ac29f7c42dbe73b13dc"
def digest(path):
 with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def sdk_tools(sdk):
    manifest = sdk / "SHA256SUMS"
    if digest(manifest) != SDK_PIN:
        raise ValueError("unexpected development SDK manifest")
    entries = dict(line.split("  ", 1)[::-1] for line in manifest.read_text().splitlines())
    for name, sha in entries.items():
        if name.startswith("stage/usr/") or name == "tools.lock.json":
            if digest(sdk / name) != sha:
                raise ValueError(f"changed SDK input {name}")
    for path in (sdk / "stage/usr/include").rglob("*"):
        if path.is_symlink() or (path.is_file() and str(path.relative_to(sdk)) not in entries):
            raise ValueError(f"untracked SDK input {path}")
    lock = json.loads((sdk / "tools.lock.json").read_text())["tools"]
    for name in ("clang", "nm", "lld", "readelf", "objdump"):
        if digest(Path(lock[name]["path"])) != lock[name]["sha256"]:
            raise ValueError(f"changed target tool {name}")
    return {name: lock[name]["path"] for name in ("clang", "nm", "lld", "readelf", "objdump")}
