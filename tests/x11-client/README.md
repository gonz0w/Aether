# X11 client preparation

[Issue #247](https://github.com/gonz0w/Aether/issues/247) owns this host probe.
It uses installed libxcb, xcb-randr and xcb-xkb 1.17.0 headers and libraries.
No server or desktop session is opened. The executable accepts only
`--self-test`, exits zero on success and writes failures to stderr.

From the repository root, compile and run the offline checks with these commands.

```sh
mkdir -p zig-out/xclient
pkg-config --modversion xcb xcb-randr xcb-xkb
clang -std=c11 -Wall -Wextra -Werror -pedantic \
  -isystem "$(pkg-config --variable=includedir xcb)" \
  tests/x11-client/probe.c -o zig-out/xclient/probe \
  $(pkg-config --libs xcb xcb-randr xcb-xkb)
timeout 180 zig-out/xclient/probe --self-test
rm zig-out/xclient/probe
rmdir zig-out/xclient
```

The self-test covers one-pixel depth-24/32-bpp ZPixmap decoding, both server
byte orders, masks, padding and length rejection, RandR 1.5 and XKB version
acceptance, and matching-window MapNotify and final Expose classification.
The linked preparation functions exercise the compile-time XCB interface for
an explicitly supplied connected FD and authentication, a 64×64 window,
checked create/map/draw requests, extension requests and two one-pixel samples.

These functions remain unexecuted. A future authorized driver must check
setup and connection errors, all request cookies and reply metadata, provide
bounded event/reply waits, repaint after exposure, verify RandR monitor and XKB
key translation results, and free the GC/window/replies and disconnect on every
exit. The session owner must admit the FD and supply its private authorization.
The native build must use Aether libraries and pass its loader and memory checks.
Host linkage and synthetic events/pixels provide no native protocol, event,
authentication, cleanup or display qualification.
