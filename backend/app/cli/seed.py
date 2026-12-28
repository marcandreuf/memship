"""CLI setup command — prepares a Memship installation for use.

Interactive by default, and the same command on every environment. It asks
three independent questions, so one script covers every situation:

    1. Super admin      — create the operator account, or reset its password
    2. Club data        — wipe what is there (see app/cli/reset.py)
    3. Club setup       — enter the real club's details, or generate a demo club

    going live for real          yes / yes / real details
    fresh production install     yes / no  / real details
    evaluating the product       yes / no  / demo
    re-demoing before a call     no  / yes / demo

Base data every install needs — address and contact types, the default groups
and membership types — is seeded regardless of the answers.

No credentials are published for any of this. The super admin is whatever the
operator types; the demo club's accounts get generated passwords, printed once.

Usage:
    python -m app.cli.seed                      # interactive (all environments)
    python -m app.cli.seed --admin-email ...    # unattended, see _parse_args
    python -m app.cli.seed --test               # fixed test accounts, CI only
"""

import argparse
import getpass
import os
import random
import secrets
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from argon2 import PasswordHasher
from sqlalchemy import insert, text

from app.cli.reset import preview_club_data, reset_club_data
from app.core.config import settings as app_settings
from app.core.permissions import ADMIN_SLUG, MEMBER_SLUG, SUPER_ADMIN_SLUG
from app.core.schema_types import normalize_email
from app.db.session import SessionLocal
from app.domains.audit.models import AuditLog
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import (
    Address, Contact, ContactChannel, ContactType, Party, Person,
)
from app.domains.persons.service import set_primary_email_contact
from app.domains.auth.models import Role, RolePermission, User
from app.domains.auth.roles import assign_roles
from app.domains.activities.models import (
    Activity, ActivityAttachmentType, ActivityConsent, ActivityModality,
    ActivityPrice, DiscountCode, Registration, RegistrationConsent,
)
from app.domains.members.models import Group, Member, MembershipType
from app.domains.billing.models import (
    Concept,
    InvoiceSequence,
    PaymentProvider,
    Receipt,
    Remittance,
    RemittanceReceipt,
    SepaMandate,
)

ph = PasswordHasher()

# Unambiguous alphabet: no 0/O, 1/l/I. These passwords get read off a terminal
# and typed into a browser, sometimes off a screen share during a demo call.
_PASSWORD_ALPHABET = "abcdefghijkmnopqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def generate_password(length: int = 20) -> str:
    """A password nobody chose, for the demo accounts."""
    return "".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(length))


def prompt_yes_no(question: str, default: bool = False) -> bool:
    suffix = "[Y/n]" if default else "[y/N]"
    while True:
        answer = input(f"{question} {suffix} ").strip().lower()
        if not answer:
            return default
        if answer in ("y", "yes"):
            return True
        if answer in ("n", "no"):
            return False
        print("Please answer y or n.")


def prompt_email(prompt: str) -> str:
    """Read an address, normalised the way the database stores it.

    Every address the API accepts is stripped and lower-cased by a request
    schema, and `users.email` / `persons.email` normalise on write as well.
    These prompts are neither, so the rule is applied here: both so what gets
    written matches what a lookup will ask for, and so an operator typing the
    capital from their signature still resolves to the row that no longer
    holds it (#191).
    """
    return normalize_email(input(prompt))


def prompt_password(label: str = "Password") -> str:
    while True:
        password = getpass.getpass(f"{label} (min 8 chars): ")
        if len(password) < 8:
            print("Password must be at least 8 characters.")
            continue
        if password != getpass.getpass("Confirm password: "):
            print("Passwords do not match.")
            continue
        return password


def prompt_club_details() -> dict:
    """The real club's details, for an installation that is not a demo.

    Only `name` is required by the schema; the rest can be filled in later from
    Settings, so anything left blank stays blank rather than being invented. An
    invented tax ID or IBAN is worse than an empty one — it looks configured.
    """
    print("\n--- Your organization ---")
    print("Only the name is required. Leave the rest blank to fill in later")
    print("from Settings.\n")

    while True:
        name = input("Organization name: ").strip()
        if name:
            break
        print("The organization name is required.")

    return {
        "name": name,
        "legal_name": input("Legal name: ").strip() or None,
        "email": prompt_email("Contact email: ") or None,
        "phone": input("Phone: ").strip() or None,
        "website": input("Website: ").strip() or None,
        "tax_id": input("Tax ID (NIF/CIF): ").strip() or None,
    }


def prompt_user_details(role_label: str) -> dict:
    print(f"\n--- {role_label} Account ---")
    first_name = input("First name: ").strip()
    last_name = input("Last name: ").strip()
    email = prompt_email("Email: ")
    password = prompt_password()

    return {
        "first_name": first_name,
        "last_name": last_name,
        "email": email,
        "password": password,
    }


def seed_contact_channels(db) -> None:
    existing = {code for (code,) in db.query(ContactChannel.code)}
    channels = [
        ("email", "Email"), ("phone", "Phone"), ("url", "Website"),
        ("handle", "Social handle"), ("other", "Other"),
    ]
    missing = [c for c in channels if c[0] not in existing]
    for code, name in missing:
        db.add(ContactChannel(code=code, name=name))
    if missing:
        db.flush()
        print(f"  Contact channels: created {len(missing)}")
    else:
        print(f"  Contact channels: already seeded ({len(existing)} records)")


# The contact types an installation needs, and the single source of truth for
# them. `backfill_contact_types` in 5c1d93a2f7e0 carries the same rows as SQL
# literals rather than importing this: a migration has to keep describing the
# database as it was when it was written, and importing a list that later
# changes would make an old migration do something new.
#
# `phone_main` and `website` are absent on purpose. They are the club's own
# contact details, inserted by 7b3c9e2a4d51 along with the party split that
# needed them, and no release has ever had the seeder create them.
CONTACT_TYPES = [
    ("phone_home", "Home Phone", "Home phone number", "phone", 1),
    ("phone_mobile", "Mobile Phone", "Mobile phone number", "phone", 2),
    ("phone_work", "Work Phone", "Work phone number", "phone", 3),
    ("phone_emergency", "Emergency Phone", "Emergency contact phone", "phone", 4),
    # The address the organisation writes to. `email_work` and `email_other`
    # both read as secondary; nothing meant "the main one" until #473.
    ("email_main", "Main Email", "The address the organisation writes to", "email", 0),
    ("email_work", "Work Email", "Work email address", "email", 5),
    ("email_other", "Other Email", "Other email address", "email", 6),
]


def seed_contact_types(db) -> None:
    """Create the contact types this installation is missing, one code at a time.

    A count-and-return guard was wrong here, and silently so. Migrations insert
    contact types before the seeder ever runs — `7b3c9e2a4d51` adds `phone_main`
    and `website`, `c8e4a7b2f193` adds `email_main` — so from v3.0.1 onwards the
    table was never empty when the seeder looked, and it therefore created none
    of the other six. A member could then type a phone number into their profile
    and watch it vanish, because the write looks up `phone_mobile` and skips when
    it is absent (#709).

    The per-code diff is what `seed_contact_channels` above has always done. The
    general rule it embodies: reference data a migration may also write cannot be
    guarded on "is the table empty", because the answer stopped meaning "has the
    seeder run" the day the first migration inserted a row.
    """
    seed_contact_channels(db)
    existing = {code for (code,) in db.query(ContactType.code)}
    missing = [t for t in CONTACT_TYPES if t[0] not in existing]
    for code, name, desc, channel, order in missing:
        db.add(ContactType(code=code, name=name, description=desc, channel=channel, display_order=order))
    if missing:
        db.flush()
        print(f"  Contact types: created {len(missing)} types")
    else:
        print(f"  Contact types: already seeded ({len(existing)} records)")


# Only ever applied to a demo club. A real installation gets what the operator
# types at the prompt — before this was split, every client inherited the name,
# tax ID and IBAN below and had to notice in order to correct them.
# Contact details follow SEED_EMAIL_DOMAIN for the same reason the demo members
# do. `--demo` is offered on production instances, which have a working mail
# transport, and this is the organisation's own address — it lands in message
# headers and reply-to rather than only in recipient lists. The default domain is
# reserved by RFC 2606 and can never resolve; `cemediterrani.cat` was a plausible
# registrable one (#130). The phone follows no variable, so it is a placeholder
# no one can dial rather than a plausible Barcelona landline.
DEMO_ORG = {
    "name": "Club Esportiu Mediterrani",
    "legal_name": "Club Esportiu Mediterrani S.L.",
    "email": f"info@{app_settings.SEED_EMAIL_DOMAIN}",
    "phone": "+34 000 000 000",
    "website": f"https://{app_settings.SEED_EMAIL_DOMAIN}",
    "tax_id": "B12345678",
    "bank_name": "CaixaBank",
    "bank_iban": "ES9121000418450200051332",
    "bank_bic": "CAIXESBBXXX",
}

DEMO_ORG_ADDRESS = {
    "address_line1": "Carrer de la Marina 22",
    "address_line2": "Local 3",
    "city": "Barcelona",
    "state_province": "Barcelona",
    "postal_code": "08005",
    "country": "ES",
}


def create_org_settings(db, details: dict, address: dict | None = None) -> None:
    """Create the single organization row from `details`.

    Single-tenant: `CHECK (id = 1)`. Bank details and address are only supplied
    for a demo club, so a real install starts with those fields empty rather
    than plausible-looking and wrong.
    """
    existing = db.query(OrganizationSettings).first()
    if existing:
        print(f"  Organization settings: already configured ({existing.name})")
        return

    org = OrganizationSettings(
        id=1,
        name=details["name"],
        legal_name=details.get("legal_name"),
        email=details.get("email"),
        phone=details.get("phone"),
        website=details.get("website"),
        tax_id=details.get("tax_id"),
        bank_name=details.get("bank_name"),
        bank_iban=details.get("bank_iban"),
        bank_bic=details.get("bank_bic"),
        locale="es",
        timezone="Europe/Madrid",
        currency="EUR",
        date_format="DD/MM/YYYY",
        brand_color="#0083ad",
        invoice_prefix="FAC",
        invoice_next_number=1,
        invoice_annual_reset=True,
        default_vat_rate=21.00,
        features={
            "gender_options": [
                {"value": "male", "label_es": "Hombre", "label_ca": "Home", "label_en": "Male"},
                {"value": "female", "label_es": "Mujer", "label_ca": "Dona", "label_en": "Female"},
                {"value": "non_binary", "label_es": "No binario", "label_ca": "No binari", "label_en": "Non-binary"},
                {"value": "other", "label_es": "Otro", "label_ca": "Altre", "label_en": "Other"},
                {"value": "prefer_not_to_say", "label_es": "Prefiero no decirlo", "label_ca": "Prefereixo no dir-ho", "label_en": "Prefer not to say"},
            ],
        },
        custom_settings={},
        # On for a new install only; an existing club's choice is never touched.
        # Approval is the one member-facing mail with no in-app substitute: a
        # pending applicant has no other way to learn they were let in (#337).
        # The payment-notification digest reports money going wrong silently —
        # a double charge, or every confirmation refused by a wrong webhook
        # secret — which a club that never finds the switch would never hear
        # of (#514). It stays optional, so a club can turn it off, and sends
        # nothing until a billing notification address is set.
        # The three pay-to-confirm mails are the member's only word that a seat
        # is held until paid, about to expire, or gone for non-payment (#591).
        # Their booking counterparts likewise (#603), and the call to the waiting
        # list when a seat frees too late to hand out, without which it stays
        # empty.
        communications_config={
            "templates": {
                "registration_approved": {"enabled": True},
                "registration_pending_payment": {"enabled": True},
                "payment_deadline_reminder": {"enabled": True},
                "registration_cancelled_unpaid": {"enabled": True},
                "late_payment_alert": {"enabled": True},
                "late_payment_refund": {"enabled": True},
                "booking_pending_payment": {"enabled": True},
                "booking_deadline_reminder": {"enabled": True},
                "booking_cancelled_unpaid": {"enabled": True},
                "booking_seat_available": {"enabled": True},
                "webhook_digest": {"enabled": True},
            },
        },
    )
    db.add(org)
    db.flush()

    if address:
        db.add(
            Address(
                party_id=org.party_id,
                is_primary=True,
                **address,
            )
        )
        db.flush()

    print(f"  Organization settings: created '{org.name}'")


def seed_demo_org_settings(db) -> None:
    """The demo club, with the address and bank details a demo needs to look real."""
    create_org_settings(db, DEMO_ORG, DEMO_ORG_ADDRESS)


def seed_groups(db) -> dict[str, Group]:
    existing = db.query(Group).count()
    if existing > 0:
        print(f"  Groups: already seeded ({existing} records)")
        groups = db.query(Group).all()
        return {g.slug: g for g in groups}

    group_data = [
        ("Adult Members", "adult-members", "Standard adult membership categories", True, "#4ECDC4", 1),
        ("Youth Programs", "youth-programs", "Programs and memberships for members under 18", True, "#FF6B6B", 2),
        ("Senior Members", "senior-members", "Memberships for members 65 and over", True, "#95A5C4", 3),
        ("Honorary Members", "honorary-members", "Non-paying honorary and lifetime memberships", False, "#F4D03F", 4),
    ]
    groups = {}
    for name, slug, desc, billable, color, order in group_data:
        g = Group(
            name=name, slug=slug, description=desc,
            is_billable=billable, color=color, display_order=order, is_active=True,
        )
        db.add(g)
        groups[slug] = g
    db.flush()
    print(f"  Groups: created {len(group_data)} groups")
    return groups


def seed_membership_types(db, groups: dict[str, Group]) -> MembershipType:
    """Create the sample tiers, skipping the ones the database already has.

    Skipping on "any tier exists" used to skip all of them: `a5b6c7d8e9f0`
    creates the free `registered` tier on every install, so a freshly migrated
    database already holds one before the seed runs and the sample plans were
    never created. Matching per slug seeds the rest, and leaves a tier a club
    edited alone.
    """

    adult_group = groups.get("adult-members")
    youth_group = groups.get("youth-programs")
    senior_group = groups.get("senior-members")
    honorary_group = groups.get("honorary-members")

    # Every tier but Registered issues a member card. The column defaults to
    # false and stays that way for an upgrade, so a club that already had cards
    # on decides for itself which tiers keep them (#428). A freshly seeded club
    # is in that same position and nobody had ticked anything, which left the
    # card module switched on with no member able to hold one and failed the
    # member-card specs on correct behaviour (#519).
    #
    # Registered is the exception rather than an oversight: it is the free tier
    # a sign-up lands on until an administrator moves them to a plan, so "no
    # card yet" is the thing the per-type switch exists to say. Honorary carries
    # a card despite costing nothing — it is granted by the board, not landed on.
    types = [
        MembershipType(
            name="Registered", slug="registered",
            description="Free tier every new sign-up lands on until an administrator moves them to a paid plan",
            base_price=0, billing_frequency="annual",
            display_order=0, is_active=True, is_default=True,
        ),
        MembershipType(
            name="Full Member", slug="full-member",
            description="Full membership with access to all facilities and voting rights",
            group_id=adult_group.id if adult_group else None,
            base_price=50.00, billing_frequency="monthly",
            display_order=1, is_active=True, issues_card=True,
        ),
        MembershipType(
            name="Student", slug="student",
            description="Reduced rate for students with valid student ID",
            group_id=adult_group.id if adult_group else None,
            base_price=25.00, billing_frequency="monthly",
            min_age=16, max_age=25,
            display_order=2, is_active=True, issues_card=True,
        ),
        MembershipType(
            name="Family", slug="family",
            description="Family plan covering up to 2 adults and 3 children under 18",
            group_id=adult_group.id if adult_group else None,
            base_price=90.00, billing_frequency="monthly",
            display_order=3, is_active=True, issues_card=True,
        ),
        MembershipType(
            name="Youth", slug="youth",
            description="Membership for young members under 16",
            group_id=youth_group.id if youth_group else None,
            base_price=15.00, billing_frequency="monthly",
            max_age=15,
            display_order=4, is_active=True, issues_card=True,
        ),
        MembershipType(
            name="Senior", slug="senior",
            description="Discounted rate for members aged 65 and over",
            group_id=senior_group.id if senior_group else None,
            base_price=30.00, billing_frequency="monthly",
            min_age=65,
            display_order=5, is_active=True, issues_card=True,
        ),
        MembershipType(
            name="Honorary", slug="honorary",
            description="Complimentary lifetime membership granted by the board",
            group_id=honorary_group.id if honorary_group else None,
            base_price=0, billing_frequency="one_time",
            display_order=6, is_active=True, issues_card=True,
        ),
        # The only paid plan that is not monthly, and the reason it is here: a
        # monthly period is never prorated, so with monthly plans alone nothing
        # a club can buy from seeded data exercises the mid-period arithmetic in
        # `billing/proration.py` — or the warning the purchase dialog shows for
        # it. 200 EUR/year is the figure that module documents itself with.
        MembershipType(
            name="Annual Member", slug="annual-member",
            description="Full membership paid once a year; a mid-year join is charged for the remaining whole months",
            group_id=adult_group.id if adult_group else None,
            base_price=200.00, billing_frequency="annual",
            display_order=7, is_active=True, issues_card=True,
        ),
    ]
    existing_slugs = {slug for (slug,) in db.query(MembershipType.slug).all()}
    default = db.query(MembershipType).filter_by(is_default=True).first()

    created = 0
    for mt in types:
        if mt.slug in existing_slugs:
            continue
        if mt.is_default and default is not None:
            # One default only — the partial unique index enforces it, and the
            # tier already carrying the flag is the one members point at.
            mt.is_default = False
        db.add(mt)
        created += 1
        if mt.is_default:
            default = mt
    db.flush()

    if created:
        print(f"  Membership types: created {created} types")
    else:
        print(f"  Membership types: already seeded ({len(existing_slugs)} records)")

    return default or db.query(MembershipType).first()


def next_member_number(db) -> str:
    """The next free `M-` number.

    Only `M-` numbers count. The demo cohort carries its own `D-` namespace, so
    taking the highest id instead would land on a demo member, fail to parse it
    and restart the counter at M-0001 — which then collides with the account
    that already holds it.
    """
    numbers = [
        int(value[2:])
        for (value,) in db.query(Member.member_number).filter(
            Member.member_number.like("M-%")
        )
        if value[2:].isdigit()
    ]
    return f"M-{max(numbers) + 1 if numbers else 1:04d}"


def _converge_existing(db, details: dict, role: str) -> bool:
    """True when the account already exists and only its password was reset.

    These accounts and their passwords are a contract with the Cypress suite,
    so seeding has to converge on the known state rather than merely leave the
    row alone. Skipping meant that once the password had been changed — by
    `dev.sh passwd`, or by hand — reseeding never put it back and the suite
    failed on a login it had no reason to doubt. Development and CI only: the
    caller already refuses to run anywhere else.
    """
    existing = db.query(User).filter_by(email=details["email"]).first()
    if not existing:
        return False
    existing.password_hash = ph.hash(details["password"])
    db.flush()
    # The address too, not only the password. `contacts` is club data and a
    # `--reset-club-data` clears it, while the super admin's party survives — so
    # without this the operator's own account comes back from a reset holding an
    # address in `party.email` and no contact behind it, which is the state #717
    # is about. Idempotent: the helper reuses an existing primary contact.
    set_primary_email_contact(db, existing.party_id, details["email"])
    print(f"  {role} user: exists, password set to the fixed test one")
    return True


def _create_account(db, details: dict, *slugs: str) -> User:
    person = Person(
        first_name=details["first_name"],
        last_name=details["last_name"],
    )
    db.add(person)
    db.flush()
    # Through the contact, not onto the column, exactly as every person-creating
    # path in the application does it. `party.email` is a cache the trigger keeps
    # equal to the primary email contact, so seeding the column directly left
    # this account one email contact away from losing its address — and on a real
    # installation this account is the operator's own (#717). `seed_contact_types`
    # runs before anything reaches here, so `email_main` exists.
    set_primary_email_contact(db, person.party_id, details["email"])

    user = User(
        party_id=person.party_id,
        email=details["email"],
        password_hash=ph.hash(details["password"]),
        email_verified=True,
    )
    db.add(user)
    db.flush()

    assign_roles(db, user, *slugs)
    # Not left to the caller's next flush: `reset_club_data` decides what to
    # keep by reading `user_roles`, so an assignment still pending there is an
    # operator account that does not look like one yet.
    db.flush()
    return user


def create_staff_user(db, details: dict, role: str) -> None:
    """An account that administers the instance, and nothing more.

    No member record, no member number, no membership type: an operator is not
    a member of the club (#168). Where the same human is genuinely both, that
    is a second account with a second address — `users.email` is UNIQUE, so it
    is forced anyway — and no feature links the two.
    """
    if _converge_existing(db, details, role):
        return

    _create_account(db, details, role)
    print(f"  {role} user: created ({details['email']}, not a club member)")


def create_user_with_member(
    db, details: dict, role: str, membership_type: MembershipType
) -> None:
    """An account that belongs to a person in the club's member register."""
    if _converge_existing(db, details, role):
        return

    user = _create_account(db, details, role, MEMBER_SLUG)

    member_number = next_member_number(db)
    member = Member(
        party_id=user.party_id,
        membership_type_id=membership_type.id,
        member_number=member_number,
        status="active",
    )
    db.add(member)
    db.flush()

    print(f"  {role} user: created ({details['email']}, member #{member_number})")


def seed_activities(db, user_id: int) -> None:
    existing = db.query(Activity).count()
    if existing > 0:
        print(f"  Activities: already seeded ({existing} records)")
        return

    from datetime import datetime, timezone, timedelta

    now = datetime.now(timezone.utc)

    activities_data = [
        # --- Published activities with open registration ---
        {"name": "Summer Soccer Camp", "slug": "summer-soccer-camp", "short_description": "Intensive soccer training for youth", "description": "Week-long intensive soccer training for youth members. Professional coaches, daily matches, and skill workshops.", "starts_at": now + timedelta(days=90), "ends_at": now + timedelta(days=95), "registration_starts_at": now - timedelta(days=5), "registration_ends_at": now + timedelta(days=80), "location": "Main Stadium", "location_details": "Fields A and B", "min_participants": 10, "max_participants": 30, "min_age": 6, "max_age": 17, "status": "published", "tax_rate": 21.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [{"name": "Morning Only", "description": "9:00 - 13:00", "max_participants": 15, "display_order": 1}, {"name": "Full Day", "description": "9:00 - 17:00", "max_participants": 15, "display_order": 2}],
            "prices": [{"name": "Early Bird", "amount": 100.00, "is_default": False, "valid_from": now - timedelta(days=5), "valid_until": now + timedelta(days=30), "display_order": 1}, {"name": "General", "amount": 150.00, "is_default": True, "valid_from": now + timedelta(days=30), "valid_until": now + timedelta(days=80), "display_order": 2}]},
        {"name": "Yoga Workshop", "slug": "yoga-workshop", "short_description": "Weekend yoga for all levels", "description": "A relaxing weekend yoga workshop for all skill levels. Mats and equipment provided.", "starts_at": now + timedelta(days=45), "ends_at": now + timedelta(days=46), "registration_starts_at": now - timedelta(days=3), "registration_ends_at": now + timedelta(days=40), "location": "Wellness Center", "min_participants": 5, "max_participants": 20, "status": "published", "tax_rate": 10.00, "features": {"waiting_list": False}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Member Price", "amount": 25.00, "is_default": True, "display_order": 1}]},
        {"name": "Photography Course", "slug": "photography-course", "short_description": "8-week course for beginners", "description": "Photography course covering composition, lighting, and post-processing.", "starts_at": now + timedelta(days=60), "ends_at": now + timedelta(days=116), "registration_starts_at": now - timedelta(days=10), "registration_ends_at": now + timedelta(days=55), "location": "Art Studio", "min_participants": 8, "max_participants": 15, "status": "published", "tax_rate": 21.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 4320,
            "modalities": [{"name": "Weekday Evening", "description": "Tuesdays 18:00 - 20:00", "max_participants": 15, "display_order": 1}, {"name": "Weekend Morning", "description": "Saturdays 10:00 - 12:00", "max_participants": 15, "display_order": 2}],
            "prices": [{"name": "Full Course", "amount": 180.00, "is_default": True, "display_order": 1}]},
        {"name": "Swimming Lessons", "slug": "swimming-lessons", "short_description": "Learn to swim — all ages", "description": "Swimming lessons for beginners and intermediate swimmers. Certified instructors.", "starts_at": now + timedelta(days=30), "ends_at": now + timedelta(days=90), "registration_starts_at": now - timedelta(days=7), "registration_ends_at": now + timedelta(days=25), "location": "Municipal Pool", "min_participants": 6, "max_participants": 12, "status": "published", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [{"name": "Children (6-12)", "description": "Sat 10:00 - 11:00", "max_participants": 6, "display_order": 1}, {"name": "Adults", "description": "Sat 11:00 - 12:00", "max_participants": 6, "display_order": 2}],
            "prices": [{"name": "Monthly", "amount": 35.00, "is_default": True, "display_order": 1}]},
        {"name": "Cooking Class: Mediterranean", "slug": "cooking-mediterranean", "short_description": "Traditional Mediterranean cuisine", "description": "Hands-on cooking class featuring traditional Mediterranean recipes. Ingredients included.", "starts_at": now + timedelta(days=21), "ends_at": now + timedelta(days=21, hours=4), "registration_starts_at": now - timedelta(days=14), "registration_ends_at": now + timedelta(days=18), "location": "Community Kitchen", "min_participants": 8, "max_participants": 16, "status": "published", "tax_rate": 10.00, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [],
            "prices": [{"name": "Per Person", "amount": 45.00, "is_default": True, "display_order": 1}]},
        {"name": "Tennis Tournament", "slug": "tennis-tournament", "short_description": "Singles and doubles brackets", "description": "Annual club tennis tournament. Singles and doubles categories. Trophies and prizes.", "starts_at": now + timedelta(days=75), "ends_at": now + timedelta(days=77), "registration_starts_at": now - timedelta(days=2), "registration_ends_at": now + timedelta(days=65), "location": "Tennis Courts", "min_participants": 16, "max_participants": 32, "min_age": 14, "status": "published", "tax_rate": 21.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 4320,
            "modalities": [{"name": "Singles", "max_participants": 16, "display_order": 1}, {"name": "Doubles", "max_participants": 16, "display_order": 2}],
            "prices": [{"name": "Entry Fee", "amount": 20.00, "is_default": True, "display_order": 1}]},
        {"name": "Art Exhibition Opening", "slug": "art-exhibition-opening", "short_description": "Members art showcase", "description": "Opening night of the annual members art exhibition. Wine reception and guided tour.", "starts_at": now + timedelta(days=40), "ends_at": now + timedelta(days=40, hours=3), "registration_starts_at": now - timedelta(days=7), "registration_ends_at": now + timedelta(days=38), "location": "Gallery Hall", "min_participants": 20, "max_participants": 80, "status": "published", "tax_rate": None, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Free Entry", "amount": 0, "is_default": True, "display_order": 1}]},
        {"name": "First Aid Certification", "slug": "first-aid-certification", "short_description": "Official first aid course", "description": "Two-day certified first aid course. Certificate valid for 2 years.", "starts_at": now + timedelta(days=50), "ends_at": now + timedelta(days=51), "registration_starts_at": now - timedelta(days=5), "registration_ends_at": now + timedelta(days=45), "location": "Training Room B", "min_participants": 10, "max_participants": 20, "min_age": 16, "status": "published", "tax_rate": None, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [],
            "prices": [{"name": "Course Fee", "amount": 60.00, "is_default": True, "display_order": 1}]},
        {"name": "Kids Dance Party", "slug": "kids-dance-party", "short_description": "Fun dance event for children", "description": "Afternoon dance party with DJ, games, and snacks for kids.", "starts_at": now + timedelta(days=14), "ends_at": now + timedelta(days=14, hours=3), "registration_starts_at": now - timedelta(days=10), "registration_ends_at": now + timedelta(days=12), "location": "Main Hall", "min_participants": 15, "max_participants": 50, "max_age": 12, "status": "published", "tax_rate": None, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Entry", "amount": 5.00, "is_default": True, "display_order": 1}]},
        {"name": "Book Club: Spring Edition", "slug": "book-club-spring", "short_description": "Monthly book discussions", "description": "Join our book club for monthly discussions. April-June reading list.", "starts_at": now + timedelta(days=35), "ends_at": now + timedelta(days=95), "registration_starts_at": now - timedelta(days=5), "registration_ends_at": now + timedelta(days=30), "location": "Library Room", "min_participants": 5, "max_participants": 15, "status": "published", "tax_rate": None, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Free", "amount": 0, "is_default": True, "display_order": 1}]},
        {"name": "Mountain Hiking Trip", "slug": "mountain-hiking-trip", "short_description": "Guided hike to Montserrat", "description": "Full-day guided hiking trip to Montserrat. Transport and picnic lunch included.", "starts_at": now + timedelta(days=55), "ends_at": now + timedelta(days=55, hours=10), "registration_starts_at": now - timedelta(days=3), "registration_ends_at": now + timedelta(days=50), "location": "Montserrat Natural Park", "min_participants": 10, "max_participants": 25, "min_age": 12, "status": "published", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [{"name": "Easy Route", "description": "5km, 300m elevation", "max_participants": 15, "display_order": 1}, {"name": "Advanced Route", "description": "12km, 800m elevation", "max_participants": 10, "display_order": 2}],
            "prices": [{"name": "Per Person", "amount": 30.00, "is_default": True, "display_order": 1}]},
        {"name": "Chess Club Tournament", "slug": "chess-club-tournament", "short_description": "Monthly rated tournament", "description": "Monthly chess tournament with Swiss pairing. All levels welcome.", "starts_at": now + timedelta(days=28), "ends_at": now + timedelta(days=28, hours=5), "registration_starts_at": now - timedelta(days=10), "registration_ends_at": now + timedelta(days=25), "location": "Games Room", "min_participants": 8, "max_participants": 24, "status": "published", "tax_rate": None, "features": {"waiting_list": False}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Entry Fee", "amount": 5.00, "is_default": True, "display_order": 1}]},
        {"name": "Spanish Guitar Workshop", "slug": "spanish-guitar-workshop", "short_description": "Classical guitar for beginners", "description": "Learn the basics of classical Spanish guitar. Guitars available for loan.", "starts_at": now + timedelta(days=42), "ends_at": now + timedelta(days=84), "registration_starts_at": now - timedelta(days=5), "registration_ends_at": now + timedelta(days=38), "location": "Music Room", "min_participants": 4, "max_participants": 10, "status": "published", "tax_rate": 21.00, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [],
            "prices": [{"name": "6-Week Course", "amount": 120.00, "is_default": True, "display_order": 1}]},
        {"name": "Beach Volleyball League", "slug": "beach-volleyball-league", "short_description": "Summer beach volleyball", "description": "Weekly beach volleyball league. Teams of 4. June through August.", "starts_at": now + timedelta(days=80), "ends_at": now + timedelta(days=170), "registration_starts_at": now - timedelta(days=5), "registration_ends_at": now + timedelta(days=70), "location": "Beach Courts", "min_participants": 16, "max_participants": 40, "min_age": 16, "status": "published", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 4320,
            "modalities": [{"name": "Competitive", "max_participants": 20, "display_order": 1}, {"name": "Recreational", "max_participants": 20, "display_order": 2}],
            "prices": [{"name": "Season Pass", "amount": 50.00, "is_default": True, "display_order": 1}]},
        {"name": "Pottery Workshop", "slug": "pottery-workshop", "short_description": "Hands-on ceramics class", "description": "Learn wheel throwing and hand building techniques. All materials included.", "starts_at": now + timedelta(days=35), "ends_at": now + timedelta(days=63), "registration_starts_at": now - timedelta(days=7), "registration_ends_at": now + timedelta(days=30), "location": "Craft Studio", "min_participants": 4, "max_participants": 8, "status": "published", "tax_rate": 21.00, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [],
            "prices": [{"name": "4-Week Course", "amount": 95.00, "is_default": True, "display_order": 1}]},
        # --- Published: registration NOT YET OPEN ---
        {"name": "New Year's Gala 2027", "slug": "new-years-gala-2027", "short_description": "Ring in 2027 with style", "description": "Exclusive New Year's Eve gala with live music, dinner, and champagne toast at midnight.", "starts_at": now + timedelta(days=280), "ends_at": now + timedelta(days=280, hours=6), "registration_starts_at": now + timedelta(days=200), "registration_ends_at": now + timedelta(days=270), "location": "Grand Ballroom", "min_participants": 50, "max_participants": 200, "status": "published", "tax_rate": 10.00, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 4320,
            "modalities": [],
            "prices": [{"name": "Standard Ticket", "amount": 85.00, "is_default": True, "display_order": 1}, {"name": "VIP Table (8 seats)", "amount": 600.00, "is_default": False, "display_order": 2}]},
        {"name": "Autumn Photography Retreat", "slug": "autumn-photography-retreat", "short_description": "Weekend retreat in the countryside", "description": "Three-day photography retreat focusing on autumn landscapes. Accommodation and meals included.", "starts_at": now + timedelta(days=210), "ends_at": now + timedelta(days=213), "registration_starts_at": now + timedelta(days=120), "registration_ends_at": now + timedelta(days=200), "location": "Rural Retreat Center", "min_participants": 8, "max_participants": 16, "status": "published", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 10080,
            "modalities": [],
            "prices": [{"name": "Full Package", "amount": 320.00, "is_default": True, "display_order": 1}]},
        # --- Published: registration open but FULL (tiny capacity, filled by seed registrations) ---
        {"name": "Private Wine Tasting", "slug": "private-wine-tasting", "short_description": "Exclusive wine tasting evening", "description": "Intimate wine tasting session with sommelier. Very limited capacity.", "starts_at": now + timedelta(days=25), "ends_at": now + timedelta(days=25, hours=3), "registration_starts_at": now - timedelta(days=10), "registration_ends_at": now + timedelta(days=20), "location": "Wine Cellar", "min_participants": 1, "max_participants": 2, "status": "published", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [],
            "prices": [{"name": "Per Person", "amount": 55.00, "is_default": True, "display_order": 1}]},
        # --- Published: registration CLOSED ---
        {"name": "Spring Marathon 2026", "slug": "spring-marathon-2026", "short_description": "10K and half-marathon", "description": "Annual spring marathon through the city center. 10K and half-marathon distances available.", "starts_at": now + timedelta(days=10), "ends_at": now + timedelta(days=10, hours=6), "registration_starts_at": now - timedelta(days=60), "registration_ends_at": now - timedelta(days=5), "location": "City Center", "min_participants": 50, "max_participants": 500, "status": "published", "tax_rate": None, "features": {}, "allow_self_cancellation": False,
            "modalities": [{"name": "10K", "max_participants": 300, "display_order": 1}, {"name": "Half Marathon", "max_participants": 200, "display_order": 2}],
            "prices": [{"name": "Entry Fee", "amount": 25.00, "is_default": True, "display_order": 1}]},
        {"name": "Easter Egg Hunt", "slug": "easter-egg-hunt-2026", "short_description": "Family fun egg hunt", "description": "Annual Easter egg hunt in the park. Prizes for all age categories.", "starts_at": now + timedelta(days=5), "ends_at": now + timedelta(days=5, hours=3), "registration_starts_at": now - timedelta(days=30), "registration_ends_at": now - timedelta(days=2), "location": "Central Park", "max_age": 14, "min_participants": 20, "max_participants": 80, "status": "published", "tax_rate": None, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Free", "amount": 0, "is_default": True, "display_order": 1}]},
        # --- Draft activities ---
        {"name": "Annual Gala Dinner", "slug": "annual-gala-dinner", "short_description": "Annual celebration with dinner and awards", "description": "Join us for the annual gala dinner. Live music, awards ceremony, and three-course dinner.", "starts_at": now + timedelta(days=120), "ends_at": now + timedelta(days=120, hours=5), "registration_starts_at": now + timedelta(days=30), "registration_ends_at": now + timedelta(days=110), "location": "Grand Ballroom Hotel", "min_participants": 50, "max_participants": 200, "status": "draft", "tax_rate": 10.00, "features": {}, "allow_self_cancellation": False,
            "modalities": [],
            "prices": [{"name": "Standard Ticket", "amount": 75.00, "is_default": True, "display_order": 1}, {"name": "VIP Table (10 seats)", "amount": 650.00, "is_default": False, "display_order": 2}]},
        {"name": "Halloween Party", "slug": "halloween-party", "short_description": "Costume party for all ages", "description": "Annual Halloween costume party with prizes, music, and themed food.", "starts_at": now + timedelta(days=200), "ends_at": now + timedelta(days=200, hours=5), "registration_starts_at": now + timedelta(days=150), "registration_ends_at": now + timedelta(days=195), "location": "Main Hall", "min_participants": 30, "max_participants": 100, "status": "draft", "tax_rate": 10.00, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Entry", "amount": 10.00, "is_default": True, "display_order": 1}]},
        {"name": "Winter Skiing Trip", "slug": "winter-skiing-trip", "short_description": "Weekend ski trip to Pyrenees", "description": "Two-day skiing trip with transport, accommodation, and ski pass.", "starts_at": now + timedelta(days=250), "ends_at": now + timedelta(days=252), "registration_starts_at": now + timedelta(days=180), "registration_ends_at": now + timedelta(days=240), "location": "La Molina Ski Resort", "min_participants": 20, "max_participants": 45, "min_age": 10, "status": "draft", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 4320,
            "modalities": [{"name": "Beginner Package", "description": "Includes equipment rental and lessons", "max_participants": 20, "display_order": 1}, {"name": "Experienced", "description": "Ski pass only", "max_participants": 25, "display_order": 2}],
            "prices": [{"name": "Full Package", "amount": 250.00, "is_default": True, "display_order": 1}, {"name": "Transport Only", "amount": 80.00, "is_default": False, "display_order": 2}]},
        {"name": "Summer Camp 2027", "slug": "summer-camp-2027", "short_description": "Two-week youth summer camp", "description": "Full summer camp program with sports, arts, and outdoor activities.", "starts_at": now + timedelta(days=300), "ends_at": now + timedelta(days=314), "registration_starts_at": now + timedelta(days=200), "registration_ends_at": now + timedelta(days=285), "location": "Camp Grounds", "min_participants": 30, "max_participants": 60, "min_age": 8, "max_age": 16, "status": "draft", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 10080,
            "modalities": [{"name": "Week 1 Only", "max_participants": 60, "display_order": 1}, {"name": "Week 2 Only", "max_participants": 60, "display_order": 2}, {"name": "Both Weeks", "max_participants": 40, "display_order": 3}],
            "prices": [{"name": "One Week", "amount": 350.00, "is_default": True, "display_order": 1}, {"name": "Two Weeks", "amount": 600.00, "is_default": False, "display_order": 2}]},
        # --- Archived/cancelled activities ---
        {"name": "Spring 5K Run", "slug": "spring-5k-run", "short_description": "Community fun run", "description": "Annual spring 5K run through the park. Medals for all finishers.", "starts_at": now - timedelta(days=30), "ends_at": now - timedelta(days=30, hours=-3), "registration_starts_at": now - timedelta(days=90), "registration_ends_at": now - timedelta(days=35), "location": "City Park", "min_participants": 20, "max_participants": 100, "status": "archived", "tax_rate": None, "features": {}, "allow_self_cancellation": False,
            "modalities": [],
            "prices": [{"name": "Registration", "amount": 15.00, "is_default": True, "display_order": 1}]},
        {"name": "Winter Concert", "slug": "winter-concert", "short_description": "Holiday music concert", "description": "End-of-year concert featuring the club choir and guest musicians.", "starts_at": now - timedelta(days=90), "ends_at": now - timedelta(days=90, hours=-3), "registration_starts_at": now - timedelta(days=150), "registration_ends_at": now - timedelta(days=95), "location": "Auditorium", "min_participants": 30, "max_participants": 150, "status": "archived", "tax_rate": None, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Free Entry", "amount": 0, "is_default": True, "display_order": 1}]},
        {"name": "Indoor Basketball League", "slug": "indoor-basketball-cancelled", "short_description": "Weekly basketball league", "description": "Indoor basketball league cancelled due to facility renovation.", "starts_at": now + timedelta(days=60), "ends_at": now + timedelta(days=150), "registration_starts_at": now - timedelta(days=30), "registration_ends_at": now + timedelta(days=50), "location": "Sports Hall", "min_participants": 20, "max_participants": 40, "status": "cancelled", "tax_rate": 10.00, "features": {"waiting_list": True}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 2880,
            "modalities": [],
            "prices": [{"name": "Season Pass", "amount": 40.00, "is_default": True, "display_order": 1}]},
        {"name": "Painting Workshop: Watercolors", "slug": "painting-watercolors-cancelled", "short_description": "Watercolor techniques", "description": "Cancelled — instructor unavailable. Will be rescheduled.", "starts_at": now + timedelta(days=20), "ends_at": now + timedelta(days=48), "registration_starts_at": now - timedelta(days=20), "registration_ends_at": now + timedelta(days=15), "location": "Art Studio", "min_participants": 6, "max_participants": 12, "status": "cancelled", "tax_rate": 21.00, "features": {}, "allow_self_cancellation": True, "self_cancellation_deadline_minutes": 1440,
            "modalities": [],
            "prices": [{"name": "Course Fee", "amount": 85.00, "is_default": True, "display_order": 1}]},
    ]

    count = 0
    for act_data in activities_data:
        modalities_data = act_data.pop("modalities")
        prices_data = act_data.pop("prices")

        # The seeded catalogue stands for a club that was running before
        # pay-to-confirm (#591): its activities are legacy, as the upgrade stamps
        # them, and the registrations seeded into them were confirmed under that
        # flow. The drafts and the wine tasting, which has no registrations, show
        # the new flow instead.
        new_flow = act_data["status"] == "draft" or act_data["slug"] == "private-wine-tasting"
        activity = Activity(
            **act_data,
            created_by=user_id,
            payment_flow="pay_to_confirm" if new_flow else "legacy",
            payment_methods=["cash"] if new_flow else [],
        )
        db.add(activity)
        db.flush()

        for mod_data in modalities_data:
            db.add(ActivityModality(activity_id=activity.id, **mod_data))
        db.flush()

        for price_data in prices_data:
            db.add(ActivityPrice(activity_id=activity.id, **price_data))
        db.flush()

        count += 1

    # Set sample cover image for Summer Soccer Camp
    _seed_sample_cover_image(db)

    print(f"  Activities: created {count} activities with modalities and prices")


def _seed_sample_cover_image(db) -> None:
    """Copy sample cover image to storage for Summer Soccer Camp."""
    import shutil

    fixtures_dir = Path(__file__).parent / "fixtures"
    sample_image = fixtures_dir / "summer camp.jpeg"
    if not sample_image.exists():
        return

    soccer_camp = db.query(Activity).filter(Activity.slug == "summer-soccer-camp").first()
    if not soccer_camp or soccer_camp.image_url:
        return

    from app.core.config import settings

    storage_dir = Path(settings.STORAGE_LOCAL_PATH) / "activities" / str(soccer_camp.id)
    storage_dir.mkdir(parents=True, exist_ok=True)
    dest = storage_dir / "cover.jpeg"
    shutil.copy2(str(sample_image), str(dest))

    soccer_camp.image_url = f"/uploads/activities/{soccer_camp.id}/cover.jpeg"
    db.flush()
    print(f"  Cover image: set for '{soccer_camp.name}'")


# The seeded addresses all sit on examplee6e3b1.com, which is deliberately a
# domain nobody owns — checked unregistered when it was chosen, and the random
# suffix is what keeps it that way.
#
# They used to be @test.com. That is a REAL registered domain, not a reserved
# one: RFC 2606 reserves example.com/.org/.net and the .test TLD, but test.com
# belongs to someone. Any environment with a working mail transport — a staging
# box, a demo instance, an evaluation install someone left running — would send
# welcome mail, payment reminders and announcements to a stranger's domain, and
# burn the sender reputation of the domain doing it.
#
# Do not "tidy" these back to test.com or to a domain you have not checked.
TEST_ACCOUNTS = [
    {
        "first_name": "Super",
        "last_name": "Admin",
        "email": "super@examplee6e3b1.com",
        "password": "TestSuper1!",
        "role": "super_admin",
    },
    {
        "first_name": "Org",
        "last_name": "Admin",
        "email": "admin@examplee6e3b1.com",
        "password": "TestAdmin1!",
        "role": "admin",
    },
    {
        "first_name": "Test",
        "last_name": "Member",
        "email": "member@examplee6e3b1.com",
        "password": "TestMember1!",
        "role": "member",
    },
    {
        "first_name": "Club",
        "last_name": "Treasurer",
        "email": "treasurer@examplee6e3b1.com",
        "password": "TestTreasurer1!",
        "role": "treasurer",
    },
    {
        # The member-card specs need a member who actually holds a card, and
        # `member@` cannot be one: it sits on the default `registered` tier,
        # which issues no card by design (#519), and 21 specs log in as it, so
        # moving it would change the tier that now also drives per-type activity
        # pricing (#427). A second account costs nothing and keeps both paths
        # testable — `member@` proves the card is withheld, this one proves it
        # is issued.
        #
        # This address used to carry a constraint: it must not contain
        # `member@examplee6e3b1.com` as a substring, because five specs across
        # payments and receipts resolved it with `?search=` and took `items[0]`,
        # so the original `card-member@` matched both and handed them the wrong
        # member. That rule was load-bearing, unenforced, and written down only
        # here, where nobody adding an account had reason to look.
        #
        # It no longer applies: those specs match the address exactly and name
        # the account in their assertion (#520). A new seeded address may be
        # spelled however reads best.
        "first_name": "Card",
        "last_name": "Holder",
        "email": "cardholder@examplee6e3b1.com",
        "password": "TestCardMember1!",
        "role": "member",
        "membership_type_slug": "full-member",
    },
    {
        # Exists only to be mutated by role-assignment.cy.ts (#185). That spec
        # used to toggle roles on `member@` directly, which raced any spec
        # asserting on `member@`'s own nav or permissions under parallel
        # workers. No spec should ever log in as this account.
        "first_name": "Role",
        "last_name": "AssignmentTarget",
        "email": "role-assignment@examplee6e3b1.com",
        "password": "TestRoleAssignment1!",
        "role": "member",
    },
    {
        # Exists only to be locked and unlocked by roles/account-lock.cy.ts
        # (#518), and for the same reason as the account above it. A lock is
        # per-user state, not a global setting, so it needs no pinned worker —
        # but locking a shared account would stop every other worker signing in
        # as it, which is the #185 race in a form that fails harder. No spec
        # should ever log in as this account.
        "first_name": "Lock",
        "last_name": "Target",
        "email": "lock-target@examplee6e3b1.com",
        "password": "TestLockTarget1!",
        "role": "member",
    },
]

# A deliberately narrow custom role. The three system roles cannot express a
# partial admin, so nothing else in the seed exercises the permission model's
# actual point — nor the permission-driven nav, which has no other way to be
# tested end to end.
NARROW_ROLE = {
    "slug": "treasurer",
    "name": "Tesorero",
    "description": "Solo facturación: recibos, mandatos y remesas.",
    "permission_keys": ["billing.read", "billing.write", "billing.run"],
}


def seed_narrow_role(db) -> None:
    existing = db.query(Role).filter_by(slug=NARROW_ROLE["slug"]).first()
    if existing:
        print(f"  custom role: already exists ({NARROW_ROLE['slug']})")
        return

    role = Role(
        slug=NARROW_ROLE["slug"],
        name=NARROW_ROLE["name"],
        description=NARROW_ROLE["description"],
        is_system=False,
    )
    role.permissions = [
        RolePermission(permission_key=key) for key in NARROW_ROLE["permission_keys"]
    ]
    db.add(role)
    db.flush()
    print(f"  custom role: created ({NARROW_ROLE['slug']})")

# Extra members for realistic registration data (--test only)
EXTRA_MEMBERS = [
    {"first_name": "María", "last_name": "García", "email": "maria@examplee6e3b1.com", "date_of_birth": "1990-05-12"},
    {"first_name": "Joan", "last_name": "Puig", "email": "joan@examplee6e3b1.com", "date_of_birth": "1985-11-03"},
    {"first_name": "Laura", "last_name": "Martínez", "email": "laura@examplee6e3b1.com", "date_of_birth": "2000-08-22"},
    {"first_name": "Carlos", "last_name": "López", "email": "carlos@examplee6e3b1.com", "date_of_birth": "1978-02-14"},
    {"first_name": "Anna", "last_name": "Ferrer", "email": "anna@examplee6e3b1.com", "date_of_birth": "1995-07-30"},
    {"first_name": "Marta", "last_name": "Soler", "email": "marta@examplee6e3b1.com", "date_of_birth": "1992-01-18"},
    {"first_name": "Jordi", "last_name": "Vidal", "email": "jordi@examplee6e3b1.com", "date_of_birth": "1988-09-25"},
    {"first_name": "Elena", "last_name": "Ruiz", "email": "elena@examplee6e3b1.com", "date_of_birth": "1997-03-07"},
    {"first_name": "Àlex", "last_name": "Serra", "email": "alex@examplee6e3b1.com", "date_of_birth": "2001-06-14"},
    {"first_name": "Nuria", "last_name": "Blanch", "email": "nuria@examplee6e3b1.com", "date_of_birth": "1983-12-02"},
    {"first_name": "Marc", "last_name": "Roca", "email": "marc@examplee6e3b1.com", "date_of_birth": "1975-04-19"},
    {"first_name": "Carla", "last_name": "Pons", "email": "carla@examplee6e3b1.com", "date_of_birth": "1999-10-08"},
    {"first_name": "Pau", "last_name": "Mas", "email": "pau@examplee6e3b1.com", "date_of_birth": "1991-07-21"},
    {"first_name": "Laia", "last_name": "Font", "email": "laia@examplee6e3b1.com", "date_of_birth": "1986-02-28"},
    {"first_name": "Oriol", "last_name": "Casals", "email": "oriol@examplee6e3b1.com", "date_of_birth": "1994-11-15"},
    {"first_name": "Gemma", "last_name": "Rovira", "email": "gemma@examplee6e3b1.com", "date_of_birth": "1980-08-04"},
    {"first_name": "Arnau", "last_name": "Bosch", "email": "arnau@examplee6e3b1.com", "date_of_birth": "2002-01-30"},
    {"first_name": "Sílvia", "last_name": "Esteve", "email": "silvia@examplee6e3b1.com", "date_of_birth": "1993-05-22"},
    {"first_name": "David", "last_name": "Navarro", "email": "david@examplee6e3b1.com", "date_of_birth": "1976-09-11"},
    {"first_name": "Montse", "last_name": "Costa", "email": "montse@examplee6e3b1.com", "date_of_birth": "1989-04-03"},
    {"first_name": "Ferran", "last_name": "Aguilar", "email": "ferran@examplee6e3b1.com", "date_of_birth": "1998-12-17"},
    {"first_name": "Aina", "last_name": "Torrent", "email": "aina@examplee6e3b1.com", "date_of_birth": "1984-06-09"},
]


def seed_extra_members(db, default_membership_type: MembershipType) -> list[Member]:
    """Create extra member accounts for realistic test data."""
    # Get all membership types for variety
    all_types = db.query(MembershipType).filter(MembershipType.is_active.is_(True)).all()
    type_ids = [mt.id for mt in all_types] if all_types else [default_membership_type.id]

    # Assign varied statuses for realism
    statuses = ["active"] * 16 + ["pending"] * 3 + ["suspended"] * 1 + ["expired"] * 2

    members = []
    for i, data in enumerate(EXTRA_MEMBERS):
        existing = db.query(User).filter_by(email=data["email"]).first()
        if existing:
            member = db.query(Member).filter(Member.party_id == existing.party_id).first()
            if member:
                members.append(member)
            continue

        person = Person(
            first_name=data["first_name"],
            last_name=data["last_name"],
            date_of_birth=data.get("date_of_birth"),
        )
        db.add(person)
        db.flush()
        # Through the contact, not onto the column (#717) — see `_create_account`.
        set_primary_email_contact(db, person.party_id, data["email"])

        user = User(
            party_id=person.party_id,
            email=data["email"],
            password_hash=ph.hash("TestMember1!"),
            email_verified=True,
        )
        db.add(user)
        db.flush()

        # Permissions come from user_roles, so without this the account
        # authenticates and then gets 403 on its own portal. These are members,
        # so `member` is named explicitly — it is no longer a floor every
        # account gets (#168).
        assign_roles(db, user, MEMBER_SLUG)

        member_number = next_member_number(db)
        status = statuses[i % len(statuses)]
        member = Member(
            party_id=person.party_id,
            membership_type_id=type_ids[i % len(type_ids)],
            member_number=member_number,
            status=status,
        )
        db.add(member)
        db.flush()
        members.append(member)

    if members:
        print(f"  Extra members: {len(members)} members ready")
    return members


# Sample contacts for a few members.
#
# María's `email_main` row is not decoration, and it has to stay primary and
# stay ahead of her `email_work` row. `trg_party_email_from_contact` keeps
# `party.email` equal to the party's *primary* email contact, and a party
# with no primary one resolves to NULL — so writing her secondary work
# address wiped the address the club holds for her. `seed_sepa_data` then
# looks her up by `Person.email`, finds nothing, and skips her mandate,
# which is what two mandate specs assert she has.
#
# This keeps the seed honest about the invariant `c8e4a7b2f193` established
# and nothing since maintains. **The defect itself is #717**, and it is not
# fixed here: every other seeded party still has an address with no primary
# email contact, and is one email contact away from the same loss. Only
# María is given one because only María is given a secondary email.
#
# It stayed invisible because #709 meant `email_work` did not exist on an
# installation created on v3.0.1 or later, so the contact was skipped and
# the trigger never fired. This commit creates the type.
MEMBER_CONTACTS = [
    ("maria@examplee6e3b1.com", "maria@examplee6e3b1.com", "email_main", True),
    ("maria@examplee6e3b1.com", "+34 612 345 678", "phone_mobile", True),
    ("maria@examplee6e3b1.com", "maria.garcia@work.com", "email_work", False),
    ("joan@examplee6e3b1.com", "+34 623 456 789", "phone_mobile", True),
    ("carlos@examplee6e3b1.com", "+34 634 567 890", "phone_mobile", True),
    ("laura@examplee6e3b1.com", "+34 645 678 901", "phone_mobile", True),
    ("david@examplee6e3b1.com", "+34 656 789 012", "phone_mobile", True),
]


def seed_member_contacts(db) -> None:
    """Add sample contacts and bank IBANs for test members."""
    contact_data = MEMBER_CONTACTS

    count = 0
    for email, value, type_code, is_primary in contact_data:
        person = db.query(Person).filter(Person.email == email).first()
        if not person:
            continue
        ct = db.query(ContactType).filter(ContactType.code == type_code).first()
        existing = db.query(Contact).filter(
            Contact.party_id == person.party_id,
            Contact.value == value,
        ).first()
        if existing:
            continue
        db.add(Contact(
            party_id=person.party_id,
            contact_type_id=ct.id if ct else None,
            value=value,
            is_primary=is_primary,
        ))
        count += 1

    # Add bank IBANs, payment method, holder name for a few members
    iban_data = [
        ("maria@examplee6e3b1.com", "ES6621000418401234567891", "CAIXESBBXXX", "María García"),
        ("joan@examplee6e3b1.com", "ES7920385778983000760236", "CAIXESBBXXX", "Joan Puig"),
        ("carlos@examplee6e3b1.com", "ES9121000418450200051332", "CAIXESBBXXX", "Carlos López"),
    ]
    for email, iban, bic, holder in iban_data:
        person = db.query(Person).filter(Person.email == email).first()
        if person and not person.bank_iban:
            person.bank_iban = iban
            person.bank_bic = bic
            person.bank_holder_name = holder
            person.payment_method = "direct_debit"

    # Set gender for test members
    gender_data = [
        ("maria@examplee6e3b1.com", "female"),
        ("joan@examplee6e3b1.com", "male"),
        ("carlos@examplee6e3b1.com", "male"),
        ("laura@examplee6e3b1.com", "female"),
        ("anna@examplee6e3b1.com", "female"),
        ("marta@examplee6e3b1.com", "female"),
        ("jordi@examplee6e3b1.com", "male"),
        ("elena@examplee6e3b1.com", "female"),
        ("alex@examplee6e3b1.com", "non_binary"),
    ]
    for email, gender in gender_data:
        person = db.query(Person).filter(Person.email == email).first()
        if person and not person.gender:
            person.gender = gender

    db.flush()
    print(f"  Member contacts: {count} contacts + {len(iban_data)} bank details + {len(gender_data)} genders")


def seed_registrations(db) -> None:
    """Create sample registrations across activities."""
    existing = db.query(Registration).count()
    if existing > 0:
        print(f"  Registrations: already seeded ({existing} records)")
        return

    from datetime import datetime, timezone

    # Get published activities and members
    activities = db.query(Activity).filter(Activity.status == "published").order_by(Activity.id).all()
    # Ordered, because which members are registered and which activity is
    # "first" is a contract with the e2e suite: an unordered scan returns rows in
    # heap order, which after `reset_club_data` is no longer insertion order, and
    # an adult then lands in the kids' activity the age specs expect to refuse.
    members = db.query(Member).filter(Member.status == "active").order_by(Member.id).all()

    if len(activities) < 2 or len(members) < 3:
        print("  Registrations: not enough activities/members to seed")
        return

    count = 0
    cancelled_one = False

    # Find test member (member@examplee6e3b1.com) — limit to 3 registrations so some activities remain unregistered for testing
    test_member_user = db.query(User).filter(User.email == "member@examplee6e3b1.com").first()
    test_member = db.query(Member).filter(Member.party_id == test_member_user.party_id).first() if test_member_user else None
    test_member_reg_count = 0
    test_member_max_regs = 3
    # The eligibility specs open these as the test member and expect the
    # registration form, or its refusal, rather than "already registered".
    test_member_unregistered = {"Summer Soccer Camp", "Chess Club Tournament"}

    for activity in activities:
        prices = db.query(ActivityPrice).filter(
            ActivityPrice.activity_id == activity.id,
            ActivityPrice.is_active.is_(True),
        ).all()
        if not prices:
            continue

        default_price = next((p for p in prices if p.is_default), prices[0])

        modalities = db.query(ActivityModality).filter(
            ActivityModality.activity_id == activity.id,
            ActivityModality.is_active.is_(True),
        ).all()

        # Register a varying number of members per activity
        max_to_register = min(len(members), activity.max_participants, 10)
        members_to_register = members[:max_to_register]

        for i, member in enumerate(members_to_register):
            # The test member keeps its cap and stays out of the activities above
            if test_member and member.id == test_member.id and (
                test_member_reg_count >= test_member_max_regs
                or activity.name in test_member_unregistered
            ):
                continue
            # Check not already registered
            exists = db.query(Registration).filter(
                Registration.activity_id == activity.id,
                Registration.party_id == member.party_id,
            ).first()
            if exists:
                continue

            # Alternate modalities if available
            modality_id = modalities[i % len(modalities)].id if modalities else None

            # Determine status: most confirmed, last one waitlisted, one cancelled across all activities
            if i == len(members_to_register) - 1 and activity.features and activity.features.get("waiting_list"):
                status = "waitlist"
            elif not cancelled_one and i == len(members_to_register) - 2 and len(members_to_register) >= 3:
                status = "cancelled"
                cancelled_one = True
            else:
                status = "confirmed"

            reg = Registration(
                activity_id=activity.id,
                party_id=member.party_id,
                modality_id=modality_id,
                price_id=default_price.id,
                status=status,
                member_notes=f"Seeded registration #{count + 1}" if i == 0 else None,
            )
            if status == "cancelled":
                admin_user = db.query(User).join(User.roles).filter(Role.slug == "admin").first()
                reg.cancelled_at = datetime.now(timezone.utc)
                reg.cancelled_by = admin_user.id if admin_user else None
                reg.cancelled_reason = "Schedule conflict"

            db.add(reg)
            db.flush()

            # Update counters
            if status == "confirmed":
                activity.current_participants = (activity.current_participants or 0) + 1
                if modality_id:
                    mod = db.query(ActivityModality).filter(ActivityModality.id == modality_id).first()
                    if mod:
                        mod.current_participants = (mod.current_participants or 0) + 1
                default_price.current_registrations = (default_price.current_registrations or 0) + 1
            elif status == "waitlist":
                activity.waitlist_count = (activity.waitlist_count or 0) + 1

            # Track test member registrations
            if test_member and member.id == test_member.id and status != "cancelled":
                test_member_reg_count += 1

            count += 1

    db.flush()
    print(f"  Registrations: created {count} registrations (confirmed, waitlisted, cancelled)")


def seed_discount_codes(db) -> None:
    """Create sample discount codes for published activities."""
    existing = db.query(DiscountCode).count()
    if existing > 0:
        print(f"  Discount codes: already seeded ({existing} records)")
        return

    from datetime import datetime, timezone, timedelta
    now = datetime.now(timezone.utc)

    activities = db.query(Activity).filter(Activity.status == "published").order_by(Activity.id).all()
    count = 0
    first_activity = True

    for activity in activities:
        # Percentage code for every published activity
        db.add(DiscountCode(
            activity_id=activity.id,
            code="WELCOME10",
            description="Welcome discount — 10% off",
            discount_type="percentage",
            discount_value=10,
            max_uses=50,
            current_uses=0,
            valid_from=now - timedelta(days=5),
            valid_until=now + timedelta(days=180),
            is_active=True,
        ))
        count += 1

        # Fixed amount code for the first activity (Summer Soccer Camp) only
        if first_activity:
            first_activity = False
            db.add(DiscountCode(
                activity_id=activity.id,
                code="SUMMER25",
                description="Summer special — 25 EUR off",
                discount_type="fixed",
                discount_value=25,
                max_uses=10,
                current_uses=0,
                valid_from=now - timedelta(days=5),
                valid_until=now + timedelta(days=90),
                is_active=True,
            ))
            count += 1

            # Expired code for testing
            db.add(DiscountCode(
                activity_id=activity.id,
                code="EXPIRED5",
                description="Expired promo",
                discount_type="percentage",
                discount_value=5,
                max_uses=100,
                current_uses=3,
                valid_from=now - timedelta(days=60),
                valid_until=now - timedelta(days=1),
                is_active=True,
            ))
            count += 1

    db.flush()
    print(f"  Discount codes: created {count} codes across {len(activities)} activities")


def seed_consents(db) -> None:
    """Create sample activity consents for published activities."""
    existing = db.query(ActivityConsent).count()
    if existing > 0:
        print(f"  Activity consents: already seeded ({existing} records)")
        return

    activities = db.query(Activity).filter(Activity.status == "published").order_by(Activity.id).all()
    count = 0

    for activity in activities:
        # Mandatory liability waiver for every published activity
        db.add(ActivityConsent(
            activity_id=activity.id,
            title="Exoneració de responsabilitat",
            content="Reconec que la participació en aquesta activitat comporta riscos inherents. "
                    "Accepto la plena responsabilitat de qualsevol lesió o dany que pugui ocórrer durant l'activitat. "
                    "Eximeixo l'organització i el seu personal de qualsevol responsabilitat.",
            is_mandatory=True,
            display_order=1,
            is_active=True,
        ))
        count += 1

        # Optional image rights consent
        db.add(ActivityConsent(
            activity_id=activity.id,
            title="Drets d'imatge",
            content="Consento l'ús de fotografies i vídeos presos durant aquesta activitat "
                    "amb finalitats promocionals al lloc web i xarxes socials de l'organització.",
            is_mandatory=False,
            display_order=2,
            is_active=True,
        ))
        count += 1

    # Add a GDPR-style mandatory consent to the first activity
    if activities:
        db.add(ActivityConsent(
            activity_id=activities[0].id,
            title="Consentiment de tractament de dades",
            content="Consento el tractament de les meves dades personals (nom, informació de contacte, "
                    "dades relacionades amb la salut si escau) amb la finalitat de gestionar la meva inscripció "
                    "i participació en aquesta activitat, d'acord amb el RGPD.",
            is_mandatory=True,
            display_order=3,
            is_active=True,
        ))
        count += 1

    db.flush()
    print(f"  Activity consents: created {count} consents across {len(activities)} activities")


def seed_attachment_types(db) -> None:
    """Create sample attachment type requirements for published activities."""
    existing = db.query(ActivityAttachmentType).count()
    if existing > 0:
        print(f"  Attachment types: already seeded ({existing} records)")
        return

    activities = db.query(Activity).filter(Activity.status == "published").order_by(Activity.id).all()
    count = 0

    # Add medical certificate requirement to sport-related activities (first one)
    if activities:
        db.add(ActivityAttachmentType(
            activity_id=activities[0].id,
            name="Certificat mèdic",
            description="Un certificat mèdic que confirmi l'aptitud per participar en activitats físiques. Ha d'haver estat emès en els últims 12 mesos.",
            allowed_extensions=["pdf", "jpg", "jpeg", "png"],
            max_file_size_mb=5,
            is_mandatory=True,
            display_order=1,
            is_active=True,
        ))
        count += 1

        # Optional ID photo
        db.add(ActivityAttachmentType(
            activity_id=activities[0].id,
            name="Foto d'identitat",
            description="Una foto tipus carnet per a l'acreditació del participant.",
            allowed_extensions=["jpg", "jpeg", "png"],
            max_file_size_mb=2,
            is_mandatory=False,
            display_order=2,
            is_active=True,
        ))
        count += 1

    # Add insurance document for any activity with modalities (likely sports)
    activities_with_modalities = [a for a in activities if db.query(ActivityModality).filter(
        ActivityModality.activity_id == a.id
    ).count() > 0]

    for activity in activities_with_modalities[1:2]:  # second modality-based activity if exists
        db.add(ActivityAttachmentType(
            activity_id=activity.id,
            name="Document d'assegurança",
            description="Justificant d'assegurança de responsabilitat civil o assegurança esportiva.",
            allowed_extensions=["pdf"],
            max_file_size_mb=5,
            is_mandatory=True,
            display_order=1,
            is_active=True,
        ))
        count += 1

    db.flush()
    print(f"  Attachment types: created {count} types across published activities")


def seed_registration_consents(db) -> None:
    """Create consent acceptances for existing registrations."""
    existing = db.query(RegistrationConsent).count()
    if existing > 0:
        print(f"  Registration consents: already seeded ({existing} records)")
        return

    registrations = db.query(Registration).filter(
        Registration.status.in_(["confirmed", "waitlist"])
    ).all()

    count = 0
    for reg in registrations:
        consents = db.query(ActivityConsent).filter(
            ActivityConsent.activity_id == reg.activity_id,
            ActivityConsent.is_active.is_(True),
        ).all()

        for consent in consents:
            # Accept all mandatory consents; accept optional ones ~50% of the time
            accept = consent.is_mandatory or (reg.id % 2 == 0)
            db.add(RegistrationConsent(
                registration_id=reg.id,
                activity_consent_id=consent.id,
                accepted=accept,
            ))
            count += 1

    db.flush()
    print(f"  Registration consents: created {count} consent records for existing registrations")


def seed_billing_data(db) -> None:
    """Create sample concepts and receipts for billing testing."""
    from datetime import date, timedelta
    from decimal import Decimal

    existing = db.query(Concept).count()
    if existing > 0:
        print(f"  Billing: already seeded ({existing} concepts)")
        return

    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    admin = db.query(User).join(User.roles).filter(Role.slug == "admin").first()
    created_by = admin.id if admin else None

    # --- Concepts ---
    concepts = {
        "full": Concept(name="Quota Full Member — Anual", code="membership-full-member", concept_type="membership", default_amount=600.00, vat_rate=21.00),
        "student": Concept(name="Quota Student — Anual", code="membership-student", concept_type="membership", default_amount=300.00, vat_rate=21.00),
        "youth": Concept(name="Quota Youth — Anual", code="membership-youth", concept_type="membership", default_amount=180.00, vat_rate=10.00),
        "senior": Concept(name="Quota Senior — Anual", code="membership-senior", concept_type="membership", default_amount=360.00, vat_rate=21.00),
        "activity": Concept(name="Inscripció Activitat", code="activity-registration", concept_type="activity", default_amount=0, vat_rate=21.00),
        "manual": Concept(name="Altres Conceptes", code="manual-other", concept_type="manual", default_amount=0, vat_rate=21.00),
    }
    for c in concepts.values():
        db.add(c)
    db.flush()
    print(f"  Concepts: created {len(concepts)}")

    # --- Receipts ---
    today = date.today()
    year = today.year
    prefix = org.invoice_prefix or "FAC"
    period_start = date(year, 1, 1)
    period_end = date(year, 12, 31)
    seq = 1

    def next_number():
        nonlocal seq
        num = f"{prefix}-{year}-{seq:04d}"
        seq += 1
        return num

    # Get members with their types for realistic data
    members_data = (
        db.query(Member, MembershipType, Person)
        .join(MembershipType, Member.membership_type_id == MembershipType.id)
        .join(Person, Member.party_id == Person.party_id)
        .filter(Member.is_active.is_(True))
        .limit(20)
        .all()
    )

    receipt_count = 0

    # Map membership type slugs to concept keys
    slug_to_concept = {
        "full-member": "full",
        "student": "student",
        "youth": "youth",
        "senior": "senior",
    }

    for member, mtype, person in members_data:
        concept_key = slug_to_concept.get(mtype.slug)
        if not concept_key or concept_key not in concepts:
            concept_key = "full"
        concept = concepts[concept_key]
        base = Decimal(str(concept.default_amount))
        if base <= 0:
            base = Decimal(str(mtype.base_price)) if mtype.base_price else Decimal("50")
        vat_rate = Decimal(str(concept.vat_rate))
        vat = (base * vat_rate / Decimal("100")).quantize(Decimal("0.01"))
        total = base + vat

        desc = f"{mtype.name} — {person.first_name} {person.last_name}"

        # Determine status: distribute across statuses for realistic data
        idx = receipt_count % 12
        if idx < 5:
            status, pay_method, pay_date = "paid", "direct_debit", today - timedelta(days=30)
        elif idx < 7:
            status, pay_method, pay_date = "emitted", None, None
        elif idx == 7:
            status, pay_method, pay_date = "overdue", None, None
        elif idx == 8:
            status, pay_method, pay_date = "returned", None, None
        elif idx == 9:
            status, pay_method, pay_date = "cancelled", None, None
        elif idx == 10:
            status, pay_method, pay_date = "new", None, None
        else:
            status, pay_method, pay_date = "pending", None, None

        receipt = Receipt(
            receipt_number=next_number(),
            party_id=member.party_id,
            concept_id=concept.id,
            origin="membership",
            description=desc,
            base_amount=base,
            vat_rate=vat_rate,
            vat_amount=vat,
            total_amount=total,
            status=status,
            payment_method=pay_method,
            emission_date=today - timedelta(days=60),
            due_date=today - timedelta(days=30),
            payment_date=pay_date,
            return_date=(today - timedelta(days=15)) if status == "returned" else None,
            return_reason="Fondos insuficientes" if status == "returned" else None,
            billing_period_start=period_start,
            billing_period_end=period_end,
            is_batchable=True,
            created_by=created_by,
        )
        db.add(receipt)
        receipt_count += 1

    # Activity receipts — from registrations with amounts
    registrations = (
        db.query(Registration)
        .filter(Registration.discounted_amount > 0, Registration.status == "confirmed")
        .limit(5)
        .all()
    )
    activity_concept = concepts["activity"]
    for reg in registrations:
        activity = db.query(Activity).filter(Activity.id == reg.activity_id).first()
        base = Decimal(str(reg.discounted_amount))
        vat_rate = Decimal("21")
        vat = (base * vat_rate / Decimal("100")).quantize(Decimal("0.01"))
        total = base + vat

        receipt = Receipt(
            receipt_number=next_number(),
            party_id=reg.party_id,
            concept_id=activity_concept.id,
            registration_id=reg.id,
            origin="activity",
            description=activity.name if activity else "Activity",
            base_amount=base,
            vat_rate=vat_rate,
            vat_amount=vat,
            total_amount=total,
            status="paid",
            payment_method="card",
            emission_date=today - timedelta(days=20),
            payment_date=today - timedelta(days=20),
            is_batchable=True,
            created_by=created_by,
        )
        db.add(receipt)
        receipt_count += 1

    # Manual receipts
    manual_concept = concepts["manual"]
    manual_items = [
        ("Lloguer sala — Març 2026", Decimal("200"), "paid", "cash"),
        ("Material esportiu", Decimal("85.50"), "paid", "bank_transfer"),
        ("Quota extraordinària assemblea", Decimal("30"), "emitted", None),
    ]
    # Pick a random member for manual receipts
    if members_data:
        manual_member = members_data[0][0]
        for desc, base, status, pay_method in manual_items:
            vat_rate = Decimal("21")
            vat = (base * vat_rate / Decimal("100")).quantize(Decimal("0.01"))
            total = base + vat
            receipt = Receipt(
                receipt_number=next_number(),
                party_id=manual_member.party_id,
                concept_id=manual_concept.id,
                origin="manual",
                description=desc,
                base_amount=base,
                vat_rate=vat_rate,
                vat_amount=vat,
                total_amount=total,
                status=status,
                payment_method=pay_method,
                emission_date=today - timedelta(days=10),
                due_date=today + timedelta(days=20),
                payment_date=(today - timedelta(days=5)) if status == "paid" else None,
                is_batchable=pay_method != "cash",
                created_by=created_by,
            )
            db.add(receipt)
            receipt_count += 1

    # Ensure member@examplee6e3b1.com has an emitted receipt for Stripe Checkout testing
    test_member_user = db.query(User).filter_by(email="member@examplee6e3b1.com").first()
    if test_member_user:
        test_member = (
            db.query(Member)
            .filter(Member.party_id == test_member_user.party_id)
            .first()
        )
        if test_member:
            has_emitted = (
                db.query(Receipt)
                .filter(
                    Receipt.party_id == test_member.party_id,
                    Receipt.status == "emitted",
                )
                .count()
            )
            if not has_emitted:
                concept = concepts.get("full") or concepts.get("manual")
                base = Decimal("50.00")
                vat_rate = Decimal("21")
                vat = Decimal("10.50")
                total = Decimal("60.50")
                receipt = Receipt(
                    receipt_number=next_number(),
                    party_id=test_member.party_id,
                    concept_id=concept.id if concept else None,
                    origin="membership",
                    description=f"Annual membership — {test_member_user.person.first_name} {test_member_user.person.last_name}",
                    base_amount=base,
                    vat_rate=vat_rate,
                    vat_amount=vat,
                    total_amount=total,
                    status="emitted",
                    emission_date=today - timedelta(days=5),
                    due_date=today + timedelta(days=25),
                    is_batchable=False,
                    created_by=created_by,
                )
                db.add(receipt)
                receipt_count += 1

    db.flush()
    print(f"  Receipts: created {receipt_count} ({receipt_count - len(manual_items) - len(registrations)} membership, {len(registrations)} activity, {len(manual_items)} manual)")


def seed_sepa_data(db) -> None:
    """Create SEPA mandates, a payment provider, and a sample remittance for testing."""
    from datetime import date, timedelta
    from decimal import Decimal

    existing = db.query(SepaMandate).count()
    if existing > 0:
        print(f"  SEPA: already seeded ({existing} mandates)")
        return

    # --- Set creditor_id on org settings ---
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if org and not org.creditor_id:
        org.creditor_id = "ES12000B12345678"
        org.sepa_format = "pain.008"
        db.flush()
        print("  Org creditor_id: set to ES12000B12345678")

    # --- Payment providers ---
    # One row per type, created only when missing. The mandates above are club
    # data and a `--reset-club-data` deletes them, while `payment_providers` is
    # instance configuration and survives — so keying this on the mandates
    # added three more provider rows on every reseed (48 after sixteen).
    provider_templates = [
        PaymentProvider(
            provider_type="sepa_direct_debit",
            display_name="SEPA Direct Debit",
            status="active",
            config={"format": "pain.008.001.02"},
            is_default=True,
        ),
        PaymentProvider(
            provider_type="stripe",
            display_name="Stripe",
            status="disabled",
            config={"secret_key": "", "publishable_key": "", "webhook_secret": "", "mode": "webhook"},
            is_default=False,
        ),
        PaymentProvider(
            provider_type="redsys",
            display_name="Redsys",
            status="disabled",
            config={"merchant_code": "", "terminal_id": "", "secret_key": "", "environment": "test", "currency_code": "978"},
            is_default=False,
        ),
        # No goCardless or paypal row. Both have a config schema and no adapter,
        # so seeding them put two providers in the list that an admin could
        # open, fill in, test and activate while no member would ever be offered
        # them — see AVAILABLE_PROVIDER_TYPES and #340.
    ]
    existing_types = {t for (t,) in db.query(PaymentProvider.provider_type).distinct()}
    created = [p for p in provider_templates if p.provider_type not in existing_types]
    for provider in created:
        db.add(provider)
    db.flush()
    if created:
        print(f"  Payment providers: created {', '.join(p.display_name for p in created)}")

    # --- Add bank IBANs to more members (for mandate variety) ---
    extra_iban_data = [
        ("anna@examplee6e3b1.com", "ES8023100001180000012345", "CAIXESBBXXX", "Anna Ferrer"),
        ("marta@examplee6e3b1.com", "ES6000491500051234567892", "BSCHESMMXXX", "Marta Soler"),
        ("jordi@examplee6e3b1.com", "ES2100820532161234567890", "BSABESBBXXX", "Jordi Vidal"),
        ("elena@examplee6e3b1.com", "ES7100302053091234567895", "BARKESMMXXX", "Elena Ruiz"),
        ("alex@examplee6e3b1.com", "ES3801822200160201234567", "BBVAESMMXXX", "Àlex Serra"),
    ]
    for email, iban, bic, holder in extra_iban_data:
        person = db.query(Person).filter(Person.email == email).first()
        if person and not person.bank_iban:
            person.bank_iban = iban
            person.bank_bic = bic
            person.bank_holder_name = holder
            person.payment_method = "direct_debit"
    db.flush()

    # --- Create mandates ---
    # Members who already have IBANs: maria, joan, carlos (from seed_member_contacts)
    # + anna, marta, jordi, elena, alex (added above)
    mandate_members = [
        # (email, status) — 6 active, 1 cancelled, 1 without mandate (for testing exclusion)
        ("maria@examplee6e3b1.com", "active"),
        ("joan@examplee6e3b1.com", "active"),
        ("carlos@examplee6e3b1.com", "active"),
        ("anna@examplee6e3b1.com", "active"),
        ("marta@examplee6e3b1.com", "active"),
        ("jordi@examplee6e3b1.com", "cancelled"),
        ("elena@examplee6e3b1.com", "active"),
        # alex@examplee6e3b1.com intentionally left without a mandate (for exclusion testing)
    ]

    today = date.today()
    mandate_count = 0
    for email, mandate_status in mandate_members:
        person = db.query(Person).filter(Person.email == email).first()
        if not person or not person.bank_iban:
            continue
        member = db.query(Member).join(Person, Member.party_id == Person.party_id).filter(Person.email == email).first()
        if not member:
            continue

        seq = mandate_count + 1
        reference = f"FAC-{member.member_number}-{seq:03d}"
        signed_date = today - timedelta(days=90 + mandate_count * 5)

        mandate = SepaMandate(
            party_id=member.party_id,
            mandate_reference=reference,
            creditor_id=org.creditor_id,
            debtor_name=f"{person.first_name} {person.last_name}",
            debtor_iban=person.bank_iban,
            debtor_bic=person.bank_bic,
            mandate_type="recurrent",
            signature_method="paper",
            status=mandate_status,
            signed_at=signed_date,
            cancelled_at=today - timedelta(days=10) if mandate_status == "cancelled" else None,
        )
        db.add(mandate)
        mandate_count += 1

    db.flush()
    print(f"  SEPA mandates: created {mandate_count} (6 active, 1 cancelled)")

    # --- Ensure some receipts are emitted + batchable for remittance testing ---
    # Update a few receipts to be emitted/batchable for members with active mandates
    active_mandate_party_ids = [
        m.party_id
        for m in db.query(SepaMandate).filter(SepaMandate.status == "active").all()
    ]
    batchable_receipts = (
        db.query(Receipt)
        .filter(
            Receipt.party_id.in_(active_mandate_party_ids),
            Receipt.status.in_(["emitted", "overdue"]),
            Receipt.is_batchable.is_(True),
            Receipt.remittance_id.is_(None),
        )
        .limit(6)
        .all()
    )
    if len(batchable_receipts) >= 4:
        print(f"  Batchable receipts: {len(batchable_receipts)} receipts ready for remittance testing")
    else:
        # Create extra batchable receipts to ensure enough for testing
        concept = db.query(Concept).filter(Concept.concept_type == "membership").first()
        if concept and active_mandate_party_ids:
            receipt_prefix = org.invoice_prefix or "FAC"
            year = today.year
            # Find next receipt number
            last_receipt = db.query(Receipt).order_by(Receipt.id.desc()).first()
            seq_start = 100  # high number to avoid collisions
            if last_receipt:
                try:
                    parts = last_receipt.receipt_number.split("-")
                    seq_start = int(parts[-1]) + 1
                except (ValueError, IndexError):
                    pass

            for i, party_id in enumerate(active_mandate_party_ids[:4]):
                member = db.query(Member).filter(Member.party_id == party_id).order_by(Member.is_active.desc(), Member.id.desc()).first()
                person = db.query(Person).filter(Person.party_id == member.party_id).first() if member else None
                if not member or not person:
                    continue
                base = Decimal("50.00")
                vat = Decimal("10.50")
                total = Decimal("60.50")
                receipt = Receipt(
                    receipt_number=f"{receipt_prefix}-{year}-{seq_start + i:04d}",
                    party_id=party_id,
                    concept_id=concept.id,
                    origin="membership",
                    description=f"SEPA test — {person.first_name} {person.last_name}",
                    base_amount=base,
                    vat_rate=Decimal("21"),
                    vat_amount=vat,
                    total_amount=total,
                    status="emitted",
                    emission_date=today - timedelta(days=15),
                    due_date=today + timedelta(days=15),
                    is_batchable=True,
                )
                db.add(receipt)
            db.flush()
            print(f"  SEPA test receipts: created {min(4, len(active_mandate_party_ids))} emitted batchable receipts")

    print("  SEPA seed: complete — ready for manual SEPA workflow testing")


def sync_invoice_sequence(db) -> None:
    """Move the invoice counter past the numbers the seed issued by hand.

    `seed_billing_data` and `seed_sepa_data` write `receipt_number` straight
    onto the model instead of going through `allocate_receipt_number`, so the
    counter that function reads stays unset while the series it guards already
    runs to several dozen. The first receipt created through the API then draws
    the number the seed used for its first one and — correctly — refuses to
    guess its way out of the collision, which fails every flow that raises a
    receipt until someone corrects the counter by hand.

    Reads the series back off the receipts rather than counting the seeders'
    rows: the two number independently, either may be skipped by its own
    already-seeded guard, and only the receipts know where the series actually
    got to. Never moves a counter backwards, so a database that has since
    issued real receipts keeps its own position.
    """
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if org is None:
        return

    prefix = org.invoice_prefix or "FAC"
    highest: dict[int, int] = {}
    for (number,) in db.query(Receipt.receipt_number).filter(
        Receipt.receipt_number.like(f"{prefix}-%")
    ):
        parts = (number or "").split("-")
        if len(parts) < 3:
            continue
        try:
            year, sequence = int(parts[-2]), int(parts[-1])
        except ValueError:
            continue
        highest[year] = max(sequence, highest.get(year, 0))

    if not highest:
        print("  Invoice sequence: no seeded receipts to account for")
        return

    for year, sequence in sorted(highest.items()):
        row = db.query(InvoiceSequence).filter(InvoiceSequence.year == year).first()
        if row is None:
            db.add(InvoiceSequence(year=year, next_number=sequence + 1))
        elif (row.next_number or 1) > sequence:
            continue
        else:
            row.next_number = sequence + 1
        print(f"  Invoice sequence: {year} continues at {sequence + 1}")

    # The org-wide counter is what `allocate_receipt_number` reads when annual
    # reset is off, and it is seeded at 1 like the per-year rows.
    overall = max(highest.values())
    if (org.invoice_next_number or 1) <= overall:
        org.invoice_next_number = overall + 1

    db.flush()


# Follows SEED_EMAIL_DOMAIN like the demo members do — an environment that
# points the members at a domain it owns needs the admin reachable too, or the
# one account that receives password resets is the one that cannot.
DEMO_CLUB_ADMIN_EMAIL = f"admin@{app_settings.SEED_EMAIL_DOMAIN}"


def any_admin_user_id(db) -> int | None:
    """A user holding `admin` or `super_admin`, for `created_by` stamps.

    Resolved by role rather than by a fixed address: the operator picks their
    own super admin email, and the demo layer can be applied on top of any
    account, so there is no address to look up.
    """
    user = (
        db.query(User)
        .join(User.roles)
        .filter(Role.slug.in_((SUPER_ADMIN_SLUG, ADMIN_SLUG)))
        .order_by(User.id)
        .first()
    )
    return user.id if user else None


def super_admin_users(db) -> list[User]:
    return (
        db.query(User)
        .join(User.roles)
        .filter(Role.slug == SUPER_ADMIN_SLUG)
        .order_by(User.id)
        .all()
    )


def restore_member_records(db, users: list[User], membership_type: MembershipType) -> None:
    """Give back a member record to a survivor of a reset that still holds `member`.

    `members` is club data and goes with the rest of it. A super admin created
    by the setup is not in it at all any more (#168), so for those this does
    nothing — a person record and no membership is now the intended shape, not
    the anomaly this function was written to prevent.

    What it still covers is the account that was promoted rather than created:
    a member who was granted `super_admin` keeps both roles, and a reset would
    otherwise leave them holding `member` with no row to back it.
    """
    for user in users:
        if not any(r.slug == MEMBER_SLUG for r in user.roles):
            continue
        if db.query(Member).filter_by(party_id=user.party_id).first():
            continue
        db.add(
            Member(
                party_id=user.party_id,
                membership_type_id=membership_type.id,
                member_number=next_member_number(db),
                status="active",
            )
        )
        db.flush()
        print(f"  member record: restored for {user.email}")


def set_password(db, user: User, password: str) -> None:
    """Replace a password, and record that it happened.

    The audit row is the only trace this leaves. A reset run from the host is
    indistinguishable afterwards from the password the account was created with,
    so without it the log shows an account whose credentials silently changed.
    `user_id` stays NULL because there is no logged-in actor — whoever ran this
    had shell access to the machine, which the audit log has no way to name.
    """
    user.password_hash = ph.hash(password)
    db.flush()
    db.add(
        AuditLog(
            table_name="users",
            record_id=user.id,
            action="update",
            user_id=None,
            changed_fields=["password_hash"],
            # Provenance, in the absence of a request to attribute this to.
            user_agent="app.cli.seed",
        )
    )
    db.flush()


def attach_login(db, member: Member, password: str) -> str:
    """Give an existing demo member a login. Returns the email."""
    person = db.query(Person).filter_by(party_id=member.party_id).one()
    user = User(
        party_id=person.party_id,
        email=person.email,
        password_hash=ph.hash(password),
        email_verified=True,
    )
    db.add(user)
    db.flush()
    assign_roles(db, user, MEMBER_SLUG)
    db.flush()
    return person.email


def create_demo_accounts(db, membership_type: MembershipType) -> list[tuple[str, str, str]]:
    """The club admin and two member logins for a demo club.

    Passwords are generated, printed once, and stored only as argon2 hashes —
    there is nothing here for a search engine to find, unlike the fixed
    credentials this replaced.
    """
    accounts: list[tuple[str, str, str]] = []

    admin_password = generate_password()
    existing = db.query(User).filter_by(email=DEMO_CLUB_ADMIN_EMAIL).first()
    if existing:
        set_password(db, existing, admin_password)
        print(f"  club admin: password reset ({DEMO_CLUB_ADMIN_EMAIL})")
    else:
        create_staff_user(
            db,
            {
                "first_name": "Club",
                "last_name": "Admin",
                "email": DEMO_CLUB_ADMIN_EMAIL,
                "password": admin_password,
            },
            ADMIN_SLUG,
        )
    accounts.append(("club admin", DEMO_CLUB_ADMIN_EMAIL, admin_password))

    # Two of the generated cohort get logins, so the member portal can be shown
    # without handing out an admin account. The rest stay login-less: a demo
    # needs a couple of working sign-ins, not sixty.
    from app.cli.demo_data import demo_members

    members_with_login = {
        u.party_id for u in db.query(User.party_id).all()
    }
    for member in [m for m in demo_members(db) if m.party_id not in members_with_login][:2]:
        password = generate_password()
        email = attach_login(db, member, password)
        accounts.append(("member", email, password))
        print(f"  member login: created ({email})")

    return accounts


def run_test_mode(db, membership_type: MembershipType) -> None:
    """Fixed-credential dataset for the e2e suite. Never runs outside CI/dev.

    The addresses and passwords below are load-bearing: e2e/cypress hard-codes
    them across the spec files, so they are a contract with the test suite
    rather than a seeding choice. They are deliberately absent from every
    user-facing document.
    """
    # Before the accounts: `assign_roles` resolves by slug, so the treasurer
    # role has to exist by the time its holder is created.
    print("\nSeeding custom roles...")
    seed_narrow_role(db)

    print("\nCreating test accounts...")
    for account in TEST_ACCOUNTS:
        # `super_admin` and `admin` administer the instance and are not in the
        # member register (#168). `treasurer` is a custom club-officer role held
        # by an actual member — its own `self.*` keys come from `member` and
        # nowhere else, so taking that away would lock it out of its profile.
        if account["role"] in (SUPER_ADMIN_SLUG, ADMIN_SLUG):
            create_staff_user(db, account, account["role"])
        else:
            # Most accounts land on the default tier. An account naming a slug
            # wants a specific one, and the tier is the point of the account.
            tier = membership_type
            slug = account.get("membership_type_slug")
            if slug:
                tier = db.query(MembershipType).filter_by(slug=slug).first() or membership_type
            create_user_with_member(db, account, account["role"], tier)

    admin_id = any_admin_user_id(db)
    if admin_id:
        print("\nSeeding activities...")
        seed_activities(db, admin_id)

    for label, fn in (
        ("extra members", lambda: seed_extra_members(db, membership_type)),
        ("member contacts", lambda: seed_member_contacts(db)),
        ("registrations", lambda: seed_registrations(db)),
        ("discount codes", lambda: seed_discount_codes(db)),
        ("activity consents", lambda: seed_consents(db)),
        ("attachment types", lambda: seed_attachment_types(db)),
        ("registration consents", lambda: seed_registration_consents(db)),
        ("billing data", lambda: seed_billing_data(db)),
        ("SEPA data", lambda: seed_sepa_data(db)),
        ("invoice sequence", lambda: sync_invoice_sequence(db)),
    ):
        print(f"\nSeeding {label}...")
        fn()


def guard_test_mode() -> None:
    """`--test` plants known passwords. Refuse anywhere they could matter."""
    if os.environ.get("CI") or os.environ.get("APP_ENV") == "development":
        return
    print(
        "\nERROR: --test creates accounts with fixed, publicly-known passwords and\n"
        "is only for the automated test suite. It refuses to run unless APP_ENV=development\n"
        "or CI is set.\n\n"
        "To set this installation up, run the same command with no flags:\n\n"
        "    python -m app.cli.seed\n",
        file=sys.stderr,
    )
    sys.exit(1)


# ---------------------------------------------------------------------------
# Volume dataset
#
# `--demo` builds a club you can read on screen: a few dozen members, a few
# dozen receipts. That is the right size to work on features against and the
# wrong size to measure them. Postgres sequential-scans a 69-row table whatever
# indexes exist, because a seq scan of 69 rows is the cheapest plan available,
# so EXPLAIN (ANALYZE, BUFFERS) before and after an index change returns the
# same number twice (#459).
#
# `--volume N` writes the same shapes at a size where the planner has a real
# choice. It is not a bigger demo club: there are no logins, no activities and
# no consents, only the tables whose plans are being measured.
#
# Every row it writes is marked, and `--clear-volume` removes exactly those:
# parties carry an @volume.invalid email (RFC 2606 reserves the TLD, so no
# address built from it can ever be deliverable), members and receipts carry a
# VOL- number. The organisation's own counters are never touched — this does
# not call generate_receipt_number or allocate_member_number, so a later seed
# continues its series where it left off.
# ---------------------------------------------------------------------------

VOLUME_DOMAIN = "volume.invalid"
VOLUME_PREFIX = "VOL-"

# Rows per executemany: large enough that round trips stop mattering, small
# enough that a batch's parameter list stays sane.
_VOLUME_CHUNK = 2000

_VOLUME_FIRST_NAMES = [
    "Laia", "Marc", "Nuria", "Pau", "Anna", "Jordi", "Carla", "Oriol",
    "Marta", "Sergi", "Elena", "Pere", "Rosa", "Albert", "Clara", "Ivan",
]
_VOLUME_LAST_NAMES = [
    "Garcia", "Serra", "Puig", "Vila", "Roca", "Soler", "Bosch", "Ferrer",
    "Mas", "Riera", "Costa", "Pons", "Sala", "Camps", "Prats", "Rovira",
]

# Weighted, because selectivity on `status` is exactly what decides whether a
# partial index earns its write cost.
_VOLUME_RECEIPT_STATUSES = (
    ["paid"] * 70 + ["emitted"] * 15 + ["pending"] * 8
    + ["overdue"] * 5 + ["cancelled"] * 2
)
_VOLUME_RECEIPT_ORIGINS = (
    ["membership"] * 70 + ["activity"] * 20 + ["manual"] * 5 + ["donation"] * 5
)
_VOLUME_MEMBER_STATUSES = (
    ["active"] * 85 + ["pending"] * 5 + ["suspended"] * 3
    + ["cancelled"] * 4 + ["expired"] * 3
)


def guard_volume_mode() -> None:
    """Refuse anywhere a large synthetic dataset could matter.

    Same gate as `--test`, for the same reason: these rows exist to be measured
    against and then deleted, and nothing else.
    """
    if os.environ.get("CI") or os.environ.get("APP_ENV") == "development":
        return
    print(
        "\nERROR: --volume writes a large synthetic dataset and is only for local\n"
        "measurement. It refuses to run unless APP_ENV=development or CI is set.\n",
        file=sys.stderr,
    )
    sys.exit(1)


def _reserve_ids(db, table: str, column: str, count: int) -> list[int]:
    """Take `count` ids off a table's sequence in one round trip.

    Reserving up front lets the child rows be built in memory with their
    parents' ids already known, so the load is a handful of statements rather
    than one per row with a RETURNING.
    """
    if count == 0:
        return []
    rows = db.execute(
        text(
            "SELECT nextval(pg_get_serial_sequence(:t, :c)) "
            "FROM generate_series(1, :n)"
        ),
        {"t": table, "c": column, "n": count},
    ).scalars()
    return [int(r) for r in rows]


def _volume_chunks(rows: list[dict]):
    for i in range(0, len(rows), _VOLUME_CHUNK):
        yield rows[i : i + _VOLUME_CHUNK]


def _volume_insert(db, model, rows: list[dict], label: str) -> None:
    if not rows:
        return
    for batch in _volume_chunks(rows):
        db.execute(insert(model.__table__), batch)
    db.commit()
    print(f"  {label}: {len(rows):,}")


def clear_volume_data(db) -> None:
    """Remove only what `--volume` wrote.

    Receipts go first and by their own marker: `receipts.party_id` carries no
    ON DELETE on purpose (money outlives everything), so deleting the parties
    first fails on the foreign key rather than cascading. Parties then take
    their persons and members with them, both of which do cascade.
    """
    counts = {}
    counts["remittance_receipts"] = db.execute(
        text(
            "DELETE FROM remittance_receipts WHERE remittance_id IN "
            "(SELECT id FROM remittances WHERE remittance_number LIKE :p)"
        ),
        {"p": f"{VOLUME_PREFIX}%"},
    ).rowcount
    counts["receipts"] = db.execute(
        text("DELETE FROM receipts WHERE receipt_number LIKE :p"),
        {"p": f"{VOLUME_PREFIX}%"},
    ).rowcount
    counts["remittances"] = db.execute(
        text("DELETE FROM remittances WHERE remittance_number LIKE :p"),
        {"p": f"{VOLUME_PREFIX}%"},
    ).rowcount
    counts["parties (+ persons, members by cascade)"] = db.execute(
        text("DELETE FROM party WHERE email LIKE :p"),
        {"p": f"%@{VOLUME_DOMAIN}"},
    ).rowcount
    db.commit()
    print("\nCleared the volume dataset:")
    for label, n in counts.items():
        print(f"  {label}: {n:,}")


def seed_volume_data(db, members: int, per_member: int, years: int, seed: int) -> None:
    """Write `members` members and `members * per_member` receipts."""
    rng = random.Random(seed)
    type_ids = [
        mt.id
        for mt in db.query(MembershipType)
        .filter(MembershipType.is_active.is_(True))
        .all()
    ]
    if not type_ids:
        print(
            "\nERROR: no active membership types. Seed the club first, e.g.\n"
            "  ./scripts/dev.sh seed demo\n",
            file=sys.stderr,
        )
        sys.exit(1)

    today = date.today()
    span = max(1, years * 365)
    print(f"\nLoading {members:,} members and {members * per_member:,} receipts...")

    party_ids = _reserve_ids(db, "party", "id", members)
    party_rows, person_rows, member_rows = [], [], []
    for i, pid in enumerate(party_ids):
        first = rng.choice(_VOLUME_FIRST_NAMES)
        last = f"{rng.choice(_VOLUME_LAST_NAMES)} {rng.choice(_VOLUME_LAST_NAMES)}"
        party_rows.append({
            "id": pid,
            "kind": "person",
            "display_name": f"{first} {last}",
            "email": f"vol{i:07d}@{VOLUME_DOMAIN}",
        })
        person_rows.append({
            "party_id": pid, "kind": "person",
            "first_name": first, "last_name": last,
        })
        member_rows.append({
            "party_id": pid,
            "membership_type_id": rng.choice(type_ids),
            "member_number": f"{VOLUME_PREFIX}{i:07d}",
            "status": rng.choice(_VOLUME_MEMBER_STATUSES),
            "joined_at": today - timedelta(days=rng.randrange(span)),
            "is_active": True,
        })

    _volume_insert(db, Party, party_rows, "parties")
    _volume_insert(db, Person, person_rows, "persons")
    _volume_insert(db, Member, member_rows, "members")

    total = members * per_member
    receipt_ids = _reserve_ids(db, "receipts", "id", total)
    receipt_rows = []
    n = 0
    for pid in party_ids:
        for _ in range(per_member):
            emission = today - timedelta(days=rng.randrange(span))
            status = rng.choice(_VOLUME_RECEIPT_STATUSES)
            base = Decimal(rng.randrange(1000, 20000)) / 100
            vat = (base * Decimal("0.21")).quantize(Decimal("0.01"))
            receipt_rows.append({
                "id": receipt_ids[n],
                "receipt_number": f"{VOLUME_PREFIX}{n:08d}",
                "document_type": "invoice",
                "party_id": pid,
                "origin": rng.choice(_VOLUME_RECEIPT_ORIGINS),
                "description": f"Volume dataset receipt {n}",
                "base_amount": base,
                "vat_rate": Decimal("21.00"),
                "vat_amount": vat,
                "total_amount": base + vat,
                "status": status,
                "emission_date": emission,
                "due_date": emission + timedelta(days=30),
                # Only a settled receipt carries a payment date, which is what
                # makes the revenue query's filter selective.
                "payment_date": (
                    emission + timedelta(days=rng.randrange(1, 40))
                    if status == "paid" else None
                ),
                "is_batchable": True,
                "is_active": True,
            })
            n += 1
    _volume_insert(db, Receipt, receipt_rows, "receipts")

    # Remittances, so `receipts.remittance_id` has something to scan: #459 §3
    # calls that the sharpest missing index, and the remittance detail is one
    # of the measurements the issue prescribes.
    batchable = [r for r in receipt_rows if r["status"] in ("emitted", "paid")]
    groups = [batchable[i : i + 500] for i in range(0, len(batchable), 500)]
    remittance_ids = _reserve_ids(db, "remittances", "id", len(groups))

    remittance_rows, link_rows, assignments = [], [], []
    for rid, group in zip(remittance_ids, groups):
        emission = today - timedelta(days=rng.randrange(span))
        remittance_rows.append({
            "id": rid,
            "remittance_number": f"{VOLUME_PREFIX}R{rid:06d}",
            "remittance_type": "sepa",
            "status": "closed",
            "emission_date": emission,
            "due_date": emission + timedelta(days=5),
            "total_amount": sum(r["total_amount"] for r in group),
            "receipt_count": len(group),
            "creditor_name": "Volume Dataset",
            "creditor_iban": "ES9121000418450200051332",
            "creditor_id": "ES12000B12345678",
            "is_active": True,
        })
        for r in group:
            link_rows.append({
                "remittance_id": rid,
                "receipt_id": r["id"],
                "amount_sent": r["total_amount"],
            })
            assignments.append({"rid": rid, "receipt_id": r["id"]})

    _volume_insert(db, Remittance, remittance_rows, "remittances")
    _volume_insert(db, RemittanceReceipt, link_rows, "remittance_receipts")
    for batch in _volume_chunks(assignments):
        db.execute(
            text("UPDATE receipts SET remittance_id = :rid WHERE id = :receipt_id"),
            batch,
        )
    db.commit()
    print(f"  receipts linked to a remittance: {len(assignments):,}")

    # Without this the planner works off the statistics these tables had when
    # they were small, and every plan is measured against a row count Postgres
    # does not believe.
    print("  Running ANALYZE...")
    db.execute(text(
        "ANALYZE party, persons, members, receipts, remittances, remittance_receipts"
    ))
    db.commit()
    print("\nRemove it again with:  python -m app.cli.seed --clear-volume")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Memship setup — super admin, club data reset, and club setup.",
        epilog=(
            "Run with no arguments for the interactive setup. The flags below drive "
            "the same three steps unattended, for automated deployments."
        ),
    )
    parser.add_argument(
        "--admin-email",
        help="Create the super admin with this address, unattended. The password "
        "is read from the MEMSHIP_ADMIN_PASSWORD environment variable, never from "
        "the command line, where it would land in the shell history and `ps`.",
    )
    parser.add_argument(
        "--reset-club-data",
        action="store_true",
        help="Delete all club data before setting up. Keeps the super admin "
        "accounts, the system roles and the configured payment providers.",
    )
    parser.add_argument(
        "--club-name",
        help="Create the organization with this name, unattended.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Generate the demo club: organization, a year of members, billing, "
        "SEPA and reminders, plus generated logins for a club admin and two members.",
    )
    parser.add_argument(
        "--volume",
        type=int,
        metavar="N",
        help="Load N synthetic members and their receipts on top of an "
        "already-seeded club, so query plans can be measured against a realistic "
        "row count. Local measurement only; see --clear-volume.",
    )
    parser.add_argument(
        "--volume-receipts-per-member",
        type=int,
        default=10,
        help="Receipts per member for --volume (default: 10).",
    )
    parser.add_argument(
        "--volume-years",
        type=int,
        default=5,
        help="Spread --volume dates over this many years back (default: 5).",
    )
    parser.add_argument(
        "--volume-seed",
        type=int,
        default=459,
        help="RNG seed for --volume, so a run is reproducible (default: 459).",
    )
    parser.add_argument(
        "--clear-volume",
        action="store_true",
        help="Delete the --volume dataset and exit. Touches nothing else.",
    )
    # Fixed-credential mode for the e2e suite. Hidden: it is not something an
    # operator should ever reach for, and `guard_test_mode` refuses it anyway.
    parser.add_argument("--test", action="store_true", help=argparse.SUPPRESS)
    return parser.parse_args()


def _reset_club(db) -> MembershipType:
    print("\nResetting club data...")
    deleted = reset_club_data(db)
    print(f"  Deleted {sum(deleted.values()):,} rows across {len(deleted)} tables")
    # The reset takes the base data with it; put it back before anything
    # below tries to attach a member to a membership type.
    seed_contact_types(db)
    membership_type = seed_membership_types(db, seed_groups(db))
    restore_member_records(db, super_admin_users(db), membership_type)
    return membership_type


def _run_interactive(db, membership_type: MembershipType) -> list[tuple[str, str, str]]:
    """Ask all three questions, then act on the answers.

    Gathering first means the destructive step runs only once every question has
    been answered — and since `main` commits once at the end, Ctrl-C at any
    prompt rolls the whole thing back and leaves the instance untouched.
    """
    existing_supers = super_admin_users(db)
    club_data = preview_club_data(db)

    # --- 1. Super admin -----------------------------------------------------
    print("\n--- 1/3  Super admin ---")
    super_details = None
    reset_target = None
    if existing_supers:
        listed = ", ".join(u.email for u in existing_supers)
        print(f"This instance already has a super admin: {listed}")
        if prompt_yes_no("Reset the password for one of them?"):
            # This is the recovery path for an operator who is locked out, so a
            # typo asks again rather than dropping them back to a prompt that
            # looks like it worked. Blank backs out.
            while reset_target is None:
                email = prompt_email("Which address? (blank to skip) ")
                if not email:
                    print("  Skipping the password reset.")
                    break
                reset_target = next((u for u in existing_supers if u.email == email), None)
                if reset_target is None:
                    print(f"  No super admin with address {email!r}. Try again.")
            if reset_target is not None:
                reset_password = prompt_password("New password")
    else:
        print("No super admin exists yet. This is the account that owns the")
        print("instance: it manages roles, credentials and custom fields.")
        super_details = prompt_user_details("Super Admin")

    # --- 2. Club data -------------------------------------------------------
    print("\n--- 2/3  Club data ---")
    do_reset = False
    # The default groups and membership types are seeded on every install and
    # would otherwise make a fresh database look like it holds club data. What
    # makes a reset meaningful is an organization or actual members.
    configured = (
        db.query(OrganizationSettings).first() is not None
        or db.query(Member).count() > 0
    )
    if configured and club_data:
        total = sum(club_data.values())
        print(f"This instance holds {total} rows of club data:")
        for name, count in sorted(club_data.items(), key=lambda kv: -kv[1])[:8]:
            print(f"    {count:>7,}  {name}")
        if len(club_data) > 8:
            print(f"    {'':>7}  ... and {len(club_data) - 8} more tables")
        print(
            "\nResetting deletes all of it. The super admin accounts, the system\n"
            "roles and the configured payment providers are kept."
        )
        if prompt_yes_no("Reset club data?"):
            org = db.query(OrganizationSettings).first()
            expected = org.name if org else None
            if expected:
                typed = input(f'Type the organization name to confirm ("{expected}"): ').strip()
                do_reset = typed == expected
                if not do_reset:
                    print("  Name did not match — club data will be kept.")
            else:
                do_reset = True
    else:
        print("Nothing to reset — this instance holds no club data yet.")

    # --- 3. Club setup ------------------------------------------------------
    print("\n--- 3/3  Club setup ---")
    club_details = None
    want_demo = False
    org_exists = db.query(OrganizationSettings).first() is not None
    if org_exists and not do_reset:
        print("The organization is already configured — leaving it alone.")
    else:
        print("  1) Enter your organization's real details")
        print("  2) Generate a demo club with sample data (evaluation, demos)")
        print("  3) Skip for now")
        while True:
            choice = input("Choose [1/2/3]: ").strip()
            if choice == "1":
                club_details = prompt_club_details()
                break
            if choice == "2":
                want_demo = True
                break
            if choice == "3":
                break
            print("Please choose 1, 2 or 3.")

    # --- act ----------------------------------------------------------------
    if do_reset:
        membership_type = _reset_club(db)

    accounts: list[tuple[str, str, str]] = []
    if super_details:
        print("\nCreating super admin...")
        create_staff_user(db, super_details, SUPER_ADMIN_SLUG)
        accounts.append(("super admin", super_details["email"], "(the password you chose)"))
    elif reset_target is not None:
        set_password(db, reset_target, reset_password)
        print(f"\n  super admin: password reset ({reset_target.email})")
        accounts.append(("super admin", reset_target.email, "(the password you chose)"))
    elif existing_supers:
        accounts.append(("super admin", existing_supers[0].email, "(unchanged)"))

    if club_details:
        print("\nCreating organization...")
        create_org_settings(db, club_details)
    elif want_demo:
        print("\nGenerating the demo club...")
        seed_demo_org_settings(db)
        from app.cli.demo_data import seed_demo_data

        seed_demo_data(db, membership_type, any_admin_user_id(db))
        accounts.extend(create_demo_accounts(db, membership_type))

    return accounts


def _run_unattended(db, membership_type: MembershipType, args) -> list[tuple[str, str, str]]:
    if args.reset_club_data:
        membership_type = _reset_club(db)

    accounts: list[tuple[str, str, str]] = []
    if args.admin_email:
        # Normalised here rather than in `_parse_args` because this is where it
        # is read: the lookup below, the row it writes and the summary it prints
        # all have to agree with what the request schemas store, and this
        # function is also called directly. `--admin-email Admin@club.com` used
        # to create a super admin that no spelling could sign in as (#191).
        admin_email = normalize_email(args.admin_email)
        password = os.environ.get("MEMSHIP_ADMIN_PASSWORD")
        if not password:
            print(
                "\nERROR: --admin-email needs the password in MEMSHIP_ADMIN_PASSWORD.\n"
                "Passing it as an argument would put it in the shell history and in `ps`.",
                file=sys.stderr,
            )
            sys.exit(1)
        if len(password) < 8:
            print("\nERROR: MEMSHIP_ADMIN_PASSWORD must be at least 8 characters.", file=sys.stderr)
            sys.exit(1)

        existing = db.query(User).filter_by(email=admin_email).first()
        if existing:
            # An address already in use by an ordinary account is not a super
            # admin to recover — it is somebody else. Resetting it here would
            # hand out their password while reporting a super admin reset, and
            # would not grant the role either, so the flag would silently do
            # neither of the two things it looks like it does.
            if not any(r.slug == SUPER_ADMIN_SLUG for r in existing.roles):
                print(
                    f"\nERROR: {admin_email} already belongs to an account that is not a\n"
                    "super admin. Refusing to reset it — pass an address that is a super admin,\n"
                    "or promote this account from Settings > Users while signed in as one.",
                    file=sys.stderr,
                )
                sys.exit(1)
            set_password(db, existing, password)
            print(f"\n  super admin: password reset ({admin_email})")
        else:
            print("\nCreating super admin...")
            create_staff_user(
                db,
                {
                    "first_name": "Super",
                    "last_name": "Admin",
                    "email": admin_email,
                    "password": password,
                },
                SUPER_ADMIN_SLUG,
            )
        accounts.append(("super admin", admin_email, "(from MEMSHIP_ADMIN_PASSWORD)"))

    if args.club_name:
        print("\nCreating organization...")
        create_org_settings(db, {"name": args.club_name})
    elif args.demo:
        print("\nGenerating the demo club...")
        seed_demo_org_settings(db)
        from app.cli.demo_data import seed_demo_data

        seed_demo_data(db, membership_type, any_admin_user_id(db))
        accounts.extend(create_demo_accounts(db, membership_type))

    return accounts


def _print_accounts(accounts: list[tuple[str, str, str]], footer: str = "") -> None:
    if not accounts:
        return
    width = max(len(email) for _, email, _ in accounts)
    print("\n  Accounts:\n")
    for role, email, password in accounts:
        print(f"    {role:12s} {email:{width}s}  {password}")
    if footer:
        print(f"\n{footer}")


# Shown once, because the plaintext exists nowhere else afterwards.
GENERATED_FOOTER = (
    "  Generated passwords are shown once — store them now.\n"
    "  Demo accounts are for evaluation. Do not use them in production."
)

TEST_FOOTER = (
    "  Fixed test accounts, published in this repository and shared by every\n"
    "  developer. Never expose an instance seeded this way."
)


def main() -> None:
    args = _parse_args()

    # Both volume modes are standalone: they act on an already-seeded club and
    # must not re-run the setup around them, so they return before it starts.
    if args.clear_volume or args.volume:
        guard_volume_mode()
        db = SessionLocal()
        try:
            if args.clear_volume:
                clear_volume_data(db)
            else:
                seed_volume_data(
                    db,
                    members=args.volume,
                    per_member=args.volume_receipts_per_member,
                    years=args.volume_years,
                    seed=args.volume_seed,
                )
        finally:
            db.close()
        return

    if args.test:
        guard_test_mode()
        # `--test` seeds its own fixed dataset, so these would be accepted and
        # then never read. `--reset-club-data` is honoured: it is how the e2e
        # dataset is rebuilt once its relative dates have aged (#460).
        ignored = [
            flag
            for flag, value in (
                ("--admin-email", args.admin_email),
                ("--club-name", args.club_name),
                ("--demo", args.demo),
            )
            if value
        ]
        if ignored:
            print(
                f"\nERROR: --test cannot be combined with {', '.join(ignored)}.",
                file=sys.stderr,
            )
            sys.exit(1)

    unattended = bool(
        args.admin_email or args.reset_club_data or args.club_name or args.demo
    )

    print("\n=== Memship Setup ===\n")

    db = SessionLocal()
    try:
        db.execute(text("SELECT 1"))
        print("Database connection: OK")

        # Base data every installation needs, whatever the answers below.
        print("\nSeeding lookup tables...")
        seed_contact_types(db)

        print("\nSeeding groups...")
        groups = seed_groups(db)

        print("\nSeeding membership types...")
        membership_type = seed_membership_types(db, groups)

        if args.test:
            if args.reset_club_data:
                membership_type = _reset_club(db)
            seed_demo_org_settings(db)
            run_test_mode(db, membership_type)
            accounts = [(a["role"], a["email"], a["password"]) for a in TEST_ACCOUNTS]
            footer = TEST_FOOTER
        else:
            if unattended:
                accounts = _run_unattended(db, membership_type, args)
            else:
                accounts = _run_interactive(db, membership_type)
            footer = GENERATED_FOOTER if any(
                not password.startswith("(") for _, _, password in accounts
            ) else ""

        db.commit()
        print("\n=== Setup complete ===")
        _print_accounts(accounts, footer)
        print()

    except KeyboardInterrupt:
        db.rollback()
        print("\n\nCancelled — nothing was changed.")
        sys.exit(1)
    except Exception as e:
        db.rollback()
        print(f"\nERROR: {e}")
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
