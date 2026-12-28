"""API v1 router aggregation."""

from fastapi import APIRouter, Depends

from app.core.security.dependencies import (
    require_approved_member,
    require_consents_accepted,
)
from app.api.v1.endpoints import (
    activities,
    activity_attachments,
    activity_consents,
    activity_cover_image,
    activity_modalities,
    activity_prices,
    auth,
    billing_runs,
    bookings,
    communications,
    concepts,
    contacts,
    custom_fields,
    discount_codes,
    donations,
    entities,
    groups,
    health,
    logo,
    mandates,
    member_card,
    member_photo,
    members,
    membership_purchase,
    payment_providers,
    remittances,
    invitations,
    roles,
    membership_types,
    persons,
    receipts,
    registrations,
    reminders,
    reports,
    seats,
    settings,
    webhooks,
)

# Routers closed to members whose registration is still awaiting admin approval,
# and to members who still owe an answer to one of the club's required documents.
# Deliberately NOT applied to: auth (login/verify/resend/logout/me), settings
# (portal branding for the shell), members (its own guards; self-service profile
# must stay reachable so a pending applicant can review their data), health and
# webhooks (unauthenticated by design).
#
# The two gates carry the same exemptions, and that is not a coincidence that
# can be allowed to drift. #690 ruling 8.6 keeps the member's own profile and the
# club's published documents reachable behind the consent gate, and `members` is
# already outside this list for the approval gate; the exempt sets coincide
# exactly. A router added later that needs one gate and not the other needs its
# own list and a stated reason, not a quiet omission from this one.
#
# `require_consents_accepted` depends on `require_approved_member`, so naming
# both here is belt-and-braces rather than a second query: FastAPI caches a
# dependency per request, and the approval refusal is the one a member cannot
# act on themselves, so it has to be reported first.
_member_gates = [
    Depends(require_approved_member),
    Depends(require_consents_accepted),
]

api_router = APIRouter()
api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router)
api_router.include_router(activities.router, dependencies=_member_gates)
api_router.include_router(activity_attachments.router, dependencies=_member_gates)
api_router.include_router(activity_attachments.upload_router, dependencies=_member_gates)
api_router.include_router(activity_cover_image.router, dependencies=_member_gates)
api_router.include_router(activity_consents.router, dependencies=_member_gates)
api_router.include_router(activity_modalities.router, dependencies=_member_gates)
api_router.include_router(activity_prices.router, dependencies=_member_gates)
api_router.include_router(discount_codes.router, dependencies=_member_gates)
api_router.include_router(discount_codes.validate_router, dependencies=_member_gates)
api_router.include_router(groups.router, dependencies=_member_gates)
api_router.include_router(members.router)
api_router.include_router(member_card.router, dependencies=_member_gates)
api_router.include_router(member_photo.router, dependencies=_member_gates)
api_router.include_router(membership_types.router, dependencies=_member_gates)
api_router.include_router(membership_purchase.router, dependencies=_member_gates)
api_router.include_router(donations.router, dependencies=_member_gates)
api_router.include_router(persons.router, dependencies=_member_gates)
api_router.include_router(registrations.router, dependencies=_member_gates)
api_router.include_router(reminders.router, dependencies=_member_gates)
api_router.include_router(seats.router, dependencies=_member_gates)
api_router.include_router(reports.router, dependencies=_member_gates)
api_router.include_router(settings.router)
api_router.include_router(roles.permissions_router)
api_router.include_router(roles.router)
# Before ``roles.users_router``, and that order is load-bearing. Both carry the
# ``/users`` prefix, and that router has ``GET /users/{user_id}`` with an int
# path param, so registering it first makes ``GET /users/invitations`` match
# that route and answer 422 on the parse. FastAPI resolves in registration
# order, so the literal path has to be mounted first.
#
# Separate from that router, rather than more routes on it, by #63 decision 11:
# inviting a user is its own authority question, answered by these routes alone
# rather than inherited from whatever guards role authoring picks up.
api_router.include_router(invitations.invitations_router)
api_router.include_router(invitations.public_invitations_router)
api_router.include_router(roles.users_router)
api_router.include_router(logo.router)
api_router.include_router(contacts.router, dependencies=_member_gates)
api_router.include_router(contacts.party_router, dependencies=_member_gates)
api_router.include_router(contacts.detail_router, dependencies=_member_gates)
api_router.include_router(contacts.types_router, dependencies=_member_gates)
api_router.include_router(entities.router, dependencies=_member_gates)
api_router.include_router(entities.parties_router, dependencies=_member_gates)
api_router.include_router(payment_providers.router, dependencies=_member_gates)
api_router.include_router(mandates.member_router, dependencies=_member_gates)
api_router.include_router(mandates.router, dependencies=_member_gates)
api_router.include_router(remittances.router, dependencies=_member_gates)
api_router.include_router(receipts.member_router, dependencies=_member_gates)
api_router.include_router(receipts.router, dependencies=_member_gates)
api_router.include_router(concepts.router, dependencies=_member_gates)
api_router.include_router(billing_runs.router, dependencies=_member_gates)
api_router.include_router(communications.router, dependencies=_member_gates)
api_router.include_router(communications.me_router, dependencies=_member_gates)
api_router.include_router(bookings.router, dependencies=_member_gates)
api_router.include_router(bookings.member_router, dependencies=_member_gates)
api_router.include_router(webhooks.router)
api_router.include_router(custom_fields.router)
api_router.include_router(custom_fields.me_router)
api_router.include_router(custom_fields.values_router)
