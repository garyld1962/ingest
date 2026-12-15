---
id: platform/postgres
type: platform
title: PostgreSQL & ORM Patterns
extends: concept/data-integrity
triggers:
  paths:
    - "**/migrations/**"
    - "**/migrate/**"
    - "**/schema.*"
    - "**/drizzle/**"
    - "**/prisma/**"
    - "**/*.sql"
  imports:
    - "drizzle-orm"
    - "prisma"
    - "@prisma/client"
    - "typeorm"
    - "knex"
    - "sequelize"
    - "pg"
    - "postgres"
  always: false
  conditional: "Files contain SQL, ORM models, migration files, or database schema definitions"
severity_owner: false
rules:
  postgres-not-null-without-default: A NOT NULL column is added to an existing table without a default, so the migration fails.
  postgres-unparameterized-sql: SQL is built by interpolating a value that is not untrusted input instead of passing a parameter; untrusted input reaching SQL is reported once, by concept/security as `injection`, and never under this rule.
  postgres-missing-index: A foreign key column has no index, which slows joins and cascading deletes.
  postgres-multi-table-write-without-transaction: Writes to several tables run outside a transaction and can leave partial data.
  postgres-n-plus-one: A query runs inside a loop where a join, include or batch query fits.
  postgres-unsafe-drop: A column or table is dropped without confirming it is unused or that a backup exists.
  postgres-missing-timestamps: A new table lacks the created and updated timestamps the project's convention requires.
  postgres-pool-misconfigured: The connection pool lacks explicit limits, or a client acquired from it is not released.
  postgres-reserved-word-column: A column name is a PostgreSQL reserved word that breaks queries unless quoted.
  postgres-schema-types-not-shared: Database types are redefined in consuming packages instead of exported from the shared package.
  postgres-migration-order-conflict: Migration timestamps do not enforce the order a dependency between migrations needs.
  postgres-enum-drift: An application enum does not match the database enum or check constraint.
  postgres-missing-on-delete: A foreign key lacks an explicit ON DELETE clause the application relies on.
  postgres-other: A PostgreSQL or ORM fault in this Domain's scope that no other rule names.
---

# PostgreSQL & ORM Patterns — Platform Overlay

Extends `concept/data-integrity` with PostgreSQL-specific and ORM-specific smells that a conceptual data-integrity review cannot see.

Read CLAUDE.md and existing schema files before applying. Detect the ORM first (Prisma, Drizzle, TypeORM, Knex, Sequelize, raw pg) and adapt all examples to the ORM in use. Read 2-3 existing tables to learn the project's conventions before flagging deviations.

## Additional smells to hunt for

- **Adding NOT NULL column without default.** Adding a NOT NULL column to an existing table with rows fails the migration. Must provide a DEFAULT. In Prisma: a new non-optional field without `@default` on an existing model. In Drizzle: `.notNull()` without `.default()`. In raw SQL: `ALTER TABLE ... ADD COLUMN x NOT NULL` without `DEFAULT`.
- **Raw SQL without parameterized queries.** String interpolation in SQL queries breaks on quoting and stops the server reusing a plan. `db.query(\`SELECT * FROM users WHERE id = '\${userId}'\`)` should be parameterized: `db.query('SELECT * FROM users WHERE id = $1', [userId])`. Exception: static SQL strings with no interpolated value. Ownership: when the interpolated value is untrusted input, the fault is injection and `concept/security` owns it under its rule id `injection`. That Domain applies to every review, so do not report it here as well: `postgres-unparameterized-sql` covers only values that are not untrusted input (configuration, constants, values the code itself computed), so one fault gets one Finding.
- **Missing index on foreign key columns.** FK columns without indexes cause slow JOINs and slow cascading deletes. In Drizzle: `.references()` without a corresponding `index()`. In raw SQL: `REFERENCES` without `CREATE INDEX`.
- **Multi-table writes without transaction.** Operations modifying multiple tables must be wrapped in a transaction. `await db.insert(orders)` followed by `await db.insert(orderItems)` without `db.transaction()` risks partial writes. Exception: read-only multi-table queries.
- **N+1 query patterns.** Querying inside a loop instead of using JOINs, includes, or batch queries. `for (const user of users) { const orders = await db.query(...) }` should be a single join or `include`.
- **Dropping columns or tables without safety net.** Irreversible data loss. Flag as high severity. Recommendation: confirm column/table is truly unused, backup strategy exists, and the migration is reversible or the drop is intentional.
- **Missing timestamps on new tables.** New tables should include created/updated timestamps matching the project's convention (column names, types, defaults). Detect the convention from existing tables before flagging.
- **Connection pool not configured.** Database clients using `new Pool({ connectionString })` without explicit pool settings (max, idleTimeout, connectionTimeout). Also check for connection leaks: clients acquired from pool but not released in a `finally` block.
- **Reserved words as column names.** PostgreSQL reserved words (`user`, `order`, `group`, `table`, `column`, `type`, `role`) as column names cause query errors unless quoted. Check the project's existing columns — if quoted reserved words are the convention, lower priority.
- **Schema types not exported to shared package.** If the project uses a shared package, database types should be exported there. `typeof table.$inferSelect` in the DB package should be re-exported from shared, not re-defined in consuming packages.
- **Migration ordering conflicts.** Two migrations with timestamps that could run in either order but have a dependency between them (one creates a table the other references). The filename timestamps must enforce the correct order.
- **Enum drift.** An application-level enum that doesn't match the database-level enum or check constraint. Values added to the code but not to the migration (or vice versa).
- **Missing `ON DELETE` behavior on foreign keys.** FK without explicit `ON DELETE` defaults to `RESTRICT`. If the application expects `CASCADE` or `SET NULL`, the missing clause is a bug that surfaces only when the parent row is deleted.
