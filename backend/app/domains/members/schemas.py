"""Member and MembershipType schemas."""

from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AliasChoices, BaseModel, Field, field_validator, model_validator

from app.core.schema_types import Email, NonBlank, refuse_null
from app.domains.shared.enums import MemberStatus


# --- MembershipType ---


def check_age_range(min_age: int | None, max_age: int | None) -> None:
    if min_age is not None and max_age is not None and min_age > max_age:
        raise ValueError("The minimum age cannot be above the maximum age")


class MembershipTypeCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)]
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    description: str | None = Field(default=None, max_length=2000)
    group_id: int | None = None
    base_price: float = Field(default=0, ge=0)
    billing_frequency: str = "annual"
    # Off unless the admin asks for it: see the migration for why the default
    # is not "preserve today's behaviour" (#428 Part 2).
    issues_card: bool = False
    is_active: bool = True
    min_age: int | None = Field(default=None, ge=0, le=150)
    max_age: int | None = Field(default=None, ge=0, le=150)

    @model_validator(mode="after")
    def _age_range(self):
        check_age_range(self.min_age, self.max_age)
        return self


class MembershipTypeUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)] | None = None
    description: str | None = Field(default=None, max_length=2000)
    group_id: int | None = None
    base_price: float | None = Field(default=None, ge=0)
    billing_frequency: str | None = None
    issues_card: bool | None = None
    is_active: bool | None = None
    is_default: bool | None = None
    # null clears a limit. The range is checked against the stored values in
    # the endpoint, since a partial body may carry only one end.
    min_age: int | None = Field(default=None, ge=0, le=150)
    max_age: int | None = Field(default=None, ge=0, le=150)

    _not_null = field_validator("name", "issues_card", "is_active", "is_default")(refuse_null)


class MembershipTypeResponse(BaseModel):
    id: int
    name: str
    slug: str
    description: str | None = None
    group_id: int | None = None
    group_name: str | None = None
    base_price: float
    billing_frequency: str
    issues_card: bool = False
    min_age: int | None = None
    max_age: int | None = None
    is_active: bool
    is_default: bool = False
    created_at: datetime

    model_config = {"from_attributes": True}


# --- Member ---

class MemberCreate(BaseModel):
    model_config = {"extra": "forbid"}

    first_name: Annotated[str, NonBlank(100)]
    last_name: Annotated[str, NonBlank(100)]
    email: Email | None = None
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    national_id: str | None = Field(default=None, max_length=20)
    bank_iban: str | None = Field(default=None, max_length=34)
    bank_bic: str | None = Field(default=None, max_length=11)
    membership_type_id: int | None = None
    guardian_party_id: int | None = None
    internal_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("date_of_birth")
    @classmethod
    def validate_date_of_birth(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return v


class CommunicationPreferences(BaseModel):
    """Which channels a member agrees to hear from the club on.

    Only ``email`` is acted on today; ``sms`` and ``push`` are stored against
    the day those channels exist, which is why they are here rather than a lone
    boolean. The defaults match the column's own (``members/models.py``), so a
    body that sets one channel does not silently clear the others.

    Turning ``email`` off does not silence everything: it reaches the templates
    in the ``optional`` tier, not the account-access mails or the operational
    ones a club may be obliged to send. See
    ``app.domains.mailing.policy.honours_member_opt_out``.
    """

    email: bool = True
    sms: bool = False
    push: bool = False

    model_config = {"extra": "forbid"}


class MemberSelfUpdate(BaseModel):
    """The fields a member may write on their own record.

    ``email`` is **the mailing address**, and it is here since #473. It used to
    be excluded as identity, which was true while one address was both the
    address the club writes to and the address the account signs in with. The
    login address is now ``users.email`` alone and has no write path at all, so
    what is left on this record is a contact detail, and a member who mistyped
    it at registration can fix it without staff. What a self-service write may
    not do is take an address another party already receives mail at: the rule
    and the reason are in ``persons.service.change_person_email``.

    Deliberately still excludes ``membership_type_id`` (it sets the recurring
    fee and unlocks restricted activities), ``guardian_party_id`` and
    ``internal_notes`` (admin-only). ``MemberUpdate`` adds those back for
    callers holding ``members.write``.
    """

    model_config = {"extra": "forbid"}

    first_name: Annotated[str, NonBlank(100)] | None = None
    last_name: Annotated[str, NonBlank(100)] | None = None
    email: Email | None = None
    date_of_birth: date | None = None
    gender: str | None = Field(default=None, max_length=20)
    national_id: str | None = Field(default=None, max_length=20)
    bank_iban: str | None = Field(default=None, max_length=34)
    bank_bic: str | None = Field(default=None, max_length=11)
    # A member's own choice, so it belongs to the self-editable set rather than
    # to the staff-only fields ``MemberUpdate`` adds back.
    communication_preferences: CommunicationPreferences | None = None

    _names_not_null = field_validator("first_name", "last_name")(refuse_null)

    @field_validator("date_of_birth")
    @classmethod
    def validate_date_of_birth(cls, v: date | None) -> date | None:
        if v is not None and v > date.today():
            raise ValueError("Date of birth cannot be in the future")
        return v


class MemberUpdate(MemberSelfUpdate):
    membership_type_id: int | None = None
    guardian_party_id: int | None = None
    internal_notes: str | None = Field(default=None, max_length=2000)


def _blank_to_none(value):
    if isinstance(value, str):
        return value.strip() or None
    return value


class GuardianCreate(BaseModel):
    """A guardian the club does not hold a record of yet."""

    model_config = {"extra": "forbid"}

    first_name: Annotated[str, NonBlank(100)]
    last_name: Annotated[str, NonBlank(100)]
    national_id: str | None = Field(default=None, max_length=50)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=50)

    _blank = field_validator("national_id", "email", "phone", mode="before")(_blank_to_none)


class GuardianUpdate(BaseModel):
    """Partial correction of the guardian's own data; null clears a contact."""

    model_config = {"extra": "forbid"}

    first_name: Annotated[str, NonBlank(100)] | None = None
    last_name: Annotated[str, NonBlank(100)] | None = None
    national_id: str | None = Field(default=None, max_length=50)
    email: Email | None = None
    phone: str | None = Field(default=None, max_length=50)

    _names_not_null = field_validator("first_name", "last_name")(refuse_null)
    _blank = field_validator("national_id", "email", "phone", mode="before")(_blank_to_none)


class GuardianAssign(BaseModel):
    """Either a person already on record, or the data to create one."""

    model_config = {"extra": "forbid"}

    party_id: int | None = None
    person: GuardianCreate | None = None

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.party_id is None) == (self.person is None):
            raise ValueError("Send either party_id or person")
        return self


class MemberStatusChange(BaseModel):
    status: MemberStatus
    reason: str | None = Field(default=None, max_length=2000)


class MemberRegistrationApproval(BaseModel):
    """Optional body on approve: the tier the admin puts the applicant on.

    Omitted keeps the tier the sign-up landed on — the free default — so a
    caller that posts no body at all gets the behaviour it always had.
    """

    membership_type_id: int | None = None


class MemberRegistrationRejection(BaseModel):
    """Reason shown to the applicant when an admin rejects a self-registration."""

    reason: str | None = Field(default=None, max_length=2000)


class PersonResponse(BaseModel):
    # The API's person id is the party id (ADR 0003); equal to the old
    # persons.id for every row that predates the remodel.
    id: int = Field(validation_alias=AliasChoices("party_id", "id"))
    first_name: str
    last_name: str
    email: str | None = None
    date_of_birth: date | None = None
    gender: str | None = None
    national_id: str | None = None
    photo_url: str | None = None
    bank_iban: str | None = None
    bank_bic: str | None = None

    model_config = {"from_attributes": True}


class GuardianResponse(BaseModel):
    id: int = Field(validation_alias=AliasChoices("party_id", "id"))
    first_name: str
    last_name: str
    email: str | None = None

    model_config = {"from_attributes": True}


class GuardianDetailResponse(GuardianResponse):
    """The full record, for ``members.read``. ``GuardianResponse`` is what the
    member sees of their own guardian, and stays as narrow as it was."""

    national_id: str | None = None
    phone: str | None = None


class MemberResponse(BaseModel):
    id: int
    party_id: int
    person: PersonResponse
    membership_type_id: int | None = None
    membership_type_name: str | None = None
    # Set while a member is sitting on the free tier because a membership fee
    # went unpaid. Says which plan they lost and when, so the tier they hold and
    # the reason they hold it are answered by the same record.
    membership_reverted_from_id: int | None = None
    membership_reverted_from_name: str | None = None
    membership_reverted_at: datetime | None = None
    member_number: str | None = None
    status: str
    status_reason: str | None = None
    joined_at: date
    is_minor: bool = False
    guardian: GuardianResponse | None = None
    internal_notes: str | None = None
    communication_preferences: CommunicationPreferences | None = None
    # Whether the member's login has a confirmed address. None when they have no
    # login. Sign-in is refused until it is true, so an admin looking at an
    # "active" member who cannot get in needs to see it (#231).
    email_verified: bool | None = None
    # Stated rather than inferred. ``email_verified`` is None when no account
    # exists, but that is a side effect of how it is built, not a contract, and
    # a UI deciding "no account" from it would be guessing (#700).
    has_account: bool = False
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}


class ApprovalNotification(BaseModel):
    """Whether the approved applicant was told, and if not, why (#332).

    ``status`` is an ``EmailOutcome`` value, plus ``no_email`` for an applicant
    with no address on file. ``reason`` is an ``EmailFailure`` value, set only
    when ``status`` is ``failed``. ``retrying`` is set when that failure was
    transient and later attempts are queued (#449).
    """

    status: Literal["sent", "suppressed", "opted_out", "failed", "no_email"]
    reason: str | None = None
    retrying: bool = False


class MemberVerificationResend(BaseModel):
    """Resend's answer: whether the confirmation mail actually went out (#40)."""

    sent: bool


class MemberApprovalResponse(BaseModel):
    """Approve's answer: the member, and whether the approval mail went out.

    The approval commits before the mail is attempted, so ``member`` reflects a
    durable approval whatever ``notification`` says.
    """

    member: MemberResponse
    notification: ApprovalNotification


# --- Group ---

class GroupCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)]
    slug: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    description: str | None = Field(default=None, max_length=2000)
    is_billable: bool = True
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    icon: str | None = Field(default=None, max_length=50)


class GroupUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    name: Annotated[str, NonBlank(255)] | None = None
    description: str | None = Field(default=None, max_length=2000)
    is_billable: bool | None = None
    color: str | None = Field(default=None, pattern=r"^#[0-9a-fA-F]{6}$")
    icon: str | None = Field(default=None, max_length=50)
    is_active: bool | None = None

    _not_null = field_validator("name", "is_active", "is_billable")(refuse_null)


class GroupResponse(BaseModel):
    id: int
    name: str
    slug: str
    description: str | None = None
    is_billable: bool
    display_order: int
    color: str | None = None
    icon: str | None = None
    is_active: bool
    created_at: datetime

    model_config = {"from_attributes": True}
