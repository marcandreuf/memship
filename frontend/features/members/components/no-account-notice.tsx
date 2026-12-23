"use client";

import { useTranslations } from "next-intl";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { useInviteMember } from "../hooks/use-members";
import type { MemberData } from "../services/members-api";

interface NoAccountNoticeProps {
  member: MemberData;
  /** `users.write` — offering an account creates a way into the instance, so
   *  it is gated apart from the rest of the member page. */
  canInvite: boolean;
}

/**
 * Says that a member cannot sign in at all, and offers the way out (#700).
 *
 * A member an administrator created has no account and no route to one:
 * nothing attaches one afterwards, and not on first sign-in either, because
 * there is nothing to sign in with. Until this, the member page looked
 * identical to one whose owner signs in every day.
 *
 * With no address on file there is nothing to send to, so this says why rather
 * than offering a control that would fail (decision C). That case is ordinary
 * rather than an edge: a member can be created with nothing but a name, and a
 * minor whose guardian holds the contact details is exactly this shape.
 *
 * The sibling notice above handles the member who has an account but cannot
 * use it. This one handles the member who has none.
 */
export function NoAccountNotice({ member, canInvite }: NoAccountNoticeProps) {
  const t = useTranslations();
  const { mutateAsync: invite, isPending } = useInviteMember();

  if (member.has_account) return null;

  const hasAddress = Boolean(member.person?.email);

  return (
    <Card className="border-sky-500/50 bg-sky-500/5 py-3">
      <CardContent className="flex flex-col gap-3 px-4 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <p className="text-sm font-medium">
            {t("members.noAccount.title")}
          </p>
          <p className="text-xs text-muted-foreground">
            {hasAddress
              ? t("members.noAccount.description")
              : t("members.noAccount.noAddress")}
          </p>
        </div>
        {canInvite && hasAddress && (
          <Button
            size="sm"
            variant="outline"
            disabled={isPending}
            onClick={async () => {
              try {
                const { emailed } = await invite(member.id);
                toast.success(
                  emailed
                    ? t("members.noAccount.invited")
                    : t("members.noAccount.invitedNoTransport")
                );
              } catch {
                /* global handler shows the error toast */
              }
            }}
            data-testid="invite-member"
          >
            {isPending ? t("common.loading") : t("members.noAccount.invite")}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
