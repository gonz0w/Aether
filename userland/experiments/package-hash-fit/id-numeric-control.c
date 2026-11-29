/* SPDX-License-Identifier: BSD-2-Clause */
/* Host test doubles for the actual upstream id path. No native provider. */
#include <errno.h>
#include <grp.h>
#include <pwd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

uid_t getuid(void) { return 1000; }
uid_t geteuid(void) { return 2000; }
gid_t getgid(void) { return 30; }
gid_t getegid(void) { return 40; }

static void lookup(const char *kind, const char *name, unsigned uid) {
  const char *path = getenv("AETHER_ID_LOOKUPS");
  FILE *stream = path ? fopen(path, "a") : NULL;
  if (!stream)
    _Exit(99);
  if (name)
    fprintf(stream, "%s=%s\n", kind, name);
  else
    fprintf(stream, "%s=%u\n", kind, uid);
  if (fclose(stream))
    _Exit(99);
}
static int absent(void) {
  const char *mode = getenv("AETHER_ID_DATABASE");
  if (mode && !strcmp(mode, "present"))
    return 0;
  errno = mode && !strcmp(mode, "io-error") ? EIO : ENOENT;
  return 1;
}
struct passwd *getpwuid(uid_t uid) {
  static struct passwd entry;
  lookup("uid", NULL, uid);
  if (absent())
    return NULL;
  entry.pw_name = uid == 1000 ? "real" : uid == 2000 ? "effective" : "named";
  entry.pw_uid = uid;
  entry.pw_gid = 40;
  return &entry;
}
struct passwd *getpwnam(const char *name) {
  static struct passwd entry;
  lookup("name", name, 0);
  if (absent() || strcmp(name, "named"))
    return NULL;
  entry.pw_name = "named";
  entry.pw_uid = 3000;
  entry.pw_gid = 50;
  return &entry;
}
struct group *getgrgid(gid_t gid) {
  static struct group entry;
  lookup("gid", NULL, gid);
  if (absent())
    return NULL;
  entry.gr_name = "group";
  entry.gr_gid = gid;
  return &entry;
}
