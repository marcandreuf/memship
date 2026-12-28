"""Organisation-level consent documents and the members' answers to them.

The club publishes titled links to its own legal documents; a member answers
each one, and the required answers gate the member portal. This copies the
shape ``ActivityConsent`` / ``RegistrationConsent`` already has at activity
level (``activities/models.py:255`` and ``:464``) and raises it to the
organisation, so the two consent mechanisms read the same way.

Acceptances hang off ``members``, not ``users``: an administration-created
member has no user row, and the account it is given later does not change which
party accepted what.

Two columns exist only because a ruling asked for them, and both are easy to
mistake for incidental:

``version`` on the document, mirrored by ``document_version`` on the answer,
is what lets a revised document be re-collected. The gate compares the two, so
bumping a document's version re-arms it for the whole membership. Adding a
locale is such a bump, which is correct and surprising the first time.

``locales`` is the set of languages the club says this document is published
in. A member whose locale is in the set reads it in their own language; a
member outside it reads it as authored, with the language named. The product
does not translate these documents, so this records what the club has rather
than what it ought to have.
"""

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import relationship

from app.db.base import Base

CATEGORY_NOTICE = "notice"
CATEGORY_REQUIRED = "required"
CATEGORY_OPTIONAL = "optional"
CONSENT_CATEGORIES = (CATEGORY_NOTICE, CATEGORY_REQUIRED, CATEGORY_OPTIONAL)

SUPPORTED_LOCALES = ("es", "ca", "en")


class ConsentDocument(Base):
    """One document the club publishes, as a titled link."""

    __tablename__ = "consent_documents"
    __table_args__ = (
        UniqueConstraint("slug", name="uq_consent_documents_slug"),
        CheckConstraint(
            "category IN ('notice', 'required', 'optional')",
            name="valid_consent_document_category",
        ),
        CheckConstraint(
            "locales <@ ARRAY['es', 'ca', 'en']::varchar[]",
            name="valid_consent_document_locales",
        ),
        CheckConstraint(
            "cardinality(locales) >= 1",
            name="consent_document_locales_not_empty",
        ),
        CheckConstraint("version >= 1", name="consent_document_version_positive"),
        Index("ix_consent_documents_active", "is_active"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    slug = Column(String(100), nullable=False)
    title = Column(String(255), nullable=False)
    url = Column(Text, nullable=False)
    # ``notice`` is shown and not answered; ``required`` gates the portal;
    # ``optional`` is answered either way and stays revocable.
    category = Column(String(20), nullable=False, server_default=CATEGORY_REQUIRED)
    # Bumped by the club when the wording changes. Re-arms the gate for everyone,
    # because the gate compares this against MemberConsent.document_version.
    version = Column(Integer, nullable=False, default=1, server_default="1")
    # The locales the club says this document is published in. Never empty.
    locales = Column(
        ARRAY(String(10)), nullable=False, server_default="{es}"
    )
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    display_order = Column(Integer, nullable=False, default=1, server_default="1")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    consents = relationship(
        "MemberConsent", back_populates="document", cascade="all, delete-orphan"
    )


class MemberConsent(Base):
    """One member's answer to one document, at the version they answered."""

    __tablename__ = "member_consents"
    __table_args__ = (
        UniqueConstraint("member_id", "document_id", name="uq_member_consent"),
        CheckConstraint(
            "document_version >= 1", name="member_consent_version_positive"
        ),
        Index("ix_member_consents_member_id", "member_id"),
        Index("ix_member_consents_document_id", "document_id"),
    )

    id = Column(Integer, primary_key=True, autoincrement=True)
    member_id = Column(
        Integer, ForeignKey("members.id", ondelete="CASCADE"), nullable=False
    )
    document_id = Column(
        Integer,
        ForeignKey("consent_documents.id", ondelete="CASCADE"),
        nullable=False,
    )
    # False is a recorded refusal of an optional document, which is an answer.
    # An unanswered document has no row at all.
    granted = Column(Boolean, nullable=False, default=True, server_default="true")
    # The document version this answer was given against. The gate compares it
    # to the document's current version, so a bump re-arms the question.
    document_version = Column(Integer, nullable=False, default=1, server_default="1")
    accepted_at = Column(DateTime(timezone=True), server_default=func.now())

    document = relationship("ConsentDocument", back_populates="consents")
    member = relationship("Member")
