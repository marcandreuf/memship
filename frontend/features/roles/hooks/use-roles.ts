"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createRole,
  deleteRole,
  listPermissions,
  listRoles,
  listUsers,
  setUserLocked,
  updateRole,
  updateUserRoles,
  type RoleInput,
} from "../services/roles-api";

export function usePermissionCatalog() {
  return useQuery({
    queryKey: ["permissions"],
    queryFn: listPermissions,
    // The catalog is a code constant; it cannot change while the tab is open.
    staleTime: Infinity,
  });
}

export function useRoles() {
  return useQuery({ queryKey: ["roles"], queryFn: listRoles });
}

export function useCreateRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: createRole,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["roles"] }),
  });
}

export function useUpdateRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ id, data }: { id: number; data: Partial<RoleInput> }) =>
      updateRole(id, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["roles"] });
      // Retuning a role changes what its holders can do, and the sidebar
      // renders from /auth/me — refetch it rather than wait for a focus event.
      queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
    },
  });
}

export function useDeleteRole() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: deleteRole,
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["roles"] }),
  });
}

export function useUserAccounts(q?: string, roleId?: number) {
  return useQuery({
    queryKey: ["user-accounts", q ?? "", roleId ?? null],
    queryFn: () => listUsers(q, roleId),
  });
}

export function useUpdateUserRoles() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, roleIds }: { userId: number; roleIds: number[] }) =>
      updateUserRoles(userId, roleIds),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["user-accounts"] });
      // assigned_user_count moves with every assignment.
      queryClient.invalidateQueries({ queryKey: ["roles"] });
      queryClient.invalidateQueries({ queryKey: ["auth", "me"] });
    },
  });
}

export function useSetUserLocked() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({
      userId,
      isLocked,
      lockedReason,
    }: {
      userId: number;
      isLocked: boolean;
      lockedReason?: string;
    }) => setUserLocked(userId, isLocked, lockedReason),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: ["user-accounts"] }),
  });
}