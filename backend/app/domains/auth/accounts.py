"""The one account switch.

``users.is_locked`` replaced ``users.is_active`` in #518. The product had two
switches for one concept: the lock had a name, a reason column and three
readers but nothing that could set it, and the deactivation flag had an endpoint
and no reason. The lock won because what an administrator does has a name and a
cause, and "active" is a state rather than an action.

This module holds the write, and only the write. Who may set the lock is not
decided here: the API endpoint refuses a super admin and a self-lock, and
``app.cli.lock_account`` deliberately refuses neither, because reaching it at
all means shell access to the host running the instance.
"""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.core.permissions import SUPER_ADMIN_SLUG
from app.domains.audit.models import AuditLog
from app.domains.auth.models import User


class ReasonRequired(ValueError):
    """Locking without saying why. The reason is the point of the lock."""


def is_super_admin(user: User) -> bool:
    """Whether this account owns the instance.

    Defined here rather than in ``auth.service``, where it used to live, because
    ``auth.service`` imports ``members.service`` and ``members.service`` now has
    to ask this question too: rejecting a self-registration locks the login, and
    it must not lock a super admin's. This module imports neither, so it is the
    one place all three can reach.
    """
    return any(role.slug == SUPER_ADMIN_SLUG for role in user.roles)


def apply_lock(
    db: Session,
    user: User,
    *,
    locked: bool,
    reason: str | None,
    actor: User | None,
) -> None:
    """Set or clear the lock, and record who did it.

    No session invalidation is needed and none is done. ``_usable_user``
    resolves every authenticated request through a query that filters the lock,
    so an open session stops working on its next request without the token
    having to be revoked (#254). ``sessions_valid_from`` exists for the
    different case where the credential itself changed.

    ``actor`` is ``None`` when the host CLI did it. ``audit_logs.user_id`` is
    nullable, and a NULL there is accurate: the operator on the host is not
    acting as any account of this instance.
    """
    if locked and not (reason or "").strip():
        raise ReasonRequired("a lock needs a reason")

    user.is_locked = locked
    if locked:
        user.locked_at = datetime.now(timezone.utc)
        user.locked_reason = reason.strip()
    else:
        user.locked_at = None
        user.locked_reason = None

    db.add(
        AuditLog(
            table_name="users",
            record_id=user.id,
            action="update",
            user_id=actor.id if actor else None,
            changed_fields=["+locked" if locked else "-locked"],
        )
    )
