"""Drop insight_reviews and insight_rules.

Insight review (approve / ignore a run's narrated insights) and the auto-review rules were
removed: no screen used them, and reviewing generated work items covers the same need. A run's
narrated insights (``results.insights``) are unaffected.

Revision ID: drop_insight_reviews_rules
Revises: extraction_is_feedback
Create Date: 2026-11-28 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = 'drop_insight_reviews_rules'
down_revision: Union[str, None] = 'extraction_is_feedback'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_table('insight_rules')
    op.drop_table('insight_reviews')


def downgrade() -> None:
    op.create_table('insight_reviews',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('insight_key', sa.String(length=16), nullable=False),
    sa.Column('text', sa.Text(), nullable=False),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('source', sa.String(length=16), nullable=False),
    sa.Column('reviewed_by_id', sa.Uuid(), nullable=True),
    sa.Column('reviewed_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['reviewed_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'insight_key')
    )
    op.create_table('insight_rules',
    sa.Column('project_id', sa.Uuid(), nullable=False),
    sa.Column('approve_min_confidence', sa.String(length=8), nullable=False),
    sa.Column('approve_min_evidence', sa.Integer(), nullable=False),
    sa.Column('approve_require_feature_match', sa.Boolean(), nullable=False),
    sa.Column('ignore_max_confidence', sa.String(length=8), nullable=False),
    sa.Column('updated_by_id', sa.Uuid(), nullable=True),
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['updated_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id')
    )
