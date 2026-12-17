/* zpipe.c: example of proper use of zlib's inflate() and deflate()
   Not copyrighted -- provided to the public domain
   Version 1.5  11 February 2026  Mark Adler */

/* Aether port: inflate-only, 1024-byte buffers, explicit allocators,
   checked I/O and trailing-data refusal. See LICENSE for library terms. */
#include <stdio.h>
#include <string.h>
#include "zutil.h"
#define CHUNK 1024

static void *alloc(void *opaque, unsigned n, unsigned size)
{
    (void)opaque;
    return calloc(n, size);
}

static void release(void *opaque, void *memory)
{
    (void)opaque;
    free(memory);
}

int inf(FILE *source, FILE *dest)
{
    int ret;
    unsigned have;
    z_stream strm;
    unsigned char in[CHUNK];
    unsigned char out[CHUNK];

    /* allocate inflate state */
    strm.zalloc = alloc;
    strm.zfree = release;
    strm.opaque = Z_NULL;
    strm.avail_in = 0;
    strm.next_in = Z_NULL;
    ret = inflateInit(&strm);
    if (ret != Z_OK)
        return ret;

    /* decompress until deflate stream ends or end of file */
    do {
        strm.avail_in = fread(in, 1, CHUNK, source);
        if (ferror(source)) {
            (void)inflateEnd(&strm);
            return Z_ERRNO;
        }
        if (strm.avail_in == 0)
            break;
        strm.next_in = in;

        /* run inflate() on input until output buffer not full */
        do {
            strm.avail_out = CHUNK;
            strm.next_out = out;
            ret = inflate(&strm, Z_NO_FLUSH);
            if (ret == Z_STREAM_ERROR) {
                (void)inflateEnd(&strm);
                return ret;
            }  /* state not clobbered */
            switch (ret) {
            case Z_NEED_DICT:
                ret = Z_DATA_ERROR;     /* and fall through */
            case Z_DATA_ERROR:
            case Z_MEM_ERROR:
                (void)inflateEnd(&strm);
                return ret;
            }
            have = CHUNK - strm.avail_out;
            if (fwrite(out, 1, have, dest) != have || ferror(dest)) {
                (void)inflateEnd(&strm);
                return Z_ERRNO;
            }
        } while (strm.avail_out == 0);

        /* done when inflate() says it's done */
    } while (ret != Z_STREAM_END);

    /* clean up and return */
    (void)inflateEnd(&strm);
    return ret == Z_STREAM_END && !strm.avail_in &&
           fgetc(source) == EOF && !ferror(source) ? Z_OK : Z_DATA_ERROR;
}

int main(int argc, char **argv)
{
    if (argc != 2 || strcmp(argv[1], "-d")) {
        fputs("usage: zpipe -d < input > output\n", stderr);
        return 2;
    }
    int status = inf(stdin, stdout);
    if (fflush(stdout)) status = Z_ERRNO;
    if (status != Z_OK) {
        fputs("zpipe: invalid input or I/O failure\n", stderr);
        return 1;
    }
    return 0;
}
