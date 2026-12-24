"""Invitations: an administrator onboarded without shell access (#63).

`auth.service.register_user` is the only other production path that builds a
``User``, and it belongs to public self-registration. On an install with
``public_registration`` off, which is what a private club wants, there was no
way to add a second administrator at all, so a club that lost its only super
admin needed a shell on the server to get back in.

The tests are grouped by the decision each one holds in place, because the
decisions are what a future change has to argue against rather than guess at.
"""

from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.audit.models import AuditLog
from app.domains.auth.models import Invitation, Role, User
from app.domains.members.models import Member, MembershipType
from app.domains.members.service import create_member
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Party, Person


def _cookie(user):
    return {"access_token": create_access_token(user.id)}


def _token_of(accept_url: str) -> str:
    return parse_qs(urlparse(accept_url).query)["token"][0]


@pytest.fixture(autouse=True)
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


@pytest.fixture(autouse=True)
def membership_type(db):
    """``accept`` allocates a number and needs a default type to attach to."""
    mt = (
        db.query(MembershipType)
        .filter(MembershipType.slug == "inv-standard")
        .first()
    )
    if not mt:
        mt = MembershipType(
            name="Invite Standard", slug="inv-standard", base_price=10,
            billing_frequency="annual",
        )
        db.add(mt)
        db.flush()
    return mt


@pytest.fixture
def no_transport(monkeypatch):
    """No mail provider configured — the state of a fresh install."""
    monkeypatch.setattr(
        "app.api.v1.endpoints.invitations.mailing_enabled", lambda db: False
    )


@pytest.fixture
def working_transport(monkeypatch):
    sent = []
    monkeypatch.setattr(
        "app.api.v1.endpoints.invitations.mailing_enabled", lambda db: True
    )
    monkeypatch.setattr(
        "app.api.v1.endpoints.invitations.send_invitation_email",
        lambda to, role_name, url, locale: sent.append((to, role_name, url, locale))
        or True,
    )
    return sent


def _user(db, role="super_admin", email=None):
    email = email or f"{role}-inv@examplee6e3b1.com"
    person = Person(first_name=role.title(), last_name="Inviter", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id, email=email,
        password_hash=hash_password("password123"), role=role,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    return user


def _role_id(db, slug):
    return db.query(Role).filter(Role.slug == slug).first().id


def _member_of_the_new_account(db, email):
    """The member reached from the account acceptance produced.

    Deliberately not the party captured before the invitation: that one is
    untouched whether or not a duplicate was made, so asserting against it
    passes while the defect is present (#699).
    """
    user = db.query(User).filter(User.email == email).first()
    assert user is not None
    return db.query(Member).filter(Member.party_id == user.party_id).first()


def _invite(client, caller, db, email, slug="member"):
    return client.post(
        "/api/v1/users/invitations",
        json={"email": email, "role_id": _role_id(db, slug)},
        cookies=_cookie(caller),
    )


class TestWhoMayInvite:
    """Decision 5: reuse ``is_assignable_by`` rather than write a second matrix.

    The rule it already encodes gives the asked-for model for free: super
    admins invite super admins and club admins, and nobody can confer
    permissions they do not themselves hold.
    """

    def test_a_super_admin_may_invite_a_super_admin(self, client, db):
        boss = _user(db, "super_admin")

        r = _invite(client, boss, db, "new-boss@examplee6e3b1.com", "super_admin")

        assert r.status_code == 201
        assert r.json()["invitation"]["role_name"]

    def test_an_admin_may_not_invite_a_super_admin(self, client, db):
        admin = _user(db, "admin")

        r = _invite(client, admin, db, "sneaky@examplee6e3b1.com", "super_admin")

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "super_admin_only"
        assert db.query(Invitation).count() == 0

    def test_an_admin_may_not_invite_an_admin(self, client, db):
        """#88 decision 7.2 on the invitation path: the admin role carries
        non-delegable keys, so only the super admin confers it, by invitation
        as much as by assignment."""
        admin = _user(db, "admin")

        r = _invite(client, admin, db, "peer@examplee6e3b1.com", "admin")

        assert r.status_code == 403
        detail = r.json()["detail"]
        assert detail["code"] == "not_delegable"
        assert "users.write" in detail["keys"]
        assert db.query(Invitation).count() == 0

    def test_an_admin_may_invite_a_member(self, client, db):
        admin = _user(db, "admin")

        r = _invite(client, admin, db, "newcomer@examplee6e3b1.com", "member")

        assert r.status_code == 201

    def test_a_member_cannot_reach_the_endpoint_at_all(self, client, db):
        member = _user(db, "member", email="plain-member@examplee6e3b1.com")

        r = _invite(client, member, db, "friend@examplee6e3b1.com", "member")

        assert r.status_code == 403

    def test_a_refused_invitation_writes_nothing(self, client, db):
        """Order matters in ``issue_invitation``: the role is checked before the
        collision handling, so a refusal cannot have deleted an account."""
        admin = _user(db, "admin")
        squatter = _unverified_account(db, "squatter@examplee6e3b1.com")
        party_id = squatter.party_id

        r = _invite(client, admin, db, "squatter@examplee6e3b1.com", "super_admin")

        assert r.status_code == 403
        assert db.query(Party).filter(Party.id == party_id).first() is not None


class TestTheRolePicker:
    """Decision 11: the roles the form offers come from the invitations
    router rather than ``GET /roles``, so issuing an invitation never depends
    on the role-authoring surface. (The flag that once gated ``GET /roles``
    is retired; the picker keeps its own route for the projection and the
    permission it answers to.)"""

    def test_the_picker_is_served_from_the_invitations_router(self, client, db):
        boss = _user(db, "super_admin")

        r = client.get(
            "/api/v1/users/invitations/assignable-roles", cookies=_cookie(boss)
        )
        assert r.status_code == 200
        assert {role["name"] for role in r.json()} >= {"Administrator", "Member"}

    def test_the_picker_offers_only_what_the_caller_may_confer(self, client, db):
        """Same predicate as the write path, so the form cannot offer a role
        the POST would refuse with 403."""
        admin = _user(db, "admin")

        r = client.get(
            "/api/v1/users/invitations/assignable-roles", cookies=_cookie(admin)
        )

        assert r.status_code == 200
        offered = {role["name"] for role in r.json()}
        assert "Super Admin" not in offered
        # #88: the admin role carries non-delegable keys, so it left an
        # admin's picker too — only the super admin creates administrators.
        assert "Administrator" not in offered

    def test_accepting_works_with_the_flag_off(self, client, db, org):
        org.features = {}
        db.flush()
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "flag-off-accept@examplee6e3b1.com", "admin")

        token = _token_of(issued.json()["accept_url"])
        r = client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Flag", "last_name": "Off", "password": "password123"},
        )
        assert r.status_code == 201


class TestBothDeliveryPaths:
    """Decision 4: the accept URL is always returned, the mail is best effort.

    The invitation that matters most is the second super admin on a box
    installed an hour ago, which is exactly the install with no SMTP yet.
    """

    def test_with_no_transport_the_link_is_the_whole_interaction(
        self, client, db, no_transport
    ):
        boss = _user(db, "super_admin")

        r = _invite(client, boss, db, "linkonly@examplee6e3b1.com", "admin")

        assert r.status_code == 201
        body = r.json()
        assert body["emailed"] is False
        assert "token=" in body["accept_url"]

    def test_with_a_transport_it_is_emailed_and_the_link_still_returned(
        self, client, db, working_transport
    ):
        boss = _user(db, "super_admin")

        r = _invite(client, boss, db, "mailed@examplee6e3b1.com", "admin")

        assert r.status_code == 201
        body = r.json()
        assert body["emailed"] is True
        assert "token=" in body["accept_url"]
        assert len(working_transport) == 1
        to, role_name, url, _locale = working_transport[0]
        assert to == "mailed@examplee6e3b1.com"
        assert url == body["accept_url"]
        assert role_name

    def test_the_link_opens_the_locale_prefixed_accept_page(self, client, db):
        """#353: an unprefixed path produced ``/eslogin`` and shipped two 404s
        in an email. The one builder here is prefixed, so assert the shape."""
        boss = _user(db, "super_admin")

        r = _invite(client, boss, db, "prefixed@examplee6e3b1.com", "admin")

        assert "/es/invitation?token=" in r.json()["accept_url"]


class TestAcceptance:
    def test_invite_accept_then_sign_in(self, client, db, working_transport):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "accepts@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])

        r = client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={
                "first_name": "Nova",
                "last_name": "Admin",
                "password": "password123",
            },
        )
        assert r.status_code == 201

        created = (
            db.query(User).filter(User.email == "accepts@examplee6e3b1.com").first()
        )
        assert created is not None
        # Following a link sent to the address *is* proof of mailbox control, so
        # a confirmation mail afterwards would be theatre (decision 3).
        assert created.email_verified is True
        assert created.person.first_name == "Nova"
        assert "admin" in {role.slug for role in created.roles}

        # Decision 9: no approval queue, and a number is allocated.
        member = db.query(Member).filter(Member.party_id == created.party_id).first()
        assert member is not None
        assert member.status == "active"
        assert member.member_number

        login = client.post(
            "/api/v1/auth/login",
            json={
                "email": "accepts@examplee6e3b1.com",
                "password": "password123",
            },
        )
        assert login.status_code == 200

    def test_the_role_grant_is_audited_like_a_promotion(
        self, client, db, working_transport
    ):
        """Decision 7: the table records the invitation lifecycle, so the audit
        log's job is the thing it cannot show, that an account gained a role."""
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "audited@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])

        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Au", "last_name": "Dited", "password": "password123"},
        )

        created = (
            db.query(User).filter(User.email == "audited@examplee6e3b1.com").first()
        )
        entry = (
            db.query(AuditLog)
            .filter(
                AuditLog.table_name == "user_roles",
                AuditLog.record_id == created.id,
            )
            .first()
        )
        assert entry is not None
        assert entry.changed_fields == ["+admin"]
        assert entry.user_id == boss.id

    def test_the_address_starts_as_both_login_and_mailing_address(
        self, client, db, working_transport
    ):
        """Same shape a self-registration lands in, with one writer between the
        two rows (#473)."""
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "bothrows@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])

        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Both", "last_name": "Rows", "password": "password123"},
        )

        created = (
            db.query(User).filter(User.email == "bothrows@examplee6e3b1.com").first()
        )
        assert created.person.email == "bothrows@examplee6e3b1.com"

    def test_a_token_works_once(self, client, db, working_transport):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "once@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])
        body = {"first_name": "On", "last_name": "Ce", "password": "password123"}

        assert client.post(
            f"/api/v1/auth/invitations/{token}/accept", json=body
        ).status_code == 201
        assert client.post(
            f"/api/v1/auth/invitations/{token}/accept", json=body
        ).status_code == 404

    def test_the_preview_says_who_the_invitation_is_for(self, client, db):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "preview@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])

        r = client.get(f"/api/v1/auth/invitations/{token}")

        assert r.status_code == 200
        assert r.json()["email"] == "preview@examplee6e3b1.com"
        assert r.json()["role_name"]


class TestEveryDeadTokenAnswersTheSame:
    """Decision 8: one 404 for unknown, expired, revoked and accepted.

    Telling them apart would confirm to anyone holding a stale link that an
    address had been invited.
    """

    def _dead_tokens(self, client, db):
        boss = _user(db, "super_admin")

        expired = _invite(client, boss, db, "expired@examplee6e3b1.com", "admin")
        expired_token = _token_of(expired.json()["accept_url"])
        row = db.query(Invitation).filter(
            Invitation.email == "expired@examplee6e3b1.com"
        ).first()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.flush()

        revoked = _invite(client, boss, db, "revoked@examplee6e3b1.com", "admin")
        revoked_id = revoked.json()["invitation"]["id"]
        revoked_token = _token_of(revoked.json()["accept_url"])
        client.delete(
            f"/api/v1/users/invitations/{revoked_id}", cookies=_cookie(boss)
        )

        accepted = _invite(client, boss, db, "accepted@examplee6e3b1.com", "admin")
        accepted_token = _token_of(accepted.json()["accept_url"])
        client.post(
            f"/api/v1/auth/invitations/{accepted_token}/accept",
            json={"first_name": "Ac", "last_name": "Cepted", "password": "password123"},
        )

        return {
            "unknown": "not-a-real-token",
            "expired": expired_token,
            "revoked": revoked_token,
            "accepted": accepted_token,
        }

    def test_the_preview_404s_identically_for_all_four(self, client, db):
        bodies = set()
        for name, token in self._dead_tokens(client, db).items():
            r = client.get(f"/api/v1/auth/invitations/{token}")
            assert r.status_code == 404, name
            bodies.add(r.json()["detail"])
        assert len(bodies) == 1

    def test_accept_404s_identically_for_all_four(self, client, db):
        body = {"first_name": "No", "last_name": "Pe", "password": "password123"}
        bodies = set()
        for name, token in self._dead_tokens(client, db).items():
            r = client.post(f"/api/v1/auth/invitations/{token}/accept", json=body)
            assert r.status_code == 404, name
            bodies.add(r.json()["detail"])
        assert len(bodies) == 1


def _unverified_account(db, email):
    """An abandoned sign-up: a real party, a pending member, nothing proven."""
    person = Person(first_name="Aban", last_name="Doned", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id, email=email,
        password_hash=hash_password("password123"), role="member",
        email_verified=False,
    )
    db.add(user)
    db.flush()
    db.add(
        Member(
            party_id=person.party_id, member_number=None, status="pending",
        )
    )
    db.flush()
    return user


class TestCollisionsWithAnExistingAccount:
    def test_a_verified_account_is_refused_and_named(self, client, db):
        """Decision 12. That person already has a way in, so what is wanted is a
        role change, which ``replace_user_roles`` does with the same guards."""
        boss = _user(db, "super_admin")
        _user(db, "member", email="already-in@examplee6e3b1.com")

        r = _invite(client, boss, db, "already-in@examplee6e3b1.com", "admin")

        assert r.status_code == 409
        detail = r.json()["detail"]
        assert detail["code"] == "address_has_account"
        assert detail["email"] == "already-in@examplee6e3b1.com"
        assert db.query(Invitation).count() == 0

    def test_an_unverified_account_is_deleted_and_the_invite_proceeds(
        self, client, db
    ):
        """Decision 13. Nobody proved they hold the address, and an admin
        choosing to invite it is stronger evidence than an abandoned sign-up."""
        boss = _user(db, "super_admin")
        squatter = _unverified_account(db, "abandoned@examplee6e3b1.com")
        party_id = squatter.party_id
        user_id = squatter.id

        r = _invite(client, boss, db, "abandoned@examplee6e3b1.com", "admin")

        assert r.status_code == 201
        assert db.query(User).filter(User.id == user_id).first() is None
        assert db.query(Party).filter(Party.id == party_id).first() is None
        assert db.query(Member).filter(Member.party_id == party_id).first() is None

    def test_the_discard_is_audited_with_its_own_reason(self, client, db):
        """``discard_unverified_account`` is shared with SSO and the sweep, so
        the audit trail has to say which of the three did it."""
        boss = _user(db, "super_admin")
        squatter = _unverified_account(db, "audit-discard@examplee6e3b1.com")
        party_id = squatter.party_id

        _invite(client, boss, db, "audit-discard@examplee6e3b1.com", "admin")

        entry = (
            db.query(AuditLog)
            .filter(
                AuditLog.table_name == "party",
                AuditLog.record_id == party_id,
                AuditLog.action == "delete",
            )
            .first()
        )
        assert entry is not None
        assert "invitation" in entry.old_values["reason"]

    def test_the_freed_address_can_then_be_accepted(self, client, db):
        boss = _user(db, "super_admin")
        _unverified_account(db, "freed@examplee6e3b1.com")
        issued = _invite(client, boss, db, "freed@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])

        r = client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Fr", "last_name": "Eed", "password": "password123"},
        )

        assert r.status_code == 201
        fresh = db.query(User).filter(User.email == "freed@examplee6e3b1.com").first()
        assert fresh.email_verified is True


class TestAnInvitationToAMemberWhoAlreadyExists:
    """#699. An administrator can create a member with no account at all, and
    inviting that person is how they get one. The guard at ``issue_invitation``
    only queries ``users``, so a member with no user row passes straight
    through it, and acceptance used to build a whole second person.

    The address is in the database either way; it just lives on the party's
    contact rather than on a user.
    """

    def test_acceptance_attaches_to_the_existing_member_instead_of_making_a_second(
        self, client, db
    ):
        boss = _user(db, "super_admin")
        existing = create_member(
            db, first_name="Onpaper", last_name="Member",
            email="onpaper@examplee6e3b1.com",
        )
        db.flush()
        party_id = existing.party_id
        before = db.query(Member).count()

        issued = _invite(client, boss, db, "onpaper@examplee6e3b1.com", "member")
        token = _token_of(issued.json()["accept_url"])
        r = client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "On", "last_name": "Paper", "password": "password123"},
        )

        assert r.status_code == 201
        assert db.query(Member).count() == before
        user = db.query(User).filter(
            User.email == "onpaper@examplee6e3b1.com"
        ).first()
        assert user.party_id == party_id

    def test_the_member_number_the_club_already_issued_survives(self, client, db):
        """``create_member`` allocates one, so acceptance must not allocate a
        second: the number is what the club calls this person."""
        boss = _user(db, "super_admin")
        existing = create_member(
            db, first_name="Numbered", last_name="Member",
            email="numbered@examplee6e3b1.com",
        )
        db.flush()
        number = existing.member_number

        issued = _invite(client, boss, db, "numbered@examplee6e3b1.com", "member")
        token = _token_of(issued.json()["accept_url"])
        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Num", "last_name": "Bered", "password": "password123"},
        )

        member = _member_of_the_new_account(db, "numbered@examplee6e3b1.com")
        assert member.member_number == number

    def test_the_invitee_name_replaces_the_one_the_admin_typed(self, client, db):
        """Decision 3, which predates this path and still governs it: the record
        carries the name the person calls themselves."""
        boss = _user(db, "super_admin")
        existing = create_member(
            db, first_name="Mistyped", last_name="Badly",
            email="renamed@examplee6e3b1.com",
        )
        db.flush()
        party_id = existing.party_id

        issued = _invite(client, boss, db, "renamed@examplee6e3b1.com", "member")
        token = _token_of(issued.json()["accept_url"])
        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Real", "last_name": "Name", "password": "password123"},
        )

        person = db.query(Person).filter(Person.party_id == party_id).first()
        assert (person.first_name, person.last_name) == ("Real", "Name")

    def test_a_pending_member_is_activated(self, client, db):
        """Decision 9: an admin already chose this person, so making them wait
        in the approval queue they were invited past is the bug."""
        boss = _user(db, "super_admin")
        existing = create_member(
            db, first_name="Pending", last_name="Member",
            email="pending@examplee6e3b1.com",
        )
        db.flush()
        assert existing.status == "pending"
        member_id = existing.id

        issued = _invite(client, boss, db, "pending@examplee6e3b1.com", "member")
        token = _token_of(issued.json()["accept_url"])
        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Pen", "last_name": "Ding", "password": "password123"},
        )

        member = _member_of_the_new_account(db, "pending@examplee6e3b1.com")
        # The same row, promoted. A freshly built duplicate is also ``active``,
        # so the status alone cannot tell the fix from the defect.
        assert member.id == member_id
        assert member.status == "active"

    def test_a_membership_type_the_admin_chose_is_not_replaced_by_the_default(
        self, client, db, membership_type
    ):
        """The default is for someone arriving with no tier. An administrator
        who picked one was making a decision about this member."""
        boss = _user(db, "super_admin")
        existing = create_member(
            db, first_name="Typed", last_name="Member",
            email="typed@examplee6e3b1.com",
            membership_type_id=membership_type.id,
        )
        db.flush()

        issued = _invite(client, boss, db, "typed@examplee6e3b1.com", "member")
        token = _token_of(issued.json()["accept_url"])
        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Ty", "last_name": "Ped", "password": "password123"},
        )

        member = _member_of_the_new_account(db, "typed@examplee6e3b1.com")
        assert member.membership_type_id == membership_type.id

    def test_a_cancelled_member_keeps_its_status(self, client, db):
        """Only ``pending`` is the approval queue. The other lifecycle states
        are decisions somebody took, and accepting an invitation is not an
        argument against any of them."""
        boss = _user(db, "super_admin")
        existing = create_member(
            db, first_name="Cancelled", last_name="Member",
            email="cancelled@examplee6e3b1.com",
        )
        existing.status = "cancelled"
        db.flush()

        issued = _invite(client, boss, db, "cancelled@examplee6e3b1.com", "member")
        token = _token_of(issued.json()["accept_url"])
        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Can", "last_name": "Celled", "password": "password123"},
        )

        member = _member_of_the_new_account(db, "cancelled@examplee6e3b1.com")
        assert member.status == "cancelled"


class TestInvitingAMemberTheClubAlreadyHas:
    """#700. An administrator can create a member with no account, and nothing
    attached one afterwards: not on first sign-in, because there is nothing to
    sign in with. This endpoint is that missing path.

    It carries no role parameter on purpose (decision B): the member role every
    time, so the control on a member's page cannot grant staff access.
    """

    def test_a_member_with_no_account_can_be_invited(self, client, db):
        boss = _user(db, "super_admin")
        member = create_member(
            db, first_name="Paper", last_name="Joiner",
            email="paperjoiner@examplee6e3b1.com",
        )
        db.flush()

        r = client.post(
            f"/api/v1/members/{member.id}/invitation", cookies=_cookie(boss)
        )

        assert r.status_code == 201
        issued = db.query(Invitation).filter(
            Invitation.email == "paperjoiner@examplee6e3b1.com"
        ).first()
        assert issued is not None
        assert issued.role.slug == "member"

    def test_accepting_it_attaches_to_that_same_member(self, client, db):
        """The whole point: the invitation and #699'"'"'s lookup are the two halves
        of one path, so the member who existed is the member who ends up with
        the account."""
        boss = _user(db, "super_admin")
        member = create_member(
            db, first_name="Paper", last_name="Two",
            email="papertwo@examplee6e3b1.com",
        )
        db.flush()
        member_id, before = member.id, db.query(Member).count()

        issued = client.post(
            f"/api/v1/members/{member.id}/invitation", cookies=_cookie(boss)
        )
        token = _token_of(issued.json()["accept_url"])
        r = client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Pa", "last_name": "Two", "password": "password123"},
        )

        assert r.status_code == 201
        assert db.query(Member).count() == before
        attached = _member_of_the_new_account(db, "papertwo@examplee6e3b1.com")
        assert attached.id == member_id

    def test_a_member_who_already_has_an_account_is_refused_with_a_code(
        self, client, db
    ):
        boss = _user(db, "super_admin")
        signed_up = _user(db, "member", email="hasaccount@examplee6e3b1.com")
        member = Member(party_id=signed_up.party_id, status="active")
        db.add(member)
        db.flush()

        r = client.post(
            f"/api/v1/members/{member.id}/invitation", cookies=_cookie(boss)
        )

        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "member_has_account"

    def test_a_member_with_no_address_is_refused_with_its_own_code(self, client, db):
        """Decision C: the page says why rather than offering a dead control,
        and it can only say why if the service names the reason (#666)."""
        boss = _user(db, "super_admin")
        member = create_member(db, first_name="No", last_name="Address")
        db.flush()

        r = client.post(
            f"/api/v1/members/{member.id}/invitation", cookies=_cookie(boss)
        )

        assert r.status_code == 422
        assert r.json()["detail"]["code"] == "member_has_no_address"
        assert db.query(Invitation).count() == 0

    def test_a_second_request_while_one_is_pending_is_refused(self, client, db):
        boss = _user(db, "super_admin")
        member = create_member(
            db, first_name="Twice", last_name="Asked",
            email="twiceasked@examplee6e3b1.com",
        )
        db.flush()
        client.post(f"/api/v1/members/{member.id}/invitation", cookies=_cookie(boss))

        r = client.post(
            f"/api/v1/members/{member.id}/invitation", cookies=_cookie(boss)
        )

        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "invitation_pending"

    def test_a_member_cannot_invite_anyone(self, client, db):
        """Gated by ``users.write``, like confirm-email and resend-verification,
        because it creates a way into the instance rather than editing a member.

        An ``admin`` legitimately passes: ``users.write`` is in that role's set
        (`core/permissions.py:107`), so the two built-in staff roles cannot tell
        this gate apart from ``members.write``. What this pins is that the
        endpoint is gated at all, against a caller holding neither.
        """
        editor = _user(db, "member", email="nosy@examplee6e3b1.com")
        member = create_member(
            db, first_name="Guarded", last_name="Member",
            email="guarded@examplee6e3b1.com",
        )
        db.flush()

        r = client.post(
            f"/api/v1/members/{member.id}/invitation", cookies=_cookie(editor)
        )

        assert r.status_code in (401, 403)

    def test_an_unknown_member_is_404(self, client, db):
        boss = _user(db, "super_admin")
        r = client.post("/api/v1/members/99999999/invitation", cookies=_cookie(boss))
        assert r.status_code == 404


class TestResendAndRevoke:
    """Decision 6: both, and resend replaces rather than adds a second door."""

    def test_resend_invalidates_the_previous_token(self, client, db):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "resend@examplee6e3b1.com", "admin")
        first = _token_of(issued.json()["accept_url"])
        invitation_id = issued.json()["invitation"]["id"]

        again = client.post(
            f"/api/v1/users/invitations/{invitation_id}/resend",
            cookies=_cookie(boss),
        )
        assert again.status_code == 200
        second = _token_of(again.json()["accept_url"])
        assert second != first

        assert client.get(f"/api/v1/auth/invitations/{first}").status_code == 404
        assert client.get(f"/api/v1/auth/invitations/{second}").status_code == 200

    def test_resend_restarts_the_window(self, client, db):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "restart@examplee6e3b1.com", "admin")
        invitation_id = issued.json()["invitation"]["id"]
        row = db.query(Invitation).filter(Invitation.id == invitation_id).first()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.flush()

        again = client.post(
            f"/api/v1/users/invitations/{invitation_id}/resend",
            cookies=_cookie(boss),
        )

        assert again.status_code == 200
        token = _token_of(again.json()["accept_url"])
        assert client.get(f"/api/v1/auth/invitations/{token}").status_code == 200

    def test_revoke_kills_the_link_and_keeps_the_row(self, client, db):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "revoke-me@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])
        invitation_id = issued.json()["invitation"]["id"]

        r = client.delete(
            f"/api/v1/users/invitations/{invitation_id}", cookies=_cookie(boss)
        )

        assert r.status_code == 200
        assert r.json()["status"] == "revoked"
        assert client.get(f"/api/v1/auth/invitations/{token}").status_code == 404
        assert db.query(Invitation).filter(Invitation.id == invitation_id).first()

    def test_an_accepted_invitation_cannot_be_revoked_or_resent(self, client, db):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "done@examplee6e3b1.com", "admin")
        token = _token_of(issued.json()["accept_url"])
        invitation_id = issued.json()["invitation"]["id"]
        client.post(
            f"/api/v1/auth/invitations/{token}/accept",
            json={"first_name": "Do", "last_name": "Ne", "password": "password123"},
        )

        revoke = client.delete(
            f"/api/v1/users/invitations/{invitation_id}", cookies=_cookie(boss)
        )
        assert revoke.status_code == 400
        assert revoke.json()["detail"]["code"] == "invitation_already_accepted"
        resend = client.post(
            f"/api/v1/users/invitations/{invitation_id}/resend",
            cookies=_cookie(boss),
        )
        assert resend.status_code == 400
        assert resend.json()["detail"]["code"] == "invitation_not_pending"

    def test_a_revoked_invitation_cannot_be_resent(self, client, db):
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "revoked-resend@examplee6e3b1.com", "admin")
        invitation_id = issued.json()["invitation"]["id"]
        client.delete(
            f"/api/v1/users/invitations/{invitation_id}", cookies=_cookie(boss)
        )

        r = client.post(
            f"/api/v1/users/invitations/{invitation_id}/resend",
            cookies=_cookie(boss),
        )

        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "invitation_not_pending"


class TestOneLiveInvitationPerAddress:
    def test_a_second_live_invitation_is_refused_with_the_choice(self, client, db):
        """Enforced underneath by the partial unique index, and refused here so
        the admin is told to resend or revoke rather than handed a 500."""
        boss = _user(db, "super_admin")
        _invite(client, boss, db, "twice@examplee6e3b1.com", "admin")

        r = _invite(client, boss, db, "twice@examplee6e3b1.com", "member")

        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "invitation_pending"

    def test_a_revoked_one_does_not_block_a_fresh_invitation(self, client, db):
        """Why the index is partial: the revoked and accepted rows are kept as
        the record of who let whom in, and must not wedge the address."""
        boss = _user(db, "super_admin")
        issued = _invite(client, boss, db, "again@examplee6e3b1.com", "admin")
        client.delete(
            f"/api/v1/users/invitations/{issued.json()['invitation']['id']}",
            cookies=_cookie(boss),
        )

        r = _invite(client, boss, db, "again@examplee6e3b1.com", "admin")

        assert r.status_code == 201

    def test_the_address_is_matched_however_it_is_capitalised(self, client, db):
        """#191: the model normalises, and both the decision-12 check and the
        index compare stored values, so a capital must not slip a second row
        past either."""
        boss = _user(db, "super_admin")
        _invite(client, boss, db, "caps@examplee6e3b1.com", "admin")

        r = _invite(client, boss, db, "Caps@Examplee6e3b1.com", "admin")

        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "invitation_pending"


class TestTheListing:
    def test_it_shows_every_state_newest_first(self, client, db):
        boss = _user(db, "super_admin")
        _invite(client, boss, db, "list-a@examplee6e3b1.com", "admin")
        second = _invite(client, boss, db, "list-b@examplee6e3b1.com", "admin")
        client.delete(
            f"/api/v1/users/invitations/{second.json()['invitation']['id']}",
            cookies=_cookie(boss),
        )

        r = client.get("/api/v1/users/invitations", cookies=_cookie(boss))

        assert r.status_code == 200
        rows = r.json()
        assert [row["email"] for row in rows][:2] == [
            "list-b@examplee6e3b1.com",
            "list-a@examplee6e3b1.com",
        ]
        assert rows[0]["status"] == "revoked"
        assert rows[1]["status"] == "pending"

    def test_a_member_cannot_read_it(self, client, db):
        member = _user(db, "member", email="nosy@examplee6e3b1.com")

        r = client.get("/api/v1/users/invitations", cookies=_cookie(member))

        assert r.status_code == 403
