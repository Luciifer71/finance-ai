"""indexes for transfer and refund matching (M11 performance)

Revision ID: 5e1a9c3b7d20
Revises: c4396ad9d251
Create Date: 2026-11-30 10:00:00

Found with `scripts/dev.py perf` (50,000 transactions) and EXPLAIN ANALYZE: right after
a 5,000-row import, transfer matching scanned the whole table once per candidate row.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "5e1a9c3b7d20"
down_revision: str | Sequence[str] | None = "c4396ad9d251"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Transfer matching: "same user, same amount, posted within 3 days of this row"
    # (app/services/transfers.py candidate_pairs) is one index range lookup.
    op.create_index(
        "ix_transactions_user_amount_posted",
        "transactions",
        ["user_id", "amount", "posted_on"],
    )
    # "Has this transaction been refunded?" (NOT EXISTS ... refund_of_id = id in transfer
    # matching, refund totals in app/services/refunds.py). Only refunds have the column set.
    op.create_index(
        "ix_transactions_refund_of",
        "transactions",
        ["refund_of_id"],
        postgresql_where=sa.text("refund_of_id IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_refund_of", table_name="transactions")
    op.drop_index("ix_transactions_user_amount_posted", table_name="transactions")
