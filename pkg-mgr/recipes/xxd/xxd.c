/* xxd.c - hexdump.
 *
 * Copyright 2015 The Android Open Source Project
 *
 * No obvious standard.
 * Regular output:
 *   "00000000: 4c69 6e75 7820 7665 7273 696f 6e20 342e  Linux version 4."
 * xxd -i "include" or "initializer" output:
 *   "  0x4c, 0x69, 0x6e, 0x75, 0x78, 0x20, 0x76, 0x65, 0x72, 0x73, 0x69, 0x6f,"
 * xxd -p "plain" output:
 *   "4c696e75782076657273696f6e20342e392e302d342d616d643634202864"
 *
 * Aether port of Toybox 0.8.14 toys/other/xxd.c. See LICENSE.
 * Keep regular dump and reverse, explicit streams and exclusive outputs.
 * Strict addressed rows replace the multicall scanner; gaps are zero-filled.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int dehex(char ch)
{
  if (ch >= '0' && ch <= '9') return ch - '0';
  if (ch >= 'a' && ch <= 'f') return ch - 'a' + 10;
  if (ch >= 'A' && ch <= 'F') return ch - 'A' + 10;
  return (ch == '\n') ? -2 : -1;
}

static int dump(FILE *fp, FILE *out, long skip)
{
  unsigned char toybuf[16];
  long long pos = skip;
  int i, len, space;

  if (skip && fseek(fp, skip, SEEK_SET)) return 1;
  while ((len = fread(toybuf, 1, sizeof(toybuf), fp)) > 0) {
    fprintf(out, "%08llx: ", pos);
    pos += len;
    space = 41;
    for (i = 0; i < len; i++) {
      space -= fprintf(out, "%02x", toybuf[i]);
      if (!(i%2)) continue;
      fputc(' ', out);
      space--;
    }
    fprintf(out, "%*s", space, "");
    for (i = 0; i<len; i++)
      fputc((toybuf[i]>=' ' && toybuf[i]<='~') ? toybuf[i] : '.', out);
    fputc('\n', out);
    if (ferror(out)) return 1;
  }
  return ferror(fp) != 0;
}

static int reverse(FILE *fp, FILE *out)
{
  char line[128];
  unsigned char bytes[16];
  long end = 0, pos, current;
  int ch, len, i, n, a, b;

  for (;;) {
    len = 0;
    while ((ch = fgetc(fp)) != EOF && ch != '\n') {
      if (!ch || ch == '\r' || len == sizeof(line)-1) return 1;
      line[len++] = ch;
    }
    if (ch == EOF && !len) return ferror(fp) != 0;
    line[len] = 0;
    if (len < 12 || line[8] != ':' || line[9] != ' ') return 1;
    for (i = 0, pos = 0; i < 8; i++) {
      if ((a = dehex(line[i])) < 0) return 1;
      pos = pos*16+a;
    }
    for (i = 10, n = 0; i < len && n < 16;) {
      if (line[i] == ' ') {
        if (i+1 == len || line[i+1] == ' ') break;
        i++;
      }
      a = dehex(line[i++]);
      b = dehex(line[i++]);
      if (a < 0 || b < 0) return 1;
      bytes[n++] = (a << 4) | b;
    }
    if (!n || pos > 65536-n) return 1;
    if (n == 16 && i < len &&
        !(line[i] == ' ' && (i+1 == len || line[i+1] == ' '))) return 1;
    if (pos > end) {
      if (fseek(out, 0, SEEK_END)) return 1;
      while (end < pos) {
        if (fputc(0, out) == EOF) return 1;
        end++;
      }
    }
    current = ftell(out);
    if (current < 0 || (current != pos && fseek(out, pos, SEEK_SET))) return 1;
    for (i = 0; i < n; i++) {
      if (fputc(bytes[i], out) == EOF) return 1;
    }
    if (pos+n > end) end = pos+n;
  }
}

int main(int argc, char **argv)
{
  int rev = 0, arg = 1, status;
  long skip = 0;
  char *end;
  FILE *in, *out = stdout;

  if (arg < argc && !strcmp(argv[arg], "-r")) {
    rev = 1;
    arg++;
  } else if (arg < argc && !strcmp(argv[arg], "-s")) {
    if (++arg == argc || !argv[arg][0]) goto usage;
    for (end = argv[arg]; *end; end++)
      if (*end < '0' || *end > '9') goto usage;
    skip = strtol(argv[arg++], &end, 10);
    if (*end || skip < 0 || skip > 65536) goto usage;
  }
  if (argc-arg < 1 || argc-arg > 2 || (rev && argc-arg != 2) ||
      argv[arg][0] == '-') goto usage;
  in = fopen(argv[arg], "rb");
  if (!in) {
    fprintf(stderr, "xxd: cannot read %s\n", argv[arg]);
    return 1;
  }
  if (argc-arg == 2 && !(out = fopen(argv[arg+1], "wbx"))) {
    fprintf(stderr, "xxd: cannot create %s\n", argv[arg+1]);
    fclose(in);
    return 1;
  }
  status = rev ? reverse(in, out) : dump(in, out, skip);
  if (fclose(in)) status = 1;
  if (fflush(out)) status = 1;
  if (out != stdout && fclose(out)) status = 1;
  if (status) fputs("xxd: invalid data or I/O failure\n", stderr);
  return status;
usage:
  fputs("usage: xxd [-s N | -r] INPUT [OUTPUT]\n", stderr);
  return 2;
}
