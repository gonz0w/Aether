# SPDX-License-Identifier: BSD-2-Clause
"""Exercise server input refusal and the actual keymap selection function."""
import importlib.util
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('server', HERE / 'server.py')
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class Server(unittest.TestCase):
    def test_core_key_delivery(self):
        # Exercise the pinned repeat check, sequence stamp and delivery code.
        # Only the per-client output sink and unrelated DIX state are stubbed.
        name = 'xorg-server-21.1.26'
        path = HERE.parents[2] / '.deps/x11' / (name + '.tar.xz')
        if not path.exists():
            self.skipTest('requires pinned X.Org archive')
        server.recipe.verify(path, server.PINS[name])
        with tarfile.open(path, 'r:xz') as archive:
            events = archive.extractfile(name + '/dix/events.c').read().decode()
            convert = archive.extractfile(name + '/dix/eventconvert.c').read().decode()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            server.sources(path.parent, root)
            source = root / name / 'dix/events.c'
            self.assertEqual(server.apply_patches(root, False, False, False, False), {})
            self.assertEqual(source.read_text(), events)
            applied = server.apply_patches(root, True, True, True, True)
            self.assertEqual([row[0] for row in applied[name]],
                             ['runtime.patch', 'installed.patch', 'devices.patch', 'core-keys.patch'])
            self.assertEqual(applied['xtrans-1.6.0'][0][0], 'xtrans.patch')
            fixed = source.read_text()
            self.assertNotIn('trans_mkdir(UNIX_DIR, mode)', (root / 'xtrans-1.6.0/Xtranssock.c').read_text())
        with self.assertRaisesRegex(ValueError, 'changed patch input'):
            server.patch_inputs('core-keys.patch', '0' * 64)
        start = convert.index('static void\nEventSetKeyRepeatFlag(')
        repeat = convert[start:convert.index('\n}', convert.index('BOOL\nEventIsKeyRepeat(', start)) + 2]
        write = events.index('\nWriteEventsToClient(ClientPtr')
        stamp = events[events.index('    for (i = 0; i < count; i++)', write):
                       events.index('    /* Let XKB rewrite', write)]
        prefix = '''
#include <assert.h>
enum {KeyPress=2, KeyRelease=3, KeymapNotify=11};
typedef int BOOL;
typedef struct { struct { struct { unsigned type, sequenceNumber; } u; } u; } xEvent;
typedef struct { unsigned sequence, detectable, output; } Client;
#define _XkbWantsDetectableAutoRepeat(c) ((c)->detectable)
''' + repeat + '''
static void WriteEventsToClient(Client *pClient, int count, xEvent *events) {
    int i;
''' + stamp + '''
    assert(count == 1 && events->u.u.sequenceNumber == pClient->sequence);
    pClient->output = 10 * pClient->output + events->u.u.type;
}
'''
        def delivery(text, fn):
            key = text.index('else if (type == KeyPress) {', text.index('\nTryClientEvents('))
            end = text.index('    else if (type == DeviceKeyPress)', key)
            output = text.index('\n    }', text.index('SetCriticalOutputPending();', end)) + 6
            return ('static void ' + fn + '(Client *client, xEvent *pEvents) {\n'
                    '    int count = 1, type = pEvents->u.u.type;\n' +
                    text[key + len('else '):end] + text[output:text.index('#ifdef DEBUG_EVENTS', output)] + '}\n')
        checks = '''
int main(void) {
    for (unsigned fixed = 0; fixed <= 1; ++fixed) {
        void (*send)(Client *, xEvent *) = fixed ? corrected : original;
        for (unsigned repeat = 0; repeat <= 1; ++repeat) {
            Client owner = {17,0,0}, observer = {43,0,0}, detectable = {77,1,0};
            xEvent event = {0};
            event.u.u.type = KeyPress;
            EventSetKeyRepeatFlag(&event, repeat);
            send(&owner, &event);
            send(&observer, &event);
            send(&detectable, &event);
            if (fixed) assert(event.u.u.sequenceNumber == repeat);
            event.u.u.type = KeyRelease;
            EventSetKeyRepeatFlag(&event, 0);
            send(&owner, &event);
            send(&observer, &event);
            send(&detectable, &event);
            assert(owner.output == (repeat ? 323u : 23u));
            assert(observer.output == (repeat || !fixed ? 323u : 23u));
            assert(detectable.output == 23u);
            if (fixed) assert(event.u.u.sequenceNumber == 0);
        }
    }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'keys.c').write_text(prefix + delivery(events, 'original') +
                                         delivery(fixed, 'corrected') + checks)
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            root / 'keys.c', '-o', root / 'keys'], check=True, timeout=30)
            subprocess.run([root / 'keys'], check=True, timeout=5)

    def test_listener_patch_matches_device_guards(self):
        guards, hook, _ = (HERE / 'patches/devices.patch').read_bytes().partition(
            b'--- a/hw/vfb/InitInput.c\n')
        self.assertTrue(hook)
        self.assertEqual(server.patch_inputs('listeners.patch', server.LISTENERS), guards)

    def test_diskless_listener_cleanup(self):
        name = 'xorg-server-21.1.26'
        inputs = HERE.parents[2] / '.deps/x11'
        if not (inputs / (name + '.tar.xz')).exists():
            self.skipTest('requires pinned X.Org archives')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            server.sources(inputs, root)
            source = root / name
            init = source / 'hw/vfb/InitInput.c'
            original = init.read_bytes()
            applied = server.apply_patches(root, True, False, False, False)
            self.assertEqual([p[0] for p in applied[name]],
                             ['runtime.patch', 'diskless.patch', 'listeners.patch'])
            self.assertEqual(init.read_bytes(), original)
            for kind, file in [('touch', 'touch.c'), ('gesture', 'gestures.c')]:
                body = (source / 'dix' / file).read_text().split(
                    kind.capitalize() + 'ListenerGone(XID resource)', 1)[1].split('InitEventList', 1)[0]
                self.assertIn('if (candidate->' + kind + ')', body)
                self.assertIn('if (!candidate)\n        return;', body)

    def test_diskless_series(self):
        inputs = HERE.parents[2] / '.deps/x11'
        if not (inputs / 'xorg-server-21.1.26.tar.xz').exists():
            self.skipTest('requires pinned X.Org archives')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            server.sources(inputs, root)
            with self.assertRaisesRegex(ValueError, 'require runtime'):
                server.apply_patches(root, False, False, True, False)
            applied = server.apply_patches(root, True, False, True, False)
            self.assertEqual(list(applied), ['xorg-server-21.1.26'])
            self.assertEqual([p[0] for p in applied['xorg-server-21.1.26']],
                             ['runtime.patch', 'diskless.patch', 'devices.patch'])
            self.assertIn('hash&32767', (root / 'xorg-server-21.1.26/os/log.c').read_text())

    def test_source_pins(self):
        original = server.PINS
        try:
            for name, pin in original.items():
                server.PINS = {name: pin}
                with tempfile.TemporaryDirectory() as directory:
                    root = Path(directory)
                    for data in (None, b'bad archive'):
                        if data:
                            (root / (name + '.tar.xz')).write_bytes(data)
                        with self.assertRaisesRegex(ValueError, 'missing or mismatched'):
                            server.sources(root, root / 'sources')
                        self.assertFalse((root / 'sources').exists())
        finally:
            server.PINS = original

    def test_keymap_selection(self):
        # Keep the real function bodies. Only external types and I/O/parser
        # boundaries are substituted. Production compiles against X.Org types.
        source = '\n'.join(line for line in (HERE / 'precompiled-keymap.c').read_text().splitlines() if not line.startswith('#include') and not line.startswith('#define'))
        declarations = '''
#include <stdio.h>
#include <string.h>
#include <assert.h>
typedef void *DeviceIntPtr;
typedef int *XkbDescPtr;
typedef void *XkbComponentNamesPtr;
typedef struct { const char *rules,*model,*layout,*variant,*options; } XkbRMLVOSet;
#define TRUE 1
#define XkmSymbolsMask 1
#define XkmCompatMapMask 2
#define XkmTypesMask 4
#define XkmKeyNamesMask 8
#define XkmVirtualModsMask 16
#define XkmAllIndicesMask 31
static int opened,closed,freed,mode,value;
static FILE *open_map(const char *path,const char *flags) {
 assert(!strcmp(path,"/usr/share/X11/xkb/aether-us.xkm") && !strcmp(flags,"rb"));
 opened++; return mode==1?NULL:(FILE *)&value;
}
static int close_map(FILE *f) { assert(f==(FILE *)&value);closed++;return 0; }
static unsigned XkmReadFile(FILE *f,unsigned need,unsigned want,XkbDescPtr *map) {
 assert(f==(FILE *)&value && need==31 && want==31);*map=mode==2?NULL:&value;return mode==3?1:0;
}
static void XkbFreeKeyboard(XkbDescPtr map,unsigned flags,int all) {
 assert(map==&value && flags==0 && all);freed++;
}
#define fopen open_map
#define fclose close_map
'''
        tests = '''
int main(void) {
 XkbRMLVOSet names={"evdev","pc105","us","",""};
 for(int which=0;which<5;which++) {
  XkbRMLVOSet bad=names;
  const char **fields[]={&bad.rules,&bad.model,&bad.layout,&bad.variant,&bad.options};
  *fields[which]="foreign";
  assert(!XkbCompileKeymap(&value,&bad));
 }
 assert(!opened && !XkbCompileKeymap(NULL,&names) && !XkbCompileKeymap(&value,NULL));
 for(mode=0;mode<4;mode++) {
  XkbDescPtr map=XkbCompileKeymap(&value,&names);
  assert((mode==0)==(map==&value));
 }
 assert(opened==4 && closed==3 && freed==1);
 assert(!XkbCompileKeymapFromString(&value,"foreign",7));
 XkbDescPtr out=&value;char name[4]="bad";
 assert(!XkbDDXLoadKeymapByNames(&value,NULL,0,0,&out,name,4));
 assert(!out && !*name && opened==4);
}
'''
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'test.c').write_text(declarations + source + tests)
            subprocess.run([shutil.which('clang'), '-std=c11', '-Wall', '-Wextra', '-Werror', root / 'test.c', '-o', root / 'test'], check=True, timeout=180)
            subprocess.run([root / 'test'], check=True, timeout=180)
