"""The invitations table, so an admin can be onboarded without shell access

Revision ID: 9eb3195512c9
Revises: c8e4a7b2f193
Create Date: 2026-11-30

``#63``. ``domains/auth/service.py`` holds the only ``User(...)`` construction
outside the seed CLI and it belongs to public self-registration, so on an
install with ``public_registration`` off there is no way to onboard a second
administrator at all. One super admin is a single point of failure whose only
documented mitigation is a shell on the box.

A table of its own, not a half-created ``users`` row. ``users.email`` is
unique, so a placeholder account would squat the address and an expired or
revoked invitation would then block that person from ever registering
themselves. A pending invitee also has no password, must not authenticate, and
must not appear in the user list as though real.

``token_hash`` holds a SHA-256 and never the token, following
``auth.service.token_digest``, which already does this for the verification and
reset tokens. The plaintext exists once, in the mail or in the copied link, so
a leaked backup carries no usable invitations. That matters more here than
elsewhere because an invitation can mint a super admin.

Two indexes beyond the primary key, and the second is the interesting one.
``uq_invitations_pending_email`` is **partial**, over
``accepted_at IS NULL AND revoked_at IS NULL``, which allows one *live*
invitation per address while letting the accepted and revoked rows this table
deliberately keeps accumulate beside it. The rows are the record of who let
whom in, so nothing here is deleted on accept.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '9eb3195512c9'
down_revision: Union[str, None] = 'c8e4a7b2f193'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'invitations',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('email', sa.String(length=255), nullable=False),
        sa.Column('role_id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('invited_by_user_id', sa.Integer(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=True),
        sa.Column('accepted_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(['invited_by_user_id'], ['users.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['role_id'], ['roles.id'], ondelete='RESTRICT'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash', name='uq_invitations_token_hash'),
    )
    op.create_index('idx_invitations_email', 'invitations', ['email'], unique=False)
    # One live invitation per address; accepted and revoked rows are kept and
    # must not block a fresh invite to the same person.
    op.create_index(
        'uq_invitations_pending_email',
        'invitations',
        ['email'],
        unique=True,
        postgresql_where=sa.text('accepted_at IS NULL AND revoked_at IS NULL'),
    )


def downgrade() -> None:
    op.drop_index('uq_invitations_pending_email', table_name='invitations', postgresql_where=sa.text('accepted_at IS NULL AND revoked_at IS NULL'))
    op.drop_index('idx_invitations_email', table_name='invitations')
    op.drop_table('invitations')
