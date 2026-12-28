"""FastAPI dependencies for authentication."""

from fastapi import Cookie, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.security.jwt import decode_access_token
from app.db.session import get_db
from app.domains.auth.models import User


def _subject_id(payload: dict) -> int | None:
    """The user id in a token's ``sub``, or None if it is not usable.

    A token can carry a valid signature and still be unusable: no ``sub`` at
    all, or one that is not numeric. Reading it as ``int(payload["sub"])`` turned
    those into a KeyError or ValueError escaping the dependency, so the caller
    got a 500 where the honest answer is 401 — an authentication failure
    reported as a server fault, and noise in any error budget watching 5xx.
    """
    sub = payload.get("sub")
    if sub is None:
        return None
    try:
        return int(sub)
    except (TypeError, ValueError):
        return None


def get_current_user(
    access_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> User:
    if not access_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
        )

    payload = decode_access_token(access_token)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    user_id = _subject_id(payload)
    if user_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )
    user = _usable_user(db, user_id, payload)

    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )

    return user


def _usable_user(db: Session, user_id: int, payload: dict) -> User | None:
    """The account a valid token may act as, or None.

    Both dependencies resolve the token through this one query so the rules
    cannot drift: `get_optional_user` once filtered on a different flag than the
    rest of the app and kept serving a locked account's files after every other
    route had shut it out (#254). A locked account is simply not found, and it
    needs no telling that it is locked: since the two switches collapsed into
    one, no route tells it, the login endpoint included.

    A token issued before ``sessions_valid_from`` is refused the same way. The
    signature and expiry only say the token was ours and is not yet stale; a
    password reset since then says every session that password opened is over.
    A token with no ``iat`` predates the claim and is treated as older than any
    reset.
    """
    user = (
        db.query(User)
        .filter(User.id == user_id, User.is_locked.is_(False))
        .first()
    )
    if user is None or user.sessions_valid_from is None:
        return user
    issued_at = payload.get("iat")
    if not isinstance(issued_at, (int, float)):
        return None
    if issued_at < user.sessions_valid_from.timestamp():
        return None
    return user


def require_approved_member(current_user: User = Depends(get_current_user)) -> User:
    """Block members whose registration is still awaiting admin approval.

    A pending member can authenticate and keep a session (so the portal can show
    them *why* they are blocked), but every feature router guarded by this
    dependency stays closed until an admin approves the registration.

    Only ``pending`` is blocked here. Suspended / cancelled / expired members are
    a separate lifecycle concern that the domain rules (activity eligibility,
    member card status, billing) already handle with far better errors than a
    blanket 403 — widening this gate would swallow those messages. Staff always
    pass, as does any user with no member record (staff accounts created
    directly).
    """
    # Imported here because app.core.authorization imports get_current_user from
    # this module.
    from app.core.authorization import is_staff, resolve_permissions

    if is_staff(resolve_permissions(current_user)):
        return current_user

    member = current_user.person.member if current_user.person else None
    if member is not None and member.status == "pending":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "pending_approval", "member_status": member.status},
        )

    return current_user


def require_consents_accepted(
    current_user: User = Depends(require_approved_member),
    db: Session = Depends(get_db),
) -> User:
    """Block members who still owe an answer to one of the club's required documents.

    Stacked on ``require_approved_member`` rather than beside it, so a member who
    is both pending approval and short of an acceptance is told about the
    approval first — the one they cannot act on themselves.

    What stays reachable is ruling 8.6: the member's own profile and the club's
    published documents. That exemption is not politeness. A member cannot give
    an informed acceptance to documents the gate stops them opening, and a club
    that publishes its statutes on a portal route would otherwise have the
    landing link to pages this dependency blocks. It is expressed by which
    routers carry this dependency in ``api/v1/api.py``, the same way the
    approval gate is.

    Staff pass, as does any user with no member record — a consent is the
    member's to give, and a staff account created directly has no member to give
    it. This mirrors ``require_approved_member`` deliberately: two gates that
    disagree about who is exempt would be a permission bypass waiting to be
    found.
    """
    from app.core.authorization import is_staff, resolve_permissions
    from app.domains.consents.service import (
        describe_outstanding,
        outstanding_required_documents,
    )

    if is_staff(resolve_permissions(current_user)):
        return current_user

    member = current_user.person.member if current_user.person else None
    if member is None:
        return current_user

    outstanding = outstanding_required_documents(db, member.id)
    if outstanding:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "consents_outstanding",
                "documents": describe_outstanding(outstanding),
            },
        )

    return current_user


def get_optional_user(
    access_token: str | None = Cookie(default=None),
    db: Session = Depends(get_db),
) -> User | None:
    if not access_token:
        return None

    payload = decode_access_token(access_token)
    if payload is None:
        return None

    user_id = _subject_id(payload)
    if user_id is None:
        return None
    return _usable_user(db, user_id, payload)
