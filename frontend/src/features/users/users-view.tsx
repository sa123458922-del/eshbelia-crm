"use client";

import {
  History,
  KeyRound,
  MoreHorizontal,
  Pencil,
  Search,
  SearchX,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useMemo, useState } from "react";

import { EmptyState, ErrorState, PageHeader, Pagination } from "@/components/page";
import { SortHeader } from "@/components/sort-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useCan, useSession } from "@/features/auth/use-session";
import { displayName, initials, localName } from "@/features/shell/app-shell";
import { Link, type Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { ROLES, type Role, type UserOut } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { useDebouncedValue, useListParams } from "@/lib/use-list-params";

import { useTeams, useUsers } from "./api";
import { DeleteUserDialog, ResetPasswordDialog, UserFormDialog } from "./user-dialogs";

const PAGE_SIZE = 20;
const FILTERS = ["q", "role", "team_id", "is_active", "sort"] as const;

export function UsersView() {
  const t = useTranslations("users");
  const common = useTranslations("common");
  const roles = useTranslations("roles");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const { user: me } = useSession();
  const canManage = can("users:manage");
  const canAudit = can("audit:read");

  const { values, page, update, clear, active } = useListParams(FILTERS);
  const [search, setSearch] = useState(values.q);
  const debounced = useDebouncedValue(search);
  useEffect(() => {
    if (debounced !== values.q) update({ q: debounced });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- react to typing only
  }, [debounced]);

  const sort = values.sort || "full_name_ar";
  const query = useUsers({
    q: values.q,
    role: values.role as Role | "",
    team_id: values.team_id,
    is_active: values.is_active as "true" | "false" | "",
    sort,
    page,
    size: PAGE_SIZE,
  });
  const teamsQuery = useTeams({ size: 100 }, can("teams:read"));
  const teams = useMemo(() => teamsQuery.data?.items ?? [], [teamsQuery.data]);
  const teamName = useMemo(() => new Map(teams.map((team) => [team.id, localName(team, locale)])), [teams, locale]);

  const [editing, setEditing] = useState<UserOut | null>(null);
  const [formOpen, setFormOpen] = useState(false);
  const [resetting, setResetting] = useState<UserOut | null>(null);
  const [deleting, setDeleting] = useState<UserOut | null>(null);

  const openCreate = () => {
    setEditing(null);
    setFormOpen(true);
  };
  const openEdit = (user: UserOut) => {
    setEditing(user);
    setFormOpen(true);
  };

  const data = query.data;

  return (
    <>
      <PageHeader
        title={t("title")}
        description={t("description")}
        actions={
          canManage ? (
            <Button onClick={openCreate}>
              <UserPlus aria-hidden />
              {t("add")}
            </Button>
          ) : null
        }
      />

      <Card className="overflow-hidden">
        <div className="flex flex-col gap-3 border-b p-4 lg:flex-row lg:items-center">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
            <Input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder={t("searchPlaceholder")}
              aria-label={t("searchLabel")}
              className="ps-9"
            />
          </div>
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 lg:flex">
            <Select
              aria-label={t("fields.role")}
              value={values.role}
              onChange={(e) => update({ role: e.target.value })}
              className="lg:w-40"
            >
              <option value="">{t("allRoles")}</option>
              {ROLES.map((r) => (
                <option key={r} value={r}>
                  {roles(r)}
                </option>
              ))}
            </Select>
            <Select
              aria-label={t("fields.team")}
              value={values.team_id}
              onChange={(e) => update({ team_id: e.target.value })}
              className="lg:w-44"
              disabled={!can("teams:read")}
            >
              <option value="">{t("allTeams")}</option>
              {teams.map((team) => (
                <option key={team.id} value={team.id}>
                  {localName(team, locale)}
                </option>
              ))}
            </Select>
            <Select
              aria-label={t("fields.status")}
              value={values.is_active}
              onChange={(e) => update({ is_active: e.target.value })}
              className="lg:w-36"
            >
              <option value="">{t("allStatuses")}</option>
              <option value="true">{t("status.active")}</option>
              <option value="false">{t("status.inactive")}</option>
            </Select>
          </div>
        </div>

        {query.isError ? (
          <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
        ) : data && data.total === 0 ? (
          active ? (
            <EmptyState
              icon={SearchX}
              title={t("noMatches")}
              description={t("noMatchesHint")}
              action={
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => {
                    setSearch("");
                    clear();
                  }}
                >
                  {common("clearFilters")}
                </Button>
              }
            />
          ) : (
            <EmptyState
              icon={Users}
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
                  <SortHeader field="full_name_ar" sort={sort} onSort={(s) => update({ sort: s })}>
                    {t("fields.name")}
                  </SortHeader>
                  <TableHead>{t("fields.contact")}</TableHead>
                  <SortHeader field="role" sort={sort} onSort={(s) => update({ sort: s })}>
                    {t("fields.role")}
                  </SortHeader>
                  <TableHead>{t("fields.team")}</TableHead>
                  <TableHead>{t("fields.status")}</TableHead>
                  <SortHeader field="last_login_at" sort={sort} onSort={(s) => update({ sort: s })}>
                    {t("fields.lastLogin")}
                  </SortHeader>
                  <TableHead className="w-12">
                    <span className="sr-only">{common("actions")}</span>
                  </TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {!data
                  ? Array.from({ length: 6 }, (_, i) => (
                      <TableRow key={i}>
                        <TableCell colSpan={7}>
                          <Skeleton className="h-9 w-full" />
                        </TableCell>
                      </TableRow>
                    ))
                  : data.items.map((user) => {
                      const isSelf = user.id === me?.id;
                      const name = displayName(user, locale);
                      // The other-language name, when there is one, as a secondary line.
                      const altName = locale === "en" ? user.full_name_ar : user.full_name_en;
                      const altLang = locale === "en" ? "ar" : "en";
                      return (
                        <TableRow key={user.id}>
                          <TableCell>
                            <div className="flex items-center gap-3">
                              <span className="grid size-9 shrink-0 place-items-center rounded-full bg-muted text-sm font-semibold text-muted-foreground" aria-hidden>
                                {initials(name)}
                              </span>
                              <div className="min-w-0">
                                <p className="flex items-center gap-2 font-medium">
                                  <span className="truncate">{name}</span>
                                  {isSelf ? <Badge variant="outline">{t("you")}</Badge> : null}
                                </p>
                                {altName && altName !== name ? (
                                  <p
                                    className="truncate text-xs text-muted-foreground"
                                    dir={altLang === "ar" ? "rtl" : "ltr"}
                                    lang={altLang}
                                  >
                                    {altName}
                                  </p>
                                ) : null}
                              </div>
                            </div>
                          </TableCell>
                          <TableCell>
                            <p dir="ltr" className="text-start">
                              {user.email}
                            </p>
                            {user.phone_e164 ? (
                              <p dir="ltr" className="text-start text-xs text-muted-foreground">
                                {user.phone_e164}
                              </p>
                            ) : null}
                          </TableCell>
                          <TableCell>
                            <Badge variant="secondary">{roles(user.role)}</Badge>
                          </TableCell>
                          <TableCell className="whitespace-nowrap">
                            {user.team_id ? teamName.get(user.team_id) ?? "…" : <span className="text-muted-foreground">—</span>}
                          </TableCell>
                          <TableCell>
                            <div className="flex flex-wrap gap-1.5">
                              {user.is_active ? (
                                <Badge variant="success">{t("status.active")}</Badge>
                              ) : (
                                <Badge variant="outline" className="text-muted-foreground">
                                  {t("status.inactive")}
                                </Badge>
                              )}
                              {user.must_change_password ? (
                                <Badge variant="warning">{t("status.tempPassword")}</Badge>
                              ) : null}
                            </div>
                          </TableCell>
                          <TableCell className="whitespace-nowrap text-muted-foreground">
                            {user.last_login_at ? formatDateTime(user.last_login_at, locale) : t("neverSignedIn")}
                          </TableCell>
                          <TableCell>
                            {canManage || canAudit ? (
                              <DropdownMenu>
                                <DropdownMenuTrigger asChild>
                                  <Button variant="ghost" size="icon" aria-label={t("actionsFor", { name })}>
                                    <MoreHorizontal aria-hidden />
                                  </Button>
                                </DropdownMenuTrigger>
                                <DropdownMenuContent align="end">
                                  {canManage ? (
                                    <>
                                      <DropdownMenuItem onSelect={() => openEdit(user)}>
                                        <Pencil aria-hidden />
                                        {common("edit")}
                                      </DropdownMenuItem>
                                      <DropdownMenuItem onSelect={() => setResetting(user)}>
                                        <KeyRound aria-hidden />
                                        {t("resetPassword")}
                                      </DropdownMenuItem>
                                    </>
                                  ) : null}
                                  {canAudit ? (
                                    <DropdownMenuItem asChild>
                                      <Link href={`/audit?entity_type=users&entity_id=${user.id}`}>
                                        <History aria-hidden />
                                        {t("history")}
                                      </Link>
                                    </DropdownMenuItem>
                                  ) : null}
                                  {canManage && !isSelf ? (
                                    <>
                                      <DropdownMenuSeparator />
                                      <DropdownMenuItem destructive onSelect={() => setDeleting(user)}>
                                        <Trash2 aria-hidden />
                                        {common("delete")}
                                      </DropdownMenuItem>
                                    </>
                                  ) : null}
                                </DropdownMenuContent>
                              </DropdownMenu>
                            ) : null}
                          </TableCell>
                        </TableRow>
                      );
                    })}
              </TableBody>
            </Table>
            {data ? (
              <Pagination
                page={data.page}
                pages={data.pages}
                total={data.total}
                size={data.size}
                onPageChange={(p) => update({ page: p })}
              />
            ) : null}
          </div>
        )}
      </Card>

      {canManage && me ? (
        <>
          <UserFormDialog open={formOpen} onOpenChange={setFormOpen} user={editing} teams={teams} selfId={me.id} />
          <ResetPasswordDialog user={resetting} onOpenChange={(open) => !open && setResetting(null)} />
          <DeleteUserDialog user={deleting} onOpenChange={(open) => !open && setDeleting(null)} />
        </>
      ) : null}
    </>
  );
}
