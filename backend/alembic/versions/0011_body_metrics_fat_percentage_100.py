"""body_metrics.fat_percentage holds 100 (B-17, FR-R1; openapi.yaml BodyMetricsInput)

Revision ID: 0011
Revises: 0010
Create Date: 2026-12-05 12:10:00

The CHECK of the baseline allows 0-100 and the contract allows 100, but NUMERIC(4, 2)
stops at 99.99. NUMERIC(5, 2) stores 100.00, so the API, the column and the contract
agree on 0-100. The CHECK is unchanged.

The downgrade refuses while a measurement holds 100: NUMERIC(4, 2) cannot store it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0011"
down_revision: str | Sequence[str] | None = "0010"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REFUSE_IF_100 = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM body_metrics WHERE fat_percentage >= 100) THEN
        RAISE EXCEPTION 'body_metrics: a fat_percentage of 100 exists; change it first';
    END IF;
END
$$
"""


def upgrade() -> None:
    op.alter_column(
        "body_metrics",
        "fat_percentage",
        type_=sa.Numeric(5, 2),
        existing_type=sa.Numeric(4, 2),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.execute(REFUSE_IF_100)
    op.alter_column(
        "body_metrics",
        "fat_percentage",
        type_=sa.Numeric(4, 2),
        existing_type=sa.Numeric(5, 2),
        existing_nullable=True,
    )
