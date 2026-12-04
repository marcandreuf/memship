"""Role assignment, authoring and the assignment refusals."""

import re
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy.orm import Session

from app.core.authorization import resolve_permissions
from app.core.permissions import (
    ALL_KEYS,
    NON_DELEGABLE_KEYS,
    RESERVED_KEYS,
    SUPER_ADMIN_SLUG,
)
from app.domains.audit.models import AuditLog
from app.domains.auth.models import Role, RolePermission, User, UserRoleAssignment


class RoleError(Exception):
    pass


class SlugTaken(RoleError):
    def __init__(self, slug: str, name: str):
        self.slug, self.name = slug, name
        super().__init__(slug)


class UnknownPermissions(RoleError):
    def __init__(self, keys: set[str]):
        self.keys = keys
        super().__init__(", ".join(sorted(keys)))


class ReservedPermissions(RoleError):
    def __init__(self, keys: set[str]):
        self.keys = keys
        super().__init__(", ".join(sorted(keys)))


class RoleInUse(RoleError):
    def __init__(self, count: int):
        self.count = count
        super().__init__(str(count))


class SystemRoleLocked(RoleError):
    pass


class RefusalReason(StrEnum):
    """Why an assignment is refused. These are wire codes: the API serves them
    verbatim and the UI maps each to a locale key, never guessing from a slug
    (#88, decision 6.3). `EXCEEDS_CALLER` keeps the wire value the UI already
    handles."""

    SUPER_ADMIN_ONLY = "super_admin_only"
    EXCEEDS_CALLER = "escalation_blocked"
    NOT_DELEGABLE = "not_delegable"
    TARGET_PROTECTED = "target_roles_protected"


@dataclass(frozen=True)
class Refusal:
    reason: RefusalReason
    keys: frozenset[str] = field(default_factory=frozenset)


class AssignmentRefused(RoleError):
    def __init__(self, refusal: Refusal):
        self.refusal = refusal
        super().__init__(refusal.reason)


class RolesRequired(RoleError):
    pass


class LastSuperAdmin(RoleError):
    pass


def assign_roles(db: Session, user: User, *extra_slugs: str) -> None:
    """Attach the roles named by slug, and only those.

    ``member`` is one of them, not a floor: an account that administers the
    instance is not thereby a member of the club (#168), so the caller that
    means "this is a member" says so. Passing no slug at all leaves the account
    with no roles and so no permissions — callers are expected to name one.
    """
    slugs = set(extra_slugs)
    roles = db.query(Role).filter(Role.slug.in_(slugs)).all()

    already = {a.role_id for a in user.role_assignments}
    for role in roles:
        if role.id not in already:
            db.add(UserRoleAssignment(user_id=user.id, role_id=role.id))


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")[:50]


def validate_keys(keys: set[str], *, is_system: bool) -> None:
    unknown = keys - ALL_KEYS
    if unknown:
        raise UnknownPermissions(unknown)
    reserved = keys & RESERVED_KEYS
    if reserved and not is_system:
        raise ReservedPermissions(reserved)


def assigned_user_count(db: Session, role_id: int) -> int:
    return (
        db.query(UserRoleAssignment).filter(UserRoleAssignment.role_id == role_id).count()
    )


def role_permission_keys(role: Role) -> frozenset[str]:
    """What holding this role grants. ``super_admin`` stores no rows, so it must
    be answered from the catalog — see ``resolve_permissions``."""
    if role.slug == SUPER_ADMIN_SLUG:
        return ALL_KEYS
    return frozenset(role.permission_keys & ALL_KEYS)


def _is_super_admin(caller: User) -> bool:
    return any(r.slug == SUPER_ADMIN_SLUG for r in caller.roles)


def assignment_refusal(role: Role, caller: User) -> Refusal | None:
    """Why this caller may not assign this role, or ``None`` if they may.

    The single place the assignment rules live (#88, decision 6.1): the read
    path renders what it returns, the write paths raise it, so a disabled
    checkbox, a refused save and a refused invitation always give one answer.

    Order matters between the last two checks. A key the caller does not hold
    is reported as ``EXCEEDS_CALLER`` even when it is also non-delegable, so
    the subset refusals that existed before the delegable bound keep their
    wire code; ``NOT_DELEGABLE`` is reserved for keys the caller holds but may
    not pass on, which is the case #88 added.
    """
    if role.slug == SUPER_ADMIN_SLUG:
        if _is_super_admin(caller):
            return None
        return Refusal(RefusalReason.SUPER_ADMIN_ONLY)
    if _is_super_admin(caller):
        return None

    granted = role_permission_keys(role)
    exceeding = granted - resolve_permissions(caller)
    if exceeding:
        return Refusal(RefusalReason.EXCEEDS_CALLER, frozenset(exceeding))

    not_delegable = granted & NON_DELEGABLE_KEYS
    if not_delegable:
        return Refusal(RefusalReason.NOT_DELEGABLE, frozenset(not_delegable))
    return None


def is_assignable_by(role: Role, caller: User) -> bool:
    return assignment_refusal(role, caller) is None


def _audit(
    db: Session, *, table: str, record_id: int, action: str, actor: User, fields: list[str]
) -> None:
    db.add(
        AuditLog(
            table_name=table,
            record_id=record_id,
            action=action,
            user_id=actor.id,
            changed_fields=fields,
        )
    )


def create_role(
    db: Session, *, name: str, description: str | None, keys: set[str], actor: User
) -> Role:
    validate_keys(keys, is_system=False)
    slug = slugify(name)
    clash = db.query(Role).filter(Role.slug == slug).first()
    if clash is not None:
        raise SlugTaken(slug, clash.name)

    role = Role(slug=slug, name=name.strip(), description=description, is_system=False)
    role.permissions = [RolePermission(permission_key=k) for k in sorted(keys)]
    db.add(role)
    db.flush()
    _audit(
        db,
        table="roles",
        record_id=role.id,
        action="create",
        actor=actor,
        fields=[f"+{k}" for k in sorted(keys)],
    )
    return role


def update_role(
    db: Session,
    role: Role,
    *,
    name: str | None,
    description: str | None,
    keys: set[str] | None,
    actor: User,
) -> Role:
    if role.slug == SUPER_ADMIN_SLUG:
        raise SystemRoleLocked()

    changed: list[str] = []

    if keys is not None:
        validate_keys(keys, is_system=role.is_system)
        before = role.permission_keys
        changed += [f"+{k}" for k in sorted(keys - before)]
        changed += [f"-{k}" for k in sorted(before - keys)]
        role.permissions = [RolePermission(permission_key=k) for k in sorted(keys)]

    # A system role's name and slug are fixed; only its permission set is tunable.
    if not role.is_system:
        if name is not None and name.strip() != role.name:
            role.name = name.strip()
            changed.append("name")
        if description is not None and description != role.description:
            role.description = description
            changed.append("description")

    db.flush()
    if changed:
        _audit(
            db,
            table="roles",
            record_id=role.id,
            action="update",
            actor=actor,
            fields=changed,
        )
    return role


def delete_role(db: Session, role: Role, *, actor: User) -> None:
    if role.is_system:
        raise SystemRoleLocked()
    count = assigned_user_count(db, role.id)
    if count:
        raise RoleInUse(count)
    role_id, slug = role.id, role.slug
    db.delete(role)
    db.flush()
    _audit(
        db, table="roles", record_id=role_id, action="delete", actor=actor, fields=[slug]
    )


def replace_user_roles(db: Session, user: User, role_ids: list[int], *, caller: User) -> None:
    if not role_ids:
        raise RolesRequired()

    roles = db.query(Role).filter(Role.id.in_(set(role_ids))).all()
    if len(roles) != len(set(role_ids)):
        raise UnknownPermissions(set())

    # The target guard (#88, decision 7.6). A replacement can remove as well as
    # grant, and the grant checks below see only the payload — without this, a
    # payload of [member] demotes another administrator. So the edit itself is
    # refused when the target holds anything the caller could not re-grant:
    # authority over an account is decided by what the account holds, the same
    # shape as the lock's super_admin_lock_requires_host (#518).
    if any(assignment_refusal(held_role, caller) for held_role in user.roles):
        raise AssignmentRefused(Refusal(RefusalReason.TARGET_PROTECTED))

    for role in roles:
        refusal = assignment_refusal(role, caller)
        if refusal is not None:
            raise AssignmentRefused(refusal)

    losing_super = any(
        r.slug == SUPER_ADMIN_SLUG for r in user.roles
    ) and not any(r.slug == SUPER_ADMIN_SLUG for r in roles)
    if losing_super and _super_admin_count(db) <= 1:
        raise LastSuperAdmin()

    keep = {r.id for r in roles}

    before = {r.slug: r.id for r in user.roles}
    by_id = {r.id: r for r in db.query(Role).filter(Role.id.in_(keep)).all()}

    db.query(UserRoleAssignment).filter(UserRoleAssignment.user_id == user.id).delete()
    db.flush()
    for role_id in sorted(keep):
        db.add(UserRoleAssignment(user_id=user.id, role_id=role_id, assigned_by=caller.id))
    db.flush()

    after = {r.slug for r in by_id.values()}
    changed = [f"+{s}" for s in sorted(after - set(before))]
    changed += [f"-{s}" for s in sorted(set(before) - after)]
    if changed:
        _audit(
            db,
            table="user_roles",
            record_id=user.id,
            action="update",
            actor=caller,
            fields=changed,
        )


def _super_admin_count(db: Session) -> int:
    return (
        db.query(UserRoleAssignment)
        .join(Role, Role.id == UserRoleAssignment.role_id)
        .filter(Role.slug == SUPER_ADMIN_SLUG)
        .count()
    )
