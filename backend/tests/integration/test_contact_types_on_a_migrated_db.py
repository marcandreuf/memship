"""Contact types on a database the migrations built, not `create_all` (#709).

**This file exists because the rest of the suite cannot see the defect it
covers.** `conftest.create_test_tables` builds the schema with
`Base.metadata.create_all`, so no migration ever runs, so `contact_types` is
empty when the seeder looks at it, so the old count-and-return guard created
all seven types and everything passed. On a real installation the migrations run
first and leave rows behind, the guard saw a non-empty table, and six of the
seven were never created — a member typed a phone number into their profile and
watched it vanish.

The seam is therefore the alembic CLI against a throwaway database, the same
harness `test_migration_round_trip.py` uses and for the same reason: nothing
else reproduces what an installation actually is.
"""

import os

import pytest
import sqlalchemy as sa
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

from app.cli.seed import CONTACT_TYPES, MEMBER_CONTACTS, seed_contact_types
from app.core.config import settings

BASE_URL = os.getenv("DATABASE_TEST_URL", settings.DATABASE_TEST_URL)
_WORKER = os.getenv("PYTEST_XDIST_WORKER", "master")
SCRATCH = f"memship_contact_types_test_{_WORKER}"

# Inserted by migrations rather than by the seeder: `phone_main` and `website`
# come from 7b3c9e2a4d51 with the club's own contact details, `email_main` from
# c8e4a7b2f193. These are what made the table non-empty before the seeder ran.
MIGRATION_SEEDED = {"phone_main", "website", "email_main"}


def _server_url() -> str:
    return BASE_URL.rsplit("/", 1)[0] + "/postgres"


def _scratch_url() -> str:
    return BASE_URL.rsplit("/", 1)[0] + f"/{SCRATCH}"


def _upgrade_to_head() -> None:
    cfg = Config("alembic.ini")
    cfg.set_main_option("sqlalchemy.url", _scratch_url())
    previous = os.environ.get("DATABASE_URL")
    os.environ["DATABASE_URL"] = _scratch_url()
    try:
        command.upgrade(cfg, "head")
    finally:
        if previous is None:
            os.environ.pop("DATABASE_URL", None)
        else:
            os.environ["DATABASE_URL"] = previous


@pytest.fixture
def migrated_db():
    """A database built the way an installation is: migrations, from zero."""
    admin = sa.create_engine(_server_url(), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
            conn.execute(sa.text(f'CREATE DATABASE "{SCRATCH}"'))
    except sa.exc.OperationalError as exc:
        pytest.skip(f"no database server for the migrated-database test: {exc}")

    _upgrade_to_head()
    engine = sa.create_engine(_scratch_url())
    yield engine

    engine.dispose()
    with admin.connect() as conn:
        conn.execute(sa.text(f'DROP DATABASE IF EXISTS "{SCRATCH}" WITH (FORCE)'))
    admin.dispose()


def _codes(engine) -> set[str]:
    with engine.connect() as conn:
        return {c for (c,) in conn.execute(sa.text("SELECT code FROM contact_types"))}


class TestTheMigrationRepairsAnExistingInstallation:
    def test_every_seeded_type_is_present_without_the_seeder_running(self, migrated_db):
        """The #709 repair for installations already created on v3.0.1 or later.

        Upgrading does not run the seeder, so the backfill migration is the only
        thing those installations will execute. Nothing below has seeded.
        """
        codes = _codes(migrated_db)

        for code, _name, _desc, _channel, _order in CONTACT_TYPES:
            assert code in codes, f"{code} missing on a migrated database"

    def test_the_club_contact_types_are_still_there(self, migrated_db):
        """The backfill must not disturb what the earlier migrations inserted."""
        assert MIGRATION_SEEDED <= _codes(migrated_db)

    def test_phone_mobile_exists_which_is_the_reported_symptom(self, migrated_db):
        """`PUT /members/me/profile` looks this up and silently skips the write
        when it is absent, which is what discarded a member's phone number."""
        with migrated_db.connect() as conn:
            row = conn.execute(
                sa.text(
                    "SELECT channel, is_active FROM contact_types "
                    "WHERE code = 'phone_mobile'"
                )
            ).one()
        assert row.channel == "phone"
        assert row.is_active is True


class TestTheSeederOnTopOfTheMigrations:
    def test_seeding_a_migrated_database_adds_nothing_and_breaks_nothing(
        self, migrated_db
    ):
        """A fresh installation runs the migrations and *then* the seeder.

        With the backfill in place the seeder finds everything present, which is
        the case the old guard got right by accident. It has to stay a no-op
        rather than a duplicate-key failure, because both now write the same
        rows.
        """
        before = _codes(migrated_db)

        with Session(migrated_db) as session:
            seed_contact_types(session)
            session.commit()

        assert _codes(migrated_db) == before

    def test_the_seeder_restores_a_type_deleted_after_install(self, migrated_db):
        """The behaviour the count-and-return guard could never have: a table
        that is non-empty and still missing a code."""
        with migrated_db.begin() as conn:
            conn.execute(
                sa.text("DELETE FROM contact_types WHERE code = 'phone_mobile'")
            )
        assert "phone_mobile" not in _codes(migrated_db)

        with Session(migrated_db) as session:
            seed_contact_types(session)
            session.commit()

        assert "phone_mobile" in _codes(migrated_db)


class TestTheSeedDoesNotDestroyAnAddress:
    """Creating the types this issue restores made a latent defect reachable.

    `trg_party_email_from_contact` keeps `party.email` equal to the party's
    *primary* email contact, and a party with no primary one resolves to NULL.
    The seed gave Maria a secondary `email_work` address and no primary one, so
    the moment `email_work` existed her address was wiped — and `seed_sepa_data`
    looks her up by `Person.email`, so she silently lost her mandate too, which
    is what two mandate specs assert she has.

    The product defect is #717 and is not fixed here: every other seeded party
    still holds an address with no primary email contact. What this guards is
    narrower, and is the seed's own business — **the seed must not declare a
    secondary email contact for a party it declares no primary one for**,
    because that combination destroys data on write.

    Asserted against the declared list rather than against a database on
    purpose. A query would pass vacuously wherever the members are not seeded,
    which is every fixture in this suite bar the scratch one, and a guard that
    can pass by finding nothing is not a guard.
    """

    def test_no_party_gets_a_secondary_email_without_a_primary(self):
        primary: set[str] = set()
        secondary: set[str] = set()
        for email, _value, type_code, is_primary in MEMBER_CONTACTS:
            if not type_code.startswith("email"):
                continue
            (primary if is_primary else secondary).add(email)

        offenders = sorted(secondary - primary)
        assert not offenders, (
            f"{offenders} are given a secondary email contact and no primary "
            "one, so seeding clears the address the club holds for them (#717)"
        )

    def test_maria_is_the_case_that_regressed(self):
        """Pins the specific combination, so the guard above cannot be
        satisfied by deleting the secondary address rather than adding the
        primary one — the mandate specs need both to exist."""
        maria = [c for c in MEMBER_CONTACTS if c[0] == "maria@examplee6e3b1.com"]
        types = {type_code: is_primary for _e, _v, type_code, is_primary in maria}

        assert types.get("email_main") is True
        assert types.get("email_work") is False
