"""Invitation endpoints: admin-side issuing, and the public accept pair (#63).

**A module of its own rather than more routes in ``roles.py``, and that is
decision 11 made structural.** When this was written, every route on the users
router there opened with a ``custom_roles`` feature gate, and an invitation
route beside them would have inherited it by habit or by a later router-level
dependency — removing the only in-app way to add a second super admin, the
exact single point of failure invitations exist to close. That flag has since
been retired, but the split keeps who-may-invite a question these routes answer
alone, never one inherited from role authoring.

``invitations_router`` carries the ``/users`` prefix, so the admin route is
``/users/invitations`` as designed; FastAPI is happy to have two routers share a
prefix, and the split is what keeps the gate question unambiguous.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.authorization import require_permission
from app.core.config import settings
from app.core.db_utils import get_or_404
from app.core.email import send_invitation_email
from app.db.session import get_db
from app.domains.auth import invitations as invitation_service
from app.domains.auth.invitations import (
    AddressHasVerifiedAccount,
    InvitationAlreadyPending,
    InvitationError,
)
from app.domains.auth.models import Invitation, Role, User
from app.domains.auth.roles import AssignmentRefused, is_assignable_by
from app.domains.auth.schemas import (
    AssignableRole,
    InvitationAccept,
    InvitationCreate,
    InvitationIssued,
    InvitationPreview,
    InvitationRead,
)
from app.domains.mailing.mailing_config import mailing_enabled
from app.domains.organizations.models import OrganizationSettings

invitations_router = APIRouter(prefix="/users", tags=["invitations"])
public_invitations_router = APIRouter(prefix="/auth/invitations", tags=["invitations"])

# One body for unknown, expired, revoked and accepted. The token is 32 random
# bytes so guessing is not a realistic attack, but distinguishing the four would
# still confirm an address was invited to anyone holding a stale link
# (decision 8).
_NO_SUCH_INVITATION = "Invitation not found"


def _accept_url(token: str, locale: str | None = None) -> str:
    base = (
        f"{settings.FRONTEND_URL.rstrip('/')}/"
        f"{locale or settings.DEFAULT_LOCALE}/invitation"
    )
    return f"{base}?token={token}"


def _org_locale(db: Session) -> str:
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    return (org.locale if org and org.locale else settings.DEFAULT_LOCALE) or "es"


def _to_read(invitation: Invitation) -> InvitationRead:
    return InvitationRead(
        id=invitation.id,
        email=invitation.email,
        role_id=invitation.role_id,
        role_name=invitation.role.name,
        status=_status_of(invitation),
        expires_at=invitation.expires_at,
        created_at=invitation.created_at,
        accepted_at=invitation.accepted_at,
        revoked_at=invitation.revoked_at,
    )


def _status_of(invitation: Invitation) -> str:
    """Accepted and revoked outrank expiry, because they are what happened.

    An invitation that was accepted and has since passed its expiry is
    accepted, not expired; the stamp is a fact and the expiry is only a window.
    """
    if invitation.accepted_at is not None:
        return "accepted"
    if invitation.revoked_at is not None:
        return "revoked"
    if invitation.expires_at <= invitation_service._now():
        return "expired"
    return "pending"


def _issue_and_deliver(
    db: Session, invitation: Invitation, token: str
) -> InvitationIssued:
    """Mail the invitation if email is configured, and report which happened."""
    locale = _org_locale(db)
    url = _accept_url(token, locale)
    emailed = False
    # ``mailing_enabled`` resolves the transport from the database or the
    # environment, which is the same answer the settings screen shows. Asked
    # before sending rather than inferred from the send's return value, so the
    # no-transport install is reported as "copy this link" and not as a failure.
    if mailing_enabled(db):
        emailed = send_invitation_email(
            invitation.email, invitation.role.name, url, locale
        )
    return InvitationIssued(
        invitation=_to_read(invitation), accept_url=url, emailed=emailed
    )


@invitations_router.get(
    "/invitations/assignable-roles", response_model=list[AssignableRole]
)
def assignable_roles(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("users.write")),
):
    """The roles this caller may invite someone into.

    Served here rather than taken from ``GET /roles``, and that is the rest of
    decision 11. That endpoint answers to ``roles.read`` and returns the full
    authoring view; this one answers to ``users.write`` with the two fields a
    picker needs, so issuing an invitation never depends on the role-authoring
    surface. (Originally the stronger reason was the ``custom_roles`` gate on
    ``GET /roles``, retired since.)

    Filtered by the same ``is_assignable_by`` the write path enforces, so the
    form cannot offer a role the POST would refuse.

    Declared above the ``/invitations/{invitation_id}`` routes: FastAPI matches
    in declaration order, and the literal segment has to win.
    """
    return [
        AssignableRole(id=role.id, name=role.name)
        for role in db.query(Role).order_by(Role.id).all()
        if is_assignable_by(role, current_user)
    ]


@invitations_router.get("/invitations", response_model=list[InvitationRead])
def list_invitations(
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users.write")),
):
    """Newest first, every state. The revoked and accepted rows are the record
    of who let whom in, so the screen that manages invitations shows them."""
    rows = db.query(Invitation).order_by(Invitation.id.desc()).all()
    return [_to_read(i) for i in rows]


@invitations_router.post(
    "/invitations", response_model=InvitationIssued, status_code=status.HTTP_201_CREATED
)
def create_invitation(
    data: InvitationCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_permission("users.write")),
):
    try:
        invitation, token = invitation_service.issue_invitation(
            db, email=data.email, role_id=data.role_id, caller=current_user
        )
    except AssignmentRefused as exc:
        # 403, not 400: the request was well formed and the caller may invite
        # people, just not into this role. Same code vocabulary as the roles
        # endpoint, so the UI maps one set of reasons for both paths.
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": exc.refusal.reason.value,
                "keys": sorted(exc.refusal.keys),
            },
        )
    # The lifecycle refusals below travel as structured codes too (#666), so
    # every message an administrator reads is chosen client-side in their
    # locale. The statuses are unchanged; only the detail shape moved.
    except AddressHasVerifiedAccount as e:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "address_has_account", "email": str(e)},
        )
    except InvitationAlreadyPending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "invitation_pending"},
        )
    except InvitationError:
        # Today the base class is raised for one thing only: a role_id that
        # matches no role, a race the picker cannot produce. A new refusal
        # subclass gets its own handler and code above, never this one.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "unknown_role"},
        )

    result = _issue_and_deliver(db, invitation, token)
    db.commit()
    return result


@invitations_router.post("/invitations/{invitation_id}/resend", response_model=InvitationIssued)
def resend_invitation(
    invitation_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users.write")),
):
    invitation = get_or_404(db, Invitation, invitation_id)
    if invitation.accepted_at is not None or invitation.revoked_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invitation_not_pending"},
        )
    token = invitation_service.resend_invitation(db, invitation)
    result = _issue_and_deliver(db, invitation, token)
    db.commit()
    return result


@invitations_router.delete("/invitations/{invitation_id}", response_model=InvitationRead)
def revoke_invitation(
    invitation_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_permission("users.write")),
):
    """Withdraw a pending invitation. The row stays, stamped."""
    invitation = get_or_404(db, Invitation, invitation_id)
    if invitation.accepted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={"code": "invitation_already_accepted"},
        )
    invitation_service.revoke_invitation(db, invitation)
    db.commit()
    db.refresh(invitation)
    return _to_read(invitation)


@public_invitations_router.get("/{token}", response_model=InvitationPreview)
def preview_invitation(token: str, db: Session = Depends(get_db)):
    """Unauthenticated: the accept page has to say who the invitation is for."""
    invitation = invitation_service.lookup_invitation(db, token)
    if invitation is None:
        raise HTTPException(status_code=404, detail=_NO_SUCH_INVITATION)
    return InvitationPreview(
        email=invitation.email, role_name=invitation.role.name
    )


@public_invitations_router.post("/{token}/accept", status_code=status.HTTP_201_CREATED)
def accept_invitation(
    token: str, data: InvitationAccept, db: Session = Depends(get_db)
):
    """Unauthenticated, and the only route that turns an invitation into a login.

    No session is established here. The invitee is sent to the login form with
    an address they now know works and a password they just chose, which keeps
    the one place that mints a session (``_set_session_cookie``) the only one.
    """
    user = invitation_service.accept_invitation(
        db,
        token,
        first_name=data.first_name,
        last_name=data.last_name,
        password=data.password,
    )
    if user is None:
        raise HTTPException(status_code=404, detail=_NO_SUCH_INVITATION)
    db.commit()
    return {"email": user.email}
