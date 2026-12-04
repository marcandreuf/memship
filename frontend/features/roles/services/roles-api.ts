import { apiClient } from "@/lib/client-api";
import type { RoleSummary } from "@/features/auth/services/auth-api";

/** A catalog entry. The catalog lives in backend code, never in a table, so
 *  this is read-only — there is no create/delete for a permission. */
export interface Permission {
  key: string;
  domain: string;
  action: string;
  /** Reserved keys are rejected on any non-system role: superadmin only. */
  reserved: boolean;
  label_key: string;
  description_key: string;
}

export interface RoleRefusal {
  /** A wire code the service defines (super_admin_only, escalation_blocked,
   *  not_delegable) — the UI maps it to a message, never guesses one. */
  code: string;
  keys: string[];
}

export interface Role {
  id: number;
  slug: string;
  name: string;
  description: string | null;
  is_system: boolean;
  permission_keys: string[];
  assigned_user_count: number;
  /** Computed by the API against the caller — never recompute it here, the
   *  server runs the assignment rules (super_admin, subset, delegable). */
  assignable: boolean;
  /** Why the caller may not assign this role; null when they may. */
  refusal: RoleRefusal | null;
}

export interface RoleInput {
  name: string;
  description: string | null;
  permission_keys: string[];
}

export interface UserAccount {
  id: number;
  email: string;
  first_name: string;
  last_name: string;
  is_locked: boolean;
  locked_at: string | null;
  locked_reason: string | null;
  /**
   * A super admin's lock is settable only from the host, with
   * `python -m app.cli.lock_account`, so the API refuses that target whatever
   * the caller holds. The control is rendered unavailable rather than offering
   * a click that always answers 403.
   */
  lock_requires_host: boolean;
  roles: RoleSummary[];
}

export async function listPermissions(): Promise<Permission[]> {
  return apiClient<Permission[]>("/permissions");
}

export async function listRoles(): Promise<Role[]> {
  return apiClient<Role[]>("/roles");
}

export async function createRole(data: RoleInput): Promise<Role> {
  return apiClient<Role>("/roles", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateRole(
  id: number,
  data: Partial<RoleInput>
): Promise<Role> {
  return apiClient<Role>(`/roles/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function deleteRole(id: number): Promise<void> {
  return apiClient<void>(`/roles/${id}`, { method: "DELETE" });
}

export async function listUsers(q?: string, roleId?: number): Promise<UserAccount[]> {
  const params = new URLSearchParams();
  if (q) params.set("q", q);
  if (roleId !== undefined) params.set("role_id", String(roleId));
  const query = params.toString();
  return apiClient<UserAccount[]>(`/users${query ? `?${query}` : ""}`);
}

/** Full replacement — an empty list is refused with `roles_required`. */
export async function updateUserRoles(
  userId: number,
  roleIds: number[]
): Promise<UserAccount> {
  return apiClient<UserAccount>(`/users/${userId}/roles`, {
    method: "PUT",
    body: JSON.stringify({ role_ids: roleIds }),
  });
}

/** The reason is mandatory when locking and refused when unlocking. */
export async function setUserLocked(
  userId: number,
  isLocked: boolean,
  lockedReason?: string
): Promise<UserAccount> {
  return apiClient<UserAccount>(`/users/${userId}/lock`, {
    method: "PUT",
    body: JSON.stringify(
      isLocked ? { is_locked: true, locked_reason: lockedReason } : { is_locked: false }
    ),
  });
}
