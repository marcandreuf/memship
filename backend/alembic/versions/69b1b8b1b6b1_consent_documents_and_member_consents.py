"""Consent documents and member consents

Revision ID: 69b1b8b1b6b1
Revises: 4f71e702768a
Create Date: 2026-12-28

The club publishes its legal documents as titled links and each member answers
them; the required answers gate the member portal. This is the organisation
level counterpart of ``activity_consents`` / ``registration_consents``, which
has carried the same document-plus-answer shape at activity level since the
activities module shipped.

Acceptances key on ``members``, not ``users``. An administration-created member
has no user row, and giving it an account later does not change which party
accepted what.

Three constraints carry rulings rather than mechanics. ``version`` on the
document and ``document_version`` on the answer are compared by the gate, so
raising a document's version re-arms it for the whole membership — including
when the bump is only the addition of a locale. ``locales`` records which
languages the club says a document is published in, never empty, because the
product does not translate these documents and a member outside the set is
shown the document as authored with its language named. And ``granted`` is
false for a recorded refusal of an optional document, which is an answer; an
unanswered document has no row at all.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '69b1b8b1b6b1'
down_revision: Union[str, None] = '4f71e702768a'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('consent_documents',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('slug', sa.String(length=100), nullable=False),
    sa.Column('title', sa.String(length=255), nullable=False),
    sa.Column('url', sa.Text(), nullable=False),
    sa.Column('category', sa.String(length=20), server_default='required', nullable=False),
    sa.Column('version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('locales', postgresql.ARRAY(sa.String(length=10)), server_default='{es}', nullable=False),
    sa.Column('is_active', sa.Boolean(), server_default='true', nullable=False),
    sa.Column('display_order', sa.Integer(), server_default='1', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint("category IN ('notice', 'required', 'optional')", name='valid_consent_document_category'),
    sa.CheckConstraint("locales <@ ARRAY['es', 'ca', 'en']::varchar[]", name='valid_consent_document_locales'),
    sa.CheckConstraint('cardinality(locales) >= 1', name='consent_document_locales_not_empty'),
    sa.CheckConstraint('version >= 1', name='consent_document_version_positive'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('slug', name='uq_consent_documents_slug')
    )
    op.create_index('ix_consent_documents_active', 'consent_documents', ['is_active'], unique=False)
    op.create_table('member_consents',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('member_id', sa.Integer(), nullable=False),
    sa.Column('document_id', sa.Integer(), nullable=False),
    sa.Column('granted', sa.Boolean(), server_default='true', nullable=False),
    sa.Column('document_version', sa.Integer(), server_default='1', nullable=False),
    sa.Column('accepted_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
    sa.CheckConstraint('document_version >= 1', name='member_consent_version_positive'),
    sa.ForeignKeyConstraint(['document_id'], ['consent_documents.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['member_id'], ['members.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('member_id', 'document_id', name='uq_member_consent')
    )
    op.create_index('ix_member_consents_document_id', 'member_consents', ['document_id'], unique=False)
    op.create_index('ix_member_consents_member_id', 'member_consents', ['member_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_member_consents_member_id', table_name='member_consents')
    op.drop_index('ix_member_consents_document_id', table_name='member_consents')
    op.drop_table('member_consents')
    op.drop_index('ix_consent_documents_active', table_name='consent_documents')
    op.drop_table('consent_documents')
