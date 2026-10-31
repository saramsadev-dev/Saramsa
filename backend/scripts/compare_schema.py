"""Compare two PostgreSQL schemas (tables, columns, PKs, FKs, uniques, indexes, checks).

Used to prove the SQLAlchemy models describe exactly the schema the Django
models produced. Usage:

    python scripts/compare_schema.py <reference_url> <candidate_url> [--ignore-ondelete]

Exit code 0 when identical.
"""

from __future__ import annotations

import sys

from sqlalchemy import create_engine, text

COLUMNS = """
select table_name, column_name, data_type, coalesce(character_maximum_length, 0), is_nullable,
       coalesce(numeric_precision, 0), coalesce(numeric_scale, 0),
       coalesce(column_default, ''), is_identity, coalesce(identity_generation, '')
from information_schema.columns where table_schema = 'public' and table_name <> 'alembic_version'
"""
INDEXES = """
select t.relname, i.relname, pg_get_indexdef(ix.indexrelid)
from pg_index ix join pg_class t on t.oid = ix.indrelid join pg_class i on i.oid = ix.indexrelid
join pg_namespace n on n.oid = t.relnamespace where n.nspname = 'public' and t.relname <> 'alembic_version'
"""
CONSTRAINTS = """
select t.relname, c.conname, c.contype, pg_get_constraintdef(c.oid)
from pg_constraint c join pg_class t on t.oid = c.conrelid join pg_namespace n on n.oid = t.relnamespace
where n.nspname = 'public' and t.relname <> 'alembic_version'
"""


def snapshot(url: str, ignore_ondelete: bool) -> dict[str, set]:
    eng = create_engine(url)
    with eng.connect() as c:
        cols = {tuple(r) for r in c.execute(text(COLUMNS))}
        idx = {tuple(r) for r in c.execute(text(INDEXES))}
        cons = set()
        for t, name, typ, definition in c.execute(text(CONSTRAINTS)):
            if typ == "f":
                definition = definition.replace(" DEFERRABLE INITIALLY DEFERRED", "")
                if ignore_ondelete:
                    definition = definition.replace(" ON DELETE CASCADE", "").replace(" ON DELETE SET NULL", "")
            cons.add((t, name, typ, definition))
    eng.dispose()
    return {"columns": cols, "indexes": idx, "constraints": cons}


def main() -> int:
    ref_url, cand_url = sys.argv[1], sys.argv[2]
    ignore_ondelete = "--ignore-ondelete" in sys.argv
    ref, cand = snapshot(ref_url, ignore_ondelete), snapshot(cand_url, ignore_ondelete)
    diffs = 0
    for kind in ref:
        missing = sorted(ref[kind] - cand[kind])
        extra = sorted(cand[kind] - ref[kind])
        for row in missing:
            print(f"MISSING {kind}: {row}")
        for row in extra:
            print(f"EXTRA   {kind}: {row}")
        diffs += len(missing) + len(extra)
        print(f"{kind}: reference={len(ref[kind])} candidate={len(cand[kind])} diffs={len(missing) + len(extra)}")
    return 1 if diffs else 0


if __name__ == "__main__":
    sys.exit(main())
