#!/usr/bin/env python3
"""Can the PREVIOUS release run on the NEW schema?  (the "N-1 compatibility" check)

Run it from the previous release's ``backend/`` directory, with DATABASE_URL pointing at a
database migrated by the NEW release's migrations:

    cd prev/backend && DATABASE_URL=... python ../../scripts/ci/check_schema_compat.py

It imports the previous release's SQLAlchemy models (``app.core.db.import_all_models``) and
compares them with the live schema:

  * every table and column the previous code maps must still exist      -> error
  * a column the previous code doesn't know about must be nullable or have a server default,
    otherwise the previous code's INSERTs fail                         -> error
  * a mapped column whose SQL type changed                              -> warning

Exit status 1 on errors. Used by the "previous release compatibility" CI job (test.yml).
"""

from __future__ import annotations

import os
import sys


def main() -> int:
    sys.path.insert(0, os.getcwd())
    os.environ.setdefault("SECRET_KEY", "compat-check")
    os.environ.setdefault("APPLICATIONINSIGHTS_CONNECTION_STRING", "")

    from sqlalchemy import create_engine, inspect

    from app.core.db import Base, import_all_models  # the previous release's code

    import_all_models()
    url = os.environ["DATABASE_URL"]
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    engine = create_engine(url)
    insp = inspect(engine)
    live_tables = set(insp.get_table_names())

    errors: list[str] = []
    warnings: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in live_tables:
            errors.append(f"table {table.name} is mapped by the previous release but no longer exists")
            continue
        live_cols = {c["name"]: c for c in insp.get_columns(table.name)}
        mapped = {c.name for c in table.columns}
        for col in table.columns:
            live = live_cols.get(col.name)
            if live is None:
                errors.append(f"column {table.name}.{col.name} is mapped by the previous release but was dropped/renamed")
                continue
            old_type = col.type.compile(dialect=engine.dialect)
            new_type = live["type"].compile(dialect=engine.dialect)
            if old_type.split("(")[0] != new_type.split("(")[0]:
                warnings.append(f"column {table.name}.{col.name} type changed: {old_type} -> {new_type}")
        for name, live in live_cols.items():
            if name in mapped:
                continue
            if not live["nullable"] and live.get("default") is None and live.get("autoincrement") is not True:
                errors.append(
                    f"column {table.name}.{name} is NOT NULL without a server default and unknown to the "
                    "previous release: its INSERTs into this table will fail"
                )
    engine.dispose()

    for w in warnings:
        print(f"::warning title=Schema compatibility::{w}")
    for e in errors:
        print(f"::error title=Schema compatibility::{e}")
    print(f"Checked {len(Base.metadata.sorted_tables)} tables of the previous release: "
          f"{len(errors)} error(s), {len(warnings)} warning(s).")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
