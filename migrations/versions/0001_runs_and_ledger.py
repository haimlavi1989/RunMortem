"""Runs, run metrics and the processed-messages ledger.

Revision ID: 0001
Revises:
Create Date: 2026-12-12
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SHA256_HEX = r"^[0-9a-f]{64}$"


def upgrade() -> None:
    # Dedupe ledger: a row here means the event's effect is committed (ADR 0002).
    op.create_table(
        "processed_messages",
        sa.Column("event_id", sa.Text, primary_key=True),
        sa.Column("event_type", sa.Text, nullable=False),
        sa.Column("message_id", sa.Text, nullable=False),
        sa.Column(
            "processed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(f"event_id ~ '{SHA256_HEX}'", name="event_id_is_sha256"),
    )

    op.create_table(
        "runs",
        sa.Column("run_id", sa.Text, primary_key=True),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        # Promoted from config because baselines are looked up by them.
        sa.Column("model", sa.Text, nullable=False),
        sa.Column("backend", sa.Text, nullable=False),
        sa.Column("hardware", sa.Text, nullable=False),
        sa.Column("config", JSONB, nullable=False),
        sa.Column("error_message", sa.Text),
        sa.Column("results_sha256", sa.Text, nullable=False),
        sa.Column("logs_sha256", sa.Text, nullable=False),
        sa.Column("results_uri", sa.Text, nullable=False),
        sa.Column(
            "ingested_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint("status IN ('succeeded', 'failed')", name="status_known"),
        sa.CheckConstraint(f"run_id ~ '{SHA256_HEX}'", name="run_id_is_sha256"),
    )
    op.create_index("runs_baseline_lookup", "runs", ["model", "backend", "hardware", "occurred_at"])

    op.create_table(
        "run_metrics",
        sa.Column(
            "run_id",
            sa.Text,
            sa.ForeignKey("runs.run_id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("requests_completed", sa.Integer, nullable=False),
        sa.Column("requests_failed", sa.Integer, nullable=False),
        sa.Column("ttft_ms_p50", sa.Double),
        sa.Column("ttft_ms_p95", sa.Double),
        sa.Column("itl_ms_p50", sa.Double),
        sa.Column("itl_ms_p95", sa.Double),
        sa.Column("request_latency_ms_p50", sa.Double),
        sa.Column("request_latency_ms_p95", sa.Double),
        sa.Column("output_tokens_per_s", sa.Double),
    )


def downgrade() -> None:
    op.drop_table("run_metrics")
    op.drop_index("runs_baseline_lookup", table_name="runs")
    op.drop_table("runs")
    op.drop_table("processed_messages")
