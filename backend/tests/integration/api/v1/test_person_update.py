"""``PUT /persons/{id}`` answers the truth about what it wrote (#387).

The endpoint used to take ``data: dict`` and filter it against a hand-written
``allowed_fields`` set, so a caller sending a field that does not exist — or
one that belongs to a neighbouring model, like a member's ``status`` — got a
200 with nothing done. That was the one write path ``extra="forbid"`` on the
schemas could never have reached, which is why it converts first and on its
own.

These tests pin the two halves of the conversion: an unknown field is a 422,
and every field the old set allowed still lands.
"""

from datetime import date

import pytest

from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Person


def _cookie(user):
    return {"access_token": create_access_token(user.id)}


@pytest.fixture
def org(db):
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if not org:
        org = OrganizationSettings(
            id=1, name="Test Club", locale="es", timezone="Europe/Madrid",
            currency="EUR", date_format="DD/MM/YYYY",
        )
        db.add(org)
    # The gender write below must clear `require_offered_gender`, which reads
    # the organization's catalogue.
    org.features = {**(org.features or {}), "gender_options": [{"value": "female"}]}
    db.flush()
    return org


@pytest.fixture
def staff(db):
    person = Person(
        first_name="Staff", last_name="Writer", email="staff-pu@example2b11f7.com"
    )
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id, email="staff-pu@example2b11f7.com",
        password_hash=hash_password("password123"), role="admin",
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture
def target(db):
    person = Person(
        first_name="Edit", last_name="Me", email="target-pu@example2b11f7.com",
        national_id="X1234567A",
    )
    db.add(person)
    db.flush()
    return person


class TestUnknownFieldsAreRefused:
    def test_a_field_that_exists_nowhere_is_a_422(self, client, db, org, staff, target):
        r = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"first_name": "Kept", "frst_name": "Typo"},
            cookies=_cookie(staff),
        )

        assert r.status_code == 422
        db.refresh(target)
        assert target.first_name == "Edit"

    def test_a_neighbouring_models_field_is_a_422_not_a_silent_200(
        self, client, db, org, staff, target
    ):
        """The issue's own reproduction: ``status`` is real on a member and
        meaningless here, and it used to answer 200 having done nothing."""
        r = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"status": "cancelled"},
            cookies=_cookie(staff),
        )

        assert r.status_code == 422

    def test_an_explicit_null_name_is_a_422_not_a_500(
        self, client, db, org, staff, target
    ):
        """The column is non-nullable; the dict path let the null reach the
        flush. Omitting the field is how a caller keeps a name."""
        r = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"first_name": None},
            cookies=_cookie(staff),
        )

        assert r.status_code == 422


class TestEveryAllowedFieldStillLands:
    def test_the_own_columns_update(self, client, db, org, staff, target):
        r = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={
                "first_name": "Edited",
                "last_name": "Person",
                "date_of_birth": "1990-05-04",
                "gender": "female",
                "national_id": "Y7654321B",
            },
            cookies=_cookie(staff),
        )

        assert r.status_code == 200
        db.refresh(target)
        assert target.first_name == "Edited"
        assert target.last_name == "Person"
        assert target.date_of_birth == date(1990, 5, 4)
        assert target.gender == "female"
        assert target.national_id == "Y7654321B"

    def test_a_nullable_field_still_clears_on_explicit_null(
        self, client, db, org, staff, target
    ):
        """Partial-update semantics are unchanged: omitted keeps, null clears,
        for the columns that can hold one."""
        r = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"national_id": None},
            cookies=_cookie(staff),
        )

        assert r.status_code == 200
        db.refresh(target)
        assert target.national_id is None
        assert target.first_name == "Edit"

    def test_the_mailing_address_still_routes_through_the_contact_row(
        self, client, db, org, staff, target
    ):
        """The email branch kept its special routing (#473, #636); the schema
        conversion must not have flattened it into a bare column write."""
        r = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"email": "target-pu-new@example2b11f7.com"},
            cookies=_cookie(staff),
        )

        assert r.status_code == 200
        db.refresh(target)
        assert target.email == "target-pu-new@example2b11f7.com"
