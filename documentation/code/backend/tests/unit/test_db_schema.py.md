# `backend/tests/unit/test_db_schema.py`

## Purpose
Offline unit tests verifying SQLAlchemy 2 table definitions, constraints, indexes, and PostgreSQL DDL compilation without a live database server.

## Test Cases
- `test_expected_tables_exist`: asserts all 12 authoritative tables exist in `Base.metadata.tables`.
- `test_required_columns_constraints_and_indexes`: checks nullability (including `jobs.repo_id` nullable with `ON DELETE SET NULL` and `snapshots.repo_id` non-nullable with `ON DELETE CASCADE`), snapshot embedding fields, uniqueness, and positive line-span checks.
- `test_postgresql_ddl_compiles_offline`: compiles `CREATE TABLE` statements with `postgresql.dialect()` and checks `UUID`, `JSONB`, and `TIMESTAMP WITH TIME ZONE`.
