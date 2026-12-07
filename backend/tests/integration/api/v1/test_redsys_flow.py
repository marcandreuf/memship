"""Integration tests for Redsys redirect flow — initiate endpoint + webhook dispatch."""

from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from redsys.client import RedirectClient

from app.core.clock import org_today
from app.core.encryption import encrypt_config
from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.auth.models import User
from app.domains.billing.models import (
    PaymentProvider,
    Receipt,
    WebhookEvent,
)
from app.domains.billing.providers.redsys_provider import (
    build_order_id,
    receipt_id_from_order,
)
from app.domains.members.models import Member, MembershipType
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Person


REDSYS_SECRET = "sq7HjrUOBfKmC576ILgskD5srU870gJ7"


# The autouse fixture that used to sit here reset python-redsys's class-level
# `_parameters` between tests. It kept this file isolated and hid the defect it
# was working around: production resets nothing between requests, so a Bizum
# payment's `Ds_Merchant_PayMethods` stayed set for every later card payment in
# that worker. The floor is now `python-redsys>=1.2.2`, which keeps the dict per
# instance, and `test_the_library_keeps_parameters_per_request_not_per_class`
# in `tests/unit/test_redsys_provider.py` fails if that is ever lowered.


# --- helpers ---


def _create_org(db):
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if org:
        return org
    org = OrganizationSettings(
        id=1,
        name="Test Club",
        currency="EUR",
        invoice_prefix="FAC",
        invoice_annual_reset=True,
        default_vat_rate=Decimal("21.00"),
    )
    db.add(org)
    db.flush()
    return org


def _create_person(db, suffix):
    person = Person(
        first_name="Redsys",
        last_name=f"Test-{suffix}",
        email=f"{suffix}@redsys-test.example",
    )
    db.add(person)
    db.flush()
    return person


def _create_user(db, person=None, role="super_admin", suffix="rs"):
    if not person:
        person = _create_person(db, suffix=suffix)
    user = User(
        party_id=person.party_id,
        email=person.email,
        password_hash=hash_password("password123"),
        role=role,
    )
    db.add(user)
    db.flush()
    return user


def _create_member(db, person):
    mt = db.query(MembershipType).first()
    if not mt:
        mt = MembershipType(
            name="Standard",
            slug="standard",
            base_price=Decimal("100.00"),
            is_active=True,
        )
        db.add(mt)
        db.flush()
    member = Member(
        party_id=person.party_id,
        membership_type_id=mt.id,
        member_number=f"M-{person.party_id:04d}",
        status="active",
        joined_at=date(2026, 1, 1),
        is_active=True,
    )
    db.add(member)
    db.flush()
    return member


def _create_receipt(db, member, status="emitted", ds_order=None):
    _create_org(db)
    receipt = Receipt(
        receipt_number=f"FAC-2026-R{member.id:04d}",
        party_id=member.party_id,
        origin="membership",
        description="Test fee",
        base_amount=Decimal("100.00"),
        vat_rate=Decimal("21.00"),
        vat_amount=Decimal("21.00"),
        total_amount=Decimal("121.00"),
        status=status,
        emission_date=date(2026, 4, 1),
        is_active=True,
        redsys_ds_order=ds_order,
    )
    db.add(receipt)
    db.flush()
    return receipt


def _create_redsys_provider(db, status="active", enable_bizum=False):
    config = {
        "merchant_code": "100000001",
        "terminal_id": "1",
        "secret_key": REDSYS_SECRET,
        "environment": "test",
        "currency_code": "978",
    }
    # Off by default, as a real provider is: the bank enables Bizum per terminal
    # and memship cannot ask (#405). A test that wants it says so.
    if enable_bizum:
        config["enable_bizum"] = "true"
    encrypted = encrypt_config(config, ["secret_key"])
    provider = PaymentProvider(
        provider_type="redsys",
        display_name="Redsys",
        status=status,
        config=encrypted,
        is_default=False,
    )
    db.add(provider)
    db.flush()
    return provider


def _auth_cookie(user):
    return {"access_token": create_access_token(user.id)}


def _sign_notification(
    *,
    ds_order,
    ds_response="0000",
    ds_auth_code="123456",
    ds_amount=12100,
    ds_currency=978,
    secret=REDSYS_SECRET,
):
    """Build a Ds_SignatureVersion / Ds_MerchantParameters / Ds_Signature envelope."""
    client = RedirectClient(secret)
    merchant_parameters = {
        "Ds_MerchantCode": "100000001",
        "Ds_Terminal": "1",
        "Ds_TransactionType": "0",
        "Ds_Currency": ds_currency,
        "Ds_Order": ds_order,
        "Ds_Amount": ds_amount,
        "Ds_Response": ds_response,
        "Ds_AuthorisationCode": ds_auth_code,
        "Ds_Date": "23%2F04%2F2026",
        "Ds_Hour": "10%3A00",
    }
    encoded = client.encode_parameters(merchant_parameters)
    signature = client.generate_signature(ds_order, encoded)
    return {
        "Ds_SignatureVersion": "HMAC_SHA256_V1",
        "Ds_MerchantParameters": encoded.decode(),
        "Ds_Signature": signature.decode(),
    }


def _post_webhook(client, envelope):
    return client.post(
        "/api/v1/webhooks/redsys",
        content=urlencode(envelope).encode(),
        headers={"content-type": "application/x-www-form-urlencoded"},
    )


# --- Initiate Endpoint ---


class TestRedsysInitiate:
    def test_admin_initiate_happy_path(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="ini-admin")
        user = _create_user(db, person=person, role="admin", suffix="ini-admin")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        _create_redsys_provider(db)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user),
            json={},
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["redirect_url"].endswith("/sis/realizarPago")
        assert set(data["form_params"].keys()) == {
            "Ds_SignatureVersion",
            "Ds_MerchantParameters",
            "Ds_Signature",
        }
        assert data["form_params"]["Ds_SignatureVersion"] == "HMAC_SHA256_V1"
        assert receipt_id_from_order(data["ds_order"]) == receipt.id

        db.refresh(receipt)
        assert receipt.redsys_ds_order == data["ds_order"]

    def test_initiate_bizum_marks_method(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="ini-biz")
        user = _create_user(db, person=person, role="admin", suffix="ini-biz")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        _create_redsys_provider(db, enable_bizum=True)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user),
            json={"method": "bizum"},
        )
        assert resp.status_code == 200
        db.refresh(receipt)
        assert receipt.payment_method == "bizum"
        assert receipt.redsys_ds_order is not None

    def test_bizum_is_refused_while_the_switch_is_off(self, client, db):
        """`method` arrives in the body, so hiding the button is not enough: a
        caller could otherwise reach SIS0475 at the gateway instead of an answer
        from memship (#405)."""
        _create_org(db)
        person = _create_person(db, suffix="ini-bizoff")
        user = _create_user(db, person=person, role="admin", suffix="ini-bizoff")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        _create_redsys_provider(db)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user),
            json={"method": "bizum"},
        )

        assert resp.status_code == 400
        db.refresh(receipt)
        assert receipt.payment_method != "bizum"
        assert receipt.redsys_ds_order is None

    def test_card_still_works_while_bizum_is_off(self, client, db):
        """The switch governs Bizum alone — turning it off must not take card
        payments with it, which is the whole reason it exists."""
        _create_org(db)
        person = _create_person(db, suffix="ini-cardoff")
        user = _create_user(db, person=person, role="admin", suffix="ini-cardoff")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        _create_redsys_provider(db)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user),
            json={"method": "card"},
        )

        assert resp.status_code == 200, resp.text
        db.refresh(receipt)
        assert receipt.redsys_ds_order is not None

    def test_a_second_attempt_gets_a_fresh_order(self, client, db):
        """Redsys rejects an order number it has already seen (SIS0051), so
        reusing the receipt id meant one shot per receipt: after a decline or an
        abandoned TPV page, that receipt could never be paid online again.

        The nonce source is pinned to two known draws. Left random, the draws
        collide once in 10,000 runs — an outcome `build_order_id` permits and
        a retry resolves, not a defect this test should fail on (#650). What
        the endpoint promises is that the second initiate draws a fresh nonce
        instead of reusing the stored order, and that holds either way."""
        from unittest.mock import patch

        _create_org(db)
        person = _create_person(db, suffix="ini-retry")
        user = _create_user(db, person=person, role="admin", suffix="ini-retry")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        _create_redsys_provider(db)

        with patch(
            "app.domains.billing.providers.redsys_provider.secrets.randbelow",
            side_effect=[7973, 7974],
        ):
            first = client.post(
                f"/api/v1/receipts/{receipt.id}/redsys/initiate",
                cookies=_auth_cookie(user),
                json={},
            ).json()["ds_order"]
            second = client.post(
                f"/api/v1/receipts/{receipt.id}/redsys/initiate",
                cookies=_auth_cookie(user),
                json={},
            ).json()["ds_order"]

        assert first == f"7973{receipt.id:08d}"
        assert second == f"7974{receipt.id:08d}"
        assert receipt_id_from_order(second) == receipt.id
        db.refresh(receipt)
        assert receipt.redsys_ds_order == second

    def test_initiate_receipt_not_found(self, client, db):
        user = _create_user(db, suffix="ini-404")
        resp = client.post(
            "/api/v1/receipts/99999/redsys/initiate",
            cookies=_auth_cookie(user),
            json={},
        )
        assert resp.status_code == 404

    def test_initiate_wrong_status_rejected(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="ini-ws")
        user = _create_user(db, person=person, role="admin", suffix="ini-ws")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, status="paid")
        _create_redsys_provider(db)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user),
            json={},
        )
        assert resp.status_code == 400
        assert "not payable" in resp.json()["detail"]

    def test_initiate_no_provider(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="ini-np")
        user = _create_user(db, person=person, role="admin", suffix="ini-np")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user),
            json={},
        )
        assert resp.status_code == 400
        assert "No active Redsys" in resp.json()["detail"]

    def test_initiate_member_cannot_pay_other(self, client, db):
        _create_org(db)
        p1 = _create_person(db, suffix="ini-o1")
        p2 = _create_person(db, suffix="ini-o2")
        _create_user(db, person=p1, role="member", suffix="ini-o1")
        user2 = _create_user(db, person=p2, role="member", suffix="ini-o2")
        member1 = _create_member(db, p1)
        receipt = _create_receipt(db, member1)
        _create_redsys_provider(db)

        resp = client.post(
            f"/api/v1/receipts/{receipt.id}/redsys/initiate",
            cookies=_auth_cookie(user2),
            json={},
        )
        assert resp.status_code == 403


# --- Return status endpoint ---


class TestRedsysReturnStatus:
    def test_admin_reads_status(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="ret-1")
        user = _create_user(db, person=person, role="admin", suffix="ret-1")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000000501")

        resp = client.get(
            f"/api/v1/receipts/{receipt.id}/redsys/return",
            cookies=_auth_cookie(user),
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["receipt_id"] == receipt.id
        assert data["ds_order"] == "000000000501"
        assert data["status"] == "emitted"
        assert "notification" in data["authoritative_note"].lower()


# --- Webhook → Receipt Status ---


class TestRedsysWebhookFlow:
    def test_paid_notification_marks_receipt_paid(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="wh-paid")
        _create_user(db, person=person, suffix="wh-paid")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000001001")
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=receipt.redsys_ds_order,
            ds_response="0000",
            ds_auth_code="AUTH777",
        )
        resp = _post_webhook(client, envelope)
        assert resp.status_code == 200, resp.text

        db.expire_all()
        receipt = db.query(Receipt).filter(Receipt.id == receipt.id).first()
        assert receipt.status == "paid"
        assert receipt.payment_method == "redsys"
        # The club's date, not the container's: the two differ for two hours a
        # day and this assertion was written on the wrong side of it (#271).
        assert receipt.payment_date == org_today(db)
        assert receipt.redsys_auth_code == "AUTH777"
        assert receipt.transaction_id == "AUTH777"

    def test_the_receipt_api_returns_the_redsys_identifiers(self, client, db):
        """Stored but never returned, a Redsys payment could only be matched to
        the bank's settlement report with a database shell (#425)."""
        _create_org(db)
        person = _create_person(db, suffix="wh-ids")
        admin = _create_user(db, person=person, suffix="wh-ids")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000001002")
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=receipt.redsys_ds_order,
            ds_response="0000",
            ds_auth_code="AUTH778",
        )
        assert _post_webhook(client, envelope).status_code == 200

        client.cookies.update(_auth_cookie(admin))
        detail = client.get(f"/api/v1/receipts/{receipt.id}")
        assert detail.status_code == 200, detail.text
        assert detail.json()["redsys_ds_order"] == "000000001002"
        assert detail.json()["redsys_auth_code"] == "AUTH778"

        listed = client.get("/api/v1/receipts")
        assert listed.status_code == 200, listed.text
        row = next(r for r in listed.json()["items"] if r["id"] == receipt.id)
        assert row["redsys_ds_order"] == "000000001002"
        assert row["redsys_auth_code"] == "AUTH778"

    def test_bizum_payment_method_preserved(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="wh-biz")
        _create_user(db, person=person, suffix="wh-biz")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000001501")
        receipt.payment_method = "bizum"  # set by initiate when method=bizum
        db.flush()
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=receipt.redsys_ds_order, ds_response="0000"
        )
        resp = _post_webhook(client, envelope)
        assert resp.status_code == 200

        db.expire_all()
        receipt = db.query(Receipt).filter(Receipt.id == receipt.id).first()
        assert receipt.status == "paid"
        assert receipt.payment_method == "bizum"

    def test_paid_notification_queues_the_payment_notifications(self, client, db):
        """Redsys reaches the same shared function, so the same fan-out fires."""
        from unittest.mock import patch

        _create_org(db)
        person = _create_person(db, suffix="wh-notify")
        _create_user(db, person=person, suffix="wh-notify")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000001601")
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=receipt.redsys_ds_order, ds_response="0000"
        )
        with patch(
            "app.tasks.billing_tasks.payment_notifications_fanout.delay"
        ) as delay:
            resp = _post_webhook(client, envelope)

        assert resp.status_code == 200
        delay.assert_called_once_with([receipt.id])

    def test_denied_notification_leaves_receipt_unchanged(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="wh-den")
        _create_user(db, person=person, suffix="wh-den")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000002001")
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=receipt.redsys_ds_order, ds_response="0180"
        )
        resp = _post_webhook(client, envelope)
        assert resp.status_code == 200

        db.expire_all()
        receipt = db.query(Receipt).filter(Receipt.id == receipt.id).first()
        assert receipt.status == "emitted"
        assert receipt.payment_method is None
        assert receipt.redsys_auth_code is None

        event = (
            db.query(WebhookEvent)
            .filter(WebhookEvent.provider_type == "redsys")
            .order_by(WebhookEvent.id.desc())
            .first()
        )
        assert event.status == "ignored"
        assert "denied" in (event.error_message or "").lower()

    def test_tampered_signature_rejected(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="wh-bad")
        _create_user(db, person=person, suffix="wh-bad")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000002501")
        _create_redsys_provider(db)

        envelope = _sign_notification(ds_order=receipt.redsys_ds_order)
        # Tamper: flip the signature
        envelope["Ds_Signature"] = "x" * len(envelope["Ds_Signature"])
        resp = _post_webhook(client, envelope)
        assert resp.status_code == 400
        assert "ignature" in resp.json()["detail"]

        db.expire_all()
        receipt = db.query(Receipt).filter(Receipt.id == receipt.id).first()
        assert receipt.status == "emitted"

    def test_duplicate_notification_no_double_process(self, client, db):
        _create_org(db)
        person = _create_person(db, suffix="wh-dup")
        _create_user(db, person=person, suffix="wh-dup")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member, ds_order="000000003001")
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=receipt.redsys_ds_order, ds_response="0000"
        )
        r1 = _post_webhook(client, envelope)
        r2 = _post_webhook(client, envelope)
        assert r1.status_code == 200
        assert r2.status_code == 200
        assert r2.json()["detail"] == "Duplicate event"

        count = (
            db.query(WebhookEvent)
            .filter(WebhookEvent.provider_type == "redsys")
            .count()
        )
        assert count == 1

    def test_a_notification_for_a_superseded_attempt_still_pays(self, client, db):
        """The receipt only stores its newest order, so an authorisation that
        arrives for an earlier attempt no longer matches on it. Dropping it
        would leave the member charged and the receipt unpaid — the id encoded
        in the order resolves the receipt instead."""
        _create_org(db)
        person = _create_person(db, suffix="wh-late")
        _create_user(db, person=person, suffix="wh-late")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        receipt.redsys_ds_order = build_order_id(receipt.id, nonce=2222)
        db.flush()
        _create_redsys_provider(db)

        envelope = _sign_notification(
            ds_order=build_order_id(receipt.id, nonce=1111), ds_response="0000"
        )
        resp = _post_webhook(client, envelope)

        assert resp.status_code == 200, resp.text
        db.expire_all()
        assert db.query(Receipt).filter(Receipt.id == receipt.id).first().status == "paid"

    def test_an_order_from_the_old_format_still_pays(self, client, db):
        """Receipts that already hold a zero-padded order predate the nonce."""
        _create_org(db)
        person = _create_person(db, suffix="wh-legacy")
        _create_user(db, person=person, suffix="wh-legacy")
        member = _create_member(db, person)
        receipt = _create_receipt(db, member)
        legacy_order = str(receipt.id).zfill(12)
        receipt.redsys_ds_order = legacy_order
        db.flush()
        _create_redsys_provider(db)

        resp = _post_webhook(
            client, _sign_notification(ds_order=legacy_order, ds_response="0000")
        )

        assert resp.status_code == 200, resp.text
        db.expire_all()
        assert db.query(Receipt).filter(Receipt.id == receipt.id).first().status == "paid"

    def test_unknown_order_ignored(self, client, db):
        _create_org(db)
        _create_redsys_provider(db)

        envelope = _sign_notification(ds_order="000000999999", ds_response="0000")
        resp = _post_webhook(client, envelope)
        assert resp.status_code == 200

        event = (
            db.query(WebhookEvent)
            .filter(WebhookEvent.provider_type == "redsys")
            .order_by(WebhookEvent.id.desc())
            .first()
        )
        assert event is not None
        assert event.status == "ignored"
        assert "no receipt" in (event.error_message or "").lower()

    def test_webhook_requires_active_provider(self, client, db):
        """Without any Redsys provider row, dispatch returns 404."""
        envelope = _sign_notification(ds_order="000000999998", ds_response="0000")
        resp = _post_webhook(client, envelope)
        assert resp.status_code == 404
