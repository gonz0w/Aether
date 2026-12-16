# SPDX-License-Identifier: BSD-2-Clause
stats: main.o scan.o
	@/bin/cc main.o scan.o
main.o: main.c stats.h
	@/bin/cc -c main.c stats.h
scan.o: scan.c stats.h tabs.h
	@/bin/cc -c scan.c stats.h tabs.h
