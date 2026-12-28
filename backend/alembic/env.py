"""Alembic environment configuration."""

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from app.db.base import Base

# Import all models so Alembic can detect them
from app.domains.organizations.models import OrganizationSettings  # noqa: F401
from app.domains.persons.models import (  # noqa: F401
    Address,
    Contact,
    ContactType,
    Person,
)
from app.domains.auth.models import User, UserIdentity  # noqa: F401
from app.domains.members.models import Member, MembershipType  # noqa: F401
from app.domains.audit.models import AuditLog  # noqa: F401
from app.domains.activities.models import Activity, ActivityModality, ActivityPrice  # noqa: F401
from app.domains.billing.models import (  # noqa: F401
    BillingRun,
    Concept,
    Receipt,
    WebhookEvent,
)
from app.domains.communications.models import (  # noqa: F401
    Announcement,
    AnnouncementRecipient,
    Notification,
)
from app.domains.reminders.models import Reminder  # noqa: F401
from app.domains.mailing.models import MailTransportHealth  # noqa: F401
from app.domains.custom_fields.models import (  # noqa: F401
    CustomFieldDefinition,
    CustomFieldValue,
)
from app.domains.bookings.models import (  # noqa: F401
    Booking,
    Space,
    SpaceSlot,
)
from app.domains.consents.models import (  # noqa: F401
    ConsentDocument,
    MemberConsent,
)

config = context.config

if config.config_file_name is not None:
    # `disable_existing_loggers=False` deliberately, against fileConfig's
    # default. The default switches off every logger not named in alembic.ini,
    # which is every `app.*` logger, for the rest of the process. That is wrong
    # whenever alembic shares a process with the application, and it was the
    # cause of memship#506: `command.upgrade()` in one test silenced
    # `app.core.security.rate_limit`, so the two tests asserting that the Redis
    # fallback and recovery are logged found no records and failed. They passed
    # alone, failed after any alembic-invoking test, and passed in CI because
    # unit tests run as their own job there.
    #
    # Alembic still gets the logging it configures for itself; it just no
    # longer turns the application's loggers off on the way in.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata

# Override sqlalchemy.url from environment if available
database_url = os.getenv("DATABASE_URL")
if database_url:
    config.set_main_option("sqlalchemy.url", database_url)


def run_migrations_offline() -> None:
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            # Off by default, and the reason 28 server defaults drifted apart
            # unnoticed: the models declared them Python-side as `default=`,
            # which never reaches the DDL, while the migrations wrote real
            # DEFAULT clauses. Without this, `alembic check` compares neither
            # and reports a clean diff on a schema that disagrees with itself.
            compare_server_default=True,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
