"use client";

import { ArrowLeft, ArrowLeftRight, ArrowRight, Combine, Loader2, MoreHorizontal, Pencil, Phone as PhoneIcon, Plus, Search, Star, Trash2, Users } from "lucide-react";
import { useLocale, useTranslations } from "next-intl";
import { useState, type ReactNode } from "react";
import { toast } from "sonner";

import { ConfirmDialog } from "@/components/confirm-dialog";
import { ErrorState } from "@/components/page";
import { SubmitButton } from "@/components/submit-button";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { CheckboxField, Field } from "@/components/ui/field";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useCan } from "@/features/auth/use-session";
import { ContactDialog } from "@/features/contacts/contact-dialog";
import { PhoneMatches, isBlocking, usePhoneMatches, type ShareChoice } from "@/features/contacts/phone-matches";
import { useAddPhone, useContact, useContacts, useDeleteContact, useMergeContacts, useRemovePhone, useSharePhone, useUpdatePhone } from "@/features/leads/api";
import { LeadDialog } from "@/features/leads/lead-dialog";
import { Phone, StageBadge, TemperatureBadge, contactName, formatPhone, toWestern } from "@/features/leads/ui";
import { ActivityComposer } from "@/features/pipeline/activity-composer";
import { Timeline } from "@/features/pipeline/timeline";
import { localName } from "@/features/shell/app-shell";
import { Link, useRouter, type Locale } from "@/i18n/routing";
import { ApiError } from "@/lib/api/client";
import { useErrorText } from "@/lib/api/errors";
import { PHONE_KINDS, type ContactDetail, type PhoneKind, type PhoneOut } from "@/lib/api/types";
import { formatDate, formatDateTime, formatEGP } from "@/lib/format";
import { useDebouncedValue } from "@/lib/use-list-params";
import { cn } from "@/lib/utils";

const DASH = <span className="text-muted-foreground">—</span>;

function Fact({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-2 text-sm">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="text-end font-medium">{children}</dd>
    </div>
  );
}

function AddPhoneDialog({ contact, open, onOpenChange }: { contact: ContactDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("contacts");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const can = useCan();
  const add = useAddPhone();
  const [phone, setPhone] = useState("");
  const [kind, setKind] = useState<PhoneKind>("mobile");
  const [primary, setPrimary] = useState(false);
  const [choice, setChoice] = useState<ShareChoice>({ share: false, reason: "" });
  const [error, setError] = useState<string | null>(null);
  const check = usePhoneMatches(phone);
  const own = check.matches?.some((m) => m.contact_id === contact.id);

  const reset = (next: boolean) => {
    if (!next) {
      setPhone("");
      setKind("mobile");
      setPrimary(false);
      setChoice({ share: false, reason: "" });
      setError(null);
    }
    onOpenChange(next);
  };

  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if ((toWestern(phone).match(/\d/g)?.length ?? 0) < 9) return setError(t("validation.phone"));
    if (own) return setError(errorText(new ApiError({ type: "", title: "", status: 409, code: "PHONE_DUPLICATED" })));
    if (isBlocking(check.matches, choice)) return setError(t("validation.phoneTaken"));
    try {
      await add.mutateAsync({ contactId: contact.id, phone: toWestern(phone), kind, is_primary: primary, share_reason: choice.share ? choice.reason.trim() : null });
      toast.success(t("phones.added"));
      reset(false);
    } catch (err) {
      setError(errorText(err));
    }
  };

  return (
    <Dialog open={open} onOpenChange={(next) => !add.isPending && reset(next)}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("phones.add")}</DialogTitle>
          <DialogDescription>{t("phones.addHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-[1fr_9rem]">
            <Field label={t("fields.phone")} hint={t("hints.phone")} error={error ?? undefined}>
              {(c) => <Input {...c} value={phone} onChange={(e) => { setPhone(e.target.value); setError(null); }} type="tel" inputMode="tel" dir="ltr" className="text-start" autoComplete="off" autoFocus />}
            </Field>
            <Field label={t("fields.phoneKind")}>
              {(c) => <Select {...c} value={kind} onChange={(e) => setKind(e.target.value as PhoneKind)}>{PHONE_KINDS.map((k) => <option key={k} value={k}>{t(`phoneKind.${k}`)}</option>)}</Select>}
            </Field>
          </div>
          {own ? null : <PhoneMatches check={check} canShare={can("contacts:share_phone")} choice={choice} onChoice={setChoice} />}
          <CheckboxField label={t("phones.makePrimary")} checked={primary} onChange={(e) => setPrimary(e.target.checked)} />
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => reset(false)} disabled={add.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={add.isPending}>{t("phones.add")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ShareDialog({ phone, onClose }: { phone: PhoneOut | null; onClose: () => void }) {
  const t = useTranslations("contacts");
  const common = useTranslations("common");
  const errorText = useErrorText();
  const share = useSharePhone();
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const close = () => {
    setReason("");
    setError(null);
    onClose();
  };
  const onSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!phone) return;
    if (reason.trim().length < 5) return setError(t("validation.reason"));
    try {
      await share.mutateAsync({ phone: phone.phone_e164, reason: reason.trim() });
      toast.success(t("phones.sharedDone", { phone: formatPhone(phone.phone_e164) }));
      close();
    } catch (err) {
      setError(errorText(err));
    }
  };
  return (
    <Dialog open={phone !== null} onOpenChange={(next) => !next && !share.isPending && close()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t("phones.shareTitle", { phone: formatPhone(phone?.phone_e164) })}</DialogTitle>
          <DialogDescription>{t("phones.shareHint")}</DialogDescription>
        </DialogHeader>
        <form onSubmit={(e) => void onSubmit(e)} noValidate className="space-y-4">
          <Field label={t("duplicates.reason")} hint={t("duplicates.reasonHint")} error={error ?? undefined}>
            {(c) => <Input {...c} value={reason} onChange={(e) => { setReason(e.target.value); setError(null); }} maxLength={300} autoFocus />}
          </Field>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={close} disabled={share.isPending}>{common("cancel")}</Button>
            <SubmitButton pending={share.isPending}>{t("phones.share")}</SubmitButton>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function PhonesCard({ contact }: { contact: ContactDetail }) {
  const t = useTranslations("contacts");
  const errorText = useErrorText();
  const can = useCan();
  const canManage = can("contacts:manage");
  const canShare = can("contacts:share_phone");
  const update = useUpdatePhone();
  const remove = useRemovePhone();
  const share = useSharePhone();
  const [adding, setAdding] = useState(false);
  const [sharing, setSharing] = useState<PhoneOut | null>(null);
  const [removing, setRemoving] = useState<PhoneOut | null>(null);

  const run = async (action: () => Promise<unknown>, done: string) => {
    try {
      await action();
      toast.success(done);
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  return (
    <Card className="p-5">
      <div className="mb-3 flex items-center justify-between gap-2">
        <h2 className="font-semibold">{t("phones.title")}</h2>
        {canManage ? <Button variant="outline" size="sm" onClick={() => setAdding(true)}><Plus aria-hidden />{t("phones.add")}</Button> : null}
      </div>
      <ul className="divide-y">
        {contact.phones.map((p) => (
          <li key={p.id} className="flex items-center justify-between gap-3 py-2.5">
            <div className="min-w-0 space-y-1">
              <a href={`tel:${p.phone_e164}`} className="flex items-center gap-2 font-medium text-primary underline-offset-4 hover:underline">
                <PhoneIcon className="size-4 text-muted-foreground" aria-hidden />
                <Phone value={p.phone_e164} />
              </a>
              <div className="flex flex-wrap gap-1.5">
                <Badge variant="outline">{t(`phoneKind.${p.kind}`)}</Badge>
                {p.is_primary ? <Badge variant="secondary">{t("phones.primary")}</Badge> : null}
                {p.is_shared ? <Badge variant="warning"><Users className="size-3" aria-hidden />{t("phones.shared")}</Badge> : null}
              </div>
            </div>
            {canManage ? (
              <DropdownMenu>
                <DropdownMenuTrigger asChild>
                  <Button variant="ghost" size="icon" aria-label={t("phones.actions", { phone: formatPhone(p.phone_e164) })}><MoreHorizontal aria-hidden /></Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  {!p.is_primary ? (
                    <DropdownMenuItem onSelect={() => void run(() => update.mutateAsync({ contactId: contact.id, phoneId: p.id, is_primary: true }), t("phones.primaryDone"))}>
                      <Star aria-hidden />{t("phones.makePrimary")}
                    </DropdownMenuItem>
                  ) : null}
                  {PHONE_KINDS.filter((k) => k !== p.kind).map((k) => (
                    <DropdownMenuItem key={k} onSelect={() => void run(() => update.mutateAsync({ contactId: contact.id, phoneId: p.id, kind: k }), t("phones.kindDone"))}>
                      <PhoneIcon aria-hidden />{t("phones.setKind", { kind: t(`phoneKind.${k}`) })}
                    </DropdownMenuItem>
                  ))}
                  {canShare ? (
                    p.is_shared ? (
                      <DropdownMenuItem onSelect={() => void run(() => share.mutateAsync({ phone: p.phone_e164, reason: null }), t("phones.unsharedDone"))}>
                        <Users aria-hidden />{t("phones.unshare")}
                      </DropdownMenuItem>
                    ) : (
                      <DropdownMenuItem onSelect={() => setSharing(p)}><Users aria-hidden />{t("phones.share")}</DropdownMenuItem>
                    )
                  ) : null}
                  <DropdownMenuSeparator />
                  <DropdownMenuItem disabled={contact.phones.length === 1} onSelect={() => setRemoving(p)} className="text-destructive focus:text-destructive">
                    <Trash2 aria-hidden />{t("phones.remove")}
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            ) : null}
          </li>
        ))}
      </ul>
      <AddPhoneDialog contact={contact} open={adding} onOpenChange={setAdding} />
      <ShareDialog phone={sharing} onClose={() => setSharing(null)} />
      <ConfirmDialog
        open={removing !== null}
        onOpenChange={(open) => !open && setRemoving(null)}
        title={t("phones.removeTitle", { phone: formatPhone(removing?.phone_e164) })}
        description={t("phones.removeDescription")}
        confirmLabel={t("phones.remove")}
        pending={remove.isPending}
        onConfirm={() => {
          if (!removing) return;
          void run(() => remove.mutateAsync({ contactId: contact.id, phoneId: removing.id }), t("phones.removed")).then(() => setRemoving(null));
        }}
      />
    </Card>
  );
}

/**
 * Merge this contact with a duplicate. Either record can be the one kept: a "needs review"
 * contact (from a web form on a shared number) is usually the one to fold into the other.
 */
function MergeDialog({ current, open, onOpenChange }: { current: ContactDetail; open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useTranslations("contacts");
  const common = useTranslations("common");
  const locale = useLocale();
  const errorText = useErrorText();
  const merge = useMergeContacts();
  const router = useRouter();
  const [keepCurrent, setKeepCurrent] = useState(!current.needs_review);
  const [search, setSearch] = useState("");
  const q = useDebouncedValue(search);
  const [sourceId, setSourceId] = useState<string | null>(null);
  const results = useContacts({ q, size: 8 }, open && q.trim().length >= 2);
  const other = useContact(sourceId);
  const close = () => {
    setSearch("");
    setSourceId(null);
    onOpenChange(false);
  };

  const [target, source]: [ContactDetail, ContactDetail | null] = other.data ? (keepCurrent ? [current, other.data] : [other.data, current]) : [current, null];
  const onMerge = async () => {
    if (!source) return;
    try {
      const result = await merge.mutateAsync({ targetId: target.id, source_contact_id: source.id, source_version: source.version, target_version: target.version });
      const moved = result.moved as Record<string, number>;
      toast.success(t("merge.done", { name: contactName(source, locale), leads: moved.leads ?? 0, phones: moved.phones ?? 0 }));
      close();
      if (target.id !== current.id) router.push(`/contacts/${target.id}`);
    } catch (error) {
      toast.error(errorText(error));
    }
  };

  const candidates = results.data?.items.filter((c) => c.id !== current.id) ?? [];
  return (
    <Dialog open={open} onOpenChange={(next) => !next && !merge.isPending && close()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>{t("merge.title", { name: contactName(current, locale) })}</DialogTitle>
          <DialogDescription>{t("merge.description")}</DialogDescription>
        </DialogHeader>
        {!sourceId ? (
          <div className="space-y-3">
            <div className="relative">
              <Search className="pointer-events-none absolute start-3 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input type="search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder={t("merge.searchPlaceholder")} aria-label={t("merge.searchPlaceholder")} className="ps-9" autoFocus />
            </div>
            <ul className="max-h-72 divide-y overflow-y-auto rounded-md border empty:hidden">
              {candidates.map((c) => (
                <li key={c.id}>
                  <button type="button" onClick={() => setSourceId(c.id)} className="flex w-full items-center justify-between gap-3 px-3 py-2.5 text-start text-sm hover:bg-muted focus-visible:bg-muted focus-visible:outline-none">
                    <span className="font-medium">{contactName(c, locale)}</span>
                    <Phone value={c.primary_phone} className="text-muted-foreground" />
                  </button>
                </li>
              ))}
            </ul>
            {q.trim().length >= 2 && results.data && candidates.length === 0 ? <p className="text-sm text-muted-foreground">{t("noMatches")}</p> : null}
          </div>
        ) : !source ? (
          <Skeleton className="h-32 w-full" />
        ) : (
          <div className="space-y-3 text-sm">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="rounded-lg border border-destructive/30 bg-destructive/5 p-3">
                <p className="text-xs text-muted-foreground">{t("merge.from")}</p>
                <p className="font-medium">{contactName(source, locale)}</p>
                <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-muted-foreground">{source.phones.map((p) => <Phone key={p.id} value={p.phone_e164} />)}</p>
              </div>
              <div className="rounded-lg border border-success/30 bg-success/5 p-3">
                <p className="text-xs text-muted-foreground">{t("merge.into")}</p>
                <p className="font-medium">{contactName(target, locale)}</p>
                <p className="mt-1 flex flex-wrap gap-x-2 text-xs text-muted-foreground">{target.phones.map((p) => <Phone key={p.id} value={p.phone_e164} />)}</p>
              </div>
            </div>
            <Button type="button" variant="ghost" size="sm" onClick={() => setKeepCurrent(!keepCurrent)}>
              <ArrowLeftRight aria-hidden />
              {t("merge.swap")}
            </Button>
            <ul className="list-disc space-y-1 ps-5 text-muted-foreground">
              <li>{t("merge.movesLeads", { count: source.leads.length + source.hidden_lead_count })}</li>
              <li>{t("merge.movesPhones")}</li>
              <li>{t("merge.fillsBlanks")}</li>
              <li>{t("merge.removesSource", { name: contactName(source, locale) })}</li>
            </ul>
          </div>
        )}
        <DialogFooter>
          {sourceId ? <Button variant="ghost" onClick={() => setSourceId(null)} disabled={merge.isPending} className="sm:me-auto">{t("merge.pickAnother")}</Button> : null}
          <Button variant="outline" onClick={close} disabled={merge.isPending}>{common("cancel")}</Button>
          <Button onClick={() => void onMerge()} disabled={!source || merge.isPending} aria-busy={merge.isPending || undefined}>{merge.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <Combine aria-hidden />}{t("merge.confirm")}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

export function ContactView({ contactId }: { contactId: string }) {
  const t = useTranslations("contacts");
  const leadsT = useTranslations("leads");
  const pipelineT = useTranslations("pipeline");
  const common = useTranslations("common");
  const locale = useLocale() as Locale;
  const errorText = useErrorText();
  const can = useCan();
  const router = useRouter();
  const query = useContact(contactId);
  const remove = useDeleteContact();
  const [dialog, setDialog] = useState<"edit" | "merge" | "delete" | "lead" | null>(null);
  const contact = query.data;
  const Back = locale === "ar" ? ArrowRight : ArrowLeft;

  if (query.isError) return <Card><ErrorState message={errorText(query.error)} onRetry={() => void query.refetch()} /></Card>;
  if (!contact) {
    return (
      <div className="space-y-4" aria-busy="true">
        <Skeleton className="h-8 w-64" />
        <div className="grid gap-4 lg:grid-cols-3"><Skeleton className="h-64 lg:col-span-2" /><Skeleton className="h-64" /></div>
      </div>
    );
  }

  const name = contactName(contact, locale);
  const canManage = can("contacts:manage");
  const onDelete = async () => {
    try {
      await remove.mutateAsync(contact.id);
      toast.success(t("deleted", { name }));
      router.push("/contacts");
    } catch (error) {
      toast.error(errorText(error));
      setDialog(null);
    }
  };

  return (
    <>
      <div className="mb-6 space-y-3">
        <Link href="/contacts" className="inline-flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground">
          <Back className="size-4" aria-hidden />
          {t("title")}
        </Link>
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-2xl font-semibold tracking-tight">{name}</h1>
            {locale === "ar" && contact.full_name_en && contact.full_name_ar ? <span className="text-muted-foreground" dir="ltr">{contact.full_name_en}</span> : null}
            {contact.needs_review ? <Badge variant="warning">{t("needsReview")}</Badge> : null}
          </div>
          <div className="flex flex-wrap gap-2">
            {can("leads:manage") ? <Button onClick={() => setDialog("lead")}><Plus aria-hidden />{leadsT("new.title")}</Button> : null}
            {canManage ? <Button variant="outline" onClick={() => setDialog("edit")}><Pencil aria-hidden />{common("edit")}</Button> : null}
            {canManage && can("contacts:merge") ? <Button variant="outline" onClick={() => setDialog("merge")}><Combine aria-hidden />{t("merge.button")}</Button> : null}
            {canManage && contact.leads.length === 0 && contact.hidden_lead_count === 0 ? (
              <Button variant="outline" onClick={() => setDialog("delete")} className="text-destructive hover:text-destructive"><Trash2 aria-hidden />{common("delete")}</Button>
            ) : null}
          </div>
        </div>
        {contact.needs_review ? <p className="rounded-md bg-warning/10 p-3 text-sm">{t("needsReviewHint")}</p> : null}
      </div>

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card className="p-5">
            <h2 className="mb-3 font-semibold">{t("leadsTitle")}</h2>
            {contact.leads.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t("noLeads")}</p>
            ) : (
              <ul className="divide-y">
                {contact.leads.map((l) => (
                  <li key={l.id}>
                    <Link href={`/leads/${l.id}`} className="flex flex-col gap-2 py-3 hover:bg-muted/40 sm:flex-row sm:items-center sm:justify-between">
                      <div className="space-y-1">
                        <p className="font-medium">{l.project_name_ar ? localName({ name_ar: l.project_name_ar, name_en: l.project_name_en }, locale) : leadsT("new.anyProject")}</p>
                        <p className="text-xs text-muted-foreground">
                          {leadsT(`source.${l.source}`)} · {formatDate(l.created_at, locale)}
                          {l.assigned_to_name ? ` · ${l.assigned_to_name}` : ""}
                          {l.budget_max ? ` · ${formatEGP(l.budget_max, locale)}` : ""}
                        </p>
                      </div>
                      <div className="flex items-center gap-3">
                        <TemperatureBadge temperature={l.temperature} score={l.score} />
                        <StageBadge stage={l.stage} />
                      </div>
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            {contact.hidden_lead_count > 0 ? <p className="mt-3 text-xs text-muted-foreground">{t("hiddenLeads", { count: contact.hidden_lead_count })}</p> : null}
          </Card>
          {contact.notes ? (
            <Card className="p-5">
              <h2 className="mb-2 font-semibold">{t("fields.notes")}</h2>
              <p className="whitespace-pre-line text-sm">{contact.notes}</p>
            </Card>
          ) : null}
          <Card className="space-y-5 p-5">
            <h2 className="font-semibold">{pipelineT("timeline.title")}</h2>
            {can("activities:manage") ? <ActivityComposer contactId={contact.id} /> : null}
            <Timeline owner="contact" id={contact.id} />
          </Card>
        </div>
        <div className="space-y-4">
          <PhonesCard contact={contact} />
          <Card className="p-5">
            <h2 className="mb-1 font-semibold">{t("details")}</h2>
            <dl className="divide-y">
              <Fact label={t("fields.email")}>{contact.email ? <a href={`mailto:${contact.email}`} dir="ltr" className="text-primary hover:underline">{contact.email}</a> : DASH}</Fact>
              <Fact label={t("fields.nationalId")}>{contact.national_id_last4 ? <span dir="ltr" className="tabular-nums">•••• {contact.national_id_last4}</span> : DASH}</Fact>
              <Fact label={t("fields.nationality")}>{contact.nationality}</Fact>
              <Fact label={t("fields.city")}>{contact.city ?? DASH}</Fact>
              <Fact label={t("fields.occupation")}>{contact.occupation ?? DASH}</Fact>
              <Fact label={t("fields.language")}>{contact.preferred_language === "ar" ? "العربية" : "English"}</Fact>
              <Fact label={t("fields.createdBy")}>{contact.created_by_name ?? DASH}</Fact>
              <Fact label={t("fields.createdAt")}>{formatDateTime(contact.created_at, locale)}</Fact>
            </dl>
          </Card>
        </div>
      </div>

      <ContactDialog open={dialog === "edit"} contact={contact} onOpenChange={(open) => !open && setDialog(null)} />
      {dialog === "merge" ? <MergeDialog current={contact} open onOpenChange={(open) => !open && setDialog(null)} /> : null}
      <LeadDialog open={dialog === "lead"} contact={{ contact_id: contact.id, full_name_ar: contact.full_name_ar, full_name_en: contact.full_name_en }} onOpenChange={(open) => !open && setDialog(null)} />
      <ConfirmDialog
        open={dialog === "delete"}
        onOpenChange={(open) => !open && setDialog(null)}
        title={t("deleteTitle", { name })}
        description={t("deleteDescription")}
        confirmLabel={t("deleteConfirm")}
        pending={remove.isPending}
        onConfirm={() => void onDelete()}
      />
    </>
  );
}
