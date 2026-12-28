"""Club-data reset — return an instance to a clean state without losing the
operator's own account or the instance-level configuration.

Deleting the database volume is not a substitute. Payment provider credentials
live in ``payment_providers.config`` (encrypted with the Fernet key), not in
``.env``, so wiping the volume forces the operator to re-enter every secret they
configured while evaluating. This clears the club and keeps the instance.

What survives a reset:

- the super admin accounts, and the people records behind them
- the system roles and their permission grants
- the address/contact type lookups
- ``payment_providers``

Everything else is club data and goes, including custom roles, which are
authored by the club rather than shipped with the product.
"""

from sqlalchemy import bindparam, text

from app.core.permissions import SUPER_ADMIN_SLUG
from app.db import models_registry  # noqa: F401  — populates Base.metadata
from app.db.base import Base

# Every table this module knew about when it was written. Checked against the
# live metadata before anything is deleted: a table added later is a decision
# somebody has to make, not something to guess at. Getting it wrong in the
# silent direction means a reset leaves club data behind, or wipes a second
# credential store the way a volume wipe would.
KNOWN_TABLES = frozenset({
    "activities", "activity_attachment_types", "activity_consents",
    "activity_modalities", "activity_prices", "addresses",
    "announcement_recipients", "announcements", "audit_logs", "bank_accounts",
    "billing_runs",
    "bookings", "concepts", "consent_documents", "contact_channels",
    "contacts", "contact_types",
    "custom_field_definitions", "custom_field_values", "discount_codes",
    "groups", "invitations", "invoice_sequences", "mail_transport_health",
    "member_consents", "members", "membership_types",
    "notifications", "organization_settings", "party", "party_kinds",
    "payment_providers", "persons",
    "receipt_reminders", "receipts", "registration_attachments",
    "registration_consents", "registrations", "reminders",
    "remittance_receipts", "remittance_sequences", "remittances",
    "role_permissions", "roles", "sepa_mandates", "spaces", "space_slots",
    "user_identities", "user_roles", "users", "webhook_events",
})

# `invoice_sequences` is club data and goes with the receipts, and
# `remittance_sequences` with the remittances for the same reason. Preserving
# either would leave a counter with nothing behind it, so the first document of
# the new club would be numbered as though dozens had already been issued.
# Nothing is reused either, because the documents those numbers belonged to are
# gone in the same operation — the series restarts because the series it
# continued no longer exists.

# `mail_transport_health` goes with `organization_settings`, which holds the
# mail credentials it reports on. Keeping it would be harmless, since a row only
# counts against the credentials it was recorded for, but it would describe
# credentials the reset has just removed.

# `invitations` is club data and goes in full, including the ones a surviving
# super admin issued. An invitation is an offer to join *this club*, and after a
# reset there is no club behind it: accepting would mint an account into an
# emptied instance. The record of who invited whom goes with the history it
# belonged to, and re-inviting is one action.
#
# It is also the only safe answer. `invitations.role_id` is ON DELETE RESTRICT,
# so an invitation outliving the custom role it confers would block that role's
# deletion a few tables later. The children-first order above already deletes
# these before `roles`, which is what makes a plain DELETE work here.

# `consent_documents` and `member_consents` are both club data and both go, which
# is worth stating because the documents look like instance configuration and are
# not. They are the club's own legal text, authored by it the way custom roles
# are, so they belong with the club rather than with the product — the test for
# the distinction is whether a fresh club on this instance would want them, and a
# different association's terms of membership are exactly what it would not.
# The answers go for the stronger reason that the members who gave them go.
#
# Order needs no attention here: `member_consents` has ON DELETE CASCADE to both
# parents, and the delete walks `reversed(sorted_tables)`, so the child is
# cleared before either parent regardless.

# Instance-level configuration and lookups. A club reset never touches these.
PRESERVED_TABLES = frozenset({
    "contact_channels",
    "contact_types",
    "party_kinds",
    # The reason this command exists instead of "delete the postgres volume".
    "payment_providers",
    # Cleared transitively: role_permissions.role_id is ON DELETE CASCADE, so
    # dropping the custom roles takes their grants with them while the system
    # roles keep theirs.
    "role_permissions",
})

# Rows belonging to the surviving operator accounts stay; the rest go. Keyed by
# table, valued by the WHERE clause that spares them. `:user_ids` and
# `:party_ids` are bound as expanding lists.
ACCOUNT_SCOPED_PREDICATES = {
    "users": "id NOT IN :user_ids",
    "persons": "party_id NOT IN :party_ids",
    # A preserved person keeps its identity row; every other party is club
    # data, whatever its kind. Deleting a party cascades its persons subtype
    # row, which the persons predicate would delete anyway.
    "party": "id NOT IN :party_ids",
    "user_roles": "user_id NOT IN :user_ids",
    "user_identities": "user_id NOT IN :user_ids",
    # Custom roles are club data. The system roles are the product.
    "roles": "is_system = false",
}


def _check_metadata_is_classified() -> None:
    live = set(Base.metadata.tables)
    unknown = live - KNOWN_TABLES
    if unknown:
        raise RuntimeError(
            "app/cli/reset.py does not know what to do with these tables: "
            + ", ".join(sorted(unknown))
            + ". Add each one to KNOWN_TABLES, and to PRESERVED_TABLES or "
            "ACCOUNT_SCOPED_PREDICATES if a club reset must not clear it."
        )


def _preserved_ids(db) -> tuple[list[int], list[int]]:
    """User and party ids for the super admins, who outlive a reset."""
    rows = db.execute(
        text(
            "SELECT u.id, u.party_id FROM users u "
            "JOIN user_roles ur ON ur.user_id = u.id "
            "JOIN roles r ON r.id = ur.role_id "
            "WHERE r.slug = :slug"
        ),
        {"slug": SUPER_ADMIN_SLUG},
    ).all()
    return [r[0] for r in rows], [r[1] for r in rows]


def _where(table_name: str, user_ids: list[int], party_ids: list[int]) -> tuple[str, dict]:
    """The WHERE clause sparing the preserved rows, and its parameters.

    Returns an empty clause when the whole table goes — either because it holds
    no preserved rows, or because there is nothing to preserve.
    """
    predicate = ACCOUNT_SCOPED_PREDICATES.get(table_name)
    if predicate is None:
        return "", {}

    params: dict[str, list[int]] = {}
    if "user_ids" in predicate:
        # `NOT IN ()` is a syntax error, and with nothing to spare the predicate
        # is vacuous anyway — clear the table.
        if not user_ids:
            return "", {}
        params["user_ids"] = user_ids
    if "party_ids" in predicate:
        if not party_ids:
            return "", {}
        params["party_ids"] = party_ids
    return f" WHERE {predicate}", params


def _statement(sql: str, params: dict):
    """A text() with every list parameter bound as expanding."""
    stmt = text(sql)
    for name in params:
        stmt = stmt.bindparams(bindparam(name, expanding=True))
    return stmt


def preview_club_data(db) -> dict[str, int]:
    """Row counts a reset would delete, per table. Only non-empty tables."""
    _check_metadata_is_classified()
    user_ids, party_ids = _preserved_ids(db)

    counts: dict[str, int] = {}
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in PRESERVED_TABLES:
            continue
        where, params = _where(table.name, user_ids, party_ids)
        stmt = _statement(f"SELECT count(*) FROM {table.name}{where}", params)
        count = db.execute(stmt, params).scalar_one()
        if count:
            counts[table.name] = count
    return counts


def reset_club_data(db) -> dict[str, int]:
    """Delete every club-scoped row. Returns what was removed, per table.

    Does not commit — the caller owns the transaction, so a failure part-way
    through leaves the instance exactly as it was.
    """
    _check_metadata_is_classified()
    user_ids, party_ids = _preserved_ids(db)

    deleted: dict[str, int] = {}
    # Dependency order, children first, so plain DELETEs never trip a foreign
    # key and nothing needs CASCADE — which on a TRUNCATE would happily follow
    # the references back into `users` and delete the operator too.
    for table in reversed(Base.metadata.sorted_tables):
        if table.name in PRESERVED_TABLES:
            continue
        where, params = _where(table.name, user_ids, party_ids)
        result = db.execute(_statement(f"DELETE FROM {table.name}{where}", params), params)
        if result.rowcount:
            deleted[table.name] = result.rowcount

    # The deletes went out as SQL, so the session's identity map still holds the
    # objects they removed. Without this, re-creating the organization — same
    # `id = 1`, since the table is single-row — collides with the stale instance
    # and SQLAlchemy warns about a duplicate identity key.
    db.expire_all()
    return deleted
