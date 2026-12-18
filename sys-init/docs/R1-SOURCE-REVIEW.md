# Check the R1 development sources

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

## Run the offline check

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

## Post-release review on 2026-12-17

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
