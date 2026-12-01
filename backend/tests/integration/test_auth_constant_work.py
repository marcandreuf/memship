"""The constant-work half of #102, where it needs a database.

`authenticate_user` answers "no such account", "SSO-only account", "locked
account" and "wrong password" identically to its caller, which only stays true
while all of them cost the same. Timing is not asserted — a wall-clock threshold
fails on a loaded CI box and teaches everyone to rerun it — but the property it
follows from is.

The locked case joined them in #518. The login endpoint used to answer 403
"Account is locked" after the password had been proven, which told anyone who
could post to the form that an address was registered: the decoy below buys
indistinguishability for every other failure, and that 403 sold it back for
locked accounts. Filtering the lock in the same query as the address puts it on
the first branch, where the decoy already is.
"""

import pytest

from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.auth.service import authenticate_user
from app.domains.persons.models import Person


def _person(db, email, first="Test", last="User"):
    person = Person(first_name=first, last_name=last, email=email)
    db.add(person)
    db.flush()
    return person


class TestAuthenticateUserSpendsEvenly:
    @pytest.fixture
    def spent(self, monkeypatch):
        calls: list[str] = []
        monkeypatch.setattr(
            "app.domains.auth.service.spend_verify_work", lambda p: calls.append(p)
        )
        return calls

    def test_unknown_address_spends_the_work(self, db, spent):
        assert authenticate_user(db, "nobody@examplee6e3b1.com", "password123") is None
        assert spent == ["password123"]

    def test_sso_only_account_spends_the_work(self, db, spent):
        person = _person(db, "sso@examplee6e3b1.com", first="Sso", last="Only")
        db.add(
            User(
                party_id=person.party_id,
                email="sso@examplee6e3b1.com",
                password_hash=None,
                email_verified=True,
            )
        )
        db.flush()

        assert authenticate_user(db, "sso@examplee6e3b1.com", "password123") is None
        assert spent == ["password123"]

    def test_locked_account_spends_the_work(self, db, spent):
        """A locked account takes the same branch an unknown address does.

        The lock is filtered in the query, not checked after the password is
        verified, so this spends the decoy and returns None exactly as
        ``test_unknown_address_spends_the_work`` does. Check it after the
        password instead and a locked address becomes measurably different from
        an unregistered one, which is the hole #518 closed.
        """
        person = _person(db, "locked@examplee6e3b1.com", first="Locked")
        db.add(
            User(
                party_id=person.party_id,
                email="locked@examplee6e3b1.com",
                password_hash=hash_password("password123"),
                email_verified=True,
                is_locked=True,
                locked_reason="locked for this test",
            )
        )
        db.flush()

        # The correct password, which makes the point: it is not consulted.
        assert authenticate_user(db, "locked@examplee6e3b1.com", "password123") is None
        assert spent == ["password123"]

    def test_a_wrong_password_does_not_spend_it_twice(self, db, spent):
        """That path already ran argon2 for real. A decoy on top would make it
        the slowest of the three and reinstate the difference the other way."""
        person = _person(db, "real@examplee6e3b1.com", first="Real")
        db.add(
            User(
                party_id=person.party_id,
                email="real@examplee6e3b1.com",
                password_hash=hash_password("password123"),
                email_verified=True,
            )
        )
        db.flush()

        assert authenticate_user(db, "real@examplee6e3b1.com", "wrong-password") is None
        assert spent == []

    def test_the_right_password_still_authenticates(self, db, spent):
        person = _person(db, "good@examplee6e3b1.com", first="Good")
        db.add(
            User(
                party_id=person.party_id,
                email="good@examplee6e3b1.com",
                password_hash=hash_password("password123"),
                email_verified=True,
            )
        )
        db.flush()

        user = authenticate_user(db, "good@examplee6e3b1.com", "password123")
        assert user is not None
        assert spent == []
