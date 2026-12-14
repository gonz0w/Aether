/* SPDX-License-Identifier: BSD-2-Clause */
/* Compiled only into the single-use root operation. Serialized caller, no
 * path input. The borrowed chunk remains immutable until the next decode. */
#include <sys/sha2.h>
#ifndef AETHER_INSTALLED_SERVICE
#include <zlib.h>
#endif

struct base_file {
    unsigned bytes, first;
    unsigned char digest[32];
};
#include "base-index.inc"

#ifndef AETHER_INSTALLED_SERVICE
__asm__(".pushsection .rodata.base,\"a\",@progbits\n"
        ".global base_blob\nbase_blob:\n.incbin \"base.z\"\n.popsection\n");

static unsigned char base_buffer[128 * 1024];
#endif

static size_t base_size(unsigned index)
{
    return index < sizeof(base_files) / sizeof(base_files[0]) ? base_files[index].bytes : 0;
}

#ifndef AETHER_INSTALLED_SERVICE
static int base_chunk(unsigned index, size_t offset,
                      const unsigned char **data, size_t *length)
{
    if (offset >= base_size(index) || offset % sizeof(base_buffer))
        return EINVAL;
    size_t part = base_files[index].first + offset / sizeof(base_buffer);
    if (part >= sizeof(base_offsets) / sizeof(*base_offsets) - 1)
        return EINVAL;
    unsigned start = base_offsets[part], end = base_offsets[part + 1];
    if (start >= end || end > sizeof(base_blob))
        return EINVAL;
    uLong input = end - start;
    uLongf output = sizeof(base_buffer);
    size_t want = base_size(index) - offset;
    if (want > sizeof(base_buffer))
        want = sizeof(base_buffer);
    if (uncompress2(base_buffer, &output, base_blob + start, &input) != Z_OK ||
        input != end - start || output != want)
        return EIO;
    *data = base_buffer;
    *length = want;
    return 0;
}
#endif

/* Verify every expanded file against the sealed build before spa_create. */
int aether_install_validate(void)
{
    const unsigned files = sizeof(base_files) / sizeof(base_files[0]);
#ifdef AETHER_ROOT_SETTINGS
    if (files != 6 || base_size(4) != 80)
        return EINVAL;
#else
    if (files != 5)
        return EINVAL;
#endif
    size_t remaining = 8 * 1024 * 1024;
    for (unsigned i = 0; i < files; ++i) {
        if (!base_size(i) || base_size(i) > remaining || (i + 1 == files && base_size(i) > 4096))
            return EFBIG;
        remaining -= base_size(i);
#ifdef AETHER_INSTALLED_SERVICE
        if (base_files[i].first)
            return EINVAL;
#else
        SHA2_CTX ctx;
        SHA2Init(SHA256, &ctx);
        for (size_t offset = 0; offset < base_size(i);) {
            const unsigned char *bytes;
            size_t count;
            int error = base_chunk(i, offset, &bytes, &count);
            if (error)
                return error;
            SHA2Update(&ctx, bytes, count);
            offset += count;
        }
        unsigned char digest[32];
        SHA2Final(digest, &ctx);
        if (memcmp(digest, base_files[i].digest, sizeof(digest)))
            return EIO;
#endif
    }
    return 0;
}
