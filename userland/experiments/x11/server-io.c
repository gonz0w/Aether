/* SPDX-License-Identifier: BSD-2-Clause */
/* Link-only build. Session descriptor ownership is not installed. */
static _Thread_local volatile unsigned tls_word = 17;
long __aether_io(unsigned long op, unsigned long a, unsigned long b,
                 unsigned long c)
{
    (void)op;
    (void)a;
    (void)b;
    (void)c;
    return tls_word == 17 ? -38 : -5;
}
