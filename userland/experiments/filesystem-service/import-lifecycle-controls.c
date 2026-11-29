/* SPDX-License-Identifier: BSD-2-Clause */
/* Reuse existing typed leaf substitutions; execute both actual generated C
 * bodies with an import-specific callback. This is not real pool execution. */
#define main retained_legacy_fixture_main
#define aether_fs_home_launch_serve retained_legacy_fixture_callback
#include "home-native-lifecycle-tests.c"
#undef aether_fs_home_launch_serve
#undef main

int aether_fs_home_launch_serve(void *spa,
                               struct aether_fs_home_launch_state *out)
{
    if (spa != &pool) abort();
    ++callback;
    struct aether_fs_home_result *h = &out->home;
    h->flags = 63;
    h->mutation_attempts = 1;
    h->service.ready = 1;
    h->service.requests = AETHER_FS_HOME_REQUEST_LIMIT;
    h->service.state = 2;
    h->service.txg = 800;
    if (selected == 1) {
        h->service.state = 1;
        h->service.stop = 5;
        h->service.error = -5;
    } else if (selected == 2) {
        h->service.state = 3;
        h->service.txg = 0;
        h->service.stop = 5;
        h->service.error = -5;
    } else if (selected == 3) {
        h->service.stop = 2;
        h->service.error = -32;
    } else if (selected == 4) {
        h->service.state = 99;
    } else if (selected == 5) {
        /* A handled denial leaves a clean loop and known zero progress. */
        h->mutation_attempts = 0;
        h->service.state = h->service.txg = 0;
    } else if (selected == 6) {
        /* Unhandled known pre-effect refusal still has no confirmed session. */
        h->service.state = h->service.txg = 0;
        h->service.stop = 5;
        h->service.error = -13;
    } else if (selected == 7) {
        h->service.requests = AETHER_FS_HOME_REQUEST_LIMIT + 1;
    } else if (selected == 8) {
        h->service.requests = AETHER_FS_HOME_REQUEST_LIMIT - 1;
        h->service.stop = 3;
    }
    callback_result = *h;
    return selected == 6 ? EACCES : selected >= 1 && selected <= 3 ? EIO : 0;
}

int main(int argc, char **argv)
{
    if (argc != 2) return 64;
    selected = (unsigned)strtoul(argv[1], NULL, 10);
    if (selected > 8) return 64;
    struct aether_fs_home_launch_state out = {
        .version = 1, .bytes = 384, .reader = 1, .writer = 2,
        .home = {.version = 1, .bytes = 320}};
    int result = aether_fs_home_engine_run(1, &out);
    if (callback != 1 || memcmp(&out.home, &callback_result, sizeof(out.home)))
        return 1;
    if ((selected >= 1 && selected <= 4) || selected >= 6) {
        int expected = selected == 6 ? EACCES : selected == 4 || selected >= 7 ? EPROTO : EIO;
        if (result != expected || out.engine_error != expected || closed ||
            exported || ordered || stopped || block_closed || utc_closed ||
            runtime_finished || (out.phases & (AETHER_FS_SPA_CLOSED |
                AETHER_FS_EXPORTED | AETHER_FS_KERNEL_STOPPED |
                AETHER_FS_HELPERS_JOINED | AETHER_FS_BLOCK_CLOSED |
                AETHER_FS_UTC_CLOSED | AETHER_FS_RUNTIME_STOPPED))) return 2;
    } else if (result || out.engine_error || closed != 1 || exported != 1 ||
               ordered != 1 || stopped != 1 || block_closed != 1 ||
               utc_closed != 1 || runtime_finished != 1 ||
               out.phases != AETHER_FS_FINISHED) return 3;
    struct aether_fs_home_launch_state again = {.version = 1, .bytes = 384};
    if (aether_fs_home_engine_run(1, &again) != EALREADY || callback != 1)
        return 4;
    printf("IMPORT_LIFECYCLE_CASE_%u_PASS\n", selected);
    return 0;
}
