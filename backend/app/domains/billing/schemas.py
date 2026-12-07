"""Billing domain schemas — concepts, receipts, mandates, remittances, providers."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.domains.billing.models import GATEWAY_PAYMENT_METHODS, PAYMENT_METHODS

from app.core.schema_types import NonBlank, refuse_null
from app.core.sepa_identifiers import (  # noqa: F401  (re-exported)
    IBAN_PATTERN,
    normalize_pasted_iban,
    refuse_invalid_iban,
    validate_iban_format,
)


def zero_vat_for_donation(data: object, kind_field: str) -> object:
    """Start a donation at 0% VAT instead of the 21% everything else inherits.

    Both ``ConceptCreate`` and ``ReceiptCreate`` default ``vat_rate`` to 21.00,
    which is right for a taxable supply and wrong for a donation. An admin who
    built a reusable "Donation" concept to save typing got 21% on every donation
    until somebody noticed (#432).

    ``mode="before"`` and the ``"vat_rate" not in data`` test together mean an
    explicit rate still wins, including an explicit 21: a donation carrying a
    counterpart can be taxable, so the decision was to move the default, not to
    forbid the value.
    """
    if (
        isinstance(data, dict)
        and "vat_rate" not in data
        and data.get(kind_field) == "donation"
    ):
        return {**data, "vat_rate": Decimal(0)}
    return data


# --- Concept schemas ---


class ConceptCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)]
    code: str | None = Field(default=None, max_length=50)
    description: str | None = None
    concept_type: str = Field(
        pattern=r"^(membership|activity|manual|service|donation)$"
    )
    default_amount: Decimal = Field(default=0, ge=0)
    vat_rate: Decimal = Field(default=21.00, ge=0, le=100)
    default_discount: Decimal | None = Field(default=None, ge=0)
    default_discount_type: str | None = Field(
        default=None, pattern=r"^(percentage|fixed)$"
    )
    accounting_code: str | None = Field(default=None, max_length=50)

    @model_validator(mode="before")
    @classmethod
    def _donation_vat(cls, data: object) -> object:
        return zero_vat_for_donation(data, "concept_type")


class ConceptUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)] | None = None
    code: str | None = Field(default=None, max_length=50)
    description: str | None = None
    default_amount: Decimal | None = Field(default=None, ge=0)
    vat_rate: Decimal | None = Field(default=None, ge=0, le=100)
    default_discount: Decimal | None = Field(default=None, ge=0)
    default_discount_type: str | None = Field(
        default=None, pattern=r"^(percentage|fixed)$"
    )
    accounting_code: str | None = Field(default=None, max_length=50)
    is_active: bool | None = None

    _not_null = field_validator("name", "is_active")(refuse_null)


class ConceptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    code: str | None
    description: str | None
    concept_type: str
    default_amount: Decimal
    vat_rate: Decimal
    default_discount: Decimal | None
    default_discount_type: str | None
    accounting_code: str | None
    is_active: bool


# --- Receipt schemas ---


class ReceiptCreate(BaseModel):
    model_config = {"extra": "forbid"}

    party_id: int
    concept_id: int | None = None
    registration_id: int | None = None
    origin: str = Field(pattern=r"^(membership|activity|manual|service|donation)$")
    description: Annotated[str, NonBlank(500)]
    base_amount: Decimal = Field(ge=0)
    vat_rate: Decimal = Field(default=21.00, ge=0, le=100)
    discount_amount: Decimal | None = Field(default=None, ge=0)
    discount_type: str | None = Field(
        default=None, pattern=r"^(percentage|fixed)$"
    )
    emission_date: date
    due_date: date | None = None
    billing_period_start: date | None = None
    billing_period_end: date | None = None
    notes: str | None = None
    is_batchable: bool = True

    @model_validator(mode="before")
    @classmethod
    def _donation_vat(cls, data: object) -> object:
        return zero_vat_for_donation(data, "origin")


class ReceiptUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    description: Annotated[str, NonBlank(500)] | None = None
    base_amount: Decimal | None = Field(default=None, ge=0)
    vat_rate: Decimal | None = Field(default=None, ge=0, le=100)
    discount_amount: Decimal | None = Field(default=None, ge=0)
    discount_type: str | None = Field(
        default=None, pattern=r"^(percentage|fixed)$"
    )
    due_date: date | None = None
    notes: str | None = None
    is_batchable: bool | None = None

    _not_null = field_validator("description", "is_batchable")(refuse_null)


class ReceiptPayRequest(BaseModel):
    """An administrator recording a payment by hand.

    The methods are the ones the receipts table accepts. A gateway method is
    the recovery path for a payment the gateway took but whose notification
    never applied (#426), and must carry the gateway's reference — the Redsys
    authorisation code, the Stripe payment intent — so "a person says so" can
    still be matched to what the bank says.
    """

    payment_method: str
    payment_date: date | None = None
    gateway_reference: Annotated[str, NonBlank(255)] | None = None

    @field_validator("payment_method")
    @classmethod
    def _known_method(cls, value: str) -> str:
        if value not in PAYMENT_METHODS:
            raise ValueError(f"Unknown payment method: {value}")
        return value

    @model_validator(mode="after")
    def _reference_matches_method(self) -> "ReceiptPayRequest":
        is_gateway = self.payment_method in GATEWAY_PAYMENT_METHODS
        if is_gateway and self.gateway_reference is None:
            raise ValueError("A gateway payment needs the gateway's reference")
        if not is_gateway and self.gateway_reference is not None:
            raise ValueError("Only a gateway payment carries a gateway reference")
        return self


class ReceiptReturnRequest(BaseModel):
    return_reason: Annotated[str, NonBlank(255)]
    return_date: date | None = None


class CreditNoteCreate(BaseModel):
    """Request to rectify an issued receipt with a credit note.

    ``amount`` is the gross total to credit and is positive here — the negative
    is a storage detail of the document, not something a caller states. Omitting
    it credits everything not yet credited.
    """

    model_config = {"extra": "forbid"}

    reason: Annotated[str, NonBlank(500)]
    amount: Decimal | None = Field(default=None, gt=0)
    notes: str | None = None


class ReceiptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receipt_number: str
    document_type: str = "invoice"
    rectifies_receipt_id: int | None = None
    party_id: int
    concept_id: int | None
    registration_id: int | None
    remittance_id: int | None
    purchased_membership_type_id: int | None = None
    origin: str
    description: str
    base_amount: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    total_amount: Decimal
    discount_amount: Decimal | None
    discount_type: str | None
    status: str
    payment_method: str | None
    emission_date: date
    due_date: date | None
    payment_date: date | None
    return_date: date | None
    return_reason: str | None
    stripe_checkout_session_id: str | None = None
    stripe_payment_intent_id: str | None = None
    # The two values a Redsys payment is reconciled and chased by: the order
    # the bank's settlement report lists, and the authorisation code (#425).
    # Neither is secret — the code is printed on the cardholder's receipt.
    redsys_ds_order: str | None = None
    redsys_auth_code: str | None = None
    refund_amount: Decimal | None = None
    refund_date: date | None = None
    refund_reason: str | None = None
    is_batchable: bool
    transaction_id: str | None
    billing_period_start: date | None
    billing_period_end: date | None
    notes: str | None
    created_by: int | None
    is_active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class MyReceiptResponse(ReceiptResponse):
    """A member's own receipt, with the methods it may be paid by.

    ``allowed_methods`` is None when any method the club offers will do, and
    the accepted list for a pay-to-confirm seat (#591). ``bank_details`` is
    set when that list includes a transfer, so the portal can say where to.
    """

    allowed_methods: list[str] | None = None
    bank_details: str | None = None


class ReceiptDetailResponse(ReceiptResponse):
    """Extended response with the recipient and concept names for detail views.

    A receipt is addressed to a party, so the holder is a *recipient* and may
    hold no membership at all — a donation receipt to a company is the ordinary
    case (#472). ``member_name`` named where the value used to be read from
    rather than what it is, and an integrator reading it now gets an
    organisation's name back.
    """

    recipient_name: str | None = None
    recipient_tax_id: str | None = None
    member_name: str | None = Field(
        default=None,
        deprecated="Renamed to recipient_name; removed in the next major.",
    )
    # A genuine membership fact, so it keeps its name. Null when the recipient
    # holds no membership.
    member_number: str | None = None
    concept_name: str | None = None
    # `remittance_id` alone is not something to put on a screen. The number is
    # what the admin sees everywhere else, and the status says whether the batch
    # has gone to the bank — which is what decides whether this receipt can
    # still be cancelled or settled another way (#383).
    remittance_number: str | None = None
    remittance_status: str | None = None
    # The rectification link read from whichever end the caller is holding: the
    # document this one corrects, and the credit notes correcting it.
    rectifies_receipt_number: str | None = None
    credit_note_ids: list[int] = []
    credited_amount: Decimal = Decimal("0")


class GenerateMembershipFeesRequest(BaseModel):
    billing_period_start: date
    billing_period_end: date
    emission_date: date
    due_date: date | None = None


# --- SEPA Mandate schemas ---



class EligibleReceiptResponse(ReceiptResponse):
    """A receipt in the SEPA batch picker, with the member it belongs to.

    `ReceiptResponse` carries `party_id` and nothing else about the member, so
    the picker's `SOCIO` column had nothing to render and showed `—` on every
    row (#379). That is the screen deciding whose bank account gets debited: a
    receipt number is a document reference, not a person. The frontend had been
    written for these fields all along and was rendering the fallback.

    The same two fields as `ReceiptDetailResponse`, deliberately without its
    `concept_name`, `rectifies_receipt_number` and `credit_note_ids`: the
    receipts list builds those through `concept`, `rectifies` and
    `credit_notes`, which `sepa_eligible_receipts_query` does not eager-load, so
    reusing that serialiser would add three lazy loads per row to a dialog that
    shows a hundred. `member` and its `person` *are* already loaded, so these
    two cost nothing — the response was dropping what the query had fetched.
    """

    member_number: str | None = None
    member_name: str | None = None


class MandateCreate(BaseModel):
    model_config = {"extra": "forbid"}

    party_id: int
    debtor_name: Annotated[str, NonBlank(255)]
    debtor_iban: str = Field(min_length=5, max_length=34)
    _clean_iban = field_validator("debtor_iban", mode="before")(normalize_pasted_iban)
    _check_iban = field_validator("debtor_iban")(refuse_invalid_iban)
    debtor_bic: str | None = Field(
        default=None, max_length=11, pattern=r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$"
    )
    mandate_type: str = Field(default="recurrent", pattern=r"^(recurrent|one_off)$")
    signature_method: str = Field(default="paper", pattern=r"^(paper|digital)$")
    signed_at: date
    notes: str | None = None


class MandateUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    debtor_name: Annotated[str, NonBlank(255)] | None = None
    debtor_iban: str | None = Field(default=None, min_length=5, max_length=34)

    _clean_iban = field_validator("debtor_iban", mode="before")(normalize_pasted_iban)
    _check_iban = field_validator("debtor_iban")(refuse_invalid_iban)
    debtor_bic: str | None = Field(
        default=None, max_length=11, pattern=r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$"
    )
    notes: str | None = None

    _not_null = field_validator("debtor_name")(refuse_null)


class DocumentInfo(BaseModel):
    filename: str
    size_bytes: int
    uploaded_at: str


class MandateResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    party_id: int
    mandate_reference: str
    creditor_id: str
    debtor_name: str
    debtor_iban: str
    debtor_bic: str | None
    mandate_type: str
    signature_method: str
    status: str
    signed_at: date
    document_path: str | None
    document_info: DocumentInfo | None = None
    cancelled_at: datetime | None
    notes: str | None
    is_active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


# --- Remittance schemas ---


class RemittanceCreate(BaseModel):
    model_config = {"extra": "forbid"}

    receipt_ids: list[int] = Field(min_length=1)
    due_date: date
    notes: str | None = None


class ReturnEntry(BaseModel):
    """One line of a bank's return file.

    The endpoint used to check only that the body was a list and then call
    `.get` on each element, so an array of plain receipt numbers — the obvious
    guess for "return data", and what a bank's own export most resembles — came
    back as a 500 with nothing naming the problem (#396). Declaring the entry
    turns that into a 422 pointing at the offending index, and documents the
    shape in the OpenAPI schema, which is where anyone scripting against it
    would look.
    """

    receipt_number: Annotated[str, NonBlank(50)]
    reason: str | None = Field(default=None, max_length=255)


class RemittanceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    remittance_number: str
    remittance_type: str
    status: str
    emission_date: date
    due_date: date
    total_amount: Decimal
    receipt_count: int
    sepa_file_path: str | None
    creditor_name: str
    creditor_iban: str
    creditor_bic: str | None
    creditor_id: str
    notes: str | None
    created_by: int | None
    is_active: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class BatchReceiptResponse(ReceiptResponse):
    """A receipt as one line of a batch, with what the batch did with it.

    `status` is the receipt's status now, which is the question the admin has —
    a returned direct debit that has been re-emitted reads `pending`, not
    `returned`. `amount_sent` is what the batch carried, which can differ from
    `total_amount` once the receipt has been reissued at another figure.
    """

    amount_sent: Decimal | None = None
    released_at: datetime | None = None
    release_reason: str | None = None


class RemittanceDetailResponse(RemittanceResponse):
    """Extended response with receipt list."""

    receipts: list[BatchReceiptResponse] = []


# --- Payment Provider schemas ---


class PaymentProviderCreate(BaseModel):
    model_config = {"extra": "forbid"}

    provider_type: Annotated[str, NonBlank(50)]
    display_name: Annotated[str, NonBlank(255)]
    status: str = Field(default="disabled", pattern=r"^(active|test|disabled)$")
    config: dict = Field(default_factory=dict)
    is_default: bool = False


class PaymentProviderUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    display_name: Annotated[str, NonBlank(255)] | None = None
    status: str | None = Field(default=None, pattern=r"^(active|test|disabled)$")
    config: dict | None = None
    is_default: bool | None = None

    _not_null = field_validator("display_name", "is_default")(refuse_null)


class PaymentProviderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    provider_type: str
    display_name: str
    status: str
    config: dict
    is_default: bool
    created_at: datetime | None = None
    updated_at: datetime | None = None


class WebhookEventResponse(BaseModel):
    """A recorded payment notification, without its payload.

    The payload is what the gateway sent — card holder, email, amounts — and an
    administrator asking "what failed?" needs the outcome and the reason, not a
    copy of the member's data on another screen.
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    provider_type: str
    external_event_id: str
    event_type: str
    status: str
    error_message: str | None = None
    receipt_id: int | None = None
    receipt_number: str | None = None
    created_at: datetime | None = None
    processed_at: datetime | None = None


# --- Billing Run schemas (recurring billing) ---


class RunNowRequest(BaseModel):
    """Admin manual trigger. Omit `frequency` to run every due frequency."""

    frequency: str | None = Field(
        default=None, pattern=r"^(monthly|quarterly|annual)$"
    )


class BillingRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    frequency: str
    period_start: date
    period_end: date
    triggered_by: str
    triggered_by_user_id: int | None = None
    status: str
    receipts_generated: int
    errors: list[dict] = []
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class ReceiptReminderResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    receipt_id: int
    reminder_number: int
    channel: str
    status: str
    to_email: str | None = None
    triggered_by: str
    triggered_by_user_id: int | None = None
    error: str | None = None
    sent_at: datetime | None = None
    created_at: datetime | None = None


# --- Membership plan purchase schemas ---


class MembershipPurchaseRequest(BaseModel):
    membership_type_id: int


class DonationOptionsResponse(BaseModel):
    """What the member-facing donate page may offer.

    ``message`` is the organisation's own reason to give and is null until an
    administrator writes one, which the page has to render around rather than
    print an empty heading for. ``suggested_amounts`` is derived from
    ``min_amount`` rather than configured, so it is served rather than rebuilt
    in the browser: one definition of the ladder, on the side that also refuses
    an amount outside it.
    """

    message: str | None = None
    min_amount: int
    max_amount: int
    suggested_amounts: list[int]


class DonationRequest(BaseModel):
    """How much the member has chosen to give.

    Bounded loosely here and exactly in the service: this refuses a negative or
    absurd number without the database, and the configured minimum and maximum
    decide the rest, because they are what an administrator set and can change
    while this page is open. Two decimal places, like every other amount the
    product stores.
    """

    amount: Decimal = Field(gt=0, le=1_000_000, decimal_places=2)


class DonationResponse(BaseModel):
    """The receipt now waiting to be paid at the gateway.

    ``receipt_id`` is what the portal hands to the Stripe or Redsys checkout
    endpoint that already exists, exactly as a membership purchase does.
    """

    receipt_id: int
    receipt_number: str
    receipt_status: str
    total_amount: Decimal
    due_date: date | None = None


class MembershipPurchaseQuote(BaseModel):
    """What buying a plan costs today, before and after tax.

    ``total_amount`` is the figure to show a member. The stored plan price is a
    base amount and VAT is only added when the receipt is raised, so a portal
    quoting ``base_amount`` alone would show a number the receipt contradicts —
    the tax is computed here, by the same code that raises the receipt, rather
    than reconstructed in the browser from a rate it has no reliable way to read.

    ``months_charged`` / ``months_in_period`` are the prorated fraction of the
    calendar period being paid for, and are null for a ``one_time`` plan, which
    has no period. They are what lets the portal warn that an annual plan bought
    in December is a month of cover, not a year.
    """

    membership_type_id: int
    membership_type_name: str
    billing_frequency: str
    full_price: Decimal
    base_amount: Decimal
    vat_rate: Decimal
    vat_amount: Decimal
    total_amount: Decimal
    is_prorated: bool
    period_start: date | None = None
    period_end: date | None = None
    months_charged: int | None = None
    months_in_period: int | None = None


class MembershipPurchaseResponse(MembershipPurchaseQuote):
    """The quote that was charged, plus the receipt now waiting to be paid.

    ``receipt_id`` is what the portal hands to the existing Stripe or Redsys
    checkout endpoint. The member's plan does not change until that receipt is
    paid.
    """

    receipt_id: int
    receipt_number: str
    receipt_status: str
    due_date: date | None = None
