# Precompiled US keyboard map

[#247](https://github.com/gonz0w/Aether/issues/247) owns this development recipe.
Cam selected precompiled keymaps for the first Xvfb configuration. The
[server adaptation](precompiled-keymap.c) accepts evdev, pc105 and us with
empty options and variant. It reads
/usr/share/X11/xkb/aether-us.xkm. The generator assembles that fixed map
from evdev keycodes, qwerty aliases, complete types and compatibility,
pc/us/evdev symbols and pc105 geometry. It does not select a runtime
compiler or authorize arbitrary keymaps.

The host compiler uses the pinned xkbcomp 1.4.7 release, its shipped
parser and libxkbfile 1.2.0 sources. Keyboard data uses the pinned
xkeyboard-config 2.44 release. The xkbcomp pin is published in its
[release announcement](https://www.mail-archive.com/search?f=1&l=xorg%40lists.x.org&o=newest&q=date%3A20240204).
The keyboard-data pin is in the
[OpenEmbedded update](https://patchwork.yoctoproject.org/project/oe-core/patch/1739864375-21394-30-git-send-email-wangmy%40fujitsu.com/).
The existing server source review supplies the libxkbfile pin.

Acquire the two additional dependencies once from the system root.

```sh
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/xkbcomp-1.4.7.tar.xz https://www.x.org/releases/individual/app/xkbcomp-1.4.7.tar.xz
curl --proto '=https' --proto-redir '=https' -fsSL --max-time 50 -o .deps/x11/xkeyboard-config-2.44.tar.xz https://www.x.org/releases/individual/data/xkeyboard-config/xkeyboard-config-2.44.tar.xz
timeout 180 python3 -B -O -m unittest discover -s userland/experiments/x11 -p test_keymap.py -v
timeout 180 python3 -B -O userland/experiments/x11/keymap.py --inputs .deps/x11
```

The existing arm64 macOS host supplies Apple Clang 21, libX11 1.8.13
and xorgproto headers. The recipe accepts explicit --xlib and --proto
prefixes. No global installation or source modification occurs. It
extracts verified archives into one temporary directory, compiles and
runs only the host generator and verifier, then removes those tools and
sources. Each subprocess has a 180-second bound. The focused aggregate
has the existing 300-second bound. No host display connection is opened.

XKM uses native byte order. This host and Aether amd64 are little-endian.
Clang's -ftrivial-auto-var-init=zero initializes upstream wire-structure
padding. Without it, equivalent generated maps had different unused bytes.
The deterministic map measures 12,224 bytes with SHA-256
65353dcf03f394ad501c45dfada4ecd4d8c343816a6039a283c5fabf20ecc768.
The recipe enforces that output pin and compares two generated images.
An unexpected result fails closed.

Structural checks require all seven sections, exact table and duplicate
headers, contiguous file ranges and the present mask. Eight corruption
cases cover truncation, magic, masks, invalid sections, duplicate headers
and trailing bytes. Six missing or changed source cases fail before
extraction. The real libxkbfile reader checks a, A, q, Return and space
in both the original map and a decoded/recompiled map. That recompiled
map is semantically checked independently because text serialization
does not preserve every binary detail.

The stage under userland/build/keymap contains the generated map,
its source description and all upstream COPYING notices. Source archives
remain current dependencies. Record compact keymap-*.json receipts and
remove generated stage and owned caches after review. Receipt data includes
commands and statuses, source hashes, host compiler identity, header hashes,
the Xlib library hash, checked sections, semantic cases and output identity.
Earlier failures remain recorded, including a reversed-magic validator,
an unsuitable binary-roundtrip oracle and a standalone verifier missing
the atom initialization used by upstream xkbcomp.

Host decoding does not qualify the Xorg server's own reader or Aether
file I/O. Packaging the exact map, granting read access, server initialization,
keyboard events and visible input still need native checks. Upstream
notices govern the generated data. Original recipes and verifier use
BSD-2-Clause.
