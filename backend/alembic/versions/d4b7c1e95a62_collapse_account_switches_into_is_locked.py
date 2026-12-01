"""Collapse the two account switches into users.is_locked

Revision ID: d4b7c1e95a62
Revises: 9eb3195512c9
Create Date: 2026-12-01

``#518``. The product had two switches for one concept. ``users.is_locked`` had
a name, a ``locked_reason`` beside it and three readers, and **no code path
wrote it**; ``users.is_active`` had an endpoint and no reason. Both stopped the
same things, and the only visible difference was the message a refused sign-in
got. The lock survives: what an administrator does has a name and a cause, and
"active" is a state rather than an action.

**The correctness condition for this revision, in one sentence: after the
backfill, ``NOT is_locked`` must select exactly the rows the old
``WHERE is_active`` index selected.** Everything below is ordered around it,
because step 3 builds a partial unique index over that predicate and it can
only build if the old invariant held.

That is why the backfill keys on ``is_active IS NOT TRUE`` and not on
``is_active = false``. ``users.is_active`` was nullable with no server default,
so a row could hold NULL; ``WHERE is_active`` does **not** index NULL, so such a
row was outside the old unique index and could legally share a ``party_id``
with an active login. Had the backfill left it unlocked it would have been
*inside* the new index, two unlocked rows would have shared a party, and the
index build would have failed here, during somebody's upgrade.

Those NULL rows lose nothing by being locked. ``authenticate_user`` filtered
``is_active == True`` and NULL is not True, so they could never sign in. This
makes an existing fact explicit rather than changing behaviour.

**The reasons written below state what is observable, not what is inferred.**
Three populations arrive at ``is_active IS NOT TRUE``: duplicate logins the
party repoint deactivated and kept as history (ADR 0003), self-registrations
staff rejected, and accounts an administrator switched off. Nothing in a row
says which of the last two it is, so the text does not guess. A row sharing its
party with another login is described as exactly that.

**The downgrade is lossless on purpose.** It recreates ``is_active`` as
``NOT is_locked`` and leaves ``is_locked``, ``locked_at`` and ``locked_reason``
untouched, so a re-upgrade finds every such row already locked, skips it, and
never overwrites a real administrator's reason with a generic one. It also
restores the column's nullability and default, so the schema returns to its
baseline.

``test_migration_round_trip.py`` does **not** cover this: it walks v2.19.0 to
v3.0.0 and this revision is several steps past that chain's head. The
down-and-back-up is therefore asserted in
``tests/integration/test_account_switch_collapse_migration.py``, which also
seeds the ``is_active IS NULL`` row that a backfill keyed on ``= false`` would
leave unlocked. Both exist because two downgrade defects (``#474``, ``#475``)
shipped when nothing round-tripped.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d4b7c1e95a62"
down_revision: Union[str, None] = "9eb3195512c9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_SHARES_PARTY = (
    "Locked by the account-switch collapse: another login shares this party"
    " (memship#518)"
)
_WAS_NOT_ACTIVE = (
    "Locked by the account-switch collapse: the account was not active"
    " (memship#518)"
)


def upgrade() -> None:
    # 1. Carry the old flag over. `IS NOT TRUE` catches the NULL rows too; see
    #    the correctness condition in the docstring.
    op.execute(
        sa.text(
            """
            UPDATE users u
               SET is_locked = true,
                   locked_at = now(),
                   locked_reason = CASE
                       WHEN EXISTS (
                           SELECT 1 FROM users o
                            WHERE o.party_id = u.party_id AND o.id <> u.id
                       ) THEN :shares
                       ELSE :inactive
                   END
             WHERE u.is_active IS NOT TRUE
               AND u.is_locked IS NOT TRUE
            """
        ).bindparams(shares=_SHARES_PARTY, inactive=_WAS_NOT_ACTIVE)
    )

    # 2. The surviving switch stops being a tri-state.
    op.execute("UPDATE users SET is_locked = false WHERE is_locked IS NULL")
    op.alter_column(
        "users",
        "is_locked",
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.text("false"),
    )

    # 3. Swap the indexes. Only safe after step 1.
    op.drop_index("uq_users_one_active_per_party", table_name="users")
    op.drop_index("idx_users_is_active", table_name="users")
    op.create_index(
        "uq_users_one_unlocked_per_party",
        "users",
        ["party_id"],
        unique=True,
        postgresql_where=sa.text("NOT is_locked"),
    )
    op.create_index("idx_users_is_locked", "users", ["is_locked"])

    # 4. And the duplicate is gone.
    op.drop_column("users", "is_active")


def downgrade() -> None:
    op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=True))
    # Recreated from the lock, and the lock columns are deliberately left as
    # they are, so a re-upgrade is a no-op for every row this touches.
    op.execute("UPDATE users SET is_active = NOT is_locked")

    op.drop_index("uq_users_one_unlocked_per_party", table_name="users")
    op.drop_index("idx_users_is_locked", table_name="users")
    op.create_index(
        "uq_users_one_active_per_party",
        "users",
        ["party_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index("idx_users_is_active", "users", ["is_active"])

    op.alter_column(
        "users",
        "is_locked",
        existing_type=sa.Boolean(),
        nullable=True,
        server_default=None,
    )
