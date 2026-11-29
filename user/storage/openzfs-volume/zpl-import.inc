/* SPDX-License-Identifier: BSD-2-Clause */
/* Selected import only. The Rust Owner supplies held identities and phase/range
 * authority; original SA/ZAP transactions own disk effects and accounting. */
static int import_checked_node(aether_zpl_view *view, struct mutation_node *node)
{
    uint64_t uid = 0, gid = 0, count = 0, xattr = 0, project = 0;
    int bytes = 0;
    zfs_ace_hdr_t acl[3] = {0};
    sa_bulk_attr_t attrs[3];
    int n = 0;
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_UID], NULL, &uid, 8);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_GID], NULL, &gid, 8);
    SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_DACL_COUNT], NULL, &count, 8);
    int error = sa_bulk_lookup(node->handle, attrs, n);
    if (!error)
        error = sa_size(node->handle, view->attributes[ZPL_DACL_ACES], &bytes);
    if (!error && (count != 3 || bytes != (int)sizeof(acl)))
        error = EACCES;
    if (!error)
        error = sa_lookup(node->handle, view->attributes[ZPL_DACL_ACES], acl,
                          sizeof(acl));
    if (!error)
        error = import_acl_matches(node->node.mode, node->flags, uid, gid,
                                    count, bytes, acl);
    if (!error) {
        int found = sa_lookup(node->handle, view->attributes[ZPL_XATTR], &xattr, 8);
        if (found && found != ENOENT)
            error = found;
        else if (xattr)
            error = ENOTSUP;
    }
    if (!error) {
        int found = sa_lookup(node->handle, view->attributes[ZPL_PROJID], &project, 8);
        if (found && found != ENOENT)
            error = found;
        else if (project)
            error = ENOTSUP;
    }
    return error;
}

int aether_zpl_import_mode(aether_zpl_view *view, uint64_t object,
                           uint64_t generation, uint64_t permissions,
                           uint64_t seconds, uint64_t nanos,
                           aether_zpl_write_result *out)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    int error = mutation_input(view, seconds, nanos);
    if (!error && permissions != 0600 && permissions != 0644 &&
        permissions != 0700 && permissions != 0755)
        error = EINVAL;
    if (error)
        return error;
    aether_zpl_node observed;
    uint64_t parent;
    error = aether_zpl_load(view, object, &observed, &parent);
    if (error)
        return error;
    struct mutation_node node = {0};
    error = mutation_load(view, object, generation, S_ISDIR(observed.mode), &node);
    if (!error)
        error = import_checked_node(view, &node);
    zfs_ace_hdr_t acl[3];
    uint64_t mode = (observed.mode & S_IFMT) | permissions;
    if (!error)
        error = import_acl_prepare(mode, acl);
    if (error || mode == node.node.mode)
        goto done;
    dmu_tx_t *tx = dmu_tx_create(view->os);
    if (!tx) {
        error = ENOMEM;
        goto done;
    }
    dmu_tx_hold_sa(tx, node.handle, B_FALSE);
    error = mutation_begin(tx, out);
    if (error)
        goto done;
    error = mutation_bind(tx, out);
    if (!error) {
        uint64_t time[2] = {seconds, nanos}, count = 3;
        uint64_t flags = node.flags | ZFS_ARCHIVE | ZFS_AV_MODIFIED;
        sa_bulk_attr_t attrs[5];
        int n = 0;
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_MODE], NULL, &mode, 8);
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_FLAGS], NULL, &flags, 8);
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_CTIME], NULL, time, 16);
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_DACL_COUNT], NULL, &count, 8);
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_DACL_ACES], NULL, acl,
                         sizeof(acl));
        error = sa_bulk_update(node.handle, attrs, n, tx);
    }
    error = mutation_finish(view, tx, error, out);
done:
    mutation_release(&node);
    return error;
}

/* The admitted path is at most255 bytes. A corrupt parent chain must not turn
 * into unbounded backend work;128 non-root components already fill that path. */
static int import_ancestry(aether_zpl_view *view, uint64_t directory,
                           uint64_t moving)
{
    for (unsigned depth = 0; depth <= 128; ++depth) {
        if (directory == moving)
            return EINVAL;
        aether_zpl_node node;
        uint64_t parent;
        int error = aether_zpl_load(view, directory, &node, &parent);
        if (error)
            return error;
        if (!S_ISDIR(node.mode))
            return ENOTDIR;
        if (directory == view->root.object)
            return node.generation == view->root.generation && parent == directory
                       ? 0 : EIO;
        if (parent == directory)
            return EIO;
        directory = parent;
    }
    return ELOOP;
}

int aether_zpl_import_rename(aether_zpl_view *view, uint64_t from_directory,
    uint64_t from_generation, const unsigned char *from, size_t from_length,
    uint64_t to_directory, uint64_t to_generation, const unsigned char *to,
    size_t to_length, uint64_t object, uint64_t generation, int directory,
    uint64_t seconds, uint64_t nanos, aether_zpl_write_result *out)
{
    if (!out)
        return EINVAL;
    memset(out, 0, sizeof(*out));
    char source[256], destination[256];
    int error = mutation_input(view, seconds, nanos);
    if (!error)
        error = mutation_name(from, from_length, source);
    if (!error)
        error = mutation_name(to, to_length, destination);
    if (!error && (directory < 0 || directory > 1 || object == view->root.object ||
                   object == from_directory || object == to_directory ||
                   (from_directory == to_directory && from_generation != to_generation)))
        error = EINVAL;
    if (error)
        return error;
    int cross = from_directory != to_directory;
    struct mutation_node parent = {0}, other = {0}, child = {0};
    struct mutation_node *target = cross ? &other : &parent;
    error = mutation_load(view, from_directory, from_generation, 1, &parent);
    if (!error)
        error = import_checked_node(view, &parent);
    if (!error && cross)
        error = mutation_load(view, to_directory, to_generation, 1, &other);
    if (!error && cross)
        error = import_checked_node(view, &other);
    uint64_t entry = 0;
    if (!error)
        error = zap_lookup(view->os, from_directory, source, 8, 1, &entry);
    if (!error && (((entry >> 48) & 0xfff) || ZFS_DIRENT_OBJ(entry) != object ||
                   ZFS_DIRENT_TYPE(entry) != IFTODT(directory ? S_IFDIR : S_IFREG)))
        error = ESTALE;
    if (!error)
        error = mutation_load(view, object, generation, directory, &child);
    if (!error && child.parent != from_directory)
        error = EIO;
    if (!error)
        error = import_checked_node(view, &child);
    if (!error && directory)
        error = import_ancestry(view, to_directory, object);
    if (error || (!cross && !strcmp(source, destination)))
        goto done;
    if (parent.node.size < 3 || (cross && target->node.size >= 4098) ||
        (cross && directory && (parent.links < 3 || target->links == UINT64_MAX))) {
        error = EOVERFLOW;
        goto done;
    }
    error = mutation_absent(view, to_directory, destination);
    if (error)
        goto done;
    dmu_tx_t *tx = dmu_tx_create(view->os);
    if (!tx) {
        error = ENOMEM;
        goto done;
    }
    dmu_tx_hold_zap(tx, to_directory, B_TRUE, destination);
    dmu_tx_hold_zap(tx, from_directory, B_FALSE, source);
    dmu_tx_hold_sa(tx, parent.handle, B_FALSE);
    if (cross)
        dmu_tx_hold_sa(tx, target->handle, B_FALSE);
    dmu_tx_hold_sa(tx, child.handle, B_FALSE);
    error = mutation_begin(tx, out);
    if (error)
        goto done;
    error = mutation_bind(tx, out);
    if (!error)
        error = zap_add(view->os, to_directory, destination, 8, 1, &entry, tx);
    if (!error)
        error = zap_remove(view->os, from_directory, source, tx);
    if (!error) {
        uint64_t time[2] = {seconds, nanos};
        uint64_t flags = child.flags | ZFS_ARCHIVE | ZFS_AV_MODIFIED;
        sa_bulk_attr_t attrs[3];
        int n = 0;
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_PARENT], NULL, &to_directory, 8);
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_CTIME], NULL, time, 16);
        SA_ADD_BULK_ATTR(attrs, n, view->attributes[ZPL_FLAGS], NULL, &flags, 8);
        error = sa_bulk_update(child.handle, attrs, n, tx);
    }
    if (!error && cross && directory) {
        uint64_t links = parent.links - 1;
        error = sa_update(parent.handle, view->attributes[ZPL_LINKS], &links, 8, tx);
        links = target->links + 1;
        if (!error)
            error = sa_update(target->handle, view->attributes[ZPL_LINKS], &links, 8, tx);
    }
    if (!error)
        error = mutation_parent(view, &parent, parent.node.size - cross, seconds, nanos, tx);
    if (!error && cross)
        error = mutation_parent(view, target, target->node.size + 1, seconds, nanos, tx);
    error = mutation_finish(view, tx, error, out);
done:
    mutation_release(&child);
    mutation_release(&other);
    mutation_release(&parent);
    return error;
}
