"""app_user.email lowercased as a whole (B-03, FR-U1; api-rules.md "Auth and account")

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-05 12:00:00

The API lowercases the whole email on register, login and email change; this revision
lowercases the emails stored before that, so every stored email is in the same form.

The upgrade stops, changing nothing, when two accounts have emails equal after lower()
(ux_app_user_email_lower of 0006 prevents it, unless that index was dropped by hand):
the message names the account ids, not the emails. The downgrade changes nothing: the
case the client once sent is not kept anywhere.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0010"
down_revision: str | Sequence[str] | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

REFUSE_CASE_DUPLICATES = """
DO $$
DECLARE
    accounts text;
BEGIN
    SELECT string_agg(ids, '; ') INTO accounts
    FROM (
        SELECT array_agg(id ORDER BY id)::text AS ids
        FROM app_user
        GROUP BY lower(email)
        HAVING count(*) > 1
    ) AS d;
    IF accounts IS NOT NULL THEN
        RAISE EXCEPTION 'app_user: accounts % have emails equal after lower(); '
            'merge or change them first', accounts;
    END IF;
END
$$
"""


def upgrade() -> None:
    op.execute(REFUSE_CASE_DUPLICATES)
    op.execute("UPDATE app_user SET email = lower(email) WHERE email <> lower(email)")


def downgrade() -> None:
    pass
