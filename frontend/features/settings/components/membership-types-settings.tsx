"use client";

import { useState } from "react";
import { useTranslations } from "next-intl";
import { useForm } from "react-hook-form";
import { useZodResolver } from "@/hooks/use-zod-resolver";
import { z } from "zod";
import { optionalNumber } from "@/lib/validation";
import { Button } from "@/components/ui/button";
import { useConfirmDialog } from "@/components/ui/confirm-dialog";
import { TabContentSkeleton } from "@/components/ui/skeletons";
import { Input } from "@/components/ui/input";
import { DecimalInput } from "@/components/ui/decimal-input";
import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "@/components/ui/dialog";
import {
  Form,
  FormControl,
  FormDescription,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "@/components/ui/form";
import { Checkbox } from "@/components/ui/checkbox";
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
import { toast } from "sonner";
import { mapApiErrorsToForm } from "@/lib/errors";
import { useMembershipTypes, useUpdateMembershipType, useDeleteMembershipType } from "@/features/members/hooks/use-members";
import { createMembershipType } from "@/features/members/services/members-api";
import type { MembershipTypeData } from "@/features/members/services/members-api";
import { useGroups } from "@/features/groups/hooks/use-groups";
import { useQueryClient } from "@tanstack/react-query";
import { usePermissions } from "@/features/auth/hooks/use-permissions";
import { useFormatters } from "@/hooks/use-formatters";

// Radix Select reserves "" for "nothing selected", so "no group" needs a value.
const NO_GROUP = "none";

const createSchema = z.object({
  name: z.string().trim().min(1).max(255),
  slug: z.string().min(1).max(100).regex(/^[a-z0-9-]+$/, "validation.invalidSlug"),
  description: z.string().max(2000).optional(),
  base_price: z.coerce.number<number>().min(0),
  group_id: z.coerce.number<number>().optional(),
  min_age: optionalNumber({ min: 0, max: 150 }),
  max_age: optionalNumber({ min: 0, max: 150 }),
  issues_card: z.boolean(),
}).refine((data) => !data.min_age || !data.max_age || Number(data.max_age) >= Number(data.min_age), {
  message: "validation.maxLessThanMin",
  path: ["max_age"],
});

// An emptied age field clears that limit.
const ageOrNull = (v: number | undefined) => (v === undefined ? null : v);

type CreateFormValues = z.output<typeof createSchema>;
// What the fields hold: an emptied number input holds "", which the schema
// turns into undefined on submit. RHF's third generic carries that split.
type CreateFormValuesInput = z.input<typeof createSchema>;

export function MembershipTypesSettings() {
  const { formatCurrency } = useFormatters();
  const t = useTranslations();
  const { has } = usePermissions();
  const canWrite = has("membership.write");
  const { data: types, isLoading } = useMembershipTypes();
  const { data: groups } = useGroups();
  const updateMutation = useUpdateMembershipType();
  const deleteMutation = useDeleteMembershipType();
  const queryClient = useQueryClient();
  const [confirmDialog, confirmAction] = useConfirmDialog();
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState<MembershipTypeData | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const form = useForm<CreateFormValuesInput, unknown, CreateFormValues>({
    resolver: useZodResolver(createSchema),
    defaultValues: { name: "", slug: "", description: "", base_price: 0, min_age: "", max_age: "", issues_card: false },
  });

  function openCreate() {
    setEditing(null);
    form.reset({ name: "", slug: "", description: "", base_price: 0, min_age: "", max_age: "", issues_card: false });
    setOpen(true);
  }

  function openEdit(type: MembershipTypeData) {
    setEditing(type);
    form.reset({
      name: type.name,
      slug: type.slug,
      description: type.description || "",
      base_price: type.base_price,
      group_id: type.group_id || undefined,
      min_age: type.min_age ?? "",
      max_age: type.max_age ?? "",
      issues_card: type.issues_card,
    });
    setOpen(true);
  }

  async function onSubmit(data: CreateFormValues) {
    setIsSubmitting(true);
    try {
      const payload = {
        ...data,
        group_id: data.group_id || null,
        min_age: ageOrNull(data.min_age),
        max_age: ageOrNull(data.max_age),
      };
      if (editing) {
        // `slug` is create-only. The dialog already hides the field when
        // editing, but the form state still carries it, and since #387 the
        // schema refuses what it will not write instead of discarding it.
        const { slug: _createOnly, ...update } = payload;
        await updateMutation.mutateAsync({ id: editing.id, data: update });
      } else {
        await createMembershipType(payload);
        queryClient.invalidateQueries({ queryKey: ["membership-types"] });
      }
      toast.success(t("toast.success.saved"));
      setOpen(false);
      form.reset();
      setEditing(null);
    } catch (error) {
      mapApiErrorsToForm(error, form);
    } finally {
      setIsSubmitting(false);
    }
  }

  function handleDelete(id: number) {
    confirmAction({
      title: t("membershipTypesSettings.confirmDelete"),
      description: t("membershipTypesSettings.confirmDeleteDescription"),
      cancelLabel: t("common.cancel"),
      confirmLabel: t("common.delete"),
      onConfirm: async () => {
        try {
          await deleteMutation.mutateAsync(id);
          toast.success(t("toast.success.deleted"));
        } catch { /* global handler shows error toast */ }
      },
    });
  }

  if (isLoading) {
    return <TabContentSkeleton />;
  }

  return (
    <div className="space-y-4">
      {confirmDialog}
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted-foreground">{t("members.typesInfo")}</p>
        {/* Gating the trigger's child instead would leave `asChild` with no
            element to clone — the whole dialog goes. */}
        {canWrite && (
        <Dialog open={open} onOpenChange={setOpen}>
          <DialogTrigger asChild>
            <Button size="sm" onClick={openCreate}>{t("members.createType")}</Button>
          </DialogTrigger>
          <DialogContent>
            <DialogHeader>
              <DialogTitle>
                {editing ? t("common.edit") : t("members.createType")}
              </DialogTitle>
            </DialogHeader>
            <Form {...form}>
              <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
                <FormField
                  control={form.control}
                  name="name"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>{t("members.typeName")}</FormLabel>
                      <FormControl><Input {...field} /></FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                {!editing && (
                  <FormField
                    control={form.control}
                    name="slug"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>{t("members.typeSlug")}</FormLabel>
                        <FormControl><Input {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                )}
                <FormField
                  control={form.control}
                  name="description"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>{t("members.typeDescription")}</FormLabel>
                      <FormControl><Input {...field} /></FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="base_price"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>{t("members.typePrice")}</FormLabel>
                      <FormControl><DecimalInput {...field} /></FormControl>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <div className="grid grid-cols-2 gap-3">
                  <FormField
                    control={form.control}
                    name="min_age"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>{t("activities.minAge")}</FormLabel>
                        <FormControl><Input type="number" min={0} max={150} {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                  <FormField
                    control={form.control}
                    name="max_age"
                    render={({ field }) => (
                      <FormItem>
                        <FormLabel>{t("activities.maxAge")}</FormLabel>
                        <FormControl><Input type="number" min={0} max={150} {...field} /></FormControl>
                        <FormMessage />
                      </FormItem>
                    )}
                  />
                </div>
                <FormField
                  control={form.control}
                  name="group_id"
                  render={({ field }) => (
                    <FormItem>
                      <FormLabel>{t("members.group")}</FormLabel>
                      <Select
                        onValueChange={(value) =>
                          field.onChange(value === NO_GROUP ? undefined : Number(value))
                        }
                        value={field.value ? String(field.value) : NO_GROUP}
                      >
                        <FormControl>
                          <SelectTrigger>
                            <SelectValue placeholder={t("members.noGroup")} />
                          </SelectTrigger>
                        </FormControl>
                        <SelectContent>
                          <SelectItem value={NO_GROUP}>{t("members.noGroup")}</SelectItem>
                          {groups?.map((group) => (
                            <SelectItem key={group.id} value={String(group.id)}>
                              {group.name}
                            </SelectItem>
                          ))}
                        </SelectContent>
                      </Select>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <FormField
                  control={form.control}
                  name="issues_card"
                  render={({ field }) => (
                    <FormItem>
                      <div className="flex items-center gap-2">
                        <FormControl>
                          <Checkbox checked={field.value} onCheckedChange={field.onChange} />
                        </FormControl>
                        <FormLabel className="!mt-0">
                          {t("membership.types.issuesCard")}
                        </FormLabel>
                      </div>
                      <FormDescription>
                        {t("membership.types.issuesCardHint")}
                      </FormDescription>
                      <FormMessage />
                    </FormItem>
                  )}
                />
                <Button type="submit" disabled={isSubmitting} className="w-full">
                  {isSubmitting ? t("common.loading") : editing ? t("common.save") : t("common.create")}
                </Button>
              </form>
            </Form>
          </DialogContent>
        </Dialog>
        )}
      </div>

      {!types?.length ? (
        <div className="py-4 text-center text-muted-foreground">{t("common.noResults")}</div>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>{t("members.typeName")}</TableHead>
              <TableHead>{t("members.typeSlug")}</TableHead>
              <TableHead>{t("members.typePrice")}</TableHead>
              <TableHead>{t("members.group")}</TableHead>
              <TableHead>{t("activities.ageRange")}</TableHead>
              <TableHead>{t("common.status")}</TableHead>
              <TableHead>{t("common.actions")}</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {types.map((type) => (
              <TableRow key={type.id}>
                <TableCell className="font-medium">{type.name}</TableCell>
                <TableCell className="font-mono text-sm">{type.slug}</TableCell>
                <TableCell>{formatCurrency(type.base_price)}</TableCell>
                <TableCell>{type.group_name || t("members.noGroup")}</TableCell>
                <TableCell>
                  {type.min_age == null && type.max_age == null
                    ? "—"
                    : `${type.min_age ?? 0}–${type.max_age ?? "∞"}`}
                </TableCell>
                <TableCell>
                  <div className="flex flex-wrap gap-1">
                    <Badge variant={type.is_active ? "default" : "outline"}>
                      {type.is_active ? t("status.active") : t("members.inactive")}
                    </Badge>
                    {/* Which row new sign-ups land on is decided in the
                        Registration panel; here it is only stated. */}
                    {type.is_default && (
                      <Badge variant="secondary">{t("members.defaultType")}</Badge>
                    )}
                  </div>
                </TableCell>
                <TableCell>
                  {canWrite && <div className="flex gap-2">
                    <Button variant="outline" size="sm" onClick={() => openEdit(type)}>
                      {t("common.edit")}
                    </Button>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => handleDelete(type.id)}
                      disabled={deleteMutation.isPending}
                    >
                      {t("common.delete")}
                    </Button>
                  </div>}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  );
}
