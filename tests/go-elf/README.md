# Stock Go admission comparison

For [#414](https://github.com/gonz0w/Aether/issues/414) use a Linux amd64 cross-build as
a negative control. This test requires the local stock Go 1.27.0 used for
measurement and Zig 0.16.0. The desktop needs a supported Go SDK before its
own build. No dependency fetch, guest, syscall emulation or execution of the
foreign ELF is involved. The test only inspects trusted local compiler outputs.

From a clean, dedicated public worktree root, use a fresh output directory.
Keep the working directory and source filenames below for replay.

```sh
set -eu
export ZIG_GLOBAL_CACHE_DIR="$PWD/zig-out/global" ZIG_LOCAL_CACHE_DIR="$PWD/zig-out/local"
export GOCACHE="$PWD/zig-out/gocache" GOENV=off GOTOOLCHAIN=local
export GOWORK=off GOPROXY=off GOSUMDB=off CGO_ENABLED=0
test "$(go env GOVERSION)" = go1.27.0
mkdir -p zig-out
mkdir zig-out/probe
for name in empty write direct; do
    cp "tests/go-elf/$name/main.go" "zig-out/probe/$name.go"
done
(
    cd zig-out/probe
    export GOOS=linux GOARCH=amd64 GOAMD64=v1
    for name in empty write; do
        timeout 180 go build -p 2 -trimpath -buildvcs=false -ldflags '-s -w -buildid=' -o "$name.elf" "$name.go"
    done
    timeout 180 go build -p 2 -trimpath -buildvcs=false -ldflags '-s -w -buildid=' -o baseline.elf direct.go
    timeout 180 go build -p 2 -trimpath -buildvcs=false -ldflags '-s -w -buildid= -T 0x201000' -o direct.elf direct.go
    shasum -a 256 *.go *.elf
)
timeout 180 zig test kernel/native_elf.zig
timeout 180 zig test --dep native_elf -Mroot=tests/go-elf/comparison.zig -Mnative_elf=kernel/native_elf.zig
```

Record the file and load sizes, then remove the generated probe directory and
owned caches. Page counts include BSS and 16 startup pages. Compare the same
direct-write source with and without text relocation. The test expects both
images to lack PT_TLS and fail before the application window check. Relocation
does not supply the Aether ABI. The parser's own tests include accepted
fixtures and boundary refusals. No result here qualifies a native Go runtime.
