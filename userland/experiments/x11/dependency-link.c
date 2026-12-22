/* SPDX-License-Identifier: BSD-2-Clause */
#include <pixman.h>
#include <X11/fonts/fontmisc.h>
#include <X11/fonts/fontstruct.h>
#include <X11/fonts/libxfont2.h>
#include <X11/fonts/fontenc.h>
#include <zlib.h>

static _Thread_local volatile unsigned tls_word = 17;
static int (*volatile font_init)(xfont2_client_funcs_rec const *) = xfont2_init;
static FontEncPtr (*volatile encoding)(const char *,
                                       const char *) = FontEncFind;
static pixman_image_t *(*volatile image)(pixman_format_code_t, int, int,
                                         uint32_t *,
                                         int) = pixman_image_create_bits;
static int (*volatile compress_bytes)(Bytef *, uLongf *, const Bytef *,
                                      uLong) = compress;
int main(void)
{
    return tls_word != 17 || font_init == 0 || encoding == 0 || image == 0 ||
           compress_bytes == 0;
}
long __aether_io(unsigned long op, unsigned long a, unsigned long b,
                 unsigned long c)
{
    (void)op;
    (void)a;
    (void)b;
    (void)c;
    return -38;
}
