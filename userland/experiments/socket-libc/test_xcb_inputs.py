# SPDX-License-Identifier: BSD-2-Clause
"""Each required archive and header is independently pinned."""
import hashlib
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import check


class Inputs(unittest.TestCase):
    def test_missing_or_changed(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            names = tuple(check.XCB_PINS)
            for name in names:
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"fixture")
            pins = dict.fromkeys(names, hashlib.sha256(b"fixture").hexdigest())
            with patch.object(check, "XCB_PINS", pins):
                for name in names:
                    path = root / name
                    path.unlink()
                    for bad in (None, b"changed"):
                        with self.subTest(name=name, contents=bad), tempfile.TemporaryDirectory() as work:
                            if bad is not None:
                                path.write_bytes(bad)
                            with self.assertRaisesRegex(ValueError, "missing or changed X11"):
                                check.xcb_inputs(root, Path(work))
                    path.write_bytes(b"fixture")


class Extensions(unittest.TestCase):
    def test_live_negotiation_replies(self):
        source = (Path(__file__).with_name('xcb-draw.c')).read_text()
        body = source[source.index('static int extensions('):source.index('\nint main(void)')]
        harness = r'''
#include <assert.h>
#include <stdlib.h>
#include <xcb/xcb.h>
#include <xcb/randr.h>
#include <xcb/xkb.h>
static unsigned variant, queries, replies, released;
static void checked_free(void *p) { if(p)++released;free(p); }
xcb_randr_query_version_cookie_t xcb_randr_query_version(xcb_connection_t *c,uint32_t major,uint32_t minor)
{ (void)c;assert(major==1 && minor==5 && !queries++);return (xcb_randr_query_version_cookie_t){11}; }
xcb_xkb_use_extension_cookie_t xcb_xkb_use_extension(xcb_connection_t *c,uint16_t major,uint16_t minor)
{ (void)c;assert(major==1 && !minor && queries++==1);return (xcb_xkb_use_extension_cookie_t){12}; }
xcb_randr_query_version_reply_t *xcb_randr_query_version_reply(xcb_connection_t *c,xcb_randr_query_version_cookie_t cookie,xcb_generic_error_t **error)
{
    (void)c;assert(cookie.sequence==11 && !replies++ && !*error);
    if(variant==2)return NULL;
    if(variant==3)*error=calloc(1,sizeof **error);
    xcb_randr_query_version_reply_t *r=calloc(1,sizeof *r);
    r->response_type=variant==4?0:1;
    r->length=variant==5?1:0;
    r->major_version=variant==12?2:1;
    r->minor_version=variant==1?4:5;
    return r;
}
xcb_xkb_use_extension_reply_t *xcb_xkb_use_extension_reply(xcb_connection_t *c,xcb_xkb_use_extension_cookie_t cookie,xcb_generic_error_t **error)
{
    (void)c;assert(cookie.sequence==12 && replies++==1 && !*error);
    if(variant==8)return NULL;
    if(variant==9)*error=calloc(1,sizeof **error);
    xcb_xkb_use_extension_reply_t *r=calloc(1,sizeof *r);
    r->response_type=variant==10?0:1;
    r->length=variant==11?1:0;
    r->supported=variant==6?0:1;
    r->serverMajor=variant==7?2:1;
    return r;
}
#define free checked_free
''' + body + r'''
int main(void)
{
    for(variant=0;variant<13;++variant) {
        queries=replies=released=0;
        assert(extensions(NULL)==(variant==0 || variant==12));
        assert(queries==2 && replies==2);
        assert(released==(variant==2 || variant==8 ? 1u : variant==3 || variant==9 ? 3u : 2u));
    }
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='xcb-extensions-') as directory:
            work = Path(directory)
            (work / 'test.c').write_text(harness)
            subprocess.run(['clang', '-std=c11', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all',
                            '-I', '/opt/homebrew/include', str(work / 'test.c'),
                            '-o', str(work / 'test')], check=True)
            subprocess.run([str(work / 'test')], check=True,
                           env={**os.environ, 'ASAN_OPTIONS': 'detect_leaks=0'})

    def test_extension_pins(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('draw', Path(__file__).with_name('draw-build.py'))
        draw = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(draw)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in draw.EXTENSION_PINS:
                p = root / name
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b'fixture')
            pins = dict.fromkeys(draw.EXTENSION_PINS, hashlib.sha256(b'fixture').hexdigest())
            with patch.object(draw, 'EXTENSION_PINS', pins):
                for name in pins:
                    p = root / name
                    p.unlink()
                    for bad in (None, b'changed'):
                        if bad is not None:
                            p.write_bytes(bad)
                        with self.subTest(name=name, contents=bad), tempfile.TemporaryDirectory() as work:
                            with self.assertRaisesRegex(ValueError, 'missing or changed X11 extension'):
                                draw.extension_inputs(root, Path(work))
                    p.write_bytes(b'fixture')
