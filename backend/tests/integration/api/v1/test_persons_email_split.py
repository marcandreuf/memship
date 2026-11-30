"""The mailing address and the login address move independently (#473).

This file used to assert the opposite, and the inversion is the phase. #98 was
the two addresses drifting apart: an update wrote one and not the other, so mail
went to the corrected address while sign-in still expected the old one. The fix
kept them in lockstep, and #636 was that fix missing from a second endpoint.

#473 removes the lockstep **on purpose**, because keeping two jobs on one column
was the real defect. ``users.email`` is identity and now has no write path at
all, for anyone, admins included; an address that turns out to be wrong is
replaced by a new registration. ``party.email`` is the address the club writes
to, it is a trigger-maintained cache of the party's primary email contact, and
it is editable by the member. So the assertion that used to prove the fix, that
both rows moved together, is now the assertion that would prove it broken.

The one restriction that survives is not uniqueness. It is the opt-out lookup:
``_member_opted_out`` (``core/email.py:836``) resolves a recipient address to
every active member holding it and suppresses only when they **all** opted out,
which is correct for a household sharing one inbox. A member free to point
their own address at somebody else's would defeat that person's opt-out without
their knowledge, so a self-service write refuses an address another party
already holds and a staff write does not, because composing a household is a
staff action. The full reasoning is in the private design record for #473.

Both endpoints are covered, because the pair disagreeing is what #636 was.
"""

from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.members.models import Member, MembershipType
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Person

import pytest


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
    db.flush()
    return org


@pytest.fixture
def membership_type(db):
    mt = MembershipType(
        name="Split Standard", slug="split-standard", base_price=10,
        billing_frequency="annual",
    )
    db.add(mt)
    db.flush()
    return mt


def _account(db, membership_type, email, role="member"):
    """A member with a login, which is the only shape where the split matters."""
    person = Person(first_name=email.split("@")[0], last_name="Split", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id, email=email,
        password_hash=hash_password("password123"), role=role, is_active=True,
    )
    db.add(user)
    db.flush()
    member = Member(
        party_id=person.party_id, membership_type_id=membership_type.id,
        member_number=f"S-{user.id:04d}", status="active",
    )
    db.add(member)
    db.flush()
    return user, member


class TestAMemberMayEditTheirOwnMailingAddress:
    def test_the_mailing_address_moves_and_the_login_does_not(
        self, client, db, org, membership_type
    ):
        """The point of #473, and the exact assertion this file used to invert.

        A member who mistyped their address at registration can now fix where
        the club writes to, without staff, and without the address they sign in
        with following it.
        """
        user, _member = _account(db, membership_type, "split-self@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/persons/{user.party_id}",
            json={"email": "split-self-new@example.com"},
        )
        assert response.status_code == 200
        db.refresh(user)

        assert user.person.email == "split-self-new@example.com"
        assert user.email == "split-self@example.com"

    def test_an_address_another_party_receives_mail_at_is_refused(
        self, client, db, org, membership_type
    ):
        """The opt-out guard, from the seat it exists to restrain.

        Letting this through would mean the other member's opt-out stops
        suppressing anything, because the lookup requires *all* members on an
        address to have opted out.
        """
        user, _member = _account(db, membership_type, "split-grief-a@example.com")
        victim, _ = _account(db, membership_type, "split-grief-b@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/persons/{user.party_id}",
            json={"email": victim.person.email},
        )
        assert response.status_code == 409
        db.refresh(user)
        assert user.person.email == "split-grief-a@example.com"

    def test_the_comparison_ignores_case_like_the_lookup_does(
        self, client, db, org, membership_type
    ):
        """The guard has to match what ``_member_opted_out`` treats as one
        address, and that query lowercases both sides. A guard that were
        case-sensitive would be bypassed by capitalising one letter.
        """
        user, _member = _account(db, membership_type, "split-case-a@example.com")
        victim, _ = _account(db, membership_type, "split-case-b@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/persons/{user.party_id}",
            json={"email": "Split-Case-B@Example.com"},
        )
        assert response.status_code == 409

    def test_a_member_with_a_login_may_not_clear_the_address(
        self, client, db, org, membership_type
    ):
        """Kept from before, with a new reason.

        It used to hold because the field was the login. It holds now because
        the ``operational`` tier exists so a member cannot stop their own
        receipts and payment reminders by ticking a box, and an empty mailing
        address would do exactly that.
        """
        user, _member = _account(db, membership_type, "split-clear@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/persons/{user.party_id}",
            json={"email": None},
        )
        assert response.status_code == 400
        db.refresh(user)
        assert user.person.email == "split-clear@example.com"

    def test_a_member_may_still_edit_the_rest_of_their_own_record(
        self, client, db, org, membership_type
    ):
        """Unchanged, and still here because the endpoint is shared."""
        user, _member = _account(db, membership_type, "split-self-ok@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/persons/{user.party_id}",
            json={"first_name": "Renamed"},
        )
        assert response.status_code == 200
        db.refresh(user)
        assert user.person.first_name == "Renamed"


class TestStaffWriteTheSameFieldUnderDifferentRules:
    def test_staff_editing_a_person_row_leaves_the_login_alone(
        self, client, db, org, membership_type
    ):
        """No seat moves ``users.email``. This is the one that used to assert it
        did, and it is the whole identity rule in one line.
        """
        admin, _ = _account(db, membership_type, "split-admin@example.com", role="admin")
        target, _ = _account(db, membership_type, "split-target@example.com")
        client.cookies.update(_cookie(admin))

        response = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"email": "split-target-new@example.com"},
        )
        assert response.status_code == 200
        db.refresh(target)

        assert target.person.email == "split-target-new@example.com"
        assert target.email == "split-target@example.com"

    def test_staff_may_put_two_parties_on_one_address(
        self, client, db, org, membership_type
    ):
        """A guardian and a minor on one inbox, which is what the opt-out rule's
        ``all()`` is for. Refused from the member seat, allowed from this one.
        """
        admin, _ = _account(db, membership_type, "split-h-admin@example.com", role="admin")
        target, _ = _account(db, membership_type, "split-h-a@example.com")
        other, _ = _account(db, membership_type, "split-h-b@example.com")
        client.cookies.update(_cookie(admin))

        response = client.put(
            f"/api/v1/persons/{target.party_id}",
            json={"email": other.person.email},
        )
        assert response.status_code == 200
        db.refresh(target)
        assert target.person.email == other.person.email


class TestMembersEndpointAgrees:
    """The same field through the endpoint #98 was fixed in. #636 was these two
    disagreeing, so every rule above is asserted here too."""

    def test_members_put_writes_the_mailing_address_only(
        self, client, db, org, membership_type
    ):
        admin, _ = _account(db, membership_type, "ctl-admin@example.com", role="admin")
        target, member = _account(db, membership_type, "ctl-target@example.com")
        client.cookies.update(_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": "ctl-target-new@example.com"},
        )
        assert response.status_code == 200
        db.refresh(target)

        assert target.person.email == "ctl-target-new@example.com"
        assert target.email == "ctl-target@example.com"

    def test_a_member_may_edit_their_own_through_this_endpoint_too(
        self, client, db, org, membership_type
    ):
        """``email`` is in ``MemberSelfUpdate`` since #473, so this no longer
        answers 403 to the member's own record."""
        user, member = _account(db, membership_type, "ctl-self@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": "ctl-self-new@example.com"},
        )
        assert response.status_code == 200
        db.refresh(user)
        assert user.person.email == "ctl-self-new@example.com"
        assert user.email == "ctl-self@example.com"

    def test_members_put_refuses_a_collision_from_the_member_seat(
        self, client, db, org, membership_type
    ):
        user, member = _account(db, membership_type, "ctl2-self@example.com")
        victim, _ = _account(db, membership_type, "ctl2-other@example.com")
        client.cookies.update(_cookie(user))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": victim.person.email},
        )
        assert response.status_code == 409

    def test_members_put_lets_staff_compose_a_household(
        self, client, db, org, membership_type
    ):
        admin, _ = _account(db, membership_type, "ctl3-admin@example.com", role="admin")
        target, member = _account(db, membership_type, "ctl3-target@example.com")
        other, _ = _account(db, membership_type, "ctl3-other@example.com")
        client.cookies.update(_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": other.person.email},
        )
        assert response.status_code == 200
