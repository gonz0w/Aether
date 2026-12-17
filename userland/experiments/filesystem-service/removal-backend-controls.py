#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause
"""Check confirmed cleanup bodies with controlled leaves and real target headers."""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent
BACKEND = ROOT / 'user/storage/openzfs-volume'
sys.path.insert(0, str(ROOT / 'sys-init/scripts'))
from bounded_tools import run_tool


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tools-lock', required=True, type=Path)
    parser.add_argument('--base', required=True, type=Path)
    parser.add_argument('--work', required=True, type=Path)
    parser.add_argument('--evidence', required=True, type=Path)
    args = parser.parse_args()
    work, evidence, base = args.work.resolve(), args.evidence.resolve(), args.base.resolve()
    work.mkdir(parents=True, exist_ok=False)
    evidence.mkdir(parents=True, exist_ok=False)
    pins = json.loads(args.tools_lock.read_bytes())['tools']
    clang = Path(pins['clang']['path'])
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    if sha(clang) != pins['clang']['sha256']:
        raise ValueError('clang changed')
    sources = [Path(__file__), HERE / 'removal-backend-controls.c',
               HERE / 'import-backend-controls.py', HERE / 'import-backend-controls.c',
               *(BACKEND / n for n in ('zpl-mutate.c', 'zpl-directories.c',
                 'zpl-removal.inc', 'zpl-removal.h', 'zpl-import.inc',
                 'zpl-import-acl.inc', 'zpl-metadata.c'))]
    report = dict(scope='Controlled OpenZFS leaves and target compilation only',
                  sources={str(p.relative_to(ROOT)): sha(p) for p in sources}, commands=[])
    deadline = time.monotonic() + 180
    def save():
        (evidence / 'result.json').write_text(json.dumps(report, indent=2) + '\n')
    def run(label, argv):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('cleanup controls budget')
        row = dict(label=label, argv=list(map(str, argv)))
        report['commands'].append(row)
        save()
        result = run_tool(row['argv'], {'PATH': '/usr/bin:/bin', 'LC_ALL': 'C',
                          'TMPDIR': '/private/tmp'}, evidence / (label + '.log'),
                          timeout=min(60, remaining), limit=4 * 1024 * 1024, cwd=ROOT)
        row['passed'] = True
        save()
        return result
    try:
        spec = importlib.util.spec_from_file_location('import_controls', HERE / 'import-backend-controls.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        text = (BACKEND / 'zpl-mutate.c').read_text()
        common = ''.join(module.function(text, n) for n in (
            'mutation_name', 'mutation_input', 'mutation_load', 'mutation_absent',
            'mutation_begin', 'mutation_bind', 'mutation_finish', 'mutation_parent'))
        release = text.replace('static void mutation_release(', 'static int mutation_release(', 1)
        common = module.function(release, 'mutation_release').replace('static int ', 'static void ', 1) + common
        start = text.index('struct mutation_node {')
        common = text[start:text.index('};', start) + 2] + '\n' + common
        (work / 'import-common-functions.inc').write_text(common)
        (work / 'import-metadata-function.inc').write_text(module.function(
            (BACKEND / 'zpl-metadata.c').read_text(), 'hash_private_acl'))
        (work / 'sys').mkdir()
        (work / 'sys/sha2.h').write_text("""#include <CommonCrypto/CommonDigest.h>
typedef CC_SHA256_CTX SHA2_CTX;
#define SHA256 0
static void SHA2Init(int algorithm, SHA2_CTX *s) { (void)algorithm; CC_SHA256_Init(s); }
static void SHA2Update(SHA2_CTX *s, const void *p, size_t n) { CC_SHA256_Update(s, p, (CC_LONG)n); }
static void SHA2Final(unsigned char *out, SHA2_CTX *s) { CC_SHA256_Final(out, s); }
""")
        sdk = run('host-sdk', ['/usr/bin/xcrun', '--show-sdk-path']).decode().splitlines()[-1]
        defines = ['-DAETHER_FS_PACKAGE_HASH', '-DAETHER_FS_PACKAGE_QUERY',
                   '-DAETHER_FS_PACKAGE_IMPORT', '-DAETHER_FS_PACKAGE_REMOVAL',
                   '-DAETHER_ZPL_ORDERED_WRITE', '-DAETHER_PACKAGE_IMPORT_PHASE=4']
        binary = work / 'controls'
        run('host-build', [clang, '--no-default-config', '-std=c17', '-Wall', '-Wextra', '-Werror',
            '-Wno-unused-function', '-Wno-deprecated-declarations', '-fsanitize=undefined', '-fno-sanitize-recover=all',
            '-isysroot', sdk, *defines, '-I' + str(work), '-I' + str(BACKEND),
            HERE / 'removal-backend-controls.c', '-o', binary])
        print(run('host-check', [binary]).decode(), end='')
        support = base / 'support'
        roots = dict(root=ROOT, work=work, support=support,
                     zfs=support / 'zfs-71a9f9578616a90c3c14bb59629fb4d31bfd68d1',
                     sdk=base / 'sdk/stage/usr',
                     clang_resource=Path(run('clang-resource', [clang, '-print-resource-dir']).decode().strip()))
        flags = json.loads((ROOT / 'scripts/r1-openzfs-compile.json').read_bytes())['flags'][9]
        flags = [re.sub(r'@([a-z_]+)', lambda m: str(roots[m[1]]), f) for f in flags]
        for label, selected in [('target-legacy', []), ('target-removal', defines)]:
            run(label, [clang, *flags, *selected, '-c', BACKEND / 'zpl-metadata.c', '-o', work / (label + '.o')])
        if any(sha(p) != report['sources'][str(p.relative_to(ROOT))] for p in sources):
            raise ValueError('control sources changed')
        report['status'] = 'passed'
        save()
    except BaseException as error:
        report.update(status='failed', error=str(error))
        save()
        raise


if __name__ == '__main__':
    main()
