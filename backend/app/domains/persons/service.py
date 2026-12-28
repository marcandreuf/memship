"""Person service — writes that more than one domain has to get right.

Both functions here span the same seam, which is why they live below their
callers rather than in one of them. ``change_person_email`` keeps two rows in
different domains together: the address the organisation mails is a party fact
and the address someone signs in with is an auth fact. Putting it in ``members``
is what let a second endpoint write one without the other (#636).

``discard_unverified_account`` has the same shape. It is reached from the SSO
callback (#644) and from the scheduled sweep (#645), and what it deletes is a
party even though what prompts it is the state of an account.
"""

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domains.auth.models import User
from app.domains.persons.models import Contact, ContactType, Party, Person


# The contact type meaning "the address the organisation writes to" (#473).
# ``email_work`` and ``email_other`` both read as secondary, so neither could
# carry it.
PRIMARY_EMAIL_TYPE_CODE = "email_main"


class MailAddressInUse(ValueError):
    """Another party already receives the organisation's mail at this address.

    Raised only for a self-service write, and the reason is the opt-out lookup
    rather than uniqueness: see ``change_person_email``. Its own type, not a
    plain ``ValueError``, because the endpoints answer 409 for this and 400 for
    every other refusal the write can raise.

    This replaces ``EmailTaken``, which guarded ``users.email`` from a duplicate
    login. That write left this function with #473, and the rule left with it.
    Registration still needs it and keeps its own in ``auth.service``.
    """


class MissingPrimaryEmailType(RuntimeError):
    """The ``email_main`` contact type is absent, so no address can be stored.

    Seeded and installed by migration ``c8e4a7b2f193``. Raised rather than
    silently writing nothing, because a mailing address that vanishes without
    error is the failure this whole phase exists to avoid.
    """


def change_person_email(
    db: Session,
    person: Person,
    email: str | None,
    *,
    self_service: bool = False,
) -> None:
    """Write a person's mailing address, and only that.

    Since #473 this writes the party's **primary email contact** and nothing
    else. ``party.email`` follows it by trigger, and ``users.email`` is not
    touched: the login address is identity and has no write path, for anyone,
    admins included. An address that turns out to be wrong is replaced by a new
    registration rather than corrected.

    That is the lockstep #637 established being removed **on purpose**. While
    one address did both jobs, writing the party row without the User row sent
    mail to the corrected address while sign-in still expected the old one
    (#98, then #636 in a second endpoint). Two addresses doing two jobs leaves
    nothing to keep in step, and the login-uniqueness check went with the write
    it guarded.

    ``self_service`` says the member is editing their own record, and it is the
    only thing between this write and another member's opt-out.
    ``_member_opted_out`` (``core/email.py:836``) resolves a recipient address
    to every active member holding it and suppresses only when they **all**
    opted out. That is the right rule for a household sharing one inbox, and it
    was safe while only staff could compose one. A member free to point their
    own address at somebody else's would defeat that person's opt-out without
    their knowledge, so a self-service write refuses an address another party
    already holds. Staff may still create the collision, because composing a
    household is their job.

    Keying the opt-out on the party rather than the address is the real fix and
    would make the guard unnecessary. It changes the send path and the call
    sites of all six readers, so it waits for a phase of its own.

    A party with a login must keep an address. The reason is no longer that it
    *is* the login: it is that the ``operational`` tier
    (``domains/mailing/policy.py:98``) exists so a member cannot stop their own
    receipts and payment reminders by ticking a box, and clearing the mailing
    address would do exactly that.
    """
    if person.user is not None and not email:
        raise ValueError("A member with a login must keep an email address")

    if self_service and email:
        _refuse_address_held_by_another_party(db, person.party_id, email)

    set_primary_email_contact(db, person.party_id, email)


def _refuse_address_held_by_another_party(
    db: Session, party_id: int, email: str
) -> None:
    """Refuse an address some other party already receives mail at.

    Matched against ``party.email`` with ``lower()`` and nothing else, which is
    deliberately the **same comparison** ``_member_opted_out`` makes. The guard
    exists to cover exactly what that query treats as one address: normalising
    harder here would refuse addresses it would never collide on, and
    normalising less would let a collision through. The column is a trigger-
    maintained cache of the primary email contact, so it is also the one place
    that sees a party whose address was written straight to it, as
    ``api/v1/endpoints/entities.py`` does for a company.
    """
    taken = (
        db.query(Party.id)
        .filter(
            func.lower(Party.email) == email.lower(),
            Party.id != party_id,
        )
        .first()
    )
    if taken:
        raise MailAddressInUse("Another record already receives mail at this address")


def set_primary_email_contact(db: Session, party_id: int, email: str | None) -> None:
    """Put ``email`` on the party's primary email contact, creating it if needed.

    The source of truth for the address the organisation writes to (#473).
    ``party.email`` follows it by trigger, so nothing here touches that column.

    A blank address removes the contact rather than storing an empty string: the
    trigger reads "no primary email contact" as "no address", and an empty row
    would make ``party.email`` the empty string instead of NULL, which every
    ``if person.email`` reader in the mail paths would then treat as a usable
    address.
    """
    contact_type = (
        db.query(ContactType).filter(ContactType.code == PRIMARY_EMAIL_TYPE_CODE).first()
    )
    if contact_type is None:
        raise MissingPrimaryEmailType(PRIMARY_EMAIL_TYPE_CODE)

    existing = (
        db.query(Contact)
        .filter(
            Contact.party_id == party_id,
            Contact.channel == "email",
            Contact.is_primary.is_(True),
        )
        .first()
    )

    if not email:
        if existing is not None:
            db.delete(existing)
            db.flush()
        # The column is cleared here rather than left to the trigger. Since #717
        # the trigger coalesces, so deleting the last primary contact no longer
        # nulls the cache — an address outliving the contact that carried it is
        # the safe default for a party mid-edit, but it is the wrong answer for
        # a caller that has explicitly asked to clear the address. Clearing is
        # therefore a write to the column, which is what the ruling on #717
        # chose: deliberate removal says so in one place instead of being
        # inferred from an absent row.
        db.query(Party).filter(Party.id == party_id).update(
            {"email": None}, synchronize_session=False
        )
        db.flush()
        _refresh_cached_party_email(db, party_id)
        return

    if existing is None:
        db.add(
            Contact(
                party_id=party_id,
                contact_type_id=contact_type.id,
                value=email,
                is_primary=True,
            )
        )
    else:
        existing.value = email
    db.flush()
    _refresh_cached_party_email(db, party_id)


def _refresh_cached_party_email(db: Session, party_id: int) -> None:
    """Let the session see what the trigger just wrote.

    The trigger updates ``party.email`` behind SQLAlchemy's back, so an
    identity-mapped ``Party`` loaded earlier in the request still holds the old
    address and ``person.email`` reads it through the association proxy. Code
    that writes the address and then reads it back — the member update endpoint
    building its response is exactly that — would otherwise see the value it
    replaced.

    Expiring the attribute rather than assigning it keeps the database the only
    writer of this column. Assigning would have Python and the trigger both
    computing it, which is two sources of truth for a cache that exists to have
    one. ``trg_party_display_name`` solved the same problem the other way round,
    but there the value did not exist in the database yet.
    """
    party = db.get(Party, party_id)
    if party is not None:
        db.expire(party, ["email"])


class UnverifiedAccountHasHistory(Exception):
    """An unverified account holds financial history, so it cannot be discarded.

    Unreachable once approval requires a verified address (#643): a registration
    nobody confirmed can no longer be approved, so it can hold neither a member
    number nor a receipt. Kept because the alternative failure is worse than the
    exception. ``receipts.party_id`` and ``sepa_mandates.party_id`` carry no
    ``ondelete``, so the database would refuse the delete and the caller would
    see an ``IntegrityError`` out of an authentication callback, which reads as
    a broken sign-in rather than as a refusal.
    """


def discard_unverified_account(
    db: Session,
    user: User,
    *,
    reason: str = "unverified account replaced by a provider-verified sign-in",
) -> None:
    """Delete the party behind an unverified account, so its address is free.

    The **party**, not the ``users`` row. The abandoned registration created a
    Person, a Party and a pending Member, and deleting only the login would
    orphan all three, leave the address sitting on the party row, and hand the
    replacement account a second set of each. Everything else the party owns —
    contacts, addresses, bank accounts, the member record — cascades with it.

    Called from the SSO callback when a provider-verified sign-in claims the
    address (#644), from the scheduled sweep for the accounts nobody ever comes
    back for (#645), and from ``issue_invitation`` when an admin invites an
    address an abandoned sign-up is sitting on (#63). One implementation,
    because two copies of a rule about these rows is exactly how #98 became
    #636.

    ``reason`` is what the audit entry records, and it is the only thing that
    differs between those three callers. It defaults to the SSO wording so the
    two older callers read unchanged.

    The audit entry is written before the delete and deliberately carries no
    ``user_id``: there is no acting user in a provider callback, and the column
    is ``ON DELETE SET NULL`` against the row being removed, so recording the
    discarded account there would blank itself out. The detail goes in
    ``old_values``, which nothing cascades into.
    """
    from app.domains.audit.models import AuditLog
    from app.domains.billing.models import Receipt, SepaMandate

    party_id = user.party_id
    blocked = (
        db.query(Receipt).filter(Receipt.party_id == party_id).count()
        + db.query(SepaMandate).filter(SepaMandate.party_id == party_id).count()
    )
    if blocked:
        raise UnverifiedAccountHasHistory(user.email)

    db.add(
        AuditLog(
            table_name="party",
            record_id=party_id,
            action="delete",
            user_id=None,
            old_values={
                "email": user.email,
                "user_id": user.id,
                "reason": reason,
            },
        )
    )
    db.flush()

    party = db.query(Party).filter(Party.id == party_id).first()
    if party is not None:
        db.delete(party)
    db.flush()
