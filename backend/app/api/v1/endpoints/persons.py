"""Person endpoints."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.db_utils import get_person_by_party_or_404
from app.core.authorization import require_any_permission, user_has
from app.db.session import get_db
from app.domains.auth.models import User
from app.domains.members.schemas import PersonResponse
from app.domains.persons.gender import require_offered_gender
from app.domains.persons.schemas import PersonUpdate
from app.domains.persons.service import MailAddressInUse, change_person_email

router = APIRouter(prefix="/persons", tags=["persons"])


@router.get("/{person_id}", response_model=PersonResponse)
def get_person(
    person_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_permission("members.read", "self.profile.read")),
):
    person = get_person_by_party_or_404(db, person_id)

    # Members can only view their own person
    if not user_has(current_user, "members.read") and current_user.party_id != person_id:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    return person


@router.put("/{person_id}", response_model=PersonResponse)
def update_person(
    person_id: int,
    data: PersonUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_any_permission("members.write", "self.profile.write")),
):
    """Update a person's own fields.

    A real schema since #387. This endpoint used to take ``data: dict`` and
    filter it against a hand-written set, which answered 200 for any field it
    silently dropped — the loosest write path in the backend, and the one
    ``extra="forbid"`` on the schemas could never have reached.
    """
    person = get_person_by_party_or_404(db, person_id)

    if not user_has(current_user, "members.write") and current_user.party_id != person_id:
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    changes = data.model_dump(exclude_unset=True)
    if "gender" in changes:
        require_offered_gender(db, changes["gender"], person.gender)

    # The mailing address is a contact row with a trigger behind it, not a
    # column on this model, so it cannot go through the loop below. Same
    # routing as the member update endpoint (#636, #473).
    if "email" in changes:
        # Open to the member since #473: this is the address the club writes
        # to, not the one the account signs in with, and the login no longer
        # has a write path anywhere. It was staff-only between #637 and here,
        # which was right while one address did both jobs. ``self_service``
        # carries the one restriction that remains; the rule is in the service.
        try:
            change_person_email(
                db,
                person,
                changes.pop("email"),
                self_service=not user_has(current_user, "members.write"),
            )
        except MailAddressInUse as e:
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e))
        except ValueError as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))

    for key, value in changes.items():
        setattr(person, key, value)

    db.commit()
    db.refresh(person)
    return person
