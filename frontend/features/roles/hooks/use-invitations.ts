"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createInvitation,
  listAssignableRoles,
  listInvitations,
  previewInvitation,
  resendInvitation,
  revokeInvitation,
} from "../services/invitations-api";

/** Unlike the rest of this feature, invitations are **not** behind
 *  `features.custom_roles`, so these take no `enabled` flag. Switching that
 *  toggle off must not remove the only in-app way to add a second super admin
 *  (#63, decision 11). */
export function useInvitations() {
  return useQuery({ queryKey: ["invitations"], queryFn: listInvitations });
}

/** The roles this caller may confer. Served outside the `custom_roles` gate,
 *  so the picker still works on an install with that flag off. */
export function useAssignableRoles() {
  return useQuery({
    queryKey: ["invitations", "assignable-roles"],
    queryFn: listAssignableRoles,
  });
}

export function useCreateInvitation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createInvitation,
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["invitations"] }),
  });
}

export function useResendInvitation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: resendInvitation,
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["invitations"] }),
  });
}

export function useRevokeInvitation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: revokeInvitation,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["invitations"] });
      // An accepted invitation becomes an account, so the Users tab is stale
      // too. Harmless when the revoke was of a pending one.
      queryClient.invalidateQueries({ queryKey: ["users"] });
    },
  });
}

/** The accept page's own lookup. Not retried: the 404 that says "this link is
 *  dead" is a final answer, and retrying it just delays the message. */
export function useInvitationPreview(token: string | null) {
  return useQuery({
    queryKey: ["invitation-preview", token],
    queryFn: () => previewInvitation(token as string),
    enabled: Boolean(token),
    retry: false,
  });
}
