"""Integration tests for payment reminders — overdue transition, schedule, sending."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

import pytest

from app.core.email import EmailOutcome
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.billing.models import PaymentProvider, Receipt, ReceiptReminder
from app.domains.billing.reminder_service import (
    mark_overdue,
    queue_reminder,
    reminders_due,
    run_scheduled_reminders,
    send_reminder,
)
from app.tasks.billing_tasks import send_queued_reminder
from app.domains.members.models import Member, MembershipType
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Person

TODAY = date(2026, 6, 15)
_UNSET = object()


def _create_user(db, role="admin", suffix="rem"):
    person = Person(first_name="Test", last_name="User", email=f"{suffix}-{role}@examplee6e3b1.com")
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id,
        email=f"{suffix}-{role}@examplee6e3b1.com",
        password_hash=hash_password("password123"),
        role=role,
    )
    db.add(user)
    db.flush()
    return user


@pytest.fixture(autouse=True)
def _templates_enabled():
    """Outbound templates default to off. These tests cover the reminder send
    path rather than the gate, so stub it open — the gate opens its own session
    and would not see a value this suite has not committed."""
    with patch("app.core.email._template_enabled", return_value=True):
        yield


def _auth_cookie(user):
    return {"access_token": create_access_token(user.id)}


def _ensure_org_settings(db, features=None, reminder_template=True):
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if not org:
        org = OrganizationSettings(
            id=1,
            name="Test Organization",
            locale="es",
            timezone="Europe/Madrid",
            currency="EUR",
            date_format="DD/MM/YYYY",
            invoice_prefix="FAC",
            invoice_next_number=1,
            invoice_annual_reset=True,
            default_vat_rate=21.00,
        )
        db.add(org)
        db.flush()
    # The reminder paths consult the policy with the caller's session, so this
    # is the real switch rather than a stub. Default on: most of this suite
    # covers what happens when a reminder does go out. Pass False for the
    # opted-out state, which is what a fresh install actually looks like.
    org.communications_config = {
        "templates": {"payment_reminder": {"enabled": reminder_template}}
    }
    if features is not None:
        org.features = features
    db.flush()
    return org


def _create_member(db, suffix="m1", email=_UNSET):
    person = Person(
        first_name="María",
        last_name="García",
        email=f"maria-{suffix}@examplee6e3b1.com" if email is _UNSET else email,
    )
    db.add(person)
    db.flush()
    mtype = MembershipType(name=f"Member {suffix}", slug=f"type-{suffix}", base_price=50.00)
    db.add(mtype)
    db.flush()
    member = Member(
        party_id=person.party_id,
        membership_type_id=mtype.id,
        member_number=f"M-{suffix}",
        status="active",
    )
    db.add(member)
    db.flush()
    return member


def _create_receipt(
    db, member, suffix="r1", status="emitted", due_date=None, paid=False, origin="membership"
):
    receipt = Receipt(
        receipt_number=f"R-{suffix}",
        party_id=member.party_id,
        origin=origin,
        description="Membership fee",
        base_amount=Decimal("50.00"),
        vat_rate=Decimal("0.00"),
        vat_amount=Decimal("0.00"),
        total_amount=Decimal("50.00"),
        status=status,
        emission_date=date(2026, 6, 1),
        due_date=due_date,
        payment_date=TODAY if paid else None,
    )
    db.add(receipt)
    db.flush()
    return receipt


def _add_reminder(db, receipt, sent_at, status="sent", number=1):
    rem = ReceiptReminder(
        receipt_id=receipt.id,
        reminder_number=number,
        channel="email",
        status=status,
        to_email="x@examplee6e3b1.com",
        triggered_by="scheduled",
        sent_at=sent_at,
    )
    db.add(rem)
    db.flush()
    return rem


def _patch_email_sent(monkeypatch, ok=True):
    monkeypatch.setattr("app.core.email.send_email", lambda to, subject, html_body: ok)


def _capture_reminder_email(monkeypatch):
    """Capture the kwargs passed to ``send_payment_reminder_email`` (Pay-Now vs bank).

    Returns a dict that ``send_reminder`` fills in on the next call.
    """
    captured = {}

    def _fake(**kwargs):
        captured.update(kwargs)
        return EmailOutcome.SENT

    monkeypatch.setattr(
        "app.domains.billing.reminder_service.send_payment_reminder_email", _fake
    )
    return captured


# --- Overdue transition ---


class TestMarkOverdue:
    def test_flips_emitted_past_due(self, db):
        member = _create_member(db, "mo1")
        r = _create_receipt(db, member, "mo1", "emitted", due_date=TODAY - timedelta(days=1))
        assert mark_overdue(db, TODAY) == 1
        db.refresh(r)
        assert r.status == "overdue"

    def test_leaves_not_yet_due(self, db):
        member = _create_member(db, "mo2")
        r = _create_receipt(db, member, "mo2", "emitted", due_date=TODAY + timedelta(days=5))
        assert mark_overdue(db, TODAY) == 0
        db.refresh(r)
        assert r.status == "emitted"

    def test_ignores_paid_receipt(self, db):
        member = _create_member(db, "mo3")
        r = _create_receipt(
            db, member, "mo3", "emitted", due_date=TODAY - timedelta(days=10), paid=True
        )
        assert mark_overdue(db, TODAY) == 0
        db.refresh(r)
        assert r.status == "emitted"

    def test_flips_pending_past_due(self, db):
        """Membership fees and manually created receipts are born ``pending``.
        Filtering on ``emitted`` alone kept every one of them out of the dunning
        pipeline, since reminders only look at ``overdue``."""
        member = _create_member(db, "mo4")
        r = _create_receipt(db, member, "mo4", "pending", due_date=TODAY - timedelta(days=1))

        assert mark_overdue(db, TODAY) == 1

        db.refresh(r)
        assert r.status == "overdue"

    def test_leaves_a_receipt_with_no_due_date_alone(self, db):
        member = _create_member(db, "mo5")
        r = _create_receipt(db, member, "mo5", "pending", due_date=None)

        assert mark_overdue(db, TODAY) == 0

        db.refresh(r)
        assert r.status == "pending"

    def test_ignores_cancelled_and_paid_statuses(self, db):
        member = _create_member(db, "mo6")
        past = TODAY - timedelta(days=30)
        cancelled = _create_receipt(db, member, "mo6a", "cancelled", due_date=past)
        returned = _create_receipt(db, member, "mo6b", "returned", due_date=past)

        assert mark_overdue(db, TODAY) == 0

        db.refresh(cancelled)
        db.refresh(returned)
        assert cancelled.status == "cancelled"
        assert returned.status == "returned"


# --- Schedule logic ---


class TestDonationsAreNotDebt:
    """A donation nobody completed leaves an unpaid receipt behind, and chasing
    it tells a member they owe money for a gift they decided not to make
    (#432). The dunning run selected purely on status, so it would have."""

    def test_mark_overdue_leaves_a_donation_alone(self, db):
        member = _create_member(db, "dn1")
        r = _create_receipt(
            db, member, "dn1", "emitted", due_date=TODAY - timedelta(days=30), origin="donation"
        )
        assert mark_overdue(db, TODAY) == 0
        db.refresh(r)
        assert r.status == "emitted"

    def test_mark_overdue_still_flips_the_membership_fee_beside_it(self, db):
        """Negative control: the same call, the same dates, a membership origin.
        Without this a filter that excluded everything would pass the test above."""
        member = _create_member(db, "dn2")
        donation = _create_receipt(
            db, member, "dn2a", "emitted", due_date=TODAY - timedelta(days=30), origin="donation"
        )
        fee = _create_receipt(
            db, member, "dn2b", "emitted", due_date=TODAY - timedelta(days=30)
        )
        assert mark_overdue(db, TODAY) == 1
        db.refresh(donation)
        db.refresh(fee)
        assert donation.status == "emitted"
        assert fee.status == "overdue"

    def test_reminders_due_skips_a_donation_already_overdue(self, db):
        """``mark_overdue`` can no longer produce one, but the receipt endpoints
        can still set the status, so the send path filters independently."""
        member = _create_member(db, "dn3")
        _create_receipt(
            db, member, "dn3", "overdue", due_date=TODAY - timedelta(days=30), origin="donation"
        )
        assert reminders_due(db, TODAY, days_after_due=1, repeat_days=7, max_count=3) == []


class TestRemindersDue:
    def test_first_reminder_after_days_after_due(self, db):
        member = _create_member(db, "rd1")
        # due 3 days ago, days_after_due=3 → due today
        _create_receipt(db, member, "rd1", "overdue", due_date=TODAY - timedelta(days=3))
        due = reminders_due(db, TODAY, days_after_due=3, repeat_days=7, max_count=3)
        assert len(due) == 1

    def test_not_due_before_days_after_due(self, db):
        member = _create_member(db, "rd2")
        # due 1 day ago, days_after_due=3 → not yet
        _create_receipt(db, member, "rd2", "overdue", due_date=TODAY - timedelta(days=1))
        due = reminders_due(db, TODAY, days_after_due=3, repeat_days=7, max_count=3)
        assert due == []

    def test_repeat_cadence_due_after_repeat_days(self, db):
        member = _create_member(db, "rd3")
        r = _create_receipt(db, member, "rd3", "overdue", due_date=TODAY - timedelta(days=20))
        # last reminder 8 days ago, repeat=7 → due again
        _add_reminder(db, r, datetime(2026, 6, 7, tzinfo=timezone.utc))
        due = reminders_due(db, TODAY, 3, 7, 3)
        assert [x.id for x in due] == [r.id]

    def test_repeat_cadence_not_due_within_repeat_days(self, db):
        member = _create_member(db, "rd3b")
        r = _create_receipt(db, member, "rd3b", "overdue", due_date=TODAY - timedelta(days=20))
        # last reminder 3 days ago, repeat=7 → not yet
        _add_reminder(db, r, datetime(2026, 6, 12, tzinfo=timezone.utc))
        assert reminders_due(db, TODAY, 3, 7, 3) == []

    def test_stops_at_max_count(self, db):
        member = _create_member(db, "rd4")
        r = _create_receipt(db, member, "rd4", "overdue", due_date=TODAY - timedelta(days=40))
        for i, d in enumerate([1, 8, 15], start=1):
            _add_reminder(db, r, datetime(2026, 5, d, tzinfo=timezone.utc), number=i)
        # 3 sent, max 3 → not due
        assert reminders_due(db, TODAY, 3, 7, 3) == []

    def test_one_per_day_guard(self, db):
        member = _create_member(db, "rd5")
        r = _create_receipt(db, member, "rd5", "overdue", due_date=TODAY - timedelta(days=20))
        # reminder already sent today → skip even though repeat elapsed
        _add_reminder(db, r, datetime(2026, 6, 15, 8, tzinfo=timezone.utc))
        assert reminders_due(db, TODAY, 3, 7, 3) == []


# --- Sending ---


class TestSendReminder:
    def test_writes_sent_row(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=True)
        _ensure_org_settings(db)
        member = _create_member(db, "sr1")
        r = _create_receipt(db, member, "sr1", "overdue", due_date=TODAY - timedelta(days=5))
        reminder = send_reminder(db, r, "manual", user_id=None, today=TODAY)
        assert reminder.status == "sent"
        assert reminder.reminder_number == 1
        assert reminder.to_email == "maria-sr1@examplee6e3b1.com"

    def test_records_failed_when_no_transport(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=False)
        _ensure_org_settings(db)
        member = _create_member(db, "sr2")
        r = _create_receipt(db, member, "sr2", "overdue", due_date=TODAY - timedelta(days=5))
        reminder = send_reminder(db, r, "scheduled", today=TODAY)
        assert reminder.status == "failed"

    def test_raises_when_no_email(self, db):
        _ensure_org_settings(db)
        member = _create_member(db, "sr3", email=None)
        r = _create_receipt(db, member, "sr3", "overdue", due_date=TODAY - timedelta(days=5))
        try:
            send_reminder(db, r, "manual", today=TODAY)
            assert False, "expected ValueError"
        except ValueError:
            pass


# --- Pay-Now link vs bank-transfer fallback (T7) ---


class TestPayNowLink:
    def test_pay_now_link_when_online_provider_active(self, db, monkeypatch):
        captured = _capture_reminder_email(monkeypatch)
        _ensure_org_settings(db)
        db.add(
            PaymentProvider(
                provider_type="stripe", display_name="Stripe", status="active"
            )
        )
        db.flush()
        member = _create_member(db, "pn1")
        r = _create_receipt(db, member, "pn1", "overdue", due_date=TODAY - timedelta(days=5))
        send_reminder(db, r, "manual", today=TODAY)
        assert captured["pay_now_url"] is not None
        assert captured["bank_details"] is None

    def test_pay_now_points_at_the_member_page(self, db, monkeypatch):
        """It used to link /receipts — the admin list, gated on `billing.read`.

        The portal layout bounced the recipient of every reminder we sent to
        /dashboard, so the only call to action in a dunning email went nowhere
        for the person it was addressed to. /my-receipts wants
        `self.billing.read`, which is what a member holds.
        """
        captured = _capture_reminder_email(monkeypatch)
        _ensure_org_settings(db)
        db.add(
            PaymentProvider(
                provider_type="stripe", display_name="Stripe", status="active"
            )
        )
        db.flush()
        member = _create_member(db, "pn3")
        r = _create_receipt(
            db, member, "pn3", "overdue", due_date=TODAY - timedelta(days=5)
        )
        send_reminder(db, r, "manual", today=TODAY)

        url = captured["pay_now_url"]
        assert url.endswith("/my-receipts"), url
        assert not url.endswith("/receipts") or "/my-receipts" in url

    def test_bank_fallback_when_no_provider(self, db, monkeypatch):
        captured = _capture_reminder_email(monkeypatch)
        org = _ensure_org_settings(db)
        org.bank_name = "Caixa Test"
        org.bank_iban = "ES9121000418450200051332"
        db.flush()
        member = _create_member(db, "pn2")
        r = _create_receipt(db, member, "pn2", "overdue", due_date=TODAY - timedelta(days=5))
        send_reminder(db, r, "manual", today=TODAY)
        assert captured["pay_now_url"] is None
        assert captured["bank_details"] is not None
        assert "ES9121000418450200051332" in captured["bank_details"]


# --- Scheduled orchestration ---


class TestRunScheduled:
    def test_disabled_noop(self, db):
        _ensure_org_settings(db, features={"payment_reminders_enabled": False})
        member = _create_member(db, "rs1")
        _create_receipt(db, member, "rs1", "emitted", due_date=TODAY - timedelta(days=10))
        summary = run_scheduled_reminders(db, today=TODAY)
        assert summary == {
            "overdue_marked": 0,
            "reminders_sent": 0,
            "suppressed": 0,
            "failures": 0,
        }

    def test_marks_and_sends(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=True)
        _ensure_org_settings(
            db,
            features={
                "payment_reminders_enabled": True,
                "reminder_days_after_due": 3,
                "reminder_repeat_days": 7,
                "reminder_max_count": 3,
            },
        )
        member = _create_member(db, "rs2")
        _create_receipt(db, member, "rs2", "emitted", due_date=TODAY - timedelta(days=10))
        summary = run_scheduled_reminders(db, today=TODAY)
        assert summary["overdue_marked"] == 1
        assert summary["reminders_sent"] == 1
        assert summary["failures"] == 0


# --- Manual endpoint ---


class TestQueueReminder:
    """The request path writes the row and hands the send to the worker after
    the commit — the admin never waits on SMTP."""

    def test_row_is_queued_and_the_task_fires_after_commit(self, db):
        _ensure_org_settings(db)
        member = _create_member(db, "qr1")
        r = _create_receipt(db, member, "qr1", "overdue", due_date=TODAY - timedelta(days=5))

        with patch("app.tasks.billing_tasks.send_queued_reminder.delay") as delay:
            reminder = queue_reminder(db, r, "manual", user_id=None, today=TODAY)
            assert reminder.status == "queued"
            assert reminder.reminder_number == 1
            assert reminder.to_email == "maria-qr1@examplee6e3b1.com"
            delay.assert_not_called()

            db.commit()

        delay.assert_called_once()
        reminder_id, payload = delay.call_args.args
        assert reminder_id == reminder.id
        assert payload["to"] == "maria-qr1@examplee6e3b1.com"
        assert payload["receipt_number"] == r.receipt_number
        assert payload["days_overdue"] == 5

    def test_a_queued_reminder_counts_towards_the_next_number(self, db):
        """A second click before the worker has run must not restart at #1
        or slip past the cap."""
        _ensure_org_settings(db)
        member = _create_member(db, "qr2")
        r = _create_receipt(db, member, "qr2", "overdue", due_date=TODAY - timedelta(days=5))

        with patch("app.tasks.billing_tasks.send_queued_reminder.delay"):
            first = queue_reminder(db, r, "manual", today=TODAY)
            db.refresh(r)
            second = queue_reminder(db, r, "manual", today=TODAY)
        assert (first.reminder_number, second.reminder_number) == (1, 2)

    def test_raises_when_no_email(self, db):
        _ensure_org_settings(db)
        member = _create_member(db, "qr3", email=None)
        r = _create_receipt(db, member, "qr3", "overdue", due_date=TODAY - timedelta(days=5))
        with pytest.raises(ValueError):
            queue_reminder(db, r, "manual", today=TODAY)
        assert db.query(ReceiptReminder).filter_by(receipt_id=r.id).count() == 0


class TestQueuedReminderTask:
    def _queued(self, db, suffix):
        _ensure_org_settings(db)
        member = _create_member(db, suffix)
        r = _create_receipt(db, member, suffix, "overdue", due_date=TODAY - timedelta(days=5))
        with patch("app.tasks.billing_tasks.send_queued_reminder.delay") as delay:
            queue_reminder(db, r, "manual", today=TODAY)
            db.commit()
        return delay.call_args.args

    def test_records_sent(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=True)
        reminder_id, payload = self._queued(db, "qt1")
        monkeypatch.setattr("app.db.session.SessionLocal", lambda: db)
        # The send opens and closes a session of its own to look for a guardian;
        # here that factory hands back the test session, which must stay open.
        monkeypatch.setattr(db, "close", lambda: None)

        assert send_queued_reminder.run(reminder_id, payload) == "sent"
        row = db.get(ReceiptReminder, reminder_id)
        assert row.status == "sent"
        assert row.error is None

    def test_records_failed_with_the_error(self, db, monkeypatch):
        def boom(**kwargs):
            raise RuntimeError("smtp down")

        monkeypatch.setattr(
            "app.domains.billing.reminder_service.send_payment_reminder_email", boom
        )
        reminder_id, payload = self._queued(db, "qt2")
        monkeypatch.setattr("app.db.session.SessionLocal", lambda: db)

        assert send_queued_reminder.run(reminder_id, payload) == "failed"
        row = db.get(ReceiptReminder, reminder_id)
        assert row.status == "failed"
        assert row.error == "smtp down"

    def test_skips_a_row_that_is_no_longer_queued(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=True)
        reminder_id, payload = self._queued(db, "qt3")
        db.get(ReceiptReminder, reminder_id).status = "sent"
        db.flush()
        monkeypatch.setattr("app.db.session.SessionLocal", lambda: db)

        assert send_queued_reminder.run(reminder_id, payload) == "not_queued"


class TestManualEndpoint:
    def test_send_reminder_queues_and_returns_at_once(self, client, db, monkeypatch):
        _ensure_org_settings(db)
        user = _create_user(db, "admin", "me1")
        member = _create_member(db, "me1")
        r = _create_receipt(db, member, "me1", "overdue", due_date=TODAY - timedelta(days=5))
        with patch("app.tasks.billing_tasks.send_queued_reminder.delay") as delay:
            resp = client.post(
                f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
            )
        assert resp.status_code == 200
        assert resp.json()["status"] == "queued"
        assert resp.json()["triggered_by"] == "manual"
        delay.assert_called_once()

    def test_a_queued_reminder_counts_against_the_cap(self, client, db, monkeypatch):
        _ensure_org_settings(db, features={"reminder_max_count": 1})
        user = _create_user(db, "admin", "me6")
        member = _create_member(db, "me6")
        r = _create_receipt(db, member, "me6", "overdue", due_date=TODAY - timedelta(days=5))
        with patch("app.tasks.billing_tasks.send_queued_reminder.delay"):
            first = client.post(
                f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
            )
            second = client.post(
                f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
            )
        assert first.status_code == 200
        assert second.status_code == 409

    def test_send_forbidden_for_member(self, client, db):
        _ensure_org_settings(db)
        user = _create_user(db, "member", "me2")
        member = _create_member(db, "me2")
        r = _create_receipt(db, member, "me2", "overdue", due_date=TODAY - timedelta(days=5))
        resp = client.post(
            f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
        )
        assert resp.status_code == 403

    def test_send_409_when_not_payable(self, client, db):
        _ensure_org_settings(db)
        user = _create_user(db, "admin", "me3")
        member = _create_member(db, "me3")
        r = _create_receipt(db, member, "me3", "paid", due_date=TODAY - timedelta(days=5))
        resp = client.post(
            f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
        )
        assert resp.status_code == 409

    def test_send_409_when_max_reached(self, client, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=True)
        _ensure_org_settings(db, features={"reminder_max_count": 2})
        user = _create_user(db, "admin", "me4")
        member = _create_member(db, "me4")
        r = _create_receipt(db, member, "me4", "overdue", due_date=TODAY - timedelta(days=5))
        _add_reminder(db, r, datetime(2026, 6, 1, tzinfo=timezone.utc), number=1)
        _add_reminder(db, r, datetime(2026, 6, 8, tzinfo=timezone.utc), number=2)
        resp = client.post(
            f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
        )
        assert resp.status_code == 409

    def test_list_reminders(self, client, db):
        _ensure_org_settings(db)
        user = _create_user(db, "admin", "me5")
        member = _create_member(db, "me5")
        r = _create_receipt(db, member, "me5", "overdue", due_date=TODAY - timedelta(days=5))
        _add_reminder(db, r, datetime(2026, 6, 10, tzinfo=timezone.utc), number=1)
        resp = client.get(
            f"/api/v1/receipts/{r.id}/reminders", cookies=_auth_cookie(user)
        )
        assert resp.status_code == 200
        assert len(resp.json()) == 1
        assert resp.json()[0]["reminder_number"] == 1

    def test_list_reminders_404(self, client, db):
        _ensure_org_settings(db)
        user = _create_user(db, "admin", "me6")
        resp = client.get("/api/v1/receipts/999999/reminders", cookies=_auth_cookie(user))
        assert resp.status_code == 404


# --- A switched-off template is not a delivery failure (#219) ---------------


class TestSuppressedIsNotAFailure:
    """`payment_reminder` ships off, so this is the ordinary state of a fresh
    install. Reporting it as a failed send sends the administrator looking for a
    broken mail transport when the switch is in their own settings."""

    def test_a_suppressed_send_is_recorded_as_skipped_not_failed(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=True)
        _ensure_org_settings(db, reminder_template=False)
        member = _create_member(db, "sup1")
        r = _create_receipt(db, member, "sup1", "overdue", due_date=TODAY - timedelta(days=5))

        # The real gate, not the suite's stub: this is the fact under test.
        with patch("app.core.email._template_enabled", return_value=False):
            reminder = send_reminder(db, r, "manual", today=TODAY)

        assert reminder.status == "skipped"
        assert reminder.error is None

    def test_a_real_transport_failure_still_says_so(self, db, monkeypatch):
        _patch_email_sent(monkeypatch, ok=False)
        _ensure_org_settings(db)
        member = _create_member(db, "sup2")
        r = _create_receipt(db, member, "sup2", "overdue", due_date=TODAY - timedelta(days=5))

        reminder = send_reminder(db, r, "scheduled", today=TODAY)

        assert reminder.status == "failed"
        assert reminder.error == "Email transport unavailable or send failed"

    def test_the_scheduled_run_reports_suppressed_separately(self, db):
        _ensure_org_settings(
            db,
            features={"payment_reminders_enabled": True, "reminder_days_after_due": 3},
            reminder_template=False,
        )
        member = _create_member(db, "sup3")
        _create_receipt(db, member, "sup3", "emitted", due_date=TODAY - timedelta(days=10))

        summary = run_scheduled_reminders(db, today=TODAY)

        assert summary["overdue_marked"] == 1
        assert summary["suppressed"] == 1
        assert summary["failures"] == 0
        assert summary["reminders_sent"] == 0

    def test_the_scheduled_run_writes_no_rows_when_suppressed(self, db):
        """Otherwise one row per overdue receipt accumulates every night, for as
        long as the receipt stays overdue, saying nothing the counter does not."""
        _ensure_org_settings(
            db,
            features={"payment_reminders_enabled": True, "reminder_days_after_due": 3},
            reminder_template=False,
        )
        member = _create_member(db, "sup4")
        r = _create_receipt(db, member, "sup4", "emitted", due_date=TODAY - timedelta(days=10))

        run_scheduled_reminders(db, today=TODAY)
        run_scheduled_reminders(db, today=TODAY + timedelta(days=1))
        run_scheduled_reminders(db, today=TODAY + timedelta(days=2))

        rows = db.query(ReceiptReminder).filter(ReceiptReminder.receipt_id == r.id).count()
        assert rows == 0

    def test_the_manual_button_refuses_instead_of_queueing(self, client, db):
        _ensure_org_settings(db, reminder_template=False)
        user = _create_user(db, "admin", "sup5")
        member = _create_member(db, "sup5")
        r = _create_receipt(db, member, "sup5", "overdue", due_date=TODAY - timedelta(days=5))

        with patch("app.tasks.billing_tasks.send_queued_reminder.delay") as delay:
            resp = client.post(
                f"/api/v1/receipts/{r.id}/send-reminder", cookies=_auth_cookie(user)
            )

        assert resp.status_code == 409
        assert resp.json()["detail"]["code"] == "reminder_template_disabled"
        delay.assert_not_called()
        assert db.query(ReceiptReminder).filter(ReceiptReminder.receipt_id == r.id).count() == 0

    def test_a_skipped_row_does_not_consume_the_reminder_budget(self, db, monkeypatch):
        """A reminder held back was never delivered, so it must not count toward
        `reminder_max_count` once the organization switches the template on."""
        _patch_email_sent(monkeypatch, ok=True)
        _ensure_org_settings(db, reminder_template=False)
        member = _create_member(db, "sup6")
        r = _create_receipt(db, member, "sup6", "overdue", due_date=TODAY - timedelta(days=5))
        with patch("app.core.email._template_enabled", return_value=False):
            send_reminder(db, r, "manual", today=TODAY)

        due = reminders_due(db, TODAY, days_after_due=3, repeat_days=7, max_count=1)

        assert r in due
