# SPDX-License-Identifier: BSD-2-Clause
zpipe: zpipe.o libinflate.a
	/bin/cc $^ -o $@
libinflate.a: inflate.o inftrees.o inffast.o adler32.o
	/bin/cc -ar $^ -o $@
inflate.o: inflate.c zutil.h inftrees.h inflate.h inffast.h
	/bin/cc -c $^ -o $@
inftrees.o: inftrees.c zutil.h inftrees.h inflate.h inffixed.h
	/bin/cc -c $^ -o $@
inffast.o: inffast.c zutil.h inftrees.h inflate.h inffast.h
	/bin/cc -c $^ -o $@
adler32.o: adler32.c zutil.h config.h
	/bin/cc -c $^ -o $@
zpipe.o: zpipe.c zutil.h
	/bin/cc -c $^ -o $@
