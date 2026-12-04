"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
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
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { errorDetail } from "../lib/permission-groups";
import {
  useAssignableRoles,
  useCreateInvitation,
  useInvitations,
  useResendInvitation,
  useRevokeInvitation,
} from "../hooks/use-invitations";
import type { Invitation, InvitationIssued } from "../services/invitations-api";

/** Every refusal these endpoints answer with is a structured `{code}` chosen
 *  client-side in the viewer's locale. The assignment codes share the roles
 *  vocabulary (#88) and only surface when a role stopped being assignable
 *  between load and submit, since the picker filters refused roles out. The
 *  lifecycle codes are the invitations' own (#666). An unmapped code falls
 *  through to the generic failure line. */
function refusalMessage(
  error: unknown,
  t: ReturnType<typeof useTranslations>
): string | null {
  const detail = errorDetail(error);
  switch (detail?.code) {
    case "super_admin_only":
      return t("roles.superAdminOnly");
    case "not_delegable":
      return t("roles.notDelegable");
    case "escalation_blocked":
      return t("roles.notAssignable");
    case "address_has_account":
      return t("invitations.addressHasAccount", {
        email: String(detail.email ?? ""),
      });
    case "invitation_pending":
      return t("invitations.alreadyPending");
    case "invitation_not_pending":
      return t("invitations.notPending");
    case "invitation_already_accepted":
      return t("invitations.alreadyAccepted");
    default:
      return null;
  }
}

/** Settings → Invitations.
 *
 *  The role picker is fed by `useAssignableRoles`, which the invitations
 *  router serves, not by `/roles` (#63, decision 11): issuing an invitation
 *  answers to `users.write` alone, never to the role-authoring surface.
 */
export function InvitationsSettings() {
  const t = useTranslations();
  const { has } = usePermissions();
  const canWrite = has("users.write");

  const { data: invitations = [], isLoading } = useInvitations();
  // Already filtered to what this caller may confer; the server runs the
  // super_admin rule plus the subset check, and it is never recomputed here.
  const { data: assignable = [] } = useAssignableRoles();

  const [issued, setIssued] = useState<InvitationIssued | null>(null);

  return (
    <div className="space-y-3 max-w-5xl">
      {canWrite && (
        <InviteForm
          roles={assignable}
          onIssued={setIssued}
        />
      )}

      {issued && (
        <IssuedLink
          issued={issued}
          onDismiss={() => setIssued(null)}
        />
      )}

      <Card>
        <CardHeader className="py-3 px-4">
          <CardTitle className="text-base">{t("invitations.title")}</CardTitle>
          <p className="text-xs text-muted-foreground">
            {t("invitations.description")}
          </p>
        </CardHeader>
        <CardContent className="px-4 pb-3 pt-0 table-compact">
          {isLoading ? (
            <TabContentSkeleton />
          ) : !invitations.length ? (
            <p className="text-sm text-muted-foreground">
              {t("invitations.empty")}
            </p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("profile.email")}</TableHead>
                    <TableHead>{t("roles.tab")}</TableHead>
                    <TableHead>{t("invitations.status")}</TableHead>
                    <TableHead>{t("invitations.expires")}</TableHead>
                    <TableHead>{t("common.actions")}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {invitations.map((invitation) => (
                    <InvitationRow
                      key={invitation.id}
                      invitation={invitation}
                      canWrite={canWrite}
                      onIssued={setIssued}
                    />
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  );
}

function InviteForm({
  roles,
  onIssued,
}: {
  roles: { id: number; name: string }[];
  onIssued: (issued: InvitationIssued) => void;
}) {
  const t = useTranslations();
  const [email, setEmail] = useState("");
  const [roleId, setRoleId] = useState<string>("");
  const create = useCreateInvitation();

  const submit = () => {
    if (!email || !roleId) return;
    create.mutate(
      { email, role_id: Number(roleId) },
      {
        onSuccess: (result) => {
          setEmail("");
          setRoleId("");
          onIssued(result);
          toast.success(
            result.emailed
              ? t("invitations.sent", { email: result.invitation.email })
              : t("invitations.createdNotSent"),
          );
        },
        onError: (error) =>
          toast.error(refusalMessage(error, t) ?? t("invitations.failed")),
      },
    );
  };

  return (
    <Card>
      <CardHeader className="py-3 px-4">
        <CardTitle className="text-base">{t("invitations.invite")}</CardTitle>
        <p className="text-xs text-muted-foreground">
          {t("invitations.inviteDescription")}
        </p>
      </CardHeader>
      <CardContent className="px-4 pb-4 pt-0">
        <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
          <Input
            className="h-9 sm:max-w-xs"
            type="email"
            placeholder={t("profile.email")}
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            data-testid="invitation-email"
          />
          <Select value={roleId} onValueChange={setRoleId}>
            <SelectTrigger className="h-9 sm:w-56" data-testid="invitation-role">
              <SelectValue placeholder={t("roles.tab")} />
            </SelectTrigger>
            <SelectContent>
              {roles.map((role) => (
                <SelectItem key={role.id} value={String(role.id)}>
                  {role.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
          <Button
            className="h-9"
            onClick={submit}
            disabled={!email || !roleId || create.isPending}
            data-testid="invitation-submit"
          >
            {t("invitations.invite")}
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}

/** The link, shown after issuing or resending.
 *
 *  Always shown, never only when the mail failed. On an install with no
 *  transport this is the entire delivery mechanism, and that is precisely the
 *  box that was set up an hour ago and needs its second administrator
 *  (decision 4). The line above it says whether the mail also went out, so the
 *  screen never reports a send that did not happen — the failure #40 was filed
 *  about.
 */
function IssuedLink({
  issued,
  onDismiss,
}: {
  issued: InvitationIssued;
  onDismiss: () => void;
}) {
  const t = useTranslations();
  const [copied, setCopied] = useState(false);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(issued.accept_url);
      setCopied(true);
      toast.success(t("invitations.copied"));
    } catch {
      // A denied clipboard permission is not an error worth a toast: the input
      // below is selectable, which is the fallback.
      setCopied(false);
    }
  };

  return (
    <Card data-testid="invitation-issued">
      <CardHeader className="py-3 px-4">
        <CardTitle className="text-base">
          {t("invitations.linkTitle", { email: issued.invitation.email })}
        </CardTitle>
        <p className="text-xs text-muted-foreground">
          {issued.emailed
            ? t("invitations.alsoEmailed")
            : t("invitations.notEmailed")}
        </p>
      </CardHeader>
      <CardContent className="px-4 pb-4 pt-0 space-y-2">
        <div className="flex flex-col gap-2 sm:flex-row">
          <Input
            readOnly
            value={issued.accept_url}
            onFocus={(e) => e.currentTarget.select()}
            data-testid="invitation-link"
          />
          <Button
            variant="outline"
            onClick={copy}
            data-testid="invitation-copy"
          >
            {copied ? t("invitations.copied") : t("invitations.copy")}
          </Button>
          <Button variant="ghost" onClick={onDismiss}>
            {t("common.close")}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {t("invitations.linkWarning")}
        </p>
      </CardContent>
    </Card>
  );
}

const STATUS_VARIANT: Record<
  Invitation["status"],
  "default" | "secondary" | "outline" | "destructive"
> = {
  pending: "default",
  accepted: "secondary",
  revoked: "destructive",
  expired: "outline",
};

function InvitationRow({
  invitation,
  canWrite,
  onIssued,
}: {
  invitation: Invitation;
  canWrite: boolean;
  onIssued: (issued: InvitationIssued) => void;
}) {
  const t = useTranslations();
  const resend = useResendInvitation();
  const revoke = useRevokeInvitation();

  // Only a live invitation can be resent or withdrawn. An accepted one is an
  // account now, and a revoked one is already closed.
  const open = invitation.status === "pending" || invitation.status === "expired";

  return (
    <TableRow data-testid={`invitation-${invitation.email}`}>
      <TableCell>{invitation.email}</TableCell>
      <TableCell>{invitation.role_name}</TableCell>
      <TableCell>
        <Badge variant={STATUS_VARIANT[invitation.status]}>
          {t(`invitations.statuses.${invitation.status}`)}
        </Badge>
      </TableCell>
      <TableCell>
        {new Date(invitation.expires_at).toLocaleDateString()}
      </TableCell>
      <TableCell className="space-x-2">
        {canWrite && open && (
          <>
            <Button
              variant="outline"
              size="sm"
              disabled={resend.isPending}
              onClick={() =>
                resend.mutate(invitation.id, {
                  onSuccess: onIssued,
                  onError: (error) =>
                    toast.error(
                      refusalMessage(error, t) ?? t("invitations.failed"),
                    ),
                })
              }
            >
              {t("invitations.resend")}
            </Button>
            <Button
              variant="ghost"
              size="sm"
              disabled={revoke.isPending}
              onClick={() =>
                revoke.mutate(invitation.id, {
                  onError: (error) =>
                    toast.error(
                      refusalMessage(error, t) ?? t("invitations.failed"),
                    ),
                })
              }
            >
              {t("invitations.revoke")}
            </Button>
          </>
        )}
      </TableCell>
    </TableRow>
  );
}
