"""Communications service — announcement authoring, sending, and notifications.

The send path resolves the audience once, snapshots ``recipient_count``, writes
in-app ``Notification`` rows synchronously (so the badge updates immediately),
and leaves the slower email fan-out to a Celery task. Does not commit — the
caller (endpoint / task) owns the transaction.
"""

from datetime import datetime, timezone

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.communications.markdown import excerpt as build_excerpt
from app.domains.communications.models import (
    Announcement,
    AnnouncementRecipient,
    Notification,
)
from app.domains.communications.schemas import (
    AnnouncementCreate,
    AnnouncementUpdate,
    validate_target,
)
from app.domains.members.models import Member, MembershipType
from app.domains.persons.models import Party, Person


class AnnouncementNotDraft(Exception):
    """Raised when an operation requires a draft but the announcement is sent."""


class EmptyAudience(Exception):
    """Raised when a send resolves to zero recipients."""


# --- Authoring ---


def create_announcement(
    db: Session, data: AnnouncementCreate, user: User
) -> Announcement:
    """Create a draft announcement. Target already validated by the schema."""
    ann = Announcement(
        subject=data.subject,
        body=data.body,
        target_type=data.target_type,
        target_id=data.target_id,
        status="draft",
        created_by_user_id=user.id,
    )
    db.add(ann)
    db.flush()
    return ann


def update_announcement(
    db: Session, announcement_id: int, data: AnnouncementUpdate
) -> Announcement | None:
    """Edit a draft. Returns None if not found; raises if already sent."""
    ann = _get_active(db, announcement_id)
    if ann is None:
        return None
    if ann.status != "draft":
        raise AnnouncementNotDraft()

    fields = data.model_fields_set
    if "subject" in fields and data.subject is not None:
        ann.subject = data.subject
    if "body" in fields and data.body is not None:
        ann.body = data.body
    if "target_type" in fields and data.target_type is not None:
        ann.target_type = data.target_type
    if "target_id" in fields:
        ann.target_id = data.target_id
    if fields & {"target_type", "target_id"}:
        validate_target(ann.target_type, ann.target_id)  # raises ValueError
    db.flush()
    return ann


# --- Audience ---


def resolve_audience(
    db: Session, target_type: str, target_id: int | None
) -> list[Member]:
    """Active members matching the target (all / group / membership type)."""
    query = db.query(Member).filter(
        Member.is_active.is_(True), Member.status == "active"
    )
    if target_type == "group":
        query = query.join(
            MembershipType, Member.membership_type_id == MembershipType.id
        ).filter(MembershipType.group_id == target_id)
    elif target_type == "membership_type":
        query = query.filter(Member.membership_type_id == target_id)
    return query.all()


def email_recipients(
    db: Session, members: list[Member]
) -> list[tuple[Member, Person]]:
    """Members reachable by email, paired with the person holding the address.

    The pair rather than the person alone: the fan-out has to write each
    delivery outcome back to that member's recipient row (#228), and an address
    cannot identify a member — ``persons.email`` is non-unique, so a household
    shares one.

    Since #230 the funnel in ``app.core.email`` honours the same preference for
    every ``optional`` template, ``announcement`` included, so this filter is no
    longer the only thing standing between an opted-out member and a broadcast.
    It stays because it is cheaper: it keeps the fan-out from rendering a mail
    that the funnel would then drop, and it is what the recipient snapshot below
    is built from.
    """
    out: list[tuple[Member, Person]] = []
    for member in members:
        prefs = member.communication_preferences or {}
        if prefs.get("email") is False:
            continue
        person = db.query(Person).filter(Person.party_id == member.party_id).first()
        if person and person.email:
            out.append((member, person))
    return out


# --- Sending ---


def send_announcement(
    db: Session, announcement_id: int, user: User
) -> Announcement | None:
    """Resolve the audience, snapshot it, create notifications, flip to sent.

    Returns None if not found. Raises ``AnnouncementNotDraft`` if already sent
    and ``EmptyAudience`` if the target resolves to no members. The email
    fan-out is enqueued by the caller after commit. Does not commit.
    """
    ann = _get_active(db, announcement_id)
    if ann is None:
        return None
    if ann.status != "draft":
        raise AnnouncementNotDraft()

    members = resolve_audience(db, ann.target_type, ann.target_id)
    if not members:
        raise EmptyAudience()

    ann.recipient_count = len(members)
    excerpt = build_excerpt(ann.body)

    # Per-recipient delivery snapshot — the faithful audience record at send time.
    # One query fetches persons to compute the email-reachability flag.
    party_ids = [m.party_id for m in members]
    persons = (
        {p.party_id: p for p in db.query(Person).filter(Person.party_id.in_(party_ids)).all()}
        if party_ids
        else {}
    )
    # members.user_id is gone (ADR 0003): the member's login is the user
    # sharing their party. Sorted so an unlocked login wins over a locked
    # duplicate kept as history.
    #
    # The direction matters and reads backwards: the loop below assigns into a
    # dict, so the LAST row for a party wins. Locked first, unlocked last. When
    # this sorted on the old account flag it said `asc()` for the same reason,
    # and carrying `asc()` through the rename would have handed every
    # announcement audience the locked login instead, quietly.
    users_by_party: dict[int, int] = {}
    if party_ids:
        rows = (
            db.query(User.party_id, User.id, User.is_locked)
            .filter(User.party_id.in_(party_ids))
            .order_by(User.is_locked.desc(), User.id.asc())
            .all()
        )
        for row in rows:
            users_by_party[row.party_id] = row.id
    for m in members:
        prefs = m.communication_preferences or {}
        person = persons.get(m.party_id)
        eligible = (
            prefs.get("email") is not False
            and person is not None
            and bool(person.email)
        )
        db.add(
            AnnouncementRecipient(
                announcement_id=ann.id,
                member_id=m.id,
                user_id=users_by_party.get(m.party_id),
                email_eligible=eligible,
                # False, not NULL: this announcement is being sent now, so its
                # delivery record starts empty rather than unknown. NULL is
                # reserved for rows written before the outcome was recorded
                # at all.
                email_sent=False,
                in_app=m.party_id in users_by_party,
            )
        )

    # In-app notifications require a user account (email is the universal channel).
    user_ids = {users_by_party[m.party_id] for m in members if m.party_id in users_by_party}
    for uid in user_ids:
        db.add(
            Notification(
                user_id=uid,
                source_type="announcement",
                source_id=ann.id,
                title=ann.subject,
                excerpt=excerpt,
            )
        )

    ann.status = "sent"
    ann.sent_at = datetime.now(timezone.utc)
    db.flush()
    return ann


# --- Reads ---


def list_announcements(db: Session):
    """Admin history query (drafts + sent), newest first. Caller paginates."""
    return (
        db.query(Announcement)
        .filter(Announcement.is_active.is_(True))
        .order_by(Announcement.created_at.desc(), Announcement.id.desc())
    )


def get_announcement(db: Session, announcement_id: int) -> Announcement | None:
    return _get_active(db, announcement_id)


def _seen_join(announcement_id: int):
    """Join condition linking a recipient's user to its announcement notification."""
    return and_(
        Notification.user_id == AnnouncementRecipient.user_id,
        Notification.source_type == "announcement",
        Notification.source_id == announcement_id,
    )


def list_recipients(db: Session, announcement_id: int):
    """Recipient snapshot joined to member/person and the in-app read state.

    Returns a query of rows (member_id, first_name, last_name, email,
    email_eligible, email_sent, in_app, read_at) ordered by name. ``read_at`` is
    the "Seen" timestamp and is NULL for email-only recipients (no user account
    → no notification). ``email_sent`` is NULL on announcements sent before the
    outcome was recorded at all (#228). Caller paginates.
    """
    return (
        db.query(
            AnnouncementRecipient.member_id,
            Person.first_name,
            Person.last_name,
            Party.email,
            AnnouncementRecipient.email_eligible,
            AnnouncementRecipient.email_sent,
            AnnouncementRecipient.in_app,
            Notification.read_at,
        )
        .join(Member, Member.id == AnnouncementRecipient.member_id)
        .join(Person, Person.party_id == Member.party_id)
        .join(Party, Party.id == Person.party_id)
        .outerjoin(Notification, _seen_join(announcement_id))
        .filter(AnnouncementRecipient.announcement_id == announcement_id)
        .order_by(Person.last_name, Person.first_name, AnnouncementRecipient.member_id)
    )


def recipient_stats(db: Session, announcement_id: int) -> dict:
    """Aggregate delivery stats for the sent view header/details tab."""
    base = db.query(AnnouncementRecipient).filter(
        AnnouncementRecipient.announcement_id == announcement_id
    )
    recipient_count = base.count()
    eligible_count = base.filter(
        AnnouncementRecipient.email_eligible.is_(True)
    ).count()
    # Delivered, not eligible (#228). NULL everywhere means the announcement
    # predates the outcome being recorded, and "unknown" is reported as such
    # rather than as nothing delivered.
    recorded = base.filter(AnnouncementRecipient.email_sent.isnot(None)).count()
    emailed_count = (
        base.filter(AnnouncementRecipient.email_sent.is_(True)).count()
        if recorded
        else None
    )
    seen_count = (
        db.query(AnnouncementRecipient)
        .join(Notification, _seen_join(announcement_id))
        .filter(
            AnnouncementRecipient.announcement_id == announcement_id,
            Notification.read_at.isnot(None),
        )
        .count()
    )
    return {
        "recipient_count": recipient_count,
        "email_eligible_count": eligible_count,
        "emailed_count": emailed_count,
        "seen_count": seen_count,
        "sent_by": _announcement_author_name(db, announcement_id),
    }


def _announcement_author_name(db: Session, announcement_id: int) -> str | None:
    """Display name of the admin who sent the announcement (via user→person)."""
    row = (
        db.query(Person.first_name, Person.last_name)
        .join(User, User.party_id == Person.party_id)
        .join(Announcement, Announcement.created_by_user_id == User.id)
        .filter(Announcement.id == announcement_id)
        .first()
    )
    return f"{row.first_name} {row.last_name}".strip() if row else None


def member_announcements(db: Session, user: User) -> list[Announcement]:
    """Announcements the user received, via their notifications, newest first."""
    return (
        db.query(Announcement)
        .join(Notification, Notification.source_id == Announcement.id)
        .filter(
            Notification.user_id == user.id,
            Notification.source_type == "announcement",
            Announcement.is_active.is_(True),
        )
        .order_by(Notification.created_at.desc(), Announcement.id.desc())
        .all()
    )


def list_notifications(db: Session, user: User) -> list[Notification]:
    return (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .all()
    )


def unread_count(db: Session, user: User) -> int:
    return (
        db.query(Notification)
        .filter(Notification.user_id == user.id, Notification.read_at.is_(None))
        .count()
    )


def mark_read(
    db: Session, user: User, ids: list[int] | None = None, all_: bool = False
) -> int:
    """Mark the user's unread notifications read (by ids, or all). Returns count."""
    query = db.query(Notification).filter(
        Notification.user_id == user.id, Notification.read_at.is_(None)
    )
    if not all_:
        if not ids:
            return 0
        query = query.filter(Notification.id.in_(ids))
    now = datetime.now(timezone.utc)
    updated = query.update({Notification.read_at: now}, synchronize_session=False)
    db.flush()
    return updated


def _get_active(db: Session, announcement_id: int) -> Announcement | None:
    return (
        db.query(Announcement)
        .filter(Announcement.id == announcement_id, Announcement.is_active.is_(True))
        .first()
    )
