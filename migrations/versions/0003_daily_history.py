"""Store daily account statistics and attributed conversions.

Revision ID: 0003_daily_history
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_daily_history"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "history_profiles",
        sa.Column("client_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("currency", sa.String(12), nullable=False),
        sa.Column("vat", sa.String(12), nullable=False),
        sa.Column("attribution", sa.String(32), nullable=False),
        sa.Column("goals", sa.JSON(), nullable=False),
        sa.Column("date_from", sa.Date(), nullable=False),
        sa.Column("date_to", sa.Date(), nullable=False),
        sa.Column("last_success_at", sa.String(32)),
        sa.Column("revision", sa.Integer(), nullable=False),
    )
    op.create_table(
        "daily_account_stats",
        sa.Column("client_id", sa.Integer(), primary_key=True),
        sa.Column("currency", sa.String(12), primary_key=True),
        sa.Column("vat", sa.String(12), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("impressions", sa.Integer()),
        sa.Column("clicks", sa.Integer()),
        sa.Column("cost_micros", sa.Integer()),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("checked_at", sa.String(32), nullable=False),
    )
    op.create_table(
        "daily_goal_conversions",
        sa.Column("client_id", sa.Integer(), primary_key=True),
        sa.Column("currency", sa.String(12), primary_key=True),
        sa.Column("vat", sa.String(12), primary_key=True),
        sa.Column("attribution", sa.String(32), primary_key=True),
        sa.Column("goal_id", sa.Integer(), primary_key=True),
        sa.Column("day", sa.Date(), primary_key=True),
        sa.Column("conversions", sa.Integer()),
        sa.Column("complete", sa.Boolean(), nullable=False),
        sa.Column("checked_at", sa.String(32), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("daily_goal_conversions")
    op.drop_table("daily_account_stats")
    op.drop_table("history_profiles")
