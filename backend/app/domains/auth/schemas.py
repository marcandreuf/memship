"""Auth request/response schemas."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.core.schema_types import Email, NonBlank, refuse_null


class LoginRequest(BaseModel):
    email: Email
    password: str = Field(min_length=8)


class RegisterRequest(BaseModel):
    first_name: NonBlank(100)
    last_name: NonBlank(100)
    email: Email
    password: str = Field(min_length=8, max_length=128)


class VerifyEmailRequest(BaseModel):
    token: str


class ResendVerificationRequest(BaseModel):
    email: Email


class PasswordResetRequest(BaseModel):
    email: Email


class PasswordReset(BaseModel):
    token: str
    new_password: str = Field(min_length=8, max_length=128)


class RoleSummary(BaseModel):
    id: int
    slug: str
    name: str


class UserResponse(BaseModel):
    id: int
    email: str
    roles: list[RoleSummary] = []
    permissions: list[str] = []
    is_active: bool
    party_id: int
    first_name: str
    last_name: str
    member_id: int | None = None
    member_number: str | None = None
    gender: str | None = None
    photo_url: str | None = None
    email_verified: bool = False
    # Drives the portal's "awaiting approval" gate — None for staff accounts
    # that have no member record.
    member_status: str | None = None
    # Whether to offer this account the card at all: the instance flag *and*
    # their own type's switch (#428 Part 2). Resolved here, beside
    # `member_status`, because the portal already gates on member-derived facts
    # from this response and the alternative is the nav probing an endpoint that
    # answers 404 by design.
    has_member_card: bool = False
    # Session window, in seconds, and how far into it an active client renews.
    # Resolved here so the frontend never has to duplicate the arithmetic behind
    # ACCESS_TOKEN_EXPIRE_MINUTES / SESSION_REFRESH_PERCENT.
    session_expires_in: int = 0
    session_refresh_after: int = 0

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    message: str = "Login successful"


class SessionRefreshResponse(BaseModel):
    """What the renewed session is good for, so the client can reschedule."""

    expires_in: int
    refresh_after: int


class MessageResponse(BaseModel):
    message: str
    reset_token: str | None = None
    # Dev-mode escape hatch, mirroring reset_token: surfaced only when no email
    # transport is configured so local setups can complete the flow.
    verification_token: str | None = None


class SsoProvidersResponse(BaseModel):
    """Which SSO providers are configured on this install."""

    google: bool = False
    apple: bool = False


class RegisterResponse(BaseModel):
    """Registration no longer logs the user in — it reports what happens next."""

    message: str
    email: str
    member_status: str
    requires_approval: bool
    email_verified: bool = False
    verification_token: str | None = None


class PermissionRead(BaseModel):
    key: str
    domain: str
    action: str
    reserved: bool
    label_key: str
    description_key: str


class RoleRead(BaseModel):
    id: int
    slug: str
    name: str
    description: str | None = None
    is_system: bool
    permission_keys: list[str]
    assigned_user_count: int
    assignable: bool


class RoleCreate(BaseModel):
    name: NonBlank(100)
    description: str | None = None
    permission_keys: list[str] = []


class RoleUpdate(BaseModel):
    name: NonBlank(100) | None = None
    description: str | None = None
    permission_keys: list[str] | None = None

    _not_null = field_validator("name")(refuse_null)


class UserRolesUpdate(BaseModel):
    role_ids: list[int]


class UserActiveUpdate(BaseModel):
    is_active: bool


class UserListItem(BaseModel):
    id: int
    email: str
    first_name: str
    last_name: str
    is_active: bool
    roles: list[RoleSummary]


class InvitationCreate(BaseModel):
    """What an inviter supplies: an address and a role, and nothing else.

    No name and no password. The person accepting provides those, so no
    generated credential is ever transmitted and the member record carries the
    name they call themselves (#63, decision 3).
    """

    email: Email
    role_id: int


class AssignableRole(BaseModel):
    """A role the caller may confer, for the invitation form's picker.

    Deliberately not ``RoleRead``: this is served outside the ``custom_roles``
    gate, so it carries the two fields a picker needs and nothing about
    permissions or assignment counts.
    """

    id: int
    name: str


class InvitationRead(BaseModel):
    id: int
    email: str
    role_id: int
    role_name: str
    # Derived rather than stored: the row carries stamps, and "expired" is a
    # comparison against now that no column can hold correctly.
    status: Literal["pending", "accepted", "revoked", "expired"]
    expires_at: datetime
    created_at: datetime | None = None
    accepted_at: datetime | None = None
    revoked_at: datetime | None = None


class InvitationIssued(BaseModel):
    """The response to issuing or resending, carrying the one plaintext token.

    ``accept_url`` is always present, whether or not the mail went out. The
    invitation that matters most is the second super admin on a box installed
    an hour ago, which is precisely the install with no SMTP yet, so requiring
    email there would leave the shell as the only way to add an administrator
    (decision 4). ``emailed`` says which happened, so the UI can tell the truth
    instead of reporting a send that did not occur, which is the failure #40 was
    filed about.
    """

    invitation: InvitationRead
    accept_url: str
    emailed: bool


class InvitationPreview(BaseModel):
    """What the accept page may know before anyone authenticates.

    The address and the role name, so the page can say who the invitation is
    for. Nothing identifying the inviter, and nothing about any other
    invitation.
    """

    email: str
    role_name: str


class InvitationAccept(BaseModel):
    first_name: NonBlank(100)
    last_name: NonBlank(100)
    password: str = Field(min_length=8, max_length=128)
