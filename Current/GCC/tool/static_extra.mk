# Integrate the objects selected by all enabled static extension hooks.
# Read after SQLite's configured Makefile and before the compilation fragments.
# main.mk already expanded the prerequisites but evaluates LIBOBJ at link time.
LIBOBJS1 += $(STATIC_EXTRA)
libsqlite3.a libsqlite3.so sqlite3: $(STATIC_EXTRA)

# The shell compiles sqlite3.c directly. Keep its extra objects out of the
# shared library's link flags, where they would duplicate the LIBOBJ entries.
sqlite3: private LDFLAGS.libsqlite3 := $(STATIC_EXTRA) $(LDFLAGS.libsqlite3)
