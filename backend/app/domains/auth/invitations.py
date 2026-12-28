"""Invitations: the admin-driven way an account comes into existence (#63).

``auth.service.register_user`` is the only other production path that builds a
``User``, and it belongs to public self-registration. With
``public_registration`` off, which is what a private club wants, there was no
way to onboard a second administrator at all, so one super admin was a single
point of failure whose only documented mitigation was a shell on the box.

Two rules are deliberately *not* re-implemented here. Who may confer which role
is ``roles.assignment_refusal``, the same rules the roles screen already uses
to decide what it offers, so super admins invite super admins and an admin
cannot invite someone into permissions they do not hold or may not delegate. And what to
do about an address an abandoned sign-up is sitting on is
``persons.discard_unverified_account``, which the SSO callback and the sweep
already share. Both decisions were taken once; a second copy of either is how
#98 became #636.
"""

import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.schema_types import normalize_email
from app.core.security.password import hash_password
from app.domains.audit.models import AuditLog
from app.domains.auth.models import Invitation, Role, User, UserRoleAssignment
from app.domains.auth.roles import AssignmentRefused, assignment_refusal
from app.domains.auth.service import token_digest
from app.domains.persons.models import Party, Person
from app.domains.persons.service import (
    discard_unverified_account,
    set_primary_email_contact,
)

if TYPE_CHECKING:  # the runtime import stays inside the functions, below
    from app.domains.members.models import Member

# Neither existing TTL fits. An hour is for a live password-recovery attempt and
# a day assumes the person is at the keyboard; an invitation is a scheduling
# problem, and people are invited on a Friday. Resend covers whoever misses it.
INVITATION_TTL_DAYS = 7


class InvitationError(Exception):
    """Base for the refusals callers have to tell apart."""


class AddressHasVerifiedAccount(InvitationError):
    """The address already belongs to an account that proved it holds it.

    That person has a way in already, so what is being asked for is a *role*,
    which ``replace_user_roles`` grants with the guards this module reuses.
    Minting a second account would also be impossible to accept: ``users.email``
    is unique. Refused at the invite rather than left to fail on the index,
    because the admin needs to be told which account it is (decision 12).
    """


class InvitationAlreadyPending(InvitationError):
    """A live invitation to this address exists; resend or revoke it instead.

    Enforced underneath by the partial unique index
    ``uq_invitations_pending_email``, and raised here so the caller gets a
    refusal naming the choice rather than an IntegrityError.
    """


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _issue_token(invitation: Invitation) -> str:
    """Stamp a fresh single-use token and return the one plaintext copy.

    The row keeps only the digest, so this return value is the only readable
    form that will ever exist: it goes into the mail, or into the link the
    admin copies, and is then unrecoverable.
    """
    token = secrets.token_urlsafe(32)
    invitation.token_hash = token_digest(token)
    invitation.expires_at = _now() + timedelta(days=INVITATION_TTL_DAYS)
    return token


def issue_invitation(
    db: Session, *, email: str, role_id: int, caller: User
) -> tuple[Invitation, str]:
    """Create an invitation to ``role_id`` and return it with its token.

    Order matters. The role is checked against the caller before anything is
    written, so a refused invitation never deletes an account under decision 13.
    """
    role = db.query(Role).filter(Role.id == role_id).first()
    if role is None:
        raise InvitationError("Unknown role")
    refusal = assignment_refusal(role, caller)
    if refusal is not None:
        raise AssignmentRefused(refusal)

    address = normalize_email(email)

    existing_account = db.query(User).filter(User.email == address).first()
    if existing_account is not None:
        if existing_account.email_verified:
            raise AddressHasVerifiedAccount(address)
        # Nobody ever proved they hold this address, and an admin deliberately
        # inviting it is stronger evidence than an abandoned sign-up is
        # (decision 13). Same resolution SSO takes for the same collision.
        discard_unverified_account(
            db,
            existing_account,
            reason="unverified account replaced by an admin invitation",
        )

    live = (
        db.query(Invitation)
        .filter(
            Invitation.email == address,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
        .first()
    )
    if live is not None:
        raise InvitationAlreadyPending(address)

    invitation = Invitation(
        email=address,
        role_id=role.id,
        invited_by_user_id=caller.id,
    )
    token = _issue_token(invitation)
    db.add(invitation)
    db.flush()
    return invitation, token


class MemberHasAccount(InvitationError):
    """The member can already sign in, so there is nothing to invite them to."""


class MemberHasNoAddress(InvitationError):
    """No address on file, and an invitation is a link sent to one.

    Not a failure of this action so much as a fact about the member: an
    administrator may create one with nothing but a name
    (``members/service.py`` takes an optional email), and minors whose guardian
    holds the contact details are the ordinary case rather than the edge (#700).
    """


def invite_existing_member(db: Session, member, *, caller: User):
    """Offer an account to a member the club already has (#700).

    A member created by an administrator has no ``User`` and no way to get one:
    nothing attaches an account afterwards, and not on first sign-in either,
    because there is nothing to sign in with. This is that path.

    Always the member role. Inviting somebody into a staff role is
    ``issue_invitation`` through ``/users/invitations``, which carries the role
    picker and the assignment-refusal guards; keeping the two apart means this
    cannot escalate anyone (decision B).

    The invitation is bound to the member only through the address, which is
    what ``accept_invitation`` looks up to attach the account to the existing
    party instead of building a second member (#699). So this function issues
    and that one resolves; there is no new binding to keep in step.
    """
    from app.core.permissions import MEMBER_SLUG

    if member.user is not None:
        raise MemberHasAccount(str(member.id))

    address = member.person.email if member.person else None
    if not address:
        raise MemberHasNoAddress(str(member.id))

    role = db.query(Role).filter(Role.slug == MEMBER_SLUG).first()
    if role is None:
        raise InvitationError(MEMBER_SLUG)

    return issue_invitation(db, email=address, role_id=role.id, caller=caller)


def lookup_invitation(db: Session, token: str) -> Invitation | None:
    """The invitation this token opens, or ``None`` if it opens nothing.

    One answer for unknown, expired, revoked and accepted, so the endpoints can
    return one 404 for all four and disclose nothing about which (decision 8).

    The digest narrows the query and ``compare_digest`` is the comparison that
    decides, the same shape as ``auth.service._find_by_token``, so no byte of it
    leaks through timing.
    """
    digest = token_digest(token)
    invitation = (
        db.query(Invitation).filter(Invitation.token_hash == digest).first()
    )
    if invitation is None:
        return None
    if not hmac.compare_digest(invitation.token_hash or "", digest):
        return None
    if invitation.accepted_at is not None or invitation.revoked_at is not None:
        return None
    if invitation.expires_at <= _now():
        return None
    return invitation


def accept_invitation(
    db: Session, token: str, *, first_name: str, last_name: str, password: str
) -> User | None:
    """Turn a live invitation into a real account, or return ``None``.

    The invitee supplies their own name and password. The inviter never set,
    saw or transmitted one, which is the rule v2.1.0 established, and the member
    record ends up carrying the name the person calls themselves rather than
    what an admin typed for them (decision 3).

    ``email_verified`` is true on creation: following a link sent to the address
    *is* proof of mailbox control, so a confirmation mail afterwards would be
    theatre (decision 3). The member lands ``active`` with a number allocated,
    skipping the approval queue, because an admin already chose this person and
    their role and making them approve their own invitee days later would be a
    bug wearing a feature's clothes (decision 9).
    """
    from app.domains.members.models import Member
    from app.domains.members.service import (
        allocate_member_number,
        get_default_membership_type,
    )

    invitation = lookup_invitation(db, token)
    if invitation is None:
        return None

    existing = _member_at_address(db, invitation.email)

    if existing is None:
        person = Person(first_name=first_name, last_name=last_name)
        db.add(person)
        db.flush()
        # Login and the mailing address start equal, with one writer between
        # them, exactly as a self-registration does (#473).
        set_primary_email_contact(db, person.party_id, invitation.email)
        party_id = person.party_id
    else:
        party_id = existing.party_id
        # Decision 3 again, on the path where both names exist: the admin typed
        # one from a membership form and the person is now telling us their own.
        person = db.query(Person).filter(Person.party_id == party_id).first()
        if person is not None:
            person.first_name = first_name
            person.last_name = last_name

    user = User(
        party_id=party_id,
        email=invitation.email,
        password_hash=hash_password(password),
        email_verified=True,
    )
    db.add(user)
    db.flush()

    _grant_invited_role(db, user, invitation)

    if existing is None:
        default_type = get_default_membership_type(db)
        member = Member(
            party_id=party_id,
            membership_type_id=default_type.id if default_type else None,
            member_number=allocate_member_number(db),
            status="active",
            status_changed_at=_now(),
        )
        db.add(member)
    elif existing.status == "pending":
        # Decision 9 applied to a member who was already on the books: the
        # approval queue is what the invitation skips. Only ``pending`` is that
        # queue; suspended, cancelled and expired are decisions somebody took,
        # and accepting an invitation is not an argument against any of them.
        existing.status = "active"
        existing.status_changed_at = _now()

    invitation.accepted_at = _now()
    db.flush()
    return user


def _member_at_address(db: Session, email: str) -> "Member | None":
    """The member the club already has at this address, if any.

    An administrator can create a member with no account (`members/service.py`
    takes an optional email and builds no ``User``), so ``issue_invitation``'s
    collision guard, which queries ``users``, never sees them and the
    invitation is issued. Without this lookup acceptance built a second
    ``Person``, ``User`` and ``Member`` for somebody the club already had, with
    a second member number, and left the receipts and mandates on the first
    (#699).

    Matched against ``party.email`` with ``lower()`` and nothing else, which is
    deliberately the same comparison ``_refuse_address_held_by_another_party``
    makes; that docstring explains why that exact comparison and no other. The
    column is a trigger-maintained cache of the primary email contact, which is
    where an accountless member's address lives.
    """
    from app.domains.members.models import Member

    return (
        db.query(Member)
        .join(Party, Party.id == Member.party_id)
        .filter(func.lower(Party.email) == email.lower())
        .first()
    )


def _grant_invited_role(db: Session, user: User, invitation: Invitation) -> None:
    """Write the role, and the audit entry a promotion would have written.

    The invitations table already records who invited whom and when it was
    accepted, so the lifecycle needs no audit of its own. What the audit log
    must not miss is that an account **gained a role**, so this writes the same
    ``user_roles`` row and the same ``user_roles`` audit entry
    ``replace_user_roles`` writes for a promotion. Role history is then complete
    whichever route the role arrived by (decision 7).

    ``replace_user_roles`` itself cannot be called here. Its escalation check is
    against the *caller*, and the caller at this point is the invitee, who holds
    nothing. The check already happened, against the inviter, in
    ``issue_invitation``, which is the only place it can meaningfully happen.

    ``assigned_by`` and the audit actor are the inviter, who may since have been
    deleted: the column is ``ON DELETE SET NULL`` and so is
    ``invited_by_user_id``, so both degrade to "no longer recorded" rather than
    to a wrong name.
    """
    db.add(
        UserRoleAssignment(
            user_id=user.id,
            role_id=invitation.role_id,
            assigned_by=invitation.invited_by_user_id,
        )
    )
    db.flush()
    db.add(
        AuditLog(
            table_name="user_roles",
            record_id=user.id,
            action="update",
            user_id=invitation.invited_by_user_id,
            changed_fields=[f"+{invitation.role.slug}"],
        )
    )
    db.flush()


def revoke_invitation(db: Session, invitation: Invitation) -> None:
    """Kill a link sent to the wrong address, or to someone who has left.

    A stamp rather than a delete: the row is the record that the invitation was
    made, and that record should survive being withdrawn. Idempotent, so a
    double click from the UI is not an error.
    """
    if invitation.revoked_at is None:
        invitation.revoked_at = _now()
        db.flush()


def resend_invitation(db: Session, invitation: Invitation) -> str:
    """Issue a fresh token on the same invitation, invalidating the old one.

    For the invitation that expired or never arrived (decision 6). The previous
    token stops working the moment its digest is overwritten, which is what
    makes this a replacement rather than a second live door, and the expiry
    restarts from now.
    """
    token = _issue_token(invitation)
    db.flush()
    return token
