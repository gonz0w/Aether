/* comm.c - select or reject lines common to two files
 *
 * Copyright 2012 Ilya Kuzmich <ikv@safe-mail.net>
 *
 * See http://opengroup.org/onlinepubs/9699919799/utilities/comm.html
 *
 * Aether port of Toybox 0.8.14 toys/posix/comm.c. See LICENSE.
 * Replace multicall setup with explicit streams and add split output.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static FILE *outputs[3];
static int flags, failed;
#define FLAG(n) (flags & (1 << ((n)-1)))

static char *xgetline(FILE *file)
{
  char *line = NULL;
  size_t size = 0;
  ssize_t n = getline(&line, &size, file);

  if (n < 0 || memchr(line, 0, (size_t)n)) {
    if (n >= 0 || !feof(file) || ferror(file)) failed = 1;
    free(line);
    return NULL;
  }
  if (n && line[n-1] == '\n') line[n-1] = 0;
  return line;
}

static void writeline(const char *line, int col)
{
  if (outputs[col]) {
    if (fprintf(outputs[col], "%s\n", line) < 0) failed = 1;
    return;
  }
  if (!col && FLAG(1)) return;
  else if (col == 1) {
    if (FLAG(2)) return;
    if (!FLAG(1)) putchar('\t');
  } else if (col == 2) {
    if (FLAG(3)) return;
    if (!FLAG(1)) putchar('\t');
    if (!FLAG(2)) putchar('\t');
  }
  puts(line);
}

static void compare(FILE **file)
{
  char *line[2];
  int i;

  for (i = 0; i<2; i++) line[i] = xgetline(file[i]);

  while (line[0] && line[1]) {
    int order = strcmp(line[0], line[1]);

    if (!order) {
      writeline(line[0], 2);
      for (i = 0; i < 2; i++) {
        free(line[i]);
        line[i] = xgetline(file[i]);
      }
    } else {
      i = order>0;
      writeline(line[i], i);
      free(line[i]);
      line[i] = xgetline(file[i]);
    }
  }

  // Print rest of the longer file.
  for (i = line[0] ? 0 : 1; line[i];) {
    writeline(line[i], i);
    free(line[i]);
    line[i] = xgetline(file[i]);
  }
}

int main(int argc, char **argv)
{
  FILE *in[2] = {NULL, NULL};
  int i, first = 1;

  if (argc == 4 && argv[1][0] == '-' && argv[1][1]) {
    for (char *p = argv[1]+1; *p; ++p) {
      if (*p < '1' || *p > '3') goto usage;
      flags |= 1 << (*p-'1');
    }
    first++;
  } else if (argc != 3 && argc != 6) goto usage;

  for (i = 0; i<2; i++) {
    char *name = argv[first+i];
    in[i] = strcmp(name, "-") ? fopen(name, "r") : stdin;
    if (!in[i]) {
      fprintf(stderr, "comm: cannot read %s\n", name);
      failed = 1;
      goto done;
    }
  }
  if (argc == 6) for (i = 0; i<3; i++) {
    outputs[i] = fopen(argv[i+3], "wx");
    if (!outputs[i]) {
      fprintf(stderr, "comm: cannot create %s\n", argv[i+3]);
      failed = 1;
      goto done;
    }
  }
  compare(in);
  if (ferror(stdout) || fflush(stdout)) failed = 1;
done:
  for (i = 0; i<2; i++)
    if (in[i] && in[i] != stdin && fclose(in[i])) failed = 1;
  for (i = 0; i<3; i++) if (outputs[i]) {
    if (ferror(outputs[i])) failed = 1;
    if (fclose(outputs[i])) failed = 1;
  }
  if (failed) fputs("comm: comparison incomplete\n", stderr);
  return failed;
usage:
  fputs("usage: comm [-123] A B | comm A B LEFT RIGHT BOTH\n", stderr);
  return 2;
}
