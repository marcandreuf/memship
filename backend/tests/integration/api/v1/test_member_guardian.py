"""A minor's legal guardian: assigning one, and copying them on the mail (#708)."""

import inspect
from datetime import date, time, timedelta
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy.orm import Session

from app.core import email as email_module
from app.core.clock import org_today
from app.core.email import EmailOutcome, mail_about
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.activities.registration_service import _dispatch_registration_email
from app.domains.auth.models import User
from app.domains.billing.models import Receipt, ReceiptReminder
from app.domains.billing.reminder_service import queue_reminder
from app.domains.bookings.notifications import BookingNotification, EmailBookingNotifier
from app.domains.bookings.service import _notification
from app.domains.communications.models import Announcement, AnnouncementRecipient
from app.domains.communications.service import send_announcement
from app.domains.mailing.policy import CATALOG, GUARDIAN_COPY
from app.domains.members.guardian import member_mail_address
from app.domains.members.models import Member, MembershipType
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Contact, ContactType, Party, Person
from app.domains.persons.service import set_primary_email_contact
from app.tasks import email_tasks
from app.tasks.billing_tasks import _send_payment_confirmation
from app.tasks.communication_tasks import send_announcement_task

CHILD = "child@example7d31c9.com"
GUARDIAN = "guardian@example7d31c9.com"
FAMILY = "family@example7d31c9.com"


@pytest.fixture(autouse=True)
def _club(db, monkeypatch):
    """Every template on, the mobile phone type present, and the funnel's own
    sessions joined to this test's transaction."""
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if not org:
        org = OrganizationSettings(id=1, name="Test Club", timezone="Europe/Madrid")
        db.add(org)
    org.communications_config = {
        "templates": {spec.key: {"enabled": True} for spec in CATALOG}
    }
    if not db.query(ContactType).filter(ContactType.code == "phone_mobile").first():
        db.add(ContactType(code="phone_mobile", name="Mobile", channel="phone"))
    db.commit()
    monkeypatch.setattr(
        "app.db.session.SessionLocal",
        lambda: Session(bind=db.connection(), join_transaction_mode="create_savepoint"),
    )


@pytest.fixture
def outbox():
    """The recipient of every mail that reaches the transport, in order."""
    sent: list[str] = []

    def record(to, *args, **kwargs):
        sent.append(to)
        return True

    with (
        patch("app.core.email.send_email", side_effect=record),
        patch("app.core.email.send_email_with_attachment", side_effect=record),
    ):
        yield sent


def _years_ago(db, years: int) -> date:
    today = org_today(db)
    try:
        return today.replace(year=today.year - years)
    except ValueError:  # 29 February
        return today.replace(year=today.year - years, day=28)


def _person(db, name, *, email=None, age=None, national_id=None) -> Person:
    person = Person(
        first_name=name,
        last_name="Family",
        national_id=national_id,
        date_of_birth=_years_ago(db, age) if age is not None else None,
    )
    db.add(person)
    db.flush()
    set_primary_email_contact(db, person.party_id, email)
    return person


def _member(
    db, name, *, email=None, age=10, guardian=None, opted_out=False, is_active=True,
    status="active",
) -> Member:
    mt = db.query(MembershipType).first()
    if not mt:
        mt = MembershipType(name="General", slug="general", base_price=0)
        db.add(mt)
        db.flush()
    person = _person(db, name, email=email, age=age)
    member = Member(
        party_id=person.party_id,
        membership_type_id=mt.id,
        member_number=f"G-{person.party_id}",
        status=status,
        is_active=is_active,
        is_minor=age is not None and age < 18,
        guardian_party_id=guardian.party_id if guardian else None,
        communication_preferences={"email": not opted_out, "sms": False, "push": False},
    )
    db.add(member)
    db.commit()
    return member


def _login(client, db, role="admin", party_id=None):
    if party_id is None:
        party_id = _person(db, role, email=f"{role}-g@example7d31c9.com").party_id
    user = User(
        party_id=party_id,
        email=f"login-{party_id}@example7d31c9.com",
        password_hash=hash_password("password123"),
        role=role,
    )
    db.add(user)
    db.commit()
    client.cookies.update({"access_token": create_access_token(user.id)})


def _booking_mail(member_id, to=CHILD) -> bool:
    """An ``optional`` template."""
    with mail_about(member_id):
        return email_module.send_booking_confirmation_email(
            to, "Alex", "Court 1", "24/07/2026", "10:00"
        )


# --------------------------------------------------------------------- the record


class TestAssigningAGuardian:
    def test_a_person_on_record(self, client, db):
        _login(client, db)
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD)

        response = client.put(
            f"/api/v1/members/{child.id}/guardian", json={"party_id": parent.party_id}
        )

        assert response.status_code == 200, response.text
        assert response.json()["guardian"] == {
            "id": parent.party_id,
            "first_name": "Parent",
            "last_name": "Family",
            "email": GUARDIAN,
        }

    def test_a_new_person_is_not_a_member_and_is_not_counted(self, client, db):
        _login(client, db)
        child = _member(db, "Child", email=CHILD)
        members_before = db.query(Member).count()

        response = client.put(
            f"/api/v1/members/{child.id}/guardian",
            json={
                "person": {
                    "first_name": "New",
                    "last_name": "Parent",
                    "national_id": "12345678Z",
                    "email": "New.Parent@Example7d31c9.com",
                    "phone": "600111222",
                }
            },
        )

        assert response.status_code == 200, response.text
        party_id = response.json()["guardian"]["id"]
        assert db.query(Member).count() == members_before
        assert db.query(Member).filter(Member.party_id == party_id).count() == 0
        assert db.query(User).filter(User.party_id == party_id).count() == 0
        assert client.get("/api/v1/members/").json()["meta"]["total"] == members_before
        detail = client.get(f"/api/v1/members/{child.id}/guardian").json()
        assert detail["email"] == "new.parent@example7d31c9.com"
        assert detail["phone"] == "600111222"
        assert detail["national_id"] == "12345678Z"

    def test_blank_optional_fields_are_stored_as_nothing(self, client, db):
        _login(client, db)
        child = _member(db, "Child", email=CHILD)

        response = client.put(
            f"/api/v1/members/{child.id}/guardian",
            json={
                "person": {
                    "first_name": "New",
                    "last_name": "Parent",
                    "national_id": "",
                    "email": "",
                    "phone": "  ",
                }
            },
        )

        assert response.status_code == 200, response.text
        detail = client.get(f"/api/v1/members/{child.id}/guardian").json()
        assert (detail["email"], detail["phone"], detail["national_id"]) == (None, None, None)

    def test_a_phone_is_saved_without_a_mobile_type(self, client, db):
        """A fresh install holds only the phone types the migrations create."""
        _login(client, db)
        db.query(ContactType).filter(ContactType.code == "phone_mobile").delete()
        db.add(ContactType(code="phone_main", name="Phone", channel="phone"))
        db.commit()
        child = _member(db, "Child", email=CHILD)

        response = client.put(
            f"/api/v1/members/{child.id}/guardian",
            json={"person": {"first_name": "New", "last_name": "Parent", "phone": "600"}},
        )

        assert response.status_code == 200, response.text
        assert client.get(f"/api/v1/members/{child.id}/guardian").json()["phone"] == "600"

    def test_correcting_and_clearing_contact_data(self, client, db):
        _login(client, db)
        parent = _person(db, "Parnet", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent)
        url = f"/api/v1/members/{child.id}/guardian"

        fixed = client.patch(
            url, json={"first_name": "Parent", "email": "fixed@example7d31c9.com", "phone": "600"}
        )
        assert fixed.status_code == 200, fixed.text
        assert fixed.json()["guardian"]["first_name"] == "Parent"
        assert fixed.json()["guardian"]["email"] == "fixed@example7d31c9.com"
        assert client.get(url).json()["phone"] == "600"

        client.patch(url, json={"phone": "601"})
        assert db.query(Contact).filter(
            Contact.party_id == parent.party_id, Contact.channel == "phone"
        ).count() == 1

        cleared = client.patch(url, json={"email": None, "phone": None})
        assert cleared.status_code == 200, cleared.text
        assert client.get(url).json()["email"] is None
        assert client.get(url).json()["phone"] is None

    def test_a_guardian_with_a_login_keeps_an_address(self, client, db):
        _login(client, db)
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        db.add(User(party_id=parent.party_id, email=GUARDIAN, password_hash="x"))
        child = _member(db, "Child", email=CHILD, guardian=parent)

        response = client.patch(f"/api/v1/members/{child.id}/guardian", json={"email": None})

        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "guardian_keeps_email"

    def test_removing_keeps_the_person_and_the_sibling(self, client, db):
        _login(client, db)
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        first = _member(db, "First", email=CHILD, guardian=parent)
        second = _member(db, "Second", email=CHILD, guardian=parent)

        response = client.delete(f"/api/v1/members/{first.id}/guardian")

        assert response.status_code == 200
        assert response.json()["guardian"] is None
        assert client.get(f"/api/v1/members/{second.id}").json()["guardian"]["id"] == parent.party_id

    @pytest.mark.parametrize(
        "who, code",
        [
            ("self", "guardian_is_member"),
            ("minor", "guardian_is_minor"),
            ("company", "guardian_not_person"),
        ],
    )
    def test_who_cannot_be_one(self, client, db, who, code):
        _login(client, db)
        child = _member(db, "Child", email=CHILD)
        if who == "self":
            party_id = child.party_id
        elif who == "minor":
            party_id = _person(db, "Cousin", age=17).party_id
        else:
            company = Party(kind="company", display_name="Acme")
            db.add(company)
            db.commit()
            party_id = company.id

        response = client.put(
            f"/api/v1/members/{child.id}/guardian", json={"party_id": party_id}
        )

        assert response.status_code == 400, response.text
        assert response.json()["detail"]["code"] == code

    @pytest.mark.parametrize("age", [18, 40, None])
    def test_only_a_minor_gets_one(self, client, db, age):
        _login(client, db)
        member = _member(db, "Grown", email=CHILD, age=age)
        people_before = db.query(Person).count()

        response = client.put(
            f"/api/v1/members/{member.id}/guardian",
            json={"person": {"first_name": "New", "last_name": "Parent"}},
        )

        assert response.status_code == 400
        assert response.json()["detail"]["code"] == "member_not_minor"
        assert db.query(Person).count() == people_before

    @pytest.mark.parametrize("body", [{}, {"party_id": 1, "person": {"first_name": "A", "last_name": "B"}}])
    def test_exactly_one_of_person_or_party(self, client, db, body):
        _login(client, db)
        child = _member(db, "Child", email=CHILD)

        response = client.put(f"/api/v1/members/{child.id}/guardian", json=body)

        assert response.status_code == 422

    def test_the_older_write_paths_apply_the_same_rules(self, client, db):
        _login(client, db)
        cousin = _person(db, "Cousin", age=12)
        parent = _person(db, "Parent", age=40)
        child = _member(db, "Child", email=CHILD)
        adult = _member(db, "Adult", email=FAMILY, age=30)

        created = client.post(
            "/api/v1/members/",
            json={
                "first_name": "Kid",
                "last_name": "Family",
                "date_of_birth": str(_years_ago(db, 8)),
                "guardian_party_id": cousin.party_id,
            },
        )
        updated = client.put(
            f"/api/v1/members/{child.id}", json={"guardian_party_id": cousin.party_id}
        )
        on_adult = client.put(
            f"/api/v1/members/{adult.id}", json={"guardian_party_id": parent.party_id}
        )

        assert created.json()["detail"]["code"] == "guardian_is_minor"
        assert updated.json()["detail"]["code"] == "guardian_is_minor"
        assert on_adult.json()["detail"]["code"] == "member_not_minor"

    def test_the_member_sees_no_more_of_their_guardian_than_before(self, client, db):
        parent = _person(db, "Parent", email=GUARDIAN, age=40, national_id="12345678Z")
        child = _member(db, "Child", email=CHILD, guardian=parent)
        _login(client, db, role="member", party_id=child.party_id)
        url = f"/api/v1/members/{child.id}/guardian"

        own = client.get(f"/api/v1/members/{child.id}")

        assert set(own.json()["guardian"]) == {"id", "first_name", "last_name", "email"}
        assert client.get(url).status_code == 403
        assert client.put(url, json={"party_id": parent.party_id}).status_code == 403
        assert client.patch(url, json={"phone": "1"}).status_code == 403
        assert client.delete(url).status_code == 403

    def test_the_picker_can_leave_entities_out(self, client, db):
        _login(client, db)
        _person(db, "Zebra")
        db.add(Party(kind="company", display_name="Zebra Ltd"))
        db.commit()

        both = client.get("/api/v1/parties/search", params={"q": "Zebra"}).json()
        people = client.get(
            "/api/v1/parties/search", params={"q": "Zebra", "persons_only": True}
        ).json()

        assert {p["kind"] for p in both} == {"person", "company"}
        assert [p["kind"] for p in people] == ["person"]


class TestTurningEighteen:
    def test_the_record_follows_the_date_of_birth_not_the_stored_flag(self, client, db):
        _login(client, db)
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        member = _member(db, "Birthday", email=CHILD, age=18, guardian=parent)
        member.is_minor = True  # as written when the record was created
        db.commit()

        assert client.get(f"/api/v1/members/{member.id}").json()["is_minor"] is False
        listed = client.get("/api/v1/members/", params={"search": "Birthday"}).json()
        assert listed["items"][0]["is_minor"] is False
        csv = client.get("/api/v1/members/export.csv", params={"search": "Birthday"}).text
        assert csv.strip().splitlines()[1].endswith("False")

    def test_no_copy_from_the_birthday_on(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        member = _member(db, "Birthday", email=CHILD, age=18, guardian=parent)

        assert _booking_mail(member.id) is True
        assert outbox == [CHILD]

    def test_still_copied_the_day_before(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        member = _member(db, "Birthday", email=CHILD, age=18, guardian=parent)
        member.person.date_of_birth += timedelta(days=1)
        db.commit()

        assert _booking_mail(member.id) is True
        assert outbox == [CHILD, GUARDIAN]


# ---------------------------------------------------------------------- the mail


class TestTheCopy:
    def test_both_get_it_once(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent)

        assert _booking_mail(child.id) is True

        assert outbox == [CHILD, GUARDIAN]

    def test_one_message_when_the_addresses_match(self, db, outbox):
        parent = _person(db, "Parent", email=FAMILY, age=40)
        child = _member(db, "Child", email="Family@Example7d31c9.com", guardian=parent)

        _booking_mail(child.id, to=FAMILY)

        assert outbox == [FAMILY]

    def test_an_adults_mail_is_not_copied_from_a_shared_address(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        _member(db, "Child", email=FAMILY, guardian=parent)
        adult = _member(db, "Adult", email=FAMILY, age=45)

        _booking_mail(adult.id, to=FAMILY)

        assert outbox == [FAMILY]

    def test_a_send_that_names_no_member_is_copied_to_nobody(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        _member(db, "Child", email=CHILD, guardian=parent)

        email_module.send_booking_confirmation_email(CHILD, "A", "Court", "1", "2")

        assert outbox == [CHILD]

    @pytest.mark.parametrize(
        "send",
        [
            lambda: email_module.send_password_reset_email(CHILD, "A", "https://x/reset?t=1"),
            lambda: email_module.send_verification_email(CHILD, "A", "https://x/verify?t=1"),
            lambda: email_module.send_existing_account_email(
                CHILD, "A", "https://x/login", "https://x/reset"
            ),
            lambda: email_module.send_invitation_email(CHILD, "Member", "https://x/accept?t=1"),
            lambda: email_module.send_registration_approved_email(
                CHILD, "A", "M-1", "https://x/login"
            ),
            lambda: email_module.send_billing_summary_email(CHILD, [], 0, False),
        ],
        ids=["reset", "verification", "existing_account", "invitation", "approved", "staff"],
    )
    def test_account_access_and_staff_mail_is_never_copied(self, db, outbox, send):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent)

        with mail_about(child.id):
            send()

        assert outbox == [CHILD]

    def test_every_template_has_been_decided_on(self):
        """A new template is copied to nobody until someone lists it."""
        never = {
            "verification", "password_reset", "registration_existing_account",
            "invitation", "registration_approved", "late_payment_alert",
            "billing_summary", "webhook_digest",
        }
        assert GUARDIAN_COPY | never == {spec.key for spec in CATALOG}
        assert not GUARDIAN_COPY & never


class TestOptOut:
    def test_the_minors_choice_silences_both(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent, opted_out=True)

        assert _booking_mail(child.id) is False
        assert outbox == []

    def test_it_holds_when_a_parent_shares_the_address(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=FAMILY, guardian=parent, opted_out=True)
        _member(db, "Adult", email=FAMILY, age=45)

        assert _booking_mail(child.id, to=FAMILY) is False
        assert outbox == []

    def test_a_guardians_own_opt_out_does_not_silence_the_childs_mail(self, db, outbox):
        parent = _member(db, "Parent", email=GUARDIAN, age=40, opted_out=True)
        child = _member(db, "Child", guardian=parent.person)

        assert _booking_mail(child.id, to=GUARDIAN) is True
        assert outbox == [GUARDIAN]

    def test_operational_mail_still_reaches_both(self, db, outbox):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent, opted_out=True)

        with mail_about(child.id):
            email_module.send_booking_cancelled_email(CHILD, "A", "Court", "1", "2")

        assert outbox == [CHILD, GUARDIAN]


class TestAFailedCopy:
    @pytest.mark.parametrize("failure", [False, RuntimeError("down")])
    def test_leaves_the_primary_as_it_was(self, db, failure):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent)
        sent: list[str] = []

        def transport(to, *args, **kwargs):
            sent.append(to)
            if to == CHILD:
                return True
            if isinstance(failure, Exception):
                raise failure
            return failure

        with patch("app.core.email.send_email", side_effect=transport):
            with mail_about(child.id):
                result = email_module.send_registration_rejected_email(CHILD, "A")

        assert result.outcome is EmailOutcome.SENT
        assert result.failure is None
        assert sent == [CHILD, GUARDIAN]

    def test_a_failed_primary_sends_no_copy(self, db):
        """So that retrying the primary cannot mail the guardian twice."""
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        child = _member(db, "Child", email=CHILD, guardian=parent)

        with patch("app.core.email.send_email", return_value=False) as transport:
            assert _booking_mail(child.id) is False

        transport.assert_called_once()


# ------------------------------------------------- a minor with no address at all


def _receipt(db, member, status="emitted", **extra) -> Receipt:
    receipt = Receipt(
        receipt_number=f"R-{member.id}",
        party_id=member.party_id,
        origin="membership",
        description="Fee",
        base_amount=Decimal("10"),
        vat_rate=Decimal("0"),
        vat_amount=Decimal("0"),
        total_amount=Decimal("10"),
        status=status,
        emission_date=org_today(db),
        **extra,
    )
    db.add(receipt)
    db.commit()
    return receipt


class TestAMinorWithoutAnAddress:
    @pytest.fixture
    def child(self, db):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        return _member(db, "Child", guardian=parent)

    def test_the_guardian_is_where_their_mail_goes(self, db, child):
        assert member_mail_address(db, child) == GUARDIAN

    def test_nowhere_once_they_are_of_age(self, db, child):
        child.person.date_of_birth = _years_ago(db, 18)
        db.commit()

        assert member_mail_address(db, child) is None

    def test_booking_mail(self, db, child, outbox):
        task = email_tasks.send_booking_email_task
        note = BookingNotification(
            to=member_mail_address(db, child),
            about_member_id=child.id,
            member_name="Child",
            space_name="Court",
            date_str="1",
            time_str="2",
        )

        with patch.object(task, "delay", side_effect=lambda **kw: task.run(**kw)):
            EmailBookingNotifier().send_confirmation(note)

        assert outbox == [GUARDIAN]

    def test_receipt_delivery(self, db, child, outbox):
        receipt = _receipt(db, child)

        with patch("app.domains.billing.pdf.generate_receipt_pdf", return_value=b"pdf"):
            assert email_tasks.send_receipt_email_task.run(receipt.id) is True

        assert outbox == [GUARDIAN]

    def test_payment_confirmation(self, db, child, outbox):
        receipt = _receipt(db, child, status="paid", payment_date=org_today(db))

        assert _send_payment_confirmation(db, receipt.id) is True
        assert outbox == [GUARDIAN]

    def test_payment_reminder(self, db, child, outbox):
        receipt = _receipt(db, child, status="overdue", due_date=org_today(db) - timedelta(days=9))
        task = "app.tasks.billing_tasks.send_queued_reminder.delay"

        with patch(task) as delay:
            reminder = queue_reminder(db, receipt, "manual")
            db.commit()
        from app.tasks.billing_tasks import send_queued_reminder

        assert send_queued_reminder.run(*delay.call_args.args) == "sent"
        assert db.get(ReceiptReminder, reminder.id).to_email == GUARDIAN
        assert outbox == [GUARDIAN]

    def test_announcement(self, db, child, outbox):
        admin = _person(db, "Admin", email="ann@example7d31c9.com")
        user = User(party_id=admin.party_id, email="ann@example7d31c9.com", password_hash="x")
        db.add(user)
        db.flush()
        ann = Announcement(
            subject="Hi", body="Hello", target_type="all", status="draft",
            created_by_user_id=user.id,
        )
        db.add(ann)
        db.commit()

        send_announcement(db, ann.id, user)
        db.commit()
        assert send_announcement_task.run(ann.id) == 1

        row = db.query(AnnouncementRecipient).filter_by(member_id=child.id).one()
        assert (row.email_eligible, row.email_sent) == (True, True)
        assert outbox == [GUARDIAN]

    def test_rejected_registration(self, client, db, child, outbox):
        _login(client, db)
        child.status = "pending"
        db.commit()

        response = client.post(f"/api/v1/members/{child.id}/reject", json={})

        assert response.status_code == 200, response.text
        assert outbox == [GUARDIAN]

    def test_their_opt_out_still_counts(self, db, child, outbox):
        child.communication_preferences = {"email": False}
        db.commit()

        assert _booking_mail(child.id, to=GUARDIAN) is False
        assert outbox == []


class TestAMinorWithAnAddress:
    """Each kind of mail, through the code that really sends it. A minor with an
    address of their own is the case that shows the dispatcher names the member:
    without that the mail reaches the child and nobody else."""

    @pytest.fixture
    def child(self, db):
        parent = _person(db, "Parent", email=GUARDIAN, age=40)
        return _member(db, "Child", email=CHILD, guardian=parent)

    def test_enrolment(self, db, child, outbox):
        registration = SimpleNamespace(
            member=child, member_id=child.id, status="confirmed", discounted_amount=None
        )
        activity = SimpleNamespace(name="Summer camp", starts_at=None, location=None)
        task = email_tasks.send_registration_email_task

        with patch.object(task, "delay") as delay:
            _dispatch_registration_email(db, registration, activity, child)
            db.commit()
        task.run(**delay.call_args.kwargs)  # in a worker, after the commit

        assert outbox == [CHILD, GUARDIAN]

    def test_receipt_delivery(self, db, child, outbox):
        receipt = _receipt(db, child)

        with patch("app.domains.billing.pdf.generate_receipt_pdf", return_value=b"pdf"):
            assert email_tasks.send_receipt_email_task.run(receipt.id) is True

        assert outbox == [CHILD, GUARDIAN]

    def test_payment_confirmation(self, db, child, outbox):
        receipt = _receipt(db, child, status="paid", payment_date=org_today(db))

        assert _send_payment_confirmation(db, receipt.id) is True
        assert outbox == [CHILD, GUARDIAN]

    def test_payment_reminder(self, db, child, outbox):
        receipt = _receipt(db, child, status="overdue", due_date=org_today(db) - timedelta(days=9))

        with patch("app.tasks.billing_tasks.send_queued_reminder.delay") as delay:
            queue_reminder(db, receipt, "manual")
            db.commit()
        from app.tasks.billing_tasks import send_queued_reminder

        assert send_queued_reminder.run(*delay.call_args.args) == "sent"
        assert outbox == [CHILD, GUARDIAN]

    def test_booking(self, db, child, outbox):
        slot = SimpleNamespace(start_time=time(10), end_time=time(11), slot_date=org_today(db))
        note = _notification(db, None, slot, SimpleNamespace(name="Court"), child)
        task = email_tasks.send_booking_email_task

        with patch.object(task, "delay", side_effect=lambda **kw: task.run(**kw)):
            EmailBookingNotifier().send_confirmation(note)

        assert outbox == [CHILD, GUARDIAN]

    def test_a_password_reset_reaches_only_the_login_address(self, client, db, child, outbox):
        login = "childs-login@example7d31c9.com"
        db.add(User(party_id=child.party_id, email=login, password_hash="x"))
        db.commit()

        with patch("app.api.v1.endpoints.auth.mailing_enabled", return_value=True):
            response = client.post("/api/v1/auth/password-reset-request", json={"email": login})

        assert response.status_code == 200, response.text
        assert outbox == [login]


def test_every_member_mail_task_takes_the_member():
    """The dispatchers send ``about_member_id``; a task without the parameter
    would refuse the whole mail."""
    for name in (
        "retry_registration_rejected_email_task",
        "send_registration_email_task",
        "send_pending_payment_email_task",
        "send_deadline_reminder_email_task",
        "send_late_payment_refund_email_task",
        "send_unpaid_cancellation_email_task",
        "send_cancellation_email_task",
        "send_promotion_email_task",
        "send_booking_email_task",
    ):
        task = getattr(email_tasks, name)
        assert "about_member_id" in inspect.signature(task.run).parameters, name
