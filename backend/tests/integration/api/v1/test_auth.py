"""Integration tests for auth endpoints."""

import time

from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.members.models import Member, MembershipType
from app.domains.persons.models import Person


def _create_test_user(db, email="test@example.com", password="password123", role="member"):
    """Helper to create a user with person and member for tests."""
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

    mt = db.query(MembershipType).first()
    if not mt:
        mt = MembershipType(name="Test", slug="test", is_active=True)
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

    return user


def _default_tier(db, name="General", slug="general"):
    mt = db.query(MembershipType).filter_by(is_default=True).first()
    if not mt:
        mt = MembershipType(
            name=name, slug=slug, base_price=0, is_active=True, is_default=True
        )
        db.add(mt)
        db.flush()
    return mt


class TestLogin:
    def test_login_success(self, client, db):
        _create_test_user(db, email="login@examplee6e3b1.com", password="password123")

        response = client.post(
            "/api/v1/auth/login",
            json={"email": "login@examplee6e3b1.com", "password": "password123"},
        )
        assert response.status_code == 200
        assert response.json()["message"] == "Login successful"
        assert "access_token" in response.cookies

    def test_session_cookie_is_secure_on_an_https_deployment(
        self, client, db, monkeypatch
    ):
        from app.core.config import settings as app_settings

        _create_test_user(db, email="secure-cookie@examplee6e3b1.com", password="password123")
        monkeypatch.setattr(app_settings, "FRONTEND_URL", "https://memship.example.com")

        response = client.post(
            "/api/v1/auth/login",
            json={"email": "secure-cookie@examplee6e3b1.com", "password": "password123"},
        )

        set_cookie = response.headers["set-cookie"]
        assert "Secure" in set_cookie
        assert "HttpOnly" in set_cookie

    def test_session_cookie_drops_secure_on_a_plain_http_deployment(self, client, db):
        """Otherwise a localhost / LAN install could never log in at all."""
        _create_test_user(db, email="plain-cookie@examplee6e3b1.com", password="password123")

        response = client.post(
            "/api/v1/auth/login",
            json={"email": "plain-cookie@examplee6e3b1.com", "password": "password123"},
        )

        assert "Secure" not in response.headers["set-cookie"]

    def test_login_wrong_password(self, client, db):
        _create_test_user(db, email="wrong@examplee6e3b1.com", password="password123")

        response = client.post(
            "/api/v1/auth/login",
            json={"email": "wrong@examplee6e3b1.com", "password": "wrongpassword"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid email or password"

    def test_login_nonexistent_email(self, client):
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@examplee6e3b1.com", "password": "password123"},
        )
        assert response.status_code == 401

    def test_login_locked_account_is_indistinguishable_from_an_unknown_one(
        self, client, db
    ):
        """A locked account fails sign-in exactly as an unknown address does.

        This endpoint used to answer 403 "Account is locked", which told anyone
        who could post to the login form that an address was registered. #518
        moved the lock into ``authenticate_user``'s own query, so the answer is
        now the same 401 and the same body as the test directly above this one.

        That is the point, not a side effect: the argon2 decoy in
        ``authenticate_user`` exists so an unknown address cannot be told from a
        wrong password on a stopwatch (#102), and the 403 handed that back for
        locked accounts. The administrator's reason is read in the Accounts tab,
        by someone who can already see the account exists.
        """
        user = _create_test_user(db, email="locked@examplee6e3b1.com", password="password123")
        user.is_locked = True
        db.flush()

        response = client.post(
            "/api/v1/auth/login",
            json={"email": "locked@examplee6e3b1.com", "password": "password123"},
        )
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid email or password"
        assert "lock" not in response.text.lower()


class TestRegister:
    def test_register_success(self, client, db):
        _default_tier(db)

        response = client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "New",
                "last_name": "User",
                "email": "new@examplee6e3b1.com",
                "password": "password123",
            },
        )
        assert response.status_code == 201
        data = response.json()
        assert data["email"] == "new@examplee6e3b1.com"
        assert data["member_status"] == "pending"
        assert data["requires_approval"] is True
        # Registration must NOT log the user in — approval is still pending.
        assert "access_token" not in response.cookies

        member = (
            db.query(Member)
            .join(Person, Member.party_id == Person.party_id)
            .filter(Person.email == "new@examplee6e3b1.com")
            .first()
        )
        # The member number is allocated on approval, not at sign-up.
        assert member.member_number is None

    def test_register_lands_on_the_default_tier_not_the_oldest_row(self, client, db):
        """The bug: sign-up took the lowest id, which on a seeded install is a
        paid plan, so the new member started accruing a monthly fee."""
        paid = MembershipType(
            name="Full Plan", slug="full-plan", base_price=50, is_active=True
        )
        db.add(paid)
        db.flush()
        free = _default_tier(db, name="Registered Tier", slug="registered-tier")

        response = client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Tier",
                "last_name": "Check",
                "email": "tier@examplee6e3b1.com",
                "password": "password123",
            },
        )
        assert response.status_code == 201

        member = (
            db.query(Member)
            .join(Person, Member.party_id == Person.party_id)
            .filter(Person.email == "tier@examplee6e3b1.com")
            .one()
        )
        assert member.membership_type_id == free.id
        assert member.membership_type_id != paid.id

    def test_a_taken_address_is_answered_exactly_like_a_free_one(
        self, client, db, monkeypatch
    ):
        """The whole of #102, in one assertion.

        `/register` used to answer 409 "Email already registered" here, and the
        register form rendered that string verbatim — so the public signup page
        reported whether any address was a member, one address at a time.

        Asserted with a transport configured, which is the condition the
        property has to hold under. Without one the endpoint takes its dev-mode
        branch and hands the caller a verification token, which only the free
        address has — a difference this test would otherwise report as the bug
        returning. That branch is gated by `_dev_tokens_allowed()` and the mode
        ships fixed passwords published in this repository, so there is no
        membership there to disclose.
        """
        import app.api.v1.endpoints.auth as auth_endpoint

        monkeypatch.setattr(auth_endpoint, "mailing_enabled", lambda _db: True)
        monkeypatch.setattr(
            auth_endpoint, "send_verification_email", lambda *a, **k: True
        )
        monkeypatch.setattr(
            auth_endpoint, "send_existing_account_email", lambda *a, **k: True
        )
        _default_tier(db)
        _create_test_user(db, email="dupe@examplee6e3b1.com")

        taken = client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Dup",
                "last_name": "User",
                "email": "dupe@examplee6e3b1.com",
                "password": "password123",
            },
        )
        free = client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Dup",
                "last_name": "User",
                "email": "notdupe@examplee6e3b1.com",
                "password": "password123",
            },
        )

        assert taken.status_code == free.status_code == 201
        # Compared whole rather than field by field: a field added later that
        # varies with the address puts the oracle back, and this is the
        # assertion that has to notice.
        assert taken.json() == {**free.json(), "email": "dupe@examplee6e3b1.com"}

    def test_a_taken_address_creates_nothing(self, client, db):
        _default_tier(db)
        _create_test_user(db, email="untouched@examplee6e3b1.com")
        before = db.query(User).count(), db.query(Member).count()

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Dup",
                "last_name": "User",
                "email": "untouched@examplee6e3b1.com",
                "password": "different-password",
            },
        )

        db.expire_all()
        assert (db.query(User).count(), db.query(Member).count()) == before

    def test_a_taken_address_does_not_change_the_password(self, client, db):
        """Otherwise the endpoint is an unauthenticated password reset."""
        _default_tier(db)
        _create_test_user(db, email="keep@examplee6e3b1.com", password="password123")
        before = db.query(User).filter(User.email == "keep@examplee6e3b1.com").one()
        original = before.password_hash

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Dup",
                "last_name": "User",
                "email": "keep@examplee6e3b1.com",
                "password": "attackers-password",
            },
        )

        db.expire_all()
        after = db.query(User).filter(User.email == "keep@examplee6e3b1.com").one()
        assert after.password_hash == original

    def test_a_taken_address_mails_its_owner(self, client, db, monkeypatch):
        """What the caller is not told, the owner is.

        Without this the fix strands the person who forgot they had an account:
        told to check an inbox nothing was ever sent to.
        """
        import app.api.v1.endpoints.auth as auth_endpoint

        _default_tier(db)
        _create_test_user(db, email="owner@examplee6e3b1.com")
        sent: list[tuple] = []
        monkeypatch.setattr(
            auth_endpoint, "mailing_enabled", lambda _db: True
        )
        monkeypatch.setattr(
            auth_endpoint,
            "send_existing_account_email",
            lambda *a, **k: sent.append(a) or True,
        )
        monkeypatch.setattr(
            auth_endpoint, "send_verification_email", lambda *a, **k: True
        )

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Dup",
                "last_name": "User",
                "email": "owner@examplee6e3b1.com",
                "password": "password123",
            },
        )

        assert len(sent) == 1
        to, first_name, login_url, reset_url = sent[0]
        assert to == "owner@examplee6e3b1.com"
        # No token in either link: an attempt to sign up as someone must not be
        # able to mint or burn that person's recovery tokens.
        assert "token=" not in reset_url and "token=" not in login_url
        # And the links have to be routes the frontend serves. This test held
        # both URLs all along and only looked for a token, so it passed while
        # they read `/eslogin` and `/esforgot-password` — the locale and the
        # path concatenated with no separator (#353).
        from app.core.config import settings as app_settings

        locale = app_settings.DEFAULT_LOCALE
        assert login_url.endswith(f"/{locale}/login")
        assert reset_url.endswith(f"/{locale}/forgot-password")

    def test_an_unknown_address_mails_nobody_about_an_existing_account(
        self, client, db, monkeypatch
    ):
        import app.api.v1.endpoints.auth as auth_endpoint

        _default_tier(db)
        sent: list[tuple] = []
        monkeypatch.setattr(auth_endpoint, "mailing_enabled", lambda _db: True)
        monkeypatch.setattr(
            auth_endpoint,
            "send_existing_account_email",
            lambda *a, **k: sent.append(a) or True,
        )
        monkeypatch.setattr(
            auth_endpoint, "send_verification_email", lambda *a, **k: True
        )

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Brand",
                "last_name": "New",
                "email": "nobody@examplee6e3b1.com",
                "password": "password123",
            },
        )

        assert sent == []

    def test_the_frontend_url_helper_keeps_the_locale_separate(self):
        """One helper, one contract: ``path`` brings its own leading slash.

        There were two definitions of ``_frontend_url`` in this module, 344
        lines apart, disagreeing about that. Python bound the later one, so the
        calls written against the earlier lost the separator (#353). Both
        assertions below have to hold of a single function — a reintroduced
        simple variant fails the second, and a reintroduced shadow of the
        richer one fails the first.
        """
        import app.api.v1.endpoints.auth as auth_endpoint
        from app.core.config import settings as app_settings

        locale = app_settings.DEFAULT_LOCALE
        assert auth_endpoint._frontend_url("/login").endswith(f"/{locale}/login")
        assert auth_endpoint._frontend_url(
            "/login", error="sso_failed"
        ).endswith(f"/{locale}/login?error=sso_failed")

    def test_register_short_password(self, client):
        response = client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Short",
                "last_name": "Pass",
                "email": "short@examplee6e3b1.com",
                "password": "1234567",
            },
        )
        assert response.status_code == 422


class TestAuthMailUsesTheOrganizationLocale:
    """The club's language has to reach its authentication mail.

    All three send functions take a locale and default it to Spanish, and all
    nine templates plus all three subject lines exist in `ca` and `en` — but no
    call site passed one, so a club configured in Catalan got Catalan payment
    reminders and Spanish verification, reset and existing-account mail, with
    links into `/es/` (#362).
    """

    def _org(self, db, locale):
        from app.domains.organizations.models import OrganizationSettings

        org = (
            db.query(OrganizationSettings)
            .filter(OrganizationSettings.id == 1)
            .first()
        )
        if not org:
            org = OrganizationSettings(id=1, name="Locale Club", default_vat_rate=21)
            db.add(org)
        org.locale = locale
        db.flush()
        return org

    def test_verification_mail_and_its_link_follow_the_org_locale(
        self, client, db, monkeypatch
    ):
        import app.api.v1.endpoints.auth as auth_endpoint

        self._org(db, "ca")
        _default_tier(db)
        sent: list[tuple] = []
        monkeypatch.setattr(auth_endpoint, "mailing_enabled", lambda _db: True)
        monkeypatch.setattr(
            auth_endpoint,
            "send_verification_email",
            lambda *a, **k: sent.append((a, k)) or True,
        )

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Loc",
                "last_name": "Ale",
                "email": "locale-verify@examplee6e3b1.com",
                "password": "password123",
            },
        )

        assert len(sent) == 1
        args, kwargs = sent[0]
        assert kwargs["locale"] == "ca"
        # The link must open in the language the mail is written in.
        assert "/ca/verify-email" in args[2]

    def test_existing_account_mail_and_its_links_follow_the_org_locale(
        self, client, db, monkeypatch
    ):
        import app.api.v1.endpoints.auth as auth_endpoint

        self._org(db, "en")
        _default_tier(db)
        _create_test_user(db, email="locale-owner@examplee6e3b1.com")
        sent: list[tuple] = []
        monkeypatch.setattr(auth_endpoint, "mailing_enabled", lambda _db: True)
        monkeypatch.setattr(
            auth_endpoint, "send_verification_email", lambda *a, **k: True
        )
        monkeypatch.setattr(
            auth_endpoint,
            "send_existing_account_email",
            lambda *a, **k: sent.append((a, k)) or True,
        )

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Loc",
                "last_name": "Ale",
                "email": "locale-owner@examplee6e3b1.com",
                "password": "password123",
            },
        )

        assert len(sent) == 1
        args, kwargs = sent[0]
        assert kwargs["locale"] == "en"
        assert args[2].endswith("/en/login")
        assert args[3].endswith("/en/forgot-password")

    def test_password_reset_mail_and_its_link_follow_the_org_locale(
        self, client, db, monkeypatch
    ):
        import app.api.v1.endpoints.auth as auth_endpoint
        from app.core.config import settings as app_settings

        self._org(db, "ca")
        _create_test_user(db, email="locale-reset@examplee6e3b1.com")
        monkeypatch.setattr(app_settings, "RESEND_API_KEY", "re_test_key")
        sent: list[tuple] = []
        monkeypatch.setattr(
            auth_endpoint,
            "send_password_reset_email",
            lambda *a, **k: sent.append((a, k)) or True,
        )

        client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "locale-reset@examplee6e3b1.com"},
        )

        assert len(sent) == 1
        args, kwargs = sent[0]
        assert kwargs["locale"] == "ca"
        assert "/ca/reset-password" in args[2]

    def test_an_unset_org_locale_still_falls_back_to_spanish(
        self, client, db, monkeypatch
    ):
        import app.api.v1.endpoints.auth as auth_endpoint

        self._org(db, None)
        _default_tier(db)
        sent: list[tuple] = []
        monkeypatch.setattr(auth_endpoint, "mailing_enabled", lambda _db: True)
        monkeypatch.setattr(
            auth_endpoint,
            "send_verification_email",
            lambda *a, **k: sent.append((a, k)) or True,
        )

        client.post(
            "/api/v1/auth/register",
            json={
                "first_name": "Loc",
                "last_name": "Ale",
                "email": "locale-none@examplee6e3b1.com",
                "password": "password123",
            },
        )

        assert sent[0][1]["locale"] == "es"
        assert "/es/verify-email" in sent[0][0][2]


class TestMe:
    def test_me_authenticated(self, client, db):
        _create_test_user(db, email="me@examplee6e3b1.com", password="password123")

        # Login first
        login_response = client.post(
            "/api/v1/auth/login",
            json={"email": "me@examplee6e3b1.com", "password": "password123"},
        )
        assert login_response.status_code == 200

        # Access /me with the cookie
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 200
        data = response.json()
        assert data["email"] == "me@examplee6e3b1.com"
        assert data["first_name"] == "Test"

    def test_me_unauthenticated(self, client):
        response = client.get("/api/v1/auth/me")
        assert response.status_code == 401

    def test_me_locked_mid_session_is_signed_out(self, client, db):
        """An account locked while its session is live is not found rather
        than told it is locked — the same answer `get_optional_user` gives, so
        the two cannot drift again (#254).

        Since #518 this is also what the login endpoint answers, so no route
        anywhere names the lock to the person it shut out."""
        user = _create_test_user(db, email="locked-me@examplee6e3b1.com", password="password123")
        client.post(
            "/api/v1/auth/login",
            json={"email": "locked-me@examplee6e3b1.com", "password": "password123"},
        )
        assert client.get("/api/v1/auth/me").status_code == 200

        user.is_locked = True
        db.flush()

        assert client.get("/api/v1/auth/me").status_code == 401

    def test_me_reports_the_session_window(self, client, db, monkeypatch):
        """The frontend schedules its renewal off these, rather than
        re-deriving ACCESS_TOKEN_EXPIRE_MINUTES on its own."""
        from app.core.config import settings as app_settings

        _create_test_user(db, email="window@examplee6e3b1.com", password="password123")
        monkeypatch.setattr(app_settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 40)
        monkeypatch.setattr(app_settings, "SESSION_REFRESH_PERCENT", 50)

        client.post(
            "/api/v1/auth/login",
            json={"email": "window@examplee6e3b1.com", "password": "password123"},
        )
        data = client.get("/api/v1/auth/me").json()

        assert data["session_expires_in"] == 40 * 60
        assert data["session_refresh_after"] == 20 * 60


class TestSessionRefresh:
    def test_refresh_reissues_the_cookie(self, client, db):
        _create_test_user(db, email="refresh@examplee6e3b1.com", password="password123")
        client.post(
            "/api/v1/auth/login",
            json={"email": "refresh@examplee6e3b1.com", "password": "password123"},
        )

        response = client.post("/api/v1/auth/refresh")

        assert response.status_code == 200, response.text
        assert "access_token" in response.headers["set-cookie"]

    def test_refresh_slides_the_cookie_deadline(self, client, db, monkeypatch):
        """The renewed cookie carries a full window, not the remainder of the
        old one — otherwise the session would still die on its original
        schedule."""
        from app.core.config import settings as app_settings

        _create_test_user(db, email="slide@examplee6e3b1.com", password="password123")
        monkeypatch.setattr(app_settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 45)
        client.post(
            "/api/v1/auth/login",
            json={"email": "slide@examplee6e3b1.com", "password": "password123"},
        )

        response = client.post("/api/v1/auth/refresh")

        assert "Max-Age=2700" in response.headers["set-cookie"]
        assert response.json() == {"expires_in": 2700, "refresh_after": 1350}

    def test_refresh_requires_a_live_session(self, client):
        """An idle client past the window gets the usual 401, so the timeout
        still means something."""
        response = client.post("/api/v1/auth/refresh")

        assert response.status_code == 401


class TestSessionWindowConfig:
    def test_cookie_max_age_follows_the_configured_lifetime(
        self, client, db, monkeypatch
    ):
        """These were set independently, so raising the token lifetime left the
        browser dropping the cookie on the old 30 minute schedule."""
        from app.core.config import settings as app_settings

        _create_test_user(db, email="maxage@examplee6e3b1.com", password="password123")
        monkeypatch.setattr(app_settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 120)

        response = client.post(
            "/api/v1/auth/login",
            json={"email": "maxage@examplee6e3b1.com", "password": "password123"},
        )

        assert "Max-Age=7200" in response.headers["set-cookie"]

    def test_refresh_percent_is_clamped(self, monkeypatch):
        """A misconfigured install must not hammer the endpoint, nor renew so
        late that one dropped request logs the user out."""
        from app.core.config import settings as app_settings

        monkeypatch.setattr(app_settings, "ACCESS_TOKEN_EXPIRE_MINUTES", 60)

        monkeypatch.setattr(app_settings, "SESSION_REFRESH_PERCENT", 0)
        assert app_settings.session_refresh_after == 6 * 60

        monkeypatch.setattr(app_settings, "SESSION_REFRESH_PERCENT", 500)
        assert app_settings.session_refresh_after == 54 * 60


class TestPasswordReset:
    def test_password_reset_flow(self, client, db):
        _create_test_user(db, email="reset@examplee6e3b1.com", password="oldpassword1")

        # Request reset
        response = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "reset@examplee6e3b1.com"},
        )
        assert response.status_code == 200
        data = response.json()
        assert data["reset_token"] is not None
        token = data["reset_token"]

        # Reset password
        response = client.post(
            "/api/v1/auth/password-reset",
            json={"token": token, "new_password": "newpassword1"},
        )
        assert response.status_code == 200

        # Login with new password
        response = client.post(
            "/api/v1/auth/login",
            json={"email": "reset@examplee6e3b1.com", "password": "newpassword1"},
        )
        assert response.status_code == 200

    def test_reset_ends_the_sessions_the_old_password_opened(self, client, db):
        """A JWT is valid until it expires and `/auth/refresh` slides it, so a
        session opened with the old password would otherwise outlive the reset
        for as long as it kept being used. Whoever had that password keeps
        nothing: their cookie is refused, and a fresh login with the new
        password works."""
        _create_test_user(db, email="revoke@examplee6e3b1.com", password="oldpassword1")
        client.post(
            "/api/v1/auth/login",
            json={"email": "revoke@examplee6e3b1.com", "password": "oldpassword1"},
        )
        old_cookie = dict(client.cookies)
        assert client.get("/api/v1/auth/me").status_code == 200

        # Issued in the same second as the reset must still count as "before".
        time.sleep(1.1)
        token = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "revoke@examplee6e3b1.com"},
        ).json()["reset_token"]
        assert client.post(
            "/api/v1/auth/password-reset",
            json={"token": token, "new_password": "newpassword1"},
        ).status_code == 200

        client.cookies.clear()
        client.cookies.update(old_cookie)
        assert client.get("/api/v1/auth/me").status_code == 401
        assert client.post("/api/v1/auth/refresh").status_code == 401

        client.cookies.clear()
        assert client.post(
            "/api/v1/auth/login",
            json={"email": "revoke@examplee6e3b1.com", "password": "newpassword1"},
        ).status_code == 200
        assert client.get("/api/v1/auth/me").status_code == 200

    def test_reset_token_is_stored_as_a_digest(self, client, db):
        """The row never holds the token the member was mailed, and the mailed
        token is what resets — not its digest."""
        from app.domains.auth.service import token_digest

        user = _create_test_user(db, email="digest@examplee6e3b1.com", password="oldpassword1")
        token = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "digest@examplee6e3b1.com"},
        ).json()["reset_token"]

        db.refresh(user)
        assert user.reset_token == token_digest(token)
        assert user.reset_token != token

        # Presenting the stored digest itself must not work.
        response = client.post(
            "/api/v1/auth/password-reset",
            json={"token": user.reset_token, "new_password": "newpassword1"},
        )
        assert response.status_code == 400

        response = client.post(
            "/api/v1/auth/password-reset",
            json={"token": token, "new_password": "newpassword1"},
        )
        assert response.status_code == 200

    def test_password_reset_invalid_token(self, client):
        response = client.post(
            "/api/v1/auth/password-reset",
            json={"token": "invalid-token", "new_password": "newpassword1"},
        )
        assert response.status_code == 400

    def test_password_reset_nonexistent_email(self, client):
        response = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "nobody@examplee6e3b1.com"},
        )
        assert response.status_code == 200
        # Should not reveal whether email exists
        assert response.json()["reset_token"] is None

    def test_resend_transport_emails_and_withholds_the_token(
        self, client, db, monkeypatch
    ):
        """Resend is a mail transport like any other.

        This used to key off SMTP_HOST alone, so a Resend-only install sent
        nothing and returned the reset token in the 200 — a takeover primitive
        for any anonymous caller.
        """
        from app.core.config import settings as app_settings
        import app.api.v1.endpoints.auth as auth_endpoints

        _create_test_user(db, email="resend-reset@examplee6e3b1.com")
        monkeypatch.setattr(app_settings, "RESEND_API_KEY", "re_test_key")

        sent: list[tuple] = []
        monkeypatch.setattr(
            auth_endpoints,
            "send_password_reset_email",
            lambda *args, **kwargs: sent.append((args, kwargs)) or True,
        )

        response = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "resend-reset@examplee6e3b1.com"},
        )

        assert response.status_code == 200
        assert response.json()["reset_token"] is None
        assert len(sent) == 1
        assert sent[0][0][0] == "resend-reset@examplee6e3b1.com"

    def test_token_is_withheld_outside_development(self, client, db, monkeypatch):
        from app.core.config import settings as app_settings

        _create_test_user(db, email="prod-reset@examplee6e3b1.com")
        monkeypatch.setattr(app_settings, "APP_ENV", "production")

        response = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "prod-reset@examplee6e3b1.com"},
        )

        assert response.status_code == 200
        assert response.json()["reset_token"] is None

    def test_super_admin_cannot_request_a_reset(self, client, db):
        """Email must not stand in for the account that owns the instance.

        The response has to be the same one an unknown address gets, or the
        endpoint turns into a way to ask which accounts are super admins.
        """
        _create_test_user(db, email="owner@examplee6e3b1.com", role="super_admin")

        response = client.post(
            "/api/v1/auth/password-reset-request",
            json={"email": "owner@examplee6e3b1.com"},
        )

        assert response.status_code == 200
        assert response.json()["reset_token"] is None

    def test_super_admin_token_issued_before_the_rule_is_refused(self, client, db):
        """A token already in flight when this shipped must stop working too."""
        from datetime import datetime, timedelta, timezone

        from app.domains.auth.service import token_digest

        user = _create_test_user(db, email="owner2@examplee6e3b1.com", role="super_admin")
        user.reset_token = token_digest("still-inside-its-hour")
        user.reset_token_expires_at = datetime.now(timezone.utc) + timedelta(hours=1)
        db.flush()

        response = client.post(
            "/api/v1/auth/password-reset",
            json={"token": "still-inside-its-hour", "new_password": "newpassword1"},
        )

        assert response.status_code == 400


class TestLogout:
    def test_logout(self, client):
        response = client.post("/api/v1/auth/logout")
        assert response.status_code == 200
        assert response.json()["message"] == "Logged out"


class TestUnverifiedEmailCannotSignIn:
    """Proving the password is not proving the address.

    /register deliberately issues no session — "the account is not usable until
    the email is confirmed" — but login handed out the session that endpoint had
    declined to, so anyone could register with a mailbox they do not own and hold
    a working session on it.
    """

    def _unverified(self, db, email="unverified@examplee6e3b1.com", password="Sup3rSecret!"):
        person = Person(first_name="Un", last_name="Verified", email=email)
        db.add(person)
        db.flush()
        user = User(
            party_id=person.party_id,
            email=email,
            password_hash=hash_password(password),
            role="member",
            email_verified=False,
        )
        db.add(user)
        db.flush()
        return user, password

    def test_correct_password_is_still_refused(self, client, db):
        user, password = self._unverified(db)

        r = client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": password}
        )

        assert r.status_code == 403, r.text
        assert "auth" not in r.cookies, "a session was issued to an unverified address"

    def test_the_message_says_what_to_do(self, client, db):
        """The login form renders this string verbatim."""
        user, password = self._unverified(db)

        r = client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": password}
        )

        detail = r.json()["detail"].lower()
        assert "confirm your email" in detail
        assert "link" in detail

    def test_a_wrong_password_still_reads_as_wrong_credentials(self, client, db):
        """403 must not become a way to enumerate which addresses exist."""
        user, _ = self._unverified(db)

        r = client.post(
            "/api/v1/auth/login",
            json={"email": user.email, "password": "not-the-password"},
        )

        assert r.status_code == 401, r.text

    def test_verifying_lets_them_in(self, client, db):
        user, password = self._unverified(db)
        user.email_verified = True
        db.flush()

        r = client.post(
            "/api/v1/auth/login", json={"email": user.email, "password": password}
        )

        assert r.status_code == 200, r.text
