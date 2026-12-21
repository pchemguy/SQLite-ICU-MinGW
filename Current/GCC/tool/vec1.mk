# Read after the configured Makefile. Keep the host Makefile and main.mk intact.
# Only the second translation unit may require AVX2 and FMA.
vec1.cc = $(T.compile) -I. -fPIC -DSQLITE_CORE -DVEC1_STATIC
ifeq ($(VEC1_AVX2),1)
vec1.objects = vec1-dispatch.o vec1-avx2.o
vec1-dispatch.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1SIMD=SCALAR -c $< -o $@
vec1-avx2.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1SIMD=AVX2 -mavx2 -mfma -c $< -o $@
else
vec1.objects = vec1-only.o
vec1-only.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1_TEST_SCALAR -c $< -o $@
endif

# main.mk already expanded the prerequisite lists. Its recipes evaluate
# LIBOBJ later. The CLI compiles shell.c and sqlite3.c with its own flags.
LIBOBJS1 += $(vec1.objects)
libsqlite3.a libsqlite3.so sqlite3: $(vec1.objects)
sqlite3: private LDFLAGS.libsqlite3 := $(vec1.objects) $(LDFLAGS.libsqlite3)
