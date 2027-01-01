# X.Org source overlays for Aether

[Local X11 #247](https://github.com/gonz0w/Aether/issues/247) and
[visible display #249](https://github.com/gonz0w/Aether/issues/249) use
one Xvfb build recipe. Keep upstream archives immutable. The recipe
verifies them, extracts into fresh temporary storage and applies only
pinned unified diffs. Patched builds require git apply on PATH.
The build receipt lists the patches in order
with their SHA-256 hashes. A failed patch stops the build.

## What to select

| Build | X.Org server 21.1.26 | Xtrans 1.6.0 |
| --- | --- | --- |
| Vanilla link check | None | None |
| Diskless runtime | runtime, diskless, listeners | None |
| Diskless devices | runtime, diskless, devices | None |
| Diskless modules, with or without display | Also add core-keys | None |
| Installed, no display | runtime, installed | xtrans |
| Installed with display | runtime, installed, devices, core-keys | xtrans |

The plain diskless [drawing checkpoint](https://github.com/gonz0w/Aether/issues/246)
uses just the two listener guards from devices.patch. They skip disconnect
scratch allocation when no device has the corresponding touch or gesture
class. Keep listeners.patch identical to those hunks and omit the VFB input
hook. Device builds already include both guards.

Use the [build commands](../README.md#full-xvfb-static-link-experiment).
The installed display build uses both complete manifests below. Existing
runtime and display arguments select the rows automatically. Vanilla means
no edits to these two upstream source packages. The link check still uses
Aether's configuration, keymap and I/O glue. It cannot replace the installed
desktop server.

The optional patch switch in Origins is `--overlay`. Run from an Origins
checkout with the X11 catalog entries. Set P to this directory's physical
absolute path. Omit the overlay arguments for vanilla.

```sh
python3 -B tools/package_choices.py desktop/xorg-server
python3 -B tools/package_choices.py desktop/xorg-server --overlay "$P/xorg-server.json" fb701a43b3042e5687d7e52e7e331e499db018d685ddd8b4b25326b20c03165b
python3 -B tools/package_choices.py desktop/xtrans --overlay "$P/xtrans.json" 0bb2b53fca7d0098ad1726fc604f1487a867c54e21fb8593c9194886e4af1e03
```

Save each preview separately. [pkg-mgr inspection](../../../../pkg-mgr/docs/ORIGINS-CHOICES.md)
checks the preview, base and selection pins and the matching manifest.
The inspector cannot install, activate or authorize a driver. The build
consumes the reviewed manifests directly and never executes preview data.

Do not select `+nvdriver` on these packages. Both the boot framebuffer
and a future native scanout service can accept software pixels. The existing
Xvfb path needs no NVIDIA-specific source edit. A hardware provider choice
belongs with the display service once [#50](https://github.com/gonz0w/Aether/issues/50)
has a functioning provider. Keep the software recovery path available.

## Review on each upgrade

1. Start with the upstream release and its existing fixes. Check X.Org
   change history and downstream patches first. Drop any superseded hunk
   after testing its behavior. Keep upstream notices and record the source
   and license of any imported patch. The current changes are Aether-local
   edits extracted from server.py at 58c1b173019b090b8a644c9335e24cfbea1a3f96.
   BSD-2-Clause covers Aether additions. Context retains upstream terms.
2. Review each file against the new release. The runtime patch relies on
   exclusive X0 ownership. Keep the queue, motion history, four barriers and
   two twelve-slot pointer fills within the 24-event bound. The installed
   hooks preserve AbortServer cleanup and count confirmed writes. Diskless
   diagnostics remain separate. Only the installed transport delegates
   directory ownership to the session Owner. The devices patch skips scratch
   allocation only for absent listener types. The core-keys patch isolates
   the recipient's sequence stamp from the shared XKB repeat flag.
3. Update the Origins source records, choices, catalog pin and pkg-mgr
   versions together. Review archive and base pins, patch order and hashes,
   manifest pins in server.py, the diskless pin and these commands. Keep
   Xtrans independent. Never regenerate pins from unreviewed inputs at build time.
4. Run the two X11 test files with pinned inputs, compare vanilla and
   installed builds, and inspect both package selections. Confirm negative
   cases for changed input and unsupported choices. Recheck the bounded
   display, focus, key delivery and teardown in a separately approved guest
   trial before claiming new native coverage.
