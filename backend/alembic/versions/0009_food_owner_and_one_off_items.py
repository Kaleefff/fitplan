"""food_item.user_id and nutrition_log_custom_item (DB-18, FR-P13, FR-P14, D29)

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-01 20:00:00

food_item.user_id is NULL for a database food (seeded) and the owner's id for an own
food (FK to app_user, ON DELETE CASCADE), as exercise.user_id in 0004 (D26). UNIQUE
(name) becomes two partial unique indexes: database names stay unique exactly as
before; own names are unique per user after lower() among the user's active own foods,
and may repeat a database name, another user's name or a deactivated food's name (D29).
That index skips inactive rows, so user_id gets an index of its own for the cascade from
app_user. An own food never has a recognition_label (algorithms.md 11), a CHECK.

The two NO ACTION foreign keys that reference food_item become DEFERRABLE INITIALLY
DEFERRED (D29), for the reason given in 0004: with immediate checks, DELETE FROM
app_user would fail on meal_food_item (three levels down) while the cascade to the own
food (one level down) had already queued its check. Deleting an own food sets them
IMMEDIATE.

nutrition_log_custom_item holds the one-off products of a log (FR-P14), the values of
the eaten amount as entered; its rows go with their log.

The downgrade refuses while an own food or a one-off item exists: dropping the column
would turn an own food into a database food that every user sees, and dropping the
table would lose logged values.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009"
down_revision: str | Sequence[str] | None = "0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# NO ACTION foreign keys to food_item.id, as (table, constraint name)
FOOD_REFERENCES = (
    ("meal_food_item", "meal_food_item_food_item_id_fkey"),
    ("nutrition_log_food_item", "nutrition_log_food_item_food_item_id_fkey"),
)

REFUSE_IF_OWN_DATA = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM food_item WHERE user_id IS NOT NULL) THEN
        RAISE EXCEPTION 'food_item: own foods exist; delete them first';
    END IF;
    IF EXISTS (SELECT 1 FROM nutrition_log_custom_item) THEN
        RAISE EXCEPTION 'nutrition_log_custom_item: one-off items exist; delete them first';
    END IF;
END
$$
"""


def upgrade() -> None:
    op.add_column("food_item", sa.Column("user_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        op.f("food_item_user_id_fkey"),
        "food_item",
        "app_user",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_index("ix_food_item_user_id", "food_item", ["user_id"])
    # an own name may equal a database name, so the table-wide UNIQUE (name) goes
    op.drop_constraint(op.f("food_item_name_key"), "food_item", type_="unique")
    op.create_index(
        "ux_food_item_library_name",
        "food_item",
        ["name"],
        unique=True,
        postgresql_where=sa.text("user_id IS NULL"),
    )
    op.create_index(
        "ux_food_item_custom_name",
        "food_item",
        ["user_id", sa.text("lower(name)")],
        unique=True,
        postgresql_where=sa.text("user_id IS NOT NULL AND is_active"),
    )
    op.create_check_constraint(
        "food_item_custom_no_label_check",
        "food_item",
        "user_id IS NULL OR recognition_label IS NULL",
    )
    for table, constraint in FOOD_REFERENCES:
        op.execute(
            f"ALTER TABLE {table} ALTER CONSTRAINT {constraint} DEFERRABLE INITIALLY DEFERRED"
        )

    op.create_table(
        "nutrition_log_custom_item",
        sa.Column("id", sa.Integer(), sa.Identity(always=False), nullable=False),
        sa.Column("nutrition_log_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=150), nullable=False),
        sa.Column("grams", sa.Numeric(precision=6, scale=1), nullable=True),
        sa.Column("kcal", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("protein", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("fat", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.Column("carbs", sa.Numeric(precision=6, scale=2), nullable=False),
        sa.CheckConstraint("grams > 0"),
        sa.CheckConstraint("kcal >= 0"),
        sa.CheckConstraint("protein >= 0"),
        sa.CheckConstraint("fat >= 0"),
        sa.CheckConstraint("carbs >= 0"),
        sa.ForeignKeyConstraint(
            ["nutrition_log_id"],
            ["nutrition_log.id"],
            name=op.f("nutrition_log_custom_item_nutrition_log_id_fkey"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("nutrition_log_custom_item_pkey")),
    )
    op.create_index(
        "ix_nutrition_log_custom_item_nutrition_log_id",
        "nutrition_log_custom_item",
        ["nutrition_log_id"],
    )


def downgrade() -> None:
    op.execute(REFUSE_IF_OWN_DATA)
    op.drop_index(
        "ix_nutrition_log_custom_item_nutrition_log_id", table_name="nutrition_log_custom_item"
    )
    op.drop_table("nutrition_log_custom_item")
    for table, constraint in FOOD_REFERENCES:
        op.execute(f"ALTER TABLE {table} ALTER CONSTRAINT {constraint} NOT DEFERRABLE")
    op.drop_constraint("food_item_custom_no_label_check", "food_item", type_="check")
    op.drop_index("ux_food_item_custom_name", table_name="food_item")
    op.drop_index("ux_food_item_library_name", table_name="food_item")
    op.create_unique_constraint(op.f("food_item_name_key"), "food_item", ["name"])
    op.drop_index("ix_food_item_user_id", table_name="food_item")
    op.drop_constraint(op.f("food_item_user_id_fkey"), "food_item", type_="foreignkey")
    op.drop_column("food_item", "user_id")
