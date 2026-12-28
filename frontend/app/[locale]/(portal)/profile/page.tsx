"use client";

import { useState, useEffect } from "react";
import { useLocale, useTranslations } from "next-intl";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useAuth } from "@/features/auth/hooks/use-auth";
import { FormSkeleton } from "@/components/ui/skeletons";
import { EntityTabs } from "@/components/entity/entity-tabs";
import { useMember, useUpdateMember } from "@/features/members/hooks/use-members";
import { useSettings } from "@/features/settings/hooks/use-settings";
import { MemberPhotoUpload } from "@/features/member-card/components/member-photo-upload";
import { MyPaymentMethod } from "@/features/members/components/my-payment-method";
import { usePathname, useRouter } from "@/lib/i18n/routing";
import { locales, type Locale } from "@/lib/i18n/config";
import { apiClient } from "@/lib/client-api";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import type { GenderOption } from "@/features/settings/components/gender-options-settings";
import { MyCustomFields } from "@/features/custom-fields/components/my-custom-fields-card";
import { useFormatters } from "@/hooks/use-formatters";

function Field({ label, value }: { label: string; value: string | null | undefined }) {
  if (!value) return null;
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className="text-sm">{value}</dd>
    </div>
  );
}

interface ProfileData {
  gender: string | null;
  phone: string | null;
}

function useMyProfile() {
  return useQuery({
    queryKey: ["my-profile"],
    queryFn: () => apiClient<ProfileData>("/members/me/profile"),
  });
}

function useUpdateMyProfile() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: Record<string, unknown>) =>
      apiClient<ProfileData>("/members/me/profile", {
        method: "PUT",
        body: JSON.stringify(data),
      }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["my-profile"] });
      qc.invalidateQueries({ queryKey: ["auth"] });
    },
  });
}

export default function ProfilePage() {
  const t = useTranslations();
  const { formatDate } = useFormatters();
  const locale = useLocale();
  const pathname = usePathname();
  const router = useRouter();
  const { user } = useAuth();
  // An operator account administers the instance without belonging to the club
  // (#168), so it has a person but no member record. `useMember` is already
  // inert on 0, but without this the page waited on a member that never loads
  // and rendered its skeleton for good.
  const isMember = user?.member_id != null;
  const { data: member, isLoading } = useMember(user?.member_id || 0);
  const { data: profile, isLoading: profileLoading } = useMyProfile();
  const { data: settings } = useSettings();
  const updateMutation = useUpdateMyProfile();
  const updateMember = useUpdateMember();
  const genderOptions = (settings?.features?.gender_options as GenderOption[] | undefined) || [];
  const customFieldsEnabled = Boolean(settings?.features?.custom_profile_fields);

  const [gender, setGender] = useState("");
  const [phone, setPhone] = useState("");
  const [dirty, setDirty] = useState(false);

  useEffect(() => {
    if (profile) {
      setGender(profile.gender || "");
      setPhone(profile.phone || "");
    }
  }, [profile]);

  if (profileLoading || (isMember && (isLoading || !member))) {
    return <FormSkeleton fields={5} />;
  }

  // The club facts come from the member record; the rest of the page is about
  // the person, which every account has.
  const person = member?.person;

  function handleLocaleChange(newLocale: string) {
    router.replace(pathname, { locale: newLocale as Locale });
  }

  function handleGenderChange(value: string) {
    setGender(value);
    setDirty(true);
  }

  function handlePhoneChange(value: string) {
    setPhone(value);
    setDirty(true);
  }

  // Saved on the switch rather than behind the Save button: the button posts to
  // /members/me/profile, and the preference lives on the member record. A
  // member with no record — an operator account (#168) — has no preference to
  // set, which is why the row is rendered only for members.
  async function handleEmailOptIn(checked: boolean) {
    if (!user?.member_id) return;
    try {
      await updateMember.mutateAsync({
        id: user.member_id,
        data: {
          communication_preferences: {
            email: checked,
            sms: member?.communication_preferences?.sms ?? false,
            push: member?.communication_preferences?.push ?? false,
          },
        },
      });
      toast.success(t("toast.success.saved"));
    } catch {
      // Reported once by the mutation cache in react-query-provider (#378).
    }
  }

  async function handleSave() {
    try {
      await updateMutation.mutateAsync({ gender: gender || null, phone: phone || null });
      toast.success(t("toast.success.saved"));
      setDirty(false);
    } catch {
      // Reported once by the mutation cache in react-query-provider (#378).
    }
  }

  function getGenderLabel(value: string | null | undefined): string | null | undefined {
    if (!value) return value;
    const opt = genderOptions.find((o) => o.value === value);
    if (!opt) return value;
    return opt[`label_${locale}` as keyof GenderOption] || opt.label_en;
  }

  const editProfileTab = (
    <div className="max-w-2xl">
      <div className="grid gap-3 sm:grid-cols-3">
        {genderOptions.length > 0 && (
          <div>
            <p className="text-xs text-muted-foreground mb-1.5">{t("members.gender")}</p>
            <Select value={gender} onValueChange={handleGenderChange}>
              <SelectTrigger className="h-8 w-full">
                <SelectValue placeholder="—" />
              </SelectTrigger>
              <SelectContent>
                {genderOptions.map((opt) => (
                  <SelectItem key={opt.value} value={opt.value}>
                    {opt[`label_${locale}` as keyof GenderOption] || opt.label_en}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        )}
        <div>
          <p className="text-xs text-muted-foreground mb-1.5">{t("profile.phone")}</p>
          <Input
            className="h-8"
            type="tel"
            value={phone}
            onChange={(e) => handlePhoneChange(e.target.value)}
            placeholder="+34 612 345 678"
          />
        </div>
      </div>
      {dirty && (
        <Button size="sm" className="mt-3" onClick={handleSave} disabled={updateMutation.isPending}>
          {updateMutation.isPending ? t("common.loading") : t("common.save")}
        </Button>
      )}

      {/* The club's own questions, below the fields every member has and with
          their own Save. Two Saves rather than one deliberately: this panel
          writes through `custom_fields`, the fields above through
          `/members/me/profile`, and one button driving two requests needs a
          decided answer for a partial failure — the member seeing a half-saved
          form — which this cut does not have. Reversible later. */}
      {customFieldsEnabled && (
        <div className="mt-6 border-t pt-4">
          <MyCustomFields />
        </div>
      )}
    </div>
  );

  // Preferences are settings about how the product behaves, not member data the
  // club holds, which is why they are no longer on the edit tab. The language
  // selector moves here for a second reason: `handleLocaleChange` persists
  // nothing at all, so sitting it in a grid of fields covered by a Save button
  // promised a write that never happened. #690's optional consents land here too.
  const preferencesTab = (
    <div className="max-w-2xl space-y-4">
      <div className="flex items-start justify-between gap-4">
        <div>
          <p className="text-xs font-medium">{t("profile.language")}</p>
          <p className="text-xs text-muted-foreground">
            {t("profile.languageHelp")}
          </p>
        </div>
        <Select value={locale} onValueChange={handleLocaleChange}>
          <SelectTrigger className="h-8 w-40" data-testid="language-select">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {locales.map((loc) => (
              <SelectItem key={loc} value={loc}>
                {t(`locale.${loc}`)}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>

      {isMember && (
        <div className="flex items-start justify-between gap-4 border-t pt-4">
          <div>
            <p className="text-xs font-medium">{t("profile.emailOptIn")}</p>
            {/* The toggle does not silence account or billing mail, and the
                copy has to say so — otherwise it promises more than it does. */}
            <p className="text-xs text-muted-foreground">
              {t("profile.emailOptInHelp")}
            </p>
          </div>
          <Switch
            data-testid="email-opt-in"
            checked={member?.communication_preferences?.email ?? true}
            onCheckedChange={handleEmailOptIn}
            disabled={updateMember.isPending}
          />
        </div>
      )}
    </div>
  );

  const tabs = [
    { id: "edit", label: t("profile.editProfile"), content: editProfileTab },
    { id: "preferences", label: t("profile.preferences"), content: preferencesTab },
    ...(isMember
      ? [{ id: "payment", label: t("paymentMethod.title"), content: <MyPaymentMethod /> }]
      : []),
  ];
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <h1 className="text-2xl font-bold">{t("nav.profile")}</h1>
        {member && <Badge>{t(`status.${member.status}`)}</Badge>}
      </div>

      {/* Compact member-info header: photo + read-only facts. */}
      <Card className="py-3">
        <CardContent className="px-4">
          <div className="grid gap-4 lg:grid-cols-[auto_1fr] lg:items-start lg:gap-8">
            <div className="flex justify-center lg:block">
              <MemberPhotoUpload
                photoUrl={person?.photo_url ?? user?.photo_url ?? null}
                fullName={`${person?.first_name ?? user?.first_name ?? ""} ${person?.last_name ?? user?.last_name ?? ""}`}
              />
            </div>
            <dl className="grid content-start gap-x-8 gap-y-2 sm:grid-cols-2 lg:grid-cols-3">
              <Field label={t("profile.firstName")} value={person?.first_name ?? user?.first_name} />
              <Field label={t("profile.lastName")} value={person?.last_name ?? user?.last_name} />
              <Field label={t("profile.email")} value={person?.email ?? user?.email} />
              {member && (
                <>
                  <Field label={t("profile.memberNumber")} value={member.member_number} />
                  <Field label={t("profile.membershipType")} value={member.membership_type_name} />
                  <Field label={t("profile.status")} value={t(`status.${member.status}`)} />
                  <Field label={t("profile.dateOfBirth")} value={person?.date_of_birth ? formatDate(person.date_of_birth) : null} />
                  <Field label={t("profile.nationalId")} value={person?.national_id} />
                  <Field label={t("profile.joinedAt")} value={formatDate(member.joined_at)} />
                </>
              )}
            </dl>
          </div>
        </CardContent>
      </Card>

      <EntityTabs tabs={tabs} lazy />
    </div>
  );
}
