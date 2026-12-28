"""Stop a secondary email contact erasing a party's address

Revision ID: a3f6c0b84e27
Revises: 5c1d93a2f7e0
Create Date: 2026-12-28

`c8e4a7b2f193` made `party.email` a cache of the party's *primary* email
contact, maintained by `trg_party_email_from_contact`, and backfilled a primary
contact for every party that held an address so the trigger's view and the
column agreed before the trigger existed. Its own docstring says so.

Nothing maintained that invariant for parties created afterwards by the two
paths that wrote the column directly — entity creation and the seeders — so for
those the column and the trigger's view disagreed from birth, and the first
email contact written resolved the disagreement by setting `party.email` to
NULL. Recording a second address for a supplier erased the first (#717).

Two parts, and the order matters for the same reason it did in
`c8e4a7b2f193`:

1. **Backfill**, repeating that migration's insert for everything created since
   it. A party holding an address and no primary email contact gets one carrying
   that address.
2. **The trigger stops nulling.** `COALESCE(<primary contact>, party.email)`, so
   a secondary contact can never clear an address and only a primary one can
   move it.

Backfilling first means the cache is already correct everywhere before the
trigger changes, rather than relying on `COALESCE` to preserve values the
backfill would have set anyway.

**A consequence of 2, ruled on rather than discovered.** `COALESCE` makes the
column un-clearable by deleting the last primary email contact: the address
survives the contact that carried it. A party which once had an address and now
has no primary contact is far likelier to be mid-edit than genuinely
addressless, so this is the direction a mistake should fall. Deliberately
clearing an address becomes a write to the column rather than a deletion of a
contact.

The downgrade restores the nulling function. It does not remove the backfilled
contacts: they are correct, they carry addresses the column already held, and
deleting them under the restored function would null every address they are
the primary for — which is the defect this migration exists to fix.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = 'a3f6c0b84e27'
down_revision: Union[str, None] = '5c1d93a2f7e0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


# Identical to c8e4a7b2f193's function but for the COALESCE. Carried in full
# rather than patched, because `CREATE OR REPLACE` replaces the whole body and a
# migration that reconstructed it from fragments would be unreadable at the one
# moment it matters — when somebody is working out what the live trigger does.
SYNC_FUNCTION_COALESCE = """
CREATE OR REPLACE FUNCTION party_sync_email_from_primary_contact() RETURNS trigger AS $party_email$
DECLARE
    target_party BIGINT;
BEGIN
    -- Only an email contact can move the address. Without this every phone
    -- number written anywhere in the product would issue an extra UPDATE on
    -- party. Checked in the body rather than in a WHEN clause because this one
    -- trigger covers INSERT, UPDATE and DELETE, and WHEN cannot reference NEW
    -- on a delete or OLD on an insert.
    IF (TG_OP = 'INSERT' AND NEW.channel IS DISTINCT FROM 'email')
        OR (TG_OP = 'DELETE' AND OLD.channel IS DISTINCT FROM 'email')
        OR (TG_OP = 'UPDATE'
            AND NEW.channel IS DISTINCT FROM 'email'
            AND OLD.channel IS DISTINCT FROM 'email')
    THEN
        RETURN NULL;
    END IF;

    target_party := COALESCE(NEW.party_id, OLD.party_id);

    -- Recomputed from the table rather than taken from the row that fired:
    -- demoting an incumbent primary and promoting a new one are two statements,
    -- and reading the current winner each time means the order they arrive in
    -- cannot leave the cache holding the loser.
    --
    -- The outer COALESCE is #717. Without it a party with no primary email
    -- contact resolved to NULL, and "this party has no primary contact" is not
    -- the same fact as "this party has no address" — writing a *secondary*
    -- address therefore erased the address the organisation held. Only a
    -- primary contact moves the cache now; nothing about an email contact can
    -- clear it.
    UPDATE party
    SET email = COALESCE(
            (
                SELECT c.value
                FROM contacts c
                WHERE c.party_id = target_party
                  AND c.channel = 'email'
                  AND c.is_primary
                LIMIT 1
            ),
            party.email
        ),
        updated_at = now()
    WHERE id = target_party;

    RETURN NULL;
END;
$party_email$ LANGUAGE plpgsql;
"""

SYNC_FUNCTION_NULLING = """
CREATE OR REPLACE FUNCTION party_sync_email_from_primary_contact() RETURNS trigger AS $party_email$
DECLARE
    target_party BIGINT;
BEGIN
    IF (TG_OP = 'INSERT' AND NEW.channel IS DISTINCT FROM 'email')
        OR (TG_OP = 'DELETE' AND OLD.channel IS DISTINCT FROM 'email')
        OR (TG_OP = 'UPDATE'
            AND NEW.channel IS DISTINCT FROM 'email'
            AND OLD.channel IS DISTINCT FROM 'email')
    THEN
        RETURN NULL;
    END IF;

    target_party := COALESCE(NEW.party_id, OLD.party_id);

    UPDATE party
    SET email = (
            SELECT c.value
            FROM contacts c
            WHERE c.party_id = target_party
              AND c.channel = 'email'
              AND c.is_primary
            LIMIT 1
        ),
        updated_at = now()
    WHERE id = target_party;

    RETURN NULL;
END;
$party_email$ LANGUAGE plpgsql;
"""

BACKFILL = """
INSERT INTO contacts
    (party_id, contact_type_id, channel, value, is_primary, display_order, is_active)
SELECT p.id, ct.id, 'email', btrim(p.email), true, 0, true
FROM party p
CROSS JOIN (SELECT id FROM contact_types WHERE code = 'email_main') ct
WHERE p.email IS NOT NULL
  AND btrim(p.email) <> ''
  AND NOT EXISTS (
      SELECT 1 FROM contacts c
      WHERE c.party_id = p.id
        AND c.channel = 'email'
        AND c.is_primary
  )
"""


def upgrade() -> None:
    bind = op.get_bind()
    backfilled = bind.execute(sa.text(BACKFILL)).rowcount
    print(f"  Primary email contacts backfilled: {backfilled}")
    bind.execute(sa.text(SYNC_FUNCTION_COALESCE))


def downgrade() -> None:
    op.get_bind().execute(sa.text(SYNC_FUNCTION_NULLING))
