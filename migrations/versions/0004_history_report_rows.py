"""Distinguish returned conversion rows from unavailable values.

Revision ID: 0004_history_report_rows
Revises: 0003_daily_history
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_history_report_rows"
down_revision = "0003_daily_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("daily_goal_conversions", sa.Column("row_received", sa.Boolean()))
    # A complete legacy check had a report row. Incomplete checks did not record this distinction.
    op.execute("UPDATE daily_goal_conversions SET row_received = 1 WHERE complete = 1")


def downgrade() -> None:
    op.drop_column("daily_goal_conversions", "row_received")
