"""training_plan.source and diet_plan.source: generated or own plans (DB-17, FR-P11, FR-P12, D28)

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-01 12:00:00

D28: an own plan reuses the plan tables; `source` tells it from a generated one. The
column is NOT NULL with the default 'generated', so every existing plan becomes a
generated plan and the generator's inserts need no change. `source` never changes after
creation (algorithms.md 13.3).

The downgrade drops both columns, then the type; own plans stay as plain plans.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0008"
down_revision: str | Sequence[str] | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

PLAN_TABLES = ("training_plan", "diet_plan")
PLAN_SOURCE = postgresql.ENUM("generated", "custom", name="plan_source", create_type=False)


def upgrade() -> None:
    PLAN_SOURCE.create(op.get_bind())
    for table in PLAN_TABLES:
        op.add_column(
            table,
            sa.Column("source", PLAN_SOURCE, nullable=False, server_default=sa.text("'generated'")),
        )


def downgrade() -> None:
    for table in PLAN_TABLES:
        op.drop_column(table, "source")
    PLAN_SOURCE.drop(op.get_bind())
