# SPDX-License-Identifier: BSD-2-Clause
all: lines
lines: build/main.o build/liblines.a
	/bin/cc $^ -o $@
build/main.o: src/main.c inc/lines.h
	/bin/cc -c $^ -o $@
build/liblines.a: build/lines.o
	/bin/cc -ar $^ -o $@
build/lines.o: src/lines.c inc/lines.h
	/bin/cc -c $^ -o $@
