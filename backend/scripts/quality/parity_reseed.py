"""Create the two quality-run databases from the reference schemas and seed the
same users/organisations the parity run uses."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

from sqlalchemy import create_engine, text

BACKEND = Path(__file__).resolve().parent.parent.parent


def reseed_quality(pg: str, secret_key: str) -> None:
    eng = create_engine(f"{pg}/postgres", isolation_level="AUTOCOMMIT")
    with eng.connect() as conn:
        for db, template in (("quality_django", "django_ref"), ("quality_fastapi", "alembic_gen")):
            conn.execute(text(f'DROP DATABASE IF EXISTS "{db}" WITH (FORCE)'))
            conn.execute(text(f'CREATE DATABASE "{db}" TEMPLATE "{template}"'))
    eng.dispose()
    env = {**os.environ, "DEBUG": "True", "SARAMSA_TESTING": "True", "SECRET_KEY": secret_key,
           "PARITY_SECRET_KEY": secret_key, "DB_SSL_REQUIRE": "false", "PYTHONPATH": str(BACKEND)}
    for db in ("quality_django", "quality_fastapi"):
        subprocess.run([str(BACKEND / ".venv" / "Scripts" / "python.exe"), "-W", "ignore",
                        str(BACKEND / "scripts" / "parity" / "seed.py"), f"{pg}/{db}"],
                       check=True, env={**env, "DATABASE_URL": f"{pg}/{db}"}, cwd=BACKEND)
