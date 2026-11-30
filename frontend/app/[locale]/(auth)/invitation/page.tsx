"use client";

import { useState } from "react";
import { useSearchParams } from "next/navigation";
import { useForm, useWatch } from "react-hook-form";
import { useZodResolver } from "@/hooks/use-zod-resolver";
import { z } from "zod";
import { useTranslations } from "next-intl";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { PasswordInput } from "@/components/ui/password-input";
import {
  Card,
  CardContent,
  CardDescription,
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
import { Link } from "@/lib/i18n/routing";
import { ClientApiError } from "@/lib/client-api";
import { PasswordStrength } from "@/features/auth/components/password-strength";
import { acceptInvitation } from "@/features/roles/services/invitations-api";
import { useInvitationPreview } from "@/features/roles/hooks/use-invitations";

const acceptSchema = z
  .object({
    first_name: z.string().min(1).max(100),
    last_name: z.string().min(1).max(100),
    password: z.string().min(8).max(128),
    confirm_password: z.string(),
  })
  .refine((data) => data.password === data.confirm_password, {
    message: "validation.passwordMismatch",
    path: ["confirm_password"],
  });

type AcceptFormValues = z.infer<typeof acceptSchema>;

/** Accepting an invitation (#63).
 *
 *  The address is not a field. It comes from the invitation, and the invitee
 *  supplies only their name and a password: the inviter never set, saw or
 *  transmitted one, and the member record ends up carrying the name the person
 *  calls themselves rather than what an admin typed for them (decision 3).
 *
 *  No session is established on success. The invitee is sent to the login form,
 *  which keeps `_set_session_cookie` the one place that mints a session.
 */
export default function InvitationPage() {
  const t = useTranslations();
  const searchParams = useSearchParams();
  const token = searchParams.get("token");
  const [success, setSuccess] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const { data: preview, isLoading, isError } = useInvitationPreview(token);

  const form = useForm<AcceptFormValues>({
    resolver: useZodResolver(acceptSchema),
    defaultValues: {
      first_name: "",
      last_name: "",
      password: "",
      confirm_password: "",
    },
  });
  const password = useWatch({ control: form.control, name: "password" });

  // One message for a missing token and for a dead one. The API answers the
  // same 404 for unknown, expired, revoked and accepted (decision 8), and the
  // page must not add a distinction the API refused to make.
  if (!token || isError) {
    return (
      <Shell>
        <CardContent className="pt-6 text-center">
          <p className="text-destructive">{t("invitations.linkDead")}</p>
          <Link
            href="/login"
            className="mt-4 block text-sm text-primary underline-offset-4 hover:underline"
          >
            {t("auth.backToLogin")}
          </Link>
        </CardContent>
      </Shell>
    );
  }

  if (isLoading) {
    return (
      <Shell>
        <CardContent className="pt-6 text-center text-muted-foreground">
          {t("common.loading")}
        </CardContent>
      </Shell>
    );
  }

  if (success) {
    return (
      <Shell>
        <CardHeader className="text-center">
          <CardTitle className="text-2xl">
            {t("invitations.accepted")}
          </CardTitle>
          <CardDescription>
            {t("invitations.acceptedDescription")}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Link
            href="/login"
            className="block text-center text-sm text-primary underline-offset-4 hover:underline"
            data-testid="invitation-to-login"
          >
            {t("auth.backToLogin")}
          </Link>
        </CardContent>
      </Shell>
    );
  }

  async function onSubmit(data: AcceptFormValues) {
    setError(null);
    setIsSubmitting(true);
    try {
      await acceptInvitation(token!, {
        first_name: data.first_name,
        last_name: data.last_name,
        password: data.password,
      });
      setSuccess(true);
    } catch (e) {
      setError(
        e instanceof ClientApiError ? e.message : t("invitations.acceptError"),
      );
    } finally {
      setIsSubmitting(false);
    }
  }

  return (
    <Shell>
      <CardHeader className="text-center">
        <CardTitle className="text-2xl">{t("invitations.accept")}</CardTitle>
        <CardDescription>
          {t("invitations.acceptDescription", {
            email: preview?.email ?? "",
            role: preview?.role_name ?? "",
          })}
        </CardDescription>
      </CardHeader>
      <CardContent>
        <Form {...form}>
          <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
            {error && (
              <div className="rounded-md bg-destructive/10 p-3 text-sm text-destructive">
                {error}
              </div>
            )}

            <FormField
              control={form.control}
              name="first_name"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{t("profile.firstName")}</FormLabel>
                  <FormControl>
                    <Input
                      autoComplete="given-name"
                      data-testid="invitation-first-name"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="last_name"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{t("profile.lastName")}</FormLabel>
                  <FormControl>
                    <Input
                      autoComplete="family-name"
                      data-testid="invitation-last-name"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="password"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{t("auth.password")}</FormLabel>
                  <FormControl>
                    <PasswordInput
                      placeholder={t("auth.passwordPlaceholder")}
                      autoComplete="new-password"
                      data-testid="invitation-password"
                      {...field}
                    />
                  </FormControl>
                  <PasswordStrength password={password} />
                  <FormMessage />
                </FormItem>
              )}
            />

            <FormField
              control={form.control}
              name="confirm_password"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>{t("auth.confirmPassword")}</FormLabel>
                  <FormControl>
                    <PasswordInput
                      autoComplete="new-password"
                      data-testid="invitation-confirm"
                      {...field}
                    />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />

            <Button
              type="submit"
              className="w-full"
              disabled={isSubmitting}
              data-testid="invitation-accept"
            >
              {isSubmitting ? t("common.loading") : t("invitations.accept")}
            </Button>
          </form>
        </Form>
      </CardContent>
    </Shell>
  );
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="flex flex-1 items-center justify-center p-4">
      <Card className="w-full max-w-md">{children}</Card>
    </div>
  );
}
