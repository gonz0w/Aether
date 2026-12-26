# SPDX-License-Identifier: BSD-2-Clause
"""Reconstruct an isolated AF07 engine with an explicit desktop seed provider."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


# Applied after the AF07 failure catalogue has assigned site 29. Only the
# installed package probe writer selects this change to its generated libzpool.
DRAW_FAILURE = (
    """        if (aether_random_call(0x2b000, ptr, count) != (long)count)
            (aether_pool_failure_site(29), _Exit(125));""",
    """        long result = aether_random_call(0x2b000, ptr, count);
        if (result != (long)count) {
            /* Only known native errors cross the diagnostic boundary. */
            unsigned cause;
            switch (result) {
            case -9: case -13: case -14: case -22: case -28:
                cause = (unsigned)-result;
                break;
            default:
                cause = result < 0 ? 255 : result == 0 ? 0 : result < (long)count ? 1 : 2;
            }
            aether_pool_failure_site(29);
            aether_pool_failure_site(cause);
            aether_pool_failure_site((unsigned)(count - 1));
            _Exit(125);
        }""")


# Pinned v3 backend after the AF07 diagnostic instrumentation. Apply only
# to the private generated copy shared by the installed package pair.
ENGINE_ADMISSION = (
    'db7279e5db84b1c917bc3a65c3c722c304f140c63c4b871d749e786526377aa5',
    """    if ((long)op < 0 || (r8 != 8192 && r8 != 128))
        return ENOTSUP;
    capacity = r8 == 8192 ? 82 : 2;""",
    """    if ((long)op < 0)
        return ENOTSUP;
    switch (r8) {
    case 128:
        capacity = 2;
        break;
    case 8192:
    case 16384:
    case 32768:
    case 65536:
    case 131072:
        capacity = 82;
        break;
    default:
        return ENOTSUP;
    }""")


def build(deps, source, extra_objects, output, run_build, env, *, package_seed=False, package_tree=False):
    """Link an isolated desktop engine. The supplied provider owns aether_seed_desktop.

    All generated source and intermediates stay under the new output directory.
    Existing dependency closures are verified by their original builders.
    """
    deps, source, output = map(Path, (deps, source, output))
    objects = [Path(p).resolve(strict=True) for p in extra_objects]
    source = source.resolve(strict=True)
    env = dict(env)
    env['AETHER_HOST_DEPENDENCY_ROOT'] = str(
        (deps / 'native-current/sdk').resolve().parents[2])
    if package_seed and not objects:
        raise ValueError('entropy diagnostic requires the package writer')
    if output.name != 'filesystem.elf' or output.exists():
        raise ValueError('new filesystem.elf output required')
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='seed-link-', dir=output.parent) as temp:
        view = Path(temp)
        shutil.copytree(ROOT / 'scripts', view / 'scripts',
                        ignore=shutil.ignore_patterns('__pycache__'))
        shutil.copytree(ROOT / 'user', view / 'user')
        for name in ('kernel', 'sys-init', 'boot', 'LICENSE'):
            (view / name).symlink_to(ROOT / name)
        shutil.copytree(deps.parent / 'userland/build/service-deliveries',
                        view / 'userland/build/service-deliveries')
        (view / '.deps').symlink_to(deps.resolve(strict=True))
        receipt = deps / 'fs-launch-af07-2026-10-25-v3/build.json'
        if hashlib.sha256(receipt.read_bytes()).hexdigest() != (
                '2c5978b03af7d0cd0349e88c854e70d29a061de4f43dad68ae5598d548fb4a7c'):
            raise ValueError('AF07 build receipt changed')
        from source_paths import LEGACY
        historical = LEGACY / 'Aether'
        pins = {}
        for name, expected in json.loads(receipt.read_text())['inputs'].items():
            path = Path(name)
            if not path.is_relative_to(historical):
                continue
            relative = path.relative_to(historical)
            if relative.parts[0] not in ('scripts', 'user'):
                continue
            original = (Path(env['AETHER_HOST_DEPENDENCY_ROOT']) / relative).read_bytes()
            if hashlib.sha256(original).hexdigest() != expected:
                raise ValueError('historical AF07 source changed: ' + name)
            target = view / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(original)
            pins[name] = expected
        # The public route adds only relocation of original absolute recipes.
        shutil.copyfile(ROOT / 'scripts/openzfs_elapsed.py',
                        view / 'scripts/openzfs_elapsed.py')
        options = dict(source=str(source), objects=list(map(str, objects)),
                       admission=ENGINE_ADMISSION if package_tree else None,
                       draw_failure=DRAW_FAILURE if package_seed else None,
                       historical_sources=pins, route_sha256=hashlib.sha256(
                           (ROOT / 'scripts/openzfs_elapsed.py').read_bytes()).hexdigest(),
                       output=str(output.resolve()))
        (view / 'options.json').write_text(json.dumps(options))
        script = view / 'build.py'
        script.write_text(DRIVER)
        run_build([sys.executable, '-B', str(script)], output.parent,
                  'seed-engine', env)
    return json.loads(output.with_suffix('.json').read_text())


DRIVER = r'''
import hashlib,json,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root/'scripts'))
import fs_metadata_launch as launch
options=json.loads((root/'options.json').read_text())
source=Path(options['source']);output=Path(options['output'])
tools=json.loads((root/'.deps/native-current/sdk/tools.lock.json').read_text())['tools']
owner=launch.owner_intake(root/'userland/build/service-deliveries/filesystem-af07-owner-2026-10-21-v1')
deadline=time.monotonic()+295
work=root/'launch';work.mkdir()
destination=root/'result';destination.mkdir()
record=dict(status='preparing',tools=tools,inputs=dict(owner['inputs']),commands=[],executed=False,
            historical_sources=options['historical_sources'], route_sha256=options['route_sha256'])
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
selected={str(source):sha(source),**{p:sha(p) for p in options['objects']}}
selected.update({str(p):sha(p) for p in source.parent.iterdir()
                 if p.is_file() and p.suffix in ('.c','.h','.inc')})
patched=False
def command(argv,log,rejection=None):
 global patched
 args=list(map(str,argv))
 lifetime=root/'base/port/pool-bulk-lifetime.inc'
 if lifetime.exists() and not patched:
  text=lifetime.read_text()
  if text.count('expected > 4096')!=2:raise ValueError('seed retirement bounds changed')
  if options['objects']:
   lifetime.write_text(text.replace('expected > 4096','expected > 524288'))
  patched=True
 backend=root/'base/diagnostic/failure-runtime-checkout/build/runtime/backend.c'
 if options['admission'] and args[-4:]==['-c',str(backend),'-o',str(backend.with_suffix('.o'))]:
  pin,old,new=options['admission']
  if sha(backend)!=pin or backend.read_text().count(old)!=1:
   raise ValueError('installed filesystem runtime input changed')
  backend.write_text(backend.read_text().replace(old,new))
  selected[str(backend)]=sha(backend)
  record['runtime_admission']={'original':pin,'selected':sha(backend)}
 if options['draw_failure'] and args[-1:]==[str(root/'base/port/kernel.c-selected.o')]:
  kernel=root/'base/port/kernel.c'
  old,new=options['draw_failure']
  text=kernel.read_text()
  if args[-4:-1]!=['-c',str(kernel),'-o'] or text.count(old)!=1:
   raise ValueError('package entropy draw site changed')
  kernel.write_text(text.replace(old,new))
  selected[str(kernel)]=sha(kernel)
  record['package_draw_site']=29
 if args[-1:]==[str(work/'metadata-provider.o')]:
  original=str(launch.metadata.VOLUME/'zpl-metadata.c')
  if args.count(original)!=1:raise ValueError('seed provider recipe changed')
  args=[str(source) if arg==original else arg for arg in args]
  args[1:1]=['-I'+str(source.parent)]
 if args[-1:]==[str(work/'filesystem-import.o')]:
  original=str(launch.metadata.VOLUME/'filesystem-import.c')
  text=Path(original).read_text()
  old='        service_error = aether_fs_launch_serve(spa, out);'
  if text.count(old)!=1:raise ValueError('seed import handoff changed')
  text=text.replace(old,'        extern int aether_seed_desktop(spa_t *);\n'
                    '        service_error = aether_seed_desktop(spa);\n'
                    '        if (!service_error) service_error = aether_fs_launch_serve(spa, out);')
  selected_import=work/'seed-import.c';selected_import.write_text(text)
  args=[str(selected_import) if arg==original else arg for arg in args]
 if args[-2:]==['-o',str(destination/'filesystem.elf')]:
  args[-2:-2]=options['objects']
 left=deadline-time.monotonic()
 if left<=0:raise TimeoutError('seed engine aggregate295s bound')
 with Path(log).open('w') as stream:
  result=subprocess.run(args,cwd=root,stdout=stream,stderr=subprocess.STDOUT,
                        timeout=min(180,left),check=False)
 text=Path(log).read_text(errors='replace')
 record['commands'].append(dict(argv=args,returncode=result.returncode,
                                log_sha256=sha(log),tail=text[-1200:]))
 if (result.returncode==0 or rejection not in text) if rejection else result.returncode!=0:
  print(text[-3500:],file=sys.stderr)
  raise RuntimeError('seed engine command failed '+str(log))
 # Symlinked source and dependencies do not belong to the generated budget.
 size=sum(p.stat().st_size for p in root.rglob('*') if p.is_file() and not p.is_symlink())
 if size>600*1024**2:raise RuntimeError('seed engine generated600MiB bound')
 return text
try:
 preparation=launch.metadata.prepare_engine(root/'base',command,tools)
 launch.compose(root/'base',preparation,owner,work,destination,command,record)
 if options['admission'] and 'runtime_admission' not in record:
  raise ValueError('installed filesystem runtime admission absent')
 if options['draw_failure'] and record.get('package_draw_site')!=29:
  raise ValueError('package entropy diagnostic absent')
 if not patched:raise ValueError('seed retirement specialization absent')
 if any(sha(p)!=digest for p,digest in selected.items()):raise ValueError('seed inputs changed during link')
 elf=destination/'filesystem.elf'
 if elf.stat().st_size>8*1024**2:raise ValueError('seed engine exceeds8MiB')
 record.update(status='pass',elf_sha256=sha(elf),elf_bytes=elf.stat().st_size,
               selected_inputs=selected,scope=('seed' if options['objects'] else 'cold')+' host link; native verification required')
 output.write_bytes(elf.read_bytes())
 print(json.dumps({k:record[k] for k in ('status','elf_sha256','elf_bytes','structural_loader')}))
except BaseException as error:
 record.update(status='failed',error=str(error))
 raise
finally:
 output.with_suffix('.json').write_text(json.dumps(record,indent=2)+'\n')
'''
