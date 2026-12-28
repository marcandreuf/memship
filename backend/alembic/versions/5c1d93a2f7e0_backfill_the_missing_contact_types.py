"""Backfill the contact types the seeder stopped creating

Revision ID: 5c1d93a2f7e0
Revises: 69b1b8b1b6b1
Create Date: 2026-12-28

`seed_contact_types` returned early whenever `contact_types` held any row at
all. From v3.0.1 it always did: `7b3c9e2a4d51` inserts `phone_main` and
`website` and `c8e4a7b2f193` inserts `email_main`, all before the seeder runs.
So every installation created on v3.0.1 or later is missing `phone_home`,
`phone_mobile`, `phone_work`, `phone_emergency`, `email_work` and `email_other`
— and a member who typed a phone number into their profile had it silently
discarded, because the write looks up `phone_mobile` and skips when it is
absent (#709).

Fixing the seeder does nothing for those installations, because upgrading does
not run the seeder. This is the delivery mechanism they already run: the API
container executes `alembic upgrade head` on start, so the repair needs no
operator action and no SQL to paste.

The rows are the same seven `app.cli.seed.CONTACT_TYPES` holds, as literals
rather than an import — a migration has to keep describing the database as it
was when it was written, and importing a list that later changes would make this
migration do something different in a year. The overlap with the seeder is
therefore real and deliberate, and it already existed for `email_main`, which
both the seeder and `c8e4a7b2f193` write.

`ON CONFLICT (code) DO NOTHING`, not `DO UPDATE`. An operator may have renamed a
type or edited its description, and a backfill has no business overwriting that;
the only thing being repaired is absence. Idempotent, so re-running the chain is
safe, and so is an installation that already has all seven.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '5c1d93a2f7e0'
down_revision: Union[str, None] = '69b1b8b1b6b1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONTACT_TYPES = [
    ("phone_home", "Home Phone", "Home phone number", "phone", 1),
    ("phone_mobile", "Mobile Phone", "Mobile phone number", "phone", 2),
    ("phone_work", "Work Phone", "Work phone number", "phone", 3),
    ("phone_emergency", "Emergency Phone", "Emergency contact phone", "phone", 4),
    ("email_main", "Main Email", "The address the organisation writes to", "email", 0),
    ("email_work", "Work Email", "Work email address", "email", 5),
    ("email_other", "Other Email", "Other email address", "email", 6),
]


def upgrade() -> None:
    connection = op.get_bind()
    for code, name, description, channel, display_order in CONTACT_TYPES:
        connection.execute(
            sa.text(
                "INSERT INTO contact_types "
                "(code, name, description, channel, is_active, display_order) "
                "VALUES (:code, :name, :description, :channel, true, :display_order) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {
                "code": code,
                "name": name,
                "description": description,
                "channel": channel,
                "display_order": display_order,
            },
        )


def downgrade() -> None:
    """Deliberately does nothing.

    Reference data this migration may not have inserted cannot be removed by it.
    An installation seeded before v3.0.1 has had all seven types since its first
    run, and deleting them on a downgrade would take the member contacts that
    reference them with it — `contacts.contact_type_id` is the parent of real
    member data. Absence is what was repaired; nothing here is reversible
    without destroying rows this migration never created.
    """
