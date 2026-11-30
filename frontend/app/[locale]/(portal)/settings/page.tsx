"use client";

import { useEffect, useState } from "react";
import { useTranslations } from "next-intl";
import { useForm } from "react-hook-form";
import { useZodResolver } from "@/hooks/use-zod-resolver";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Tabs, TabsContent, TabsNav } from "@/components/ui/tabs";
import { toast } from "sonner";
import { mapApiErrorsToForm } from "@/lib/errors";
import { optionalEmailSchema } from "@/lib/validation";
import { useAuth } from "@/features/auth/hooks/use-auth";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import {
  useSettings,
  useOrgSettings,
  useUpdateSettings,
  useAddress,
  useUpdateAddress,
} from "@/features/settings/hooks/use-settings";
import { MembershipTypesSettings } from "@/features/settings/components/membership-types-settings";
import { ActivityPaymentsSettings } from "@/features/settings/components/activity-payments-settings";
import { SpacePaymentsSettings } from "@/features/settings/components/space-payments-settings";
import { PaymentsSettings } from "@/features/settings/components/payments-settings";
import { LogoUpload } from "@/features/settings/components/logo-upload";
import { GenderOptionsSettings } from "@/features/settings/components/gender-options-settings";
import { PaymentProvidersSettings } from "@/features/settings/components/payment-providers-settings";
import { RecurringBillingSettings } from "@/features/settings/components/recurring-billing-settings";
import { MembershipLapseSettings } from "@/features/settings/components/membership-lapse-settings";
import { PaymentRemindersSettings } from "@/features/settings/components/payment-reminders-settings";
import { DonationsSettings } from "@/features/settings/components/donations-settings";
import { CommunicationsSettings } from "@/features/settings/components/communications-settings";
import { EmailTemplatesSettings } from "@/features/settings/components/email-templates-settings";
import { MemberCardSettings } from "@/features/settings/components/member-card-settings";
import { SsoSettings } from "@/features/settings/components/sso-settings";
import { MailingSettings } from "@/features/settings/components/mailing-settings";
import { ProfileFieldsSettings } from "@/features/settings/components/profile-fields-settings";
import { RegistrationSettings } from "@/features/settings/components/registration-settings";
import { BookingsSettings } from "@/features/settings/components/bookings-settings";
import { RolesSettings } from "@/features/roles/components/roles-settings";
import { UsersSettings } from "@/features/roles/components/users-settings";
import { InvitationsSettings } from "@/features/roles/components/invitations-settings";
import { FormSkeleton } from "@/components/ui/skeletons";

const settingsSchema = z.object({
  name: z.string().trim().min(1).max(255),
  legal_name: z.string().max(255).optional().or(z.literal("")),
  email: optionalEmailSchema,
  phone: z.string().max(50).optional().or(z.literal("")),
  website: z.string().max(255).optional().or(z.literal("")),
  tax_id: z.string().max(50).optional().or(z.literal("")),
  // Address
  address_line1: z.string().max(255).optional().or(z.literal("")),
  address_line2: z.string().max(255).optional().or(z.literal("")),
  city: z.string().max(100).optional().or(z.literal("")),
  state_province: z.string().max(100).optional().or(z.literal("")),
  postal_code: z.string().max(20).optional().or(z.literal("")),
  country: z.string().max(3).optional().or(z.literal("")),
  // Localization
  locale: z.string(),
  timezone: z.string(),
  currency: z.string(),
  date_format: z.string(),
  brand_color: z.string().regex(/^#[0-9a-fA-F]{6}$/, "validation.invalidColor").optional().or(z.literal("")),
  logo_url: z.string().max(500).optional().or(z.literal("")),
});

type SettingsFormValues = z.infer<typeof settingsSchema>;

const ADDRESS_FIELDS = ["address_line1", "address_line2", "city", "state_province", "postal_code", "country"] as const;

// Nested tab styling. The shared Tabs component is underline-styled; a second
// underline row would read as a peer of the top-level bar, so sub-tabs use the
// muted pill look (shadcn's stock appearance) to sit visually inside their parent.

export default function SettingsPage() {
  const t = useTranslations();
  const { user } = useAuth();
  const { hasRole, has, hasAny } = usePermissions();
  const canReadSettings = has("settings.read");
  // Any one of these opens at least one tab. "Are you staff" would let a
  // treasurer in to an empty page.
  const isAdmin = hasAny(
    "settings.read",
    "membership.write",
    "roles.read",
    "users.read",
    "settings.custom_fields.write",
    "settings.communications.write",
  );

  const { data: branding, isLoading } = useSettings();
  // The org form edits banking and invoice counters, which the branding subset
  // deliberately withholds — ask for the full record, and only if allowed.
  const { data: settings } = useOrgSettings(canReadSettings);
  const updateMutation = useUpdateSettings();
  const { data: address } = useAddress();
  const updateAddressMutation = useUpdateAddress();

  const form = useForm<SettingsFormValues>({
    resolver: useZodResolver(settingsSchema),
    defaultValues: {
      name: "", legal_name: "", email: "", phone: "", website: "",
      tax_id: "", address_line1: "", address_line2: "", city: "",
      state_province: "", postal_code: "", country: "ES",
      locale: "es", timezone: "Europe/Madrid", currency: "EUR",
      date_format: "DD/MM/YYYY", brand_color: "", logo_url: "",
    },
  });

  useEffect(() => {
    if (settings) {
      form.reset({
        name: settings.name || "",
        legal_name: settings.legal_name || "",
        email: settings.email || "",
        phone: settings.phone || "",
        website: settings.website || "",
        tax_id: settings.tax_id || "",
        address_line1: address?.address_line1 || "",
        address_line2: address?.address_line2 || "",
        city: address?.city || "",
        state_province: address?.state_province || "",
        postal_code: address?.postal_code || "",
        country: address?.country || "ES",
        locale: settings.locale || "es",
        timezone: settings.timezone || "Europe/Madrid",
        currency: settings.currency || "EUR",
        date_format: settings.date_format || "DD/MM/YYYY",
        brand_color: settings.brand_color || "",
        logo_url: settings.logo_url || "",
      });
    }
  }, [settings, address, form]);

  const isSuperAdmin = hasRole("super_admin");

  // The roles/users API 404s while `custom_roles` is off. The Roles tab stays
  // visible anyway because it carries the switch that turns the feature on —
  // the bookings/profile-fields precedent. Users has nothing to show without
  // the API, so it goes with the flag.
  const customRolesEnabled = Boolean(branding?.features?.custom_roles);
  const showRolesTab = has("roles.read");
  const showUsersTab = customRolesEnabled && has("users.read");
  // Ungated, unlike the two above, and that is decision 11 of #63. Inviting a
  // user is not a custom role, and hiding this behind that flag would remove
  // the only in-app way to add a second super admin — reintroducing through an
  // unrelated toggle the single point of failure invitations exist to close.
  const showInvitationsTab = has("users.write");
  // The permission the communications endpoints require, not the role: the
  // tab follows what the API will actually let this user do.
  const canEditCommunications = has("settings.communications.write");

  // Ten triggers never fit a narrow content column, so `TabsNav` swaps the bar
  // for a dropdown — which needs the tabs as data rather than as markup.
  const tabItems = [
    isSuperAdmin && { value: "organization", label: t("settings.organization") },
    isSuperAdmin && { value: "payments", label: t("settings.payments") },
    isSuperAdmin && { value: "integrations", label: t("settings.integrations.tab") },
    // Ungated: membership types is the one setting a plain admin can reach,
    // and it lives in here.
    { value: "members", label: t("nav.members") },
    isSuperAdmin && { value: "bookings", label: t("bookings.settings.tab") },
    // Gated on the permission, not on the super-admin role: authoring roles is
    // superadmin-only because `roles.write` is reserved, but a custom role may
    // legitimately hold `roles.read` or `users.read`.
    showRolesTab && { value: "roles", label: t("roles.tab") },
    showUsersTab && { value: "users", label: t("roles.users") },
    showInvitationsTab && { value: "invitations", label: t("invitations.tab") },
  ].filter((tab): tab is { value: string; label: string } => Boolean(tab));

  // Seeded lazily: `isSuperAdmin` is false while auth is still loading, and
  // `useState(isSuperAdmin ? ...)` would freeze a super admin on the Members tab.
  const [selectedTab, setSelectedTab] = useState<string>();
  const tab = selectedTab ?? (isSuperAdmin ? "organization" : "members");

  // Each nested bar is controlled for the same reason as the top-level one.
  const [paymentsTab, setPaymentsTab] = useState("payments-general");
  const [integrationsTab, setIntegrationsTab] = useState("sso");
  const [selectedMembersTab, setSelectedMembersTab] = useState<string>();
  const membersTab =
    selectedMembersTab ?? (canEditCommunications ? "communications" : "membership-types");

  const paymentsSubtabs = [
    { value: "payments-general", label: t("settings.paymentsGeneral") },
    { value: "payment-providers", label: t("settings.providers.tab") },
    { value: "recurring-billing", label: t("settings.recurringBilling.tab") },
    { value: "payment-reminders", label: t("settings.paymentReminders.tab") },
    { value: "membership-lapse", label: t("settings.membershipLapse.tab") },
    { value: "donations", label: t("settings.donations.tab") },
  ];

  const membersSubtabs = [
    canEditCommunications && { value: "communications", label: t("settings.communications.tab") },
    isSuperAdmin && { value: "member-card", label: t("settings.memberCard.tab") },
    isSuperAdmin && { value: "profile-fields", label: t("profileFields.tab") },
    { value: "membership-types", label: t("nav.membershipTypes") },
    isSuperAdmin && { value: "registration", label: t("settings.registration.tab") },
  ].filter((item): item is { value: string; label: string } => Boolean(item));

  if (!isAdmin) {
    return (
      <div className="py-8 text-center text-muted-foreground">
        {t("settings.noAccess")}
      </div>
    );
  }

  if (isLoading) {
    return <FormSkeleton fields={6} />;
  }

  async function onSubmit(data: SettingsFormValues) {
    // Split settings vs address fields
    const settingsPayload: Record<string, unknown> = {};
    const addressPayload: Record<string, unknown> = {};
    for (const [key, value] of Object.entries(data)) {
      if (ADDRESS_FIELDS.includes(key as typeof ADDRESS_FIELDS[number])) {
        if (value !== "" && value !== undefined) addressPayload[key] = value;
      } else {
        if (value !== "" && value !== undefined) settingsPayload[key] = value;
      }
    }
    try {
      await updateMutation.mutateAsync(settingsPayload);
      // Save address if any address field is filled
      if (Object.keys(addressPayload).length > 0) {
        await updateAddressMutation.mutateAsync(addressPayload);
      }
      toast.success(t("toast.success.saved"));
    } catch (error) {
      mapApiErrorsToForm(error, form);
    }
  }

  return (
    <div className="space-y-4">
      <h1 className="text-2xl font-bold">{t("settings.title")}</h1>

      <Tabs value={tab} onValueChange={setSelectedTab}>
        <TabsNav
          collapse="xl"
          items={tabItems}
          value={tab}
          onValueChange={setSelectedTab}
        />

        {isSuperAdmin && <TabsContent value="organization">
          <div className="space-y-3 max-w-4xl">
            {/* Org Info + Address — two forms side by side conceptually */}
            <Form {...form}>
              <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-3">
                {/* Organization Info */}
                <Card>
                  <CardHeader className="py-3 px-4">
                    <CardTitle className="text-base">{t("settings.orgInfo")}</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-2 sm:grid-cols-3 px-4 pb-3 pt-0">
                    <FormField control={form.control} name="name" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.name")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="legal_name" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.legalName")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="tax_id" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.taxId")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="email" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.email")}</FormLabel>
                        <FormControl><Input className="h-8" type="email" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="phone" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.phone")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="website" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.website")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                  </CardContent>
                </Card>

                {/* Address */}
                <Card>
                  <CardHeader className="py-3 px-4">
                    <CardTitle className="text-base">{t("settings.address")}</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-2 sm:grid-cols-3 px-4 pb-3 pt-0">
                    <FormField control={form.control} name="address_line1" render={({ field }) => (
                      <FormItem className="sm:col-span-2">
                        <FormLabel className="text-xs">{t("settings.addressLine1")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="address_line2" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.addressLine2")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="city" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.city")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="state_province" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.stateProvince")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="postal_code" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.postalCode")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="country" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.country")}</FormLabel>
                        <FormControl><Input className="h-8" {...field} placeholder="ES" /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                  </CardContent>
                </Card>

                {/* Localization — inline label + value */}
                <Card>
                  <CardHeader className="py-3 px-4">
                    <CardTitle className="text-base">{t("settings.localization")}</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-2 sm:grid-cols-2 px-4 pb-3 pt-0">
                    <FormField control={form.control} name="locale" render={({ field }) => (
                      <FormItem>
                        <div className="flex items-center gap-2">
                          <FormLabel className="min-w-24 shrink-0 mt-0 text-xs">{t("settings.locale")}</FormLabel>
                          <Select onValueChange={field.onChange} value={field.value}>
                            <FormControl><SelectTrigger><SelectValue /></SelectTrigger></FormControl>
                            <SelectContent>
                              <SelectItem value="es">Espa&ntilde;ol</SelectItem>
                              <SelectItem value="ca">Catal&agrave;</SelectItem>
                              <SelectItem value="en">English</SelectItem>
                            </SelectContent>
                          </Select>
                        </div>
                        <p className="text-xs text-muted-foreground">{t("settings.localeHint")}</p>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="timezone" render={({ field }) => (
                      <FormItem className="flex items-center gap-2">
                        <FormLabel className="min-w-24 shrink-0 mt-0 text-xs">{t("settings.timezone")}</FormLabel>
                        <Select onValueChange={field.onChange} value={field.value}>
                          <FormControl><SelectTrigger><SelectValue /></SelectTrigger></FormControl>
                          <SelectContent>
                            <SelectItem value="Europe/Madrid">Europe/Madrid</SelectItem>
                            <SelectItem value="Europe/London">Europe/London</SelectItem>
                            <SelectItem value="Europe/Paris">Europe/Paris</SelectItem>
                            <SelectItem value="Europe/Berlin">Europe/Berlin</SelectItem>
                            <SelectItem value="America/New_York">America/New_York</SelectItem>
                            <SelectItem value="America/Los_Angeles">America/Los_Angeles</SelectItem>
                          </SelectContent>
                        </Select>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="currency" render={({ field }) => (
                      <FormItem className="flex items-center gap-2">
                        <FormLabel className="min-w-24 shrink-0 mt-0 text-xs">{t("settings.currency")}</FormLabel>
                        <Select onValueChange={field.onChange} value={field.value}>
                          <FormControl><SelectTrigger><SelectValue /></SelectTrigger></FormControl>
                          <SelectContent>
                            <SelectItem value="EUR">EUR</SelectItem>
                            <SelectItem value="USD">USD</SelectItem>
                            <SelectItem value="GBP">GBP</SelectItem>
                          </SelectContent>
                        </Select>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormField control={form.control} name="date_format" render={({ field }) => (
                      <FormItem className="flex items-center gap-2">
                        <FormLabel className="min-w-24 shrink-0 mt-0 text-xs">{t("settings.dateFormat")}</FormLabel>
                        <Select onValueChange={field.onChange} value={field.value}>
                          <FormControl><SelectTrigger><SelectValue /></SelectTrigger></FormControl>
                          <SelectContent>
                            <SelectItem value="DD/MM/YYYY">DD/MM/YYYY</SelectItem>
                            <SelectItem value="MM/DD/YYYY">MM/DD/YYYY</SelectItem>
                            <SelectItem value="YYYY-MM-DD">YYYY-MM-DD</SelectItem>
                          </SelectContent>
                        </Select>
                        <FormMessage />
                      </FormItem>
                    )} />
                  </CardContent>
                </Card>

                {/* Branding */}
                <Card>
                  <CardHeader className="py-3 px-4">
                    <CardTitle className="text-base">{t("settings.branding")}</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-2 sm:grid-cols-2 px-4 pb-3 pt-0">
                    <FormField control={form.control} name="brand_color" render={({ field }) => (
                      <FormItem>
                        <FormLabel className="text-xs">{t("settings.brandColor")}</FormLabel>
                        <FormControl>
                          <div className="flex gap-2">
                            <Input type="color" className="w-10 h-8 p-1" value={field.value || "#000000"} onChange={(e) => field.onChange(e.target.value)} />
                            <Input {...field} placeholder="#3B82F6" className="flex-1 h-8" />
                          </div>
                        </FormControl>
                        <FormMessage />
                      </FormItem>
                    )} />
                    <FormItem>
                      <FormLabel className="text-xs">{t("settings.logoUrl")}</FormLabel>
                      <LogoUpload logoUrl={settings?.logo_url ?? null} />
                    </FormItem>
                  </CardContent>
                </Card>

                <Button type="submit" disabled={updateMutation.isPending || updateAddressMutation.isPending}>
                  {(updateMutation.isPending || updateAddressMutation.isPending) ? t("common.loading") : t("common.save")}
                </Button>
              </form>
            </Form>

            <GenderOptionsSettings />

          </div>
        </TabsContent>}

        {/* Everything payment-related lives under one tab — four separate
            top-level tabs pushed the bar past a single row. */}
        {isSuperAdmin && <TabsContent value="payments">
          {/* Muted pills, not the underline the top-level bar uses — so the
              nested row reads as a child of Payments rather than a peer. */}
          <Tabs value={paymentsTab} onValueChange={setPaymentsTab}>
            <TabsNav
              variant="pill"
              collapse="lg"
              items={paymentsSubtabs}
              value={paymentsTab}
              onValueChange={setPaymentsTab}
            />

            <TabsContent value="payments-general" className="space-y-6">
              <PaymentsSettings />
              <ActivityPaymentsSettings />
              <SpacePaymentsSettings />
            </TabsContent>
            <TabsContent value="payment-providers">
              <PaymentProvidersSettings />
            </TabsContent>
            <TabsContent value="recurring-billing">
              <RecurringBillingSettings />
            </TabsContent>
            <TabsContent value="payment-reminders">
              <PaymentRemindersSettings />
            </TabsContent>
            <TabsContent value="membership-lapse">
              <MembershipLapseSettings />
            </TabsContent>
            <TabsContent value="donations">
              <DonationsSettings />
            </TabsContent>
          </Tabs>
        </TabsContent>}

        {isSuperAdmin && <TabsContent value="integrations">
          <Tabs value={integrationsTab} onValueChange={setIntegrationsTab}>
            <TabsNav
              variant="pill"
              collapse="sm"
              items={[
                { value: "sso", label: t("settings.sso.tab") },
                { value: "mailing", label: t("settings.mailing.tab") },
              ]}
              value={integrationsTab}
              onValueChange={setIntegrationsTab}
            />
            <TabsContent value="sso">
              <SsoSettings />
            </TabsContent>
            <TabsContent value="mailing">
              <MailingSettings />
            </TabsContent>
          </Tabs>
        </TabsContent>}

        {/* Everything about members and how the org talks to them. The group
            is ungated; its children keep their own gates, so a plain admin
            lands here and sees only membership types. */}
        <TabsContent value="members">
          <Tabs value={membersTab} onValueChange={setSelectedMembersTab}>
            <TabsNav
              variant="pill"
              collapse="lg"
              items={membersSubtabs}
              value={membersTab}
              onValueChange={setSelectedMembersTab}
            />

            {canEditCommunications && <TabsContent value="communications" className="space-y-3">
              {has("settings.write") && <CommunicationsSettings />}
              <EmailTemplatesSettings />
            </TabsContent>}
            {isSuperAdmin && <TabsContent value="member-card">
              <MemberCardSettings />
            </TabsContent>}
            {isSuperAdmin && <TabsContent value="profile-fields">
              <ProfileFieldsSettings />
            </TabsContent>}
            <TabsContent value="membership-types">
              <MembershipTypesSettings />
            </TabsContent>
            {/* Sits beside membership types because the tier new sign-ups land
                on is edited here, and it is one of those rows. */}
            {isSuperAdmin && <TabsContent value="registration">
              <RegistrationSettings />
            </TabsContent>}
          </Tabs>
        </TabsContent>

        {isSuperAdmin && (
          <TabsContent value="bookings">
            <BookingsSettings />
          </TabsContent>
        )}

        {showRolesTab && (
          <TabsContent value="roles">
            <RolesSettings />
          </TabsContent>
        )}

        {showUsersTab && (
          <TabsContent value="users">
            <UsersSettings />
          </TabsContent>
        )}

        {showInvitationsTab && (
          <TabsContent value="invitations">
            <InvitationsSettings />
          </TabsContent>
        )}
      </Tabs>
    </div>
  );
}
