/* SPDX-License-Identifier: BSD-2-Clause */
/* A read-only flat USTAR mount for this diskless service. */
struct file {
    const u8 *data;
    u64 size;
};
static int octal(const u8 *field, unsigned digits, u64 *value)
{
    *value = 0;
    for (unsigned i = 0; i < digits; ++i) {
        if (field[i] < '0' || field[i] > '7')
            return 0;
        *value = *value * 8 + field[i] - '0';
    }
    return field[digits] == 0;
}
static int lookup(const u8 *bytes, u64 size, const u8 *name, u64 n,
                  struct file *out)
{
    struct file found = {0};
    *out = found;
    if (!n || n >= 100 || size % 512)
        return 0;
    for (u64 i = 0; i < n; ++i)
        if (!name[i] || name[i] == '/')
            return 0;
    while (size >= 1024) {
        if (!bytes[0]) {
            for (u64 i = 0; i < size; ++i)
                if (bytes[i])
                    return 0;
            *out = found;
            return found.data != 0;
        }
        u64 mode, length, checksum, sum = 0;
        if (bytes[156] != '0' || bytes[345] || !octal(bytes + 100, 7, &mode) ||
            !octal(bytes + 124, 11, &length) ||
            !octal(bytes + 148, 6, &checksum) || length > size - 512)
            return 0;
        for (unsigned i = 0; i < 8; ++i)
            if (bytes[257 + i] != (u8) "ustar\00000"[i])
                return 0;
        for (unsigned i = 0; i < 512; ++i)
            sum += i >= 148 && i < 156 ? 32 : bytes[i];
        if (sum != checksum)
            return 0;
        u64 matched = 0;
        while (matched < n && bytes[matched] == name[matched])
            ++matched;
        if (matched == n && !bytes[n]) {
            if (found.data || mode != 0555 || !length)
                return 0;
            found = (struct file){bytes + 512, length};
        }
        u64 step = 512 + ((length + 511) & ~511UL);
        bytes += step;
        size -= step;
    }
    return 0;
}
