#!/bin/sh
# Probe only host stat. Native import uses Toybox stat.
set -eu
export LC_ALL=C
test "$#" -eq 1 && test -f "$1" && ! test -L "$1" || exit 1
case $1 in -*) set -- "./$1" ;; esac
if test "$PATH" = /pm/bin || stat -c '%a' . >/dev/null 2>&1; then
    mode=$(stat -c '%a' "$1") || exit 1
else
    mode=$(stat -f%Mp%03Lp "$1") || exit 1
fi
case $mode in
    [0-7]|[0-7][0-7]|[0-7][0-7][0-7]|0[0-7][0-7][0-7]) printf '%04o\n' "0$mode" ;;
    *) printf 'mode-error: unsupported permission bits\n' >&2; exit 1 ;;
esac
