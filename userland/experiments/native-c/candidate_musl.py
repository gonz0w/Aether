# SPDX-License-Identifier: BSD-2-Clause
"""Apply the three owner-selected Debian musl corrections to a fresh native SDK."""
import hashlib
import json
from pathlib import Path
import tarfile

LOCK_PATH = Path(__file__).with_name("candidate-musl.lock.json")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def apply_corrections(archive, source, output, run):
    lock = json.loads(LOCK_PATH.read_text())
    require(sha(archive) == lock["sha256"], "Candidate musl archive differs")
    evidence = {"archive_sha256": lock["sha256"], "lock_sha256": sha(LOCK_PATH),
                "patch_tool_sha256": sha(Path("/usr/bin/patch")), "patches": []}
    with tarfile.open(archive) as packaging:
        members = packaging.getmembers()
        names = [member.name for member in members]
        require(len(names) == len(set(names)), "Duplicate Debian archive member")
        for patch in lock["patches"]:
            member = packaging.getmember("debian/patches/" + patch["name"])
            require(member.isfile(), "Candidate patch must be a regular file")
            data = packaging.extractfile(member).read()
            require(hashlib.sha256(data).hexdigest() == patch["sha256"],
                    "Candidate patch differs")
            for name, hashes in patch["files"].items():
                target = source / name
                before = sha(target) if target.exists() else None
                require(before == hashes["before_sha256"], "Candidate preimage differs: " + name)
            patch_path = output / patch["name"]
            patch_path.write_bytes(data)
            log = run("candidate-" + patch["name"],
                      ["/usr/bin/patch", "--batch", "--fuzz=0", "-p1", "-i", str(patch_path)],
                      cwd=source)
            require("offset" not in log and "fuzz" not in log,
                    "Candidate patch required an offset or fuzz")
            for name, hashes in patch["files"].items():
                require(sha(source / name) == hashes["after_sha256"],
                        "Candidate postimage differs: " + name)
            evidence["patches"].append(patch)
    (output / "candidate-musl.json").write_text(json.dumps(evidence, indent=2) + "\n")
    return evidence
