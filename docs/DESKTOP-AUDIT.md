# Personal Slate host audit

This check compares the two [#603 selections](https://github.com/gonz0w/Aether/pull/603)
and writes a companion directory for distribution review. It never starts a
guest. It keeps the reviewed packages and their disk receipts unchanged.

## Reproduce from offline inputs

Use Python 3.14, the project Zig and Rust 1.98.0 with x86_64-unknown-none,
the matching Rust documentation and the frozen Cargo cache. Set
`CARGO_HOME` to that cache and `CRATES` to the directory under
`$CARGO_HOME/registry/cache` containing the eight locked .crate files.
Use a fresh directory under userland/build. Start with the
[fixed personal bundle](NATIVE-DESKTOP.md#one-personal-startup-plan-for-offline-and-opt-in-networking).
BASE must contain manifest.json (Origins 04eb0766), payloads.json
(the [defaults receipt](../pkg-mgr/fixtures/desktop-development/installed-visible-personal-r1-defaults.json))
and visible-bundle from the [collector](../pkg-mgr/fixtures/desktop-development/bundle.py).
Keep the original Origins bytes. The stager adds the plan itself.
These external inputs are required. Nothing here downloads them.

Run from the repository root.

```sh
set -eu
work="$PWD/userland/build/slate-audit"
mkdir "$work"
python3 -B scripts/build_desktop_network.py --work "$work/workers"
python3 -B scripts/stage_desktop_network.py "$BASE" "$work/workers/roles" \
  "$work/network" --network-slate --offline-root "$work/offline" --sha256 \
  7841d1a75076e6ab5699da014e425cb4cfc31f304c0627d07ed497d3d7f0840c \
  96e9d1c3bbc239f3a0a39f9b9f033f5e145552d3c9f3db84a0d6dfcbdb3ef45e \
  0e2842aa9f4b62cc64425d3fd6ca940f507532d69a8d8d6cb7ba8ae13241152b
python3 -B scripts/audit_desktop.py --offline "$work/offline" \
  --network "$work/network" --cargo-target "$work/workers/cargo" \
  --crates "$CRATES" --rust-docs "$(rustc +1.98.0 --print sysroot)/share/doc/rust" \
  --output "$work/companion"
python3 -B -m unittest discover -s tests -p test_desktop_audit.py
```

Use the companion only after successful exit. Compare audit.json and its
companion SHA-256 entries across fresh output directories. The report uses
the network inventory as the union. Exclude the three network/ inputs for
offline. Each row includes package owner, version, dependencies, input,
mode, size and digest. Snapshot identities also cover private package state.
The checker verifies executable headers, static loading, actual staged
modes, embedded US keymap and original 95-glyph terminal font. It checks
the local source pins separately from installed binary identity. Source
hashes alone cannot prove a reproducible link.

## Source and notice boundaries

The [ledger](../pkg-mgr/fixtures/desktop-development/personal-slate-audit.json)
records the selected build inputs and compact boot observations. Preserve
both versioned archive families even where their license bytes coincide.
The installed paths contain 123 notices with 74 distinct hashes. The
report maps source archives to notice inputs and executables to conservative
sets of installed notice paths. Some notices are owned by a different package.

| Consumer | Inputs, terms and exclusions |
| --- | --- |
| Xvfb | Origins pins 15 archives including libX11 1.8.12 and zlib 1.4. libXfont2 supplies built-ins. [keymap.py](../userland/experiments/x11/keymap.py) pins xkbcomp, libxkbfile and xkeyboard-config. The host compiler produces the embedded XKM. |
| FVWM and FvwmMFL | [Desktop f1e6b5b](https://github.com/gonz0w/aether-desktop/tree/f1e6b5b1bd719be3b79728f9e711139c8c7cc616) with embedded defaults and the personal plan. The client and C overlay inputs include libX11 1.8.14, zlib 1.3.2, Xt, ICE, Xft, XRandR, libevent, fontconfig, PNG and FreeType. Preserve Desktop COPYING, third-party notices, queue.h, cJSON, musl and LLVM compiler-rt terms. Use the GPLv2 option offered by FreeType 2.14.3 for the GPL manager. Retain both license files and font credits. |
| FvwmCommand | The sole selected Go client uses the bounded Aether adapter and read-only patch. The ledger pins the Desktop module tree, adapter sources and Go 1.27.2 host compiler archive. Keep COPYING.desktop and LICENSE.go. The full Go toolchain, stock FvwmDesktop/worker, optional menu programs, test Lua and optional art are outside this plan. Reassess vendor texts if that selection changes. |
| Terminal and display | Aether BSD-2-Clause, XCB terminal with [original glyphs](../userland/experiments/x11/terminal-font.h), Rust display with interactive recovery. The Zsh PTYs, display grants and private transport are system services. Installation does not grant authority. |
| netdrv, netstack, netcheck | The [network lock](../userland/experiments/network/Cargo.lock) fixes eight archives. The companion carries MIT for six and 0BSD for managed and smoltcp. It also includes Rust library copyright data, MIT, Apache and LLVM exception texts. Retain the installed Aether and compiler notices. |

The worker check emits optimized LLVM IR and a linked ELF together using
the builder's flags plus debug locations. Each stripped ELF must match the
installed hash. Rust core locations appear in all three. Only netstack
also shows byteorder, heapless, managed and smoltcp. Optimization can
eliminate locations. Keep bitflags, cfg-if, hash32 and stable_deref_trait
covered too. Neither archive membership nor a missing location establishes
the exact surviving code of every static library.

## Cold evidence and limits

The default check compares the pinned compact record, package digests,
snapshot and stopped-disk chains. On the evidence host add `--history zig-out`
to recheck the original seed summaries, kit identities, generation numbers,
attempts, serial hashes and final exports under 246awake, 29offline,
defaults246 and plan246 respectively. This replay checks the retained
records. It does not reconstruct media or claim a new boot.

| Selection | What the retained run covers |
| --- | --- |
| [#597](https://github.com/gonz0w/Aether/pull/597) network 595d2fd5 | Two cold sessions on one disk with persistence. Earlier manager pair. |
| [#600](https://github.com/gonz0w/Aether/pull/600) offline de4926e0 | Two cold sessions. Local package removed and absent after reboot. Earlier manager pair. |
| [#602](https://github.com/gonz0w/Aether/pull/602) offline a9e282a4 | One cold session with fixed defaults. All 131 file inputs match the planned offline profile. |
| #603 offline 8a5bf3e3 | 159 snapshot entries. The plan changes package metadata. Exact snapshot 539f8ade has host evidence only. |
| #603 network 6a6768bc | 166 entries. Snapshot 4d42cab7 matches the installation and one cold session. No second cold session on this exact receipt. |

Preserve the separate F9 diagnostic. Before release, qualify the exact
frozen selections across the remaining reboot boundaries. Under
[#29](https://github.com/gonz0w/Aether/issues/29), review the complete
ISO including boot assets, Zsh, OpenZFS and the compiler. Arrange and
verify corresponding source delivery including modifications, dates,
generated inputs, build scripts and installation instructions. Confirm
the companion accompanies the selected artifact and review compiler
contributions and attribution. This host check cannot grant distribution
approval or establish source delivery.
