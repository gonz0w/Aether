# SPDX-License-Identifier: BSD-2-Clause
all: freq bc
freq: freq.o libwords.a
	/bin/cc $^ -o $@
freq.o: freq.c words.h
	/bin/cc -c $^ -o $@
libwords.a: words.o
	/bin/cc -ar $^ -o $@
words.o: words.c words.h
	/bin/cc -c $^ -o $@
bc: bytecount.c
	/bin/cc $< -o $@
