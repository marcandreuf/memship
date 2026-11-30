"""Integration tests for member endpoints."""

from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.members.models import Group, Member, MembershipType
from app.domains.persons.models import Person


def _create_admin(db):
    person = Person(first_name="Admin", last_name="User", email="admin-m@examplee6e3b1.com")
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id,
        email="admin-m@examplee6e3b1.com",
        password_hash=hash_password("password123"),
        role="admin",
        is_active=True,
    )
    db.add(user)
    db.flush()
    return user


def _create_member_user(db, email="member-m@examplee6e3b1.com"):
    person = Person(first_name="Member", last_name="User", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id,
        email=email,
        password_hash=hash_password("password123"),
        role="member",
        is_active=True,
    )
    db.add(user)
    db.flush()

    mt = db.query(MembershipType).first()
    if not mt:
        mt = MembershipType(name="General", slug="general", is_active=True)
        db.add(mt)
        db.flush()

    member = Member(
        party_id=person.party_id,
        membership_type_id=mt.id,
        member_number=f"M-{user.id:04d}",
        status="active",
    )
    db.add(member)
    db.flush()
    return user, member


def _ensure_membership_type(db):
    mt = db.query(MembershipType).first()
    if not mt:
        mt = MembershipType(name="General", slug="general", is_active=True)
        db.add(mt)
        db.flush()
    return mt


def _auth_cookie(user):
    token = create_access_token(user.id)
    return {"access_token": token}


class TestMemberCRUD:
    def test_create_member(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        response = client.post(
            "/api/v1/members/",
            json={
                "first_name": "New",
                "last_name": "Member",
                "email": "new-member@examplee6e3b1.com",
                "membership_type_id": mt.id,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["person"]["first_name"] == "New"
        assert data["member_number"] is not None
        assert data["status"] == "pending"

    def test_list_members(self, client, db):
        admin = _create_admin(db)
        _create_member_user(db, "list-member@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.get("/api/v1/members/")
        assert response.status_code == 200
        data = response.json()
        assert "items" in data
        assert "meta" in data
        assert data["meta"]["total"] >= 1

    def test_search_members(self, client, db):
        admin = _create_admin(db)
        _create_member_user(db, "searchable@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.get("/api/v1/members/?search=searchable")
        assert response.status_code == 200
        items = response.json()["items"]
        assert len(items) >= 1

    def test_filter_by_group_id(self, client, db):
        admin = _create_admin(db)
        client.cookies.update(_auth_cookie(admin))

        # Create a group and a membership type in that group
        group = Group(name="Youth", slug="youth", is_active=True)
        db.add(group)
        db.flush()

        mt_in_group = MembershipType(
            name="Youth Member",
            slug="youth-member",
            group_id=group.id,
            is_active=True,
        )
        db.add(mt_in_group)
        db.flush()

        # Create a membership type NOT in the group
        mt_no_group = MembershipType(
            name="General2",
            slug="general2",
            is_active=True,
        )
        db.add(mt_no_group)
        db.flush()

        # Create member in group
        person1 = Person(first_name="InGroup", last_name="User", email="ingroup@examplee6e3b1.com")
        db.add(person1)
        db.flush()
        member1 = Member(
            party_id=person1.party_id,
            membership_type_id=mt_in_group.id,
            member_number="M-GRP-001",
            status="active",
        )
        db.add(member1)

        # Create member NOT in group
        person2 = Person(first_name="NoGroup", last_name="User", email="nogroup@examplee6e3b1.com")
        db.add(person2)
        db.flush()
        member2 = Member(
            party_id=person2.party_id,
            membership_type_id=mt_no_group.id,
            member_number="M-GRP-002",
            status="active",
        )
        db.add(member2)
        db.flush()

        # Filter by group_id
        response = client.get(f"/api/v1/members/?group_id={group.id}")
        assert response.status_code == 200
        items = response.json()["items"]
        assert len(items) >= 1
        # All returned members should have the membership type in the group
        for item in items:
            assert item["membership_type_id"] == mt_in_group.id

    def test_filter_by_status(self, client, db):
        admin = _create_admin(db)
        _create_member_user(db, "active-member@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.get("/api/v1/members/?status=active")
        assert response.status_code == 200
        items = response.json()["items"]
        for item in items:
            assert item["status"] == "active"

    def test_get_member(self, client, db):
        admin = _create_admin(db)
        _, member = _create_member_user(db, "get-member@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.get(f"/api/v1/members/{member.id}")
        assert response.status_code == 200
        assert response.json()["id"] == member.id

    def test_update_member(self, client, db):
        admin = _create_admin(db)
        _, member = _create_member_user(db, "update-member@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"first_name": "Updated"},
        )
        assert response.status_code == 200
        assert response.json()["person"]["first_name"] == "Updated"

    def test_update_email_leaves_the_login_address_behind(self, client, db):
        """Two addresses doing two jobs since #473.

        This asserted the opposite until then, and correctly: while one column
        was both the address the club writes to and the address the account
        signs in with, moving one without the other was #98. ``users.email`` is
        now identity with no write path from any seat, so the lockstep is gone
        on purpose and a staff write reaches the mailing address only.
        """
        admin = _create_admin(db)
        user, member = _create_member_user(db, "old-address@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": "new-address@examplee6e3b1.com"},
        )
        assert response.status_code == 200
        assert response.json()["person"]["email"] == "new-address@examplee6e3b1.com"
        db.refresh(user)
        assert user.email == "old-address@examplee6e3b1.com"

    def test_staff_may_point_a_member_at_an_address_another_login_holds(
        self, client, db
    ):
        """Also inverted by #473, and for a reason worth stating.

        The 409 this used to assert was login uniqueness, enforced because the
        write landed on ``users.email``. It no longer does, and the mailing
        address is deliberately not unique: a minor and their guardian share
        one inbox. Composing that household is a staff action, so this seat is
        allowed to create the collision and the member's own seat is not
        (``test_persons_email_split.py``). Neither login moves either way.
        """
        admin = _create_admin(db)
        user, member = _create_member_user(db, "mine@examplee6e3b1.com")
        other, _ = _create_member_user(db, "theirs@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": "theirs@examplee6e3b1.com"},
        )
        assert response.status_code == 200
        db.refresh(user)
        db.refresh(other)
        assert member.person.email == "theirs@examplee6e3b1.com"
        assert user.email == "mine@examplee6e3b1.com"
        assert other.email == "theirs@examplee6e3b1.com"

    def test_update_email_cannot_clear_a_login_address(self, client, db):
        admin = _create_admin(db)
        _, member = _create_member_user(db, "keep-me@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"email": None},
        )
        assert response.status_code == 400

    def test_update_email_on_a_member_without_login_touches_only_the_person(
        self, client, db
    ):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))
        created = client.post(
            "/api/v1/members/",
            json={"first_name": "No", "last_name": "Login", "membership_type_id": mt.id},
        ).json()

        response = client.put(
            f"/api/v1/members/{created['id']}",
            json={"email": "no-login@examplee6e3b1.com"},
        )
        assert response.status_code == 200
        assert response.json()["person"]["email"] == "no-login@examplee6e3b1.com"
        assert (
            db.query(User).filter(User.email == "no-login@examplee6e3b1.com").first()
            is None
        )

    def test_member_cannot_list(self, client, db):
        _, member = _create_member_user(db, "no-list@examplee6e3b1.com")
        user = member.user
        client.cookies.update(_auth_cookie(user))

        response = client.get("/api/v1/members/")
        assert response.status_code == 403


class TestMemberStatus:
    def test_change_status_pending_to_active(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        # Create a pending member
        create_resp = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Pending",
                "last_name": "User",
                "membership_type_id": mt.id,
            },
        )
        member_id = create_resp.json()["id"]

        response = client.put(
            f"/api/v1/members/{member_id}/status",
            json={"status": "active"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "active"

    def test_invalid_status_transition(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        # Create and activate member
        create_resp = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Active",
                "last_name": "User",
                "membership_type_id": mt.id,
            },
        )
        member_id = create_resp.json()["id"]
        client.put(
            f"/api/v1/members/{member_id}/status",
            json={"status": "active"},
        )

        # Try invalid transition: active -> pending
        response = client.put(
            f"/api/v1/members/{member_id}/status",
            json={"status": "pending"},
        )
        assert response.status_code == 400


class TestMemberSelfService:
    def test_member_can_view_own_profile(self, client, db):
        user, member = _create_member_user(db, "self-view@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.get(f"/api/v1/members/{member.id}")
        assert response.status_code == 200

    def test_member_cannot_view_other(self, client, db):
        user, _ = _create_member_user(db, "self-only@examplee6e3b1.com")
        _, other_member = _create_member_user(db, "other@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.get(f"/api/v1/members/{other_member.id}")
        assert response.status_code == 403

    def test_member_can_update_own(self, client, db):
        user, member = _create_member_user(db, "self-update@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"first_name": "MySelf"},
        )
        assert response.status_code == 200
        assert response.json()["person"]["first_name"] == "MySelf"


class TestCommunicationPreferences:
    """The member's own channel choice (#230).

    It had no write path before: the column existed and two places read it, so
    the only way to opt a member out was raw SQL. It belongs to the member, not
    to staff, which is why it sits in ``MemberSelfUpdate`` rather than in the
    staff-only fields ``MemberUpdate`` adds back.
    """

    def test_a_member_can_switch_club_email_off_for_themselves(self, client, db):
        user, member = _create_member_user(db, "prefs-self@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"communication_preferences": {"email": False}},
        )

        assert response.status_code == 200
        assert response.json()["communication_preferences"] == {
            "email": False,
            "sms": False,
            "push": False,
        }
        db.refresh(member)
        assert member.communication_preferences["email"] is False

    def test_the_response_carries_the_stored_preference(self, client, db):
        admin = _create_admin(db)
        _, member = _create_member_user(db, "prefs-read@examplee6e3b1.com")
        member.communication_preferences = {
            "email": False,
            "sms": True,
            "push": False,
        }
        db.commit()
        client.cookies.update(_auth_cookie(admin))

        response = client.get(f"/api/v1/members/{member.id}")

        assert response.status_code == 200
        assert response.json()["communication_preferences"]["email"] is False
        assert response.json()["communication_preferences"]["sms"] is True

    def test_a_row_that_never_stored_one_reads_as_null(self, client, db):
        """Rows predating the column's default must not be given a choice the
        member never made."""
        admin = _create_admin(db)
        _, member = _create_member_user(db, "prefs-null@examplee6e3b1.com")
        member.communication_preferences = None
        db.commit()
        client.cookies.update(_auth_cookie(admin))

        response = client.get(f"/api/v1/members/{member.id}")

        assert response.status_code == 200
        assert response.json()["communication_preferences"] is None

    def test_the_unnamed_channels_keep_their_defaults(self, client, db):
        """A body that sets one channel must not silently clear the others."""
        user, member = _create_member_user(db, "prefs-partial@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"communication_preferences": {"sms": True}},
        )

        assert response.status_code == 200
        assert response.json()["communication_preferences"] == {
            "email": True,
            "sms": True,
            "push": False,
        }

    def test_an_unknown_channel_is_rejected(self, client, db):
        """A typo must fail loudly rather than land in the JSONB column."""
        user, member = _create_member_user(db, "prefs-typo@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"communication_preferences": {"emial": False}},
        )

        assert response.status_code == 422

    def test_a_member_cannot_set_it_on_someone_else(self, client, db):
        user, _ = _create_member_user(db, "prefs-mine@examplee6e3b1.com")
        _, other = _create_member_user(db, "prefs-theirs@examplee6e3b1.com")
        client.cookies.update(_auth_cookie(user))

        response = client.put(
            f"/api/v1/members/{other.id}",
            json={"communication_preferences": {"email": False}},
        )

        assert response.status_code == 403

    def test_staff_can_set_it_on_a_members_behalf(self, client, db):
        """A member who asks at the desk, or one with no portal login at all."""
        admin = _create_admin(db)
        _, member = _create_member_user(db, "prefs-desk@examplee6e3b1.com")
        db.commit()
        client.cookies.update(_auth_cookie(admin))

        response = client.put(
            f"/api/v1/members/{member.id}",
            json={"communication_preferences": {"email": False}},
        )

        assert response.status_code == 200
        assert response.json()["communication_preferences"]["email"] is False


class TestGuardianMinor:
    def test_create_minor_with_guardian(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        # Create guardian person
        guardian = Person(first_name="Parent", last_name="García", email="parent@examplee6e3b1.com")
        db.add(guardian)
        db.flush()

        response = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Child",
                "last_name": "García",
                "date_of_birth": "2018-06-15",
                "membership_type_id": mt.id,
                "guardian_party_id": guardian.party_id,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["is_minor"] is True
        assert data["guardian"] is not None
        assert data["guardian"]["first_name"] == "Parent"
        assert data["guardian"]["last_name"] == "García"

    def test_create_adult_not_minor(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        response = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Adult",
                "last_name": "User",
                "date_of_birth": "1990-01-01",
                "membership_type_id": mt.id,
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["is_minor"] is False
        assert data["guardian"] is None

    def test_create_without_dob_not_minor(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        response = client.post(
            "/api/v1/members/",
            json={
                "first_name": "NoDob",
                "last_name": "User",
                "membership_type_id": mt.id,
            },
        )
        assert response.status_code == 201
        assert response.json()["is_minor"] is False

    def test_update_dob_recalculates_minor(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        # Create adult member
        create_resp = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Was",
                "last_name": "Adult",
                "date_of_birth": "1990-01-01",
                "membership_type_id": mt.id,
            },
        )
        member_id = create_resp.json()["id"]
        assert create_resp.json()["is_minor"] is False

        # Update DOB to make them a minor
        response = client.put(
            f"/api/v1/members/{member_id}",
            json={"date_of_birth": "2020-01-01"},
        )
        assert response.status_code == 200
        assert response.json()["is_minor"] is True

    def test_guardian_can_have_multiple_minors(self, client, db):
        admin = _create_admin(db)
        mt = _ensure_membership_type(db)
        client.cookies.update(_auth_cookie(admin))

        guardian = Person(first_name="Multi", last_name="Parent", email="multi-parent@examplee6e3b1.com")
        db.add(guardian)
        db.flush()

        # Create first minor
        resp1 = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Child1",
                "last_name": "Parent",
                "date_of_birth": "2016-03-01",
                "guardian_party_id": guardian.party_id,
                "membership_type_id": mt.id,
            },
        )
        assert resp1.status_code == 201
        assert resp1.json()["guardian"]["id"] == guardian.party_id

        # Create second minor with same guardian
        resp2 = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Child2",
                "last_name": "Parent",
                "date_of_birth": "2019-07-15",
                "guardian_party_id": guardian.party_id,
                "membership_type_id": mt.id,
            },
        )
        assert resp2.status_code == 201
        assert resp2.json()["guardian"]["id"] == guardian.party_id
        assert resp1.json()["id"] != resp2.json()["id"]
