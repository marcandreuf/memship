"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { TabContentSkeleton } from "@/components/ui/skeletons";
import { toast } from "sonner";
import { useAuth } from "@/features/auth/hooks/use-auth";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { errorDetail } from "../lib/permission-groups";
import {
  useRoles,
  useSetUserLocked,
  useUpdateUserRoles,
  useUserAccounts,
} from "../hooks/use-roles";
import type { Role, UserAccount } from "../services/roles-api";

export function UsersSettings() {
  const t = useTranslations();
  const { has } = usePermissions();
  const { user } = useAuth();
  const canWrite = has("users.write");
  const [locking, setLocking] = useState<UserAccount | null>(null);

  const [search, setSearch] = useState("");
  const { data: users = [], isLoading } = useUserAccounts(search || undefined);
  const { data: roles = [] } = useRoles();

  const [assigning, setAssigning] = useState<UserAccount | null>(null);

  return (
    <div className="space-y-3 max-w-5xl">
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-3 py-3 px-4">
          <div>
            <CardTitle className="text-base">{t("roles.users")}</CardTitle>
            <p className="text-xs text-muted-foreground">
              {t("roles.usersDescription")}
            </p>
          </div>
          <Input
            className="h-8 max-w-xs"
            placeholder={t("roles.search")}
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            data-testid="user-search"
          />
        </CardHeader>
        <CardContent className="px-4 pb-3 pt-0 table-compact">
          {isLoading ? (
            <TabContentSkeleton />
          ) : !users.length ? (
            <p className="text-sm text-muted-foreground">{t("common.noResults")}</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("profile.email")}</TableHead>
                    <TableHead>{t("profile.firstName")}</TableHead>
                    <TableHead>{t("roles.tab")}</TableHead>
                    <TableHead>{t("roles.accountStatus")}</TableHead>
                    <TableHead>{t("common.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {users.map((account) => (
                    <UserRow
                      key={account.id}
                      account={account}
                      // A full replacement re-sends every role the account
                      // holds, so an account holding something the caller
                      // cannot grant is not editable by them at all — better a
                      // hidden button than an escalation_blocked on save.
                      canWrite={
                        canWrite &&
                        roles.length > 0 &&
                        account.roles.every(
                          (held) => roles.find((r) => r.id === held.id)?.assignable
                        )
                      }
                      // Nobody locks themselves, and the API refuses it. A
                      // control that always answers 403 is the complaint this
                      // whole change is about, so it is not rendered.
                      canLock={canWrite && account.id !== user?.id}
                      onAssign={() => setAssigning(account)}
                      onLock={() => setLocking(account)}
                    />
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      <Dialog
        open={assigning !== null}
        onOpenChange={(o) => {
          if (!o) setAssigning(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("roles.tab")}</DialogTitle>
          </DialogHeader>
          {assigning && (
            <AssignRolesForm
              key={assigning.id}
              account={assigning}
              roles={roles}
              onSuccess={() => setAssigning(null)}
            />
          )}
        </DialogContent>
      </Dialog>

      <Dialog
        open={locking !== null}
        onOpenChange={(o) => {
          if (!o) setLocking(null);
        }}
      >
        <DialogContent>
          <DialogHeader>
            <DialogTitle>{t("roles.lockAccount")}</DialogTitle>
          </DialogHeader>
          {locking && (
            <LockAccountForm
              key={locking.id}
              account={locking}
              onSuccess={() => setLocking(null)}
            />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

/**
 * The reason is mandatory, which is the whole point of #518: the lock the
 * product shipped with had a reason column and no way to set either, so an
 * account could be switched off with nothing recording why. It is shown to
 * administrators here and never to the person locked out, who is told only
 * that the address and password do not match.
 */
function LockAccountForm({
  account,
  onSuccess,
}: {
  account: UserAccount;
  onSuccess: () => void;
}) {
  const t = useTranslations();
  const [reason, setReason] = useState("");
  const setLocked = useSetUserLocked();

  const submit = async () => {
    try {
      await setLocked.mutateAsync({
        userId: account.id,
        isLocked: true,
        lockedReason: reason.trim(),
      });
      toast.success(t("toast.success.saved"));
      onSuccess();
    } catch (error) {
      const detail = errorDetail(error);
      switch (detail?.code) {
        case "super_admin_lock_requires_host":
          toast.error(t("roles.lockRequiresHost"));
          return;
        case "self_lock_refused":
          toast.error(t("roles.selfLockRefused"));
          return;
        default:
        /* global handler shows the error toast */
      }
    }
  };

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        {t("roles.lockAccountHint", { email: account.email })}
      </p>
      <div className="space-y-2">
        <Label htmlFor="locked-reason">{t("roles.lockReason")}</Label>
        <Textarea
          id="locked-reason"
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder={t("roles.lockReasonPlaceholder")}
          data-testid="lock-reason"
        />
      </div>
      <div className="flex justify-end gap-2">
        <Button
          variant="destructive"
          disabled={!reason.trim() || setLocked.isPending}
          onClick={submit}
          data-testid="lock-confirm"
        >
          {t("roles.lock")}
        </Button>
      </div>
    </div>
  );
}

function UserRow({
  account,
  canWrite,
  canLock,
  onAssign,
  onLock,
}: {
  account: UserAccount;
  canWrite: boolean;
  canLock: boolean;
  onAssign: () => void;
  onLock: () => void;
}) {
  const t = useTranslations();
  const setLocked = useSetUserLocked();

  const unlock = async () => {
    try {
      await setLocked.mutateAsync({ userId: account.id, isLocked: false });
      toast.success(t("toast.success.saved"));
    } catch {
      /* global handler shows the error toast */
    }
  };

  return (
    <TableRow
      className={account.is_locked ? "opacity-60" : undefined}
      data-testid={`user-row-${account.email}`}
    >
      <TableCell className="font-medium">{account.email}</TableCell>
      <TableCell>
        {account.first_name} {account.last_name}
      </TableCell>
      <TableCell>
        <div className="flex flex-wrap gap-1">
          {account.roles.map((role) => (
            <Badge
              key={role.id}
              variant={role.slug === "member" ? "secondary" : "default"}
            >
              {role.name}
            </Badge>
          ))}
        </div>
      </TableCell>
      <TableCell>
        {account.is_locked ? (
          <div className="space-y-1">
            <Badge variant="destructive">{t("roles.accountLocked")}</Badge>
            {account.locked_reason && (
              <p className="text-xs text-muted-foreground">
                {account.locked_reason}
              </p>
            )}
          </div>
        ) : (
          <Badge variant="secondary">{t("roles.accountUnlocked")}</Badge>
        )}
      </TableCell>
      <TableCell>
        <div className="flex flex-wrap gap-2">
          {canWrite && (
            <Button variant="outline" size="sm" onClick={onAssign}>
              {t("common.edit")}
            </Button>
          )}
          {/*
            A super admin's lock is settable only from the host, with
            `python -m app.cli.lock_account`, and the API refuses that target
            whatever the caller holds. Saying so beats a button that always
            fails.
          */}
          {canLock && account.lock_requires_host ? (
            <span className="text-xs text-muted-foreground">
              {t("roles.lockFromHostOnly")}
            </span>
          ) : canLock && account.is_locked ? (
            <Button
              variant="outline"
              size="sm"
              disabled={setLocked.isPending}
              onClick={unlock}
              data-testid={`unlock-${account.email}`}
            >
              {t("roles.unlock")}
            </Button>
          ) : canLock ? (
            <Button
              variant="outline"
              size="sm"
              disabled={setLocked.isPending}
              onClick={onLock}
              data-testid={`lock-${account.email}`}
            >
              {t("roles.lock")}
            </Button>
          ) : null}
        </div>
      </TableCell>
    </TableRow>
  );
}

function AssignRolesForm({
  account,
  roles,
  onSuccess,
}: {
  account: UserAccount;
  roles: Role[];
  onSuccess: () => void;
}) {
  const t = useTranslations();
  const mutation = useUpdateUserRoles();

  const [selected, setSelected] = useState<Set<number>>(
    () => new Set(account.roles.map((r) => r.id))
  );

  function toggle(roleId: number, checked: boolean) {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(roleId);
      else next.delete(roleId);
      return next;
    });
  }

  async function onSubmit(event: React.FormEvent) {
    event.preventDefault();
    try {
      await mutation.mutateAsync({
        userId: account.id,
        roleIds: [...selected],
      });
      toast.success(t("toast.success.saved"));
      onSuccess();
    } catch (error) {
      const detail = errorDetail(error);
      switch (detail?.code) {
        case "escalation_blocked":
          toast.error(t("roles.notAssignable"));
          return;
        case "super_admin_only":
          toast.error(t("roles.superAdminOnly"));
          return;
        case "not_delegable":
          toast.error(t("roles.notDelegable"));
          return;
        case "target_roles_protected":
          toast.error(t("roles.targetProtected"));
          return;
        case "roles_required":
          toast.error(t("roles.rolesRequired"));
          return;
        case "last_super_admin":
          toast.error(t("roles.lastSuperAdmin"));
          return;
        default:
        /* global handler shows the error toast */
      }
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-4">
      <p className="text-sm text-muted-foreground">{account.email}</p>

      <div className="space-y-1.5">
        {roles.map((role) => {
          // The reason comes from the service, per role — the UI maps codes
          // to messages and never reconstructs the rule (#88).
          const reason = role.refusal
            ? role.refusal.code === "super_admin_only"
              ? t("roles.superAdminOnly")
              : role.refusal.code === "not_delegable"
                ? t("roles.notDelegable")
                : t("roles.notAssignable")
            : null;

          return (
            <label
              key={role.id}
              className={`flex items-start gap-2 rounded-md border p-2 ${
                reason ? "opacity-70" : "cursor-pointer"
              }`}
              title={reason ?? undefined}
              data-testid={`assign-role-${role.slug}`}
            >
              <Checkbox
                className="mt-0.5"
                checked={selected.has(role.id)}
                disabled={Boolean(reason)}
                onCheckedChange={(checked) => toggle(role.id, checked === true)}
              />
              <span className="leading-tight">
                <span className="block text-xs font-medium">{role.name}</span>
                <span className="block text-xs text-muted-foreground">
                  {reason ?? role.description ?? ""}
                </span>
              </span>
            </label>
          );
        })}
      </div>

      <Button type="submit" disabled={mutation.isPending} className="w-full">
        {mutation.isPending ? t("common.loading") : t("common.save")}
      </Button>
    </form>
  );
}
