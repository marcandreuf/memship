"""Lock or unlock any account, including a super admin, from the host.

``#518`` gave the lock a write path, and ``PUT /users/{id}/lock`` refuses one
target whatever the caller holds: **a super admin's lock is not settable through
the API, by anyone.** Not by an ordinary admin with ``users.write``, not by
another super admin. This command is the way it is set, and reaching it means a
shell on the machine running the instance.

That is the point rather than a limitation. Shell access to the host is the one
credential the product can neither grant nor revoke, so it is the right place to
put authority over the account that owns the instance. The same reasoning
already governs super admin password recovery: ``request_password_reset``
refuses a super admin, because the account holds ``RESERVED_KEYS`` and anything
that can stand in for it can stand in for owning the instance.

The API's other refusal, that nobody locks themselves, has no meaning here.
There is no caller to be.

Usage:
    python -m app.cli.lock_account --list
    python -m app.cli.lock_account --email someone@example.org --lock --reason "..."
    python -m app.cli.lock_account --email someone@example.org --unlock
"""

import argparse
import sys

# Importing User alone is not enough: its relationships name classes defined in
# other modules, and SQLAlchemy cannot configure the mapper until all of them
# are registered. Standalone, that surfaces as a mapper failure the first time a
# query runs, which the test suite never sees because its conftest has already
# imported everything.
import app.db.models_registry  # noqa: F401
from app.core.permissions import SUPER_ADMIN_SLUG
from app.core.schema_types import normalize_email
from app.db.session import SessionLocal
from app.domains.auth.accounts import (
    ReasonRequired,
    apply_lock,
    is_super_admin,
)
from app.domains.auth.models import User


def _locked(db):
    return db.query(User).filter(User.is_locked.is_(True)).order_by(User.email).all()


def _unlocked_super_admins(db) -> list[User]:
    return [
        u
        for u in db.query(User).filter(User.is_locked.is_(False)).all()
        if is_super_admin(u)
    ]


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli.lock_account",
        description=(
            "Lock or unlock an account. The only way to set the lock on a super "
            "admin, which the API refuses to any caller."
        ),
    )
    parser.add_argument("--email", help="The account to act on.")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--lock", action="store_true", help="Lock the account.")
    action.add_argument("--unlock", action="store_true", help="Unlock the account.")
    parser.add_argument(
        "--reason",
        help="Why it is locked. Required with --lock, and shown to administrators only.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="Show every locked account, with its reason, and exit.",
    )
    parser.add_argument(
        "--yes",
        action="store_true",
        help="Skip the confirmation. Required to lock a super admin.",
    )
    args = parser.parse_args()

    if not args.list and not args.email:
        parser.error("--email is required unless --list is given")
    if args.email and not (args.lock or args.unlock):
        parser.error("choose one of --lock or --unlock")
    if args.lock and not args.reason:
        parser.error("--reason is required with --lock")
    if args.unlock and args.reason:
        parser.error("--reason has no meaning with --unlock")

    db = SessionLocal()
    try:
        if args.list:
            rows = _locked(db)
            if not rows:
                print("No account is locked.")
                return
            print(f"{len(rows)} locked account(s):\n")
            for u in rows:
                when = u.locked_at.isoformat(timespec="seconds") if u.locked_at else "?"
                print(f"  {u.email}\n    locked {when}: {u.locked_reason or '(no reason recorded)'}")
            return

        email = normalize_email(args.email)
        user = db.query(User).filter(User.email == email).first()
        if not user:
            print(f"No account with the address {email}.", file=sys.stderr)
            sys.exit(1)

        if args.unlock:
            if not user.is_locked:
                print(f"{email} is not locked. Nothing to do.")
                return
            apply_lock(db, user, locked=False, reason=None, actor=None)
            db.commit()
            print(f"Unlocked {email}. They can sign in again.")
            return

        if user.is_locked:
            print(f"{email} is already locked: {user.locked_reason}")
            print("Unlock it first to change the reason.")
            return

        if is_super_admin(user):
            remaining = [u for u in _unlocked_super_admins(db) if u.id != user.id]
            if not args.yes:
                print(
                    f"{email} is a super admin "
                    f"({SUPER_ADMIN_SLUG}). Locking it cannot be undone from the "
                    "web interface by anyone, including another super admin: only "
                    "this command on this host can.",
                    file=sys.stderr,
                )
                if not remaining:
                    print(
                        "It is also the last unlocked super admin, so afterwards "
                        "nobody can administer this instance through the browser.",
                        file=sys.stderr,
                    )
                print("Re-run with --yes if that is what you mean.", file=sys.stderr)
                sys.exit(1)
            if not remaining:
                print(
                    "Warning: that was the last unlocked super admin. Unlock it "
                    "with this command when you need the web interface back."
                )

        apply_lock(db, user, locked=True, reason=args.reason, actor=None)
        db.commit()
        print(f"Locked {email}: {user.locked_reason}")
        print("Their open sessions stop working on their next request.")
    except ReasonRequired as exc:
        print(f"{exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
