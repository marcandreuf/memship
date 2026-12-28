"""The required-document gate on the member portal (#690 step 3).

Two properties matter more than the happy path.

**The exemptions are the point.** Ruling 8.6 keeps the member's own profile and
the club's published documents reachable, because a member cannot give an
informed acceptance to documents the gate stops them opening. A gate that
blocked the profile would also strand a member who needed to correct their own
details first.

**The exempt set must match the approval gate's.** Two gates on the same routers
that disagree about who is exempt is a permission bypass waiting to be found, so
staff and account-without-member behave identically under both.
"""

from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.consents.models import ConsentDocument, MemberConsent
from app.domains.members.models import Member, MembershipType
from app.domains.auth.models import User
from app.domains.persons.models import Person

SUFFIX = "-cgate"


def _auth_cookie(user):
    return {"access_token": create_access_token(user.id)}


def _membership_type(db):
    existing = (
        db.query(MembershipType)
        .filter(MembershipType.slug == f"gate{SUFFIX}")
        .first()
    )
    if existing:
        return existing
    membership_type = MembershipType(
        name=f"Gate{SUFFIX}", slug=f"gate{SUFFIX}", is_active=True
    )
    db.add(membership_type)
    db.flush()
    return membership_type


def _member_user(db, email, status="active"):
    person = Person(first_name="Gate", last_name="Member", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id,
        email=email,
        password_hash=hash_password("password123"),
        role="member",
    )
    db.add(user)
    db.flush()
    member = Member(
        party_id=person.party_id,
        membership_type_id=_membership_type(db).id,
        status=status,
    )
    db.add(member)
    db.flush()
    return user, member


def _staff_user(db, email, role="admin"):
    person = Person(first_name="Gate", last_name="Staff", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id,
        email=email,
        password_hash=hash_password("password123"),
        role=role,
    )
    db.add(user)
    db.flush()
    return user


def _document(db, **overrides):
    fields = {
        "slug": f"terms{SUFFIX}",
        "title": "Condiciones de contratación",
        "url": "https://example.org/condiciones.pdf",
        "category": "required",
    }
    fields.update(overrides)
    document = ConsentDocument(**fields)
    db.add(document)
    db.flush()
    return document


def _accept(db, member, document, version=None):
    answer = MemberConsent(
        member_id=member.id,
        document_id=document.id,
        document_version=version or document.version,
    )
    db.add(answer)
    db.flush()
    return answer


class TestTheGateBlocks:
    def test_a_member_owing_a_required_document_is_refused(self, client, db):
        user, _member = _member_user(db, f"owes{SUFFIX}@example.org")
        _document(db)
        client.cookies.update(_auth_cookie(user))

        response = client.get("/api/v1/activities")

        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "consents_outstanding"

    def test_the_refusal_names_the_documents(self, client, db):
        """The reason travels as data. A client rendering the landing needs the
        title, the link and the languages — not a slug to guess from."""
        user, _member = _member_user(db, f"named{SUFFIX}@example.org")
        _document(db, locales=["es", "ca"], version=2)
        client.cookies.update(_auth_cookie(user))

        response = client.get("/api/v1/activities")

        documents = response.json()["detail"]["documents"]
        assert len(documents) == 1
        assert documents[0]["slug"] == f"terms{SUFFIX}"
        assert documents[0]["title"] == "Condiciones de contratación"
        assert documents[0]["url"] == "https://example.org/condiciones.pdf"
        assert documents[0]["version"] == 2
        assert documents[0]["locales"] == ["es", "ca"]

    def test_a_refused_required_document_still_blocks(self, client, db):
        """Refusing something the club requires leaves the member outside. A
        ``granted`` false row is an answer, but not an acceptance."""
        user, member = _member_user(db, f"refused{SUFFIX}@example.org")
        document = _document(db)
        db.add(
            MemberConsent(
                member_id=member.id, document_id=document.id, granted=False
            )
        )
        db.flush()
        client.cookies.update(_auth_cookie(user))

        response = client.get("/api/v1/activities")

        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "consents_outstanding"

    def test_a_bumped_version_re_arms_the_gate(self, client, db):
        """Ruling 8.3's whole mechanism: an acceptance is of a version."""
        user, member = _member_user(db, f"bumped{SUFFIX}@example.org")
        document = _document(db)
        _accept(db, member, document)
        client.cookies.update(_auth_cookie(user))
        assert client.get("/api/v1/activities").status_code == 200

        document.version = 2
        db.flush()

        response = client.get("/api/v1/activities")
        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "consents_outstanding"


class TestTheGateLetsThrough:
    def test_a_member_who_has_accepted_passes(self, client, db):
        user, member = _member_user(db, f"accepted{SUFFIX}@example.org")
        document = _document(db)
        _accept(db, member, document)
        client.cookies.update(_auth_cookie(user))

        assert client.get("/api/v1/activities").status_code == 200

    def test_an_optional_document_never_blocks(self, client, db):
        """8.7 — a consent that had to be given to proceed is poor evidence of
        having been freely given."""
        user, _member = _member_user(db, f"optional{SUFFIX}@example.org")
        _document(db, slug=f"photos{SUFFIX}", category="optional")
        client.cookies.update(_auth_cookie(user))

        assert client.get("/api/v1/activities").status_code == 200

    def test_a_notice_never_blocks(self, client, db):
        user, _member = _member_user(db, f"notice{SUFFIX}@example.org")
        _document(db, slug=f"privacy{SUFFIX}", category="notice")
        client.cookies.update(_auth_cookie(user))

        assert client.get("/api/v1/activities").status_code == 200

    def test_a_withdrawn_document_stops_blocking(self, client, db):
        user, _member = _member_user(db, f"withdrawn{SUFFIX}@example.org")
        _document(db, is_active=False)
        client.cookies.update(_auth_cookie(user))

        assert client.get("/api/v1/activities").status_code == 200


class TestExemptionsMatchTheApprovalGate:
    def test_staff_pass_with_documents_outstanding(self, client, db):
        staff = _staff_user(db, f"staff{SUFFIX}@example.org")
        _document(db)
        client.cookies.update(_auth_cookie(staff))

        assert client.get("/api/v1/activities").status_code == 200

    def test_an_account_with_no_member_passes(self, client, db):
        person = Person(first_name="No", last_name="Member")
        db.add(person)
        db.flush()
        user = User(
            party_id=person.party_id,
            email=f"nomember{SUFFIX}@example.org",
            password_hash=hash_password("password123"),
            role="member",
        )
        db.add(user)
        db.flush()
        _document(db)
        client.cookies.update(_auth_cookie(user))

        assert client.get("/api/v1/activities").status_code == 200

    def test_the_approval_refusal_is_reported_first(self, client, db):
        """A member who is both pending and short of an acceptance is told about
        the approval, which is the one they cannot act on themselves."""
        user, _member = _member_user(db, f"both{SUFFIX}@example.org", status="pending")
        _document(db)
        client.cookies.update(_auth_cookie(user))

        response = client.get("/api/v1/activities")

        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "pending_approval"


class TestTheProfileStaysReachable:
    def test_a_blocked_member_can_still_read_their_profile(self, client, db):
        """8.6 — the exemption that makes an informed acceptance possible."""
        user, _member = _member_user(db, f"profile{SUFFIX}@example.org")
        _document(db)
        client.cookies.update(_auth_cookie(user))

        assert client.get("/api/v1/members/me/profile").status_code == 200
