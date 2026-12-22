"use client";

import { Check, Copy, KeyRound, MoreHorizontal, Plus, ShieldCheck, Trash2, XCircle } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useEffect, useState } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { EmptyState, ErrorState, PageHeader } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select, inputClassName } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useProjects } from "@/features/inventory/api";
import { useApiClients, useCreateApiClient, useRevokeApiClient, useSaveSetting, useSetting, type LeadRoutingValue } from "@/features/leads/api";
import { localName } from "@/features/shell/app-shell";
import { useTeams } from "@/features/users/api";
import type { Locale } from "@/i18n/routing";
import { useErrorText } from "@/lib/api/errors";
import { LEAD_SOURCES, type ApiClientCreated, type ApiClientOut, type LeadSource } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { cn } from "@/lib/utils";

function CopyField({ label, value }: { label: string; value: string }) {
  const t = useTranslations("leads.capture");
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(value);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <Field label={label}>
      {(c) => (
        <div className="flex gap-2">
          <Input {...c} value={value} readOnly dir="ltr" className="font-mono text-xs" onFocus={(e) => e.target.select()} />
          <Button type="button" variant="outline" size="icon" onClick={() => void copy()} aria-label={t("copy", { what: label })}>
            {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
          </Button>
        </div>
      )}
    </Field>
  );
}

function NewKeyDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("leads");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const create = useCreateApiClient();
  const [name, setName] = useState("");
  const [source, setSource] = useState<LeadSource>("website");
  const [signed, setSigned] = useState(false);
  const [notes, setNotes] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<ApiClientCreated | null>(null);

  useEffect(() => {
    if (!open) return;
    setName("");
    setSource("website");
    setSigned(false);
    setNotes("");
    setError(null);
    setCreated(null);
  }, [open]);

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (name.trim().length < 2) return setError(t("capture.nameRequired"));
    try {
      setCreated(await create.mutateAsync({ name: name.trim(), default_source: source, signed, notes: notes.trim() || null }));
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !create.isPending && onOpenChange(next)}>
      <DialogContent className="sm:max-w-lg">
        {created ? (
          <>
            <DialogHeader>
              <DialogTitle>{t("capture.keyCreated", { name: created.client.name })}</DialogTitle>
              <DialogDescription>{t("capture.keyOnce")}</DialogDescription>
            </DialogHeader>
            <div className="space-y-4">
              <CopyField label={t("capture.apiKey")} value={created.api_key} />
              {created.hmac_secret ? <CopyField label={t("capture.secret")} value={created.hmac_secret} /> : null}
            </div>
            <DialogFooter>
              <Button onClick={() => onOpenChange(false)}>{t("capture.savedIt")}</Button>
            </DialogFooter>
          </>
        ) : (
          <>
            <DialogHeader>
              <DialogTitle>{t("capture.newKey")}</DialogTitle>
              <DialogDescription>{t("capture.newKeyHint")}</DialogDescription>
            </DialogHeader>
            <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
              <Field label={t("capture.keyName")} hint={t("capture.keyNameHint")} error={error ?? undefined}>
                {(c) => <Input {...c} value={name} onChange={(e) => { setName(e.target.value); setError(null); }} maxLength={100} autoFocus />}
              </Field>
              <Field label={t("capture.defaultSource")} hint={t("capture.defaultSourceHint")}>
                {(c) => (
                  <Select {...c} value={source} onChange={(e) => setSource(e.target.value as LeadSource)}>
                    {LEAD_SOURCES.map((s) => <option key={s} value={s}>{t(`source.${s}`)}</option>)}
                  </Select>
                )}
              </Field>
              <CheckboxField label={t("capture.signed")} hint={t("capture.signedHint")} checked={signed} onChange={(e) => setSigned(e.target.checked)} />
              <Field label={t("fields.notes")} optional={common("optional")}>
                {(c) => <textarea {...c} value={notes} onChange={(e) => setNotes(e.target.value)} rows={2} className={cn(inputClassName, "h-auto py-2")} />}
              </Field>
              <DialogFooter>
                <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={create.isPending}>{common("cancel")}</Button>
                <SubmitButton pending={create.isPending}>{t("capture.createKey")}</SubmitButton>
              </DialogFooter>
            </form>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}

function KeysCard() {
  const t = useTranslations("leads");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const query = useApiClients();
  const revoke = useRevokeApiClient();
  const [creating, setCreating] = useState(false);
  const [pending, setPending] = useState<{ client: ApiClientOut; remove: boolean } | null>(null);

  const onConfirm = async () => {
    if (!pending) return;
    try {
      await revoke.mutateAsync({ id: pending.client.id, remove: pending.remove });
      toast.success(t(pending.remove ? "capture.deleted" : "capture.revoked", { name: pending.client.name }));
    } catch (error) {
      toast.error(errorText(error));
    }
    setPending(null);
  };

  return (
    <Card className="overflow-hidden">
      <div className="flex items-center justify-between gap-3 border-b p-4">
        <div>
          <h2 className="font-semibold">{t("capture.keys")}</h2>
          <p className="text-sm text-muted-foreground">{t("capture.keysHint")}</p>
        </div>
        <Button onClick={() => setCreating(true)}><Plus aria-hidden />{t("capture.newKey")}</Button>
      </div>
      {query.isError ? (
        <ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} />
      ) : query.data && query.data.length === 0 ? (
        <EmptyState icon={KeyRound} title={t("capture.noKeys")} description={t("capture.noKeysHint")} />
      ) : (
        <div className="overflow-x-auto">
          <Table>
            <TableHeader>
              <TableRow className="hover:bg-transparent">
                <TableHead>{t("capture.keyName")}</TableHead>
                <TableHead>{t("capture.prefix")}</TableHead>
                <TableHead>{t("capture.defaultSource")}</TableHead>
                <TableHead>{t("capture.lastUsed")}</TableHead>
                <TableHead>{t("capture.status")}</TableHead>
                <TableHead className="w-12"><span className="sr-only">{common("actions")}</span></TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {!query.data
                ? <TableRow><TableCell colSpan={6}><Skeleton className="h-9 w-full" /></TableCell></TableRow>
                : query.data.map((c) => (
                    <TableRow key={c.id}>
                      <TableCell>
                        <p className="font-medium">{c.name}</p>
                        {c.notes ? <p className="line-clamp-1 text-xs text-muted-foreground">{c.notes}</p> : null}
                      </TableCell>
                      <TableCell><code dir="ltr" className="rounded bg-muted px-1.5 py-0.5 text-xs">esk_{c.key_prefix}_…</code></TableCell>
                      <TableCell className="text-sm">{t(`source.${c.default_source}`)}</TableCell>
                      <TableCell className="whitespace-nowrap text-sm text-muted-foreground">{c.last_used_at ? formatDateTime(c.last_used_at, locale) : t("capture.never")}</TableCell>
                      <TableCell>
                        <div className="flex flex-wrap gap-1.5">
                          {c.revoked_at ? <Badge variant="destructive">{t("capture.revokedBadge")}</Badge> : <Badge variant="success">{t("capture.active")}</Badge>}
                          {c.signed ? <Badge variant="outline"><ShieldCheck className="size-3" aria-hidden />{t("capture.signedBadge")}</Badge> : null}
                        </div>
                      </TableCell>
                      <TableCell>
                        <DropdownMenu>
                          <DropdownMenuTrigger asChild>
                            <Button variant="ghost" size="icon" aria-label={t("capture.actions", { name: c.name })}><MoreHorizontal aria-hidden /></Button>
                          </DropdownMenuTrigger>
                          <DropdownMenuContent align="end">
                            {c.revoked_at ? (
                              <DropdownMenuItem onSelect={() => setPending({ client: c, remove: true })} className="text-destructive focus:text-destructive"><Trash2 aria-hidden />{common("delete")}</DropdownMenuItem>
                            ) : (
                              <DropdownMenuItem onSelect={() => setPending({ client: c, remove: false })} className="text-destructive focus:text-destructive"><XCircle aria-hidden />{t("capture.revoke")}</DropdownMenuItem>
                            )}
                          </DropdownMenuContent>
                        </DropdownMenu>
                      </TableCell>
                    </TableRow>
                  ))}
            </TableBody>
          </Table>
        </div>
      )}
      <NewKeyDialog open={creating} onOpenChange={setCreating} />
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(open) => !open && setPending(null)}
        title={pending ? t(pending.remove ? "capture.deleteTitle" : "capture.revokeTitle", { name: pending.client.name }) : ""}
        description={pending?.remove ? t("capture.deleteDescription") : t("capture.revokeDescription")}
        confirmLabel={pending?.remove ? common("delete") : t("capture.revoke")}
        pending={revoke.isPending}
        onConfirm={() => void onConfirm()}
      />
    </Card>
  );
}

function RoutingCard() {
  const t = useTranslations("leads.capture");
  const locale = useLocale();
  const errorText = useErrorText();
  const setting = useSetting<LeadRoutingValue>("lead_routing");
  const save = useSaveSetting<LeadRoutingValue>("lead_routing");
  const teams = useTeams({ size: 100 });
  const projects = useProjects({ size: 100, sort: "name_ar" });
  const [value, setValue] = useState<LeadRoutingValue | null>(null);
  useEffect(() => {
    if (setting.data) setValue(setting.data.value);
  }, [setting.data]);

  if (setting.isError) return <Card><ErrorState message={errorText(setting.error)} onRetry={() => void setting.refetch()} /></Card>;
  if (!value) return <Skeleton className="h-64 w-full" />;
  const dirty = JSON.stringify(value) !== JSON.stringify(setting.data?.value);
  const teamOptions = teams.data?.items ?? [];

  const onSave = async () => {
    try {
      await save.mutateAsync(value);
      toast.success(t("routingSaved"));
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <Card className="p-5">
      <h2 className="font-semibold">{t("routing")}</h2>
      <p className="mb-4 text-sm text-muted-foreground">{t("routingHint")}</p>
      <div className="space-y-4">
        <CheckboxField label={t("autoAssign")} hint={t("autoAssignHint")} checked={value.auto_assign} onChange={(e) => setValue({ ...value, auto_assign: e.target.checked })} />
        <Field label={t("defaultTeam")} hint={t("defaultTeamHint")}>
          {(c) => (
            <Select {...c} value={value.default_team_id ?? ""} onChange={(e) => setValue({ ...value, default_team_id: e.target.value || null })}>
              <option value="">{t("noTeam")}</option>
              {teamOptions.map((team) => <option key={team.id} value={team.id}>{localName(team, locale)}</option>)}
            </Select>
          )}
        </Field>
        <div className="space-y-2">
          <p className="text-sm font-medium">{t("projectTeams")}</p>
          <ul className="divide-y rounded-md border">
            {projects.data?.items.map((p) => (
              <li key={p.id} className="flex flex-col gap-2 p-3 sm:flex-row sm:items-center sm:justify-between">
                <span className="text-sm">{localName(p, locale)}</span>
                <Select
                  value={value.project_teams[p.id] ?? ""}
                  onChange={(e) => {
                    const next = { ...value.project_teams };
                    if (e.target.value) next[p.id] = e.target.value;
                    else delete next[p.id];
                    setValue({ ...value, project_teams: next });
                  }}
                  aria-label={t("projectTeamFor", { project: localName(p, locale) })}
                  className="sm:w-56"
                >
                  <option value="">{t("useDefault")}</option>
                  {teamOptions.map((team) => <option key={team.id} value={team.id}>{localName(team, locale)}</option>)}
                </Select>
              </li>
            ))}
          </ul>
        </div>
        <div className="flex justify-end gap-2">
          {dirty ? <Button variant="outline" onClick={() => setting.data && setValue(setting.data.value)}>{t("discard")}</Button> : null}
          <Button onClick={() => void onSave()} disabled={!dirty || save.isPending}>{t("saveRouting")}</Button>
        </div>
      </div>
    </Card>
  );
}

function GuideCard() {
  const t = useTranslations("leads.capture");
  const [origin, setOrigin] = useState("");
  useEffect(() => setOrigin(window.location.origin), []);
  const example = `curl -X POST ${origin}/api/v1/public/leads \\
  -H "X-API-Key: esk_…" \\
  -H "Content-Type: application/json" \\
  -d '{"name": "…", "phone": "01012345678",
       "project_code": "ESH-D7", "budget_max": 2000000,
       "external_ref": "form-123", "message": "…"}'`;
  return (
    <Card className="p-5">
      <h2 className="font-semibold">{t("guide")}</h2>
      <p className="mb-3 text-sm text-muted-foreground">{t("guideHint")}</p>
      <pre dir="ltr" className="overflow-x-auto rounded-md bg-muted p-3 text-start text-xs leading-relaxed"><code>{example}</code></pre>
      <ul className="mt-3 list-disc space-y-1 ps-5 text-sm text-muted-foreground">
        <li>{t("guideIdempotent")}</li>
        <li>{t("guideReinquiry")}</li>
        <li>{t("guideSigned")}</li>
        <li>{t("guideRate")}</li>
      </ul>
    </Card>
  );
}

export function CaptureView() {
  const t = useTranslations("leads.capture");
  return (
    <>
      <PageHeader title={t("title")} description={t("description")} />
      <div className="grid gap-4 xl:grid-cols-5">
        <div className="min-w-0 space-y-4 xl:col-span-3">
          <KeysCard />
          <GuideCard />
        </div>
        <div className="xl:col-span-2"><RoutingCard /></div>
      </div>
    </>
  );
}
