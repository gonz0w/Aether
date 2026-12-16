# Inspect package flags and patch overlays

SPDX-License-Identifier: BSD-2-Clause.

Use the host inspector to compare a proposed package with a local
selection before considering any build. Run from pkg-mgr with Python
3.10 or later. The example tests create their own synthetic files.

```sh
python3 -B tests/origins-choice-cases.py
python3 -B tests/origins_choices.py --help
```

## Inspect a selection

Supply an absolute package tree, an absolute preview file and three
independent SHA-256 pins. Obtain them from a separately reviewed choice
and transport receipt. Never derive your expected values from the proposed
input at inspection time.

```sh
python3 -B tests/origins_choices.py base/make "$packages" "$preview" \
    "$preview_sha256" "$base_sha256" "$selection_sha256"
```

For a user overlay, append the absolute series manifest path as the
last argument. Its hash already belongs to the local selection. Changing
the patch order requires a fresh selection. No overlay is discovered by
searching directories, repository priority or environment variables.

| Draft | Supported choices |
| --- | --- |
| base/dash 0.5.13.5 | Optional manuals |
| base/make 4.4.1 | Optional manuals and an explicit grep-status correction |
| base/toybox-dev 0.8.14 | Explicit line-read correction |
| base/toybox and base/wc 0.8.14 | Fixed settings |

The default profile keeps manuals. Lean omits them. An explicit docs
choice overrides either and must agree with ORIGINS_DOCS. Corrections
default off and need an explicit yes to select one package-local patch.
A named correction and an overlay cannot be combined. An empty patch
list means vanilla for this inspection. This does not change the
development image's required corrections or grant build eligibility.

## Input checks

The host fixture reads one `origins-choices-v1` JSON preview with status
`preview-only`. It uses the [source inspector](ORIGINS-SOURCE-INSPECTION.md)
for file types, ASCII, depth, duplicate keys and canonical hash encoding.
Unlike a complete source record, preview and overlay JSON may contain
whitespace. Pin the exact original bytes including that whitespace.
Use stable caller-controlled absolute paths up to 4,096 filesystem bytes
and 64 components including the root. Reject symbolic links, parent
traversal, nonregular files and multiple hard links. There is no protection
against concurrent changes to caller-owned directories.

- The base digest covers package, version, fixed settings and input
  digests. Verify source.kv, package.mk.in, phases.sh.in and the applicable
  miniconfig and notice bytes under PACKAGE/VERSION. The standalone wc
  notice comes from the corresponding Toybox directory. Source fields
  must match the deferred release record exactly.
- The selection digest covers those base fields plus the effective
  options, environment, ordered patches and optional overlay identity.
  Both digests use compact ASCII JSON with sorted keys and one final LF.
  Check each flag's default, decision origin and effective value.
- For an overlay, require a matching `origins-overlay-v1` series with
  the same owner, name, package, version, base digest and ordered list.
  Require distinct patch basenames ending in .patch, distinct SHA-256
  values and license labels. Read each patch alongside the manifest.
  Named corrections instead use the exact files/ path under the draft.
  Names and licenses are descriptive. Review the independent pins and
  patch contents before any later use.

The shared reader bounds each file at 1 MiB. The preview accepts up to
eight JSON container levels, 64 fixed settings and 16 patches. Package
inputs must fit 64 KiB each. Source records and overlay manifests must
fit 8 KiB each. The inspector hashes the recipe as data. It never runs
Make, patch, a shell or a network client.

## Output and limits

On success, stdout contains one canonical `pkg-origins-choices-v1`
JSON object. It reports the package, version, profile, fixed settings,
sorted option pairs, stage environment, modification label, ordered
patch references, optional overlay identity, preview, base and selection
digests and declared upstream archive digest. It always reports
`inspection-only`, unresolved closure and eligibility `not-evaluated`.
No archive, SDK, signer, license, effective build configuration or
replacement authority is verified. Never evaluate the report as code
or use it to authorize installation. The [closure check](ORIGINS-CLOSURE.md)
and vanilla Make intake retain their existing contracts.

Exit 0 means inspection, help or version succeeded. Exit 64 means
incorrect usage, 2 indicates a rejected input or selection, and 1
indicates I/O failure. Inspect stderr, verify the local inputs against
the reviewed choices and discard any partial output on failure.
Signals follow host Python behavior. No package state is written.
