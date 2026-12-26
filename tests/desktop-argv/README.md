# Desktop argument fit

From the repository root with Zig 0.16.0, run the two existing parser controls
and the focused [#247](https://github.com/gonz0w/Aether/issues/247) comparison.

```sh
export ZIG_GLOBAL_CACHE_DIR="$PWD/zig-out/global" ZIG_LOCAL_CACHE_DIR="$PWD/zig-out/local"
timeout 180 zig test kernel/native_launch.zig --test-filter 'packed arguments'
timeout 180 zig test --dep launch -Mroot=tests/desktop-argv/fit.zig -Mlaunch=kernel/native_launch.zig
```

The [Xvfb proposal](https://github.com/gonz0w/Aether/issues/413#issuecomment-7849732225)
uses 12 arguments. The [FvwmCommand fixture](https://github.com/gonz0w/aether-desktop/blob/d4f2984d83b2d47f118a0f73c5f609a3a5e9d38c/bin/FvwmPrompt/cmd/fvwmcommand/request_test.go#L89)
includes a 60-byte JSON argument. Both exceed the ordinary launch record.
Check preservation through the existing packed argument parser and stack
builder, including rejection of a missing terminator. The test has no
environment strings, executable, display, socket or grants. It measures only
the argument layout. The package query profile remains reserved for its
existing consumers. A desktop launch still needs its own admission decision.
