/* SPDX-License-Identifier: BSD-2-Clause */
/* Fixed ALP1 observation through the independent read-only OpenZFS view. */
static int development_lookup(aether_zpl_view *view, aether_zpl_node parent,
                              const char *name, aether_zpl_node *node)
{
    return aether_zpl_lookup(view, parent.object, parent.generation,
                             (const unsigned char *)name, strlen(name), node);
}
static int development_absent(aether_zpl_view *view, aether_zpl_node parent,
                              const char *name)
{
    aether_zpl_node node = {0};
    int error = development_lookup(view, parent, name, &node);
    return error == ENOENT ? 0 : error ? error : EEXIST;
}
static int development_metadata(aether_zpl_view *view, aether_zpl_node parent,
                                aether_zpl_node node, struct removal_reader *w)
{
    int error = home_metadata_read(view, node.object, &w->home.metadata);
    struct home_metadata *m = &w->home.metadata;
    if (!error &&
        (m->parent != parent.object || m->generation != node.generation ||
         m->mode != node.mode || m->size != node.size || m->uid != 1000 ||
         m->gid != 1000 || (S_ISREG(node.mode) && m->links != 1)))
        error = EIO;
    return error;
}
static int development_record(aether_zpl_view *view, aether_zpl_node parent,
                              const char *physical, const char *name,
                              struct removal_reader *w, SHA2_CTX *projection)
{
    aether_zpl_node node = {0};
    int error = development_lookup(view, parent, physical, &node);
    if (!error)
        error = development_metadata(view, parent, node, w);
    if (!error && (!S_ISREG(node.mode) || node.size < 89 || node.size > 65600))
        error = EIO;
    unsigned char header[64] = {0};
    size_t count = 0;
    if (!error)
        error = aether_zpl_read(view, node.object, node.generation, 0, header,
                                64, &count);
    size_t name_size = strlen(name);
    uint64_t length = 0;
    if (!error) {
        for (unsigned i = 0; i < 4; ++i)
            length |= (uint64_t)header[28 + i] << (8 * i);
        if (count != 64 || memcmp(header, "ALP1", 4) ||
            memcmp(header + 4, name, name_size) || length < 25 ||
            length > 65536 || node.size != 64 + length)
            error = EIO;
        for (size_t i = 4 + name_size; i < 28; ++i)
            if (header[i])
                error = EIO;
    }
    SHA2_CTX record;
    SHA2Init(SHA256, &record);
    if (!error) {
        SHA2Update(&record, header, 32);
        for (uint64_t offset = 0; !error && offset < length;) {
            size_t wanted =
                length - offset < 4096 ? (size_t)(length - offset) : 4096;
            error =
                aether_zpl_read(view, node.object, node.generation, 64 + offset,
                                w->hash_buffer, wanted, &count);
            if (!error && (count != wanted ||
                           (!offset && memcmp(w->hash_buffer, "AETC0003", 8))))
                error = EIO;
            if (!error)
                SHA2Update(&record, w->hash_buffer, wanted);
            offset += wanted;
        }
    }
    unsigned char digest[32];
    SHA2Final(digest, &record);
    if (!error && memcmp(digest, header + 32, 32))
        error = EIO;
    if (!error)
        error = reader_hash(view, node, w->hash_buffer, NULL, projection);
    return error;
}
int aether_package_removal_readback(
    spa_t *spa, struct aether_package_removal_observation *out)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    if (!spa || spa_writeable(spa) || REMOVAL_CHECKPOINT > 2)
        return EROFS;
    struct removal_reader *w = kmem_zalloc(sizeof(*w), KM_NOSLEEP);
    if (!w)
        return ENOMEM;
    aether_zpl_view *view = NULL;
    aether_zpl_node root = {0}, package = {0}, home = {0};
    int error = aether_zpl_open(spa, "testpool_zstd/x86_64", &view);
    if (!error)
        error = aether_zpl_root(view, &root);
    if (!error)
        error = development_lookup(view, root, "pkg", &package);
    if (!error)
        error = development_lookup(view, root, "home", &home);
    if (!error && (!S_ISDIR(package.mode) || !S_ISDIR(home.mode) ||
                   package.object == home.object ||
                   package.object == root.object || home.object == root.object))
        error = EIO;
    SHA2Init(SHA256, &w->preserved);
    unsigned char identity[32] = {0};
    if (!error) {
        reader_put(identity, spa_guid(spa));
        reader_put(identity + 8, dmu_objset_fsid_guid(view->os));
        reader_put(identity + 16, root.object);
        reader_put(identity + 24, root.generation);
        home_hash_blob(&w->preserved, identity, sizeof(identity));
    }
    const char *const absent[] = {"stage-freq", "stage-bc", "purge-bc"};
    for (unsigned i = 0; !error && i < 3; ++i)
        error = development_absent(view, package, absent[i]);
    if (!error && REMOVAL_CHECKPOINT != 0)
        error = development_absent(view, package, "local-freq");
    if (!error && REMOVAL_CHECKPOINT != 1)
        error = development_absent(view, package, "purge-freq");
    /* Check the target in both projections. The tools projection binds its
     * complete immutable record across withdrawal, excluding rename metadata.
     */
    SHA2Init(SHA256, &w->observed);
    if (!error && REMOVAL_CHECKPOINT < 2)
        error = development_record(
            view, package, REMOVAL_CHECKPOINT ? "purge-freq" : "local-freq",
            "freq", w, REMOVAL_TOOLS ? &w->preserved : &w->observed);
    if (!error)
        error =
            development_record(view, package, "local-bc", "bc", w,
                               REMOVAL_TOOLS ? &w->observed : &w->preserved);
    const char *const files[] = {"input", "freq.c"};
    for (unsigned i = 0; !error && i < 2; ++i) {
        aether_zpl_node node = {0};
        error = development_lookup(view, home, files[i], &node);
        if (!error)
            error = development_metadata(view, home, node, w);
        if (!error)
            error = reader_hash(view, node, w->hash_buffer, NULL,
                                REMOVAL_TOOLS ? &w->observed : &w->preserved);
    }
    struct aether_package_removal_observation result = {0};
    if (!error) {
        memcpy(result.identity, identity, 32);
        SHA2Final(result.observed, &w->observed);
        SHA2Final(result.preserved, &w->preserved);
    }
    aether_zpl_close(&view);
    if (view)
        error = EIO;
    if (!error)
        *out = result;
    memset(w, 0, sizeof(*w));
    kmem_free(w, sizeof(*w));
    return error;
}
