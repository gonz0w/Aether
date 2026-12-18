# Relink Aether's compiler with a modified TinyCC

Use this offline example to check that a change to the pinned TinyCC
library reaches the final compiler executable. Aether's
[compiler adapter](../../userland/experiments/filesystem-service/development-cc.c)
includes `libtcc.c` directly. Recompile the adapter, then link the compiler
with the original startup objects, providers and libc. Replacing a standalone
library file would leave this compiler unchanged.

The [example patch](r1-tinycc-relink.patch) changes one diagnostic after
the builder checks and extracts the upstream archive. It marks the change
in the extracted source, records both source hashes and gives the result
the profile `tinycc-relink-example`. The original archive and COPYING stay
intact. The modified build is for inspection only. Do not install, execute
or distribute it as the frozen candidate.

## Prepare a disposable checkout

Use the [offline inputs and host tools](R1-CANDIDATE.md#prepare-two-builds)
from the freeze. The review checkout supplies these instructions, the
patch and the verification tools. The disposable checkout supplies the
frozen build recipe and application source. Run from the **review checkout**
in a fresh shell. Set `inputs` to the absolute path of the prepared offline
dependencies. Use paths without whitespace. The example modifies one
script in a new detached clone under the review checkout's `.deps`
directory. Stop on any failure and preserve the first error.

```sh
set -e
export inputs="${inputs:?set inputs to the offline input directory}"
mkdir -p "$PWD/.deps"
scratch=$(mktemp -d "$PWD/.deps/relink394.XXXXXXXX")
export checkout="$scratch/system"
git clone --quiet --no-hardlinks --no-checkout . "$checkout"
git -C "$checkout" switch --detach 970cf280f694574f345a4163ec152c7a6f00346c
python3 -B sys-init/scripts/r1_candidate.py check "$checkout" --inputs "$inputs" \
  --lock-sha256 6258be1c6e6fa488c645fef2af080ad245ebbce886315bd07f2ee593a11f5c2b
```

## Build and compare

Continue in that shell. The existing bounded helper limits each build
aggregate to 300 seconds and 4 MiB of captured output. The compiler builder
checks symbols, relocations, load geometry and size. It does not run the
target executable. Confirm that the original compiler matches the frozen
hash before applying the example.

```sh
python3 -B - <<'PY'
from pathlib import Path
import hashlib, json, os, sys
sys.path.insert(0, 'sys-init/scripts')
from bounded_tools import run_tool

root = Path(os.environ['checkout']).resolve(strict=True)
deps = Path(os.environ['inputs']).resolve(strict=True)
work = root / 'userland/build/relink'
work.mkdir(mode=0o700, parents=True)
pins = Path('sys-init/docs/r1-combined-outputs.json').read_bytes()
if hashlib.sha256(pins).hexdigest() != '2c75752f30058625142fa050b1e6bd08f1841a7be9609750dc2c0d228e7a7620':
    raise ValueError('wrong frozen output record')
expected = json.loads(pins)['artifacts']
env = dict(PATH='/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin',
           LC_ALL='C', TZ='UTC', HOME=str(work), TMPDIR=str(work),
           PYTHONDONTWRITEBYTECODE='1')
def build(name, script, *args):
    cmd = [sys.executable, '-B', script, *map(str, args)]
    (work / (name + '.cmd.json')).write_text(json.dumps(cmd))
    run_tool(cmd, env, work / (name + '.log'), timeout=300, cwd=root)

def match(path, key):
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected[key]:
        raise ValueError('mismatch at ' + key)

tools = deps / 'source-tools.json'
sources = deps / 'source-inputs'
build('sdk', 'userland/experiments/native-c/build.py', '--io', '--source-build',
      '--tools-lock', tools, '--musl-archive', sources / 'musl-1.2.6.tar.gz',
      '--output', work / 'sdk', '--candidate-musl',
      deps / 'source384/musl_1.2.6-2.debian.tar.xz')
for key in ('sdk/sdk.json', 'sdk/stage/usr/lib/libc.a'):
    match(work / key, key)

def compiler(name):
    build(name, 'sys-init/scripts/build-development-cc.py', '--work', work / name,
          '--sdk', work / 'sdk', '--tools-lock', tools, '--archive',
          sources / 'tcc_0.9.27+git20200814.62c30a4a.orig.tar.bz2')
    match(work / name / 'runner.stripped.elf', 'combined/cc-fit/runner.stripped.elf')

compiler('original')
match(work / 'original/cc.stripped.elf', 'combined/cc-fit/cc.stripped.elf')

patch = Path('sys-init/docs/r1-tinycc-relink.patch').resolve(strict=True)
if hashlib.sha256(patch.read_bytes()).hexdigest() != 'f5cb1e7003e1eb9d7306305279571c113033d455e0f5a22d718d1cc273ad7abe':
    raise ValueError('unexpected example patch')
run_tool(['git', 'apply', str(patch)], env, work / 'patch.log', timeout=30, cwd=root)
compiler('modified')

a, b = work / 'original', work / 'modified'
before, after = [json.loads((p / 'receipt.json').read_bytes()) for p in (a, b)]
if after['profile'] != 'tinycc-relink-example' or len(after['patches']) != 1:
    raise ValueError('missing example identity')
for key in ('sources', 'source_sha256', 'sdk_receipt_sha256', 'sdk_stage_sha256',
            'config_sha256', 'tools_sha256', 'license_sha256', 'provider_sha256'):
    if before[key] != after[key]:
        raise ValueError('unexpected change in ' + key)
if (a / 'COPYING').read_bytes() != (b / 'COPYING').read_bytes():
    raise ValueError('notice changed')
marker = b'relink demo error: '
for filename in ('cc.o', 'cc.stripped.elf'):
    if marker in (a / filename).read_bytes() or marker not in (b / filename).read_bytes():
        raise ValueError('unexpected diagnostic in ' + filename)
print('Relink confirmed', after['compiler_sha256'], after['runner_sha256'])

sys.path.insert(0, str(root / 'pkg-mgr'))
from development_bundle import cc_frame

def frame(folder, record):
    return cc_frame((folder / 'cc.stripped.elf').read_bytes(),
                    (folder / 'COPYING').read_bytes(),
                    (folder / 'runner.stripped.elf').read_bytes(),
                    before['tools_sha256'], record, before)

frame(a, before)
try:
    frame(b, after)
except ValueError as error:
    if str(error) != 'unmatched compiler or runner fit':
        raise
else:
    raise ValueError('example accepted as a production compiler')
print('Original accepted and modified profile refused')
PY
```

Expect `Relink confirmed` with two digests, then
`Original accepted and modified profile refused`. The first digest is
for the modified compiler. The second must match the frozen runner.
The diagnostic must appear in both the changed object and stripped
executable. The final check exercises the normal package builder in memory.
It must reject the example receipt.

Inspect `$checkout/userland/build/relink/{original,modified}` for each
`receipt.json`, `commands.json`, `COPYING` and the extracted
`upstream/libtcc.c`. Keep compact receipts, commands, hashes and any
failure logs. Retire only the disposable checkout after review.
[The recorded result](https://github.com/gonz0w/Aether/issues/394)
covers this specific source and host toolchain. This exercise does not
deliver source to recipients or establish legal or release clearance.
See [remaining source obligations](R1-CANDIDATE.md#corresponding-source-and-redistribution).
