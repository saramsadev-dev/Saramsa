"""Add comment_extractions.is_feedback.

The classifier now says whether a comment is customer feedback at all, so bot lines,
auto-replies and bare "thanks" can be left out of a run's counts. Existing rows were classified
before the flag existed and count as feedback, as they always did.

Revision ID: extraction_is_feedback
Revises: drop_schedules_digests
Create Date: 2026-11-28 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'extraction_is_feedback'
down_revision: Union[str, None] = 'drop_schedules_digests'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # The server default backfills existing rows and stays: during a rolling deploy, workers still
    # on the old code insert without the column and would otherwise fail NOT NULL. The model
    # declares the same default, so the schema still matches it.
    op.add_column(
        'comment_extractions',
        sa.Column('is_feedback', sa.Boolean(), nullable=False, server_default=sa.true()),
    )


def downgrade() -> None:
    op.drop_column('comment_extractions', 'is_feedback')
