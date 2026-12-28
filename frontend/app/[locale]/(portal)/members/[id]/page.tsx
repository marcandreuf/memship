"use client";

import { use, useMemo, useState } from "react";
import { useTranslations } from "next-intl";
import { DetailHeader } from "@/components/entity/detail-header";
import { InlineEditWrapper } from "@/components/entity/inline-edit-wrapper";
import { EntityTabs } from "@/components/entity/entity-tabs";
import { PlaceholderTab } from "@/components/entity/placeholder-tab";
import { MemberActivitiesTab } from "@/features/members/components/member-activities-tab";
import { ContactInfoTab } from "@/features/members/components/contact-info-tab";
import { GuardianTab } from "@/features/members/components/guardian-tab";
import { PartyReceiptsTab } from "@/features/receipts/components/party-receipts-tab";
import { MemberCardTab } from "@/features/member-card/components/member-card-tab";
import { MemberDetailSection } from "@/features/members/components/member-detail-section";
import { MemberForm } from "@/features/members/components/member-form";
import { MemberStatusActions } from "@/features/members/components/member-status-actions";
import { UnconfirmedEmailNotice } from "@/features/members/components/unconfirmed-email-notice";
import { NoAccountNotice } from "@/features/members/components/no-account-notice";
import {
  useMember,
  useUpdateMember,
} from "@/features/members/hooks/use-members";
import { useReceipts } from "@/features/receipts/hooks/use-receipts";
import { useSettings } from "@/features/settings/hooks/use-settings";
import { toast } from "sonner";
import { useAuth } from "@/features/auth/hooks/use-auth";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { MEMBER_STATUS_VARIANTS } from "@/lib/status-variants";
import { Badge } from "@/components/ui/badge";
import { DetailSkeleton } from "@/components/ui/skeletons";
import { CustomFieldsTab } from "@/features/custom-fields/components/custom-fields-tab";

export default function MemberDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = use(params);
  const memberId = Number(id);
  const t = useTranslations();
  const { user } = useAuth();
  const { data: member, isLoading } = useMember(memberId);
  const { mutateAsync: update, isPending: isUpdating } = useUpdateMember();
  const [isEditing, setIsEditing] = useState(false);

  const { has } = usePermissions();
  // Status changes and inline editing are writes, not "staff at all".
  const isAdmin = has("members.write");
  // Confirming an address is an account credential, not a member detail, so it
  // answers to `users.write` rather than to `members.write` (#231).
  const canConfirmEmail = has("users.write");
  const { data: settings } = useSettings();
  const cardEnabled = Boolean(settings?.features?.member_card);
  const customFieldsEnabled = Boolean(settings?.features?.custom_profile_fields);

  // Each tab is a different domain behind a different guard: a treasurer opens
  // a member and should see receipts and nothing else.
  const canReadRegistrations = has("registrations.read");
  const canReadBilling = has("billing.read");
  const canReadMembers = has("members.read");

  // Receipt count for badge
  const receiptParams = useMemo(() => {
    const p = new URLSearchParams();
    if (member) p.set("party_id", String(member.party_id));
    p.set("per_page", "1");
    return p;
  }, [member]);
  const { data: receiptData } = useReceipts(receiptParams, canReadBilling);

  if (isLoading) {
    return <DetailSkeleton />;
  }

  if (!member) {
    return (
      <div className="py-8 text-center text-muted-foreground">
        {t("common.notFound")}
      </div>
    );
  }

  const memberName = `${member.person.first_name} ${member.person.last_name}`;

  return (
    <div className="space-y-4">
      <DetailHeader
        breadcrumbs={[
          { label: t("nav.members"), href: "/members" },
          { label: memberName },
        ]}
        title={memberName}
        badge={{
          label: t(`status.${member.status}`),
          variant: MEMBER_STATUS_VARIANTS[member.status] || "outline",
        }}
        badgeExtra={
          member.is_minor ? (
            <Badge variant="outline" data-testid="minor-badge">
              {t("members.minorBadge")}
            </Badge>
          ) : undefined
        }
        actions={
          isAdmin ? <MemberStatusActions member={member} /> : undefined
        }
      />

      <UnconfirmedEmailNotice member={member} canConfirm={canConfirmEmail} />

      <NoAccountNotice member={member} canInvite={canConfirmEmail} />

      <InlineEditWrapper
        title={t("members.memberInfo")}
        isEditing={isEditing}
        onEdit={() => setIsEditing(true)}
        onCancel={() => setIsEditing(false)}
        canEdit={isAdmin}
        readContent={<MemberDetailSection member={member} />}
        editContent={
          <MemberForm
            member={member}
            onSubmit={async (data) => {
              await update({
                id: memberId,
                // An emptied field is sent as null: `undefined` is dropped by
                // JSON.stringify, and the partial update then keeps the old value.
                data: {
                  ...data,
                  email: data.email || null,
                  date_of_birth: data.date_of_birth || null,
                  gender: data.gender || null,
                  national_id: data.national_id || null,
                  internal_notes: data.internal_notes || null,
                },
              });
              toast.success(t("toast.success.saved"));
              setIsEditing(false);
            }}
            isSubmitting={isUpdating}
            onCancel={() => setIsEditing(false)}
          />
        }
      />

      <EntityTabs
        // Each tab fetches its own data; without this every tab's queries fire
        // on page load, whether or not anyone opens them.
        lazy
        tabs={[
          ...(canReadMembers
            ? [
                {
                  id: "contact",
                  label: t("members.contactInfo"),
                  content: <ContactInfoTab personId={member.party_id} />,
                },
              ]
            : []),
          ...(canReadMembers && (member.is_minor || member.guardian)
            ? [
                {
                  id: "guardian",
                  label: t("members.guardian.title"),
                  content: <GuardianTab member={member} />,
                },
              ]
            : []),
          ...(canReadRegistrations
            ? [
                {
                  id: "activities",
                  label: t("members.activities"),
                  content: <MemberActivitiesTab memberId={memberId} />,
                },
              ]
            : []),
          ...(canReadBilling
            ? [
                {
                  id: "receipts",
                  label: t("receipts.title"),
                  badge: receiptData?.meta?.total,
                  content: <PartyReceiptsTab partyId={member.party_id} returnLabel={memberName} />,
                },
              ]
            : []),
          ...(cardEnabled && canReadMembers
            ? [
                {
                  id: "card",
                  label: t("memberCard.tabLabel"),
                  content: <MemberCardTab memberId={memberId} />,
                },
              ]
            : []),
          // Custom-field values on someone else's record are `members.read`.
          ...(customFieldsEnabled && canReadMembers
            ? [
                {
                  id: "custom-fields",
                  label: t("profileFields.tabLabel"),
                  content: <CustomFieldsTab personId={member.party_id} />,
                },
              ]
            : []),
          {
            id: "audit",
            label: t("members.auditLog"),
            content: <PlaceholderTab message={t("common.comingSoon")} />,
          },
        ]}
      />
    </div>
  );
}
