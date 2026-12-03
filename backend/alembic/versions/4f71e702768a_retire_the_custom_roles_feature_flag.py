"""Retire the custom_roles feature flag

Revision ID: 4f71e702768a
Revises: d4b7c1e95a62
Create Date: 2026-12-03

The flag gated the Roles and Accounts settings screens and their API — never
the permission layer, which ``resolve_permissions`` answers without reading it.
It was the one module gate whose functionality no member ever sees, and it put
the only administrative kill switch (the account lock) behind a toggle whose
stated subject was custom staff roles. Retired; the screens are always on,
like members and receipts.

This scrubs the stored key from the single ``organization_settings`` row.
Without it the key would sit there forever: the settings update merges
sparsely, so a stored key can never be deleted through the API, and the
unauthenticated branding endpoint would keep advertising a flag no release
reads. This is narrower than the stray-key tolerance #494 decided — that
leaves *unknown* keys alone because their intent is unknowable; this removes
one named key the product itself retired.

The downgrade restores ``true`` unconditionally. The value being scrubbed is
not preserved anywhere, and ``true`` is both what every fresh install was
seeded with and the only value under which the previous release's Roles and
Accounts screens work at all.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "4f71e702768a"
down_revision: Union[str, None] = "d4b7c1e95a62"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        "UPDATE organization_settings"
        " SET features = features - 'custom_roles'"
        " WHERE features ? 'custom_roles'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE organization_settings"
        " SET features = jsonb_set(COALESCE(features, '{}'::jsonb), '{custom_roles}', 'true'::jsonb)"
    )
