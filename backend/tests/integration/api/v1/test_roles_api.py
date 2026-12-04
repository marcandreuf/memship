"""Integration tests for role authoring, assignment and the escalation guard."""

from app.core.security.jwt import create_access_token
from app.core.security.password import hash_password
from app.domains.audit.models import AuditLog
from app.domains.auth.models import Role, User, UserRoleAssignment
from app.domains.organizations.models import OrganizationSettings
from app.domains.persons.models import Person


def _auth_cookie(user):
    return {"access_token": create_access_token(user.id)}


def _ensure_org(db):
    org = db.query(OrganizationSettings).filter(OrganizationSettings.id == 1).first()
    if not org:
        org = OrganizationSettings(
            id=1, name="Test Club", locale="es", timezone="Europe/Madrid",
            currency="EUR", date_format="DD/MM/YYYY", brand_color="#0083ad",
        )
        db.add(org)
    db.flush()
    return org


def _user(db, role="admin", email=None):
    email = email or f"{role}-roles-api@examplee6e3b1.com"
    person = Person(first_name=role.title(), last_name="Tester", email=email)
    db.add(person)
    db.flush()
    user = User(
        party_id=person.party_id, email=email,
        password_hash=hash_password("password123"), role=role,
    )
    db.add(user)
    db.flush()
    return user


class TestPermissionCatalog:
    def test_lists_the_whole_catalog_with_i18n_keys(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")

        r = client.get("/api/v1/permissions", cookies=_auth_cookie(admin))

        assert r.status_code == 200
        body = r.json()
        assert len(body) == 44
        entry = next(p for p in body if p["key"] == "billing.run")
        assert entry["label_key"] == "permissions.billing.run.label"
        assert entry["description_key"] == "permissions.billing.run.description"

    def test_an_admin_cannot_read_the_catalog_without_roles_read(self, client, db):
        _ensure_org(db)
        member = _user(db, "member", email="cat-member@examplee6e3b1.com")

        r = client.get("/api/v1/permissions", cookies=_auth_cookie(member))

        assert r.status_code == 403


class TestRoleAuthoring:
    def test_super_admin_creates_a_custom_role(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")

        r = client.post(
            "/api/v1/roles",
            json={"name": "Tesorero", "permission_keys": ["billing.read", "billing.write"]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 201
        assert r.json()["slug"] == "tesorero"
        assert sorted(r.json()["permission_keys"]) == ["billing.read", "billing.write"]

    def test_an_admin_cannot_author_roles(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")

        r = client.post(
            "/api/v1/roles", json={"name": "Nope"}, cookies=_auth_cookie(admin)
        )

        assert r.status_code == 403

    def test_a_reserved_key_is_refused_on_a_custom_role(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")

        r = client.post(
            "/api/v1/roles",
            json={"name": "Sneaky", "permission_keys": ["roles.write"]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "reserved_permissions"

    def test_an_unknown_key_is_refused(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")

        r = client.post(
            "/api/v1/roles",
            json={"name": "Ghost", "permission_keys": ["billing.teleport"]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 422

    def test_a_colliding_slug_is_409_not_500(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        client.post("/api/v1/roles", json={"name": "Tesorero"}, cookies=_auth_cookie(boss))

        r = client.post(
            "/api/v1/roles", json={"name": "  tesorero "}, cookies=_auth_cookie(boss)
        )

        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "role_slug_exists"

    def test_a_system_role_cannot_be_deleted(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        r = client.delete(f"/api/v1/roles/{admin_role.id}", cookies=_auth_cookie(boss))

        assert r.status_code == 403

    def test_deleting_a_role_in_use_reports_the_count(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        created = client.post(
            "/api/v1/roles",
            json={"name": "Coordinador", "permission_keys": ["activities.read"]},
            cookies=_auth_cookie(boss),
        ).json()
        victim = _user(db, "member", email="coord@examplee6e3b1.com")
        db.add(UserRoleAssignment(user_id=victim.id, role_id=created["id"]))
        db.flush()

        r = client.delete(f"/api/v1/roles/{created['id']}", cookies=_auth_cookie(boss))

        assert r.status_code == 409
        assert r.json()["detail"]["assigned_user_count"] == 1


class TestEscalationGuard:
    def test_an_admin_cannot_grant_super_admin(self, client, db):
        """super_admin stores no permission rows, so a naive subset check would
        pass this trivially. It must be refused by an explicit rule."""
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "member", email="escalate-target@examplee6e3b1.com")
        super_role = db.query(Role).filter_by(slug="super_admin").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [super_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "super_admin_only"

    def test_an_admin_cannot_grant_permissions_it_does_not_hold(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        privileged = client.post(
            "/api/v1/roles",
            json={"name": "Schema Editor",
                  "permission_keys": ["settings.custom_fields.write"]},
            cookies=_auth_cookie(boss),
        ).json()
        admin = _user(db, "admin", email="narrow-admin@examplee6e3b1.com")
        target = _user(db, "member", email="narrow-target@examplee6e3b1.com")

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [privileged["id"]]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "escalation_blocked"
        assert "settings.custom_fields.write" in r.json()["detail"]["keys"]

    def test_a_super_admin_can_grant_anything(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        target = _user(db, "member", email="grantee@examplee6e3b1.com")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [admin_role.id]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 200
        assert {x["slug"] for x in r.json()["roles"]} == {"admin"}

    def test_assignable_flag_agrees_with_what_put_accepts(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")

        listing = client.get("/api/v1/roles", cookies=_auth_cookie(admin)).json()
        by_slug = {r["slug"]: r for r in listing}

        assert by_slug["super_admin"]["assignable"] is False
        assert by_slug["admin"]["assignable"] is False
        assert by_slug["member"]["assignable"] is True

    def test_the_refusal_is_served_with_the_role_not_guessed_by_the_ui(self, client, db):
        """#88 decision 6.3: the read path carries the reason, per role, so the
        dialog's disabled checkboxes explain themselves without a slug
        heuristic."""
        _ensure_org(db)
        admin = _user(db, "admin")

        listing = client.get("/api/v1/roles", cookies=_auth_cookie(admin)).json()
        by_slug = {r["slug"]: r for r in listing}

        assert by_slug["super_admin"]["refusal"]["code"] == "super_admin_only"
        admin_refusal = by_slug["admin"]["refusal"]
        assert admin_refusal["code"] == "not_delegable"
        assert "users.write" in admin_refusal["keys"]
        assert by_slug["member"]["refusal"] is None

    def test_a_super_admin_sees_no_refusal_anywhere(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")

        listing = client.get("/api/v1/roles", cookies=_auth_cookie(boss)).json()

        assert all(r["refusal"] is None for r in listing)
        assert all(r["assignable"] for r in listing)


class TestTheDelegableBound:
    """#88: an administrator may hold a key and still not pass it on. The six
    non-delegable keys make the seeded admin role unassignable by an admin,
    which is decision 7.2: only the super admin creates administrators."""

    def test_an_admin_cannot_grant_the_admin_role(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "member", email="bound-target@examplee6e3b1.com")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [admin_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        detail = r.json()["detail"]
        assert detail["code"] == "not_delegable"
        assert "users.write" in detail["keys"]
        assert "settings.write" in detail["keys"]

    def test_an_admin_cannot_grant_a_custom_role_carrying_users_write(self, client, db):
        """The key with teeth: since #518 `users.write` locks accounts, so a
        role an admin could hand out carrying it can shut members out."""
        _ensure_org(db)
        boss = _user(db, "super_admin")
        gatekeeper = client.post(
            "/api/v1/roles",
            json={"name": "Gatekeeper", "permission_keys": ["users.read", "users.write"]},
            cookies=_auth_cookie(boss),
        ).json()
        admin = _user(db, "admin", email="bound-admin@examplee6e3b1.com")
        target = _user(db, "member", email="bound-target-2@examplee6e3b1.com")

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [gatekeeper["id"]]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        detail = r.json()["detail"]
        assert detail["code"] == "not_delegable"
        assert sorted(detail["keys"]) == ["users.read", "users.write"]

    def test_an_admin_still_grants_a_delegable_custom_role(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        treasurer = client.post(
            "/api/v1/roles",
            json={"name": "Treasurer Bound", "permission_keys": ["billing.read", "billing.write"]},
            cookies=_auth_cookie(boss),
        ).json()
        admin = _user(db, "admin", email="bound-admin-2@examplee6e3b1.com")
        target = _user(db, "member", email="bound-target-3@examplee6e3b1.com")

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [treasurer["id"]]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 200
        assert {x["slug"] for x in r.json()["roles"]} == {"treasurer-bound"}

    def test_a_refused_grant_records_no_audit_row(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "member", email="bound-unaudited@examplee6e3b1.com")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [admin_role.id]},
            cookies=_auth_cookie(admin),
        )

        rows = (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "user_roles", AuditLog.record_id == target.id)
            .all()
        )
        assert rows == []


class TestTheTargetGuard:
    """#88 decision 7.6: a replacement can remove as well as grant, so the edit
    itself is refused when the target holds anything the caller could not
    re-grant. Before this, a payload of [member] demoted another administrator
    through the API while the UI merely hid the button."""

    def test_an_admin_cannot_demote_another_admin(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "admin", email="peer-admin@examplee6e3b1.com")
        member_role = db.query(Role).filter_by(slug="member").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "target_roles_protected"
        db.refresh(target)
        assert {x.slug for x in target.roles} == {"admin"}

    def test_an_admin_cannot_demote_a_super_admin_even_with_a_spare(self, client, db):
        """The hole the guard closes: with two super admins, the last-super-admin
        count was the only thing standing and it was satisfied."""
        _ensure_org(db)
        _user(db, "super_admin", email="spare-super@examplee6e3b1.com")
        target = _user(db, "super_admin", email="victim-super-roles@examplee6e3b1.com")
        admin = _user(db, "admin")
        member_role = db.query(Role).filter_by(slug="member").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "target_roles_protected"
        db.refresh(target)
        assert {x.slug for x in target.roles} == {"super_admin"}

    def test_an_admin_cannot_edit_their_own_roles(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        member_role = db.query(Role).filter_by(slug="member").one()

        r = client.put(
            f"/api/v1/users/{admin.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "target_roles_protected"

    def test_a_super_admin_still_edits_an_admin(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        target = _user(db, "admin", email="demotable-admin@examplee6e3b1.com")
        member_role = db.query(Role).filter_by(slug="member").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 200
        assert {x["slug"] for x in r.json()["roles"]} == {"member"}

    def test_an_admin_still_edits_an_account_holding_only_grantable_roles(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "member", email="editable-member@examplee6e3b1.com")
        member_role = db.query(Role).filter_by(slug="member").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 200

    def test_a_refused_demotion_records_no_audit_row(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "admin", email="unaudited-peer@examplee6e3b1.com")
        member_role = db.query(Role).filter_by(slug="member").one()

        client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(admin),
        )

        assert (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "user_roles", AuditLog.record_id == target.id)
            .count()
            == 0
        )


class TestMemberRoleAndEmptySet:
    def test_an_empty_role_set_is_rejected(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        target = _user(db, "member", email="empty-set@examplee6e3b1.com")

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": []},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 400
        assert r.json()["detail"]["code"] == "roles_required"

    def test_member_is_removed_when_the_payload_omits_it(self, client, db):
        """#168: `member` used to be re-added here, so an admin could never
        take it off through the UI or the API."""
        _ensure_org(db)
        boss = _user(db, "super_admin")
        target = _user(db, "member", email="pin-omitted@examplee6e3b1.com")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        r = client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [admin_role.id]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 200
        assert {x["slug"] for x in r.json()["roles"]} == {"admin"}

    def test_the_removal_survives_a_re_read(self, client, db):
        """The write and the read-back are separate paths; the old pin made
        the second one put the role straight back."""
        _ensure_org(db)
        boss = _user(db, "super_admin")
        target = _user(db, "member", email="pin-stays-off@examplee6e3b1.com")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [admin_role.id]},
            cookies=_auth_cookie(boss),
        )

        body = client.get("/api/v1/auth/me", cookies=_auth_cookie(target)).json()

        assert {r["slug"] for r in body["roles"]} == {"admin"}

    def test_the_last_super_admin_cannot_be_demoted(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin")
        member_role = db.query(Role).filter_by(slug="member").one()

        r = client.put(
            f"/api/v1/users/{boss.id}/roles",
            json={"role_ids": [member_role.id]},
            cookies=_auth_cookie(boss),
        )

        assert r.status_code == 409
        assert r.json()["detail"]["code"] == "last_super_admin"


class TestAuthMePayload:
    def test_me_carries_roles_and_permissions_and_no_role_string(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin", email="me-payload@examplee6e3b1.com")

        body = client.get("/api/v1/auth/me", cookies=_auth_cookie(admin)).json()

        assert "role" not in body
        assert {r["slug"] for r in body["roles"]} == {"admin"}
        assert "members.write" in body["permissions"]
        assert "roles.write" not in body["permissions"]

    def test_a_super_admin_sees_the_whole_catalog(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin", email="me-super@examplee6e3b1.com")

        body = client.get("/api/v1/auth/me", cookies=_auth_cookie(boss)).json()

        assert len(body["permissions"]) == 44
        assert "roles.write" in body["permissions"]


class TestAuditTrail:
    def test_creating_a_role_records_the_granted_keys(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin", email="audit-create@examplee6e3b1.com")

        created = client.post(
            "/api/v1/roles",
            json={"name": "Auditable", "permission_keys": ["billing.read"]},
            cookies=_auth_cookie(boss),
        ).json()

        row = (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "roles", AuditLog.record_id == created["id"])
            .one()
        )
        assert row.action == "create"
        assert row.user_id == boss.id
        assert row.changed_fields == ["+billing.read"]

    def test_editing_a_role_records_added_and_removed_keys(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin", email="audit-update@examplee6e3b1.com")
        created = client.post(
            "/api/v1/roles",
            json={"name": "Shifting", "permission_keys": ["billing.read"]},
            cookies=_auth_cookie(boss),
        ).json()

        client.put(
            f"/api/v1/roles/{created['id']}",
            json={"permission_keys": ["billing.write"]},
            cookies=_auth_cookie(boss),
        )

        row = (
            db.query(AuditLog)
            .filter(
                AuditLog.table_name == "roles",
                AuditLog.record_id == created["id"],
                AuditLog.action == "update",
            )
            .one()
        )
        assert sorted(row.changed_fields) == ["+billing.write", "-billing.read"]

    def test_assigning_roles_records_the_slug_delta(self, client, db):
        _ensure_org(db)
        boss = _user(db, "super_admin", email="audit-assign@examplee6e3b1.com")
        target = _user(db, "member", email="audit-target@examplee6e3b1.com")
        admin_role = db.query(Role).filter_by(slug="admin").one()

        client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [admin_role.id]},
            cookies=_auth_cookie(boss),
        )

        row = (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "user_roles", AuditLog.record_id == target.id)
            .one()
        )
        assert row.changed_fields == ["+admin", "-member"]
        assert row.user_id == boss.id

    def test_a_refused_assignment_records_nothing(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin", email="audit-refused@examplee6e3b1.com")
        target = _user(db, "member", email="audit-refused-target@examplee6e3b1.com")
        super_role = db.query(Role).filter_by(slug="super_admin").one()

        client.put(
            f"/api/v1/users/{target.id}/roles",
            json={"role_ids": [super_role.id]},
            cookies=_auth_cookie(admin),
        )

        rows = (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "user_roles", AuditLog.record_id == target.id)
            .all()
        )
        assert rows == []


class TestTheAccountLock:
    """``PUT /users/{id}/lock``, which had no test at all before #518.

    That is worth recording rather than quietly fixing. The endpoint it replaces
    was three lines long, had no guard of any kind, and was covered by nothing in
    this suite or the Cypress one. An ordinary admin holding ``users.write``
    could deactivate the only super admin, who then could not sign back in, and
    the way back was the seed CLI on the host. A route with no test and no guard
    reads exactly like a route that works.
    """

    def _target(self, db, role="member"):
        return _user(db, role, email=f"lock-{role}-target@examplee6e3b1.com")

    def test_locking_records_the_flag_the_time_and_the_reason(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "Unpaid dues, agreed with the board"},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 200
        body = r.json()
        assert body["is_locked"] is True
        assert body["locked_reason"] == "Unpaid dues, agreed with the board"
        assert body["locked_at"] is not None
        db.refresh(target)
        assert target.is_locked is True

    def test_unlocking_clears_the_time_and_the_reason(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)
        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "temporary"},
            cookies=_auth_cookie(admin),
        )

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": False},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 200
        body = r.json()
        assert body["is_locked"] is False
        assert body["locked_at"] is None
        assert body["locked_reason"] is None

    def test_a_reason_is_required_to_lock(self, client, db):
        """A lock whose cause is not recorded is the state #518 is about."""
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 422
        db.refresh(target)
        assert target.is_locked is False

    def test_an_explicit_null_reason_does_not_lock(self, client, db):
        """Belongs here rather than in ``test_blank_text_fields.py``: that guard
        models a partial update, where omitting a field means "keep what is
        stored". This schema is a command, and ``is_locked`` is required, so an
        empty body is not a case it has."""
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": None},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 422
        db.refresh(target)
        assert target.is_locked is False

    def test_an_explicit_null_reason_is_fine_on_an_unlock(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)
        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "first"},
            cookies=_auth_cookie(admin),
        )

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": False, "locked_reason": None},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 200
        assert r.json()["is_locked"] is False

    def test_a_blank_reason_is_not_a_reason(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "   "},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 422

    def test_a_reason_on_an_unlock_is_refused_rather_than_ignored(self, client, db):
        """Accepting it and dropping it is the defect #387 is about."""
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": False, "locked_reason": "why"},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 422

    def test_a_misspelled_field_is_refused_rather_than_ignored(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reasons": "typo"},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 422

    def test_users_write_is_required(self, client, db):
        _ensure_org(db)
        member = _user(db, "member", email="nobody-lock@examplee6e3b1.com")
        target = self._target(db, role="treasurer")

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "no"},
            cookies=_auth_cookie(member),
        )

        assert r.status_code == 403
        db.refresh(target)
        assert target.is_locked is False

    def test_an_ordinary_admin_cannot_lock_a_super_admin(self, client, db):
        """The defect #518 was filed over, refused at the target rather than counted.

        ``users.write`` belongs to an ordinary club admin, so before this the
        club's only super admin was one request away from being locked out of
        its own instance.
        """
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "super_admin", email="victim-super@examplee6e3b1.com")

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "coup"},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "super_admin_lock_requires_host"
        db.refresh(target)
        assert target.is_locked is False

    def test_a_super_admin_cannot_lock_another_super_admin_either(self, client, db):
        """Not a permission check: there is no caller this endpoint accepts for
        that target. The lock on a super admin is set from the host, with
        ``python -m app.cli.lock_account``, so the authority over the account
        that owns the instance is shell access to the machine running it."""
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = _user(db, "super_admin", email="other-super@examplee6e3b1.com")

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "disagreement"},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "super_admin_lock_requires_host"

    def test_unlocking_a_super_admin_is_barred_too(self, client, db):
        """Otherwise an ordinary admin could undo the host operator's lock."""
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "super_admin", email="locked-super@examplee6e3b1.com")
        target.is_locked = True
        target.locked_reason = "set from the host"
        db.flush()

        r = client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": False},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "super_admin_lock_requires_host"
        db.refresh(target)
        assert target.is_locked is True

    def test_nobody_locks_themselves(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")

        r = client.put(
            f"/api/v1/users/{admin.id}/lock",
            json={"is_locked": True, "locked_reason": "oops"},
            cookies=_auth_cookie(admin),
        )

        assert r.status_code == 403
        assert r.json()["detail"]["code"] == "self_lock_refused"
        db.refresh(admin)
        assert admin.is_locked is False

    def test_the_list_marks_which_accounts_need_the_host(self, client, db):
        """So the Accounts tab can render the control as unavailable rather than
        offering a click that always answers 403."""
        _ensure_org(db)
        admin = _user(db, "super_admin")
        self._target(db)

        r = client.get("/api/v1/users", cookies=_auth_cookie(admin))

        assert r.status_code == 200
        rows = {u["email"]: u for u in r.json()}
        assert rows[admin.email]["lock_requires_host"] is True
        assert rows["lock-member-target@examplee6e3b1.com"]["lock_requires_host"] is False

    def test_a_locked_account_cannot_sign_in(self, client, db):
        """End to end: the switch the endpoint sets is the one sign-in reads.

        The answer is the generic 401, identical to an unknown address. The
        administrator's reason is not disclosed to the person locked out.
        """
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)
        target.email_verified = True
        db.flush()

        assert client.post(
            "/api/v1/auth/login",
            json={"email": target.email, "password": "password123"},
        ).status_code == 200

        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "Pending review"},
            cookies=_auth_cookie(admin),
        )

        r = client.post(
            "/api/v1/auth/login",
            json={"email": target.email, "password": "password123"},
        )
        assert r.status_code == 401
        assert "lock" not in r.text.lower()
        assert "Pending review" not in r.text

    def test_locking_records_an_audit_row(self, client, db):
        """Role changes were audited and deactivation was not. Locking someone
        out of their account is at least as auditable as a role change."""
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)

        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "audited"},
            cookies=_auth_cookie(admin),
        )

        entries = (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "users", AuditLog.record_id == target.id)
            .all()
        )
        assert [e.changed_fields for e in entries] == [["+locked"]]
        assert entries[0].user_id == admin.id

    def test_unlocking_records_its_own_row(self, client, db):
        _ensure_org(db)
        admin = _user(db, "super_admin")
        target = self._target(db)
        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "first"},
            cookies=_auth_cookie(admin),
        )

        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": False},
            cookies=_auth_cookie(admin),
        )

        fields = [
            e.changed_fields
            for e in db.query(AuditLog)
            .filter(AuditLog.table_name == "users", AuditLog.record_id == target.id)
            .order_by(AuditLog.id)
            .all()
        ]
        assert fields == [["+locked"], ["-locked"]]

    def test_a_refused_lock_records_nothing(self, client, db):
        _ensure_org(db)
        admin = _user(db, "admin")
        target = _user(db, "super_admin", email="unaudited-super@examplee6e3b1.com")

        client.put(
            f"/api/v1/users/{target.id}/lock",
            json={"is_locked": True, "locked_reason": "coup"},
            cookies=_auth_cookie(admin),
        )

        assert (
            db.query(AuditLog)
            .filter(AuditLog.table_name == "users", AuditLog.record_id == target.id)
            .count()
            == 0
        )
