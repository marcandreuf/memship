"""Which of the club's required documents a member still owes an answer to.

The gate in ``app.core.security.dependencies`` is the only caller that matters:
it asks this, and refuses the request when the answer is non-empty.

What counts as owed, and why each clause is there:

- the document is ``required`` — ``notice`` is shown and never answered, and an
  ``optional`` consent may be skipped forever, because a consent that had to be
  given before a member could proceed is poor evidence of having been freely
  given (8.7)
- the document is ``is_active`` — a withdrawn document stops blocking at once
- the member has a row for it with ``granted`` true — a recorded refusal of a
  *required* document leaves the member outside, which is the only coherent
  reading of refusing something the club requires
- that row's ``document_version`` equals the document's current ``version`` —
  this is the whole mechanism of 8.3. Bumping a version re-arms the question for
  everyone who answered an earlier one, including when the only change is a
  locale being added to ``locales``
"""

from sqlalchemy.orm import Session

from app.domains.consents.models import (
    CATEGORY_REQUIRED,
    ConsentDocument,
    MemberConsent,
)


def outstanding_required_documents(
    db: Session, member_id: int
) -> list[ConsentDocument]:
    """Active required documents this member has not accepted at the current version.

    Ordered the way the landing shows them, so the caller never has to re-sort.
    """
    accepted = (
        db.query(MemberConsent.document_id)
        .join(ConsentDocument, ConsentDocument.id == MemberConsent.document_id)
        .filter(
            MemberConsent.member_id == member_id,
            MemberConsent.granted.is_(True),
            MemberConsent.document_version == ConsentDocument.version,
        )
        .subquery()
    )

    return (
        db.query(ConsentDocument)
        .filter(
            ConsentDocument.category == CATEGORY_REQUIRED,
            ConsentDocument.is_active.is_(True),
            ConsentDocument.id.not_in(db.query(accepted.c.document_id)),
        )
        .order_by(ConsentDocument.display_order, ConsentDocument.id)
        .all()
    )


def describe_outstanding(documents: list[ConsentDocument]) -> list[dict]:
    """The outstanding documents as the refusal carries them to the client.

    The reason for a refusal travels as data. A client rendering the welcome
    landing needs the title, the link and the languages the club publishes each
    document in; working any of that out from a slug would be guessing.
    """
    return [
        {
            "id": document.id,
            "slug": document.slug,
            "title": document.title,
            "url": document.url,
            "version": document.version,
            "locales": list(document.locales),
        }
        for document in documents
    ]
