# SPDX-License-Identifier: BSD-2-Clause
"""Adapt FVWM's module lifecycle in a disposable pinned build."""
import hashlib
from pathlib import Path
import runpy
import sys

SOURCE = "9a13b618443a6a34c4cb8a83403140a6f35e2acc6c6c23158b5e6e0ade3f86db"


def adapt(root):
    path = root / "fvwm/module_list.c"
    data = path.read_bytes()
    if path.is_symlink() or hashlib.sha256(data).hexdigest() != SOURCE:
        raise ValueError("unexpected Desktop module launcher")
    text = data.decode()
    start = text.index("/* These arrays remain owned")
    end = text.index("fmodule *executeModuleDesperate", start)
    # Keep the real parent registration path and the upstream event queues.
    parent = text[text.index("/* Preserve legacy default delivery", start):
                  text.index("\n\t}\n\telse if (val == 0)", start)]
    path.write_text(text[:start] + """
extern int aether_module_launch(void) __attribute__((weak));
static fmodule *do_execute_module(
    F_CMD_ARGS, Bool desperate, Bool do_listen_only)
{
    char *name = NULL;
    char *extra = NULL;
    fmodule *module;
    if (desperate || do_listen_only || !action || exc->w.fw)
        return NULL;
    action = GetNextToken(action, &name);
    if (!name)
        return NULL;
    if (action)
        GetNextToken(action, &extra);
    if (strcmp(name, "FvwmMFL") != 0 || extra ||
        fvwmlib_max_fd <= 15 || !aether_module_launch || aether_module_launch() != 1) {
        free(name);
        free(extra);
        return NULL;
    }
    module = module_create();
    MOD_NAME(module) = name;
    MOD_READFD(module) = 14;
    MOD_WRITEFD(module) = 15;
    """ + parent + """
    return module;
}

""" + text[end:])


def patch_source(root):
    """Optional --module-patcher for the live replacement profile only."""
    base = Path(__file__).resolve().parents[1] / "go-runtime/mfl/standalone"
    for name, digest in (
        ("patch.py", "6e3ea304c46cff7d89863bbe4b5e572b0b9c994f28a62dfc80aaea6e6c8a423d"),
        ("source.json", "d9a787ddba232167638a2e57330288fc68146bc7525c12566eedc7b3e7c95c95"),
    ):
        if hashlib.sha256((base / name).read_bytes()).hexdigest() != digest:
            raise ValueError("changed standalone module adapter")
    runpy.run_path(str(base / "patch.py"))["patch_source"](root)
    # Request a new snapshot via the ordinary FVWM protocol. Never pass a
    # command supplied by the read-only client through to the manager.
    mfl = root / "modules/FvwmMFL/FvwmMFL.c"
    data = mfl.read_text()
    anchor = 'if (command[0] == \'\\0\' || client_set_interest(c, command))'
    if data.count(anchor) != 1:
        raise ValueError("unexpected subscription path")
    mfl.write_text(data.replace(anchor, """
        if (c->read_only && strcmp(command, "set window_name") == 0) {
            if (!client_set_interest(c, command) ||
                !mfl_queue_command(bufferevent_get_output(fc.output), "Send_WindowList"))
                err(1, "Cannot subscribe to window names");
            continue;
        }
        """ + anchor))

    events = root / "fvwm/events.c"
    if hashlib.sha256(events.read_bytes()).hexdigest() != (
            "39ff4a67e7f7f38824f6b08fac1921bd0c8cc8ba1803a01fc016459bf15c5c40"):
        raise ValueError("unexpected event loop")
    anchor = "size_t index = 0;\n\n\t*readiness = (events_readiness){0};"
    data = events.read_text()
    if data.count(anchor) != 1:
        raise ValueError("unexpected readiness boundary")
    events.write_text(data.replace(anchor, anchor + """
    extern Bool aether_module_refresh(void);
    if (!aether_module_refresh())
        return False;"""))

    path = root / "fvwm/module_list.c"
    data = path.read_text()
    start = data.index("    module = module_create();")
    end = data.index("fmodule *executeModuleDesperate", start)
    # Use the exact same nonblocking setup, masks and module registration.
    registration = data[start:end]
    entry = data.index("static fmodule *do_execute_module(")
    path.write_text(data[:entry] + """
static fmodule *aether_register(char *name)
{
    fmodule *module;
""" + registration + """
extern int desktop_exchange(unsigned char frame[32]) __attribute__((weak));
Bool aether_module_refresh(void);
Bool aether_module_refresh(void)
{
    fmodule_list_itr it;
    fmodule *old;
    unsigned char frame[32] = {26};
    module_list_itr_init(&it);
    old = module_list_itr_next(&it);
    if (!old)
        return True;
    module_list_itr_finish(&it);
    if (old->xinputRefs || old->xactiveInputs)
        return True;
    if (!desktop_exchange || desktop_exchange(frame) || frame[0] || frame[1] > 1 ||
        memcmp(frame + 2, (unsigned char[30]){0}, 30))
        return False;
    if (!frame[1])
        return True;
    /* The descriptor numbers identify the owner's private adapter. Transfer
       them only outside a readiness snapshot. Retire all old packet offsets,
       buffered commands and event masks with the old module record. */
    MOD_READFD(old) = MOD_WRITEFD(old) = -1;
    module_kill(old);
    module_cleanup();
    return aether_register(fxstrdup("FvwmMFL")) != NULL;
}
""" + data[entry:start].replace("    fmodule *module;\n", "") +
                    "    return aether_register(name);\n}\n\n" + data[end:])


if __name__ == "__main__":
    adapt(Path(sys.argv[1]))
