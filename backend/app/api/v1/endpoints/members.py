"""Member endpoints."""

from datetime import date

from pydantic import BaseModel, Field
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload, object_session

from app.core.authorization import require_any_permission, require_permission, user_has
from app.core.clock import org_today
from app.core.config import settings
from app.api.v1.endpoints.auth import _verification_url
from app.core.email import (
    TRANSIENT_FAILURES,
    mail_about,
    send_registration_approved_email,
    send_registration_rejected_email,
    send_verification_email,
)
from app.core.pagination import paginate
from app.db.session import get_db
from app.domains.audit.models import AuditLog
from app.domains.auth.models import User
from app.domains.auth.schemas import InvitationIssued
from app.domains.auth.service import confirm_email_without_token, resend_verification
from app.domains.mailing.mailing_config import mailing_enabled
from app.domains.organizations.service import org_locale
from app.domains.members.guardian import (
    GuardianError,
    create_guardian_person,
    guardian_phone,
    member_mail_address,
    update_guardian_person,
    validate_guardian,
)
from app.domains.members.models import Member
from app.domains.members.schemas import (
    ApprovalNotification,
    GuardianAssign,
    GuardianDetailResponse,
    GuardianResponse,
    GuardianUpdate,
    MemberApprovalResponse,
    MemberCreate,
    MemberRegistrationApproval,
    MemberRegistrationRejection,
    MemberResponse,
    MemberSelfUpdate,
    MemberStatusChange,
    MemberUpdate,
    MemberVerificationResend,
    PersonResponse,
)
from app.core.csv_export import stream_csv
from app.domains.member_card.schemas import AssignNumbersResponse
from app.domains.persons.service import MailAddressInUse
from app.domains.members.service import (
    EmailNotVerified,
    approve_registration,
    assign_missing_member_numbers,
    build_members_query,
    change_member_email,
    change_member_status,
    create_member,
    is_minor_by_dob,
    reject_registration,
)
from app.domains.persons.gender import require_offered_gender
from app.domains.persons.models import Contact, ContactType, Person

router = APIRouter(prefix="/members", tags=["members"])

SELF_EDITABLE_FIELDS = frozenset(MemberSelfUpdate.model_fields)


def _guardian_refused(error: GuardianError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail={"code": error.code, "message": str(error)},
    )


def _to_response(member: Member, today: date | None = None) -> MemberResponse:
    """``today`` is the club's date; a list passes it to read it once."""
    today = today or org_today(object_session(member))
    guardian = None
    if member.guardian:
        guardian = GuardianResponse.model_validate(member.guardian)

    return MemberResponse(
        id=member.id,
        party_id=member.party_id,
        person=PersonResponse.model_validate(member.person),
        membership_type_id=member.membership_type_id,
        membership_type_name=(
            member.membership_type.name if member.membership_type else None
        ),
        membership_reverted_from_id=member.membership_reverted_from_id,
        membership_reverted_from_name=(
            member.membership_reverted_from.name
            if member.membership_reverted_from
            else None
        ),
        membership_reverted_at=member.membership_reverted_at,
        member_number=member.member_number,
        status=member.status,
        status_reason=member.status_reason,
        joined_at=member.joined_at,
        is_minor=is_minor_by_dob(member.person.date_of_birth, today),
        guardian=guardian,
        internal_notes=member.internal_notes,
        # Rows predating the column's default carry NULL; the response says
        # None rather than inventing a preference the member never expressed.
        communication_preferences=member.communication_preferences,
        # None when the member has no login at all (admin-created), as against
        # False for one who has an account and has not confirmed the address.
        has_account=member.user is not None,
        email_verified=(
            bool(member.user.email_verified) if member.user else None
        ),
        is_active=member.is_active,
        created_at=member.created_at,
    )


@router.get("/")
def list_members(
    page: int = Query(1, ge=1),
    per_page: int = Query(20, ge=1, le=100),
    search: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    group_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.read")),
):
    query = build_members_query(
        db, search=search, status=status_filter, group_id=group_id
    )
    items, meta = paginate(query, page, per_page)
    today = org_today(db)

    return {
        "meta": meta.model_dump(),
        "items": [_to_response(m, today) for m in items],
    }


_MEMBERS_CSV_HEADERS = [
    "id",
    "member_number",
    "first_name",
    "last_name",
    "email",
    "status",
    "membership_type",
    "group",
    "joined_at",
    "expires_at",
    "is_minor",
]


def _member_csv_row(member: Member, today: date) -> list:
    person = member.person
    mt = member.membership_type
    return [
        member.id,
        member.member_number,
        person.first_name if person else None,
        person.last_name if person else None,
        person.email if person else None,
        member.status,
        mt.name if mt else None,
        mt.group.name if mt and mt.group else None,
        member.joined_at,
        member.expires_at,
        is_minor_by_dob(person.date_of_birth if person else None, today),
    ]


@router.get("/export.csv")
def export_members_csv(
    search: str | None = None,
    status_filter: str | None = Query(None, alias="status"),
    group_id: int | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.read")),
):
    """Export members as CSV, honouring the same filters as the list endpoint."""
    query = build_members_query(
        db, search=search, status=status_filter, group_id=group_id
    )
    today = org_today(db)
    rows = (_member_csv_row(m, today) for m in query.yield_per(500))
    return stream_csv(_MEMBERS_CSV_HEADERS, rows, "members.csv")


@router.get("/{member_id}", response_model=MemberResponse)
def get_member(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_permission("members.read", "self.profile.read")),
):
    member = (
        db.query(Member)
        .options(joinedload(Member.person), joinedload(Member.membership_type), joinedload(Member.guardian))
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    # Members can only view themselves
    if not user_has(current_user, "members.read"):
        own_member = (
            db.query(Member).filter(Member.party_id == current_user.party_id).first()
        )
        if not own_member or own_member.id != member_id:
            raise HTTPException(status_code=403, detail="Insufficient permissions")

    return _to_response(member)


@router.post("/", response_model=MemberResponse, status_code=status.HTTP_201_CREATED)
def create_member_endpoint(
    data: MemberCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.write")),
):
    require_offered_gender(db, data.gender)
    if data.guardian_party_id is not None:
        try:
            validate_guardian(
                db,
                guardian_party_id=data.guardian_party_id,
                member_date_of_birth=data.date_of_birth,
            )
        except GuardianError as e:
            raise _guardian_refused(e)
    member = create_member(
        db,
        first_name=data.first_name,
        last_name=data.last_name,
        email=data.email,
        date_of_birth=data.date_of_birth,
        gender=data.gender,
        national_id=data.national_id,
        membership_type_id=data.membership_type_id,
        guardian_party_id=data.guardian_party_id,
        internal_notes=data.internal_notes,
    )
    db.commit()
    db.refresh(member)
    # Reload with relationships
    member = (
        db.query(Member)
        .options(joinedload(Member.person), joinedload(Member.membership_type), joinedload(Member.guardian))
        .filter(Member.id == member.id)
        .first()
    )
    return _to_response(member)


@router.post("/assign-numbers", response_model=AssignNumbersResponse)
def assign_numbers(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.write")),
):
    """Assign a member number to every member without one, in id order."""
    assigned = assign_missing_member_numbers(db)
    db.commit()
    return AssignNumbersResponse(assigned=assigned)


@router.put("/{member_id}", response_model=MemberResponse)
def update_member(
    member_id: int,
    data: MemberUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_permission("members.write", "self.profile.write")),
):
    member = (
        db.query(Member)
        .options(joinedload(Member.person), joinedload(Member.membership_type), joinedload(Member.guardian))
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    # Members can only edit themselves, and only the self-serviceable fields.
    is_staff = user_has(current_user, "members.write")
    if not is_staff:
        own_member = (
            db.query(Member).filter(Member.party_id == current_user.party_id).first()
        )
        if not own_member or own_member.id != member_id:
            raise HTTPException(status_code=403, detail="Insufficient permissions")

        staff_only = set(data.model_dump(exclude_unset=True)) - SELF_EDITABLE_FIELDS
        if staff_only:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Not editable on your own record: "
                    + ", ".join(sorted(staff_only))
                ),
            )

    update_data = data.model_dump(exclude_unset=True)

    if "gender" in update_data:
        require_offered_gender(db, update_data["gender"], member.person.gender)

    # The mailing address is a contact row with a trigger behind it, not a
    # column on the Person, so it cannot go through the loops below. Open to
    # the member since #473, with ``self_service`` carrying the one restriction
    # that remains; the rule and its reason are in ``persons.service``.
    if "email" in update_data:
        try:
            change_member_email(
                db, member, update_data.pop("email"), self_service=not is_staff
            )
        except MailAddressInUse as e:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    # Person fields
    person_fields = {
        "first_name", "last_name", "date_of_birth", "gender", "national_id"
    }
    for field in person_fields:
        if field in update_data:
            setattr(member.person, field, update_data.pop(field))

    # Recalculate is_minor if date_of_birth changed
    if "date_of_birth" in data.model_fields_set:
        member.is_minor = is_minor_by_dob(member.person.date_of_birth, org_today(db))

    if update_data.get("guardian_party_id") is not None:
        try:
            validate_guardian(
                db,
                guardian_party_id=update_data["guardian_party_id"],
                member_date_of_birth=member.person.date_of_birth,
                member_party_id=member.party_id,
            )
        except GuardianError as e:
            raise _guardian_refused(e)

    # Member fields
    for key, value in update_data.items():
        setattr(member, key, value)

    db.commit()
    db.refresh(member)
    return _to_response(member)


@router.put("/{member_id}/status", response_model=MemberResponse)
def change_status(
    member_id: int,
    data: MemberStatusChange,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.write")),
):
    member = (
        db.query(Member)
        .options(joinedload(Member.person), joinedload(Member.membership_type), joinedload(Member.guardian))
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    try:
        member = change_member_status(db, member, data.status, data.reason)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    db.commit()
    db.refresh(member)
    return _to_response(member)


def _load_member_for_review(db: Session, member_id: int) -> Member:
    member = (
        db.query(Member)
        .options(
            joinedload(Member.person),
            joinedload(Member.membership_type),
            joinedload(Member.guardian),
            joinedload(Member.user),
        )
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    return member


@router.get("/{member_id}/guardian", response_model=GuardianDetailResponse | None)
def get_member_guardian(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.read")),
):
    member = _load_member_for_review(db, member_id)
    person = member.guardian
    if person is None:
        return None
    return GuardianDetailResponse(
        id=person.party_id,
        first_name=person.first_name,
        last_name=person.last_name,
        email=person.email,
        national_id=person.national_id,
        phone=guardian_phone(db, person.party_id),
    )


@router.put("/{member_id}/guardian", response_model=MemberResponse)
def assign_member_guardian(
    member_id: int,
    data: GuardianAssign,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.write")),
):
    """Set or replace a minor's guardian, from a person on record or a new one."""
    member = _load_member_for_review(db, member_id)
    try:
        validate_guardian(
            db,
            guardian_party_id=data.party_id,
            member_date_of_birth=member.person.date_of_birth,
            member_party_id=member.party_id,
        )
        party_id = data.party_id
        if data.person is not None:
            party_id = create_guardian_person(db, **data.person.model_dump()).party_id
    except GuardianError as e:
        raise _guardian_refused(e)
    member.guardian_party_id = party_id
    db.commit()
    db.refresh(member)
    return _to_response(member)


@router.patch("/{member_id}/guardian", response_model=MemberResponse)
def update_member_guardian(
    member_id: int,
    data: GuardianUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.write")),
):
    """Correct the guardian's name, national id, email or phone."""
    member = _load_member_for_review(db, member_id)
    if member.guardian is None:
        raise HTTPException(status_code=404, detail="Member has no guardian")
    try:
        update_guardian_person(db, member.guardian, data.model_dump(exclude_unset=True))
    except GuardianError as e:
        raise _guardian_refused(e)
    db.commit()
    db.refresh(member)
    return _to_response(member)


@router.delete("/{member_id}/guardian", response_model=MemberResponse)
def remove_member_guardian(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.write")),
):
    """Unlink the guardian. Their record stays: it may serve a sibling."""
    member = _load_member_for_review(db, member_id)
    member.guardian_party_id = None
    db.commit()
    db.refresh(member)
    return _to_response(member)


@router.post("/{member_id}/confirm-email", response_model=MemberResponse)
def confirm_member_email(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("users.write")),
):
    """Confirm a member's address on an administrator's word (#231).

    Sign-in requires a confirmed address and the only self-service route to one
    is a link sent by email, so a member who registers before the club has a
    working mail provider can never sign in — and until this endpoint, nothing
    in the product could unstick them. ``/auth/resend-verification`` goes
    through the same broken transport, and ``/users/{id}/lock`` and
    ``/members/{id}/approve`` act on state that is already right: the account is
    not locked, and the member is already approved. The remedies were
    a working transport or editing the database by hand.

    Gated on ``users.write`` rather than ``members.write``: this is an account
    credential, not a membership detail, and an administrator who can confirm
    any address can confirm one they control. The audit row says the address was
    confirmed by an admin rather than by its owner, so the two are
    distinguishable afterwards — that difference is the whole reason to record
    it.

    Idempotent: confirming an already-confirmed address changes nothing and
    writes no audit row.
    """
    member = (
        db.query(Member)
        .options(
            joinedload(Member.person),
            joinedload(Member.membership_type),
            joinedload(Member.guardian),
            joinedload(Member.user),
        )
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    if member.user is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This member has no account to confirm",
        )

    if confirm_email_without_token(db, member.user):
        db.add(
            AuditLog(
                table_name="users",
                record_id=member.user.id,
                action="update",
                user_id=current_user.id,
                new_values={"email_verified": True, "confirmed_by": "admin"},
                changed_fields=["email_verified"],
            )
        )

    db.commit()
    db.refresh(member)
    return _to_response(member)


@router.post(
    "/{member_id}/invitation",
    response_model=InvitationIssued,
    status_code=status.HTTP_201_CREATED,
)
def invite_member(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("users.write")),
):
    """Offer an account to a member who has none (#700).

    ``users.write`` rather than ``members.write``, for the reason
    ``confirm-email`` and ``resend-verification`` above are gated the same way:
    this creates a way into the instance, which is an account decision, not an
    edit to the member's details.

    The invitation always carries the member role and takes no role parameter,
    so this control cannot be used to grant staff access; ``/users/invitations``
    is where that is done, with the assignment-refusal guards attached.
    """
    from app.api.v1.endpoints.invitations import _issue_and_deliver
    from app.domains.auth.invitations import (
        AddressHasVerifiedAccount,
        InvitationAlreadyPending,
        MemberHasAccount,
        MemberHasNoAddress,
        invite_existing_member,
    )

    member = (
        db.query(Member)
        .options(joinedload(Member.person), joinedload(Member.user))
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")

    try:
        invitation, token = invite_existing_member(db, member, caller=current_user)
    except MemberHasAccount:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "member_has_account"},
        )
    except MemberHasNoAddress:
        # 422 rather than 409: nothing conflicts, the member simply has no
        # address to send to. The remedy is on the member, which is what the
        # code lets the page say (#666).
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={"code": "member_has_no_address"},
        )
    except AddressHasVerifiedAccount as e:
        # Somebody else's account already holds this address. Same code the
        # invitations endpoint answers, so the UI maps one vocabulary.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "address_has_account", "email": str(e)},
        )
    except InvitationAlreadyPending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "invitation_pending"},
        )

    result = _issue_and_deliver(db, invitation, token)
    db.commit()
    return result


@router.post(
    "/{member_id}/resend-verification", response_model=MemberVerificationResend
)
def resend_member_verification(
    member_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("users.write")),
):
    """Send the member a fresh confirmation link on the administrator's behalf (#653).

    The missing half of #643's refusal: approving an unconfirmed registration
    is refused with "ask them to use the confirmation link", and the only
    remedy beside that refusal was ``confirm-email``, which asserts the address
    on the administrator's own authority — the exact thing the refusal exists
    to prevent. This is the way to *ask* instead of assert.

    ``/auth/resend-verification`` is deliberately not reused. It is built for
    an anonymous caller: throttled per address and generic in its answer so it
    never reveals whether an account exists. This caller already knows the
    member, so the refusals are honest codes and the answer says whether the
    mail actually went out (#40). Gated on ``users.write`` like its confirm
    sibling, because the address is an account credential. The token never
    reaches the caller: an administrator who wants to stand in for the mailbox
    has ``confirm-email``, which is audited as exactly that.
    """
    member = (
        db.query(Member)
        .options(joinedload(Member.user))
        .filter(Member.id == member_id)
        .first()
    )
    if not member:
        raise HTTPException(status_code=404, detail="Member not found")
    if member.user is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "member_has_no_account"},
        )
    if member.user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "email_already_confirmed"},
        )
    if member.user.is_locked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "account_locked"},
        )
    if not mailing_enabled(db):
        # The state #231 was filed about: nothing to send through. The UI
        # points at the confirm action instead; a dev-mode token is never
        # handed to an administrator.
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"code": "mail_not_configured"},
        )

    result = resend_verification(db, member.user.email)
    if result is None:
        # The service re-checks the lock and the confirmation; reaching this
        # means the account changed under us mid-request.
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "email_already_confirmed"},
        )
    user, token = result
    locale = org_locale(db)
    sent = send_verification_email(
        user.email,
        user.person.first_name,
        _verification_url(token, locale),
        locale=locale,
    )
    # The reissue invalidates the previous link, so it is a credential change
    # with an actor, like its confirm sibling — distinguishable afterwards
    # from the member requesting one themselves, which writes no row.
    db.add(
        AuditLog(
            table_name="users",
            record_id=user.id,
            action="update",
            user_id=current_user.id,
            new_values={"verification_link_resent_by": "admin", "emailed": sent},
            changed_fields=["verification_token"],
        )
    )
    db.commit()
    return MemberVerificationResend(sent=sent)


# How the approval mail names a provider; matches the sign-in page's buttons.
_SSO_PROVIDER_NAMES = {"google": "Google", "apple": "Apple"}


@router.post("/{member_id}/approve", response_model=MemberApprovalResponse)
def approve_member_registration(
    member_id: int,
    data: MemberRegistrationApproval | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.approve")),
):
    """Approve a pending self-registration, optionally moving it to another tier.

    The body is optional so callers that predate the tier choice keep working:
    no body approves onto the free default the sign-up already assigned.
    """
    member = _load_member_for_review(db, member_id)

    try:
        member = approve_registration(
            db, member, data.membership_type_id if data else None
        )
    # Before the generic handler below, which it subclasses. 403 rather than
    # 400: the request was well formed and the caller was entitled to make it,
    # the account is simply not approvable yet (#643).
    except EmailNotVerified as e:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    db.commit()
    db.refresh(member)

    # After the commit, and never able to undo it: approving is the durable
    # act, telling the applicant is not. What happened to the mail is returned
    # so the admin is not shown a success that only half happened (#332).
    if member.person and member.person.email:
        user = member.user
        mail = {
            "to": member.person.email,
            "first_name": member.person.first_name,
            "member_number": member.member_number or "",
            "login_url": f"{settings.FRONTEND_URL}/{settings.DEFAULT_LOCALE}/login",
            "sso_providers": sorted(
                _SSO_PROVIDER_NAMES[i.provider] for i in (user.identities if user else [])
            ),
            "has_password": bool(user and user.password_hash),
        }
        result = send_registration_approved_email(
            mail["to"], mail["first_name"], mail["member_number"], mail["login_url"],
            sso_providers=mail["sso_providers"], has_password=mail["has_password"],
        )
        # Sent inline so the admin hears what happened; only a failure that may
        # clear up on its own is handed to later attempts (#449).
        retrying = False
        if result.failure in TRANSIENT_FAILURES:
            from app.tasks.email_tasks import (
                queue_email_retry,
                retry_registration_approved_email_task,
            )
            retrying = queue_email_retry(retry_registration_approved_email_task, **mail)
        notification = ApprovalNotification(
            status=result.outcome.value,
            reason=result.failure.value if result.failure else None,
            retrying=retrying,
        )
    else:
        notification = ApprovalNotification(status="no_email")

    return MemberApprovalResponse(member=_to_response(member), notification=notification)


@router.post("/{member_id}/reject", response_model=MemberResponse)
def reject_member_registration(
    member_id: int,
    data: MemberRegistrationRejection,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("members.approve")),
):
    member = _load_member_for_review(db, member_id)
    email = member_mail_address(db, member)
    first_name = member.person.first_name if member.person else ""

    try:
        member = reject_registration(db, member, data.reason, actor=current_user)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    db.commit()
    db.refresh(member)

    if email:
        with mail_about(member.id):
            result = send_registration_rejected_email(email, first_name, data.reason)
        if result.failure in TRANSIENT_FAILURES:
            from app.tasks.email_tasks import (
                queue_email_retry,
                retry_registration_rejected_email_task,
            )
            queue_email_retry(
                retry_registration_rejected_email_task,
                to=email, first_name=first_name, reason=data.reason,
                about_member_id=member.id,
            )

    return _to_response(member)


# --- Member self-service profile ---


class ProfileUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    gender: str | None = Field(default=None, max_length=20)
    phone: str | None = Field(default=None, max_length=50)


class ProfileResponse(BaseModel):
    gender: str | None = None
    phone: str | None = None


@router.get("/me/profile", response_model=ProfileResponse)
def get_my_profile(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("self.profile.read")),
):
    """Get the current member's editable profile fields."""
    person = current_user.person
    mobile_type = db.query(ContactType).filter(ContactType.code == "phone_mobile").first()
    phone = None
    if mobile_type:
        contact = (
            db.query(Contact)
            .filter(
                Contact.party_id == person.party_id,
                Contact.contact_type_id == mobile_type.id,
            )
            .first()
        )
        if contact:
            phone = contact.value
    return ProfileResponse(gender=person.gender, phone=phone)


@router.put("/me/profile", response_model=ProfileResponse)
def update_my_profile(
    data: ProfileUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("self.profile.write")),
):
    """Update the current member's profile (gender, phone)."""
    person = current_user.person
    update_data = data.model_dump(exclude_unset=True)

    if "gender" in update_data:
        require_offered_gender(db, update_data["gender"], person.gender)
        person.gender = update_data["gender"]

    if "phone" in update_data:
        mobile_type = db.query(ContactType).filter(ContactType.code == "phone_mobile").first()
        if mobile_type:
            contact = (
                db.query(Contact)
                .filter(
                    Contact.party_id == person.party_id,
                    Contact.contact_type_id == mobile_type.id,
                )
                .first()
            )
            if update_data["phone"]:
                if contact:
                    contact.value = update_data["phone"]
                else:
                    db.add(Contact(
                        party_id=person.party_id,
                        contact_type_id=mobile_type.id,
                        value=update_data["phone"],
                        is_primary=True,
                    ))
            elif contact:
                db.delete(contact)

    db.commit()

    # Re-read for response
    phone_val = None
    mobile_type = db.query(ContactType).filter(ContactType.code == "phone_mobile").first()
    if mobile_type:
        c = db.query(Contact).filter(
            Contact.party_id == person.party_id,
            Contact.contact_type_id == mobile_type.id,
        ).first()
        if c:
            phone_val = c.value
    return ProfileResponse(gender=person.gender, phone=phone_val)


# --- Member payment method ---


class PaymentMethodUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    payment_method: str | None = Field(default=None, pattern=r"^(direct_debit|bank_transfer|cash|card)$")
    bank_iban: str | None = Field(default=None, max_length=34)
    bank_bic: str | None = Field(default=None, max_length=11)
    bank_holder_name: str | None = Field(default=None, max_length=255)


class PaymentMethodResponse(BaseModel):
    """The full IBAN is write-only. The response carries the masked form so the
    member can recognise the account on file; anything that sees the payload
    (browser devtools, a proxy log) sees no more than that."""

    payment_method: str | None = None
    bank_iban_masked: str | None = None
    bank_bic: str | None = None
    bank_holder_name: str | None = None
    mandate_status: str | None = None
    mandate_reference: str | None = None
    mandate_signed_at: str | None = None
    warnings: list[str] = []


def _mask_iban(iban: str | None) -> str | None:
    if not iban or len(iban) < 8:
        return iban
    return iban[:4] + " **** **** **** " + iban[-4:]


def _build_payment_response(person: Person, db: Session) -> PaymentMethodResponse:
    from app.domains.billing.models import SepaMandate

    warnings: list[str] = []

    # Mandate info
    member = person.member
    mandate_status = None
    mandate_reference = None
    mandate_signed_at = None
    if member:
        mandate = (
            db.query(SepaMandate)
            .filter(SepaMandate.party_id == member.party_id, SepaMandate.is_active.is_(True))
            .order_by(SepaMandate.created_at.desc(), SepaMandate.id.desc())
            .first()
        )
        if mandate:
            mandate_status = mandate.status
            mandate_reference = mandate.mandate_reference
            mandate_signed_at = str(mandate.signed_at) if mandate.signed_at else None
        else:
            mandate_status = "none"

    # Warnings
    if person.payment_method == "direct_debit":
        if not person.bank_iban:
            warnings.append("missing_iban")
        elif not _is_valid_iban_format(person.bank_iban):
            warnings.append("invalid_iban")
        if not person.bank_bic:
            warnings.append("missing_bic")
        if mandate_status != "active":
            warnings.append("no_active_mandate")

    return PaymentMethodResponse(
        payment_method=person.payment_method,
        bank_iban_masked=_mask_iban(person.bank_iban),
        bank_bic=person.bank_bic,
        bank_holder_name=person.bank_holder_name,
        mandate_status=mandate_status,
        mandate_reference=mandate_reference,
        mandate_signed_at=mandate_signed_at,
        warnings=warnings,
    )


def _is_valid_iban_format(iban: str) -> bool:
    import re
    return bool(re.match(r"^[A-Z]{2}\d{2}[A-Z0-9]{4,30}$", iban))


@router.get("/me/payment-method", response_model=PaymentMethodResponse)
def get_my_payment_method(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("self.billing.read")),
):
    """Get the current member's payment method and mandate info."""
    return _build_payment_response(current_user.person, db)


@router.put("/me/payment-method", response_model=PaymentMethodResponse)
def update_my_payment_method(
    data: PaymentMethodUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("self.billing.write")),
):
    """Update the current member's payment method."""
    person = current_user.person
    update_data = data.model_dump(exclude_unset=True)

    if "bank_iban" in update_data and update_data["bank_iban"]:
        update_data["bank_iban"] = update_data["bank_iban"].upper().replace(" ", "")

    for key, value in update_data.items():
        setattr(person, key, value)

    db.commit()
    db.refresh(person)
    return _build_payment_response(person, db)
