// SPDX-License-Identifier: BSD-2-Clause
test {
    _ = @import("workstation.zig");
    _ = @import("arch/x86_64/desktop_metadata.zig");
    _ = @import("arch/x86_64/desktop_storage.zig");
    _ = @import("arch/x86_64/desktop_frames.zig");
    _ = @import("arch/x86_64/backing_pool.zig");
    _ = @import("native_memory.zig");
    _ = @import("desktop_executable.zig");
    _ = @import("arch/x86_64/desktop_threads.zig");
}
