const std = @import("std");
const Af09Mode = @import("kernel/native_af09_drain.zig").Mode;

pub fn build(b: *std.Build) void {
    if (!std.mem.eql(u8, @import("builtin").zig_version_string, "0.16.0"))
        @panic("Aether requires Zig 0.16.0");
    const release_artifact = b.option(bool, "release-artifact", "Exclude all intentional negative-test controls from this artifact") orelse false;
    const native_af09_drain = b.option([]const u8, "native-af09-drain", "Approved private AF09 admission/drain diagnostic case; none disables") orelse "none";
    const native_af09_drain_mode = std.meta.stringToEnum(Af09Mode, native_af09_drain) orelse @panic("unknown native-af09-drain case");
    const af09_diagnostic = native_af09_drain_mode != .none;
    const target = b.resolveTargetQuery(.{
        .cpu_arch = .x86_64,
        .os_tag = .freestanding,
        .abi = .none,
        .cpu_features_sub = std.Target.x86.featureSet(&.{ .mmx, .sse, .sse2, .avx, .avx2 }),
        .cpu_features_add = std.Target.x86.featureSet(&.{.soft_float}),
    });
    const options = b.addOptions();
    options.addOption([]const u8, "native_af09_drain", native_af09_drain);
    const smp = b.option(bool, "smp", "Run the two-core kernel bring-up probe after M2") orelse true;
    options.addOption(bool, "smp_test", smp);
    const native_c_image = b.option([]const u8, "native-c-image", "Explicit native C experiment envelope; separate from lifecycle v1");
    const native_fs_session = b.option(bool, "native-fs-session", "Private seven-domain filesystem/SESSION composition") orelse false;
    options.addOption(bool, "native_fs_session", native_fs_session);
    const native_fs_session_init = b.option(bool, "native-fs-session-init", "Separate private four-page filesystem/sys-init owner") orelse false;
    if (native_fs_session_init and !native_fs_session) @panic("filesystem init owner requires the combined profile");
    options.addOption(bool, "native_fs_session_init", native_fs_session_init);
    const native_fs_owner_data = b.option(bool, "native-fs-owner-data", "Separate ABI30 init owner with two private data pages inside its existing quota") orelse false;
    if (native_fs_owner_data and !native_fs_session_init) @panic("filesystem owner data requires the separate init profile");
    options.addOption(bool, "native_fs_owner_data", native_fs_owner_data);
    const native_fs_owner_stack = b.option(bool, "native-fs-owner-stack", "Separate ABI31 boot owner with an 8 KiB guarded stack inside its existing quota") orelse false;
    if (native_fs_owner_stack and !native_fs_owner_data) @panic("filesystem owner stack requires the separate data profile");
    options.addOption(bool, "native_fs_owner_stack", native_fs_owner_stack);
    const native_fs_application_profile = b.option(bool, "native-fs-application-profile", "Separate bounded Zsh application composition; existing ABI31 owner") orelse false;
    if (native_fs_application_profile and (!native_fs_owner_stack or release_artifact)) @panic("filesystem application profile requires its private ABI31 owner-stack profile");
    options.addOption(bool, "native_fs_application_profile", native_fs_application_profile);
    const native_zsh_external = b.option(bool, "native-zsh-external", "Private selected Zsh parent and one immutable helper child") orelse false;
    options.addOption(bool, "native_zsh_external", native_zsh_external);
    const native_zsh_file_exec = b.option(bool, "native-zsh-file-exec", "Private Rust Owner snapshot exec of one sealed filesystem ELF") orelse false;
    options.addOption(bool, "native_zsh_file_exec", native_zsh_file_exec);
    const native_zsh_operator = b.option(bool, "native-zsh-operator", "Private foreground Zsh operator session with a fixed 30000-tick ceiling") orelse false;
    options.addOption(bool, "native_zsh_operator", native_zsh_operator);
    const native_package_hash = b.option(bool, "native-package-hash", "Closed package hash-file boot data and shell descendants") orelse false;
    options.addOption(bool, "native_package_hash", native_package_hash);
    const native_package_mawk = b.option(bool, "native-package-mawk", "Package record and view commands using the persisted mawk") orelse false;
    options.addOption(bool, "native_package_mawk", native_package_mawk);
    if (native_package_mawk and !native_package_hash)
        @panic("package mawk requires the package filesystem and shell closure");
    const live = b.option(bool, "native-development", "Interactive single-package filesystem session") orelse false;
    const installed = b.option([]const u8, "native-installed", "Installed session payload and target SHA-256 pins");
    var pins: [64]u8 = @splat(0);
    if (installed) |encoded| {
        if (live or encoded.len != 128) @panic("installed session requires two pins and excludes live development");
        _ = std.fmt.hexToBytes(&pins, encoded) catch @panic("invalid installed session pins");
        if (std.mem.allEqual(u8, pins[0..32], 0) or std.mem.allEqual(u8, pins[32..], 0))
            @panic("missing installed session pin");
    }
    options.addOption(bool, "native_installed", installed != null);
    options.addOption([64]u8, "native_installed_pins", pins);
    const development = live or installed != null;
    options.addOption(bool, "native_development", development);
    const development_make = b.option(bool, "native-development-make", "Separate AENFS017 four-package development capacity profile") orelse false;
    if (development_make and !live) @panic("Make development requires the explicit native-development profile");
    options.addOption(bool, "native_development_make", development_make);
    const development_disk = b.option(bool, "native-development-disk", "Separate AENFS016 read-only Make medium") orelse false;
    if (development_disk and !development_make) @panic("disk profile requires Make development capacity");
    options.addOption(bool, "native_development_disk", development_disk);
    const choice_encoded = b.option([]const u8, "native-development-choices", "Separate AENFS019 four-pin read-only Make medium");
    var choice_pins: [128]u8 = @splat(0);
    if (choice_encoded) |encoded| {
        if (!development_make or development_disk) @panic("choice profile requires Make capacity and excludes the fixed disk profile");
        choice_pins = @import("kernel/native_make_choices.zig").decode(encoded) catch @panic("choice profile requires four distinct nonzero lowercase SHA-256 pins");
    }
    options.addOption(bool, "native_development_choices", choice_encoded != null);
    options.addOption([128]u8, "native_development_choice_pins", choice_pins);
    const development_cc = b.option(bool, "native-development-cc", "Separate AENFS018 freestanding compiler development profile") orelse false;
    if (development_cc and (!development_make or development_disk or choice_encoded != null)) @panic("compiler development requires embedded Make capacity");
    options.addOption(bool, "native_development_cc", development_cc);
    const development_restart = b.option(bool, "native-development-restart", "Private base development filesystem replacement") orelse false;
    if (development_restart and (!live or !native_fs_session or !native_fs_application_profile or installed != null or development_make or development_disk or development_cc or choice_encoded != null or release_artifact))
        @panic("filesystem replacement requires the private base development profile");
    options.addOption(bool, "native_development_restart", development_restart);
    const development_terminal = b.option(bool, "native-development-terminal", "Private base or compiler development foreground terminal") orelse false;
    if (development_terminal and (!live or !native_fs_session or !native_fs_application_profile or installed != null or (development_make and !development_cc) or development_disk or choice_encoded != null or development_restart or release_artifact))
        @panic("foreground terminal requires the private base or compiler development profile");
    options.addOption(bool, "native_development_terminal", development_terminal);
    const interactive = b.option(bool, "native-interactive", "Private visible owner with phase deadlines and local rescue") orelse false;
    const visible_owner = b.option([]const u8, "native-visible-owner", "Private measured graphical supervisor for the base or interactive compiler terminal");
    if (visible_owner != null and (!development_terminal or !live or native_c_image == null or smp or
        installed != null or (development_make and !(development_cc and interactive)) or development_disk or
        (development_cc and !interactive) or choice_encoded != null or development_restart or af09_diagnostic or release_artifact))
        @panic("visible supervisor requires the private base or interactive compiler development terminal");
    options.addOption(bool, "native_visible_host", visible_owner != null);
    const desktop_restart = b.option(bool, "native-desktop-restart", "Separate one-shot pinned graphical manager replacement diagnostic") orelse false;
    if (desktop_restart and (visible_owner == null or interactive))
        @panic("desktop restart requires the separate offline visible diagnostic");
    options.addOption(bool, "native_desktop_restart", desktop_restart);
    const rescue_probe = b.option(bool, "native-interactive-rescue-probe", "Test loss of seat and both terminal masters on relaunch") orelse false;
    if (interactive and visible_owner == null) @panic("interactive lifetime requires the visible owner");
    if (rescue_probe and !interactive) @panic("rescue probe requires the interactive profile");
    const personal = b.option(bool, "native-personal-vm", "Report a settled interactive halt to the private QEMU launcher") orelse false;
    if (personal and (!interactive or rescue_probe)) @panic("personal VM requires the production interactive profile");
    const desktop_network = b.option(bool, "native-desktop-network", "Explicit private networking in the installed two-terminal desktop") orelse false;
    if (desktop_network and (!personal or !development_cc or !interactive or rescue_probe or visible_owner == null))
        @panic("desktop networking requires the production interactive compiler personal VM");
    const network_slate = b.option(bool, "native-network-slate", "Personal Slate configuration on the private network desktop") orelse false;
    if (network_slate and !desktop_network) @panic("network Slate requires desktop networking");
    options.addOption(bool, "native_desktop_network", desktop_network);
    options.addOption(bool, "native_network_slate", network_slate);
    options.addOption(bool, "native_personal_vm", personal);
    options.addOption(bool, "native_interactive", interactive);

    const rescue_storage = b.option(bool, "native-rescue-storage", "Private immutable rescue commands with the existing storage service") orelse false;
    options.addOption(bool, "native_rescue_storage", rescue_storage);
    const rescue_paths = b.option(bool, "native-rescue-paths", "Private fixed regular-file rescue pathnames") orelse false;
    if (rescue_paths and !rescue_storage) @panic("rescue paths require storage rescue");
    options.addOption(bool, "native_rescue_paths", rescue_paths);
    const rescue_names = b.option(bool, "native-rescue-names", "Private bounded user-selected rescue filenames") orelse false;
    if (rescue_names and !rescue_paths) @panic("rescue names require rescue paths");
    options.addOption(bool, "native_rescue_names", rescue_names);
    const rescue_inspect = b.option(bool, "native-rescue-inspect", "Private bounded read-only rescue file inspection") orelse false;
    if (rescue_inspect and !rescue_names) @panic("rescue inspect requires rescue names");
    options.addOption(bool, "native_rescue_inspect", rescue_inspect);
    const rescue_transform = b.option(bool, "native-rescue-transform", "Private bounded rescue file transformations") orelse false;
    if (rescue_transform and !rescue_inspect) @panic("rescue transform requires rescue inspect");
    options.addOption(bool, "native_rescue_transform", rescue_transform);
    const rescue_dirs = b.option(bool, "native-rescue-dirs", "Private bounded rescue directory operations") orelse false;
    if (rescue_dirs and !rescue_transform) @panic("rescue dirs require rescue transform");
    options.addOption(bool, "native_rescue_dirs", rescue_dirs);
    const rescue_backup = b.option(bool, "native-rescue-backup", "Private bounded rescue file backup") orelse false;
    if (rescue_backup and !rescue_dirs) @panic("rescue backup requires rescue dirs");
    options.addOption(bool, "native_rescue_backup", rescue_backup);
    const rescue_select = b.option(bool, "native-rescue-select", "Private bounded rescue backup selection") orelse false;
    if (rescue_select and !rescue_backup) @panic("rescue select requires rescue backup");
    options.addOption(bool, "native_rescue_select", rescue_select);
    const rescue_move = b.option(bool, "native-rescue-move", "Private bounded rescue file moves") orelse false;
    if (rescue_move and !rescue_select) @panic("rescue move requires rescue select");
    options.addOption(bool, "native_rescue_move", rescue_move);
    const rescue_diskless = b.option(bool, "native-rescue-diskless", "Private storage-independent base development rescue shell") orelse false;
    if (rescue_diskless and (!live or !native_fs_session or !native_fs_application_profile or installed != null or
        development_make or development_disk or development_cc or choice_encoded != null or development_restart or development_terminal or release_artifact))
        @panic("diskless rescue requires the private base development profile");
    options.addOption(bool, "native_rescue_diskless", rescue_diskless);
    const rescue_tools = b.option(bool, "native-rescue-tools", "Private diskless rescue shell and restricted immutable tools") orelse false;
    if (rescue_tools and !rescue_diskless and !rescue_storage) @panic("rescue tools require diskless rescue or storage rescue");
    options.addOption(bool, "native_rescue_tools", rescue_tools);
    const rescue_tr = b.option(bool, "native-rescue-tr", "Private immutable GNU tr rescue invocation") orelse false;
    if (rescue_tr and !rescue_tools) @panic("GNU tr rescue requires rescue tools");
    options.addOption(bool, "native_rescue_tr", rescue_tr);
    const rescue_set = b.option([]const u8, "native-rescue-set", "Private kernel-held immutable rescue archive path");
    if (rescue_set) |path| {
        if (!rescue_tools or rescue_tr or !std.fs.path.isAbsolute(path))
            @panic("rescue set requires rescue tools, an absolute archive path and excludes standalone tr");
    }
    options.addOption(bool, "native_rescue_set", rescue_set != null);
    if (rescue_storage and (!rescue_tools or rescue_set == null or rescue_diskless or rescue_tr or !live or
        !native_fs_session or !native_fs_application_profile or installed != null or development_make or
        development_disk or development_cc or choice_encoded != null or development_restart or development_terminal or release_artifact))
        @panic("storage rescue requires the private base tools/set profile and excludes diskless rescue");
    const native_package_import = (b.option(bool, "native-package-import", "Closed native package import process and launch profile") orelse false) or development;
    options.addOption(bool, "native_package_import", native_package_import);
    const package_query_requested = b.option(bool, "native-package-query", "Closed package list/files shell, cached tools and private scratch composition") orelse false;
    const native_package_query = native_package_import or package_query_requested;
    options.addOption(bool, "native_package_query", native_package_query);
    if (native_package_query and (!native_package_hash or native_package_mawk))
        @panic("package queries require the hash shell closure and exclude the old mawk selector");
    const native_package_bytecount = b.option(bool, "native-package-bytecount", "Private 48 KiB filesystem exec intake for the pinned bytecount trial") orelse false;
    options.addOption(bool, "native_package_bytecount", native_package_bytecount);
    const native_zsh_home_redirection = b.option(bool, "native-zsh-home-redirection", "Private parent home redirection with the selected 80 KiB Rust Owner") orelse false;
    options.addOption(bool, "native_zsh_home_redirection", native_zsh_home_redirection);
    const native_zsh_operator_note = b.option(bool, "native-zsh-operator-note", "Private persistent operator note with the selected 88 KiB Rust Owner") orelse false;
    if (native_zsh_operator_note and !native_zsh_home_redirection)
        @panic("Zsh operator note requires the selected home-redirection operator closure");
    options.addOption(bool, "native_zsh_operator_note", native_zsh_operator_note);
    const native_zsh_terminfo = b.option(bool, "native-zsh-terminfo", "Private large-Zsh MODE/SIGINT composition with retained Owner namespace custody") orelse false;
    options.addOption(bool, "native_zsh_terminfo", native_zsh_terminfo);
    const native_desktop = b.option(bool, "native-desktop", "Private desktop manager and module loader") orelse false;
    if (native_desktop and (!native_fs_application_profile or native_zsh_terminfo or native_zsh_external or
        native_zsh_operator or native_zsh_home_redirection or native_package_hash or native_package_bytecount or
        native_package_query or native_package_mawk or installed != null or live or release_artifact))
        @panic("desktop requires the isolated filesystem application profile");
    options.addOption(bool, "native_desktop", native_desktop);
    if (visible_owner != null and native_desktop) @panic("visible host uses its separate graphical runtime");
    const vm_probe = b.option(bool, "native-desktop-vm-probe", "Diskless desktop memory probe") orelse false;
    if (vm_probe and !native_desktop) @panic("desktop VM probe requires the private desktop profile");
    options.addOption(bool, "native_desktop_vm_probe", vm_probe);
    const runtime_probe = b.option(bool, "native-desktop-runtime-probe", "Diskless desktop filesystem and pthread probe") orelse false;
    if (runtime_probe and !vm_probe) @panic("desktop runtime probe requires the desktop VM probe");
    options.addOption(bool, "native_desktop_runtime_probe", runtime_probe);
    const block_test = b.option([]const u8, "block-test", "Disposable disk bring-up: write or verify");
    if (block_test) |mode| {
        if (smp or native_c_image != null or (!std.mem.eql(u8, mode, "write") and !std.mem.eql(u8, mode, "verify"))) @panic("block test requires write/verify, -Dsmp=false and no native image");
    }
    const entropy_test = b.option([]const u8, "entropy-test", "Isolated BSP entropy lab: draw/partial/head/length/index/timeout/accept_length");
    const entropy_mode = if (entropy_test) |mode| std.meta.stringToEnum(enum { draw, partial, head, length, index, timeout, accept_length }, mode) orelse @panic("invalid entropy test mode") else .draw;
    if (entropy_test != null and (smp or native_c_image != null or block_test != null)) @panic("entropy test requires -Dsmp=false and no native image or block test");
    if (entropy_test != null and release_artifact) @panic("release artifact contains an entropy lab control");
    options.addOption(bool, "entropy_test", entropy_test != null);
    options.addOption(@TypeOf(entropy_mode), "entropy_mode", entropy_mode);
    const backing_test = b.option([]const u8, "backing-test", "Isolated BSP backing reservation and fresh-root alias lab (see NATIVE-BACKING)");
    const backing_mode = if (backing_test) |mode| std.meta.stringToEnum(enum { reserve, overlap, corrupt, skip_clear, alias, alias_ro, alias_nx, alias_user, alias_detach, alias_skip_ro, alias_skip_nx, alias_skip_user, alias_skip_detach }, mode) orelse @panic("invalid backing test mode") else .reserve;
    if (backing_test != null and (smp or native_c_image != null or block_test != null or entropy_test != null)) @panic("backing test requires -Dsmp=false and no native image, block or entropy test");
    if (backing_test != null and release_artifact) @panic("release artifact contains a backing lab control");
    const backing_alias = backing_test != null and switch (backing_mode) {
        .reserve, .overlap, .corrupt, .skip_clear => false,
        else => true,
    };
    options.addOption(bool, "backing_alias", backing_alias);
    options.addOption(bool, "backing_test", backing_test != null);
    options.addOption(@TypeOf(backing_mode), "backing_mode", backing_mode);
    const edu = b.option(bool, "edu-test", "Q35-only isolated EDU DMA and MSI experiment") orelse false;
    if (edu and (smp or release_artifact or native_c_image != null or block_test != null or entropy_test != null or backing_test != null))
        @panic("EDU requires isolated non-release -Dsmp=false");
    options.addOption(bool, "edu_test", edu);
    options.addOption(bool, "block_test", block_test != null);
    options.addOption(bool, "block_verify", if (block_test) |mode| std.mem.eql(u8, mode, "verify") else false);
    options.addOption(bool, "native_c_test", native_c_image != null);
    const native_init_sustained = b.option(bool, "native-init-sustained", "Opt-in serial sustained init profile") orelse false;
    if (native_init_sustained and (native_c_image == null or smp)) @panic("sustained init requires a native image and -Dsmp=false");
    options.addOption(bool, "native_init_sustained", native_init_sustained);
    const inventory = b.option(bool, "native-storage-inventory", "Private ABI22 read-only QEMU inventory") orelse false;
    if (inventory and (!native_init_sustained or release_artifact)) @panic("inventory requires private sustained init");
    options.addOption(bool, "native_storage_inventory", inventory);
    const controllers = b.option(bool, "native-storage-controllers", "Private read-only PCI storage controller probe") orelse false;
    if (controllers and (!native_init_sustained or release_artifact or inventory))
        @panic("controller discovery requires private sustained init without inventory");
    options.addOption(bool, "native_storage_controllers", controllers);
    const sata = b.option(bool, "native-sata-link", "Private Q35 AHCI link observation") orelse false;
    if (sata and !controllers) @panic("SATA link probe requires private controller discovery");
    options.addOption(bool, "native_sata_link", sata);
    const identify = b.option(bool, "native-ata-identify", "One Q35 installer ATA IDENTIFY command") orelse false;
    if (identify and !sata) @panic("ATA IDENTIFY requires private SATA link probe");
    options.addOption(bool, "native_ata_identify", identify);
    const sector = b.option(bool, "native-ata-sector", "One verified Q35 sector read after IDENTIFY") orelse false;
    if (sector and !identify) @panic("ATA sector read requires private IDENTIFY");
    options.addOption(bool, "native_ata_sector", sector);
    const claim = b.option(bool, "native-storage-claim", "One approved ABI22 QEMU sector claim") orelse false;
    if (claim and !inventory) @panic("claim requires the private storage inventory profile");
    options.addOption(bool, "native_storage_claim", claim);
    const gpt = b.option(bool, "native-storage-gpt", "Private fixed GPT metadata profile") orelse false;
    if (gpt and (!inventory or claim)) @panic("GPT requires private inventory without the single-sector claim");
    options.addOption(bool, "native_storage_gpt", gpt);
    const native_process_freeze = b.option(bool, "native-process-freeze", "Opt-in cooperating process freeze boundary") orelse false;
    if (native_process_freeze and (native_c_image == null or smp)) @panic("native process freeze requires a native image and -Dsmp=false");
    options.addOption(bool, "native_process_freeze", native_process_freeze);
    options.addOption(bool, "native_freeze_skip_park", negativeOption(b, release_artifact, af09_diagnostic, "native-freeze-skip-park", "Skip process parking for rejection witness"));
    options.addOption(bool, "native_freeze_ignore_token", negativeOption(b, release_artifact, af09_diagnostic, "native-freeze-ignore-token", "Ignore freeze token for rejection witness"));
    const native_runner_local = b.option(bool, "native-runner-local", "Select four-reclaim runner-only fixture oracle") orelse false;
    if (native_runner_local and (native_c_image == null or smp)) @panic("native runner local requires a native image and -Dsmp=false");
    options.addOption(bool, "native_runner_local", native_runner_local);
    const native_runner_files = b.option(bool, "native-runner-files", "Select six-reclaim runner and file-service composition") orelse false;
    if (native_runner_files and !native_runner_local) @panic("native runner files requires runner-local fixture");
    options.addOption(bool, "native_runner_files", native_runner_files);
    const native_parent_identity = b.option(bool, "native-parent-identity", "Select bounded direct-launcher parent identity") orelse false;
    if (native_parent_identity and !native_runner_local) @panic("native parent identity requires runner-local fixture");
    options.addOption(bool, "native_parent_identity", native_parent_identity);
    const native_signal_actions = b.option(bool, "native-signal-actions", "Select private action-copy qualification") orelse false;
    if (native_signal_actions and !native_runner_local) @panic("native signal actions require runner-local fixture");
    options.addOption(bool, "native_signal_actions", native_signal_actions);
    const native_signal_public = b.option(bool, "native-signal-public", "Select experimental musl action routing") orelse false;
    if (native_signal_public and !native_signal_actions) @panic("native public actions require private actions");
    options.addOption(bool, "native_signal_public", native_signal_public);
    const native_signal_suspend = b.option(bool, "native-signal-suspend", "Select bounded single-context child notification and suspension") orelse false;
    if (native_signal_suspend and !native_signal_public) @panic("native suspension requires public signal actions");
    options.addOption(bool, "native_signal_suspend", native_signal_suspend);
    const native_signal_mask_delivery = b.option(bool, "native-signal-mask-delivery", "Select private handler delivery on successful mask return") orelse false;
    if (native_signal_mask_delivery and !native_signal_actions) @panic("native mask delivery requires private actions");
    options.addOption(bool, "native_signal_mask_delivery", native_signal_mask_delivery);
    const native_signal_termination = b.option(bool, "native-signal-termination", "Select private signal-capable owner qualification") orelse false;
    if (native_signal_termination and !native_signal_actions) @panic("native signal termination requires private actions");
    options.addOption(bool, "native_signal_termination", native_signal_termination);
    options.addOption(bool, "native_signal_actions_shared", negativeOption(b, release_artifact, af09_diagnostic, "native-signal-actions-shared", "Share action records for isolation rejection testing"));
    const native_memory = b.option(bool, "native-memory", "Enable scoped native anonymous memory v1") orelse false;
    if (native_memory and (native_c_image == null or smp)) @panic("native memory requires a native image and -Dsmp=false");
    options.addOption(bool, "native_memory", native_memory);
    const native_backing = b.option(bool, "native-backing", "Private external backing at unchanged native quotas") orelse false;
    if (native_backing and !native_memory) @panic("native backing requires the memory profile");
    options.addOption(bool, "native_backing", native_backing);
    const backing_skip_ro = negativeOption(b, release_artifact, af09_diagnostic, "native-backing-skip-alias-ro", "Omit external immutable alias narrowing for rejection");
    if (backing_skip_ro and !native_backing) @panic("native backing alias control requires the external profile");
    options.addOption(bool, "native_backing_skip_alias_ro", backing_skip_ro);
    const native_process_copy = b.option(bool, "native-process-copy", "Opt-in private copy of a frozen worker") orelse false;
    if (native_process_copy and (!native_process_freeze or !native_memory)) @panic("native process copy requires freeze and memory");
    options.addOption(bool, "native_process_copy", native_process_copy);
    options.addOption(bool, "native_copy_slot_tid", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-slot-tid", "Return legacy slot TID in the copy profile for rejection"));
    options.addOption(bool, "native_copy_fail_stage", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-fail-stage", "Fail after staging private pages"));
    options.addOption(bool, "native_copy_skip_zero", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-skip-zero", "Skip failed-copy zeroing"));
    options.addOption(bool, "native_copy_share", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-share", "Share writable anonymous pages for isolation rejection"));
    options.addOption(bool, "native_copy_lose_anonymous", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-lose-anonymous", "Lose anonymous ownership for rejection"));
    const native_threads = b.option(bool, "native-threads", "One additional native context per worker") orelse false;
    if (native_threads and !native_memory) @panic("native threads require native memory");
    const native_entropy = b.option(bool, "native-entropy", "Explicit bounded per-worker entropy grant in the memory/thread fixture") orelse false;
    if (native_entropy and (!native_memory or !native_threads)) @panic("native entropy requires memory and threads");
    options.addOption(bool, "native_entropy", native_entropy);
    options.addOption(bool, "native_entropy_skip_quota", negativeOption(b, release_artifact, af09_diagnostic, "native-entropy-skip-quota", "Omit entropy quota consumption for semantic rejection"));
    if (native_parent_identity and native_threads and !native_fs_session) @panic("native parent identity requires single-context workers");
    options.addOption(bool, "native_threads", native_threads);
    const native_copy_signals = b.option(bool, "native-copy-signals", "Opt-in single-context signal-copy experiment") orelse false;
    if (native_copy_signals and (!native_process_copy or !native_signal_actions or (native_threads and !native_fs_session))) @panic("native signal copy requires private actions, process copy and one context");
    options.addOption(bool, "native_copy_signals", native_copy_signals);
    options.addOption(bool, "native_copy_signals_drop", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-signals-drop", "Drop inherited dispositions for rejection"));
    options.addOption(bool, "native_copy_signals_pending", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-signals-pending", "Duplicate pending occurrences for rejection"));
    options.addOption(bool, "native_copy_signals_parent", negativeOption(b, release_artifact, af09_diagnostic, "native-copy-signals-parent", "Clear parent pending state for rejection"));

    options.addOption(bool, "native_threads_skip_pin", negativeOption(b, release_artifact, af09_diagnostic, "native-threads-skip-pin", "Omit child mapping pins for rejection test"));
    options.addOption(bool, "native_wait_skip_compare", negativeOption(b, release_artifact, af09_diagnostic, "native-wait-skip-compare", "Omit wait value comparison for rejection test"));
    options.addOption(bool, "native_init_large_dirty_tail", negativeOption(b, release_artifact, af09_diagnostic, "native-init-large-dirty-tail", "Corrupt init v2 code tail for rejection testing"));
    options.addOption(bool, "native_requeue_skip_move", negativeOption(b, release_artifact, af09_diagnostic, "native-requeue-skip-move", "Break requeue destination for rejection testing"));
    options.addOption(bool, "native_wake_unlimited", negativeOption(b, release_artifact, af09_diagnostic, "native-wake-unlimited", "Break bounded wake for semantic rejection testing"));
    const native_thread_pair = b.option(bool, "native-thread-pair", "Enable bounded two-child native experiment") orelse false;
    options.addOption(bool, "native_thread_pair", native_thread_pair);
    const native_x11_probe = b.option(bool, "native-x11-probe", "Diskless Xvfb and private drawing client") orelse false;
    options.addOption(bool, "native_x11_probe", native_x11_probe);
    const native_go_clock = b.option(bool, "native-go-clock", "Diskless Go worker monotonic grant without kernel threads") orelse false;
    const native_socket_clock = b.option(bool, "native-socket-clock", "Monotonic reads for two private ABI17 stream workers") orelse false;
    if (native_go_clock and native_socket_clock) @panic("select one development clock profile");
    options.addOption(bool, "native_socket_clock", native_socket_clock);
    const development_clock = native_go_clock or native_socket_clock;
    if (development_clock and (release_artifact or smp or native_c_image == null or native_memory or native_threads or native_thread_pair))
        @panic("development clock requires a separate BSP native image without memory or thread grants");
    options.addOption(bool, "native_go_clock", native_go_clock);
    const native_clock = b.option(bool, "native-clock", "Opt-in BSP q35 elapsed clock and absolute wait") orelse false;
    if (native_clock and (!native_threads or !native_thread_pair)) @panic("native clock requires memory, threads and pair");
    if (development_clock and native_clock) @panic("development clock cannot combine with the threaded clock");
    options.addOption(bool, "native_clock", native_clock);
    const native_rtc = b.option(bool, "native-rtc", "Opt-in BSP q35 TCG raw RTC observation") orelse false;
    if (native_rtc and (!native_clock or native_go_clock)) @panic("native RTC requires native clock");
    options.addOption(bool, "native_rtc", native_rtc);
    const native_clock_ticks = negativeOption(b, release_artifact, af09_diagnostic, "native-clock-ticks", "Substitute delivered interrupts for elapsed time rejection");
    options.addOption(bool, "native_clock_ticks", native_clock_ticks);
    const native_clock_skip_wait = negativeOption(b, release_artifact, af09_diagnostic, "native-clock-skip-wait", "Complete a future wait immediately for rejection");
    options.addOption(bool, "native_clock_skip_wait", native_clock_skip_wait);
    if (interactive and (!native_clock or native_clock_ticks or native_clock_skip_wait))
        @panic("interactive lifetime requires the real monotonic clock");
    if (development_clock and (native_clock_ticks or native_clock_skip_wait)) @panic("development clock requires the real monotonic source and wait");

    const native_thread_reuse = b.option(bool, "native-thread-reuse", "Allow 512 owner-local lifetime admissions; live slots unchanged") orelse false;
    if (native_thread_reuse and (!native_memory or !native_threads or !native_thread_pair)) @panic("native thread reuse requires memory, threads and pair");
    options.addOption(bool, "native_thread_reuse", native_thread_reuse);
    const native_thread_origin = b.option(bool, "native-thread-origin", "Allow granted worker-origin creation and exact-ID reaping") orelse false;
    if (native_thread_origin and !native_thread_reuse) @panic("native thread origin requires the reuse profile");
    options.addOption(bool, "native_thread_origin", native_thread_origin);
    options.addOption(bool, "native_child_same_id", negativeOption(b, release_artifact, af09_diagnostic, "native-child-same-id", "Reuse child identity for rejection test"));
    options.addOption(bool, "native_mask_skip_inherit", negativeOption(b, release_artifact, af09_diagnostic, "native-mask-skip-inherit", "Omit child mask inheritance for rejection test"));
    options.addOption(bool, "native_wait_skip_pin", negativeOption(b, release_artifact, af09_diagnostic, "native-wait-skip-pin", "Omit blocked-word pins for rejection test"));
    const native_memory_large = b.option(bool, "native-memory-large", "Opt-in 8 MiB native backing experiment") orelse false;
    if (native_memory_large and !native_memory) @panic("large backing requires native memory");
    options.addOption(bool, "native_memory_large", native_memory_large);
    const native_image_large = b.option(bool, "native-image-large", "Opt-in large static startup/supervision image") orelse false;
    if (native_image_large and !native_memory_large) @panic("large image requires large backing");
    options.addOption(bool, "native_image_large", native_image_large);
    const native_service_memory = b.option(bool, "native-service-memory", "Private single larger service memory owner") orelse false;
    if (native_service_memory and (!native_backing or !native_image_large)) @panic("service memory requires external backing and the large image profile");
    options.addOption(bool, "native_service_memory", native_service_memory);
    const native_service_block = b.option(bool, "native-service-block", "Compose region-v2 with explicit large service backing") orelse false;
    if (native_service_block and !native_service_memory) @panic("service block requires service memory");
    options.addOption(bool, "native_service_block", native_service_block);
    const native_service_workers = b.option(bool, "native-service-workers", "Private 82-live-worker service owner with small peers") orelse false;
    if (native_service_workers and (!native_service_memory or !native_thread_origin)) @panic("service workers require service memory and thread origin/reuse");
    options.addOption(bool, "native_service_workers", native_service_workers);
    const native_service_channel = b.option(bool, "native-service-channel", "Private storage worker with admission-bound request/reply channels") orelse false;
    if (native_service_channel and (!native_service_block or !native_service_workers or !native_entropy)) @panic("service channel requires block, workers and entropy");
    options.addOption(bool, "native_service_channel", native_service_channel);
    const native_service_channel_wait = b.option(bool, "native-service-channel-wait", "Private primary-only storage channel waits; helpers remain schedulable") orelse false;
    if (native_service_channel_wait and !native_service_channel) @panic("storage channel wait requires storage channel profile");
    options.addOption(bool, "native_service_channel_wait", native_service_channel_wait);
    const native_service_activation = b.option(bool, "native-service-activation", "Private storage readiness witness with at most two supervisor code pages") orelse false;
    if (native_service_activation and !native_service_channel_wait) @panic("storage activation requires primary channel waits");
    options.addOption(bool, "native_service_activation", native_service_activation);
    const service_cleanup_trace = b.option(bool, "native-service-cleanup-trace", "Private service terminal/reclaim boundary diagnostics") orelse false;
    if (service_cleanup_trace and (native_c_image == null or smp or !native_service_workers or !native_service_block)) @panic("cleanup trace requires BSP native service workers and block");
    options.addOption(bool, "native_service_cleanup_trace", service_cleanup_trace);
    const service_skip_workers = negativeOption(b, release_artifact, af09_diagnostic, "native-service-workers-skip-rebind", "Omit worker view reconstruction after reset");
    if (service_skip_workers and !native_service_workers) @panic("worker rebind control requires the service workers profile");
    options.addOption(bool, "native_service_workers_skip_rebind", service_skip_workers);
    const service_skip_budget = negativeOption(b, release_artifact, af09_diagnostic, "native-service-skip-image-budget", "Omit small owner image budget preflight for rejection");
    if (service_skip_budget and !native_service_memory) @panic("service image control requires the service memory profile");
    options.addOption(bool, "native_service_skip_image_budget", service_skip_budget);
    const native_process_exec = b.option(bool, "native-process-exec", "Bounded frozen image replacement with explicit publication") orelse false;
    if (native_process_exec and (!native_process_freeze or !native_memory or ((native_threads or native_memory_large or native_image_large) and !native_fs_session))) @panic("native exec requires bounded single-context memory and freeze");
    options.addOption(bool, "native_process_exec", native_process_exec);
    const native_pipeline_capacity = b.option(bool, "native-pipeline-capacity", "Opt-in five-worker connections capacity witness") orelse false;
    if (native_pipeline_capacity and (!native_memory or ((native_threads or native_memory_large or native_image_large) and !native_fs_session))) @panic("pipeline capacity requires bounded single-context native memory");
    options.addOption(bool, "native_pipeline_capacity", native_pipeline_capacity);
    const native_session_lifecycle = b.option(bool, "native-session-lifecycle", "Opt-in serial SESSION owner lifecycle profile") orelse false;
    if (native_session_lifecycle and (!native_pipeline_capacity or !native_process_copy or !native_process_exec or !native_copy_signals or !native_signal_public or !native_runner_local or !native_parent_identity or native_init_sustained)) @panic("SESSION lifecycle requires capacity, copy, exec, signal copy/public, local runner and parent identity; excludes sustained init");
    options.addOption(bool, "native_session_lifecycle", native_session_lifecycle);
    if ((native_service_channel_wait or native_service_activation) and (release_artifact or native_c_image == null or smp or !service_cleanup_trace or native_init_sustained or (native_session_lifecycle and !native_fs_session))) @panic("storage channel wait requires private BSP storage cleanup profile");
    const service_zpl_budget = b.option(bool, "native-service-zpl-budget", "Approved private ZPL writer6000-tick diagnostic") orelse false;
    if (service_zpl_budget and (release_artifact or native_c_image == null or smp or !service_cleanup_trace or !native_service_workers or !native_service_block or !native_clock or !native_rtc or !native_entropy or native_init_sustained or (native_session_lifecycle and !native_fs_session))) @panic("ZPL tick budget requires the private BSP service writer diagnostic");
    options.addOption(bool, "native_service_zpl_budget", service_zpl_budget);
    const desktop_installed_probe = b.option(bool, "native-desktop-installed-probe", "Private OpenZFS installed desktop entry checks") orelse false;
    if (desktop_installed_probe and (!native_desktop or vm_probe or !service_zpl_budget or !native_session_lifecycle))
        @panic("installed desktop probe requires the private desktop ZPL session");
    options.addOption(bool, "native_desktop_installed_probe", desktop_installed_probe);
    const desktop_package_seed = b.option(bool, "native-desktop-package-seed", "Private installed package writer only") orelse false;
    if (desktop_package_seed and !desktop_installed_probe)
        @panic("package seed requires the private installed desktop probe");
    options.addOption(bool, "native_desktop_package_seed", desktop_package_seed);
    const service_lifetime = b.option(bool, "native-service-lifetime", "Separate private storage idle lifetime; AENBD005 owner ABI27") orelse false;
    if (service_lifetime and (!native_service_activation or !service_zpl_budget or release_artifact or native_c_image == null or smp or !service_cleanup_trace or !native_service_workers or !native_service_block or !native_clock or !native_rtc or !native_entropy or native_init_sustained or native_session_lifecycle)) @panic("storage lifetime requires the separate private activation writer closure");
    options.addOption(bool, "native_service_lifetime", service_lifetime);
    const partition = b.option(bool, "native-storage-root", "Private ABI26 OpenZFS creation partition") orelse false;
    if (partition and (!native_service_activation or !service_zpl_budget or service_lifetime or
        native_fs_session or inventory or service_skip_budget or native_process_copy))
        @panic("root partition requires the isolated ABI26 storage writer");
    options.addOption(bool, "native_storage_root", partition);
    const partition_readonly = b.option(bool, "native-storage-root-readonly", "Private ABI26 read-only cold root partition") orelse false;
    if (partition_readonly and !partition) @panic("cold root requires the root partition profile");
    options.addOption(bool, "native_storage_root_readonly", partition_readonly);
    const install = b.option(bool, "native-storage-install", "Install or verify the sealed development base") orelse false;
    if (install and !partition) @panic("base installation requires the root partition profile");
    options.addOption(bool, "native_storage_install", install);
    if (installed != null and (!native_fs_application_profile or !native_zsh_home_redirection or
        inventory or partition or service_skip_budget or native_zsh_operator_note))
        @panic("installed partition requires the isolated interactive application profile");
    if (native_fs_session and (release_artifact or native_c_image == null or smp or
        !native_session_lifecycle or !native_service_activation or !service_zpl_budget or
        !native_service_workers or !native_service_block or !service_cleanup_trace or
        !native_clock or !native_rtc or !native_entropy or !native_threads or
        native_init_sustained or service_lifetime))
        @panic("filesystem SESSION requires its exact private BSP writer and process closure");
    if (native_fs_application_profile and (!native_process_copy or !native_process_exec or !native_memory or !native_backing or !native_service_memory or !native_image_large or !native_pipeline_capacity))
        @panic("filesystem application profile requires its bounded memory, copy, exec and process closure");
    if (af09_diagnostic and (release_artifact or smp or native_c_image == null or
        !native_fs_owner_stack or native_fs_application_profile or service_lifetime or
        !native_fs_session or !native_service_channel_wait or !native_process_copy or
        !native_process_exec or !native_parent_identity))
        @panic("AF09 drain requires its private BSP ABI31 filesystem owner and process closure");
    const native_exec_denial = b.option(bool, "native-exec-denial", "Select exact four-reclaim failed-exec fixture completion") orelse false;
    if (native_exec_denial and (!native_process_copy or !native_process_exec or !native_copy_signals or !native_runner_local)) @panic("native exec denial requires copy, exec, signal copy and local runner");
    options.addOption(bool, "native_exec_denial", native_exec_denial);

    const native_mktemp_reader = b.option(bool, "native-mktemp-reader", "Private read-only mktemp reader capture:320 bytes for engine slot0") orelse false;
    if (native_mktemp_reader and (release_artifact or smp or native_c_image == null or
        !native_memory or !native_memory_large or !native_image_large or !native_backing or
        !native_service_memory or !native_threads or !native_thread_pair or !native_thread_reuse or
        !native_thread_origin or !native_service_workers or !native_clock or !native_entropy or
        !native_rtc or !native_service_block or !service_cleanup_trace or
        native_fs_session or native_session_lifecycle or native_service_channel or
        service_zpl_budget or service_lifetime or native_init_sustained or native_pipeline_capacity or
        native_process_freeze or native_runner_local or native_exec_denial or af09_diagnostic))
        @panic("mktemp reader capture requires its exact private BSP read-only block profile");
    options.addOption(bool, "native_mktemp_reader", native_mktemp_reader);

    const native_tty_mode_probe = b.option(bool, "native-tty-mode-probe", "Private ABI31 ordinary-app console-holder TEMT observation") orelse false;
    if (native_tty_mode_probe and (release_artifact or smp or native_c_image == null or
        !native_fs_session or !native_fs_session_init or !native_fs_owner_data or !native_fs_owner_stack or
        (native_fs_application_profile and !native_zsh_terminfo) or native_mktemp_reader or af09_diagnostic or service_lifetime))
        @panic("TTY mode probe requires its private BSP ABI31 ordinary-app filesystem owner closure");
    options.addOption(bool, "native_tty_mode_probe", native_tty_mode_probe);
    const native_tty_signal_probe = b.option(bool, "native-tty-signal-probe", "Private MODE owner-to-app SIGINT and safe unmask delivery") orelse false;
    if (native_tty_signal_probe and (!native_tty_mode_probe or !native_signal_actions or !native_signal_public or !native_signal_mask_delivery))
        @panic("TTY signal probe requires its MODE profile and checked public action/mask-delivery closure");
    options.addOption(bool, "native_tty_signal_probe", native_tty_signal_probe);
    if (development_terminal and (!native_zsh_terminfo or !native_tty_signal_probe or !native_package_hash or !native_signal_suspend))
        @panic("foreground terminal requires the Zsh signal and process closure");
    if (native_zsh_terminfo and (!native_fs_application_profile or !native_tty_mode_probe or !native_tty_signal_probe))
        @panic("Zsh terminfo requires its private large-application MODE and exact-generation SIGINT closure");
    if (native_zsh_external and (!native_zsh_terminfo or !native_process_copy or !native_process_exec or !native_copy_signals or !native_signal_actions or !native_signal_public or !native_signal_suspend or !native_parent_identity))
        @panic("Zsh external requires its selected terminfo, copy/exec and generation-safe child signal closure");
    if (native_zsh_file_exec and !native_zsh_external)
        @panic("Zsh file exec requires the selected external-Zsh closure");
    if (native_package_hash and (!native_zsh_operator or !native_zsh_file_exec or native_package_bytecount))
        @panic("package hash requires the private operator/file-exec closure and excludes bytecount");
    if (native_package_bytecount and (!native_zsh_operator or !native_zsh_file_exec))
        @panic("package bytecount requires the selected private operator/file-exec closure");
    if (native_zsh_operator and (!native_zsh_file_exec or release_artifact or smp or
        native_c_image == null or !native_fs_session or !native_fs_session_init or
        !native_fs_owner_data or !native_fs_owner_stack or af09_diagnostic or
        native_mktemp_reader or service_lifetime))
        @panic("Zsh operator requires the selected private file-exec closure");
    if (native_zsh_home_redirection and (!native_zsh_operator or !native_zsh_file_exec))
        @panic("Zsh home redirection requires the selected private operator/file-exec closure");

    options.addOption(bool, "native_exec_copy", negativeOption(b, release_artifact, af09_diagnostic, "native-exec-copy", "Copy an unpublished replacement for rejection testing"));
    options.addOption(bool, "native_exec_early", negativeOption(b, release_artifact, af09_diagnostic, "native-exec-early", "Publish replacement before owner confirmation"));
    options.addOption(bool, "native_exec_token", negativeOption(b, release_artifact, af09_diagnostic, "native-exec-token", "Ignore replacement publication token"));

    options.addOption(bool, "native_memory_no_grant", negativeOption(b, release_artifact, af09_diagnostic, "native-memory-no-grant", "Withhold native memory authority"));
    options.addOption(bool, "native_memory_skip_protect", negativeOption(b, release_artifact, af09_diagnostic, "native-memory-skip-protect", "Skip native PTE protection for negative test"));
    options.addOption(bool, "native_memory_deny_protect_once", negativeOption(b, release_artifact, af09_diagnostic, "native-memory-deny-protect-once", "Deny first native protect for metadata retry witness"));
    options.addOption(bool, "native_memory_skip_zero", negativeOption(b, release_artifact, af09_diagnostic, "native-memory-skip-zero", "Skip runtime unmap zeroing for negative test"));
    options.addOption(bool, "native_no_output", negativeOption(b, release_artifact, af09_diagnostic, "native-no-output", "Withhold native output grant"));
    options.addOption(bool, "native_skip_fp", negativeOption(b, release_artifact or native_desktop or native_x11_probe, af09_diagnostic, "native-skip-fp", "Omit native context FP restoration"));
    options.addOption(bool, "native_skip_zero", negativeOption(b, release_artifact or native_desktop or native_x11_probe, af09_diagnostic, "native-skip-zero", "Omit native backing zeroing"));
    options.addOption(bool, "native_coexist_small_pool", negativeOption(b, release_artifact or native_desktop or native_x11_probe, af09_diagnostic, "native-coexist-small-pool", "Restrict coexist channels for capacity negative test"));
    options.addOption(bool, "native_init_skip_deadline", negativeOption(b, release_artifact, af09_diagnostic, "native-init-skip-deadline", "Ignore init wait deadline for semantic negative test"));
    const native_loopback = b.option(bool, "native-loopback", "Isolated native init TCP loopback experiment") orelse false;
    const native_ipv4 = b.option(bool, "native-ipv4", "Isolated native ARP and IPv4 echo") orelse false;
    const driver_only = b.option(bool, "native-virtio-net", "Isolated native VirtIO network driver") orelse false;
    const native_udp = b.option(bool, "native-udp", "Isolated native UDP client and service") orelse false;
    const native_tcp = b.option(bool, "native-tcp", "Isolated native TCP client and service") orelse false;
    const firewall_requested = b.option(bool, "native-firewall", "Isolated firewall application, administrator and observer") orelse false;
    const native_firewall_restart = b.option(bool, "native-firewall-restart", "Two isolated firewall generations after confirmed cleanup") orelse false;
    if (firewall_requested and native_firewall_restart) @panic("select firewall or firewall restart");
    const native_firewall = firewall_requested or native_firewall_restart;
    options.addOption(bool, "native_firewall_restart", native_firewall_restart);
    const demo_requested = b.option(bool, "native-network-demo", "One isolated UDP and TCP client") orelse false;
    if (native_firewall and demo_requested) @panic("select firewall or network demo");
    const network_demo = demo_requested or native_firewall;
    options.addOption(bool, "native_firewall", native_firewall);
    if (network_demo and (native_udp or native_tcp)) @panic("network demo selects both protocols itself");
    const socket_link = native_udp or native_tcp or network_demo;
    options.addOption(bool, "native_network_demo", network_demo);
    if ((driver_only and native_ipv4) or (socket_link and (driver_only or native_ipv4)) or (native_udp and native_tcp))
        @panic("select only one VirtIO network image");
    if (desktop_network and (driver_only or native_ipv4 or socket_link or native_loopback))
        @panic("desktop networking excludes standalone network images");
    const native_virtio_net = driver_only or native_ipv4 or socket_link;
    options.addOption(bool, "native_socket_link", socket_link);
    options.addOption(bool, "native_ipv4", native_ipv4 or socket_link);
    if (native_x11_probe and (native_desktop or !native_socket_clock or native_init_sustained or native_loopback or native_virtio_net or native_process_freeze or
        native_process_exec or native_runner_local or native_exec_denial or native_pipeline_capacity or native_image_large))
        @panic("X11 probe requires the isolated socket clock profile");
    if (native_loopback and native_virtio_net) @panic("loopback excludes device access");
    if ((native_loopback or native_virtio_net) and (release_artifact or smp or native_c_image == null or native_memory or
        native_init_sustained or native_process_freeze or native_runner_local or native_threads or native_fs_session))
        @panic("native networking requires the standalone BSP init experiment");
    options.addOption(bool, "native_virtio_net", native_virtio_net);
    options.addOption(bool, "native_loopback", native_loopback);
    if (native_c_image != null and smp) @panic("native C experiment currently requires -Dsmp=false");
    options.addOption(bool, "skip_ap_test", negativeOption(b, release_artifact, af09_diagnostic, "skip-ap-test", "Do not release the AP for negative SMP testing"));
    options.addOption(bool, "panic_test", negativeOption(b, release_artifact, af09_diagnostic, "panic-test", "Build intentional panic image for negative smoke testing"));
    options.addOption(bool, "no_timer_test", negativeOption(b, release_artifact, af09_diagnostic, "no-timer-test", "Mask the timer for negative preemption testing"));
    options.addOption(bool, "skip_zero_test", negativeOption(b, release_artifact, af09_diagnostic, "skip-zero-test", "Omit backing cleanup for negative reuse testing"));
    options.addOption(bool, "skip_unmap_test", negativeOption(b, release_artifact, af09_diagnostic, "skip-unmap-test", "Retain old user mappings for negative teardown testing"));
    options.addOption(bool, "skip_ap_timer_test", negativeOption(b, release_artifact, af09_diagnostic, "skip-ap-timer-test", "Mask the AP local timer for negative user testing"));
    options.addOption(bool, "wide_transport_test", negativeOption(b, release_artifact, af09_diagnostic, "wide-transport-test", "Retain a forbidden transport alias"));
    options.addOption(bool, "no_framebuffer_grant", negativeOption(b, release_artifact, af09_diagnostic, "no-framebuffer-grant", "Withhold display map rights"));
    options.addOption(bool, "drop_terminal_test", negativeOption(b, release_artifact, af09_diagnostic, "drop-terminal-test", "Erase terminal state during destruction"));
    options.addOption(bool, "skip_remote_unmap", negativeOption(b, release_artifact, af09_diagnostic, "skip-remote-unmap", "Retain AP user mappings during reclaim"));
    options.addOption(bool, "skip_remote_zero", negativeOption(b, release_artifact, af09_diagnostic, "skip-remote-zero", "Retain AP backing contents during reclaim"));
    const remote_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/remote_lifetime.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    options.addOption(bool, "skip_remote_discard", negativeOption(b, release_artifact, af09_diagnostic, "skip-remote-discard", "Retain old publisher transport during cleanup"));
    options.addOption(bool, "drop_remote_terminal", negativeOption(b, release_artifact, af09_diagnostic, "drop-remote-terminal", "Erase the AP terminal record during reclaim"));
    const kernel = b.addExecutable(.{
        .name = "aether",
        .use_llvm = true,
        .use_lld = true,
        .root_module = b.createModule(.{
            .root_source_file = b.path("kernel/main.zig"),
            .target = target,
            .optimize = if (visible_owner != null) .ReleaseSafe else .Debug,
            // Keep this diagnostic ISO within the existing build-file bound.
            .strip = native_zsh_terminfo or native_desktop or native_x11_probe,
            .code_model = .kernel,
            .red_zone = false,
            .stack_check = false,
            .stack_protector = false,
            .single_threaded = false,
            .pic = false,
            .unwind_tables = .none,
        }),
    });
    if (edu) kernel.root_module.addAssemblyFile(b.path("kernel/arch/x86_64/edu.S"));
    if (!edu and block_test == null and entropy_test == null and (backing_test == null or backing_alias)) kernel.root_module.addAssemblyFile(b.path("kernel/arch/x86_64/protection.S"));
    if (smp) kernel.root_module.addAssemblyFile(b.path("kernel/arch/x86_64/smp.S"));
    if (visible_owner) |path| {
        kernel.root_module.addAnonymousImport("peer.bin", .{ .root_source_file = .{ .cwd_relative = path } });
        const peer = b.addObject(.{
            .name = "visible-desktop",
            .use_llvm = true,
            .root_module = b.createModule(.{
                .root_source_file = b.path("kernel/visible_peer.zig"),
                .target = target,
                .optimize = .ReleaseSafe,
                .strip = true,
                .code_model = .kernel,
                .red_zone = false,
                .stack_check = false,
                .stack_protector = false,
                .single_threaded = false,
                .pic = false,
                .unwind_tables = .none,
            }),
        });
        const profile = b.addOptions();
        profile.addOption(bool, "interactive", interactive);
        profile.addOption(bool, "rescue_probe", rescue_probe);
        profile.addOption(bool, "network", desktop_network);
        profile.addOption(bool, "network_slate", network_slate);
        profile.addOption(bool, "restart", desktop_restart);
        const peer_options = b.createModule(.{ .root_source_file = b.path("kernel/visible_options.zig") });
        peer_options.addOptions("profile", profile);
        peer.root_module.addImport("build_options", peer_options);
        kernel.root_module.addObject(peer);
    }
    kernel.root_module.addOptions("build_options", options);
    if (rescue_set) |path| kernel.root_module.addAnonymousImport("native_rescue_set_archive", .{
        .root_source_file = .{ .cwd_relative = path },
    });
    kernel.entry = .{ .symbol_name = "_start" };
    kernel.setLinkerScript(b.path("kernel/arch/x86_64/linker.ld"));
    b.step("kernel-check", "Compile the selected kernel without install, image assembly or execution").dependOn(&kernel.step);
    if (installed != null) {
        b.step("installed-kernel", "Install only the pinned kernel without creating an image")
            .dependOn(&b.addInstallArtifact(kernel, .{}).step);
        return;
    }
    b.installArtifact(kernel);
    const user = b.addSystemCommand(&.{ "python3", "scripts/user.py" });
    const user_image = user.addOutputFileArg("protection.bin");
    user.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "bad-user-test", "Make the protection fixture exit unexpectedly")) "true" else "false");
    user.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "bad-ipc-test", "Make the receiver expect an incorrect message")) "true" else "false");
    user.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "bad-smp-ipc-test", "Corrupt the Rust cross-core expected result")) "true" else "false");
    user.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "bad-display-message", "Corrupt a publisher result for the Rust display consumer")) "true" else "false");
    user.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "bad-stream-generation", "Tag a replacement result with its old generation")) "true" else "false");
    // Track inputs explicitly for Zig's command cache.
    user.addFileInput(b.path("user/protection/main.rs"));
    user.addFileInput(b.path("user/protection/linker.ld"));
    user.addFileInput(b.path("scripts/user.py"));
    user.addFileInput(b.path("rust-toolchain.toml"));
    const display = b.addSystemCommand(&.{ "python3", "scripts/display.py" });
    const display_image = display.addOutputFileArg("display.bin");
    display.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "skip-display-draw", "Skip Rust rendering for negative screenshot testing")) "true" else "false");
    display.addFileInput(b.path("user/display/main.rs"));
    display.addFileInput(b.path("user/protection/linker.ld"));
    display.addFileInput(b.path("scripts/display.py"));
    display.addFileInput(b.path("rust-toolchain.toml"));
    const bad_lifecycle_abi = negativeOption(b, release_artifact, af09_diagnostic, "bad-lifecycle-abi", "Pack an unsupported supervisor ABI");
    const fail_supervisor = negativeOption(b, release_artifact, af09_diagnostic, "fail-lifecycle-supervisor", "Fault the lifecycle supervisor at entry");
    const lifecycle_image: std.Build.LazyPath = if (b.option([]const u8, "lifecycle-image", "Explicit externally authored lifecycle v1 envelope")) |path| blk: {
        if (bad_lifecycle_abi or fail_supervisor) @panic("external lifecycle image cannot use built-in client fault flags");
        break :blk .{ .cwd_relative = path };
    } else blk: {
        const client = b.addSystemCommand(&.{ "python3", "scripts/lifecycle.py", "build" });
        const output = client.addOutputFileArg("lifecycle.bin");
        client.addArg(if (bad_lifecycle_abi) "true" else "false");
        client.addArg(if (fail_supervisor) "true" else "false");
        client.addFileInput(b.path("user/lifecycle/main.rs"));
        client.addFileInput(b.path("user/protection/linker.ld"));
        client.addFileInput(b.path("scripts/lifecycle.py"));
        client.addFileInput(b.path("rust-toolchain.toml"));
        break :blk output;
    };
    const smp_supervisor = b.addSystemCommand(&.{ "python3", "scripts/smp_supervisor.py" });
    const smp_supervisor_image = smp_supervisor.addOutputFileArg("smp-supervisor.bin");
    smp_supervisor.addArg(if (negativeOption(b, release_artifact, af09_diagnostic, "fail-smp-supervisor", "Fault the separate SMP supervisor")) "true" else "false");
    smp_supervisor.addFileInput(b.path("user/smp_supervisor/main.rs"));
    smp_supervisor.addFileInput(b.path("user/protection/linker.ld"));
    smp_supervisor.addFileInput(b.path("scripts/smp_supervisor.py"));
    smp_supervisor.addFileInput(b.path("rust-toolchain.toml"));
    // Export the exact matching module set for explicit package transport.
    b.getInstallStep().dependOn(&b.addInstallFile(user_image, "boot/protection.bin").step);
    b.getInstallStep().dependOn(&b.addInstallFile(display_image, "boot/display.bin").step);
    b.getInstallStep().dependOn(&b.addInstallFile(lifecycle_image, "boot/lifecycle.bin").step);
    b.getInstallStep().dependOn(&b.addInstallFile(smp_supervisor_image, "boot/smp-supervisor.bin").step);
    const image = b.addSystemCommand(&.{ "python3", "scripts/image.py" });
    image.addArtifactArg(kernel);
    image.addArg(b.getInstallPath(.prefix, "aether.iso"));
    image.addFileArg(user_image);
    image.addFileArg(display_image);
    image.addFileArg(lifecycle_image);
    image.addFileArg(smp_supervisor_image);
    if (native_c_image) |path| image.addFileArg(.{ .cwd_relative = path });
    b.getInstallStep().dependOn(&image.step);

    for ([_][]const u8{ "run", "smoke" }) |mode| {
        const run = b.addSystemCommand(&.{ "python3", "scripts/emulator.py", mode });
        run.addArg(b.getInstallPath(.prefix, "aether.iso"));
        run.addArgs(&.{ "--cpus", if (smp) "2" else "1" });
        run.step.dependOn(&image.step);
        b.step(mode, if (std.mem.eql(u8, mode, "run")) "Boot graphical QEMU" else "Check boot with timeout and capture framebuffer").dependOn(&run.step);
    }
    const native_elf_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_elf.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    const tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/framebuffer.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    const byte_stream_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/byte_stream.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    const test_step = b.step("test", "Check kernel, smoke harness and pinned standards");
    // Standards are offline development inputs, never a sibling-tree dependency.
    for ([_][]const u8{ "experience", "standards", "distribution" }) |standard| {
        const check = b.addSystemCommand(&.{ "python3", b.fmt("docs/check-{s}.py", .{standard}) });
        test_step.dependOn(&check.step);
    }
    test_step.dependOn(&b.addRunArtifact(byte_stream_tests).step);
    test_step.dependOn(&b.addRunArtifact(tests).step);
    test_step.dependOn(&b.addRunArtifact(native_elf_tests).step);
    test_step.dependOn(&b.addRunArtifact(remote_tests).step);
    const queue_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/arch/x86_64/run_queue.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(queue_tests).step);
    const execution_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/arch/x86_64/native_execution.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(execution_tests).step);
    const cap_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/capability.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(cap_tests).step);
    const lifetime_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/lifetime.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(lifetime_tests).step);
    const mailbox_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/mailbox.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(mailbox_tests).step);
    const cross_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/cross_core.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(cross_tests).step);
    const display_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/display_grant.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(display_tests).step);
    const lifecycle_image_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/lifecycle_image.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(lifecycle_image_tests).step);
    const desktop_vm_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/desktop_vm_tests.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(desktop_vm_tests).step);
    const backing_geometry_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/arch/x86_64/backing_geometry.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(backing_geometry_tests).step);
    const backing_pool_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/arch/x86_64/backing_pool.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(backing_pool_tests).step);
    const memory_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_memory.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(memory_tests).step);
    const launch_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_launch.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(launch_tests).step);
    const app_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_app.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(app_tests).step);
    const fs_session_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_fs_session.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(fs_session_tests).step);
    const restart_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_fs_restart.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(restart_tests).step);
    const channel_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_channel.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(channel_tests).step);

    const observation_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_session_observation.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(observation_tests).step);

    const sustained_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_sustained.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(sustained_tests).step);

    const clock_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_clock.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(clock_tests).step);
    const rtc_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_rtc.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(rtc_tests).step);

    const wait_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_wait.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(wait_tests).step);
    const entropy_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/entropy_completion.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(entropy_tests).step);
    const native_entropy_tests = b.addTest(.{ .root_module = b.createModule(.{
        .root_source_file = b.path("kernel/native_entropy.zig"),
        .target = b.graph.host,
        .optimize = .Debug,
    }) });
    test_step.dependOn(&b.addRunArtifact(native_entropy_tests).step);
    const workflow = b.addSystemCommand(&.{ "python3", "scripts/check_workflow.py" });
    test_step.dependOn(&workflow.step);
    const harness = b.addSystemCommand(&.{ "python3", "-m", "unittest", "discover", "-s", "tests", "-v" });
    test_step.dependOn(&harness.step);
}

// Build-graph gate only; do not add this selection to the kernel runtime ABI.
fn negativeOption(b: *std.Build, release_artifact: bool, af09_diagnostic: bool, name: []const u8, description: []const u8) bool {
    const enabled = b.option(bool, name, description) orelse false;
    if (release_artifact and enabled) {
        std.debug.print("release artifact rejects negative-test option: {s}\n", .{name});
        @panic("release artifact contains a negative-test control");
    }
    if (af09_diagnostic and enabled) {
        std.debug.print("AF09 diagnostic rejects negative-test option: {s}\n", .{name});
        @panic("AF09 diagnostic contains an incompatible negative-test control");
    }
    return enabled;
}
