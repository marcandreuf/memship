"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { useForm } from "react-hook-form";
import { z } from "zod";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { useConfirmDialog } from "@/components/ui/confirm-dialog";
import {
  Dialog, DialogContent, DialogHeader, DialogTitle,
} from "@/components/ui/dialog";
import {
  Form, FormControl, FormField, FormItem, FormLabel, FormMessage,
} from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { TabContentSkeleton } from "@/components/ui/skeletons";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { PartyPicker } from "@/features/entities/components/party-picker";
import type { PartySearchResult } from "@/features/entities/services/entities-api";
import { useZodResolver } from "@/hooks/use-zod-resolver";
import { mapApiErrorsToForm } from "@/lib/errors";
import { optionalEmailSchema } from "@/lib/validation";
import {
  useAssignGuardian,
  useMemberGuardian,
  useRemoveGuardian,
  useUpdateGuardian,
} from "../hooks/use-members";
import type { GuardianData, MemberData } from "../services/members-api";

const guardianSchema = z.object({
  first_name: z.string().trim().min(1).max(100),
  last_name: z.string().trim().min(1).max(100),
  national_id: z.string().trim().max(50),
  email: optionalEmailSchema,
  phone: z.string().trim().max(50),
});
type GuardianFormValues = z.infer<typeof guardianSchema>;

type OpenDialog = "assign" | "edit" | null;

export function GuardianTab({ member }: { member: MemberData }) {
  const t = useTranslations();
  const { has } = usePermissions();
  const canWrite = has("members.write");
  const { data: guardian, isLoading } = useMemberGuardian(member.id);
  const { mutateAsync: remove, isPending: isRemoving } = useRemoveGuardian(member.id);
  const [dialog, setDialog] = useState<OpenDialog>(null);
  const [confirmDialog, confirmAction] = useConfirmDialog();

  if (isLoading) return <TabContentSkeleton />;

  const fields = guardian
    ? [
        { label: t("members.name"), value: `${guardian.first_name} ${guardian.last_name}` },
        { label: t("members.nationalId"), value: guardian.national_id },
        { label: t("auth.email"), value: guardian.email },
        { label: t("members.guardian.phone"), value: guardian.phone },
      ]
    : [];

  return (
    <div className="space-y-4" data-testid="guardian-tab">
      {confirmDialog}
      <p className="text-sm text-muted-foreground">{t("members.guardian.help")}</p>

      {guardian && !member.is_minor && (
        <p className="text-sm text-amber-600 dark:text-amber-500">{t("members.guardian.ofAge")}</p>
      )}
      {guardian && member.is_minor && !guardian.email && (
        <p className="text-sm text-amber-600 dark:text-amber-500">{t("members.guardian.noEmail")}</p>
      )}

      {guardian ? (
        <dl className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          {fields.map((field) => (
            <div key={field.label}>
              <dt className="text-xs text-muted-foreground">{field.label}</dt>
              <dd className="text-sm">{field.value || "—"}</dd>
            </div>
          ))}
        </dl>
      ) : (
        <p className="text-sm text-muted-foreground">{t("members.guardian.none")}</p>
      )}

      {canWrite && (
        <div className="flex flex-wrap gap-2">
          {guardian && (
            <Button variant="outline" size="sm" onClick={() => setDialog("edit")}>
              {t("common.edit")}
            </Button>
          )}
          {member.is_minor && (
            <Button variant="outline" size="sm" onClick={() => setDialog("assign")}>
              {guardian ? t("members.guardian.change") : t("members.guardian.add")}
            </Button>
          )}
          {guardian && (
            <Button
              variant="outline"
              size="sm"
              disabled={isRemoving}
              onClick={() =>
                confirmAction({
                  title: t("members.guardian.removeConfirm"),
                  description: t("members.guardian.removeConfirmDescription"),
                  cancelLabel: t("common.cancel"),
                  confirmLabel: t("common.delete"),
                  onConfirm: async () => {
                    try {
                      await remove();
                      toast.success(t("toast.success.deleted"));
                    } catch {
                      /* global handler */
                    }
                  },
                })
              }
            >
              {t("common.delete")}
            </Button>
          )}
        </div>
      )}

      <Dialog open={dialog !== null} onOpenChange={(open) => !open && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {dialog === "edit"
                ? t("members.guardian.editTitle")
                : t("members.guardian.assignTitle")}
            </DialogTitle>
          </DialogHeader>
          {dialog === "edit" && guardian && (
            <EditGuardian
              memberId={member.id}
              guardian={guardian}
              onDone={() => setDialog(null)}
            />
          )}
          {dialog === "assign" && (
            <AssignGuardian member={member} onDone={() => setDialog(null)} />
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}

function AssignGuardian({ member, onDone }: { member: MemberData; onDone: () => void }) {
  const t = useTranslations();
  const { mutateAsync: assign, isPending } = useAssignGuardian(member.id);
  const [mode, setMode] = useState<"existing" | "new">("existing");
  const [party, setParty] = useState<PartySearchResult | null>(null);

  async function save(body: Parameters<typeof assign>[0]) {
    await assign(body);
    toast.success(t("toast.success.saved"));
    onDone();
  }

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        {(["existing", "new"] as const).map((value) => (
          <Button
            key={value}
            type="button"
            size="sm"
            variant={mode === value ? "default" : "outline"}
            onClick={() => setMode(value)}
            data-testid={`guardian-mode-${value}`}
          >
            {t(`members.guardian.mode.${value}`)}
          </Button>
        ))}
      </div>

      {mode === "existing" ? (
        <>
          <PartyPicker
            value={party}
            onSelect={setParty}
            placeholder={t("members.guardian.searchPlaceholder")}
            personsOnly
            excludeId={member.party_id}
            inline
          />
          <Button
            className="w-full"
            disabled={!party || isPending}
            onClick={async () => {
              try {
                await save({ party_id: party!.id });
              } catch {
                /* global handler */
              }
            }}
          >
            {isPending ? t("common.loading") : t("common.save")}
          </Button>
        </>
      ) : (
        <GuardianForm isPending={isPending} onSubmit={(person) => save({ person })} />
      )}
    </div>
  );
}

function EditGuardian({
  memberId,
  guardian,
  onDone,
}: {
  memberId: number;
  guardian: GuardianData;
  onDone: () => void;
}) {
  const t = useTranslations();
  const { mutateAsync: update, isPending } = useUpdateGuardian(memberId);

  return (
    <GuardianForm
      guardian={guardian}
      isPending={isPending}
      onSubmit={async (values) => {
        await update(values);
        toast.success(t("toast.success.saved"));
        onDone();
      }}
    />
  );
}

function GuardianForm({
  guardian,
  isPending,
  onSubmit,
}: {
  guardian?: GuardianData;
  isPending: boolean;
  onSubmit: (values: GuardianFormValues) => Promise<void>;
}) {
  const t = useTranslations();
  const form = useForm<GuardianFormValues>({
    resolver: useZodResolver(guardianSchema),
    defaultValues: {
      first_name: guardian?.first_name || "",
      last_name: guardian?.last_name || "",
      national_id: guardian?.national_id || "",
      email: guardian?.email || "",
      phone: guardian?.phone || "",
    },
  });

  const inputs = [
    { name: "first_name", label: t("auth.firstName"), type: "text" },
    { name: "last_name", label: t("auth.lastName"), type: "text" },
    { name: "national_id", label: t("members.nationalId"), type: "text" },
    { name: "email", label: t("auth.email"), type: "email" },
    { name: "phone", label: t("members.guardian.phone"), type: "tel" },
  ] as const;

  return (
    <Form {...form}>
      <form
        onSubmit={form.handleSubmit(async (values) => {
          try {
            await onSubmit(values);
          } catch (error) {
            mapApiErrorsToForm(error, form);
          }
        })}
        className="space-y-3"
      >
        {inputs.map((input) => (
          <FormField
            key={input.name}
            control={form.control}
            name={input.name}
            render={({ field }) => (
              <FormItem>
                <FormLabel>{input.label}</FormLabel>
                <FormControl>
                  <Input type={input.type} {...field} />
                </FormControl>
                <FormMessage />
              </FormItem>
            )}
          />
        ))}
        <Button type="submit" disabled={isPending} className="w-full">
          {isPending ? t("common.loading") : t("common.save")}
        </Button>
      </form>
    </Form>
  );
}
