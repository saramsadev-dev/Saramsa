"""Tests for check_migration_safety.py.  Run: python -m pytest -q scripts/ci"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_migration_safety as cms  # noqa: E402

HEADER = "from alembic import op\nimport sqlalchemy as sa\n\n"


def findings(body: str, downgrade: str = "    pass\n") -> list[str]:
    src = HEADER + "def upgrade():\n" + body + "\n\ndef downgrade():\n" + downgrade
    return [f.message for f in cms.check_source(src)]


@pytest.mark.parametrize(
    "body, expected",
    [
        ("    op.drop_table('users')\n", "drop_table"),
        ("    op.drop_column('users', 'email')\n", "drop_column"),
        ("    op.rename_table('users', 'people')\n", "rename_table"),
        ("    op.alter_column('users', 'email', new_column_name='mail')\n", "renames a column"),
        ("    op.alter_column('users', 'age', type_=sa.BigInteger())\n", "changes a column type"),
        ("    op.alter_column('users', 'age', nullable=False)\n", "sets NOT NULL"),
        ("    op.add_column('users', sa.Column('age', sa.Integer(), nullable=False))\n", "NOT NULL column"),
        ("    with op.batch_alter_table('users') as b:\n        b.drop_column('email')\n", "drop_column"),
        ("    op.execute('ALTER TABLE users DROP COLUMN email')\n", "drops a table/column"),
        ("    op.execute(sa.text('ALTER TABLE users RENAME COLUMN a TO b'))\n", "renames"),
        ("    op.execute('ALTER TABLE users ALTER COLUMN age TYPE bigint')\n", "column type"),
        ("    op.execute('ALTER TABLE users ALTER COLUMN age SET NOT NULL')\n", "NOT NULL"),
    ],
)
def test_flags_contract_operations(body, expected):
    msgs = findings(body)
    assert msgs and any(expected in m for m in msgs), msgs


@pytest.mark.parametrize(
    "body",
    [
        "    op.create_table('t', sa.Column('id', sa.Integer(), primary_key=True))\n",
        "    op.add_column('users', sa.Column('age', sa.Integer(), nullable=True))\n",
        "    op.add_column('users', sa.Column('age', sa.Integer()))\n",
        "    op.add_column('users', sa.Column('ok', sa.Boolean(), nullable=False, server_default=sa.true()))\n",
        "    op.alter_column('users', 'age', nullable=True)\n",
        "    op.alter_column('users', 'age', nullable=False, server_default='0')\n",
        "    op.create_index('ix', 'users', ['email'])\n",
        "    op.execute('UPDATE users SET age = 0 WHERE age IS NULL')\n",
    ],
)
def test_allows_expand_operations(body):
    assert findings(body) == []


def test_downgrade_is_not_inspected():
    assert findings("    op.add_column('u', sa.Column('a', sa.Integer()))\n",
                    downgrade="    op.drop_column('u', 'a')\n") == []


def test_marker_approves(tmp_path, capsys):
    path = tmp_path / "m.py"
    path.write_text(HEADER + "# contract-migration: approved (column unused since v1.4)\n"
                    "def upgrade():\n    op.drop_column('users', 'legacy')\n", encoding="utf-8")
    assert cms.run([path]) == 0
    assert "approved" in capsys.readouterr().out


def test_unapproved_fails_with_annotation(tmp_path, capsys):
    path = tmp_path / "m.py"
    path.write_text(HEADER + "def upgrade():\n    op.drop_table('users')\n", encoding="utf-8")
    assert cms.run([path], github=True) == 1
    assert "::error file=" in capsys.readouterr().out


def test_existing_expand_migrations_pass():
    versions = Path(__file__).resolve().parents[2] / "backend" / "alembic" / "versions"
    for name in ("extraction_is_feedback.py", "run_datasets_story_generation.py"):
        path = versions / name
        if path.exists():
            assert cms.check_source(path.read_text(encoding="utf-8"), name) == []
