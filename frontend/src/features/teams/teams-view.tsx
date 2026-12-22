"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { MoreHorizontal, Pencil, Plus, Search, SearchX, Trash2, UsersRound } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { SubmitButton } from "@/components/submit-button";
import { Card } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan } from "@/features/auth/use-session";
import { displayName, localName } from "@/features/shell/app-shell";
import { useDeleteTeam, useSaveTeam, useTeams, useUserOptions } from "@/features/users/api";
import { Link, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { applyServerErrors, useErrorText } from "@/lib/api/errors";
import type { TeamOut } from "@/lib/api/types";
import { formatNumber } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";

const PAGE_SIZE = 20;
const FIELDS = ["name_ar", "name_en", "manager_id", "director_id", "is_active"] as const;

function TeamFormDialog({
  open,
  onOpenChange,
  team,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  team: TeamOut | null;
}) {
  const t = useTranslations("teams");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const save = useSaveTeam();
  const managers = useUserOptions("sales_manager", open);
  const directors = useUserOptions("sales_director", open);

  const schema = z.object({
    name_ar: z.string().trim().min(2, t("validation.nameAr")),
    name_en: z.string().trim().refine((v) => v === "" || v.length >= 2, t("validation.nameEn")),
    manager_id: z.string(),
    director_id: z.string(),
    is_active: z.boolean(),
  });
  type Values = z.infer<typeof schema>;
  const toValues = (source: TeamOut | null): Values => ({
    name_ar: source?.name_ar ?? "",
    name_en: source?.name_en ?? "",
    manager_id: source?.manager?.id ?? "",
    director_id: source?.director?.id ?? "",
    is_active: source?.is_active ?? true,
  });

  const form = useForm<Values>({ resolver: zodResolver(schema), mode: "onTouched", defaultValues: toValues(team) });
  const { errors, isSubmitting, dirtyFields } = form.formState;

  useEffect(() => {
    if (open) form.reset(toValues(team));
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset when (re)opened
  }, [open, team]);

  const onSubmit = form.handleSubmit(async (values) => {
    const payload = {
      name_ar: values.name_ar,
      name_en: values.name_en || null,
      manager_id: values.manager_id || null,
      director_id: values.director_id || null,
      is_active: values.is_active,
    };
    try {
      if (team) {
        const changed = Object.fromEntries(Object.entries(payload).filter(([key]) => key in dirtyFields));
        if (Object.keys(changed).length > 0) {
          await save.mutateAsync({ id: team.id, data: { ...changed, version: team.version } });
        }
        toast.success(t("saved", { name: localName(values, locale) }));
      } else {
        const { is_active: _ignored, ...create } = payload;
        await save.mutateAsync({ data: create });
        toast.success(t("created", { name: localName(values, locale) }));
      }
      onOpenChange(false);
    } catch (error) {
      if (error instanceof ApiError && error.code === "VERSION_CONFLICT") {
        toast.error(errorText(error));
        onOpenChange(false);
        return;
      }
      if (!applyServerErrors(error, form.setError, FIELDS, errorText, { CONFLICT: "name_ar" })) {
        form.setError("root", { message: errorText(error) });
      }
    }
  });

  return (
    <Dialog open={open} onOpenChange={(next) => !isSubmitting && onOpenChange(next)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{team ? t("editTitle", { name: localName(team, locale) }) : t("createTitle")}</DialogTitle>
          <DialogDescription>{t("formDescription")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={onSubmit} noValidate className="space-y-4">
          {errors.root?.message ? (
            <p className="rounded-md bg-destructive/10 p-3 text-sm text-destructive" role="alert">
              {errors.root.message}
            </p>
          ) : null}
          <Field label={t("fields.nameAr")} error={errors.name_ar?.message}>
            {(c) => <Input {...c} {...form.register("name_ar")} dir="rtl" lang="ar" autoComplete="off" />}
          </Field>
          <Field label={t("fields.nameEn")} optional={common("optional")} error={errors.name_en?.message}>
            {(c) => <Input {...c} {...form.register("name_en")} dir="ltr" lang="en" className="text-start" autoComplete="off" />}
          </Field>
          <Field label={t("fields.manager")} optional={common("optional")} hint={t("hints.manager")} error={errors.manager_id?.message}>
            {(c) => (
              <Select {...c} {...form.register("manager_id")}>
                <option value="">{t("noLeader")}</option>
                {managers.data?.items.map((u) => (
                  <option key={u.id} value={u.id}>
                    {displayName(u, locale)}
                  </option>
                ))}
                {team?.manager && !managers.data?.items.some((u) => u.id === team.manager?.id) ? (
                  <option value={team.manager.id}>{displayName(team.manager, locale)}</option>
                ) : null}
              </Select>
            )}
          </Field>
          <Field label={t("fields.director")} optional={common("optional")} error={errors.director_id?.message}>
            {(c) => (
              <Select {...c} {...form.register("director_id")}>
                <option value="">{t("noLeader")}</option>
                {directors.data?.items.map((u) => (
                  <option key={u.id} value={u.id}>
                    {displayName(u, locale)}
                  </option>
                ))}
                {team?.director && !directors.data?.items.some((u) => u.id === team.director?.id) ? (
                  <option value={team.director.id}>{displayName(team.director, locale)}</option>
                ) : null}
              </Select>
            )}
          </Field>
          {team ? (
            <CheckboxField
              {...form.register("is_active")}
              className="rounded-lg border p-4"
              label={t("fields.isActive")}
              hint={t("hints.isActive")}
            />
          ) : null}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={isSubmitting}>
              {common("cancel")}
            </Button>
            <SubmitButton pending={isSubmitting}>
              {team ? common("saveChanges") : t("createSubmit")}
            </SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

export function TeamsView() {
  const t = useTranslations("teams");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const locale = useLocale() as Locale;
  const can = useCan();
  const canManage = can("teams:manage");
  const canSeeUsers = can("users:read");

  const { values, page, update, clear, active } = useListParams(["q", "sort"] as const);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);

  const sort = values.sort || "name_ar";
  const query = useTeams({ q: values.q, sort, page, size: PAGE_SIZE });
  const remove = useDeleteTeam();
  const [editing, setEditing] = useState<TeamOut | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [deleting, setDeleting] = useState<TeamOut | null>(null);
  const data = query.data;

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          canManage ? (
            <Button onClick={openCreate}>
              <Plus aria-hidden />
              {t("add")}
            </Button>
          ) : null
        }
      />

      <Card className="overflow-hidden">
        <div className="border-b p-4">
          <div className="relative max-w-md">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("searchPlaceholder")}
              aria-label={t("searchPlaceholder")}
              className="ps-9"
            />
          </div>
        </div>

        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState
              icon={SearchX}
              title={t("noMatches")}
              action={
                <Button variant="outline" size="sm" onClick={() => { setSearch(""); clear(); }}>
                  {common("clearFilters")}
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={UsersRound}
              title={t("empty")}
              description={t("emptyHint")}
              action={canManage ? <Button onClick={openCreate}>{t("add")}</Button> : null}
            />
          )
        ) : (
          <div className={query.isPlaceholderData ? "opacity-60 transition-opacity" : undefined}>
            <Table>
              <TableHeader>
                <TableRow className="hover:bg-transparent">
                  <SortHeader field="name_ar" sort={sort} onSort={(s) => update({ sort: s })}>
                    {t("fields.name")}
                  </SortHeader>
                  <TableHead>{t("fields.manager")}</TableHead>
                  <TableHead>{t("fields.director")}</TableHead>
                  <TableHead>{t("fields.members")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                  <TableHead className="w-12">
                    <span className="sr-only">{common("actions")}</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 4 }, (_, i) => (
                      <TableRow key={i}>
                        <TableCell colSpan={6}>
                          <Skeleton className="h-9 w-full" />
                        </TableCell>
                      </TableRow>
                    ))
                  : data.items.map((team) => (
                      <TableRow key={team.id}>
                        <TableCell>
                          <p className="font-medium">{localName(team, locale)}</p>
                          {locale === "en" && team.name_en ? (
                            <p className="text-xs text-muted-foreground" dir="rtl" lang="ar">
                              {team.name_ar}
                            </p>
                          ) : locale !== "en" && team.name_en ? (
                            <p className="text-xs text-muted-foreground" dir="ltr" lang="en">
                              {team.name_en}
                            </p>
                          ) : null}
                        </TableCell>
                        <TableCell>{team.manager ? displayName(team.manager, locale) : <span className="text-muted-foreground">—</span>}</TableCell>
                        <TableCell>{team.director ? displayName(team.director, locale) : <span className="text-muted-foreground">—</span>}</TableCell>
                        <TableCell>
                          {canSeeUsers && team.member_count > 0 ? (
                            <Link href={`/users?team_id=${team.id}`} className="text-primary underline-offset-4 hover:underline">
                              {t("memberCount", { count: team.member_count, n: formatNumber(team.member_count, locale) })}
                            </Link>
                          ) : (
                            t("memberCount", { count: team.member_count, n: formatNumber(team.member_count, locale) })
                          )}
                        </TableCell>
                        <TableCell>
                          {team.is_active ? (
                            <Badge variant="success">{t("status.active")}</Badge>
                          ) : (
                            <Badge variant="outline" className="text-muted-foreground">
                              {t("status.inactive")}
                            </Badge>
                          )}
                        </TableCell>
                        <TableCell>
                          {canManage ? (
                            <DropdownMenu>
                              <DropdownMenuTrigger asChild>
                                <Button variant="ghost" size="icon" aria-label={t("actionsFor", { name: localName(team, locale) })}>
                                  <MoreHorizontal aria-hidden />
                                </Button>
                              </DropdownMenuTrigger>
                              <DropdownMenuContent align="end">
                                <DropdownMenuItem
                                  onSelect={() => {
                                    setEditing(team);
                                    setFormOpen(true);
                                  }}
                                >
                                  <Pencil aria-hidden />
                                  {common("edit")}
                                </DropdownMenuItem>
                                <DropdownMenuSeparator />
                                <DropdownMenuItem
                                  destructive
                                  disabled={team.member_count > 0}
                                  onSelect={() => setDeleting(team)}
                                  className="flex-col items-start gap-0.5"
                                >
                                  <span className="flex items-center gap-2">
                                    <Trash2 aria-hidden />
                                    {common("delete")}
                                  </span>
                                  {team.member_count > 0 ? (
                                    <span className="text-xs text-muted-foreground">{t("deleteBlocked")}</span>
                                  ) : null}
                                </DropdownMenuItem>
                              </DropdownMenuContent>
                            </DropdownMenu>
                          ) : null}
                        </TableCell>
                      </TableRow>
                    ))}
              </TableBody>
            </Table>
            {data ? (
              <Pagination page={data.page} pages={data.pages} total={data.total} size={data.size} onPageChange={(p) => update({ page: p })} />
            ) : null}
          </div>
        )}
      </Card>

      {canManage ? (
        <>
          <TeamFormDialog open={formOpen} onOpenChange={setFormOpen} team={editing} />
          <ConfirmDialog
            open={deleting !== null}
            onOpenChange={(open) => !open && setDeleting(null)}
            title={t("deleteTitle", { name: deleting ? localName(deleting, locale) : "" })}
            description={<p>{t("deleteBody")}</p>}
            confirmLabel={t("deleteConfirm")}
            pending={remove.isPending}
            onConfirm={() => {
              if (!deleting) return;
              remove.mutate(deleting.id, {
                onSuccess: () => {
                  toast.success(t("deleted", { name: localName(deleting, locale) }));
                  setDeleting(null);
                },
                onError: (error) => toast.error(errorText(error)),
              });
            }}
          />
        </>
      ) : null}
    </>
  );
}
