import { apiClient } from "@/lib/client-api";

/** The lifecycle, derived server-side. `expired` is a comparison against now,
 *  so no column holds it and the client must not recompute it either. */
export type InvitationStatus = "pending" | "accepted" | "revoked" | "expired";

export interface Invitation {
  id: number;
  email: string;
  role_id: number;
  role_name: string;
  status: InvitationStatus;
  expires_at: string;
  created_at: string | null;
  accepted_at: string | null;
  revoked_at: string | null;
}

/** The response to issuing or resending. `accept_url` is always present, even
 *  when the mail went out, because an install with no transport has the link as
 *  its only delivery path — and that is the install most likely to need a
 *  second administrator. `emailed` says which happened, so the UI can avoid
 *  reporting a send that did not occur. */
export interface InvitationIssued {
  invitation: Invitation;
  accept_url: string;
  emailed: boolean;
}

/** What the accept page may know before anyone signs in. */
export interface InvitationPreview {
  email: string;
  role_name: string;
}

/** A role this caller may confer, served by the invitations router rather than
 *  by `/roles`.
 *
 *  `/roles` sits behind `features.custom_roles` and 404s while that is off.
 *  Sourcing the picker from it would mean an install with the flag off could
 *  list and revoke invitations but never issue one, which is precisely the
 *  single point of failure decision 11 exists to prevent — reintroduced
 *  through the back door of a data dependency rather than a hidden tab. */
export interface AssignableRole {
  id: number;
  name: string;
}

export async function listAssignableRoles(): Promise<AssignableRole[]> {
  return apiClient<AssignableRole[]>("/users/invitations/assignable-roles");
}

export async function listInvitations(): Promise<Invitation[]> {
  return apiClient<Invitation[]>("/users/invitations");
}

export async function createInvitation(data: {
  email: string;
  role_id: number;
}): Promise<InvitationIssued> {
  return apiClient<InvitationIssued>("/users/invitations", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function resendInvitation(id: number): Promise<InvitationIssued> {
  return apiClient<InvitationIssued>(`/users/invitations/${id}/resend`, {
    method: "POST",
  });
}

export async function revokeInvitation(id: number): Promise<Invitation> {
  return apiClient<Invitation>(`/users/invitations/${id}`, {
    method: "DELETE",
  });
}

/** Unauthenticated, and deliberately uninformative: one 404 covers unknown,
 *  expired, revoked and accepted, so a stale link reveals nothing. */
export async function previewInvitation(
  token: string,
): Promise<InvitationPreview> {
  return apiClient<InvitationPreview>(
    `/auth/invitations/${encodeURIComponent(token)}`,
  );
}

export async function acceptInvitation(
  token: string,
  data: { first_name: string; last_name: string; password: string },
): Promise<{ email: string }> {
  return apiClient<{ email: string }>(
    `/auth/invitations/${encodeURIComponent(token)}/accept`,
    { method: "POST", body: JSON.stringify(data) },
  );
}
