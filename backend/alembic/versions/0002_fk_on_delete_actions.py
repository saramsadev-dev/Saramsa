"""Enforce foreign-key ON DELETE actions in the database.

Django emulated CASCADE / SET_NULL in Python and created every foreign key as
plain ``DEFERRABLE INITIALLY DEFERRED`` with no ON DELETE action. SQLAlchemy
(and bulk ``DELETE`` statements) rely on the database instead, so each foreign
key is re-created with the action the Django model declared. On a database
created from 0001 the constraints already have the actions; re-creating them is
harmless.

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

# (constraint, table, column, referenced table, referenced column, on delete)
FOREIGN_KEYS = [
    ('oauth_states_user_id_a0715194_fk_users_id', 'oauth_states', 'user_id', 'users', 'id', 'CASCADE'),
    ('organizations_created_by_user_id_ca7323f9_fk_users_id', 'organizations', 'created_by_user_id', 'users', 'id', 'SET NULL'),
    ('integrations_user_id_8162b4e4_fk_users_id', 'integrations', 'user_id', 'users', 'id', 'CASCADE'),
    ('integrations_organization_id_b67edbe5_fk_organizations_id', 'integrations', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('organization_invites_organization_id_0a90a678_fk_organizat', 'organization_invites', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('organization_invites_accepted_by_id_e673671c_fk_users_id', 'organization_invites', 'accepted_by_id', 'users', 'id', 'SET NULL'),
    ('organization_invites_invited_by_id_8e5809f4_fk_users_id', 'organization_invites', 'invited_by_id', 'users', 'id', 'SET NULL'),
    ('organization_memberships_user_id_6319c433_fk_users_id', 'organization_memberships', 'user_id', 'users', 'id', 'CASCADE'),
    ('organization_members_organization_id_751136d1_fk_organizat', 'organization_memberships', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('projects_user_id_155ff78a_fk_users_id', 'projects', 'user_id', 'users', 'id', 'CASCADE'),
    ('projects_organization_id_47aa5be7_fk_organizations_id', 'projects', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('prompt_overrides_organization_id_5595c489_fk_organizations_id', 'prompt_overrides', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('prompt_overrides_updated_by_user_id_d922d555_fk_users_id', 'prompt_overrides', 'updated_by_user_id', 'users', 'id', 'SET NULL'),
    ('analysis_user_id_5382dacb_fk_users_id', 'analysis', 'user_id', 'users', 'id', 'CASCADE'),
    ('analysis_project_id_bbce39d7_fk_projects_id', 'analysis', 'project_id', 'projects', 'id', 'CASCADE'),
    ('comment_extractions_user_id_e6737972_fk_users_id', 'comment_extractions', 'user_id', 'users', 'id', 'CASCADE'),
    ('comment_extractions_project_id_4eab6a7d_fk_projects_id', 'comment_extractions', 'project_id', 'projects', 'id', 'CASCADE'),
    ('feedback_sources_user_id_997c8c76_fk_users_id', 'feedback_sources', 'user_id', 'users', 'id', 'CASCADE'),
    ('feedback_sources_organization_id_fec49962_fk_organizations_id', 'feedback_sources', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('feedback_sources_project_id_288afd80_fk_projects_id', 'feedback_sources', 'project_id', 'projects', 'id', 'CASCADE'),
    ('ingestion_schedules_project_id_d6e35bca_fk_projects_id', 'ingestion_schedules', 'project_id', 'projects', 'id', 'CASCADE'),
    ('insight_reviews_project_id_1b12c0ce_fk_projects_id', 'insight_reviews', 'project_id', 'projects', 'id', 'CASCADE'),
    ('insight_rules_project_id_2164a3df_fk_projects_id', 'insight_rules', 'project_id', 'projects', 'id', 'CASCADE'),
    ('insights_user_id_e7894616_fk_users_id', 'insights', 'user_id', 'users', 'id', 'CASCADE'),
    ('insights_project_id_101d8894_fk_projects_id', 'insights', 'project_id', 'projects', 'id', 'CASCADE'),
    ('project_last_viewed_user_id_c9c055c2_fk_users_id', 'project_last_viewed', 'user_id', 'users', 'id', 'CASCADE'),
    ('project_last_viewed_project_id_329fcc7d_fk_projects_id', 'project_last_viewed', 'project_id', 'projects', 'id', 'CASCADE'),
    ('project_roles_user_id_efd6a4e2_fk_users_id', 'project_roles', 'user_id', 'users', 'id', 'CASCADE'),
    ('project_roles_project_id_2645eb13_fk_projects_id', 'project_roles', 'project_id', 'projects', 'id', 'CASCADE'),
    ('slack_feedback_items_organization_id_52621f8a_fk_organizat', 'slack_feedback_items', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('slack_feedback_items_project_id_a841426e_fk_projects_id', 'slack_feedback_items', 'project_id', 'projects', 'id', 'CASCADE'),
    ('slack_feedback_items_user_id_9b6b6615_fk_users_id', 'slack_feedback_items', 'user_id', 'users', 'id', 'CASCADE'),
    ('taxonomies_project_id_3d0a77b7_fk_projects_id', 'taxonomies', 'project_id', 'projects', 'id', 'CASCADE'),
    ('uploads_user_id_bea780f6_fk_users_id', 'uploads', 'user_id', 'users', 'id', 'CASCADE'),
    ('uploads_project_id_c55eee6d_fk_projects_id', 'uploads', 'project_id', 'projects', 'id', 'CASCADE'),
    ('usage_project_id_55d1a639_fk_projects_id', 'usage', 'project_id', 'projects', 'id', 'CASCADE'),
    ('usage_user_id_4b0190b0_fk_users_id', 'usage', 'user_id', 'users', 'id', 'CASCADE'),
    ('user_data_project_id_b74d0ad1_fk_projects_id', 'user_data', 'project_id', 'projects', 'id', 'CASCADE'),
    ('user_data_user_id_11b692a9_fk_users_id', 'user_data', 'user_id', 'users', 'id', 'CASCADE'),
    ('user_stories_project_id_a4ca35cf_fk_projects_id', 'user_stories', 'project_id', 'projects', 'id', 'CASCADE'),
    ('user_stories_user_id_46ed3a23_fk_users_id', 'user_stories', 'user_id', 'users', 'id', 'CASCADE'),
    ('work_item_quality_rules_project_id_690ac4df_fk_projects_id', 'work_item_quality_rules', 'project_id', 'projects', 'id', 'CASCADE'),
    ('asana_task_mappings_insight_id_ad24e844_fk_insights_id', 'asana_task_mappings', 'insight_id', 'insights', 'id', 'CASCADE'),
    ('asana_task_mappings_integration_id_11733d21_fk_integrations_id', 'asana_task_mappings', 'integration_id', 'integrations', 'id', 'CASCADE'),
    ('asana_task_mappings_organization_id_b5853d53_fk_organizat', 'asana_task_mappings', 'organization_id', 'organizations', 'id', 'CASCADE'),
    ('work_item_candidates_user_story_id_79c53a25_fk_user_stories_id', 'work_item_candidates', 'user_story_id', 'user_stories', 'id', 'CASCADE'),
    ('work_item_candidates_project_id_7dadc3c3_fk_projects_id', 'work_item_candidates', 'project_id', 'projects', 'id', 'CASCADE'),
]


def upgrade() -> None:
    for name, table, column, ref_table, ref_column, ondelete in FOREIGN_KEYS:
        op.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS "{name}"')
        op.execute(
            f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" FOREIGN KEY ("{column}") '
            f'REFERENCES "{ref_table}" ("{ref_column}") ON DELETE {ondelete}'
        )


def downgrade() -> None:
    for name, table, column, ref_table, ref_column, _ondelete in FOREIGN_KEYS:
        op.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT IF EXISTS "{name}"')
        op.execute(
            f'ALTER TABLE "{table}" ADD CONSTRAINT "{name}" FOREIGN KEY ("{column}") '
            f'REFERENCES "{ref_table}" ("{ref_column}") DEFERRABLE INITIALLY DEFERRED'
        )
