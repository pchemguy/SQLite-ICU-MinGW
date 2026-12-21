# Compile the Vec1 objects selected by sqlite_ext_vec1.sh. Only the AVX2
# recipe raises the instruction set. static_extra.mk owns SQLite linkage.
vec1.cc = $(T.compile) -I. -fPIC -DSQLITE_CORE -DVEC1_STATIC

vec1-dispatch.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1SIMD=SCALAR -c $< -o $@

vec1-avx2.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1SIMD=AVX2 -mavx2 -mfma -c $< -o $@

vec1-only.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1_TEST_SCALAR -c $< -o $@
