"""The host's authority over the account lock.

``PUT /users/{id}/lock`` refuses one target whatever the caller holds: a super
admin's lock is not settable through the API, by an ordinary admin or by another
super admin. This command is the only way it is set, and reaching it means a
shell on the machine running the instance.

That is the design rather than a gap. Shell access to the host is the one
credential the product can neither grant nor revoke, so it is where authority
over the account that owns the instance belongs. The same reasoning already
governs super admin password recovery: ``request_password_reset`` refuses a
super admin because the account holds ``RESERVED_KEYS``.

So the test that matters most here is the one asserting this command *can* do
what the API refuses.
"""

import pytest

from app.cli import lock_account as cli
from app.core.security.password import hash_password
from app.domains.auth.accounts import ReasonRequired, apply_lock
from app.domains.auth.models import Role, User, UserRoleAssignment
from app.domains.persons.models import Person


def _user(db, email, role="member"):
    person = Person(first_name="L", last_name="A", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id,
        email=email,
        password_hash=hash_password("password123"),
        role=role,
        email_verified=True,
    )
    db.add(user)
    db.flush()
    return user


def _make_super_admin(db, user):
    role = db.query(Role).filter(Role.slug == "super_admin").first()
    if role is None:
        role = Role(slug="super_admin", name="Super Admin", is_system=True)
        db.add(role)
        db.flush()
    db.add(UserRoleAssignment(user_id=user.id, role_id=role.id))
    db.flush()
    return user


class TestTheHostCanDoWhatTheApiRefuses:
    def test_a_super_admin_can_be_locked_from_here(self, db):
        """The whole reason this command exists."""
        user = _make_super_admin(db, _user(db, "super-cli@examplee6e3b1.com"))

        apply_lock(db, user, locked=True, reason="Instance handover", actor=None)
        db.flush()

        assert user.is_locked is True
        assert user.locked_reason == "Instance handover"
        assert user.locked_at is not None

    def test_the_host_acts_as_nobody(self, db):
        """``audit_logs.user_id`` is NULL, and that is accurate: the operator on
        the host is not acting as any account of this instance."""
        from app.domains.audit.models import AuditLog

        user = _user(db, "hostaudit@examplee6e3b1.com")

        apply_lock(db, user, locked=True, reason="from the host", actor=None)
        db.flush()

        entry = (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "users", AuditLog.record_id == user.id)
            .one()
        )
        assert entry.user_id is None
        assert entry.changed_fields == ["+locked"]


class TestTheReasonIsMandatoryHereToo:
    def test_locking_without_one_is_refused(self, db):
        """The API enforces it in the schema; this is the same rule one layer
        down, so the CLI cannot write a lock the API could not."""
        user = _user(db, "noreason@examplee6e3b1.com")

        with pytest.raises(ReasonRequired):
            apply_lock(db, user, locked=True, reason=None, actor=None)

    def test_a_blank_reason_is_not_a_reason(self, db):
        user = _user(db, "blankreason@examplee6e3b1.com")

        with pytest.raises(ReasonRequired):
            apply_lock(db, user, locked=True, reason="   ", actor=None)

    def test_unlocking_needs_none(self, db):
        user = _user(db, "unlockcli@examplee6e3b1.com")
        apply_lock(db, user, locked=True, reason="first", actor=None)
        db.flush()

        apply_lock(db, user, locked=False, reason=None, actor=None)
        db.flush()

        assert user.is_locked is False
        assert user.locked_at is None
        assert user.locked_reason is None


class TestListing:
    def test_lists_only_the_locked(self, db):
        _user(db, "unlocked-list@examplee6e3b1.com")
        locked = _user(db, "locked-list@examplee6e3b1.com")
        apply_lock(db, locked, locked=True, reason="listed", actor=None)
        db.flush()

        emails = [u.email for u in cli._locked(db)]

        assert "locked-list@examplee6e3b1.com" in emails
        assert "unlocked-list@examplee6e3b1.com" not in emails


class TestTheLastSuperAdminWarning:
    def test_it_knows_when_none_would_be_left(self, db):
        """Locking the last unlocked super admin leaves nobody able to
        administer the instance through a browser. The command still allows it,
        behind ``--yes``: the operator on the host is the authority. It must be
        able to say so."""
        only = _make_super_admin(db, _user(db, "only-super@examplee6e3b1.com"))

        remaining = [u for u in cli._unlocked_super_admins(db) if u.id != only.id]

        assert remaining == []

    def test_a_locked_super_admin_does_not_count_as_remaining(self, db):
        first = _make_super_admin(db, _user(db, "first-super@examplee6e3b1.com"))
        second = _make_super_admin(db, _user(db, "second-super@examplee6e3b1.com"))
        apply_lock(db, second, locked=True, reason="already locked", actor=None)
        db.flush()

        unlocked = {u.id for u in cli._unlocked_super_admins(db)}

        assert first.id in unlocked
        assert second.id not in unlocked


class TestEndToEnd:
    def test_an_unlocked_account_can_sign_in_again(self, client, db):
        email = "cli-roundtrip@examplee6e3b1.com"
        user = _user(db, email)
        apply_lock(db, user, locked=True, reason="Pending review", actor=None)
        db.flush()

        refused = client.post(
            "/api/v1/auth/login", json={"email": email, "password": "password123"}
        )
        assert refused.status_code == 401
        assert "Pending review" not in refused.text

        apply_lock(db, user, locked=False, reason=None, actor=None)
        db.flush()

        assert client.post(
            "/api/v1/auth/login", json={"email": email, "password": "password123"}
        ).status_code == 200
