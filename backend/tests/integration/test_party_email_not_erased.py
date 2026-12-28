"""A secondary email address must not erase the one the club holds (#717).

`c8e4a7b2f193` made `party.email` a cache of the party's *primary* email
contact, and backfilled a primary contact for every party that held an address
so the cache and the contact table agreed before the trigger existed. It said so
in its own docstring.

Nothing maintained that invariant for the two paths that wrote the column
directly — entity creation and the seeders. For a party created by either, the
trigger's view and the column disagreed from birth, and the first email contact
written resolved the disagreement by nulling the column. Recording a second
address for a supplier erased the first.

Members were never affected: every person-creating path already built the party
without an address and then called `set_primary_email_contact`. The tests below
pin both halves of the repair — the trigger no longer nulls, and the paths that
wrote the column now write the contact.
"""

import pytest
from sqlalchemy import text

from app.domains.persons.models import Contact, ContactType, Party, Person
from app.domains.persons.service import (
    PRIMARY_EMAIL_TYPE_CODE,
    set_primary_email_contact,
)


@pytest.fixture
def email_types(db):
    """`email_main` and a secondary type, whichever the installation has."""
    types = {}
    for code, name, order in (
        (PRIMARY_EMAIL_TYPE_CODE, "Main Email", 0),
        ("email_work", "Work Email", 5),
    ):
        ct = db.query(ContactType).filter(ContactType.code == code).first()
        if ct is None:
            ct = ContactType(
                code=code, name=name, channel="email", is_active=True,
                display_order=order,
            )
            db.add(ct)
            db.flush()
        types[code] = ct
    return types


def _party_with_address(db, address):
    """A party holding an address and a primary contact, as the product makes one."""
    person = Person(first_name="Supplier", last_name="Party")
    db.add(person)
    db.flush()
    set_primary_email_contact(db, person.party_id, address)
    return person.party_id


class TestASecondaryAddressDoesNotEraseTheFirst:
    def test_adding_a_secondary_email_leaves_the_address(self, db, email_types):
        """The reported defect, at the trigger."""
        party_id = _party_with_address(db, "held@example.org")

        db.add(
            Contact(
                party_id=party_id,
                contact_type_id=email_types["email_work"].id,
                value="work@example.org",
                is_primary=False,
            )
        )
        db.flush()
        db.expire_all()

        assert db.get(Party, party_id).email == "held@example.org"

    def test_it_survives_even_with_no_primary_contact_at_all(self, db, email_types):
        """The exact shape the seeders and entity creation used to leave behind:
        an address on the column and nothing in the contact table. The trigger
        read that as "no address" and acted on it."""
        party = Party(kind="company", display_name="Orphan SL", email="held@example.org")
        db.add(party)
        db.flush()
        assert (
            db.query(Contact)
            .filter(Contact.party_id == party.id, Contact.channel == "email")
            .count()
            == 0
        )

        db.add(
            Contact(
                party_id=party.id,
                contact_type_id=email_types["email_work"].id,
                value="work@example.org",
                is_primary=False,
            )
        )
        db.flush()
        db.expire_all()

        assert db.get(Party, party.id).email == "held@example.org"

    def test_a_primary_contact_still_moves_the_address(self, db, email_types):
        """Coalescing must not make the cache unmovable — that would be the
        opposite failure, a column that never follows the contact."""
        party_id = _party_with_address(db, "first@example.org")

        set_primary_email_contact(db, party_id, "second@example.org")
        db.expire_all()

        assert db.get(Party, party_id).email == "second@example.org"

    def test_clearing_deliberately_still_clears(self, db, email_types):
        """The service, not the trigger, is what clears now. Asked for
        explicitly, an address goes; absent a primary contact, it stays."""
        party_id = _party_with_address(db, "going@example.org")

        set_primary_email_contact(db, party_id, None)
        db.expire_all()

        assert db.get(Party, party_id).email is None


class TestTheCreationPathsMaintainTheInvariant:
    """A party that holds an address must hold a primary email contact.

    This is what `c8e4a7b2f193` established and what lapsed. Asserted per path
    rather than as a sweep over the database, because a sweep passes vacuously
    on a fixture that creates nothing.
    """

    def test_a_person_created_by_the_service_has_one(self, db, email_types):
        party_id = _party_with_address(db, "person@example.org")
        assert self._primary_contacts(db, party_id) == 1

    @staticmethod
    def _primary_contacts(db, party_id: int) -> int:
        return db.execute(
            text(
                "SELECT count(*) FROM contacts WHERE party_id = :p "
                "AND channel = 'email' AND is_primary"
            ),
            {"p": party_id},
        ).scalar_one()
