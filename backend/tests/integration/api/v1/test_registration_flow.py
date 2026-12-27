"""Integration tests for the v1.3.0 registration / approval flow."""

from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from resend.exceptions import ValidationError

from app.core.security.password import hash_password
from app.domains.auth.models import User, UserIdentity
from app.domains.auth.service import token_digest
from app.domains.members.models import Member, MembershipType
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Person

REGISTER_PAYLOAD = {
    "first_name": "Nova",
    "last_name": "Aplicant",
    "email": "nova@examplee6e3b1.com",
    "password": "password123",
}


def _ensure_membership_type(db):
    mt = db.query(MembershipType).first()
    if not mt:
        mt = MembershipType(name="General", slug="general", is_active=True)
        db.add(mt)
        db.flush()
    return mt


def _default_membership_type(db):
    """The free tier a sign-up lands on, created if this database has none."""
    mt = (
        db.query(MembershipType).filter(MembershipType.is_default == True).first()
    )
    if not mt:
        mt = MembershipType(
            name="Registered",
            slug="registered",
            base_price=0,
            is_active=True,
            is_default=True,
        )
        db.add(mt)
        db.flush()
    return mt


def _paid_membership_type(db, name="Full Member", slug="full-member", is_active=True):
    mt = db.query(MembershipType).filter(MembershipType.slug == slug).first()
    if not mt:
        mt = MembershipType(
            name=name, slug=slug, base_price=50, is_active=is_active
        )
        db.add(mt)
        db.flush()
    return mt


def _set_features(db, **flags):
    """Set org feature flags, creating the single-tenant settings row if needed."""
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if not org:
        org = OrganizationSettings(id=1, name="Test Club")
        db.add(org)
        db.flush()
    org.features = {**(org.features or {}), **flags}
    db.flush()
    return org


def _create_user(db, email, role="member", status="active", password="password123"):
    person = Person(first_name="Test", last_name="User", email=email)
    db.add(person)
    db.flush()

    user = User(
        party_id=person.party_id,
        email=email,
        password_hash=hash_password(password),
        role=role,
        email_verified=True,
    )
    db.add(user)
    db.flush()

    mt = _ensure_membership_type(db)
    member = Member(
        party_id=person.party_id,
        membership_type_id=mt.id,
        member_number=None if status == "pending" else f"M-{user.id:04d}",
        status=status,
    )
    db.add(member)
    db.flush()
    return user, member


def _login(client, email, password="password123"):
    response = client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return response


def _register(client, db, **overrides):
    _ensure_membership_type(db)
    payload = {**REGISTER_PAYLOAD, **overrides}
    return client.post("/api/v1/auth/register", json=payload)


class TestRegistrationCreatesPendingMember:
    def test_register_lands_in_pending_without_number_or_session(self, client, db):
        response = _register(client, db)

        assert response.status_code == 201
        data = response.json()
        assert data["member_status"] == "pending"
        assert data["requires_approval"] is True
        assert "access_token" not in response.cookies

        member = (
            db.query(Member)
            .join(Person, Member.party_id == Person.party_id)
            .filter(Person.email == REGISTER_PAYLOAD["email"])
            .first()
        )
        assert member.status == "pending"
        assert member.member_number is None

    def test_register_grants_the_member_role(self, client, db):
        """`member` is opt-in since #168, so self-registration has to ask for
        it. Without this the account authenticates and 403s on its own portal."""
        _register(client, db)

        user = (
            db.query(User)
            .filter(User.email == REGISTER_PAYLOAD["email"])
            .one()
        )

        assert {r.slug for r in user.roles} == {"member"}

    def test_register_issues_verification_token_and_leaves_email_unverified(
        self, client, db
    ):
        response = _register(client, db)

        # No email transport in tests, so the token comes back in the body.
        assert response.json()["verification_token"]

        user = db.query(User).filter(User.email == REGISTER_PAYLOAD["email"]).first()
        assert user.email_verified is False
        assert user.verification_token is not None
        # Stored as a digest, never the token the member was mailed.
        assert user.verification_token != response.json()["verification_token"]
        assert user.verification_token == token_digest(response.json()["verification_token"])

    def test_register_blocked_when_public_registration_disabled(self, client, db):
        _set_features(db, public_registration=False)

        response = _register(client, db)

        assert response.status_code == 403
        assert "disabled" in response.json()["detail"].lower()

    def test_register_activates_immediately_when_approval_not_required(self, client, db):
        _set_features(db, registration_requires_approval=False)

        response = _register(client, db)

        assert response.status_code == 201
        assert response.json()["member_status"] == "active"
        assert response.json()["requires_approval"] is False

        member = (
            db.query(Member)
            .join(Person, Member.party_id == Person.party_id)
            .filter(Person.email == REGISTER_PAYLOAD["email"])
            .first()
        )
        assert member.status == "active"
        assert member.member_number is not None


class TestEmailVerification:
    def test_verify_email_with_valid_token(self, client, db):
        token = _register(client, db).json()["verification_token"]

        response = client.post("/api/v1/auth/verify-email", json={"token": token})

        assert response.status_code == 200
        user = db.query(User).filter(User.email == REGISTER_PAYLOAD["email"]).first()
        assert user.email_verified is True
        assert user.email_verified_at is not None
        assert user.verification_token is None

    def test_verify_email_rejects_unknown_token(self, client, db):
        response = client.post("/api/v1/auth/verify-email", json={"token": "nope"})
        assert response.status_code == 400

    def test_verify_email_rejects_expired_token(self, client, db):
        token = _register(client, db).json()["verification_token"]
        user = db.query(User).filter(User.email == REGISTER_PAYLOAD["email"]).first()
        user.verification_token_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
        db.flush()

        response = client.post("/api/v1/auth/verify-email", json={"token": token})

        assert response.status_code == 400
        db.refresh(user)
        assert user.email_verified is False

    def test_verify_email_token_is_single_use(self, client, db):
        token = _register(client, db).json()["verification_token"]
        client.post("/api/v1/auth/verify-email", json={"token": token})

        response = client.post("/api/v1/auth/verify-email", json={"token": token})

        assert response.status_code == 400

    def test_resend_verification_issues_a_new_token(self, client, db):
        first_token = _register(client, db).json()["verification_token"]

        response = client.post(
            "/api/v1/auth/resend-verification",
            json={"email": REGISTER_PAYLOAD["email"]},
        )

        assert response.status_code == 200
        new_token = response.json()["verification_token"]
        assert new_token and new_token != first_token

    def test_resend_verification_is_silent_for_unknown_email(self, client, db):
        response = client.post(
            "/api/v1/auth/resend-verification", json={"email": "ghost@examplee6e3b1.com"}
        )

        assert response.status_code == 200
        assert response.json()["verification_token"] is None

    def test_resend_verification_is_silent_for_already_verified_user(self, client, db):
        _create_user(db, email="verified@examplee6e3b1.com")

        response = client.post(
            "/api/v1/auth/resend-verification", json={"email": "verified@examplee6e3b1.com"}
        )

        assert response.status_code == 200
        assert response.json()["verification_token"] is None


class TestAdminApproval:
    def test_approve_allocates_number_and_activates(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 200
        body = response.json()["member"]
        assert body["status"] == "active"
        assert body["member_number"]

        db.refresh(pending)
        assert pending.status == "active"
        assert pending.member_number is not None

    def test_approve_without_a_body_keeps_the_signup_tier(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        landing_tier_id = pending.membership_type_id
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 200
        assert response.json()["member"]["membership_type_id"] == landing_tier_id
        db.refresh(pending)
        assert pending.membership_type_id == landing_tier_id

    def test_approve_puts_the_member_on_the_chosen_paid_tier(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        paid = _paid_membership_type(db)
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(
            f"/api/v1/members/{pending.id}/approve",
            json={"membership_type_id": paid.id},
        )

        assert response.status_code == 200
        assert response.json()["member"]["membership_type_id"] == paid.id
        db.refresh(pending)
        assert pending.status == "active"
        assert pending.membership_type_id == paid.id

    def test_approve_fills_in_the_default_tier_when_the_member_has_none(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        default_type = _default_membership_type(db)
        pending.membership_type_id = None
        db.flush()
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 200
        assert response.json()["member"]["membership_type_id"] == default_type.id

    def test_approve_rejects_an_inactive_tier(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        retired = _paid_membership_type(
            db, name="Retired Plan", slug="retired-plan", is_active=False
        )
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(
            f"/api/v1/members/{pending.id}/approve",
            json={"membership_type_id": retired.id},
        )

        assert response.status_code == 400
        assert "not active" in response.json()["detail"]
        db.refresh(pending)
        assert pending.status == "pending"
        assert pending.membership_type_id != retired.id

    def test_approve_rejects_an_unknown_tier(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(
            f"/api/v1/members/{pending.id}/approve",
            json={"membership_type_id": 999999},
        )

        assert response.status_code == 400
        db.refresh(pending)
        assert pending.status == "pending"

    def test_approve_reports_a_failed_send_without_undoing_the_approval(self, client, db):
        # The incident in #332: the provider refused the key, the endpoint
        # answered a plain 200 and the admin was told the member was notified.
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")
        refused = ValidationError(
            message="API key is invalid", error_type="validation_error", code=400
        )

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", side_effect=refused),
        ):
            response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 200
        assert response.json()["notification"] == {
            "status": "failed",
            "reason": "invalid_credentials",
            "retrying": False,
        }
        assert response.json()["member"]["status"] == "active"
        db.refresh(pending)
        assert pending.status == "active"

    def test_approve_reports_a_sent_notification(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", return_value=True),
        ):
            response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.json()["notification"] == {
            "status": "sent", "reason": None, "retrying": False,
        }

    def test_approve_reports_a_switched_off_template(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=False),
            patch("app.core.email.send_email") as send,
        ):
            response = client.post(f"/api/v1/members/{pending.id}/approve")

        send.assert_not_called()
        assert response.json()["notification"] == {
            "status": "suppressed", "reason": None, "retrying": False,
        }

    def test_approve_reports_no_active_provider(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with patch("app.core.email._template_enabled", return_value=True):
            response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.json()["notification"] == {
            "status": "failed",
            "reason": "no_provider",
            "retrying": False,
        }

    def test_approve_queues_a_retry_after_a_transient_failure(self, client, db):
        # #449: a provider outage used to lose the approval mail for good.
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", side_effect=ConnectionRefusedError("down")),
            patch(
                "app.tasks.email_tasks.retry_registration_approved_email_task.apply_async"
            ) as queued,
        ):
            response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.json()["notification"] == {
            "status": "failed",
            "reason": "transport_unavailable",
            "retrying": True,
        }
        queued.assert_called_once()
        assert queued.call_args.kwargs["kwargs"]["to"] == "pending@examplee6e3b1.com"
        assert queued.call_args.kwargs["countdown"] == 60

    def test_approve_does_not_retry_a_refused_credential(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")
        refused = ValidationError(
            message="API key is invalid", error_type="validation_error", code=400
        )

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", side_effect=refused),
            patch(
                "app.tasks.email_tasks.retry_registration_approved_email_task.apply_async"
            ) as queued,
        ):
            client.post(f"/api/v1/members/{pending.id}/approve")

        queued.assert_not_called()

    def test_approve_says_no_retry_when_the_broker_is_down(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", side_effect=ConnectionRefusedError("down")),
            patch(
                "app.tasks.email_tasks.retry_registration_approved_email_task.apply_async",
                side_effect=ConnectionError("broker down"),
            ),
        ):
            response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 200
        assert response.json()["notification"]["retrying"] is False

    def test_reject_queues_a_retry_after_a_transient_failure(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", side_effect=ConnectionRefusedError("down")),
            patch(
                "app.tasks.email_tasks.retry_registration_rejected_email_task.apply_async"
            ) as queued,
        ):
            response = client.post(
                f"/api/v1/members/{pending.id}/reject", json={"reason": "Not eligible"}
            )

        assert response.status_code == 200
        queued.assert_called_once()
        assert queued.call_args.kwargs["kwargs"] == {
            "to": "pending@examplee6e3b1.com",
            "first_name": "Test",
            "reason": "Not eligible",
            "about_member_id": pending.id,
        }

    def test_approve_mail_names_google_for_an_account_without_a_password(self, client, db):
        # #337: the mail used to say only "sign in", sending a Google-only
        # member to a password form that answers "Invalid email or password".
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        applicant, pending = _create_user(
            db, email="pending@examplee6e3b1.com", status="pending"
        )
        applicant.password_hash = None
        db.add(UserIdentity(user_id=applicant.id, provider="google", provider_subject="g-337"))
        db.flush()
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", return_value=True) as send,
        ):
            client.post(f"/api/v1/members/{pending.id}/approve")

        html = send.call_args[0][2]
        assert "Continuar con Google" in html
        assert "no tiene contraseña" in html

    def test_approve_mail_names_no_provider_for_a_password_account(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        with (
            patch("app.core.email._template_enabled", return_value=True),
            patch("app.core.email.send_email", return_value=True) as send,
        ):
            client.post(f"/api/v1/members/{pending.id}/approve")

        assert "Continuar con" not in send.call_args[0][2]

    def test_approve_reports_an_applicant_with_no_email(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        pending.person.email = None
        db.flush()
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 200
        assert response.json()["notification"] == {
            "status": "no_email", "reason": None, "retrying": False,
        }

    def test_approve_rejects_non_pending_member(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, active = _create_user(db, email="active@examplee6e3b1.com", status="active")
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(f"/api/v1/members/{active.id}/approve")

        assert response.status_code == 400

    def test_reject_leaves_a_super_admins_login_alone(self, client, db):
        """An authorization check, not tidiness.

        ``PUT /users/{id}/lock`` refuses a super admin to every caller, so the
        lock on the account that owns the instance can only be set from the
        host. This path is guarded by ``members.approve``, a lesser permission,
        and it also writes the lock. Without the clause in
        ``reject_registration`` a holder of ``members.approve`` could lock a
        super admin out by rejecting their registration.

        The state is contrived, a pending applicant who was granted
        super_admin, but contrived is not unreachable. The rejection still goes
        through; only the login survives.
        """
        _create_user(db, email="approver@examplee6e3b1.com", role="admin")
        super_user, pending = _create_user(
            db, email="pending-super@examplee6e3b1.com", role="super_admin",
            status="pending",
        )
        _login(client, "approver@examplee6e3b1.com")

        response = client.post(
            f"/api/v1/members/{pending.id}/reject", json={"reason": "Not eligible"}
        )

        assert response.status_code == 200
        db.refresh(pending)
        db.refresh(super_user)
        assert pending.status == "cancelled"
        assert super_user.is_locked is False
        assert super_user.locked_reason is None

    def test_reject_cancels_member_and_disables_login(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        rejected_user, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        response = client.post(
            f"/api/v1/members/{pending.id}/reject", json={"reason": "Not eligible"}
        )

        assert response.status_code == 200
        db.refresh(pending)
        db.refresh(rejected_user)
        assert pending.status == "cancelled"
        assert pending.status_reason == "Not eligible"
        assert pending.member_number is None
        # The rejection locks the login, with a reason saying what it was: the
        # lock is the only account switch since #518, and the staff member's own
        # wording stays on the member row above.
        assert rejected_user.is_locked is True
        assert rejected_user.locked_reason == "Self-registration rejected"
        assert rejected_user.locked_at is not None

    def test_approve_requires_admin(self, client, db):
        _create_user(db, email="member@examplee6e3b1.com")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "member@examplee6e3b1.com")

        response = client.post(f"/api/v1/members/{pending.id}/approve")

        assert response.status_code == 403

    def test_pending_members_are_listable_by_status(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        response = client.get("/api/v1/members/?status=pending")

        assert response.status_code == 200
        emails = [m["person"]["email"] for m in response.json()["items"]]
        assert "pending@examplee6e3b1.com" in emails


class TestPendingMemberGate:
    def test_pending_member_can_log_in_and_read_own_status(self, client, db):
        _create_user(db, email="pending@examplee6e3b1.com", status="pending")

        _login(client, "pending@examplee6e3b1.com")
        response = client.get("/api/v1/auth/me")

        assert response.status_code == 200
        assert response.json()["member_status"] == "pending"

    def test_pending_member_is_blocked_from_feature_routers(self, client, db):
        _create_user(db, email="pending@examplee6e3b1.com", status="pending")
        _login(client, "pending@examplee6e3b1.com")

        response = client.get("/api/v1/activities/")

        assert response.status_code == 403
        assert response.json()["detail"]["code"] == "pending_approval"

    def test_active_member_passes_the_gate(self, client, db):
        _create_user(db, email="active@examplee6e3b1.com", status="active")
        _login(client, "active@examplee6e3b1.com")

        response = client.get("/api/v1/activities/")

        assert response.status_code == 200

    def test_admin_passes_the_gate_regardless_of_member_status(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin", status="pending")
        _login(client, "admin@examplee6e3b1.com")

        response = client.get("/api/v1/activities/")

        assert response.status_code == 200

    def test_gate_opens_after_approval(self, client, db):
        _create_user(db, email="admin@examplee6e3b1.com", role="admin")
        _, pending = _create_user(db, email="pending@examplee6e3b1.com", status="pending")

        _login(client, "admin@examplee6e3b1.com")
        client.post(f"/api/v1/members/{pending.id}/approve")

        _login(client, "pending@examplee6e3b1.com")
        response = client.get("/api/v1/activities/")

        assert response.status_code == 200