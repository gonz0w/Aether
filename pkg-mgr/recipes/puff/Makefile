# SPDX-License-Identifier: BSD-2-Clause
puff: pufftest.o puff.o
	/bin/cc $^ -o $@
pufftest.o: pufftest.c puff.h
	/bin/cc -c $^ -o $@
puff.o: puff.c puff.h
	/bin/cc -c $^ -o $@
