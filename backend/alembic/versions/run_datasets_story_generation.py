"""Add analysis_runs.dataset_ids, generate_user_stories and user_story_generation.

A run can analyse several datasets as one (Slack channels synced together), and it can queue the
user-story generation itself when it finishes instead of relying on the browser. Existing runs are
single-dataset and never asked for a generation.

Revision ID: run_datasets_story_generation
Revises: drop_insight_reviews_rules
Create Date: 2026-11-28 18:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'run_datasets_story_generation'
down_revision: Union[str, None] = 'drop_insight_reviews_rules'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('analysis_runs', sa.Column('dataset_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    # The server default backfills existing rows and keeps old workers mid-deploy inserting.
    op.add_column(
        'analysis_runs',
        sa.Column('generate_user_stories', sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        'analysis_runs', sa.Column('user_story_generation', postgresql.JSONB(astext_type=sa.Text()), nullable=True)
    )


def downgrade() -> None:
    op.drop_column('analysis_runs', 'user_story_generation')
    op.drop_column('analysis_runs', 'generate_user_stories')
    op.drop_column('analysis_runs', 'dataset_ids')
