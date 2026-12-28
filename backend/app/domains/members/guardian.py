"""A minor's legal guardian: who may be one, and their contact data (#708).

The guardian is a person, never necessarily a member, and has no login because
of this. ``members.guardian_party_id`` is kept after the member turns 18; what
stops then is its effect, so every reader goes through ``guardian_of_minor``.
"""

from datetime import date

from sqlalchemy.orm import Session

from app.core.clock import org_today
from app.domains.members.models import Member
from app.domains.members.service import is_minor_by_dob
from app.domains.persons.models import Contact, ContactType, Person
from app.domains.persons.service import change_person_email, set_primary_email_contact

PHONE_CONTACT_TYPE_CODE = "phone_mobile"


class GuardianError(ValueError):
    """A refusal the UI can name through ``code``."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def guardian_of_minor(db: Session, member: Member) -> Person | None:
    """The member's guardian, for as long as the member is a minor."""
    if member.guardian_party_id is None or member.person is None:
        return None
    if not is_minor_by_dob(member.person.date_of_birth, org_today(db)):
        return None
    return member.guardian


def member_mail_address(db: Session, member: Member | None) -> str | None:
    """Where mail about a member is addressed.

    Their own mailing address; for a minor without one, their guardian's. Not
    for mail that carries a sign-in or token link, which only ever goes to the
    member's own address. A send to the result must be wrapped in
    ``app.core.email.mail_about`` so the member's own opt-out still decides.
    """
    if member is None or member.person is None:
        return None
    if member.person.email:
        return member.person.email
    guardian = guardian_of_minor(db, member)
    return guardian.email if guardian else None


def validate_guardian(
    db: Session,
    *,
    guardian_party_id: int | None,
    member_date_of_birth: date | None,
    member_party_id: int | None = None,
) -> None:
    """Refuse a guardian the member may not have.

    ``guardian_party_id`` is None when the guardian is about to be created, in
    which case only the member is checked.
    """
    today = org_today(db)
    if not is_minor_by_dob(member_date_of_birth, today):
        raise GuardianError("member_not_minor", "Only a minor can have a legal guardian")
    if guardian_party_id is None:
        return
    if guardian_party_id == member_party_id:
        raise GuardianError("guardian_is_member", "A member cannot be their own guardian")
    person = db.query(Person).filter(Person.party_id == guardian_party_id).first()
    if person is None:
        raise GuardianError("guardian_not_person", "A guardian must be a person")
    if is_minor_by_dob(person.date_of_birth, today):
        raise GuardianError("guardian_is_minor", "A guardian cannot be a minor")


def guardian_phone(db: Session, party_id: int) -> str | None:
    contact = _phone_contact(db, party_id)
    return contact.value if contact else None


def create_guardian_person(
    db: Session,
    *,
    first_name: str,
    last_name: str,
    national_id: str | None = None,
    email: str | None = None,
    phone: str | None = None,
) -> Person:
    """A new person to act as guardian. Deliberately no member record."""
    person = Person(first_name=first_name, last_name=last_name, national_id=national_id)
    db.add(person)
    db.flush()
    set_primary_email_contact(db, person.party_id, email)
    _set_phone(db, person.party_id, phone)
    return person


def update_guardian_person(db: Session, person: Person, changes: dict) -> None:
    changes = dict(changes)
    if "email" in changes:
        try:
            change_person_email(db, person, changes.pop("email"))
        except ValueError as e:
            raise GuardianError("guardian_keeps_email", str(e))
    if "phone" in changes:
        _set_phone(db, person.party_id, changes.pop("phone"))
    for key, value in changes.items():
        setattr(person, key, value)


def _phone_contact(db: Session, party_id: int) -> Contact | None:
    return (
        db.query(Contact)
        .filter(
            Contact.party_id == party_id,
            Contact.channel == "phone",
            Contact.is_active.is_(True),
        )
        .order_by(Contact.is_primary.desc(), Contact.display_order, Contact.id)
        .first()
    )


def _set_phone(db: Session, party_id: int, phone: str | None) -> None:
    contact = _phone_contact(db, party_id)
    if not phone:
        if contact is not None:
            db.delete(contact)
    elif contact is not None:
        contact.value = phone
    else:
        # A mobile type where there is one. A fresh install may hold only the
        # phone types the migrations create, so any phone type will do.
        contact_type = (
            db.query(ContactType)
            .filter(ContactType.channel == "phone", ContactType.is_active.is_(True))
            .order_by(
                (ContactType.code == PHONE_CONTACT_TYPE_CODE).desc(),
                ContactType.display_order,
                ContactType.id,
            )
            .first()
        )
        if contact_type is None:
            raise GuardianError("no_phone_type", "No phone contact type is configured")
        db.add(
            Contact(
                party_id=party_id,
                contact_type_id=contact_type.id,
                value=phone,
                is_primary=True,
            )
        )
    db.flush()
