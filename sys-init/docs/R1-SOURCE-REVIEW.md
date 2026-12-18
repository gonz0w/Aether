# Check the R1 sources

**Release use is blocked.** The [maintainer decision](../../PROJECT.md#r1-source-eligibility)
keeps the four existing pins for local development. This review concerns
the base serial shell, its C runtime, terminal data and Toybox utilities
at public revision `e6d85ce61780a256e3cdbde80d16a2b155b93a39`.
It also covers the source identity of the standalone Toybox cat candidate.
It confers no new command support, signing authority or permission to
redistribute an image. Storage, firmware, Make and compiler dependencies
need their own review for an assembled candidate.

[#382](https://github.com/gonz0w/Aether/issues/382) updates only the
local `build-development.py` selector in this manifest. Separate review
confirmed that the combined option preserves the compiler's upstream
inputs, patches, C and shell flags. The source decision still applies.

## Combined candidate inputs

For the reviewed storage, boot, compiler, Make and toolchain inputs
and the two-operator procedure, see the [internal candidate](R1-CANDIDATE.md).

[Cam's separate decision](../../PROJECT.md#combined-candidate-inputs) applies
only to the [combined compiler and terminal](DEVELOPMENT-IMAGE.md#compiler-and-foreground-tools-on-one-image).
It replaces the two development-only source decisions for this build.
The old source set stays blocked. Neither selection approves a release.

Use the ordinary Zsh and ncurses archives and four signature files below.
Keep the same `musl-1.2.6.tar.gz` in `$sources`. Its bytes match the original
archive in Debian's signed descriptor. The candidate does not use musl's
SHA-1 signature or the Toybox 0.8.14 archive. Collect these files under
`$candidate` before working offline.

| Debian source | Signed descriptor | Additional input |
| --- | --- | --- |
| [musl](https://deb.debian.org/debian/pool/main/m/musl/) | `musl_1.2.6-2.dsc` | `musl_1.2.6-2.debian.tar.xz` |
| [Toybox](https://deb.debian.org/debian/pool/main/t/toybox/) | `toybox_0.8.15+dfsg-5.dsc` | `toybox_0.8.15+dfsg.orig.tar.xz` |

The [review manifest](../scripts/r1-source-review.json) pins both certificate
exports, signing subkeys, primary fingerprints and descriptors. The review
used [Debian's keyring](https://deb.debian.org/debian/pool/main/d/debian-keyring/)
`debian-keyring_2026.06.27_all.deb` with SHA-256
`7f2f3eb718818e09a8beb5b05b4d9eef5d766d8d1c5c128da834bbe371024507`.
Check this hash before extracting anything. The Toybox certificate there
had expired. Its [refresh from Debian](https://keyring.debian.org/pks/lookup?op=get&search=0x2861257317C7AEE4F880497EC3860AC59F574E3A)
retains the same developer primary and signing key. Save that response as
`toybox-current.asc`. In a private scratch directory with absolute paths
for `$candidate` and `$gpg`, prepare the two exports.

```sh
mkdir -m 700 ring
ar -p debian-keyring_2026.06.27_all.deb data.tar.xz |
  tar -xOf - ./usr/share/keyrings/debian-maintainers.pgp > maintainers.gpg
"$gpg" --homedir "$PWD/ring" --no-options --no-autostart --no-default-keyring \
  --keyring "$PWD/maintainers.gpg" --export 2F5DAF3FC1F793D94F3D900CA721DA055374AA4F \
  > "$candidate/musl.gpg"
"$gpg" --homedir "$PWD/ring" --no-options --batch --no-autostart \
  --dearmor -o "$candidate/toybox-current.gpg" toybox-current.asc
```

A changed export needs fresh review. Offline verification cannot establish
current revocation status. Run the following from the repository root.

```sh
python3 -B sys-init/scripts/check-r1-sources.py --purpose candidate \
  --candidate-inputs "$candidate" --sources "$sources" \
  --signatures "$signatures" --gpg "$gpg" --gpgv "$gpgv"
```

Expect four matches and a release block. Each exact clearsigned descriptor
requires one RSA signature using SHA-512 from its selected subkey. Its
signed checksums bind archive names, lengths and SHA-256 values. The
[correction lock](../../userland/experiments/native-c/candidate-musl.lock.json)
covers the upstream iconv, qsort and regcomp fixes. Keep musl's full
`COPYRIGHT` including exceptions and the original patch attribution.
Exclude the static PIE patch and all Debian build scripts.

The [wc lock](../../userland/experiments/toybox-reference/candidate.lock.json)
selects only standalone wc. Independent comparison against
[upstream 0.8.15](https://landley.net/toybox/downloads/toybox-0.8.15.tar.gz)
(SHA-256 `44e2bab43dfe2c171743297631ce558c6d9ed38b87a66fd751cef617574b375e`)
matched all 600 retained entries by name, type, mode, content and link
target. The repack omits only `tests/files/java.class` and four fixtures
under `tests/files/elf` named `fdstatic`, `ndk-elf-note-full`,
`ndk-elf-note-shflags` and `ndk-elf-note-short`. The packaged wc
[license](../../pkg-mgr/recipes/wc/LICENSE) matches the original notice.
Other applets keep their development decision.

Use a fresh work directory and the [source build](R1-ZSH-SOURCE.md)
tool lock. Append `--candidate-musl "$candidate/musl_1.2.6-2.debian.tar.xz"`
to the native C SDK command. Append the flag `--candidate-musl` without a
value to both the service runtime and OpenZFS support commands. Stop there
and use the combined image command below with a fresh `$image` directory.

```sh
python3 -B sys-init/scripts/build-development.py "$image" \
  --with-cc --with-terminal --base "$work" --tools-lock "$work/tools.json" \
  --sources "$sources" --candidate-inputs "$candidate" \
  --signatures "$signatures" --gpg "$gpg" --gpgv "$gpgv"
```

The builder checks the source set and [SDK receipt](../../userland/experiments/native-c/candidate-sdk.json)
before and after assembly. Inspect `$image/candidate.json` alongside
`$image/iso/image.json` and the fit receipts. Record the source revision
and the receipt hashes independently. These are local build records.
The launch profile and all resource limits stay unchanged. Add
`--candidate-wc` to the combined Owner host tests. Use a fresh pool for
any separately approved guest checks. Keep release review, packaging of
notices and independent reproduction open under [#29](https://github.com/gonz0w/Aether/issues/29).

## Run the development check

Use a clean reviewed checkout. Keep the archives from the
[source build](R1-ZSH-SOURCE.md) and the [Toybox source](../../userland/experiments/toybox-reference/source.lock.json)
in `$sources`. Set `$signatures` to a private directory containing the six
files below. Set `$gpg` and `$gpgv` to the trusted host tool paths.
The check used GnuPG 2.5.21. Run from the repository root.

```sh
python3 -B sys-init/scripts/check-r1-sources.py --purpose development \
  --sources "$sources" --signatures "$signatures" --gpg "$gpg" --gpgv "$gpgv"
```

Expect exit 0 and a four-source match with a release warning. The verifier
checks SHA-256 before reading archive members or processing signatures.
It gives each detached signature a separate keyring in private temporary
storage. It checks the signing and primary fingerprints, digest algorithm
and binary signature class. It reads the named notice directly from each
archive. Temporary copies and keyrings are removed on exit. Keep the reviewed
inputs unchanged for any later build. A check only describes its own read.

Use `--purpose release` with the same paths to confirm refusal (exit 2).
Missing files or tools also return 2. A changed input, failed verifier or
wrong signer returns 1. Invalid arguments return 64. On failure, check the
input names, tool versions and [reviewed hashes](../scripts/r1-source-review.json).
Restore the reviewed inputs or request a new review. Never refresh pins
from whatever files happen to be present.

## Collect the signature files before going offline

The usual fetch step discards temporary keys and signatures. Keep the
following files separately for this check. The review manifest binds the
exact bytes. A changed key export requires review even with the same name.

| Source | Files and origin | Expected primary fingerprint |
| --- | --- | --- |
| musl 1.2.6 | [musl_1.2.6.orig.tar.gz.asc](https://deb.debian.org/debian/pool/main/m/musl/musl_1.2.6.orig.tar.gz.asc) and `musl-key.asc` as below | `836489290BB6B70F99FFDA0556BCDB593020450F` |
| Zsh 5.9.2 | [zsh-5.9.2.tar.xz.asc](https://www.zsh.org/pub/zsh-5.9.2.tar.xz.asc) and [zsh-keyring.asc](https://www.zsh.org/pub/zsh-keyring.asc) | `7CA7ECAAF06216B90F894146ACF8146CAE8CBBC4` |
| ncurses 6.6 | [ncurses-6.6.tar.gz.asc](https://invisible-mirror.net/archives/ncurses/ncurses-6.6.tar.gz.asc) and [dickey-rsa3072.asc](https://invisible-mirror.net/public/dickey%40invisible-island.net-rsa3072.asc) | `19882D92DDA4C400C22C0D56CC2AF4472167BE03` |
| Toybox 0.8.14 | No detached signature was listed in the [release directory](https://landley.net/toybox/downloads/). Only the reviewed SHA-256 is checked. | None |

For musl, download [Debian's packaging metadata](https://deb.debian.org/debian/pool/main/m/musl/musl_1.2.6-2.debian.tar.xz)
into a fresh directory. Check the digest before reading its key. From that
directory, with an absolute `$signatures` path, run the following commands.

```sh
file=musl_1.2.6-2.debian.tar.xz
pin=a01d837ef541178dbe58d30806d3995eaabdd9a02e5d06cf5873ab5b0c9c4159
printf '%s  %s\n' "$pin" "$file" | shasum -a 256 -c - &&
  tar -xOf "$file" debian/upstream/signing-key.asc > "$signatures/musl-key.asc"
```

[Arch's independent packaging record](https://www.mail-archive.com/arch-commits%40lists.archlinux.org/msg984449.html)
lists the same musl fingerprint. The signature uses SHA-1. It corroborates
the historical pin only. Do not relax host cryptographic policy if the
verifier refuses it. Zsh and ncurses signatures use SHA-256 and SHA-512
respectively. Their primary fingerprints come from the existing
[consumer manifest](../../userland/docs/zsh-consumer-v1.json). The
[Zsh announcement](https://www.zsh.org/mla/announce/msg00136.html)
also lists the exact archive and signature hashes. These checks establish
neither independent personal identity nor current revocation or freshness.

## Review local changes and preserve notices

The [input manifest](../scripts/r1-source-review.json) binds the source
records, selected build scripts, patches, utility configurations and package
notice files. This is a review of upstream inputs and adaptations. It does
not authenticate the entire toolchain or every linked object.

- **musl** — Keep the full `COPYRIGHT`, including the component exceptions
  and individual notices. The [native SDK](../../userland/experiments/native-c/build.py)
  changes x86-64 syscall transport, descriptor routing, allocator protection
  and clock and page-query failure handling. The [shell builder](../../userland/experiments/filesystem-service/r1-zsh-source.py)
  also adapts stdio, directory reads and fork in its private copies.
- **Zsh** — Keep `LICENCE` and file-specific notices. The selected static
  modules omit the distributed function corpus. Review any later function
  selection separately. Local changes cover execution scratch space,
  external dispatch, command lookup, waits and the compiler-only runner.
- **ncurses** — Keep `COPYING` and the notices in `misc/terminfo.src`.
  The directory reader patch routes database access through Aether.
  The [asset builder](../scripts/build-r1-zsh-assets.py) checks the database
  source and compiled VT100 entry. Only the selected terminal library and
  data are in scope.
- **Toybox** — Keep `LICENSE` and file-specific notices. The [package builder](../../pkg-mgr/development_bundle.py)
  checks the matching wc license and the additional GPL text carried by
  the grep/cut package. The [line read correction](../../userland/experiments/package-hash-fit/line-read.patch)
  propagates input errors for the grep/cut build. It does not apply to
  standalone wc or establish a native cat result. A distribution review
  must check the final linked contents, attribution and corresponding source.

## Development input review on 2026-12-17

This table describes the original development set. The
[combined candidate](#combined-candidate-inputs) supersedes the musl and
standalone wc decisions only for the opt-in build.

| Input | Relevant later information and disposition |
| --- | --- |
| musl | Debian records changes for [regular expressions](https://security-tracker.debian.org/tracker/CVE-2026-107891), [sorting](https://security-tracker.debian.org/tracker/CVE-2026-40200) and [conversion](https://security-tracker.debian.org/tracker/CVE-2026-6042). The reviewed SDK does not carry these fixes. Review a corrected runtime and its consumers before release. |
| Zsh | Upstream [reported reentrant trap failures](https://www.zsh.org/mla/workers/2026/msg01017.html) after 5.9.2. Aether's foreground interrupt checks do not exercise arbitrary prompt hooks or nested traps. Review the upstream resolution and interactive behavior before widening support. |
| ncurses | The [October 31 and November 7 updates](https://invisible-island.net/ncurses/NEWS.html) address malformed terminal data. The fixed VT100 entry limits the input surface. The local directory adaptation does not incorporate those changes. |
| Toybox | [0.8.15 notes](https://landley.net/toybox/news.html) cover pattern matching, context output and standalone help. The narrow grep invocation and local read-error patch do not establish general grep behavior. Resolve origin and review those changes before release. |

This is a bounded review of published information. It does not establish
exhaustive advisory coverage or that every reported condition is reachable
on Aether. Before any release, review the exact corrected inputs and trust
roots, rebuild affected consumers, check the delivered notices and obtain
the [package release decision](../../pkg-mgr/docs/AETHER-RELEASE.md).

For local regression controls run
`python3 -B -m unittest discover -s sys-init/tests -p test_r1_source_review.py`.
The controls use local fixtures. Run the offline command above separately
to check the actual archives and signatures.
