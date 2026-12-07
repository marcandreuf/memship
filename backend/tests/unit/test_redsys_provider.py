"""Unit tests for Redsys provider adapter — no external I/O.

Signature crypto is delegated to python-redsys; a known-answer test pins the
wiring so an accidental library swap won't break silently in production.
"""

import re
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from unittest.mock import MagicMock
from urllib.parse import urlencode

import pytest
from redsys.client import RedirectClient
from redsys.request import Request as _RedsysRequest
from redsys.response import Response as _RedsysResponse

from app.domains.billing.providers.redsys_provider import (
    METHOD_BIZUM,
    RedsysAdapter,
    build_order_id,
    map_response_to_outcome,
    receipt_id_from_order,
)


def test_the_library_keeps_parameters_per_request_not_per_class():
    """The dependency floor is load-bearing, so it is asserted rather than trusted.

    python-redsys 1.2.0 stored ``_parameters`` on the class, so every ``Request``
    in the process shared one dict. This file used to reset it between tests with
    an autouse fixture — which kept the suite green and hid the real defect,
    because production resets nothing between *requests*. A Bizum payment set
    ``Ds_Merchant_PayMethods`` and every later payment from that worker, card
    included, carried it until the process restarted.

    The fixture is gone and this takes its place: if the floor is ever lowered
    below 1.2.2, this fails instead of the leak reappearing in the payment path.
    """
    assert "_parameters" not in vars(_RedsysRequest)
    assert "_parameters" not in vars(_RedsysResponse)


def _sign_notification(
    secret_key: str,
    *,
    ds_order: str,
    ds_response: str = "0000",
    ds_auth_code: str = "123456",
    ds_amount: int = 5000,
    ds_currency: int = 978,
) -> dict:
    """Build a Response-shape signed notification envelope, as Redsys sends it."""
    client = RedirectClient(secret_key)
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


# --- helpers ---

VALID_CONFIG = {
    "merchant_code": "100000001",
    "terminal_id": "1",
    "secret_key": "sq7HjrUOBfKmC576ILgskD5srU870gJ7",
    "environment": "test",
    "currency_code": "978",
}


def fake_receipt(receipt_id: int = 42, amount: str = "50.00", description: str = "Membership"):
    return SimpleNamespace(
        id=receipt_id,
        total_amount=Decimal(amount),
        description=description,
        status="emitted",
        payment_method=None,
        # Every real receipt carries these, and `mark_receipt_paid` reads them
        # to decide whether a membership plan was bought and has to be
        # activated, and whether paying restores a plan the member lost to
        # non-payment, or confirms a seat held until paid.
        purchased_membership_type_id=None,
        origin="manual",
        registration_id=None,
        booking_id=None,
    )


def fake_person(email: str = "m@examplee6e3b1.com"):
    return SimpleNamespace(email=email)


# --- build_order_id ---


class TestBuildOrderId:
    def test_the_format_is_four_numeric_then_eight_alphanumeric(self):
        assert re.match(r"^[0-9]{4}[a-zA-Z0-9]{8}$", build_order_id(42))

    def test_the_nonce_can_be_pinned(self):
        assert build_order_id(42, nonce=7905) == "790500000042"

    def test_two_attempts_on_one_receipt_get_different_orders(self):
        """The regression: Redsys rejects a repeated order (SIS0051), so a
        receipt whose card was declined could never be paid online again."""
        orders = {build_order_id(42) for _ in range(200)}

        assert len(orders) > 1

    def test_different_nonces_give_different_orders_for_the_same_receipt(self):
        """The contract behind retrying a payment: a fresh nonce yields a fresh
        order, and every order still resolves to its receipt (#650)."""
        first = build_order_id(146, nonce=7973)
        second = build_order_id(146, nonce=7974)

        assert first != second
        assert receipt_id_from_order(first) == 146
        assert receipt_id_from_order(second) == 146

    def test_every_attempt_still_carries_the_receipt_id(self):
        for _ in range(50):
            assert receipt_id_from_order(build_order_id(4242)) == 4242

    def test_overflow_raises(self):
        with pytest.raises(ValueError, match="out of range"):
            build_order_id(100_000_000)


class TestReceiptIdFromOrder:
    def test_an_order_from_the_old_format_still_resolves(self):
        """Receipts paid before the nonce existed hold a zero-padded id, which
        is the same layout with a 0000 nonce."""
        assert receipt_id_from_order("000000000042") == 42

    @pytest.mark.parametrize("value", ["", "short", "abcd00000042", "0000abcdefgh"])
    def test_anything_that_is_not_one_of_our_orders_returns_none(self, value):
        assert receipt_id_from_order(value) is None


# --- map_response_to_outcome ---


class TestResponseCodeMapping:
    @pytest.mark.parametrize("code", ["0000", "0001", "0050", "0099"])
    def test_authorized_codes_map_to_paid(self, code):
        assert map_response_to_outcome(code) == "paid"

    @pytest.mark.parametrize("code", ["0100", "0180", "9915", "0900", "0913"])
    def test_non_authorized_codes_map_to_denied(self, code):
        assert map_response_to_outcome(code) == "denied"

    def test_non_numeric_maps_to_denied(self):
        assert map_response_to_outcome("ABCD") == "denied"

    def test_empty_maps_to_denied(self):
        assert map_response_to_outcome("") == "denied"


# --- test_connection ---


class TestTestConnection:
    def test_valid_config_passes(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        result = adapter.test_connection()
        assert result["success"] is True
        assert result["errors"] == []
        # The environment is a field now, not prose spliced into a message (#223).
        assert result["environment"] == "test"

    def test_missing_merchant_code(self):
        config = {**VALID_CONFIG, "merchant_code": ""}
        result = RedsysAdapter(config).test_connection()
        assert result["success"] is False

    def test_non_numeric_merchant_code(self):
        config = {**VALID_CONFIG, "merchant_code": "ABCDE1234"}
        result = RedsysAdapter(config).test_connection()
        assert result["success"] is False

    def test_non_numeric_terminal_id(self):
        config = {**VALID_CONFIG, "terminal_id": "abc"}
        result = RedsysAdapter(config).test_connection()
        assert result["success"] is False

    def test_non_numeric_currency(self):
        config = {**VALID_CONFIG, "currency_code": "EUR"}
        result = RedsysAdapter(config).test_connection()
        assert result["success"] is False

    def test_production_env_tpv_url(self):
        config = {**VALID_CONFIG, "environment": "production"}
        adapter = RedsysAdapter(config)
        assert "sis.redsys.es" in adapter.tpv_url
        assert "sis-t" not in adapter.tpv_url

    def test_test_env_tpv_url(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        assert "sis-t.redsys.es" in adapter.tpv_url

    def test_unknown_env_raises_instead_of_falling_back(self):
        config = {**VALID_CONFIG, "environment": "prod"}
        with pytest.raises(ValueError, match="Unknown Redsys environment"):
            RedsysAdapter(config).tpv_url


# --- create_payment ---


class TestCreatePayment:
    def test_returns_redirect_url_and_form_params(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        result = adapter.create_payment(
            receipt=fake_receipt(),
            person=fake_person(),
            success_url="https://example.test/ok",
            cancel_url="https://example.test/ko",
            merchant_url="https://example.test/api/v1/webhooks/redsys",
        )
        assert result["redirect_url"].startswith("https://sis-t.redsys.es")
        assert receipt_id_from_order(result["ds_order"]) == 42
        assert set(result["form_params"].keys()) == {
            "Ds_SignatureVersion",
            "Ds_MerchantParameters",
            "Ds_Signature",
        }
        assert result["form_params"]["Ds_SignatureVersion"] == "HMAC_SHA256_V1"
        assert result["form_params"]["Ds_MerchantParameters"]
        assert result["form_params"]["Ds_Signature"]

    def test_bizum_method_included_in_params(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        result = adapter.create_payment(
            receipt=fake_receipt(),
            person=fake_person(),
            success_url="https://example.test/ok",
            cancel_url="https://example.test/ko",
            merchant_url="https://example.test/webhook",
            method="bizum",
        )
        decoded = RedirectClient(VALID_CONFIG["secret_key"]).decode_parameters(
            result["form_params"]["Ds_MerchantParameters"].encode()
        )
        assert decoded.get("Ds_Merchant_PayMethods") == METHOD_BIZUM

    def test_a_card_payment_after_a_bizum_one_is_not_sent_as_bizum(self):
        """The order of these two calls is the whole test.

        `Ds_Merchant_PayMethods` is the only parameter `create_payment` sets
        conditionally, so it was the one that leaked: with a shared parameter
        dict the key set by a Bizum payment stayed set for every card payment
        that followed, and the member who pressed *pay by card* was sent to the
        Bizum flow. Reproduced on a deployed instance on 2026-10-18.
        """
        adapter = RedsysAdapter(VALID_CONFIG)
        client = RedirectClient(VALID_CONFIG["secret_key"])
        common = dict(
            person=fake_person(),
            success_url="https://example.test/ok",
            cancel_url="https://example.test/ko",
            merchant_url="https://example.test/webhook",
        )

        bizum = adapter.create_payment(
            receipt=fake_receipt(receipt_id=1), method="bizum", **common
        )
        assert client.decode_parameters(
            bizum["form_params"]["Ds_MerchantParameters"].encode()
        ).get("Ds_Merchant_PayMethods") == METHOD_BIZUM

        card = adapter.create_payment(
            receipt=fake_receipt(receipt_id=2), method="card", **common
        )
        assert (
            "Ds_Merchant_PayMethods"
            not in client.decode_parameters(
                card["form_params"]["Ds_MerchantParameters"].encode()
            )
        )


# --- verify_signature roundtrip + known-answer ---


class TestVerifyNotificationSignature:
    """Redsys's async notification envelope uses Response-shape keys
    (`Ds_Order`, `Ds_Response`, …) — distinct from the request envelope
    produced by `create_payment` (which uses `Ds_Merchant_*`)."""

    def test_valid_notification_accepted(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        form = _sign_notification(
            VALID_CONFIG["secret_key"], ds_order="000000000007"
        )
        raw_body = urlencode(form).encode()
        verified = adapter.verify_signature(headers={}, raw_body=raw_body)
        assert verified["ds_order"] == "000000000007"
        assert verified["ds_response"] == "0000"
        assert verified["ds_auth_code"] == "123456"

    def test_tampered_parameters_rejected(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        form = _sign_notification(
            VALID_CONFIG["secret_key"], ds_order="000000000007"
        )
        form["Ds_MerchantParameters"] = "A" + form["Ds_MerchantParameters"][1:]
        raw_body = urlencode(form).encode()
        with pytest.raises(ValueError, match="Invalid Redsys signature"):
            adapter.verify_signature(headers={}, raw_body=raw_body)

    def test_missing_signature_rejected(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        raw_body = urlencode({"Ds_SignatureVersion": "HMAC_SHA256_V1"}).encode()
        with pytest.raises(ValueError, match="Missing"):
            adapter.verify_signature(headers={}, raw_body=raw_body)

    def test_wrong_secret_rejects_signature(self):
        form = _sign_notification(
            VALID_CONFIG["secret_key"], ds_order="000000000007"
        )
        wrong = RedsysAdapter({**VALID_CONFIG, "secret_key": "X" * 32})
        raw_body = urlencode(form).encode()
        with pytest.raises(ValueError, match="Invalid Redsys signature"):
            wrong.verify_signature(headers={}, raw_body=raw_body)


class TestKnownAnswer:
    """Pin crypto wiring against the python-redsys public test vector.

    If this breaks, the dependency behaviour changed — inspect before patching.
    """

    def test_hmac_sha256_matches_library_vector(self):
        client = RedirectClient("sq7HjrUOBfKmC576ILgskD5srU870gJ7")
        params = {
            "merchant_code": "100000001",
            "terminal": "1",
            "transaction_type": "0",
            "currency": 978,
            "order": "000000000001",
            "amount": Decimal("10.56489").quantize(Decimal(".01"), ROUND_HALF_UP),
            "merchant_data": "test merchant data",
            "merchant_name": "Example Commerce",
            "titular": "Example Ltd.",
            "product_description": "Products of Example Commerce",
            "merchant_url": "https://example.com/redsys/response",
        }
        prepared = client.prepare_request(params)
        assert (
            prepared["Ds_Signature"]
            == b"a2F05DwuH5aXu5vD1IdjQ+NxaR0lPsRwksW1nr2Nzuw="
        )


# --- extract_event_id / extract_event_type ---


class TestEventExtraction:
    def test_event_id_is_deterministic(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        event = {
            "ds_response": "0000",
            "raw_parameters": {
                "Ds_Order": "000000000042",
                "Ds_Date": "23%2F04%2F2026",
                "Ds_Hour": "10%3A00",
                "Ds_Response": "0000",
            },
        }
        assert adapter.extract_event_id(event) == adapter.extract_event_id(event)
        assert "000000000042" in adapter.extract_event_id(event)

    def test_event_type_paid(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        assert adapter.extract_event_type({"ds_response": "0000"}) == "payment.paid"

    def test_event_type_denied(self):
        adapter = RedsysAdapter(VALID_CONFIG)
        assert adapter.extract_event_type({"ds_response": "0180"}) == "payment.denied"


class TestAmountVerification:
    """A valid signature proves the message is genuine, not that the sum is right.

    Redsys returns the amount in euros — the same unit `create_payment` sends —
    so the two compare directly.
    """

    def _adapter(self):
        return RedsysAdapter(VALID_CONFIG)

    def _db_returning(self, receipt):
        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = receipt
        return db

    def _notify(self, adapter, db, amount, order="000000000042"):
        return adapter.handle_webhook(
            db,
            {
                "ds_order": order,
                "ds_response": "0000",
                "ds_auth_code": "123456",
                "ds_amount": amount,
            },
        )

    def test_short_payment_does_not_mark_paid(self):
        receipt = fake_receipt(amount="50.00")
        result = self._notify(self._adapter(), self._db_returning(receipt), "10.00")

        assert result["ignored"] is True
        assert "mismatch" in result["reason"].lower()
        assert receipt.status == "emitted", "a short payment was recorded as paid"

    def test_matching_amount_still_pays(self):
        receipt = fake_receipt(amount="50.00")
        result = self._notify(self._adapter(), self._db_returning(receipt), "50.00")

        assert result.get("ignored") is not True
        assert receipt.status == "paid"

    def test_absent_amount_is_not_a_mismatch(self):
        """Nothing to compare must not become a new way to reject a payment."""
        receipt = fake_receipt(amount="50.00")
        result = self._notify(self._adapter(), self._db_returning(receipt), None)

        assert result.get("ignored") is not True
        assert receipt.status == "paid"

    def test_unparseable_amount_is_not_a_mismatch(self):
        """A field we could not read must not hold up a real payment."""
        receipt = fake_receipt(amount="50.00")
        result = self._notify(self._adapter(), self._db_returning(receipt), "not-a-number")

        assert result.get("ignored") is not True
        assert receipt.status == "paid"

    def test_trailing_zeros_are_not_a_mismatch(self):
        """Decimal("50.0") == Decimal("50.00") — compare values, not strings."""
        receipt = fake_receipt(amount="50.00")
        result = self._notify(self._adapter(), self._db_returning(receipt), "50.0")

        assert result.get("ignored") is not True
        assert receipt.status == "paid"
