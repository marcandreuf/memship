"""The #518 account-switch collapse, run for real against a throwaway database.

The rest of the suite builds its schema with ``create_all``, so it never sees
this revision's data movement at all. This module proves it, and it exists for
one specific reason: **the migration builds a partial unique index over
``NOT is_locked``, and that index can only build if the backfill made
``NOT is_locked`` select exactly the rows the old ``WHERE is_active`` index
selected.** Get that wrong and the failure happens during somebody's upgrade,
not here.

The dangerous row is the one with ``is_active IS NULL``. ``users.is_active`` was
nullable with no server default, and ``WHERE is_active`` does not index NULL, so
such a row sat *outside* the old unique index and could legally share its party
with an active login. A backfill keyed on ``is_active = false`` would leave it
unlocked, put it *inside* the new index, and fail on the duplicate. So the
fixture below seeds exactly that pair.

``test_migration_round_trip.py`` does not cover this. It walks v2.19.0 to
v3.0.0, and this revision is several steps past that chain's head, so the
down-and-back-up that caught #474 and #475 has to be done here.
"""

import os

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config

from app.core.config import settings

BEFORE = "9eb3195512c9"
COLLAPSE = "d4b7c1e95a62"

BASE_URL = os.getenv("DATABASE_TEST_URL", settings.DATABASE_TEST_URL)
_WORKER = os.getenv("PYTEST_XDIST_WORKER", "master")
SCRATCH = f"memship_account_switch_test_{_WORKER}"

ADMIN_REASON = "Locked by hand, for conduct"


def _server_url() -> str:
    return BASE_URL.rsplit("/", 1)[0] + "/postgres"


def _scratch_url() -> str:
    return BASE_URL.rsplit("/", 1)[0] + f"/{SCRATCH}"


def _alembic_to(revision: str, *, down: bool = False) -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", _scratch_url())
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = _scratch_url()
    try:
        (command.downgrade if down else command.upgrade)(cfg, revision)
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


@pytest.fixture(scope="module")
def scratch_db():
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the migration test: {exc}")

    engine = sa.create_engine(_scratch_url())
    yield engine

    engine.dispose()
    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
    admin.dispose()


def _party(conn, name, email):
    pid = conn.execute(
        sa.text(
            "INSERT INTO party (kind, display_name, email) "
            "VALUES ('person', :n, :e) RETURNING id"
        ),
        {"n": name, "e": email},
    ).scalar_one()
    conn.execute(
        sa.text(
            "INSERT INTO persons (party_id, first_name, last_name) "
            "VALUES (:p, :n, 'Case')"
        ),
        {"p": pid, "n": name},
    )
    return pid


def _user(conn, party_id, email, *, is_active, is_locked=None, locked_reason=None):
    return conn.execute(
        sa.text(
            "INSERT INTO users (party_id, email, password_hash, is_active, "
            "                   is_locked, locked_reason) "
            "VALUES (:p, :e, 'x', :a, :l, :r) RETURNING id"
        ),
        {
            "p": party_id,
            "e": email,
            "a": is_active,
            "l": is_locked,
            "r": locked_reason,
        },
    ).scalar_one()


@pytest.fixture(scope="module")
def seeded(scratch_db):
    """Every population that reaches ``is_active IS NOT TRUE``, before the collapse."""
    _alembic_to(BEFORE)

    ids = {}
    with scratch_db.begin() as conn:
        p = _party(conn, "Active", "active@example.org")
        ids["active"] = _user(conn, p, "active@example.org", is_active=True)

        # Switched off by an administrator, and already carrying a real lock
        # reason: the row the downgrade must not lose and the re-upgrade must
        # not overwrite.
        p = _party(conn, "Handlocked", "handlocked@example.org")
        ids["handlocked"] = _user(
            conn, p, "handlocked@example.org",
            is_active=False, is_locked=True, locked_reason=ADMIN_REASON,
        )

        # Switched off, with nothing saying why. The generic reason case.
        p = _party(conn, "Plainoff", "plainoff@example.org")
        ids["plainoff"] = _user(conn, p, "plainoff@example.org", is_active=False)

        # The repoint duplicate: two logins on one party, the loser deactivated
        # and kept as history (ADR 0003).
        p = _party(conn, "Shared", "winner@example.org")
        ids["winner"] = _user(conn, p, "winner@example.org", is_active=True)
        ids["loser"] = _user(conn, p, "loser@example.org", is_active=False)

        # The row that breaks a careless backfill: is_active NULL, sharing a
        # party with an active login. Outside the old partial index because
        # `WHERE is_active` does not index NULL.
        p = _party(conn, "Nullshare", "nullwinner@example.org")
        ids["nullwinner"] = _user(conn, p, "nullwinner@example.org", is_active=True)
        ids["nullshare"] = _user(conn, p, "nullshare@example.org", is_active=None)

    _alembic_to(COLLAPSE)
    return ids


def _row(conn, user_id):
    return conn.execute(
        sa.text("SELECT * FROM users WHERE id = :i"), {"i": user_id}
    ).mappings().one()


class TestTheCollapse:
    def test_the_old_column_is_gone(self, scratch_db, seeded):
        with scratch_db.connect() as conn:
            cols = {
                r[0]
                for r in conn.execute(
                    sa.text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'users'"
                    )
                )
            }
        assert "is_active" not in cols
        assert {"is_locked", "locked_at", "locked_reason"} <= cols

    def test_unlocked_is_exactly_what_active_used_to_be(self, scratch_db, seeded):
        """The correctness condition, asserted directly.

        Everything seeded as `is_active=True` is unlocked; everything seeded
        false *or NULL* is locked.
        """
        with scratch_db.connect() as conn:
            unlocked = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT id FROM users WHERE NOT is_locked")
                )
            }
        assert unlocked == {
            seeded["active"],
            seeded["winner"],
            seeded["nullwinner"],
        }

    def test_the_null_row_was_locked_rather_than_left_unlocked(self, scratch_db, seeded):
        """The whole reason the backfill keys on `IS NOT TRUE`.

        Left unlocked, this row would have shared its party with an unlocked
        login and the new unique index would have refused to build.
        """
        with scratch_db.connect() as conn:
            assert _row(conn, seeded["nullshare"])["is_locked"] is True

    def test_the_column_is_no_longer_a_tri_state(self, scratch_db, seeded):
        with scratch_db.connect() as conn:
            nullable, default = conn.execute(
                sa.text(
                    "SELECT is_nullable, column_default FROM information_schema.columns "
                    "WHERE table_name = 'users' AND column_name = 'is_locked'"
                )
            ).one()
        assert nullable == "NO"
        assert "false" in (default or "")

    def test_an_administrators_reason_is_left_alone(self, scratch_db, seeded):
        with scratch_db.connect() as conn:
            assert _row(conn, seeded["handlocked"])["locked_reason"] == ADMIN_REASON

    def test_the_reasons_state_what_is_observable(self, scratch_db, seeded):
        """A row sharing a party is described as that. One that is merely off
        is not guessed at, because nothing in the row says which of the two
        remaining populations it belongs to."""
        with scratch_db.connect() as conn:
            loser = _row(conn, seeded["loser"])["locked_reason"]
            plain = _row(conn, seeded["plainoff"])["locked_reason"]
        assert "another login shares this party" in loser
        assert "was not active" in plain

    def test_the_new_index_replaced_the_old_one(self, scratch_db, seeded):
        with scratch_db.connect() as conn:
            names = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT indexname FROM pg_indexes WHERE tablename = 'users'")
                )
            }
        assert "uq_users_one_unlocked_per_party" in names
        assert "idx_users_is_locked" in names
        assert "uq_users_one_active_per_party" not in names
        assert "idx_users_is_active" not in names

    def test_the_index_still_forbids_two_unlocked_logins_on_one_party(
        self, scratch_db, seeded
    ):
        """The invariant ADR 0003 item 5 states, now expressed on the lock.

        Inserted without naming ``is_locked`` at all, so the server default is
        what makes the row unlocked. That is the case the old schema could not
        express: its default was Python-side only, so a row written outside the
        ORM arrived NULL and escaped the index.
        """
        with scratch_db.connect() as conn:
            party_id = conn.execute(
                sa.text("SELECT party_id FROM users WHERE id = :i"),
                {"i": seeded["active"]},
            ).scalar_one()
        with pytest.raises(sa.exc.IntegrityError):
            with scratch_db.begin() as conn:
                conn.execute(
                    sa.text(
                        "INSERT INTO users (party_id, email, password_hash) "
                        "VALUES (:p, 'second@example.org', 'x')"
                    ),
                    {"p": party_id},
                )


class TestTheRoundTrip:
    """Down and back up, which is what #474 and #475 cost by being skipped."""

    def test_the_round_trip_restores_and_loses_nothing(self, scratch_db, seeded):
        _alembic_to(BEFORE, down=True)

        with scratch_db.connect() as conn:
            cols = {
                r[0]
                for r in conn.execute(
                    sa.text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name = 'users'"
                    )
                )
            }
            assert "is_active" in cols

            # is_active comes back as the inverse of the lock...
            active = {
                r[0]
                for r in conn.execute(sa.text("SELECT id FROM users WHERE is_active"))
            }
            assert active == {
                seeded["active"],
                seeded["winner"],
                seeded["nullwinner"],
            }
            # ...and the lock columns are deliberately left in place, which is
            # what makes the re-upgrade lossless.
            assert _row(conn, seeded["handlocked"])["locked_reason"] == ADMIN_REASON

            nullable = conn.execute(
                sa.text(
                    "SELECT is_nullable FROM information_schema.columns "
                    "WHERE table_name = 'users' AND column_name = 'is_locked'"
                )
            ).scalar_one()
            assert nullable == "YES"

            names = {
                r[0]
                for r in conn.execute(
                    sa.text("SELECT indexname FROM pg_indexes WHERE tablename = 'users'")
                )
            }
            assert "uq_users_one_active_per_party" in names
            assert "uq_users_one_unlocked_per_party" not in names

        # And back up. The administrator's reason must survive a second pass of
        # the backfill rather than being replaced by the generic text.
        _alembic_to(COLLAPSE)
        with scratch_db.connect() as conn:
            assert _row(conn, seeded["handlocked"])["locked_reason"] == ADMIN_REASON
            assert _row(conn, seeded["plainoff"])["locked_reason"] is not None
