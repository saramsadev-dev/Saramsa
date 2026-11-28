"""Audit trail and run attribution for LLM usage.

- audit_events: one row per API request that changes something (actor, workspace, project,
  route pattern, URL ids, status, outcome, request id, duration).
- llm_usage: error_type (fixed failure category), run_id (the background run a call belonged
  to, indexed) and request_id.

Revision ID: observability_audit_usage
Revises: run_datasets_story_generation
Create Date: 2026-11-21 12:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = 'observability_audit_usage'
down_revision: Union[str, None] = 'run_datasets_story_generation'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'audit_events',
        sa.Column('actor_user_id', sa.Uuid(), nullable=True),
        sa.Column('workspace_id', sa.Uuid(), nullable=True),
        sa.Column('project_id', sa.Uuid(), nullable=True),
        sa.Column('action', sa.String(length=300), nullable=False),
        sa.Column('target_ids', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column('status_code', sa.Integer(), nullable=False),
        sa.Column('outcome', sa.String(length=16), nullable=False),
        sa.Column('request_id', sa.String(length=64), nullable=True),
        sa.Column('duration_ms', sa.Integer(), nullable=False),
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_audit_events_workspace_created', 'audit_events', ['workspace_id', 'created_at'])
    op.create_index('ix_audit_events_actor_created', 'audit_events', ['actor_user_id', 'created_at'])

    op.add_column('llm_usage', sa.Column('error_type', sa.String(length=32), nullable=True))
    op.add_column('llm_usage', sa.Column('run_id', sa.String(length=64), nullable=True))
    op.add_column('llm_usage', sa.Column('request_id', sa.String(length=64), nullable=True))
    op.create_index(op.f('ix_llm_usage_run_id'), 'llm_usage', ['run_id'])


def downgrade() -> None:
    op.drop_index(op.f('ix_llm_usage_run_id'), table_name='llm_usage')
    op.drop_column('llm_usage', 'request_id')
    op.drop_column('llm_usage', 'run_id')
    op.drop_column('llm_usage', 'error_type')
    op.drop_index('ix_audit_events_actor_created', table_name='audit_events')
    op.drop_index('ix_audit_events_workspace_created', table_name='audit_events')
    op.drop_table('audit_events')
