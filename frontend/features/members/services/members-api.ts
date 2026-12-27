import { apiClient } from "@/lib/client-api";

export interface PersonData {
  id: number;
  first_name: string;
  last_name: string;
  email: string | null;
  date_of_birth: string | null;
  gender: string | null;
  national_id: string | null;
  photo_url: string | null;
}

export interface MemberData {
  id: number;
  party_id: number;
  person: PersonData;
  membership_type_id: number | null;
  membership_type_name: string | null;
  // Set only while the member sits on the free tier because a membership fee
  // went unpaid: which plan they lost, and when.
  membership_reverted_from_id: number | null;
  membership_reverted_from_name: string | null;
  membership_reverted_at: string | null;
  member_number: string | null;
  status: string;
  status_reason: string | null;
  joined_at: string;
  /** As of the club's date today, from the date of birth. */
  is_minor: boolean;
  guardian: GuardianSummary | null;
  internal_notes: string | null;
  // Null on rows written before the column had a default: no choice was made,
  // which is not the same as choosing to receive everything.
  communication_preferences: CommunicationPreferences | null;
  /** Whether the member's login has a confirmed address; null when they have no
   *  login. Sign-in is refused until it is true, so an "active" member with
   *  false is one who cannot get in. */
  email_verified: boolean | null;
  /** Stated by the API rather than inferred from `email_verified` being null,
   *  which is a side effect of how that field is built and not a contract. */
  has_account: boolean;
  is_active: boolean;
  created_at: string;
}

/** What any reader of a member gets about the guardian. */
export interface GuardianSummary {
  id: number;
  first_name: string;
  last_name: string;
  email: string | null;
}

/** The full record, readable with `members.read`. */
export interface GuardianData extends GuardianSummary {
  national_id: string | null;
  phone: string | null;
}

export interface GuardianContactData {
  first_name: string;
  last_name: string;
  national_id: string;
  email?: string;
  phone: string;
}

export type GuardianAssignment =
  | { party_id: number }
  | { person: GuardianContactData };

export async function getMemberGuardian(id: number): Promise<GuardianData | null> {
  return apiClient(`/members/${id}/guardian`);
}

export async function assignGuardian(
  id: number,
  data: GuardianAssignment
): Promise<MemberData> {
  return apiClient(`/members/${id}/guardian`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function updateGuardian(
  id: number,
  data: GuardianContactData
): Promise<MemberData> {
  return apiClient(`/members/${id}/guardian`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

export async function removeGuardian(id: number): Promise<MemberData> {
  return apiClient(`/members/${id}/guardian`, { method: "DELETE" });
}

/** Which channels the member agrees to hear from the club on. Only `email` is
 *  acted on today; the other two are stored against the day they exist. */
export interface CommunicationPreferences {
  email: boolean;
  sms: boolean;
  push: boolean;
}

export interface PageMeta {
  page: number;
  per_page: number;
  total: number;
  total_pages: number;
}

export interface PaginatedMembers {
  items: MemberData[];
  meta: PageMeta;
}

export interface MembershipTypeData {
  id: number;
  name: string;
  slug: string;
  description: string | null;
  base_price: number;
  billing_frequency: string;
  group_id: number | null;
  group_name: string | null;
  min_age: number | null;
  max_age: number | null;
  is_active: boolean;
  is_default: boolean;
  issues_card: boolean;
  created_at: string;
}

export interface ListMembersParams {
  page?: number;
  per_page?: number;
  search?: string;
  status?: string;
  group_id?: number;
}

export async function listMembers(
  params: ListMembersParams = {}
): Promise<PaginatedMembers> {
  const searchParams = new URLSearchParams();
  if (params.page) searchParams.set("page", String(params.page));
  if (params.per_page) searchParams.set("per_page", String(params.per_page));
  if (params.search) searchParams.set("search", params.search);
  if (params.status) searchParams.set("status", params.status);
  if (params.group_id) searchParams.set("group_id", String(params.group_id));

  const qs = searchParams.toString();
  return apiClient(`/members${qs ? `?${qs}` : ""}`);
}

export async function getMember(id: number): Promise<MemberData> {
  return apiClient(`/members/${id}`);
}

export async function createMember(data: {
  first_name: string;
  last_name: string;
  email?: string;
  date_of_birth?: string;
  gender?: string;
  national_id?: string;
  membership_type_id?: number;
  internal_notes?: string;
}): Promise<MemberData> {
  return apiClient("/members", {
    method: "POST",
    body: JSON.stringify(data),
  });
}

export async function updateMember(
  id: number,
  data: Record<string, unknown>
): Promise<MemberData> {
  return apiClient(`/members/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function changeMemberStatus(
  id: number,
  status: string,
  reason?: string
): Promise<MemberData> {
  return apiClient(`/members/${id}/status`, {
    method: "PUT",
    body: JSON.stringify({ status, reason }),
  });
}

/** Confirm a member's email address without the link they never received.
 *  Needs `users.write` — it is an account credential, not a member detail. */
export async function confirmMemberEmail(id: number): Promise<MemberData> {
  return apiClient(`/members/${id}/confirm-email`, { method: "POST" });
}

/** `sent` is whether the mail actually went out, reported honestly (#40). */
export async function resendMemberVerification(
  id: number
): Promise<{ sent: boolean }> {
  return apiClient(`/members/${id}/resend-verification`, { method: "POST" });
}

/** What the member page gets back after offering an account (#700).
 *  `emailed` is false on an install with no mail transport, where the
 *  administrator passes `accept_url` on themselves. */
export interface MemberInvitationIssued {
  accept_url: string;
  emailed: boolean;
}

export async function inviteMember(
  id: number
): Promise<MemberInvitationIssued> {
  return apiClient(`/members/${id}/invitation`, { method: "POST" });
}

/** What happened to the approval mail. `reason` is set only on `failed`. */
export interface ApprovalNotification {
  status: "sent" | "suppressed" | "opted_out" | "failed" | "no_email";
  reason:
    | "no_provider"
    | "invalid_credentials"
    | "rejected_recipient"
    | "rate_limited"
    | "transport_unavailable"
    | "unknown"
    | null;
  // A transient failure whose later attempts are queued (#449).
  retrying: boolean;
}

export interface MemberApprovalResponse {
  member: MemberData;
  notification: ApprovalNotification;
}

/**
 * Approving a pending self-registration goes through its own endpoint rather
 * than the generic status change: the backend also allocates the member number
 * here and tries to email the applicant, reporting whether that worked.
 *
 * `membershipTypeId` is the tier the admin picked; leaving it out keeps the
 * free tier the sign-up landed on.
 */
export async function approveMember(
  id: number,
  membershipTypeId?: number
): Promise<MemberApprovalResponse> {
  return apiClient(`/members/${id}/approve`, {
    method: "POST",
    body: JSON.stringify({ membership_type_id: membershipTypeId ?? null }),
  });
}

export async function rejectMember(
  id: number,
  reason?: string
): Promise<MemberData> {
  return apiClient(`/members/${id}/reject`, {
    method: "POST",
    body: JSON.stringify({ reason }),
  });
}

export async function listMembershipTypes(): Promise<MembershipTypeData[]> {
  return apiClient("/membership-types");
}

export async function updateMembershipType(
  id: number,
  data: Record<string, unknown>
): Promise<MembershipTypeData> {
  return apiClient(`/membership-types/${id}`, {
    method: "PUT",
    body: JSON.stringify(data),
  });
}

export async function deleteMembershipType(id: number): Promise<void> {
  await apiClient(`/membership-types/${id}`, { method: "DELETE" });
}

// Member registrations (admin view)
export interface MemberRegistrationData {
  id: number;
  activity_id: number;
  party_id: number;
  modality_id: number | null;
  price_id: number | null;
  discount_code_id: number | null;
  status: string;
  original_amount: number | null;
  discounted_amount: number | null;
  vat_rate?: number;
  /** Tax-inclusive — matches the invoice. Absent for a free registration. */
  total_amount?: number | null;
  registration_data: Record<string, unknown>;
  member_notes: string | null;
  admin_notes: string | null;
  cancelled_at: string | null;
  cancelled_reason: string | null;
  cancelled_by_name: string | null;
  created_at: string;
  activity?: {
    id: number;
    name: string;
    slug: string;
    starts_at: string;
    ends_at: string;
    location: string | null;
  };
}

export interface PaginatedMemberRegistrations {
  items: MemberRegistrationData[];
  meta: PageMeta;
}

export async function listMemberRegistrations(
  memberId: number,
  params: { page?: number; per_page?: number; status?: string } = {}
): Promise<PaginatedMemberRegistrations> {
  const sp = new URLSearchParams();
  if (params.page) sp.set("page", String(params.page));
  if (params.per_page) sp.set("per_page", String(params.per_page));
  if (params.status) sp.set("status", params.status);
  const qs = sp.toString();
  return apiClient(`/members/${memberId}/registrations${qs ? `?${qs}` : ""}`);
}

export async function createMembershipType(data: {
  name: string;
  slug: string;
  description?: string;
  base_price?: number;
  billing_frequency?: string;
  group_id?: number | null;
}): Promise<MembershipTypeData> {
  return apiClient("/membership-types", {
    method: "POST",
    body: JSON.stringify(data),
  });
}
