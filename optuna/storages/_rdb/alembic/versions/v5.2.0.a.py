"""Add retry_trials table for idempotent heartbeat-stale trial retries

Revision ID: v5.2.0.a
Revises: v3.2.0.a
Create Date: 2026-12-06 00:00:00.000000

"""

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision = "v5.2.0.a"
down_revision = "v3.2.0.a"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "retry_trials",
        sa.Column("retry_trial_id", sa.Integer(), nullable=False),
        sa.Column("study_id", sa.Integer(), nullable=False),
        sa.Column("failed_trial_id", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["study_id"], ["studies.study_id"]),
        sa.ForeignKeyConstraint(["retry_trial_id"], ["trials.trial_id"]),
        sa.ForeignKeyConstraint(["failed_trial_id"], ["trials.trial_id"]),
        sa.PrimaryKeyConstraint("retry_trial_id"),
        sa.UniqueConstraint("study_id", "failed_trial_id"),
    )


def downgrade():
    op.drop_table("retry_trials")
