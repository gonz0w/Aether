# SPDX-License-Identifier: BSD-2-Clause
all: recase bc
recase: main.o libcase.a
	/bin/cc $^ -o $@
libcase.a: map.o
	/bin/cc -ar $^ -o $@
map.o: map.c mode.h
	/bin/cc -c $^ -o $@
main.o: main.c
	/bin/cc -c $< -o $@
bc: bytecount.c
	/bin/cc $< -o $@
