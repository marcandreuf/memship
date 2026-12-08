"""Organization settings schemas."""

from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, Field, field_validator

from app.core.schema_types import Email, NonBlank, refuse_null
from app.core.sepa_identifiers import (
    blank_to_none,
    normalize_pasted_iban,
    refuse_invalid_creditor_id,
    refuse_invalid_iban,
)
from app.domains.billing.rules import validate_billing_rules
from app.domains.bookings.rules import validate_booking_rules
from app.domains.organizations.feature_keys import FEATURE_KEYS, validate_gate_rules
from app.domains.shared.feature_rules import validate_known_keys


class OrganizationSettingsResponse(BaseModel):
    id: int
    name: str
    legal_name: str | None = None
    email: str | None = None
    phone: str | None = None
    website: str | None = None
    logo_url: str | None = None
    tax_id: str | None = None
    locale: str
    timezone: str
    currency: str
    date_format: str
    brand_color: str | None = None
    bank_name: str | None = None
    bank_iban: str | None = None
    bank_bic: str | None = None
    invoice_prefix: str = "INV"
    invoice_next_number: int = 1
    invoice_annual_reset: bool | None = True
    member_number_prefix: str = ""
    member_number_padding: int = 4
    member_number_next: int = 1
    default_vat_rate: float | None = 21.00
    creditor_id: str | None = None
    sepa_format: str | None = None
    donation_message: str | None = None
    features: dict = {}
    custom_settings: dict = {}
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OrganizationBrandingResponse(BaseModel):
    """What the portal shell renders before it knows who is looking: the club's
    identity, its contact block, and which features are switched on.

    Deliberately a hand-written subset rather than an exclusion list — a column
    added later is withheld by default, which is the direction a mistake should
    fall. Everything financial or administrative (``tax_id``, banking, invoice
    counters, member numbering, SEPA, ``custom_settings``, ``sso_config``) lives
    only on ``GET /settings`` behind ``settings.read``.
    """

    id: int
    name: str
    legal_name: str | None = None
    email: str | None = None
    phone: str | None = None
    website: str | None = None
    logo_url: str | None = None
    locale: str
    timezone: str
    currency: str
    date_format: str
    brand_color: str | None = None
    # Which modules the club uses. The member-facing nav already reveals this;
    # `gender_options` lives here too and the profile form needs it.
    features: dict = {}
    updated_at: datetime

    model_config = {"from_attributes": True}


class OrganizationSettingsUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)] | None = None
    legal_name: str | None = Field(default=None, max_length=255)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=50)
    website: str | None = Field(default=None, max_length=500)
    logo_url: str | None = Field(default=None, max_length=500)
    tax_id: str | None = Field(default=None, max_length=50)
    locale: str | None = Field(default=None, pattern=r"^(es|ca|en)$")
    timezone: str | None = Field(default=None, max_length=50)
    currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    date_format: str | None = Field(default=None, max_length=20)
    brand_color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    bank_name: str | None = Field(default=None, max_length=255)
    # The same rule a member's IBAN gets, not a looser one. This account is
    # the `CdtrAcct` of every file memship generates, so a typo here costs
    # every collection in every batch rather than one member's (#393).
    bank_iban: str | None = Field(default=None, max_length=34)
    bank_bic: str | None = Field(default=None, max_length=11, pattern=r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")
    # Alphanumeric only: the prefix is joined to the year and counter with
    # dashes, and the first five characters go into every SEPA mandate
    # reference, so a separator or a space here breaks both (#91).
    invoice_prefix: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{1,10}$")
    invoice_next_number: int | None = Field(default=None, ge=1)
    invoice_annual_reset: bool | None = None
    member_number_prefix: str | None = Field(default=None, max_length=20)
    member_number_padding: int | None = Field(default=None, ge=1, le=10)
    default_vat_rate: float | None = Field(default=None, ge=0, le=100)
    creditor_id: str | None = Field(default=None, max_length=35)
    sepa_format: str | None = Field(default=None, pattern=r"^(pain\.008)$")
    # The club's own reason to give, shown on the donate page. Bounded because
    # it is free text on a page, not a document: a few paragraphs, not an essay.
    # Blank clears it, which is how an administrator withdraws the ask without
    # switching the feature off.
    donation_message: str | None = Field(default=None, max_length=2000)
    features: dict | None = None
    custom_settings: dict | None = None

    @field_validator("features")
    @classmethod
    def _check_feature_values(cls, v: dict | None) -> dict | None:
        """Refuse an unrecognised key or an invalid value before it reaches the row.

        The key check runs first: a misspelled flag name is a wrong key rather
        than a wrong value, and no per-domain validator would claim it to say so.
        Each domain then owns the values it reads, so those validators stay per
        domain rather than collapsing into one list here.
        """
        if v is None:
            return v
        validate_known_keys(v, FEATURE_KEYS)
        validate_gate_rules(v)
        validate_booking_rules(v)
        return validate_billing_rules(v)

    # Normalisation first, so an IBAN pasted in groups of four off a bank
    # statement is not refused over whitespace, and an empty field still clears.
    _blank_bank_fields = field_validator("bank_iban", "creditor_id", mode="before")(
        blank_to_none
    )
    _normalize_iban = field_validator("bank_iban", mode="before")(normalize_pasted_iban)
    _check_iban = field_validator("bank_iban")(refuse_invalid_iban)
    _check_creditor_id = field_validator("creditor_id")(refuse_invalid_creditor_id)

    _not_null = field_validator("name", "invoice_prefix")(refuse_null)
