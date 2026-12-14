/* SPDX-License-Identifier: BSD-2-Clause */
/* Appended to the pinned filesystem engine's private startup helpers.
 * A failed operation terminates the domain. Never retry or attempt a second
 * export after partial progress. The launch owner must reconcile the disk. */
extern int aether_root_pool(uint64_t *, uint64_t *);
extern int aether_engine_utc_start(int, int);
extern void aether_pool_failure_site(unsigned);

#if defined(AETHER_ROOT_SETTINGS) && defined(AETHER_ROOT_GUID)
static int root_settings_output(void)
{
    extern int aether_install_settings_read(unsigned char *, size_t);
    unsigned char settings[80];
    if (aether_install_settings_read(settings, sizeof(settings)))
        return 108;
    for (size_t offset = 0; offset < sizeof(settings); offset += 16)
        if (write(1, settings + offset, 16) != 16)
            return 109;
    return 0;
}
#endif

int main(void)
{
    const uint64_t grant = 0xf101;
#ifdef AETHER_ROOT_GUID
    const int mode = 1; /* SPA_MODE_READ */
#ifdef AETHER_ROOT_SETTINGS
    const unsigned char tag = 'H';
#elif defined(AETHER_ROOT_INSTALL)
    const unsigned char tag = 'K';
#else
    const unsigned char tag = 'V';
#endif
#else
    const int mode = 3; /* SPA_MODE_READ | SPA_MODE_WRITE */
#ifdef AETHER_ROOT_SETTINGS
    const unsigned char tag = 'S';
#elif defined(AETHER_ROOT_INSTALL)
    const unsigned char tag = 'P';
#else
    const unsigned char tag = 'C';
#endif
#endif
    if (consumed || owner_tls != 17)
        return 101;
    consumed = 1;
    if (aether_runtime_init() || aether_runtime_live() != 1 ||
        aether_runtime_admissions() != 1 || aether_zfs_startup_bind(&startup_fixture))
        return 102;
    engine_observe('B');
    struct aether_volume volume;
    if (bind_volume(grant) || aether_volume_bind(grant, &volume) ||
        volume.sectors != 520192 || volume.rights != (mode == 1 ? 1U : 7U))
        return 103;
    if (aether_engine_utc_start(AETHER_UTC_Q35_RTC_UNAUTHENTICATED, 0))
        return 104;
    engine_observe('T');
#ifdef AETHER_ROOT_INSTALL
    /* One CPU needs no randomized choice between eviction sublists.
     * Configure upstream before ARC, dbuf and metaslab initialization.
     * Pool identity and salt draws still use the normal entropy grant. */
    extern unsigned int zfs_multilist_num_sublists;
    zfs_multilist_num_sublists = 1;
#endif
    kernel_init(mode);
    aether_zpl_accounting_init();
    if (aether_pool_prepare())
        return 105;
    engine_observe('I');
    uint64_t pool = 0, leaf = 0;
    int error = 0;
#ifdef AETHER_ROOT_INSTALL
    extern int aether_install_validate(void);
    error = aether_install_validate();
#endif
    if (!error)
        error = aether_root_pool(&pool, &leaf);
    if (error || !pool || !leaf || pool == leaf) {
        aether_pool_failure_site('E');
        for (unsigned i = 0; i < 4; ++i)
            aether_pool_failure_site(((unsigned)error >> (8 * i)) & 255);
        return 106;
    }
    engine_observe(tag);
    for (unsigned i = 0; i < 8; ++i)
        engine_observe((pool >> (8 * i)) & 255);
    for (unsigned i = 0; i < 8; ++i)
        engine_observe((leaf >> (8 * i)) & 255);
    kernel_fini();
    if (wait_helpers() || close_volume(grant) || aether_utc_close() ||
        engine_finish() || aether_runtime_live() || owner_tls != 17)
        return 107;
    engine_observe('R');
#if defined(AETHER_ROOT_SETTINGS) && defined(AETHER_ROOT_GUID)
    int settings_error = root_settings_output();
    if (settings_error)
        return settings_error;
#endif
    return 0;
}
