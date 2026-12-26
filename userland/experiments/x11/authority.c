// SPDX-License-Identifier: BSD-2-Clause
/* Link witness only. Synthetic input is never installed as session data. */
#include <X11/Xauth.h>
#include <string.h>

static _Thread_local volatile unsigned checked = 17;

int main(void)
{
    if (checked != 17)
        return 2;
    checked = 0;
    unsigned char bytes[] = {
        1, 0, 0, 0, 0, 2, '7', '7', 0, 1, 'X', 0, 2, 'a', 'b'
    };
    FILE *file = fmemopen(bytes, sizeof bytes, "rb");
    if (!file)
        return 1;
    Xauth *auth = XauReadAuth(file);
    if (auth) {
        checked = auth->family == FamilyLocal && auth->address_length == 0 &&
            auth->number_length == 2 && !memcmp(auth->number, "77", 2) &&
            auth->name_length == 1 && auth->name[0] == 'X' &&
            auth->data_length == 2 && !memcmp(auth->data, "ab", 2);
        XauDisposeAuth(auth);
    }
    return fclose(file) != 0 || !checked;
}
