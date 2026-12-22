# Build and link the VEC1_OBJS selected by sqlite_ext_vec1.sh.
# Read after SQLite's configured Makefile. Its prerequisites have already
# expanded, so add the selected objects explicitly for parallel builds.
$(libsqlite3.LIB) $(libsqlite3.DLL) sqlite3$(T.exe): $(VEC1_OBJS)

# Both library recipes use LIBOBJ. The CLI compiles sqlite3.c directly.
# Keep additions local to each target and append in hook order.
$(libsqlite3.LIB) $(libsqlite3.DLL): private LIBOBJ += $(VEC1_OBJS)
sqlite3$(T.exe): private T.link += $(VEC1_OBJS)

# Only the AVX2 recipe raises the instruction set.
vec1.cc = $(T.compile) -I. -fPIC -DSQLITE_CORE -DVEC1_STATIC

vec1-dispatch.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1SIMD=SCALAR -c $< -o $@

vec1-avx2.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1SIMD=AVX2 -mavx2 -mfma -c $< -o $@

vec1-only.o: tsrc/vec1.c sqlite3.h
	$(vec1.cc) -DVEC1_TEST_SCALAR -c $< -o $@
