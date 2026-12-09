"""initial: settings, runs, calls

Revision ID: 0001
Revises:
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("settings",
                    sa.Column("key", sa.String(), primary_key=True),
                    sa.Column("value", sa.String(), nullable=False))
    op.create_table("runs",
                    sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("take", sa.String(), nullable=False),
                    sa.Column("started_at", sa.DateTime(), nullable=False),
                    sa.Column("ended_at", sa.DateTime(), nullable=True),
                    sa.Column("mode", sa.String(), nullable=False),
                    sa.Column("take_mode", sa.String(), nullable=False),
                    sa.Column("fps", sa.Float(), nullable=False),
                    sa.Column("source", sa.String(), nullable=False),
                    sa.Column("engine_version", sa.String(), nullable=False),
                    sa.Column("status", sa.String(), nullable=False),
                    sa.Column("error", sa.String(), nullable=True),
                    sa.Column("n_events", sa.Integer(), nullable=False, server_default="0"))
    op.create_table("calls",
                    sa.Column("id", sa.Integer(), primary_key=True),
                    sa.Column("run_id", sa.Integer(), sa.ForeignKey("runs.id"), nullable=False),
                    sa.Column("event", sa.Integer(), nullable=False),
                    sa.Column("rally", sa.Integer(), nullable=False),
                    sa.Column("t", sa.Float(), nullable=False),
                    sa.Column("t_s", sa.Float(), nullable=False),
                    sa.Column("half", sa.String(), nullable=False),
                    sa.Column("call", sa.String(), nullable=False),
                    sa.Column("signed_distance", sa.Float(), nullable=False),
                    sa.Column("x", sa.Float(), nullable=False),
                    sa.Column("z", sa.Float(), nullable=False),
                    sa.Column("cams", sa.String(), nullable=False),
                    sa.Column("flags", sa.String(), nullable=False),
                    sa.Column("rejected", sa.String(), nullable=False),
                    sa.Column("delay_s", sa.Float(), nullable=False),
                    sa.Column("emit_frame", sa.Integer(), nullable=False))
    op.create_index("ix_calls_run_id", "calls", ["run_id"])


def downgrade() -> None:
    op.drop_index("ix_calls_run_id", table_name="calls")
    op.drop_table("calls")
    op.drop_table("runs")
    op.drop_table("settings")
