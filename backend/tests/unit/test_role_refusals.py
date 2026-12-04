"""The delegable bound and the assignment refusals (#88).

`assignment_refusal` is the single place the assignment rules live: the read
path renders what it returns, the write paths raise it. These tests pin the
rules themselves; the API-level behaviour is covered in
`tests/integration/api/v1/test_roles_api.py`.
"""

from dataclasses import dataclass, field

import pytest

from app.core.permissions import (
    ALL_KEYS,
    DELEGABLE_KEYS,
    NON_DELEGABLE_KEYS,
    RESERVED_KEYS,
    SUPER_ADMIN_SLUG,
)
from app.domains.auth.roles import (
    RefusalReason,
    assignment_refusal,
    is_assignable_by,
    role_permission_keys,
)


@dataclass
class FakeRole:
    slug: str
    permission_keys: set[str] = field(default_factory=set)


@dataclass
class FakeUser:
    roles: list[FakeRole] = field(default_factory=list)
    id: int = 1


def _admin(*keys: str) -> FakeUser:
    return FakeUser(roles=[FakeRole(slug="admin", permission_keys=set(keys))])


def _super_admin() -> FakeUser:
    return FakeUser(roles=[FakeRole(slug=SUPER_ADMIN_SLUG)])


class TestThePartitionIsPinned:
    """Decision 7.1: a key added to the catalog fails here until someone
    classifies it deliberately, so the key-by-key review of 2026-12-01
    survives the next key."""

    def test_the_three_sets_partition_the_catalog(self):
        assert DELEGABLE_KEYS | NON_DELEGABLE_KEYS | RESERVED_KEYS == ALL_KEYS

    def test_the_sets_are_pairwise_disjoint(self):
        assert not DELEGABLE_KEYS & NON_DELEGABLE_KEYS
        assert not DELEGABLE_KEYS & RESERVED_KEYS
        assert not NON_DELEGABLE_KEYS & RESERVED_KEYS

    def test_the_counts_are_the_reviewed_ones(self):
        assert len(DELEGABLE_KEYS) == 36
        assert len(NON_DELEGABLE_KEYS) == 6
        assert len(RESERVED_KEYS) == 2
        assert len(ALL_KEYS) == 44


class TestSuperAdminRoleSide:
    def test_the_super_admin_role_grants_the_whole_catalog(self):
        """The stored rows are deliberately empty, and the empty set is a
        subset of every caller's permissions — if this ever returned the rows,
        `granted <= held` would let any administrator assign super_admin."""
        assert role_permission_keys(FakeRole(slug=SUPER_ADMIN_SLUG)) == ALL_KEYS


class TestAssignmentRefusal:
    def test_super_admin_role_is_refused_with_its_own_reason(self):
        refusal = assignment_refusal(FakeRole(slug=SUPER_ADMIN_SLUG), _admin("users.write"))

        assert refusal is not None
        assert refusal.reason is RefusalReason.SUPER_ADMIN_ONLY
        assert refusal.keys == frozenset()

    def test_a_super_admin_assigns_super_admin(self):
        assert assignment_refusal(FakeRole(slug=SUPER_ADMIN_SLUG), _super_admin()) is None

    def test_a_super_admin_is_never_refused(self):
        role = FakeRole(slug="admin", permission_keys=set(NON_DELEGABLE_KEYS))

        assert assignment_refusal(role, _super_admin()) is None

    def test_keys_not_held_are_an_escalation_even_when_also_non_delegable(self):
        """`settings.custom_fields.write` is non-delegable AND outside the admin
        seed set. It keeps the escalation code: the refusals that existed before
        the bound keep their wire value (decision 7.5 cuts the other way only
        for super_admin)."""
        role = FakeRole(slug="schema-editor", permission_keys={"settings.custom_fields.write"})
        caller = _admin("members.read")

        refusal = assignment_refusal(role, caller)

        assert refusal.reason is RefusalReason.EXCEEDS_CALLER
        assert refusal.keys == frozenset({"settings.custom_fields.write"})

    @pytest.mark.parametrize(
        "key", sorted(NON_DELEGABLE_KEYS - {"settings.custom_fields.write"})
    )
    def test_each_held_non_delegable_key_is_refused_as_not_delegable(self, key):
        role = FakeRole(slug="custom", permission_keys={key})
        caller = _admin(key, "members.read")

        refusal = assignment_refusal(role, caller)

        assert refusal.reason is RefusalReason.NOT_DELEGABLE
        assert refusal.keys == frozenset({key})

    def test_delegable_keys_the_caller_holds_pass(self):
        role = FakeRole(slug="treasurer", permission_keys={"billing.read", "billing.write"})
        caller = _admin("billing.read", "billing.write", "members.read")

        assert assignment_refusal(role, caller) is None
        assert is_assignable_by(role, caller)

    def test_the_refusal_names_only_the_offending_keys(self):
        role = FakeRole(
            slug="custom", permission_keys={"users.write", "users.read", "billing.read"}
        )
        caller = _admin("users.write", "users.read", "billing.read")

        refusal = assignment_refusal(role, caller)

        assert refusal.reason is RefusalReason.NOT_DELEGABLE
        assert refusal.keys == frozenset({"users.write", "users.read"})
