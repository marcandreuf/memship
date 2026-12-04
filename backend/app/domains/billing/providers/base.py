"""The payment-provider contract: what the product calls on every adapter.

Two surfaces are genuinely polymorphic, and they are all this base class
declares. ``test_connection`` is called on whichever adapter the settings
screen is probing (``payment_providers.py``), and the webhook pipeline
(``webhooks.py``) runs ``verify_signature``, ``extract_event_id`` /
``extract_event_type``, then ``handle_webhook`` on the adapter its registry
returns, without knowing which provider it holds.

Payment initiation is deliberately *not* part of the contract. The providers
really do take different inputs: Stripe Checkout wants a currency and a
customer id, Redsys wants a merchant URL, a method and a locale. The initiate
endpoints in ``receipts.py`` are provider-aware and call each adapter's own
``create_payment`` by keyword, so a common signature declared here matched no
implementation and no call site (#357), which is worse than declaring none:
it was the one artefact a third adapter would have been written against.
"""

from abc import ABC, abstractmethod

from sqlalchemy.orm import Session


class PaymentProviderAdapter(ABC):
    """Base class for all payment provider adapters."""

    @abstractmethod
    def test_connection(self) -> dict:
        """Test provider credentials.

        Adapters with a live API ping it; ``LocalValidationAdapter`` performs
        local config validation only (required fields, format checks).

        Returns:
            ``{"success": bool, "errors": list[dict], "message": str | None}``.

            ``errors`` are structured codes the UI translates (#223).
            ``message`` carries text only the provider could produce — a live
            API's own words — which cannot be translated and is shown as-is.
        """

    @abstractmethod
    def verify_signature(self, headers: dict, raw_body: bytes) -> dict:
        """Verify webhook signature.

        Args:
            headers: Request headers (provider-specific signature header).
            raw_body: Raw request body bytes (needed for HMAC verification).

        Returns:
            Parsed and verified event payload dict.

        Raises:
            ValueError: If signature is invalid or missing.
        """

    @abstractmethod
    def extract_event_id(self, event_data: dict) -> str:
        """Extract the unique event ID from a verified webhook payload."""

    @abstractmethod
    def extract_event_type(self, event_data: dict) -> str:
        """Extract the event type string from a verified webhook payload."""

    @abstractmethod
    def handle_webhook(self, db: Session, event_data: dict) -> dict:
        """Apply a verified webhook event to the records it concerns.

        Returns:
            A result dict for the webhook log — ``{"receipt_id": ...}`` for an
            applied event, ``{"ignored": True, "reason": ...}`` for one the
            adapter chooses not to act on.
        """


class LocalValidationAdapter(PaymentProviderAdapter):
    """The fallback adapter for provider types with no real integration.

    Only ``test_connection`` is ever called on it: it validates required
    fields and format rules without making external API calls. It can receive
    no webhooks — ``webhooks.py`` registers real adapters only — so the
    webhook surface below exists to satisfy the contract and says so.
    """

    def __init__(self, provider_type: str, config: dict):
        self.provider_type = provider_type
        self.config = config

    def test_connection(self) -> dict:
        from app.domains.billing.provider_config import validate_provider_config

        errors = validate_provider_config(self.provider_type, self.config)
        return {"success": not errors, "errors": errors, "message": None}

    def verify_signature(self, headers: dict, raw_body: bytes) -> dict:
        raise NotImplementedError(
            f"Webhook signature verification for '{self.provider_type}' is not yet implemented"
        )

    def extract_event_id(self, event_data: dict) -> str:
        raise NotImplementedError(
            f"Event ID extraction for '{self.provider_type}' is not yet implemented"
        )

    def extract_event_type(self, event_data: dict) -> str:
        raise NotImplementedError(
            f"Event type extraction for '{self.provider_type}' is not yet implemented"
        )

    def handle_webhook(self, db: Session, event_data: dict) -> dict:
        raise NotImplementedError(
            f"Webhook handling for '{self.provider_type}' is not yet implemented"
        )
