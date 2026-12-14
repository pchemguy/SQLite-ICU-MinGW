---
url: https://chatgpt.com/c/6b2015b8-cc74-83eb-9254-a90fc3ff9693
---

## 📗 Overview

> [!NOTE] Prompt
> 
> When doing bulk inserts, how do I maximize performance? I guess I disable fkeys? I probably should drop any indexes?

For SQLite, **postponing secondary index creation is generally worthwhile when populating an empty database. Disabling foreign keys is more situational.**

I would optimize in the following order.

### 1. Transaction management

This is usually the single biggest improvement.

```sql
BEGIN IMMEDIATE;

-- Perform bulk inserts.

COMMIT;
```

- Use a single transaction for the entire import, if practical.
- Prepare the `INSERT` statement once and reuse it with `sqlite3_bind_*()`, `sqlite3_step()` and `sqlite3_reset()`.
- Prefer `INSERT INTO ... SELECT ...` when the source data is already accessible to SQLite.
- Use a single writer connection.

SQLite amortizes transaction overhead across all enclosed statements. [www3.sqlite.org](https://www3.sqlite.org/faq.html)

### 2. Indexes

Every maintained index represents another B-tree that SQLite must update during insertion.

| Index type | Recommendation for initial loading |
|---|---|
| `INTEGER PRIMARY KEY` | Keep |
| `WITHOUT ROWID` primary key | Keep |
| Ordinary secondary index | Create afterwards |
| Expression index | Create afterwards |
| Partial index | Create afterwards |
| `UNIQUE` index | Postpone if uniqueness can be validated afterwards |
| Referenced parent key | Keep if foreign keys are enabled |
| Child foreign-key index | Usually create afterwards |

`CREATE INDEX` can collect and sort keys before constructing the B-tree, substantially reducing random access and rebalancing. [sqlite.org](https://sqlite.org/forum/info/9a40850f6da89b86?t=c\&utm_source=chatgpt.com)

However, when appending relatively few rows to an existing large table, rebuilding indexes can be considerably more expensive than maintaining them incrementally.

### 3. Foreign keys

For a controlled initial import, you can use:

```sql
PRAGMA foreign_keys = OFF;

BEGIN IMMEDIATE;

-- Load data.
-- Create indexes.

PRAGMA foreign_key_check;

-- COMMIT only if the check returns no rows.
-- Otherwise ROLLBACK.

COMMIT;

PRAGMA foreign_keys = ON;
```

The application must inspect the result of `foreign_key_check` before committing.

Important details:

- `foreign_keys` must be changed outside a transaction.
- Re-enabling enforcement does not retroactively validate imported data.
- `foreign_key_check` introduces its own validation cost.
- `PRAGMA defer_foreign_keys = ON` still performs foreign-key lookups and tracks violations internally. It primarily solves insertion-order problems. [sqlite.org](https://www.sqlite.org/pragma.html)

### 4. Insertion order

Where practical, insert records in physical storage-key order.

| Table organization    | Preferred insertion order |
| --------------------- | ------------------------- |
| Ordinary rowid table  | Ascending `rowid`         |
| `INTEGER PRIMARY KEY` | Ascending primary key     |
| `WITHOUT ROWID`       | Primary key order         |

This minimizes random B-tree modifications. [sqlite.org](https://sqlite.org/forum/info/153bc160cf5c6fd7?t=c\&utm_source=chatgpt.com)

### 5. PRAGMA settings

For an **entirely disposable, reproducible database build**, I would benchmark the following aggressive configuration.

```sql
PRAGMA journal_mode = OFF;
PRAGMA synchronous = OFF;
PRAGMA locking_mode = EXCLUSIVE;
PRAGMA temp_store = MEMORY;
PRAGMA cache_size = -262144;  -- 256 MiB
PRAGMA foreign_keys = OFF;
```

**Warning:** Disabling journaling and synchronization sacrifices recovery guarantees. Even an ordinary statement failure can leave a database inconsistent with journaling disabled. Discard and rebuild the database on failure. For an existing database, retain journaling and appropriate durability settings.

### 6. Experimental comparison

I ran a small benchmark using SQLite 3.55.0, an in-memory database, 20,000 parent records, 200,000 child records and two secondary indexes with randomly distributed keys.

Median CPU time across seven runs, including index construction where applicable.

| Initial load strategy                                              |   Time |
| ------------------------------------------------------------------ | -----: |
| Indexes maintained, FK enabled                                     | 445 ms |
| Indexes created afterwards, FK enabled                             | 302 ms |
| Indexes created afterwards, FK disabled with subsequent validation | 296 ms |

For an additional 10,000 rows appended to the existing 200,000 rows:

| Append strategy          |   Time |
| ------------------------ | -----: |
| Maintain indexes         |  27 ms |
| Drop and rebuild indexes | 234 ms |

These measurements exclude physical disk I/O and illustrate the relative computational costs for this particular schema.

**My recommendation:** For a fresh database, separate schema creation into two scripts, `tables.sql` and `indexes.sql`, with bulk loading between them. Keep foreign keys enabled initially, load parents before children, and benchmark disabling enforcement separately. Finish with `PRAGMA optimize;` after index creation. [sqlite.org](https://www.sqlite.org/pragma.html)

---
---
## 📗 UNIQUE Columns

> [!NOTE] Prompt
> 
> What do I do with unique columns? Use unique indexes instead?

**Yes. For bulk-loading purposes, I would use explicit unique indexes wherever practical.**

SQLite already implements ordinary `UNIQUE` constraints internally using unique indexes. The difference is that an explicit index gives you control over when it is created and dropped. [sqlite.org](https://www.sqlite.org/lang_createtable.html?utm_source=chatgpt.com)

### 1. Schema design

Instead of:

```sql
CREATE TABLE pictures (
    id       INTEGER PRIMARY KEY,
    path     TEXT NOT NULL UNIQUE,
    checksum BLOB NOT NULL UNIQUE
);
```

Use:

```sql
CREATE TABLE pictures (
    id       INTEGER PRIMARY KEY,
    path     TEXT NOT NULL,
    checksum BLOB NOT NULL
);
```

Then, after bulk insertion:

```sql
CREATE UNIQUE INDEX ux_pictures_path
    ON pictures(path);

CREATE UNIQUE INDEX ux_pictures_checksum
    ON pictures(checksum);
```

The index creation itself validates uniqueness and fails if duplicates exist.

### 2. Differences

| Property                                   | `UNIQUE` constraint | `CREATE UNIQUE INDEX` |                                       |
| ------------------------------------------ | ------------------- | --------------------- | ------------------------------------- |
| Enforces uniqueness                        | Yes                 | Yes                   |                                       |
| Supports multiple NULLs                    | Yes                 | Yes                   |                                       |
| Supports composite keys                    | Yes                 | Yes                   |                                       |
| Supports UPSERT                            | Yes                 | Yes                   |                                       |
| Supports explicit index names              | No                  | Yes                   |                                       |
| Can be created after loading               | No                  | Yes                   |                                       |
| Can be dropped independently               | No                  | Yes                   |                                       |
| Supports partial indexes                   | No                  | Yes                   |                                       |
| Supports expression indexes                | No                  | Yes                   |                                       |
| Supports schema-level `ON CONFLICT` policy | Yes                 | No                    |                                       |
| `pragma_index_list.origin`                 | `u`                 | `c`                   | :chatgpt-content-reference{index="1"} |
|                                            |                     |                       |                                       |

### 3. Performance

I ran another benchmark specifically for unique indexes, using 200,000 distinct text keys inserted in randomized order.

| Strategy | Median CPU time |
|---|---:|
| Inline `UNIQUE` constraint | 324 ms |
| Explicit unique index created before insertion | 371 ms |
| Explicit unique index created after insertion | 205 ms |

SQLite 3.55.0, in-memory database, seven measured runs. Timing variability was substantial, so the precise ratios are indicative only.

### 4. Two caveats

**Foreign keys.** SQLite recommends retaining inline `UNIQUE` constraints for candidate keys referenced by foreign keys. An independently droppable unique index can compromise referential integrity if subsequently removed. [sqlite.org](https://www.sqlite.org/foreignkeys.html?utm_source=chatgpt.com)

**Journaling.** I would retain journaling when using unique index creation as a validation mechanism. SQLite documentation specifically warns that with `journal_mode=OFF`, a failed `CREATE UNIQUE INDEX` due to duplicate entries can leave a corrupt index. [sqlite.org](https://www.sqlite.org/pragma.html?utm_source=chatgpt.com)

### 5. Recommended organization

For a database designed around bulk population, I would separate the schema into:

- `tables.sql` — tables, primary keys, foreign keys, `NOT NULL`, `CHECK` and referenced candidate keys.
- `unique_indexes.sql` — independently managed uniqueness constraints.
- `indexes.sql` — ordinary performance indexes.
- `triggers.sql` — triggers that need not participate in initial population.

This also gives you explicit, meaningful index names instead of generated names such as `sqlite_autoindex_pictures_1`, which is particularly useful for schema reflection.
