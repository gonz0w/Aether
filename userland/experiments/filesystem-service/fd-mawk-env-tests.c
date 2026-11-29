/* SPDX-License-Identifier: BSD-2-Clause */
#include "fd-hash-env.h"
#include <assert.h>
#include <string.h>

int main(void) {
  char *record[] = {"awk",
                    "-v",
                    "mode=record",
                    "-v",
                    "expected=bytecount",
                    "-f",
                    "/pkg/state-schema.awk",
                    "/pkg/package.tsv",
                    NULL,
                    NULL};
  char *list[] = {"/pkg/awk",
                  "-v",
                  "mode=list",
                  "-v",
                  "query=",
                  "-f",
                  "/pkg/state-views.awk",
                  "/pkg/database",
                  NULL};
  char *env[] = {"PWD=/pkg", "LC_ALL=C", "HOME=/pkg", "PATH=/pkg", NULL};
  unsigned char raw[400], before[400];
  char **commands[] = {record, list};
  const char *expected_env[] = {"PATH=/pkg", "LC_ALL=C", "HOME=/pkg",
                                "PWD=/pkg"};

  for (unsigned i = 0; i < 2; ++i) {
    memset(raw, 0xff, sizeof raw);
    assert(aefd_hash_arguments(raw, "/pkg/awk", commands[i], env));
    assert(raw[0] == 8 && raw[8] == 4);
    for (unsigned slot = 0; slot < 12; ++slot) {
      const char *expected =
          slot < 8 ? commands[i][slot] : expected_env[slot - 8];
      const unsigned char *field = raw + 16 + 32 * slot;
      assert(!strcmp((const char *)field, expected));
      for (unsigned n = strlen(expected); n < 32; ++n)
        assert(field[n] == 0);
    }
  }
  memcpy(before, raw, sizeof before);
  assert(!aefd_hash_arguments(raw, "/pkg/bin/awk", record, env));
  record[8] = "extra";
  assert(!aefd_hash_arguments(raw, "/pkg/awk", record, env));
  record[8] = NULL;
  record[7] = "/pkg/database";
  assert(!aefd_hash_arguments(raw, "/pkg/awk", record, env));
  env[3] = "PATH=/pkg/bin";
  assert(!aefd_hash_arguments(raw, "/pkg/awk", list, env));
  assert(!memcmp(raw, before, sizeof raw));
  return 0;
}
